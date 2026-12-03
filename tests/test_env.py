"""Tests for the local subprocess environment; no cloud account required."""

import subprocess
import sys

import pytest

from assignment.env import Environment


@pytest.fixture
def env(tmp_path):
    """Give each test a local working directory and clean up its processes."""
    with Environment(cwd=tmp_path) as environment:
        assert environment.is_alive()
        yield environment
    assert not environment.is_alive()


def test_shell_command(env):
    output = env.execute("echo 'hello, world'")
    assert output["returncode"] == 0
    assert output["output"] == "hello, world\n"
    assert output["exception_info"] == ""


def test_argv_command(env):
    output = env.execute(["echo", "hello, world"], shell=False)
    assert output["returncode"] == 0
    assert output["output"] == "hello, world\n"


def test_failing_command(env):
    output = env.execute(
        [sys.executable, "-c",
         'print("hello, world"); raise Exception("test exception")'],
        shell=False,
    )
    assert output["returncode"] != 0
    assert "hello, world\n" in output["stdout"]
    assert "test exception" in output["stderr"]
    assert "test exception" in output["output"]
    assert output["exception_info"] == ""


def test_execute_uses_default_and_overridden_cwd(env, tmp_path):
    child = tmp_path / "child"
    child.mkdir()
    command = [sys.executable, "-c", "import os; print(os.getcwd())"]
    assert env.execute(command, shell=False)["stdout"].strip() == str(tmp_path.resolve())
    assert env.execute(command, shell=False, cwd=str(child))["stdout"].strip() == str(child.resolve())
    assert env.execute(command, shell=False)["stdout"].strip() == str(tmp_path.resolve())


def test_execute_merges_environment_defaults_and_overrides(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCAL_ENV_TEST", "inherited")
    command = [sys.executable, "-c", "import os; print(os.environ['LOCAL_ENV_TEST'])"]
    with Environment(cwd=tmp_path, env={"LOCAL_ENV_TEST": "default"}) as environment:
        assert environment.execute(command, shell=False)["stdout"] == "default\n"
        overridden = environment.execute(
            command, shell=False, env={"LOCAL_ENV_TEST": "override"}
        )
        assert overridden["stdout"] == "override\n"
        assert environment.execute(command, shell=False)["stdout"] == "default\n"


def test_execute_starts_a_fresh_shell(env, tmp_path, monkeypatch):
    monkeypatch.delenv("LOCAL_TRANSIENT_TEST", raising=False)
    (tmp_path / "child").mkdir()
    changed = env.execute("cd child; export LOCAL_TRANSIENT_TEST=present")
    assert changed["returncode"] == 0, changed["output"]
    output = env.execute("pwd; printf '%s' \"${LOCAL_TRANSIENT_TEST-unset}\"")
    assert output["returncode"] == 0, output["output"]
    assert output["stdout"].splitlines() == [str(tmp_path.resolve()), "unset"]


@pytest.mark.parametrize("shell", [True, None])
def test_execute_shell_expands_environment_variables(env, monkeypatch, shell):
    monkeypatch.setenv("LOCAL_EXPANSION_TEST", "expanded value")
    output = env.execute('printf "%s" "$LOCAL_EXPANSION_TEST"', shell=shell)
    assert output["returncode"] == 0, output["output"]
    assert output["stdout"] == "expanded value"


@pytest.mark.parametrize(
    "command",
    [
        ["printf", "%s", "$LOCAL_LITERAL_TEST; exit 7"],
        "printf '%s' '$LOCAL_LITERAL_TEST; exit 7'",
    ],
    ids=["argv", "quoted-string"],
)
def test_execute_without_shell_preserves_literal_arguments(env, command):
    output = env.execute(command, shell=False)
    assert output["returncode"] == 0, output["output"]
    assert output["stdout"] == "$LOCAL_LITERAL_TEST; exit 7"


@pytest.mark.parametrize("shell", [True, None])
def test_execute_accepts_shell_default_and_null(env, shell):
    output = env.execute(["printf", "%s", "spaces and $literal"], shell=shell)
    assert output["returncode"] == 0
    assert output["stdout"] == "spaces and $literal"


def test_execute_check_raises_with_exit_code_and_output(env):
    with pytest.raises(subprocess.CalledProcessError) as caught:
        env.execute("printf diagnostic; exit 7", check=True)
    assert caught.value.returncode == 7
    assert caught.value.output == "diagnostic"


def test_execute_missing_directory_returns_diagnostics(env, tmp_path):
    output = env.execute("true", cwd=str(tmp_path / "missing"))
    assert output["returncode"] == -1
    assert output["extra"]["exception_type"] == "FileNotFoundError"
    assert "FileNotFoundError" in output["exception_info"]


def test_execute_timeout_preserves_output_and_environment(env):
    output = env.execute(
        [sys.executable, "-u", "-c",
         'import time; print("before timeout", flush=True); time.sleep(30)'],
        shell=False,
        timeout=1,
    )
    assert output["returncode"] == -1
    assert output["extra"]["exception_type"] == "TimeoutExpired"
    assert "before timeout" in output["stdout"]
    assert env.execute("printf still-alive")["stdout"] == "still-alive"


def test_stop_terminates_process_and_rejects_commands(tmp_path):
    with Environment(cwd=tmp_path) as environment:
        process = environment.start_process(
            [sys.executable, "-c", "import time; time.sleep(30)"], shell=False
        )
    process.communicate(timeout=2)
    assert process.poll() is not None
    environment.stop()
    with pytest.raises(RuntimeError, match="no longer running"):
        environment.execute("true")


def test_context_manager_stops_after_an_exception(tmp_path):
    with pytest.raises(ValueError, match="test error"):
        with Environment(cwd=tmp_path) as environment:
            raise ValueError("test error")
    assert not environment.is_alive()
