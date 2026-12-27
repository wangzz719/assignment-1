"""Execute assignment commands on the local host."""
# 代码已内置shlex、subprocess依赖，无需额外导入包

from __future__ import annotations

import os
import platform
import re
import shlex
import signal
import subprocess
import threading
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from assignment.sandbox_runtime import SandboxProfile


class Environment:
    """Run fresh bash subprocesses with a shared working directory.

    LocalTestbed supplies an srt profile to restrict the entire process tree.
    A bare Environment is a low-level, unsandboxed host runner for local checks.
    """

    def __init__(
        self,
        cwd: str | Path | None = None,
        runtime_timeout: float = 600,
        env: dict[str, str] | None = None,
        path_aliases: dict[str, str | Path] | None = None,
        sandbox: SandboxProfile | None = None,
    ):
        self.path_aliases = {
            alias: str(Path(target).resolve())
            for alias, target in (path_aliases or {}).items()
        }
        self.cwd = str(self.local_path(cwd or Path.cwd()))
        if not Path(self.cwd).is_dir():
            raise FileNotFoundError(self.cwd)
        self.runtime_timeout = runtime_timeout
        self.env_defaults = dict(env or {})
        self.sandbox = sandbox
        self._stopped = False
        self._processes: set[subprocess.Popen] = set()
        self._lock = threading.RLock()
        uname = platform.uname()
        self.system, self.release, self.version, self.machine = (
            uname.system,
            uname.release,
            uname.version,
            uname.machine,
        )

    def local_path(self, path: str | Path) -> Path:
        """Translate assignment paths such as /testbed into the local checkout."""
        text = str(path)
        for alias, target in self.path_aliases.items():
            if text == alias or text.startswith(alias + "/"):
                return Path(target + text[len(alias) :])
        result = Path(text)
        if not result.is_absolute():
            result = Path(getattr(self, "cwd", Path.cwd())) / result
        return result

    def _translate_command(self, command: str) -> str:
        # These aliases support the script paths named in the original TODOs.
        # They are a convenience, not a restriction on accessible host paths.
        if not self.path_aliases:
            return command
        pattern = "|".join(
            re.escape(alias)
            for alias in sorted(self.path_aliases, key=len, reverse=True)
        )
        return re.sub(
            f"(?<![a-zA-Z0-9_./-])({pattern})(?=/|[^a-zA-Z0-9_.-]|$)",
            lambda match: self.path_aliases[match.group(1)],
            command,
        )

    def is_alive(self) -> bool:
        return not self._stopped

    def start_process(
        self,
        command: str | list[str],
        *,
        cwd: str | Path | None = None,
        env: dict[str, str] | None = None,
        shell: bool | None = True,
        stdout: Any = subprocess.PIPE,
        stderr: Any = subprocess.PIPE,
    ) -> subprocess.Popen:
        """Start and track a process, including its POSIX process group."""
        shell = True if shell is None else shell
        if isinstance(command, list):
            command = [self._translate_command(arg) for arg in command]
            if shell:
                command = shlex.join(command)
        else:
            command = self._translate_command(command)
            if not shell:
                command = shlex.split(command)
        with self._lock:
            if not self.is_alive():
                raise RuntimeError(
                    "The local environment is no longer running."
                )
            working_dir = self.local_path(cwd or self.cwd)
            if self.sandbox is not None:
                command, process_env = self.sandbox.launch(
                    command, shell=shell, cwd=working_dir, env=env,
                )
                shell = False
            else:
                process_env = {**os.environ, **self.env_defaults, **(env or {})}
            process = subprocess.Popen(
                command,
                shell=shell,
                executable="/bin/bash" if shell else None,
                cwd=working_dir,
                env=process_env,
                stdin=subprocess.DEVNULL,
                stdout=stdout,
                stderr=stderr,
                text=True,
                errors="replace",
                start_new_session=True,
            )
            self._processes.add(process)
        return process

    @staticmethod
    def _signal_group(process: subprocess.Popen, sig: int) -> None:
        try:
            os.killpg(process.pid, sig)
        except ProcessLookupError:
            pass

    def execute(
        self,
        command: str | list[str],
        timeout: float | None = None,
        cwd: str | None = None,
        env: dict[str, str] | None = None,
        shell: bool | None = True,
        check: bool = False,
    ) -> dict:
        """Return stdout, stderr, output, returncode and exception_info.

        ``output`` combines stdout followed by stderr, as in the starter.
        None uses runtime_timeout. Each call gets a fresh shell; changes made
        with ``cd`` or ``export`` do not persist. Execution errors and timeouts
        return -1 with diagnostics; check=True raises for a nonzero exit code.
        """
        if not self.is_alive():
            raise RuntimeError("The local environment is no longer running.")
        process = None
        stdout, stderr = "", ""
        try:
            process = self.start_process(
                command, cwd=cwd, env=env, shell=shell
            )
            try:
                stdout, stderr = process.communicate(
                    timeout=self.runtime_timeout
                    if timeout is None
                    else timeout
                )
            except subprocess.TimeoutExpired:
                self._signal_group(process, signal.SIGKILL)
                stdout, stderr = process.communicate()
                raise
            result = {
                "stdout": stdout,
                "stderr": stderr,
                "output": stdout + stderr,
                "returncode": process.returncode,
                "exception_info": "",
            }
            if check and process.returncode:
                raise subprocess.CalledProcessError(
                    process.returncode, command, output=stdout, stderr=stderr
                )
            return result
        except subprocess.CalledProcessError:
            raise
        except Exception as exc:
            message = f"{type(exc).__name__}: {exc}"
            return {
                "stdout": stdout,
                "stderr": stderr or message,
                "output": stdout + stderr + "\n" + message,
                "returncode": -1,
                "exception_info": message,
                "extra": {
                    "exception_type": type(exc).__name__,
                    "exception": str(exc),
                },
            }
        finally:
            if process is not None:
                # Also terminate descendants whose shell already exited.
                self._signal_group(process, signal.SIGKILL)
                process.wait()
                for stream in (process.stdout, process.stderr):
                    if stream is not None:
                        stream.close()
                with self._lock:
                    self._processes.discard(process)

    def stop(self, timeout: float = 10) -> None:
        """Terminate tracked process groups; safe to call more than once."""
        with self._lock:
            self._stopped = True
            processes = list(self._processes)
        for process in processes:
            self._signal_group(process, signal.SIGTERM)
        for process in processes:
            try:
                process.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                pass
            finally:
                self._signal_group(process, signal.SIGKILL)
                process.wait()
        with self._lock:
            self._processes.difference_update(processes)

    def tunnel_url(self, port: int) -> str:
        """Compatibility name for a local URL; no tunnel is created."""
        if not 1 <= port <= 65535:
            raise ValueError(f"Invalid port: {port}")
        return f"http://127.0.0.1:{port}"

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.stop()
