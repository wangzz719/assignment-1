# srt local runtime verification

Verified on 2026-12-05, macOS arm64, Python 3.12.13, Node 24.22.3,
`@anthropic-ai/sandbox-runtime` 0.0.83.

The local task execution path now uses srt, a disposable Git checkout and a
separate Python venv. Real filesystem/network rejection checks and the chess
API passed without invoking a language model. This is an OS policy boundary on
the host; it is not a virtual machine or an adversarial resource containment
test.

## Execution and ownership

1. The trusted host verifies the task source and checks the srt dependency.
2. `LocalTestbed` clones the pinned commit without hardlinks and installs task
   dependencies in a new venv. Setup may access the network.
3. The host creates policy files in a separate `assignment-policy-*` directory.
   Children cannot read/write those files, the source workspace or the srt
   installation.
4. Each `Environment.execute()` starts Node/srt with a minimal host-selected
   environment and an explicit settings path. Commands and approved tool
   environment values reach only the process inside Seatbelt.
5. Inside srt, the read-only `sandbox_entry.py` uses the per-run Python, converts
   proxy hostnames to numeric loopback, clears `NO_PROXY`, then execs the command.
6. Exit/timeout cleanup terminates tracked process groups and removes the
   checkout, venv, HOME, cache and policy directory.

The inference client keeps its own host credentials; it is not inside this
sandbox. Tool children receive no inherited API keys or `SSH_AUTH_SOCK`.
Paths `/testbed`, `/opt/assignment` and `/tmp` remain compatibility aliases.
The translation now respects path boundaries, so `/private/tmp` is not
accidentally rewritten as the `/tmp` alias.

Implementation:
[policy and clean launcher](../src/assignment/sandbox_runtime.py),
[inside-sandbox entry](../src/assignment/sandbox_entry.py),
[testbed lifecycle](../src/assignment/utils/testbed.py),
[command execution](../src/assignment/env.py),
[chess server profile](../src/assignment/chess_sandbox.py).

## Policy

| Surface | Applied restriction |
| --- | --- |
| Reads | Deny `/`, then grant the disposable testbed, Python runtime and selected system directories; `.env` and `.env.*` remain denied |
| Writes | Checkout, temporary files, per-run HOME/cache; venv, runner, policies and tooling stay protected |
| Shared temp | Explicitly deny srt's implicit `/tmp/claude` write grants |
| Code/evaluation network | No allowed destinations |
| Chess tool network | Only `127.0.0.1:<chess-port>` through srt's authenticated proxy |
| Direct tool sockets | Blocked, including direct chess TCP, IPv4/IPv6, local binding and Unix sockets |
| Host launcher env | Explicit small dictionary; no inherited shell/node loader/proxy/credential settings |
| Tool env overrides | Locale/timezone, Python output flags, `PYTEST_ADDOPTS` and non-reserved host-declared defaults |
| Failure behavior | Missing tools, startup failure, missing/invalid explicit settings refuse execution |

The proxy rewrite is necessary because upstream srt 0.0.83 sets proxy URLs to
`localhost` and excludes localhost in `NO_PROXY`. The unmodified behavior
produced a direct connection denial; clearing the bypass exposed a resolver
error for the proxy hostname. Numeric loopback plus the cleared bypass passed
the actual chess request while retaining port filtering.

Python installed by uv also uses an interpreter symlink. The read policy grants
both the base interpreter's symlink directory and its resolved runtime
directory; otherwise `python` failed with `No such file or directory`.

## Verified results

Run from the repository root:

```bash
make test-local
make test-sandbox
uv run assignment-doctor --offline
uv run python scripts/evaluate.py \
  --task tasks/chess-terminal-move \
  --evaluation tasks/chess-terminal-move/public_tests -v
```

| Check | Observed result |
| --- | --- |
| Existing local pytest suite | 20 passed |
| Chess API | Health, state, legal/illegal moves, simulation, reset and teardown passed |
| Actual tool execution | stdout/stderr and nonzero exit code preserved; checkout write succeeded |
| Sensitive reads | Harmless external sentinel, original README, `.env`, policy and symlink target reads rejected |
| Protected writes | External sentinel directory, policy directory, venv and runner writes rejected |
| Credentials | Host sentinel key, `OPENAI_API_KEY` and SSH agent socket absent from tool environment |
| Override attempts | External cwd and `NODE_OPTIONS` rejected before launching |
| Proxy network | Chess HTTP succeeded; a separately verified live localhost server and external HTTPS were rejected |
| Direct network | Chess TCP, external IPv4, loopback IPv6 and bind failed with `Operation not permitted` |
| Unix socket | Connection to a live host-created socket in readable temporary files failed with `Operation not permitted` |
| Code profile | Could not access the running chess server through the proxy |
| Missing/invalid settings | No marker command executed; no unsandboxed fallback |
| Programmatic Python | `_run_python` called registered `play_move('e2e4')`, returning JSON with stdout `e2e4` and no snippet error |
| Timeout | Partial stdout preserved; ordinary background child terminated; next command succeeded |
| Cleanup | Tracked server exited; checkout/venv and policy directories removed |
| Ruff | Selected correctness/import/modernization/shebang rules passed |
| Unpatched public evaluation | 9/9 PASS_TO_PASS passed; the intended terminal-move FAIL_TO_PASS still failed |
| Django 15368 with the existing candidate patch | 1/1 FAIL_TO_PASS and 29/29 PASS_TO_PASS passed; `RESOLVED: yes` |
| Django 15368 without a candidate patch | 0/1 FAIL_TO_PASS and 29/29 PASS_TO_PASS passed; expected baseline failure |
| macOS timezone regression | `/usr/share/zoneinfo/America/Chicago` readable; outside sentinels remain denied through both `/var` and `/private/var` spellings |

