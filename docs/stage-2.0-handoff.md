# Stage 2.0 handoff — Reusable execution core and first composable workflow

Stage 2.0 (planned and executed against Roadmap Revision 1.1) evolves `wpai-exec` (`0.2.0`) from a single bespoke operation handler into a reusable, statically registered operation system, shared execution context, and deterministic workflow scheduler while keeping `repo_health_v1` (`wpai.repo_health.v1`) as the exact public compatibility oracle across CLI and MCP stdio (`2025-06-18`, `2025-11-25`, `2026-07-28`). [Stage 2.0 architecture](stage-2.0-architecture.md) · [Current Roadmap (Revision 1.2; Stage 2.0 executed under Revision 1.1)](ROADMAP.md).

## Starting point and governance baseline

- **Repository baseline:** `main` and `origin/main` verified at `62f9854ef52800f6de9c8b823b9f0c0f8a1a9a13` (passing GitHub Actions `Windows tests` run [`46300278383`](https://github.com/MrWizard94-Compile/WPAI-Shared-Execution-Framework/actions/runs/46300278383) on Python `3.10.11` and `3.14.3`).
- **Pre-existing local work preserved:** untracked `outputs/stage-1.16/` (`historical.sha256` and `source-ledger.json`) was present prior to Stage 2.0 edits and preserved untouched on disk without staging or modification.
- **Canonical WPAI Constitution:** resolved live `MrWizard94-Compile/Agents-Constitution` `main` at `8c5c2f48f0344f5e2dbbde265624704e4f891cc4` (`v6.25.0`), verified byte-exact across all 23 mirror files with `tools/check-frozen-load.py` against the active `6.25.0` loader. Following separate Director publication authorization, the per-call `v6.26.0` `SEC-PRIV-001` improvement was pushed to `codex/constitution-review` (`a9982fd67b2f6c9abd8f02b48dbf293ce1d46529`) and opened as [PR #54](https://github.com/MrWizard94-Compile/Agents-Constitution/pull/54) (**in PR**, all five `Validate WPAI Constitution Source` jobs green).
- **Historical evidence preservation:** all Stage 0B and Stage 1.0–1.15 benchmark code, manifests, and packaged distributions (`outputs/stage-0b-mcp-probe.zip`, `outputs/wpai-exec-stage-1.zip`, `outputs/wpai-exec-stage-1.1.zip`) remain byte-identical, verified via `work/benchmarks/stage-1.2/verify_fixture.py` and `work/benchmarks/stage-1.15/public_evidence.py`. Zero live model or provider sessions ran (`authorized_now = 0`).

## Legacy W1 concurrency migration inventory

Before Stage 2.0, `work/wpai-exec/repo_health.py` imported `concurrent.futures.ThreadPoolExecutor` directly and used five `batch()` fan-out sites inside `health()`:

1. `batch({"local_ok": ..., "remote_ok": ...})` — parallel local checkout and remote GitHub repository identity checks.
2. `batch(base)` — parallel base local Git (`head`, `worktree`, `local_refs`, `local_main`) and remote GitHub (`remote_main`, `remote_refs`, `pulls`, `workflows`, `main_runs`) reads.
3. `batch(other)` — dependent local recent commits, main divergence, active-branch runs, remote active-ref fallback, and remote main commits/checks/statuses.
4. `batch({"active_checks": ..., "active_status": ...})` — conditional active-branch check-runs and commit status when active SHA differs from `main`.
5. `batch(failed_results)` — up to three failed-run job-detail (`gh api .../jobs`) lookups.

All five `batch()` sites and `ThreadPoolExecutor` have been removed from `repo_health.py`. W1 now executes as static workflow `wpai.w1.repo_health` (`1.0.0`, 27 steps across 20 built-in `1.0.0` operations) admitted by one process-wide `ExecutionHost` (`max_active_runs = 1`, `max_active_steps = 6`). Operation handlers are forbidden from creating nested pools or re-entering `ExecutionHost.execute_workflow` (`NestedSchedulingError`).

## Verification summary

### 1. Unit, contract, workflow, scheduler, compatibility, and security suites

Executed from `work/wpai-exec`:

```powershell
py -3.10 -B -W error -m unittest discover -s tests -v
py -3.14 -B -W error -m unittest discover -s tests -v
```

- **Python `3.10.11`:** **48 tests PASS** (`OK`) with bytecode disabled and warnings treated as errors.
- **Python `3.14.3`:** **48 tests PASS** (`OK`) with bytecode disabled and warnings treated as errors.
- Existing `tests/test_repo_health.py` and `tests/test_stdio.py` remained unmodified (`0` diff bytes) and passed in full alongside the three new Stage 2.0 test modules (`test_contracts_and_registry.py`, `test_workflow_and_scheduler.py`, `test_w1_workflow_and_security.py`).

### 2. Deterministic package reproduction and extracted execution

Executed from `work/wpai-exec` into isolated scratch output paths (leaving historical `outputs/wpai-exec-stage-1*.zip` untouched):

```powershell
py -3.10 -B -W error build_package.py --output <scratch>/wpai-exec-stage-2.0-3.10.11.zip
py -3.14 -B -W error build_package.py --output <scratch>/wpai-exec-stage-2.0-3.14.3.zip
```

- Both builds produced byte-identical archives with SHA-256 `5b69b99641ac7bf1b7abcbe764359c15d337e6eaa026b8df069ebc6841f19af3` (`12` archive members including `execution_contracts.py`, `execution_core.py`, and the five test modules).
- Every entry in `wpai-exec/MANIFEST.sha256` matched its extracted file SHA-256, and running `unittest discover -s tests -v` with `-B -W error` inside the extracted `wpai-exec/` directory passed all **48 tests** under both Python `3.10.11` and Python `3.14.3`.

### 3. Historical offline benchmark verification matrix (Stage 2.0-era `.github/workflows/tests.yml` snapshot)

All 32 Python verification commands in the Stage 2.0-era `.github/workflows/tests.yml` snapshot (`19` YAML-defined step entries—`2` `- uses:` setup entries and `17` `- name:` verification entries—producing `23` GitHub Actions job step records per Python job prior to the later Stage 2.6A and Stage 2.7 additions) were executed with `-B -W error` on both Python `3.10.11` and Python `3.14.3`:

- **24 of 32 Stage 2.0-era verification commands PASS** locally and identically on both Python `3.10.11` and Python `3.14.3`: `wpai-exec` (`48` tests), `stage-1.2` (`verify_fixture.py`), `stage-1.3`, `stage-1.3.1`, `stage-1.4`, `stage-1.4.1`, `stage-1.5`, `stage-1.7`, `stage-1.11`, `stage-1.12`, `stage-1.13`, `stage-1.14`, and `stage-1.15` (`tests` and `public_evidence.py`, which verifies every frozen SHA-256 in `outputs/stage-1.15/historical.sha256` across Stages 0B–1.15).
- **Host desktop boundary on 8 untouched Low-Integrity Stage 2.0-era verification commands (`stage-1.6`, `stage-1.8`, `stage-1.9`, `stage-1.10` `tests` and `public_evidence.py`):** inside the Antigravity CLI host environment, commands execute attached to a Medium-Integrity `exebox-*` Windows desktop (`GetThreadDesktop` = `exebox-*`). Those four frozen historical benchmarks spawn a child Python process with `lpDesktop=None` (inheriting `exebox-*`) and lower its token to Windows Low Mandatory Integrity (`S-1-16-4096`), causing `user32.dll` `DllMain` (pulled in by `import ctypes`) to fail desktop attachment (`ERROR_DLL_INIT_FAILED`) before the synthetic actor starts. Per security policy, neither the host `exebox-*` desktop ACL nor the byte-frozen `work/benchmarks/stage-1.{6,8,9,10}` files were modified; `stage-1.15/public_evidence.py` confirmed all files in those four stages remain byte-identical to `62f9854ef52800f6de9c8b823b9f0c0f8a1a9a13`, and hosted `windows-2025` GitHub Actions run [`46338866602`](https://github.com/MrWizard94-Compile/WPAI-Shared-Execution-Framework/actions/runs/46338866602) on Stage 2.0 commit `d33b9c0f91fc5ae066bf94884efb9c37a9292557` passed all **32 of 32** Stage 2.0-era verification commands across all **23** GitHub Actions job step records (including Low-Integrity Stages 1.6, 1.8, 1.9, and 1.10) on both Python `3.10.11` and Python `3.14.3`.

### 4. Separate local read-only `TrackForge` CLI smoke check

Strictly separate from synthetic CI tests, one read-only local CLI check ran against the fixed `C:/WPAI/Software/TrackForge` checkout and authenticated read-only `gh` CLI:

```powershell
py -3.10 -B -W error work/wpai-exec/wpai_exec.py repo_health_v1 --project trackforge
```

- Returned exit code `0`, empty `stderr`, `8,271` UTF-8 bytes (`<= 98,304` cap), `"contract": "wpai.repo_health.v1"`, `"status": "OK"`, and `"observed"` across all twelve fields (`01_identity` through `12_discrepancies`) under the narrow `git` and `github_cli` environment allowlists.
- Before-and-after SHA-256 fingerprints of `TrackForge` `.git/HEAD`, `.git/index`, and `git status --porcelain=v2 --branch` matched identically.

## Changed-file manifest

| File | Summary of Stage 2.0 changes |
|---|---|
| `AGENTS.md` | Updated project architecture notes and replaced stale `v6.24.0` Constitution pointer note with live resolution + `v6.25.0` verification guidance. |
| `README.md` | Updated SEF repository overview for `wpai-exec` `0.2.0`, Stage 2.0 execution core, W1 workflow compatibility, and `48`-test verification suite. |
| `docs/stage-2.0-architecture.md` | Documented operation contract, static registry, shared execution context, single scheduler, 27-step W1 DAG, lifecycle states, and environment profiles. |
| `docs/stage-2.0-handoff.md` | Recorded baseline, legacy `batch()` migration inventory, verification evidence, changed files, and remaining Stage 2.1–2.7 limits. |
| `work/wpai-exec/README.md` | Updated package module layout, execution bounds, environment allowlist profiles, test commands, and deterministic build instructions. |
| `work/wpai-exec/build_package.py` | Added `execution_contracts.py` and `execution_core.py` to `PACKAGE_FILES`. |
| `work/wpai-exec/execution_contracts.py` | Implemented bounded JSON parsing/serialization, closed stdlib schema validation, `OperationDescriptor`, and sealed `OperationRegistry`. |
| `work/wpai-exec/execution_core.py` | Implemented `ExecutionContext`, `ProcessLifecycleTracker`, `WorkflowDefinition` compiler (Kahn + `heapq`), and single-host `ExecutionHost` scheduler. |
| `work/wpai-exec/repo_health.py` | Replaced `ThreadPoolExecutor`/`batch()` with 20 built-in operations, 27-step `wpai.w1.repo_health` DAG, context-bound `Reader`, and `git`/`github_cli` env allowlists. |
| `work/wpai-exec/wpai_exec.py` | Wired CLI and MCP stdio (`0.2.0`) to the shared `ExecutionHost` while preserving full wire and test-double compatibility. |
| `work/wpai-exec/tests/test_contracts_and_registry.py` | Added contract, duplicate-key, NaN/Infinity, nesting/size bound, and static registry tests. |
| `work/wpai-exec/tests/test_workflow_and_scheduler.py` | Added graph validation, deterministic ordering, concurrency cap (`<= 6`), nested-pool prohibition, cancellation, and `INCOMPLETE` cleanup tests. |
| `work/wpai-exec/tests/test_w1_workflow_and_security.py` | Added synthetic W1 parity, independent local/remote prerequisite gating, active-branch conditionals, `<= 3` failed-job cap, and env-isolation tests. |

## Risks, limitations, and remaining roadmap work (at Stage 2.0 closeout)

1. **Process-local execution ceilings:** `ExecutionHost` enforces `max_active_runs = 1` and `max_active_steps = 6` within a single `wpai-exec` OS process (`cross_process_machine_wide = False`; cross-process machine-wide coordination remains outside the Stage 2 roadmap per [ROADMAP.md](ROADMAP.md) Section 5.6, while per-step Windows Job Object Class B subprocess supervision was subsequently delivered in Stage 2.5).
2. **Cooperative Class A in-process limits:** Python cannot forcibly kill a wedged in-process thread safely. If a Class A handler ignores `ctx.cancelled`, `ExecutionHost` holds its active-step reservation slot until actual worker exit and transitions the run to `INCOMPLETE` rather than falsely reporting clean cancellation or releasing capacity early.
3. **Hosted GitHub Actions verification:** implementation push `d33b9c0f91fc5ae066bf94884efb9c37a9292557` triggered `Windows tests` run [`46338866602`](https://github.com/MrWizard94-Compile/WPAI-Shared-Execution-Framework/actions/runs/46338866602) on `windows-2025`, concluding `success` across all 23 GitHub Actions job step records (`19` Stage 2.0-era YAML step entries executing `32` Python test/verifier commands) on both Python `3.10.11` (job `141585496594`) and Python `3.14.3` (job `141585496222`), followed by closeout commit `267a2610aa05ae352c8fd75e077c6191c0d519ac` (run [`46340737040`](https://github.com/MrWizard94-Compile/WPAI-Shared-Execution-Framework/actions/runs/46340737040)).
4. **Subsequent Stage 2.1–2.7 sequence (completed later in [stage-2.7-operational-maturity-handoff.md](stage-2.7-operational-maturity-handoff.md)):** at Stage 2.0 closeout, native provider execution remained **NO-GO** (`authorized_now = 0`), the Stage 0C Claude Code exception remained deferred, and capability catalogs/adapters (Stage 2.1), authorization policy and budgets (Stage 2.2), second workflow `release_integrity_v1` (Stage 2.3), declarative plans (Stage 2.4), execution trust backends (Stage 2.5), offline/live benchmarks (Stage 2.6A/2.6B), and `1.0.0` operational maturity (Stage 2.7) remained subsequent roadmap stages.
