# 11-768 Assignment 1: Build an Agent Harness

This repository contains the starter code and instructions for Assignment 1 for 11-768, the Carnegie Mellon University course on AI Agents. You can find the problem statement, along with instructions for setup and notes on grading in [ASSIGNMENT.md](ASSIGNMENT.md)

Authors: Weiwei Sun and Saujas Vaduguru, with feedback from 11-768 course staff (instructors Daniel Fried and Graham Neubig, and TAs Aditya Soni, Andy Liu, Apurva Gandhi, Demi Wang, Jiarui Liu, and Yueqi Song).

This local version removes the Modal and SWE-ReX dependencies and does not require Docker.
Student TODOs remain unfinished. `ASSIGNMENT.md` retains the original course instructions,
and `ASSIGNMENT_zh.md` provides their Chinese translation. Follow this README for local setup and execution.

Install Python 3.12, [uv](https://docs.astral.sh/uv/), and Git, then run these commands from the repository root:

```bash
make setup
make test-local
```

`test-local` checks local command execution, timeout cleanup, and the chess HTTP API
without calling a model. The first run downloads the chess dependencies; later installations
can reuse the uv cache. To open the chess app in your browser:

```bash
uv run assignment-chess-local --port 8000
# Open http://127.0.0.1:8000; press Ctrl+C to stop
# If the port is in use, pass --port 0 and open the URL printed by the command
```

Each run creates a temporary Git checkout at the task's base commit and a separate
virtual environment, then installs the pinned dependencies from `task.json`.
On exit, it removes the temporary directory and terminates subprocesses.
`Environment.execute()` maps the paths used in the original TODOs—`/testbed`,
`/opt/assignment`, and `/tmp`—to temporary directories. `environment.cwd` is the actual local path.
Each command runs in a fresh bash shell, so `cd` and `export` changes do not persist
between commands. Commands run locally with the current user's permissions;
temporary directories do not provide container-level isolation.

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
Because it does not use the original x86 Docker image, its results are not official
container evaluation results.

`make test` still runs the course's TODO tests, which are expected to fail until the
corresponding TODOs are implemented. Environment and chess server tests now run
locally and are included in normal pytest collection. Use `make test-local` to check
the local runtime without running the student TODO tests.
