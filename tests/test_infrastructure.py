"""Fast checks for local setup helpers that work before student TODOs."""

import platform
import sys

import pytest

from assignment.env import Environment


def test_assignment_paths_map_to_local_directories(tmp_path):
    repo = tmp_path / "testbed"
    repo.mkdir()
    with Environment(cwd="/testbed", path_aliases={"/testbed": repo}) as environment:
        assert environment.cwd == str(repo.resolve())
        assert environment.local_path("/testbed/example.py") == repo.resolve() / "example.py"
        assert environment.local_path("example.py") == repo.resolve() / "example.py"
        assert str(environment.local_path("/testbed-other")) == "/testbed-other"
        result = environment.execute(
            [sys.executable, "-c",
             "from pathlib import Path; print(Path('/testbed').is_dir())"],
            shell=False,
        )
        assert result["returncode"] == 0
        assert result["stdout"] == "True\n"


def test_environment_reports_local_platform(tmp_path):
    with Environment(cwd=tmp_path) as environment:
        assert environment.system == platform.system()
        assert environment.machine == platform.machine()
        assert environment.tunnel_url(8000) == "http://127.0.0.1:8000"
        with pytest.raises(ValueError, match="Invalid port"):
            environment.tunnel_url(0)
