"""Prepare disposable local checkouts and Python environments using uv."""

from __future__ import annotations

import logging
import shutil
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from assignment.env import Environment
from assignment.sandbox_runtime import SandboxRuntime, runtime_tools
from assignment.task import Task
from assignment.utils.image import is_ignored, verify_source

logger = logging.getLogger(__name__)


def _run(*command: str, timeout: float = 600) -> None:
    """Capture full setup output and include it if the command fails."""
    result = subprocess.run(command, capture_output=True, text=True, timeout=timeout)
    if result.returncode:
        raise RuntimeError(
            f"Local testbed setup failed ({command[0]}):\n"
            f"{result.stdout}\n{result.stderr}"
        )


class LocalTestbed:
    """Own a temporary repository, venv, runner files and local processes."""

    def __init__(
        self,
        task: Task | None = None,
        *,
        instance=None,
        strict: bool = True,
        runtime_timeout: float = 600,
    ):
        if (task is None) == (instance is None):
            raise ValueError("Pass exactly one task or SWE-bench instance.")
        uv = shutil.which("uv")
        if uv is None or shutil.which("git") is None:
            raise RuntimeError("Install uv and git before preparing a local testbed.")
        if task is not None:
            verify_source(task, strict=strict)
        elif (instance.repo, instance.version) != ("django/django", "4.1"):
            raise ValueError("Local SWE-bench setup currently supports Django 4.1 only.")
        runtime_tools()

        self._temporary = TemporaryDirectory(prefix="assignment-")
        self.root = Path(self._temporary.name).resolve()
        self.repo = self.root / "testbed"
        self.venv = self.root / "venv"
        self.runner = self.root / "assignment"
        self.tmp = self.root / "tmp"
        self.environment: Environment | None = None
        self.sandbox_runtime: SandboxRuntime | None = None
        try:
            if task is not None:
                logger.info("Cloning local source at %s", task.base_commit[:12])
                _run("git", "clone", "--quiet", "--local", "--no-hardlinks",
                     str(task.source), str(self.repo))
                commit = task.base_commit
            else:
                logger.info("Fetching %s at %s", instance.repo, instance.base_commit[:12])
                _run("git", "init", "--quiet", str(self.repo))
                _run("git", "-C", str(self.repo), "remote", "add", "origin",
                     f"https://github.com/{instance.repo}.git")
                _run("git", "-C", str(self.repo), "fetch", "--quiet", "--depth", "1",
                     "origin", instance.base_commit)
                commit = instance.base_commit
            _run("git", "-C", str(self.repo), "checkout", "--quiet", "--detach", commit)
            if task is not None and not strict:
                # Overlay intentional edits without copying credentials/caches.
                shutil.copytree(
                    task.source, self.repo, dirs_exist_ok=True,
                    ignore=lambda directory, names: [
                        name for name in names if is_ignored(Path(directory) / name)
                    ],
                )
            _run(uv, "venv", "--python", sys.executable, str(self.venv))
            self.python = self.venv / "bin" / "python"
            if task is not None:
                if task.pins:
                    _run(uv, "pip", "install", "--python", str(self.python), *task.pins)
                    _run(uv, "pip", "install", "--python", str(self.python),
                         "--no-deps", "-e", str(self.repo))
                else:
                    _run(uv, "pip", "install", "--python", str(self.python),
                         "pytest", "-e", str(self.repo))
            else:
                # The vendored SQLite ORM suite needs only Django's runtime deps.
                _run(uv, "pip", "install", "--python", str(self.python),
                     "asgiref==3.8.1", "sqlparse==0.5.3", "pytest",
                     "--no-deps", "-e", str(self.repo))

            self.runner.mkdir()
            self.tmp.mkdir()
            package = Path(__file__).resolve().parents[1]
            for source in (
                package / "chess_server.py",
                package / "agent" / "chess_tools.py",
                package / "sandbox_python.py",
                package / "sandbox_entry.py",
            ):
                shutil.copy2(source, self.runner / source.name)
            child_env = {
                "VIRTUAL_ENV": str(self.venv),
                "PYTHONPATH": str(self.repo / "src") if task else str(self.repo),
                "PYTHONUNBUFFERED": "1",
            }
            self.sandbox_runtime = SandboxRuntime(
                self.root, self.repo, self.venv, self.runner, self.tmp, child_env,
            )
            self.sandbox_runtime.probe()
            self.environment = Environment(
                cwd=self.repo,
                runtime_timeout=runtime_timeout,
                env=self.sandbox_runtime.child_env,
                sandbox=self.sandbox_runtime.tools,
                path_aliases={
                    "/testbed": self.repo,
                    "/opt/assignment": self.runner,
                    "/tmp": self.tmp,
                },
            )
        except BaseException:
            self.close()
            raise

    def close(self) -> None:
        if self.environment is not None:
            self.environment.stop()
        if self.sandbox_runtime is not None:
            self.sandbox_runtime.close()
        self._temporary.cleanup()

    def __enter__(self) -> Environment:
        assert self.environment is not None
        return self.environment

    def __exit__(self, *exc):
        self.close()