The evaluation command exits 1 because it evaluates the unfixed course bug.
It produced the expected baseline, rather than a sandbox startup or collection
failure. Student TODOs and task engine code were not modified.

Full logs from this run are local `srt-*.log` files in `artifacts/` (ignored by
Git), including `srt-test-local.log`, `srt-baseline-evaluation.log` and
`srt-lint.log`. [The boundary check script](../scripts/check_sandbox.py) reproduces
the checks with harmless sentinels.

## SWE-bench timezone startup failure and fix

`make check-swebench` initially applied both the candidate and test patches,
then failed before any tests ran:

```text
PermissionError: [Errno 1] Operation not permitted: '/usr/share/zoneinfo'
```

Django's `django/conf/__init__.py` checked the system timezone database while
loading its settings. On this macOS host the path follows this link chain:

```text
/usr/share/zoneinfo
  -> /var/db/timezone/zoneinfo
  -> /var/db/timezone/tz/2026f.1.0/zoneinfo
```

`/var` itself is a symlink to `/private/var`. The initial read grant for
`/usr/share` did not permit that link chain under the root read denial.
Granting only the resolved timezone directory still failed because `/var`
could not be traversed. A syscall probe distinguished successful access to the
canonical database from denied `lstat`, `stat` and `readlink` on `/var`.

The host policy now grants the timezone symlink and its current resolved
database directory read-only. It also uses the exact read glob `/va[r]` for
the `/var` link node. In the pinned srt macOS backend, allow globs compile to
anchored regular expressions, so this entry matches `/var` itself and does
not grant the `/private/var` subtree. The database version is resolved anew
for each testbed instead of being hardcoded in the policy.

The candidate patch and vendored tests were unchanged. Re-running the
candidate evaluation passed all 30 graded tests. The unpatched control still
failed `test_f_expression` and passed the other 29 tests, confirming that
restoring timezone access did not bypass the benchmark's bug check.
`make test-sandbox` and Ruff also passed after this change.

For this follow-up, full command logs and the temporary syscall probe are
outside the workspace in `/tmp/assignment-check-swebench-*.log`,
`/tmp/assignment-zoneinfo-probe.log` and
`/tmp/assignment-swebench-sandbox-check.log`. This section records the durable
findings; those temporary logs are not required for normal execution.

## Limits and source evidence

### What sharing the host kernel means

The sandboxed Python process and ordinary macOS applications use the same
macOS kernel. They still have separate process address spaces. Seatbelt
enforces file/network policy in that kernel, rather than supplying a separate
guest operating system.

Allowed system calls and reachable system-service interfaces therefore still
exercise host kernel code. If an attacker can exploit a vulnerability reachable
under the sandbox's permissions, possible consequences include escaping
Seatbelt restrictions, gaining privileges or crashing the host kernel. The
scope depends on the particular vulnerability. This report identifies no
specific exploitable kernel vulnerability; normal allow/deny checks do not
establish that such vulnerabilities are absent.

Resource exhaustion is a separate issue: this integration sets no CPU, RAM,
process-count or disk quotas. A busy computation, large allocation or writes
inside an allowed temporary directory can compete with host applications for
resources. Sharing a kernel does not inherently prevent resource limits; these
limits simply have not been configured here.

A Linux VM adds a guest kernel and a hypervisor boundary. Code inside a Linux
container in that VM shares the guest Linux kernel; a guest kernel compromise
does not by itself constitute a macOS host compromise. Reaching the host would
require crossing another boundary or abusing an exposed shared resource.
Hypervisor vulnerabilities, host directory mounts and forwarded services remain
relevant. No VM was deployed or tested in this change.

### Other limits

- The chess server uses a separate profile with `allowLocalBinding: true`.
  Upstream macOS rules permit binding on any interface and connecting to all
  localhost ports. The trusted launcher requests `127.0.0.1`, but modified
  server code can use those broader permissions, including local proxies that
  could forward traffic elsewhere. Model tool processes do not get this flag.
- Python and selected OS directories are readable, not just the checkout.
  Directory metadata and root entry names can remain visible under upstream
  Seatbelt rules. This is not a guarantee of hiding every host fact.
- There are no CPU, RAM or disk quotas. Cleanup was verified for tracked process
  groups and ordinary descendants, not processes deliberately using a new
  session/process group. A VM/container remains the appropriate next boundary
  for stronger hostile-code containment.
- Dependency installation and editable-package builds occur on the trusted
  host before executing model commands. Only trusted pinned task sources
  should enter that setup path.
- A bare `Environment()` remains an unsandboxed low-level runner. The production
  CLI/evaluation/chess paths use `LocalTestbed`, which requires srt.
- Linux/Windows, SWE-bench instances beyond the selected Django 15368 task,
  and paid model trajectories were not verified in this change. No security
  claim extends beyond the tested paths and the inspected upstream policy.

Primary references inspected: the installed 0.0.83 package's `dist/cli.js`
(explicit settings failure and launch), `dist/sandbox/sandbox-config.js`
(schema and `allowLocalBinding` semantics), `macos-sandbox-utils.js` (Seatbelt
filesystem/network rules), and `sandbox-utils.js` (default writable paths and
proxy environment).
Public source: [Anthropic sandbox-runtime repository](https://github.com/anthropics/sandbox-runtime),
[package](https://www.npmjs.com/package/@anthropic-ai/sandbox-runtime/v/0.0.83).
