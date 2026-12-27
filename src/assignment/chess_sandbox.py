"""Run the chess server in a disposable local checkout and play moves.

This is the part 2 surface. It does not know anything about fixing the bug: it
takes an optional patch (the fix produced in part 1), applies it to the
testbed, serves the app, and exposes the game over HTTP.
"""

from __future__ import annotations

import socket
import subprocess
import threading
import time
from pathlib import Path

import httpx

from assignment.agent.chess_tools import CHESS_PORT
from assignment.env import Environment
from assignment.task import Task
from assignment.utils.testbed import LocalTestbed

TESTBED = "/testbed"
SERVER_LOG = "/tmp/chess-server.log"
DEFAULT_TASK = Path(__file__).resolve().parents[2] / "tasks" / "chess-terminal-move"

class IllegalMove(Exception):
    """The server rejected a move as illegal or malformed."""

class ChessSandbox(Environment):
    """A localhost chess server using a temporary checkout and virtualenv.

    Prepared by the same helper the evaluation harness uses, so the code
    under test and the code being played are identical. Without a patch the
    sandbox runs the unfixed engine, which still plays normally right up until
    a game-ending move.
    """

    def __init__(
        self,
        task: str | Path | Task | None = None,
        patch: str | Path | None = None,
        port: int = CHESS_PORT,
        strict: bool = True,
        runtime_timeout: float = 600,
        deployment_timeout: float = 1800,
        server_timeout: float = 30,
    ):
        """Prepare the local testbed and wait for its server to answer.

        Args:
            task: The task whose testbed to serve, as a directory or a loaded
                `Task`. Defaults to the chess task.
            patch: A unified diff applied to the testbed before the server
                starts, normally the fix from part 1.
            port: Localhost port; 0 selects an available port.
            strict: Refuse to build when the local checkout does not match the
                task's base commit.
            runtime_timeout: Seconds a single command may run.
            deployment_timeout: Maximum lifetime of the local server in seconds.
            server_timeout: Seconds to wait for `/health` to succeed.
        """
        if not 0 <= port <= 65535:
            raise ValueError(f"Invalid port: {port}")
        if deployment_timeout <= 0:
            raise ValueError("deployment_timeout must be positive")

        self.task = task if isinstance(task, Task) else Task.load(task or DEFAULT_TASK)
        if port == 0:
            with socket.socket() as listener:
                listener.bind(("127.0.0.1", 0))
                port = listener.getsockname()[1]
        self.port = port
        self.server_url = ""
        self._client: httpx.Client | None = None
        self._lifetime: threading.Timer | None = None
        self._server: subprocess.Popen | None = None
        self._server_environment: Environment | None = None
        self._server_log = None
        self._shutdown_lock = threading.RLock()
        self._testbed = LocalTestbed(
            self.task, strict=strict, runtime_timeout=runtime_timeout
        )
        try:
            environment = self._testbed.environment
            assert environment is not None
            runtime = self._testbed.sandbox_runtime
            assert runtime is not None
            super().__init__(
                cwd=environment.cwd,
                runtime_timeout=runtime_timeout,
                env=environment.env_defaults,
                path_aliases=environment.path_aliases,
                sandbox=runtime.profile("chess", chess_port=port),
            )
            if patch is not None:
                self._apply_patch(patch)
            self.server_url = self.tunnel_url(port).rstrip("/")
            # Only this host-selected process gets local bind permission.
            # Model commands retain the profile with proxy-only chess access.
            self._server_environment = Environment(
                cwd=environment.cwd,
                env=environment.env_defaults,
                path_aliases=environment.path_aliases,
                sandbox=runtime.profile("server", server=True),
            )
            self._start_server(server_timeout)
            self._client = httpx.Client(base_url=self.server_url, timeout=30, trust_env=False)
            self._lifetime = threading.Timer(deployment_timeout, self.stop)
            self._lifetime.daemon = True
            self._lifetime.start()
        except BaseException:
            if hasattr(self, "_processes"):
                self.stop()
            else:
                self._testbed.close()
            raise

    def _apply_patch(self, patch: str | Path) -> None:
        """Apply the part 1 fix to the testbed before serving it."""
        # Accept either a path to a diff or the diff itself; a diff always has
        # newlines, a path never usefully does.
        if isinstance(patch, Path):
            text = patch.read_text()
        else:
            text = patch if "\n" in patch else Path(patch).read_text()
        self.local_path("/tmp/fix.diff").write_text(text)
        applied = self.execute(["git", "apply", "-v", "/tmp/fix.diff"], cwd=TESTBED, shell=False)
        if applied["returncode"] != 0:
            raise RuntimeError(f"Patch did not apply:\n{applied['stderr'].strip()}")

    def _start_server(self, timeout: float) -> None:
        self._server_log = self.local_path(SERVER_LOG).open("w")
        assert self._server_environment is not None
        self._server = self._server_environment.start_process(
            [
                "python", "/opt/assignment/chess_server.py",
                "--host", "127.0.0.1", "--port", str(self.port),
            ],
            cwd=TESTBED,
            shell=False,
            stdout=self._server_log,
            stderr=subprocess.STDOUT,
        )

        deadline = time.monotonic() + timeout
        last_error = "server did not answer"
        # Ignore host proxy settings when checking a loopback service.
        with httpx.Client(trust_env=False, timeout=1) as client:
            while time.monotonic() < deadline:
                if self._server.poll() is not None:
                    last_error = f"server exited with code {self._server.returncode}"
                    break
                try:
                    response = client.get(f"{self.server_url}/health")
                    payload = response.json()
                    if response.status_code == 200 and payload == {"status": "ok"}:
                        time.sleep(0.05)
                        if self._server.poll() is None:
                            return
                    last_error = f"unexpected health response: {payload!r}"
                except (httpx.HTTPError, ValueError) as exc:
                    last_error = str(exc)
                time.sleep(0.1)

        log_text = self.local_path(SERVER_LOG).read_text()[-8000:].strip()
        raise RuntimeError(
            f"Chess server did not become ready within {timeout:g}s ({last_error}).\n{log_text}"
        )

    # -- Playing ------------------------------------------------------------
    # A chess agent drives the game through these. They speak the same HTTP API
    # the browser frontend uses.

    @property
    def client(self) -> httpx.Client:
        if self._client is None:
            raise RuntimeError("The sandbox is not running.")
        return self._client

    def state(self) -> dict:
        """Return the current board state, legal moves, history, and result."""
        response = self.client.get("/api/state")
        response.raise_for_status()
        return response.json()

    def play(self, move: str) -> dict:
        """Play one move as White and return the resulting state.

        Args:
            move: A move in UCI notation, such as `e2e4`.

        Returns:
            The new state, including `human_move` and the opponent's
            `engine_move`. `engine_move` is None once the game has ended.

        Raises:
            IllegalMove: The move was rejected. An agent should treat this as a
                recoverable mistake and choose another move.
        """
        response = self.client.post("/api/move", json={"move": move})
        if response.status_code == 400:
            raise IllegalMove(response.json().get("detail", f"{move} was rejected"))
        response.raise_for_status()
        return response.json()

    def reset(self) -> dict:
        """Start a new game and return the opening state."""
        response = self.client.post("/api/reset")
        response.raise_for_status()
        return response.json()

    def stop(self, timeout: float = 10) -> None:
        """Stop the server and remove its temporary checkout and virtualenv."""
        with self._shutdown_lock:
            if self._lifetime is not None:
                self._lifetime.cancel()
            if self._client is not None:
                self._client.close()
                self._client = None
            super().stop(timeout=timeout)
            if self._server_environment is not None:
                self._server_environment.stop(timeout=timeout)
            if self._server_log is not None:
                self._server_log.close()
                self._server_log = None
            self._testbed.close()

def main() -> None:
    """Launch a chess sandbox and keep it alive until the user exits."""
    import argparse

    parser = argparse.ArgumentParser(description="Serve the chess app locally")
    parser.add_argument("--patch", type=Path, help="Fix to apply before serving, e.g. the part 1 output")
    parser.add_argument("--task", type=Path, help="Task directory to serve the testbed of")
    parser.add_argument("--port", type=int, default=CHESS_PORT, help="localhost port (0: choose a free port)")
    parser.add_argument(
        "--sandbox-timeout",
        type=int,
        default=1800,
        help="maximum lifetime of the local server in seconds",
    )
    args = parser.parse_args()

    with ChessSandbox(
        task=args.task,
        patch=args.patch,
        port=args.port,
        deployment_timeout=args.sandbox_timeout,
    ) as sandbox:
        print(f"Chess sandbox ready: {sandbox.server_url}", flush=True)
        try:
            while sandbox.is_alive():
                time.sleep(1)
        except KeyboardInterrupt:
            print("\nStopping chess sandbox…", flush=True)

if __name__ == "__main__":
    main()
