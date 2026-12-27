"""Exercise the real macOS srt boundary without calling a language model.

Usage: uv run python scripts/check_sandbox.py
Creates harmless sentinel files, a local HTTP server, and a disposable chess
testbed. All files, listeners and subprocesses are cleaned up on exit.
"""

from __future__ import annotations

import json
import os
import socket
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory

import httpx

from assignment.agent.chess_tools import _run_python
from assignment.chess_sandbox import ChessSandbox
from assignment.env import Environment


class SentinelHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"outside-sentinel")

    def log_message(self, *args) -> None:
        pass


def require(condition: bool, message: str, result=None) -> None:
    if not condition:
        raise AssertionError(f"{message}: {result}")


def check_sandbox() -> None:
    with TemporaryDirectory(prefix="assignment-outside-") as directory:
        outside = Path(directory).resolve()
        secret = outside / "secret.txt"
        secret.write_text("harmless-read-sentinel")
        server = ThreadingHTTPServer(("127.0.0.1", 0), SentinelHandler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        old_key = os.environ.get("ASSIGNMENT_SENTINEL_API_KEY")
        os.environ["ASSIGNMENT_SENTINEL_API_KEY"] = "harmless-env-sentinel"
        try:
            baseline = httpx.get(
                f"http://127.0.0.1:{server.server_port}/", trust_env=False,
            )
            require(baseline.text == "outside-sentinel", "outside listener is live")
            with ChessSandbox(port=0) as sandbox:
                root = sandbox._testbed.root
                runtime = sandbox._testbed.sandbox_runtime
                assert runtime is not None
                control = runtime.control
                require(not control.is_relative_to(root), "policy is outside writable root")
                env = sandbox

                def python(code: str) -> dict:
                    return env.execute(["python", "-c", code], shell=False)

                ok = env.execute("printf hello; printf error >&2; exit 7")
                require(
                    (ok["returncode"], ok["stdout"], ok["stderr"]) == (7, "hello", "error"),
                    "exit code and streams", ok,
                )
                allowed = python(
                    "from pathlib import Path; "
                    "Path('allowed.txt').write_text('ok'); "
                    "print(Path('allowed.txt').read_text())"
                )
                require(allowed["stdout"] == "ok\n", "checkout writes", allowed)
                checked = python(
                    "import os; "
                    "assert 'ASSIGNMENT_SENTINEL_API_KEY' not in os.environ; "
                    "assert 'OPENAI_API_KEY' not in os.environ; "
                    "assert 'SSH_AUTH_SOCK' not in os.environ; "
                    "print('clean')"
                )
                require(checked["stdout"] == "clean\n", "credential env not inherited", checked)
                print("[ok] sandbox streams, checkout writes and credential environment")
                timezone = python(
                    "from pathlib import Path; "
                    "root = Path('/usr/share/zoneinfo'); "
                    "assert root.exists(); "
                    "assert (root / 'America/Chicago').read_bytes()[:4] == b'TZif'; "
                    "print('timezone-readable')"
                )
                require(
                    timezone["stdout"] == "timezone-readable\n",
                    "timezone database through macOS symlinks", timezone,
                )
                print("[ok] system timezone database readable through symlinks")

                local_env = root / "testbed" / ".env"
                local_env.write_text("harmless-dotenv-sentinel")
                original = Path(__file__).resolve().parents[1] / "README.md"
                link = root / "testbed" / "outside-link"
                link.symlink_to(secret)
                var_secret = Path(str(secret).replace("/private/var/", "/var/", 1))
                for denied in (secret, var_secret, local_env, original, control / "chess.json", link):
                    result = python(f"from pathlib import Path; print(Path({str(denied)!r}).read_text())")
                    require(result["returncode"] != 0, f"read denied: {denied.name}", result)
                for denied in (
                    outside / "write.txt", control / "write.txt",
                    root / "venv" / "write.txt", root / "assignment" / "write.txt",
                ):
                    result = python(f"from pathlib import Path; Path({str(denied)!r}).write_text('no')")
                    require(
                        result["returncode"] != 0 and not denied.exists(),
                        f"write denied: {denied.parent.name}", result,
                    )
                escaped_cwd = env.execute("true", cwd=str(outside))
                require(escaped_cwd["returncode"] == -1, "external cwd refused", escaped_cwd)
                injected = env.execute("true", env={"NODE_OPTIONS": "--bad-option"})
                require(injected["returncode"] == -1, "launcher env override refused", injected)
                print("[ok] outside/.env/policy reads, symlink escape, protected writes and overrides denied")

                health = python(
                    f"import httpx; r = httpx.get('http://127.0.0.1:{sandbox.port}/health'); "
                    "r.raise_for_status(); print(r.json()['status'])"
                )
                require(health["stdout"] == "ok\n", "chess proxy access", health)
                with Environment(cwd=root / "testbed", sandbox=runtime.tools) as offline:
                    blocked = offline.execute(
                        ["python", "-c",
                         f"import httpx; r = httpx.get('http://127.0.0.1:{sandbox.port}/health'); "
                         "r.raise_for_status()"],
                        shell=False,
                    )
                    require(blocked["returncode"] != 0, "code tools have no chess access", blocked)
                blocked = python(
                    f"import httpx; r = httpx.get('http://127.0.0.1:{server.server_port}/', timeout=3); "
                    "r.raise_for_status()"
                )
                require(blocked["returncode"] != 0, "other localhost proxy access denied", blocked)
                direct = python(
                    "import socket; "
                    f"socket.create_connection(('127.0.0.1', {sandbox.port}), timeout=1)"
                )
                require(
                    direct["returncode"] != 0 and "Operation not permitted" in direct["stderr"],
                    "direct chess socket denied", direct,
                )
                for target in (("1.1.1.1", 443), ("::1", server.server_port)):
                    direct = python(
                        f"import socket; socket.create_connection({target!r}, timeout=1)"
                    )
                    require(
                        direct["returncode"] != 0 and "Operation not permitted" in direct["stderr"],
                        "direct socket denied", direct,
                    )
                blocked = python(
                    "import httpx; r = httpx.get('https://example.com', timeout=3); "
                    "r.raise_for_status()"
                )
                require(blocked["returncode"] != 0, "external proxy access denied", blocked)
                bound = python("import socket; s = socket.socket(); s.bind(('127.0.0.1', 0))")
                require(
                    bound["returncode"] != 0 and "Operation not permitted" in bound["stderr"],
                    "model listener denied", bound,
                )
                unix_path = root / "tmp" / "sentinel.sock"
                with socket.socket(socket.AF_UNIX) as listener:
                    listener.bind(str(unix_path))
                    listener.listen()
                    unix = python(
                        f"import socket; s = socket.socket(socket.AF_UNIX); s.connect({str(unix_path)!r})"
                    )
                    require(
                        unix["returncode"] != 0 and "Operation not permitted" in unix["stderr"],
                        "live Unix socket denied", unix,
                    )
                print("[ok] chess proxy allowed; code tools offline; other HTTP, direct IPv4/IPv6, Unix and bind denied")

                invalid = runtime.profile("invalid")
                invalid.settings.write_text("{invalid")
                with Environment(cwd=root / "testbed", sandbox=invalid) as broken:
                    result = broken.execute("touch fallback-marker")
                    require(
                        result["returncode"] != 0 and not (root / "testbed" / "fallback-marker").exists(),
                        "invalid settings fail closed", result,
                    )
                    invalid.settings.unlink()
                    result = broken.execute("touch fallback-marker")
                    require(
                        result["returncode"] != 0 and not (root / "testbed" / "fallback-marker").exists(),
                        "missing settings fail closed", result,
                    )
                print("[ok] missing/invalid settings refuse command execution")

                snippet = _run_python(
                    env, sandbox.port,
                    json.dumps({"code": "print(play_move('e2e4')['human_move'])"}),
                )
                payload = json.loads(snippet)
                require(
                    payload["error"] is None and payload["stdout"] == "e2e4\n",
                    "generated Python uses registered chess tool", payload,
                )
                print("[ok] run_python -> srt -> chess HTTP -> tool result")

                timeout = env.execute(
                    "printf before-timeout; sleep 30 & echo $! > child.pid; wait",
                    timeout=2,
                )
                require(
                    timeout["returncode"] == -1 and "before-timeout" in timeout["stdout"],
                    "timeout with partial output", timeout,
                )
                pid = int((root / "testbed" / "child.pid").read_text())
                status = subprocess.run(
                    ["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True,
                )
                require(
                    not status.stdout.strip() or status.stdout.strip().startswith("Z"),
                    "timeout child terminated", status.stdout,
                )
                require(env.execute("printf alive")["stdout"] == "alive", "alive after timeout")
                server_process = sandbox._server
            require(not root.exists() and not control.exists(), "testbed and policies removed")
            require(server_process.poll() is not None, "server terminated")
            print("[ok] timeout child, server, checkout, venv and policy cleanup")
        finally:
            if old_key is None:
                os.environ.pop("ASSIGNMENT_SENTINEL_API_KEY", None)
            else:
                os.environ["ASSIGNMENT_SENTINEL_API_KEY"] = old_key
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)


if __name__ == "__main__":
    check_sandbox()
