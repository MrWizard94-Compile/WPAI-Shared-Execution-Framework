# Stage 2.7 Handoff — Operational Maturity, Packaging, and End-to-End Stage 2 Closeout

- **Stages Completed:** 2.1, 2.2, 2.3, 2.4, 2.5, 2.6A, and 2.7 (building on accepted Stage 2.0 baseline `267a2610aa05ae352c8fd75e077c6191c0d519ac`)
- **Package Version:** `wpai-exec` `1.0.0` ([outputs/wpai-exec-stage-2.7.zip](../outputs/wpai-exec-stage-2.7.zip))
- **Governing WPAI Constitution:** `v6.25.0` / `8c5c2f48f0344f5e2dbbde265624704e4f891cc4` (verified byte-exact at invocation start)
- **Related Documents:** [Roadmap Revision 1.2](ROADMAP.md) · [Stage 2.0 Architecture](stage-2.0-architecture.md) · [Stages 2.1 & 2.2 Catalog and Policy](stage-2.1-2.2-catalog-and-policy.md) · [Stage 2.3 Second Workflow](stage-2.3-second-workflow.md) · [Stages 2.4 & 2.5 Plans and Backends](stage-2.4-2.5-plans-and-trust-boundaries.md) · [Stage 2.6A Benchmark Design](../outputs/stage-2.6a/design.md)

---

## 1. Starting Point and Governance Baseline

