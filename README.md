# 11-768 Assignment 1: Build an Agent Harness

This repository contains the starter code and instructions for Assignment 1 for 11-768, the Carnegie Mellon University course on AI Agents. You can find the problem statement, along with instructions for setup and notes on grading in [ASSIGNMENT.md](ASSIGNMENT.md)

Authors: Weiwei Sun and Saujas Vaduguru, with feedback from 11-768 course staff (instructors Daniel Fried and Graham Neubig, and TAs Aditya Soni, Andy Liu, Apurva Gandhi, Demi Wang, Jiarui Liu, and Yueqi Song).

This local version removes the Modal and SWE-ReX dependencies and uses
[Anthropic Sandbox Runtime (srt)](https://github.com/anthropics/sandbox-runtime)
on macOS. It does not require Docker.
Student TODOs remain unfinished. `ASSIGNMENT.md` retains the original course instructions,
and `ASSIGNMENT_zh.md` provides their Chinese translation. Follow this README for local setup and execution.

Install Python 3.12, [uv](https://docs.astral.sh/uv/), Git, Node >=22.12 and
ripgrep (`rg`). macOS provides `sandbox-exec`. For example, install the additional
tools with `brew install node ripgrep`, then run from the repository root:

```bash
make setup
make test-local
```

`make setup` installs the locked srt 0.0.83 package under `tools/sandbox`.
Use `make setup-sandbox` to install only that dependency in an existing setup.
`test-local` checks command execution, timeout cleanup, the chess HTTP API,
and real sandbox allow/deny behavior without calling a model.
The first run downloads the chess dependencies; later installations
can reuse the uv cache. To open the chess app in your browser:

```bash
uv run assignment-chess-local --port 8000
# Open http://127.0.0.1:8000; press Ctrl+C to stop
# If the port is in use, pass --port 0 and open the URL printed by the command
```

Each run creates a temporary Git checkout at the task's base commit and a separate
virtual environment, then installs the pinned dependencies from `task.json`.
The checkout, temporary HOME and cache are writable; the separate venv and copied
runner scripts are read-only during tool execution. On exit, it removes the
temporary directory and terminates tracked process groups.
`Environment.execute()` maps the paths used in the original TODOs—`/testbed`,
`/opt/assignment`, and `/tmp`—to temporary directories. `environment.cwd` is the actual local path.
Each command runs in a fresh bash shell, so `cd` and `export` changes do not persist
between commands.

`LocalTestbed` always launches commands through srt; missing tools or a failed
sandbox startup abort the run. Model-generated Python uses the same execution
path. The model client stays on the host, while tool processes receive a clean
environment without inherited API keys or SSH agent access. Host-generated
policy files live outside the writable testbed, and model `env` arguments never
reach the Node launcher. `env` overrides accept locale, timezone, Python output
flags, `PYTEST_ADDOPTS`, and non-reserved defaults declared by the host. Attempts
to override `PATH`, `HOME`, proxies or launcher options are refused.

Tool processes may read their testbed, Python runtime and selected system
directories. The original workspace, user credentials and `.env` files are
read-denied. Writes outside checkout, temporary files, HOME and cache are denied,
including srt's default shared `/tmp/claude` directory.
Code/evaluation tools have no allowed network destinations. Chess tools may use
srt's authenticated HTTP proxy to reach only `127.0.0.1:<chess-port>`; direct
sockets and local listeners remain blocked. The trusted entry script normalizes
proxy addresses to numeric loopback and clears `NO_PROXY` inside the sandbox.
Host-side browser/agent HTTP clients access the chess server directly.

The chess server has a separate host-selected srt profile permitting local
binding. On macOS this also permits connections to **all localhost ports**,
and the upstream profile permits binding on any interface; the launcher fixes
the server's bind address to `127.0.0.1`. Consequently, modified server code has
broader local-network access than a model tool process. This setup does not
provide a VM boundary, CPU/RAM/disk quotas or guaranteed cleanup of descendants
that deliberately detach from the tracked process group. srt is a research
preview. Dependency installation happens on the trusted host before tool
execution and may use the network. A bare `Environment()` without a profile
remains an unsandboxed low-level runner for infrastructure checks.

Run `make test-sandbox` for the boundary checks alone.
See [sandbox verification and limitations](artifacts/sandbox-runtime-verification.md)
for the measured results and implementation details.

After you complete the corresponding TODOs, the code agent, evaluation harness,
and chess agent also run locally:

```bash
# Copy .env.example to .env and configure an OpenAI-compatible endpoint, API key, and model
uv run assignment-doctor --offline
make run-code-agent
make check-part1
make run-chess-agent
make run-swebench-agent
make check-swebench
```

The model defaults to `OPENAI_MODEL` from `.env`. Override it with `make ... MODEL=model-name`.
Local SWE-bench execution currently supports the vendored Django 4.1 instance.
It fetches the pinned GitHub commit and uses SQLite and local Python.
The srt read policy includes macOS's timezone symlink chain and resolved
database so Django can load its settings. The selected Django 15368 candidate
passed all 30 graded tests; its unpatched baseline retains the expected failure.
Because it does not use the original x86 Docker image, its results are not official
container evaluation results.

`make test` still runs the course's TODO tests, which are expected to fail until the
corresponding TODOs are implemented. Environment and chess server tests now run
locally and are included in normal pytest collection. Use `make test-local` to check
the local runtime without running the student TODO tests.
