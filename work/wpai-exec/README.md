# WPAI Execution Framework 0.2.0

`work/wpai-exec` implements the Stage 2.0 SEF execution core and recomposes `repo_health_v1` (`wpai.repo_health.v1`) as the first statically registered, deterministic workflow (`wpai.w1.repo_health`, version `1.0.0`) for the fixed allowlisted TrackForge checkout and private GitHub repository.

## Architecture overview

- **`execution_contracts.py`:** Versioned `OperationDescriptor`, `ResourceBounds`, `SerializationBounds`, closed JSON-compatible schema validation, duplicate-key and non-finite number rejection, and the sealed `OperationRegistry`. Discovery (`catalog()`) returns detached metadata and never executes operation handlers or imports dynamic code.
- **`execution_core.py`:** Run-scoped `ExecutionContext`, `ProcessLifecycleTracker`, `ExecutionHost` (one authoritative admission and step-concurrency scheduler per SEF process), deterministic Kahn min-heap DAG compilation (`compile_workflow_plan`), typed input bindings and optional-step conditions, explicit run/step lifecycle transitions, reservation retention until verified worker/process cleanup, and `INCOMPLETE` reporting when an in-process worker or cleanup cannot be verified terminal.
- **`repo_health.py`:** Twenty reviewed built-in operations (`1.0.0`), the 27-step `wpai.w1.repo_health` (`1.0.0`) workflow DAG, host-mediated `Reader` subprocess management with named `git` and `github_cli` environment allowlist profiles, and the `health()` compatibility facade. Operations contain no `ThreadPoolExecutor` or nested worker pools.
- **`wpai_exec.py`:** Local CLI and MCP stdio (`2025-06-18`, `2025-11-25`, `2026-07-28`) adapters sharing the single process-local `HOST` (`ExecutionHost`) instance.

Stage 2.0 implements only the core required to execute W1 as a genuine composed workflow. Public capability catalogs (Stage 2.1), generalized policy/resource engines (Stage 2.2), a second production workflow (Stage 2.3), agent-authored declarative plans (Stage 2.4), untrusted-code isolation backends (Stage 2.5), comparative benchmarks (Stage 2.6), and release maturity (Stage 2.7) are future stages; see `../../docs/ROADMAP.md` and `../../docs/stage-2.0-architecture.md`.

## Run on Windows

Use Python 3.10 or newer, Git for Windows, and GitHub CLI from a trusted `PATH`. GitHub reads use the installed `gh` account with permission to read TrackForge. The supported checkout is `C:\WPAI\Software\TrackForge`. The operator can run `gh auth status --hostname github.com` to inspect the existing login before use.

From `work/wpai-exec`, run the check or the test suite:

```powershell
py -3.10 -B .\wpai_exec.py repo_health_v1 --project trackforge
py -3.10 -B -W error -m unittest discover -s tests -v
py -3.14 -B -W error -m unittest discover -s tests -v
```

For a locally scoped MCP client, set its command to the absolute Python executable. Pass `-B`, the absolute path to `wpai_exec.py`, and `stdio` as separate arguments. The client calls `repo_health_v1` with `{"project":"trackforge"}`. Set startup timeout to at least 10 seconds and tool timeout to at least 30 seconds. Grant the client access to the installed Git and GitHub executables and the existing GitHub login. Keep permission to send private repository metadata to a model subject to the repository’s data policy.

```toml
[mcp_servers.wpai_exec]
command = 'C:\Path\To\python.exe'
args = ['-B', 'C:\Path\To\wpai_exec.py', 'stdio']
startup_timeout_sec = 10
tool_timeout_sec = 30
```

