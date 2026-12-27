"""Check local infrastructure without LLM calls or completed student TODOs.

Usage: uv run python scripts/check_local.py
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from assignment.chess_sandbox import ChessSandbox, IllegalMove
from assignment.env import Environment
from assignment.eval.harness import TestStatus, parse_django_report


def check_commands() -> None:
    with TemporaryDirectory(prefix="assignment-check-") as directory:
        root = Path(directory)
        child = root / "child"
        child.mkdir()
        with Environment(root, env={"LOCAL_CHECK": "default"}) as env:
            result = env.execute("printf hello; printf error >&2; exit 7")
            assert result["returncode"] == 7
            assert result["stdout"] == "hello" and result["stderr"] == "error"
            assert result["exception_info"] == ""
            result = env.execute(
                [sys.executable, "-c",
                 "import os; print(os.getcwd()); print(os.environ['LOCAL_CHECK'])"],
                shell=False, cwd=str(child), env={"LOCAL_CHECK": "override"},
            )
            assert result["stdout"].splitlines() == [str(child.resolve()), "override"]
            env.execute("cd child; export TRANSIENT_CHECK=present")
            assert env.execute("pwd")["stdout"].strip() == str(root.resolve())
            assert env.execute("printf '%s' \"${TRANSIENT_CHECK-unset}\"")["stdout"] == "unset"
            assert env.execute(["printf", "%s", "argv"], shell=None)["stdout"] == "argv"
            try:
                env.execute("exit 9", check=True)
            except subprocess.CalledProcessError as exc:
                assert exc.returncode == 9
            else:
                raise AssertionError("check=True did not raise")
            timeout = env.execute(
                "printf before-timeout; sleep 30 & echo $! > child.pid; wait",
                timeout=0.15,
            )
            assert timeout["returncode"] == -1
            assert timeout["extra"]["exception_type"] == "TimeoutExpired"
            assert "before-timeout" in timeout["stdout"]
            pid = int((root / "child.pid").read_text())
            # A killed orphan can briefly remain as a zombie before OS reaping.
            status = subprocess.run(
                ["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True
            )
            assert not status.stdout.strip() or status.stdout.strip().startswith("Z")
            assert env.execute("printf still-alive")["stdout"] == "still-alive"
            assert env.execute("true", cwd=str(root / "missing"))["returncode"] == -1
        assert not env.is_alive()
        env.stop()
        try:
            env.execute("true")
        except RuntimeError:
            pass
        else:
            raise AssertionError("A stopped environment accepted a command")

        # stop() must terminate a tracked server or background process.
        with Environment(root) as running:
            process = running.start_process(["sleep", "30"], shell=False)
            running.stop(timeout=1)
            assert process.poll() is not None
            process.communicate()
    print("[ok] commands, cwd/env, errors, timeout and process cleanup")


def check_chess() -> None:
    with ChessSandbox(port=0) as sandbox:
        root = sandbox._testbed.root
        opening = sandbox.state()
        assert not opening["game_over"] and "e2e4" in opening["legal_moves"]
        assert sandbox.client.get("/health").json() == {"status": "ok"}
        simulation = sandbox.client.post(
            "/api/simulate", json={"fen": opening["fen"], "move": "e2e4"}
        )
        simulation.raise_for_status()
        assert simulation.json()["applied_move"] == "e2e4"
        assert sandbox.state()["fen"] == opening["fen"]
        moved = sandbox.play("e2e4")
        assert moved["human_move"] == "e2e4" and moved["engine_move"]
        try:
            sandbox.play("e2e5")
        except IllegalMove:
            pass
        else:
            raise AssertionError("Illegal move was accepted")
        assert sandbox.reset()["fen"] == opening["fen"]
        mapped = sandbox.execute(
            ["python", "-c",
             "from pathlib import Path; print(Path('/opt/assignment/sandbox_python.py').is_file())"],
            shell=False,
        )
        assert mapped["stdout"].strip() == "True"
        assert sandbox.execute("git status --porcelain")["stdout"] == ""
        server = sandbox._server
    assert server is not None and server.poll() is not None
    assert not root.exists()
    sandbox.stop()
    print("[ok] local chess health, state, simulation, moves, reset and teardown")

def check_django_names() -> None:
    old_id = "test_example (queries.Case)"
    new_id = "test_example (queries.Case.test_example)"
    for name in (old_id, new_id):
        assert parse_django_report(f"{name} ... ok\n") == {
            old_id: TestStatus.PASSED
        }
        assert parse_django_report(f"FAIL: {name}\n") == {
            old_id: TestStatus.FAILED
        }
    print("[ok] Django test ids on old and current Python versions")


if __name__ == "__main__":
    check_commands()
    check_chess()
    check_django_names()
