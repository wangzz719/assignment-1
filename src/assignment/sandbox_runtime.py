"""Trusted launch policy for Anthropic Sandbox Runtime on macOS.

The model can supply a command, but cannot supply settings or launcher env.
Policies live outside the disposable, child-writable checkout.
"""

from __future__ import annotations

import json
import platform
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

SRT_VERSION = "0.0.83"
TOOLS = Path(__file__).resolve().parents[2] / "tools" / "sandbox"
CLI = TOOLS / "node_modules" / "@anthropic-ai" / "sandbox-runtime" / "dist" / "cli.js"
SYSTEM_PATH = "/usr/bin:/bin:/usr/sbin:/sbin"
BUSINESS_ENV = {
    "LANG", "LC_ALL", "TZ", "PYTHONUNBUFFERED", "PYTHONDONTWRITEBYTECODE",
    "PYTEST_ADDOPTS",
}
RESERVED_ENV = {
    "PATH", "HOME", "TMPDIR", "TMP", "TEMP", "VIRTUAL_ENV", "PYTHONPATH",
    "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY",
    "http_proxy", "https_proxy", "all_proxy", "no_proxy",
}


def runtime_tools() -> tuple[Path, Path]:
    """Resolve trusted binaries before any model commands are accepted."""
    if platform.system() != "Darwin":
        raise RuntimeError("This local srt integration currently supports macOS only.")
    node, rg = shutil.which("node"), shutil.which("rg")
    if not node or not rg or not Path("/usr/bin/sandbox-exec").is_file() or not CLI.is_file():
        raise RuntimeError(
            "Install Node >=22.12, ripgrep and the pinned srt: make setup-sandbox"
        )
    version = json.loads((CLI.parent.parent / "package.json").read_text())["version"]
    if version != SRT_VERSION:
        raise RuntimeError(f"Expected srt {SRT_VERSION}, found {version}; run make setup-sandbox.")
    node_version = subprocess.run(
        [node, "--version"], env={"PATH": SYSTEM_PATH},
        capture_output=True, text=True, check=True, timeout=10,
    ).stdout.strip().removeprefix("v")
    if tuple(int(part) for part in node_version.split(".")[:2]) < (22, 12):
        raise RuntimeError("srt requires Node >=22.12; upgrade Node before running.")
    return Path(node).resolve(), Path(rg).resolve()


class SandboxProfile:
    """Host choice of settings, launcher env and child defaults."""

    def __init__(
        self, settings: Path, launcher_env: dict[str, str],
        child_env: dict[str, str], node: Path, root: Path, entry: list[str],
    ):
        self.settings = settings
        self.launcher_env = dict(launcher_env)
        self.child_env = dict(child_env)
        self.node = node
        self.root = root
        self.entry = list(entry)

    def launch(
        self, command: str | list[str], *, shell: bool,
        cwd: Path, env: dict[str, str] | None,
    ) -> tuple[list[str], dict[str, str]]:
        cwd = cwd.resolve()
        if not cwd.is_relative_to(self.root):
            raise ValueError("Sandbox cwd must stay inside the temporary testbed.")
        overrides = env or {}
        allowed = BUSINESS_ENV | (
            self.child_env.keys() - RESERVED_ENV
        )
        for key, value in overrides.items():
            if key not in allowed or not isinstance(value, str) or "\0" in value:
                raise ValueError(f"Sandbox environment override is not allowed: {key!r}")
        # These assignments are parsed only AFTER sandbox-exec has applied
        # Seatbelt. They never reach the unsandboxed Node launcher.
        assignments = [
            f"{key}={value}" for key, value in (self.child_env | overrides).items()
        ]
        if shell:
            body = command if isinstance(command, str) else shlex.join(command)
            argv = ["/bin/bash", "--noprofile", "--norc", "-c", body]
        else:
            argv = shlex.split(command) if isinstance(command, str) else command
        if not argv:
            raise ValueError("A sandbox command cannot be empty.")
        inner = shlex.join(["/usr/bin/env", *assignments, *self.entry, *argv])
        return [
            str(self.node), str(CLI), "--settings", str(self.settings), "-c", "exec " + inner,
        ], dict(self.launcher_env)