- **Repository baseline:** `main` and `origin/main` verified at `267a2610aa05ae352c8fd75e077c6191c0d519ac` (passing Stage 2.0-era GitHub Actions `Windows tests` run [`46340737040`](https://github.com/MrWizard94-Compile/WPAI-Shared-Execution-Framework/actions/runs/46340737040) across all `23` GitHub Actions job step records / `19` Stage 2.0-era YAML step entries executing `32` Python verification commands on Python `3.10.11` and `3.14.3`).
- **Pre-existing local work preserved:** untracked `outputs/stage-1.16/` (`historical.sha256` and `source-ledger.json`) remained untouched on disk and excluded from git staging.
- **Canonical WPAI Constitution & review-slot gate (`GOV-CHANGE-001`):** resolved live `MrWizard94-Compile/Agents-Constitution` `main` at `8c5c2f48f0344f5e2dbbde265624704e4f891cc4` (`v6.25.0`). Because the single review branch `codex/constitution-review` remained occupied by open [PR #54](https://github.com/MrWizard94-Compile/Agents-Constitution/pull/54) (`a9982fd67b2f6c9abd8f02b48dbf293ce1d46529`), the mandatory per-invocation Constitution improvement for this Stage 2.1–2.7 execution was validated offline on Python `3.10.11` and `3.14.3` against `8c5c2f48f0344f5e2dbbde265624704e4f891cc4` and recorded as **staged, not propagated** without overwriting PR #54.
- **Historical evidence preservation:** all 270 frozen files pinned by `outputs/stage-1.15/historical.sha256` (including `outputs/stage-0b-mcp-probe.zip`, `outputs/wpai-exec-stage-1.zip`, and `outputs/wpai-exec-stage-1.1.zip`) remained byte-identical. Zero live model or provider sessions executed (`live_provider_sessions = 0`, `authorized_now = 0`).

---

## 2. End-to-End Architectural Summary (Stages 2.1–2.7)

| Stage | Deliverables Implemented | Key Source Files |
|---|---|---|
| **2.1** | Versioned `WorkflowCatalog`, policy-filtered read-only workflow/operation discovery (zero handler execution on discovery), shared `invoke_public` facade across CLI and MCP stdio (`2025-06-18`, `2025-11-25`, `2026-07-28`), byte-exact `w1_compat` default MCP compatibility. | [execution_catalog.py](../work/wpai-exec/execution_catalog.py), [wpai_exec.py](../work/wpai-exec/wpai_exec.py) |
| **2.2** | Centralized `PolicyEngine`, sealed `TargetRegistry` (`internal`, `trackforge`, `sef_repository`), `PolicyProfile`s (`w1_compat`, `sef_readonly_v1`, `sef_local_offline_v1`), capability-union preflight, write-authority prohibition, process-local `HostResourceCeilings` (`cross_process_machine_wide = False`), and honest `CONTROL_CLASSIFICATIONS`. | [execution_policy.py](../work/wpai-exec/execution_policy.py), [execution_contracts.py](../work/wpai-exec/execution_contracts.py) |
| **2.3** | Shared primitive extraction (`shared_primitives.py`), 7 built-in W2 operations (`1.0.0`), 7-step `wpai.w2.release_integrity` (`1.0.0`) workflow (`release_integrity_v1`, 8-field `wpai.release_integrity.v1` contract), standalone `compute_independent_w2_oracle()`, and AST proof of zero workflow-specific core branches. | [release_integrity.py](../work/wpai-exec/release_integrity.py), [shared_primitives.py](../work/wpai-exec/shared_primitives.py), [repo_health.py](../work/wpai-exec/repo_health.py) |
| **2.4** | Closed `wpai.declarative_plan.v1` JSON parser (`<= 32 KiB`, `<= 32` steps), rejection of 25 script/shell/import/URL/path/retry escape keys, immutable `ValidatedDeclarativePlan` bound to canonical SHA-256 `plan_digest`, and post-validation caller-mutation immunity. | [declarative_plans.py](../work/wpai-exec/declarative_plans.py), [execution_core.py](../work/wpai-exec/execution_core.py) |
| **2.5** | Mandatory `BackendRegistry` step dispatch: Class A (`TrustedInProcessBackend`), Class B (`ManagedSubprocessBackend` with Win32 Job Objects, `CREATE_SUSPENDED` pre-resume assignment, `KILL_ON_JOB_CLOSE | ACTIVE_PROCESS`, bounded pipe drains, and `ActiveProcesses == 0` check), and Class C `NO-GO` refusal. | [execution_backends.py](../work/wpai-exec/execution_backends.py) |
| **2.6A** | Reproducible 18-pair (`ABBAAB`, `N = 6` per scenario) offline controlled benchmark across `w1_repo_health`, `w2_clean_release`, and `w2_planted_findings` with independent oracles, unmatched-pair guards, and provider/token metrics marked `"unavailable"` (`null`). Stage 2.6B remains `OPEN`. | [benchmark.py](../work/benchmarks/stage-2.6a/benchmark.py), [public_evidence.py](../work/benchmarks/stage-2.6a/public_evidence.py), [evidence.json](../outputs/stage-2.6a/evidence.json) |
| **2.7** | `wpai-exec` `1.0.0` clean `ExecutionHost.shutdown()`, zero retained completed-run contexts, redacted `wpai.execution_receipt.v1` receipts, deterministic [outputs/wpai-exec-stage-2.7.zip](../outputs/wpai-exec-stage-2.7.zip) verified from clean extraction, and updated CI + operator documentation. | [build_package.py](../work/wpai-exec/build_package.py), [README.md](../work/wpai-exec/README.md) |

---

## 3. Verification and Evidence Summary

### 1. Framework unit, policy, W2, declarative-plan, and backend suite (`58` tests)

Executed from `work/wpai-exec` with `-B -W error`:

- **Python `3.10.11`:** **58 tests PASS** (`OK`) — existing `test_repo_health.py` and `test_stdio.py` remained unmodified (`0` diff bytes) alongside `test_contracts_and_registry.py`, `test_workflow_and_scheduler.py`, `test_w1_workflow_and_security.py`, `test_catalog_policy_and_w2.py`, and `test_plans_and_trust_boundaries.py`.
- **Python `3.14.3`:** **58 tests PASS** (`OK`).

### 2. Stage 2.6A offline benchmark qualification (`18` paired replications)

Executed from repository root with `-B -W error`:

- `python -B -W error -m unittest discover -s work/benchmarks/stage-2.6a/tests -v` — **PASS** on Python `3.10.11` and `3.14.3`.
- `python -B -W error work/benchmarks/stage-2.6a/public_evidence.py` — **PASS** byte-for-byte on Python `3.10.11` and `3.14.3`, confirming caller tool-call consolidation (`24 -> 1` in W1; `7 -> 1` in W2 static and declarative arms), `1.0` oracle accuracy across all 18 pairs, `270` preserved historical files, and `0` live provider sessions (`Stage 2.6B` `OPEN`).

### 3. Deterministic Stage 2.7 package reproduction and clean-install verification

- `build_package.py` built [outputs/wpai-exec-stage-2.7.zip](../outputs/wpai-exec-stage-2.7.zip) (`20` archive members; `19` verified `MANIFEST.sha256` entries) byte-identically across Python `3.10.11` and Python `3.14.3` with SHA-256 `1f60785af846286511219ad50df32340161efd09617a81844bcd27bd96e2a1a7`.
- Extracted into an isolated clean directory outside the repository, verified every `MANIFEST.sha256` digest, passed all **58 tests** on both Python `3.10.11` and `3.14.3`, and executed CLI `catalog list`, `catalog inspect`, `plan --validate-only`, and live `release_integrity_v1 --target sef_repository --profile sef_local_offline_v1 --receipt` (`status == "OK"`, `verdict == "clean"`, `total_findings == 0`).

### 4. Hosted GitHub Actions exact-SHA CI verification

- Current `.github/workflows/tests.yml` defines **`21` YAML step entries** (`2` `- uses:` setup entries and `19` `- name:` verification entries executing `36` `python -B -W error` commands across `wpai-exec` `58` tests, Stages `1.2`–`1.15` including Low-Integrity witness Stages `1.6`/`1.8`/`1.9`/`1.10`, Stage `2.6A` offline benchmark qualification, and Stage `2.7` `build_package.py --verify` + `release_integrity_v1 --require-clean` checks). On `windows-2025`, GitHub Actions adds `4` generated lifecycle records (`Set up job`, `Post Run actions/setup-python`, `Post Run actions/checkout`, and `Complete job`), yielding **`25` GitHub Actions job step records** per Python matrix job (`Python 3.10.11` and `Python 3.14.3`).
- Verified `main` commits and hosted `Windows tests` runs:
  - **Stage 2.1–2.7 implementation commit:** `5f6975cd76f78fe32d036cd6f5dd6e4e3aac86c4` — passed GitHub Actions `Windows tests` run [`46391028150`](https://github.com/MrWizard94-Compile/WPAI-Shared-Execution-Framework/actions/runs/46391028150) across all `24` GitHub Actions job step records (`20` YAML-defined step entries prior to adding the Stage 2.7 package-verification YAML step) on `windows-2025` for both Python `3.10.11` (job `141753234150`) and Python `3.14.3` (job `141753234558`).
  - **Initial closeout commit:** `fdf54ff1b814b76c2d61d4c7b2461d1ce8b5a199` — passed GitHub Actions `Windows tests` run [`46435290697`](https://github.com/MrWizard94-Compile/WPAI-Shared-Execution-Framework/actions/runs/46435290697) across all `24` GitHub Actions job step records on Python `3.10.11` and `3.14.3`.
  - **Roadmap Revision 1.2 & CI package-verification synchronization commit:** `6c5e186d40c7515e58c45b3d2cfd88b40947e8c0` — passed GitHub Actions `Windows tests` run [`46446925150`](https://github.com/MrWizard94-Compile/WPAI-Shared-Execution-Framework/actions/runs/46446925150) across all `25` GitHub Actions job step records (`21` YAML-defined step entries + `4` generated lifecycle records) on `windows-2025` for both Python `3.10.11` (job `141946715904`) and Python `3.14.3` (job `141946716321`).
  - **Evidence-consistency documentation correction commit:** updates only `docs/stage-2.0-handoff.md` and `docs/stage-2.7-operational-maturity-handoff.md` and triggers its own exact-SHA `Windows tests` verification run over the unchanged `21`-YAML-entry (`25`-job-record) workflow.

---

## 4. Open Gates, Limitations, and Deferred Phase 3 Boundaries

1. **Stage 2.6B Live Matched Agent Benchmark (`OPEN`):** Requires independent qualification of a concrete agent-client/provider route (Stage 1.15 cached Antigravity ACP remains `NO-GO`) and explicit Human Director approval of exact routes, model versions, session counts, target data, and budget. No live token, turn, or cost savings claims are made.
2. **Process-Local Host Ceilings:** `HostResourceCeilings` govern a single `ExecutionHost` OS process (`cross_process_machine_wide = False`) and do not coordinate across separately spawned OS processes.
3. **Cooperative Class A Limits:** Python cannot safely pre-empt an arbitrary CPU-bound or unresponsive in-process thread; `ExecutionHost` reports `INCOMPLETE` and retains the step's reservation slot until the worker exits.
4. **Phase 3 Exclusions:** Write-capable operations, long-running/resumable persistent jobs, third-party Class C operation packages, native provider adapters, remote/distributed execution, and autonomous scheduling remain unimplemented behind separate future gates.