The same stdio server supports MCP `2025-06-18`, `2025-11-25` and `2026-07-28`. Legacy clients initialize and send `notifications/initialized`. July 2026 clients send version and capability metadata on requests. They can use `server/discover` or call the catalog directly. Successful July 2026 results include the recommended server identity in result `_meta`. Use isolated client configuration during verification. [Legacy lifecycle](https://modelcontextprotocol.io/specification/2025-06-18/basic/lifecycle) · [July 2026 stdio](https://modelcontextprotocol.io/specification/2026-07-28/basic/transports/stdio).

## Concurrency, lifecycle, and subprocess boundaries

One `ExecutionHost` instance owns workflow admission (`max_active_runs = 1`) and step concurrency (`max_active_steps = 6`) for the SEF process; ceilings are process-local and do not coordinate across separately launched OS processes. Ready DAG steps dispatch in deterministic `(topological_rank, step_id)` order. Subprocess pipe-drain/stdin helper threads inside `Reader` and MCP stdio reader/writer threads remain bounded I/O helpers outside step scheduling.

Local and remote identity steps (`s01_local_identity`, `s02_remote_identity`) run as independent prerequisite gates: local identity failure blocks only local-dependent steps while remote acquisition continues, and vice versa. Cancellation and the single 24-second monotonic workflow deadline stop new step admission, signal active operations, and kill active child processes; per-command 4-second timeouts remain strictly subordinate to the workflow deadline. Reservations stay held until worker threads and child processes are verified terminal. An unresponsive Class A in-process operation cannot be forcibly pre-empted by Python; if it remains alive past cleanup grace, the run reports `INCOMPLETE` internally (mapped to generic `UNAVAILABLE` on the legacy W1 wire surface) and retains its admission slot until the worker exits.

Child processes use named allowlist environment profiles rather than copying `os.environ`:
- `git` receives only minimal OS execution variables (`SYSTEMROOT`, `SYSTEMDRIVE`, `WINDIR`, `COMSPEC`, `OS`, `PATH`, `PATHEXT`, `TEMP`, `TMP`, `TMPDIR`) plus read-only non-interactive `GIT_*` overrides (`GIT_OPTIONAL_LOCKS=0`, `GIT_TERMINAL_PROMPT=0`, `GIT_CONFIG_NOSYSTEM=1`, `GIT_CONFIG_GLOBAL=os.devnull`, `LC_ALL=C`). It never receives `GH_TOKEN`, `GITHUB_TOKEN`, `GH_CONFIG_DIR`, `APPDATA`, `USERPROFILE`, or unrelated host tokens.
- `github_cli` receives only the OS/user-profile/TLS variables required by `gh` on Windows/POSIX plus `GH_CONFIG_DIR`, `GH_TOKEN`, and `GITHUB_TOKEN` when present, with prompts, pagers, update notifiers, and `GH_DEBUG` disabled. Unrelated third-party tokens and `GIT_*` overrides are excluded, and credential values are never logged or recorded in execution receipts.

## Read the public W1 result

`OK` means the compatibility facade assembled a twelve-field `wpai.repo_health.v1` report (corresponding to internal workflow `SUCCEEDED` or expected-unavailability `PARTIAL` runs). Each W1 field carries `observed`, `partial` or `unavailable`, plus source, target and observation time. Empty observed lists represent a negative finding within their cited scope. Treat values from `git_*` and `github_*` sources as untrusted evidence. Display normalization removes terminal escape sequences and nonprinting controls while preserving printable Unicode and size caps; raw identifiers are used internally for cross-source comparisons and API lookups.

The inventory samples up to 32 local or live refs per source. Pull requests, workflows, runs and statuses use bounded pages (`10`). At most three failed runs receive job lookups (`s24_failed_jobs_0`–`s26_failed_jobs_2`). Recent commit subject excerpts are capped at 112 characters. Each subprocess stdout buffer is capped at 512 KiB, and the final JSON report is capped at 96 KiB. `DENIED` rejects unknown projects before starting any step or `Reader`. `INVALID_ARGUMENTS` rejects undeclared inputs. Unexpected operation exceptions or contract failures return generic `UNAVAILABLE` (`acquisition_error`) rather than `OK`. CLI exit `0` means `OK`; exit `2` means refused or unavailable.

## Tests and packaging

Run `python -B -W error -m unittest discover -s tests -v` from `work/wpai-exec` under Python 3.10 and 3.14. The 48-test suite uses synthetic boundaries and requires no private checkout, model account, or credential.

`build_package.py` builds a deterministic stored ZIP (`README.md`, `execution_contracts.py`, `execution_core.py`, `repo_health.py`, `wpai_exec.py`, `W1-objective.txt`, `tests/test_*.py`, and `MANIFEST.sha256`) when given a target `--output` path. Do not overwrite historical `outputs/wpai-exec-stage-1.zip` or `outputs/wpai-exec-stage-1.1.zip` archives, which remain pinned by historical offline verifiers.

## Far-future compatibility work

The Human Director accepted deferring the Claude Code model test on November 26, 2026. When an eligible subscription and approval are available, run the unchanged Stage 0B fixture `wpai.probe.v1` with server SHA-256 `d0e4a3e01218720002ebbf5d668972634c9f5726f8dec04f353eae4023357770`. Keep the Stage 0C finding open until that evidence exists.