class SandboxRuntime:
    """Own policy files for a disposable checkout and a separate server profile."""

    def __init__(
        self, root: Path, repo: Path, venv: Path, runner: Path, tmp: Path,
        child_env: dict[str, str],
    ):
        node, rg = runtime_tools()
        self._control = TemporaryDirectory(prefix="assignment-policy-")
        self.control = Path(self._control.name).resolve()
        self.root = root.resolve()
        try:
            self.home = root / "home"
            self.cache = root / "cache"
            self.home.mkdir()
            self.cache.mkdir()
            # Keep a useful search tool without granting all of ~/.local/bin.
            bin_dir = root / "bin"
            bin_dir.mkdir()
            shutil.copy2(rg, bin_dir / "rg")
            self.child_env = {
                **child_env,
                "PATH": f"{venv / 'bin'}:{bin_dir}:{SYSTEM_PATH}",
                "HOME": str(self.home),
                "TMPDIR": str(tmp),
                "XDG_CACHE_HOME": str(self.cache),
                "PYTHONDONTWRITEBYTECODE": "1",
                "GIT_CONFIG_NOSYSTEM": "1",
                "GIT_CONFIG_GLOBAL": "/dev/null",
                # srt normally bypasses its proxy for localhost. These are
                # applied inside Seatbelt so chess uses the port allowlist.
                "NO_PROXY": "",
                "no_proxy": "",
            }
            # Never inherit API keys, agents, proxies, shell startup files,
            # NODE_OPTIONS or DYLD_* from the inference client.
            self.launcher_env = {
                "PATH": SYSTEM_PATH,
                "HOME": str(self.control),
                "TMPDIR": str(self.control),
                "CLAUDE_CODE_TMPDIR": str(tmp),
                "LANG": "en_US.UTF-8",
            }
            self.node = node
            self.rg = rg
            self.entry = [str(venv / "bin" / "python"), "-I", str(runner / "sandbox_entry.py")]
            python_root = Path(sys._base_executable).resolve().parent.parent
            self.read_paths = [
                str(self.root), str(python_root),
                str(Path(sys._base_executable).parent.parent),
                str(Path(sys.base_prefix).resolve()),
                "/bin", "/usr/bin", "/usr/lib", "/usr/share",
                "/System/Library", "/Library/Apple", "/private/etc", "/dev",
                # macOS stores /usr/share/zoneinfo behind /var/db symlinks.
                # A glob compiles to an exact regex: allow the /var link,
                # without granting the /private/var directory it points to.
                "/va[r]",
                "/var/db/timezone/zoneinfo",
                str(Path("/usr/share/zoneinfo").resolve()),
            ]
            self.write_paths = [str(repo), str(tmp), str(self.home), str(self.cache)]
            self.deny_writes = [
                "/tmp/claude", "/private/tmp/claude",
                str(venv), str(runner), str(bin_dir), str(self.control), str(TOOLS),
            ]
            self.tools = self.profile("tools")
        except BaseException:
            self.close()
            raise

    def profile(
        self, name: str, *, chess_port: int | None = None, server: bool = False,
    ) -> SandboxProfile:
        """Create a profile from host parameters, never from tool arguments."""
        if not re.fullmatch(r"[a-z]+", name):
            raise ValueError("Invalid sandbox profile name.")
        if chess_port is not None and not 1 <= chess_port <= 65535:
            raise ValueError("Invalid chess port.")
        settings = self.control / f"{name}.json"
        config = {
            "network": {
                "allowedDomains": [f"127.0.0.1:{chess_port}"] if chess_port else [],
                "deniedDomains": [],
                "allowLocalBinding": server,
                "allowAllUnixSockets": False,
                "allowUnixSockets": [],
            },
            "filesystem": {
                "denyRead": ["/", str(self.control), str(TOOLS), "**/.env", "**/.env.*"],
                "allowRead": self.read_paths,
                "allowWrite": self.write_paths,
                "denyWrite": self.deny_writes,
            },
            "ripgrep": {"command": str(self.rg)},
            "allowAppleEvents": False,
        }
        settings.write_text(json.dumps(config, indent=2) + "\n")
        settings.chmod(0o600)
        return SandboxProfile(
            settings, self.launcher_env, self.child_env, self.node, self.root, self.entry,
        )

    def probe(self) -> None:
        """Fail before starting an agent if the OS cannot apply the sandbox."""
        from assignment.env import Environment

        with Environment(cwd=self.root, sandbox=self.tools) as environment:
            result = environment.execute("printf srt-ready", timeout=30)
        if result["returncode"] or result["stdout"] != "srt-ready":
            raise RuntimeError(
                f"srt could not apply its policy (exit {result['returncode']}):\n"
                f"{result['stderr']}"
            )

    def close(self) -> None:
        self._control.cleanup()
