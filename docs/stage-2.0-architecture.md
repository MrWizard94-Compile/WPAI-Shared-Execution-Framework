# Stage 2.0 Architecture — Reusable Execution Core and Composed W1 Workflow

- **Stage:** 2.0 (First implementation stage of Revision 1.1 Roadmap)
- **Package version:** `wpai-exec` `0.2.0`
- **Predecessor baseline:** `main` / `62f9854ef52800f6de9c8b823b9f0c0f8a1a9a13`
- **Governing WPAI Constitution:** `v6.25.0` / `8c5c2f48f0344f5e2dbbde265624704e4f891cc4`

---

## 1. Architectural Scope and Boundaries

Stage 2.0 evolves `work/wpai-exec` from a single monolithic `repo_health.py` script using five nested `ThreadPoolExecutor` (`batch()`) calls into a domain-neutral execution core hosting `wpai.w1.repo_health` (`1.0.0`) as a statically validated, deterministic workflow over twenty reusable built-in operations.

### Responsibility split

`Agent / Operator -> CLI or MCP Stdio Adapter -> ExecutionHost -> Workflow Plan -> Operation Handlers -> Host Process Service`

| Layer | File | Responsibility |
|---|---|---|
| Contracts & Registry | `work/wpai-exec/execution_contracts.py` | Versioned `OperationDescriptor`, `ResourceBounds`, `SerializationBounds`, closed JSON-compatible schema validation, bounded JSON parsing/serialization, sealed `OperationRegistry`. |
| Context, Scheduler & Runner | `work/wpai-exec/execution_core.py` | Run-scoped `ExecutionContext`, `ProcessLifecycleTracker`, `ExecutionHost` single scheduler, Kahn deterministic DAG compiler, typed input/optional-step bindings, run/step state machines, reservation accounting, `INCOMPLETE` cleanup verification. |
| W1 Operations, Process Profiles & Facade | `work/wpai-exec/repo_health.py` | Named `git` and `github_cli` subprocess environment profiles, context-bound `Reader`, twenty registered W1 operations (`1.0.0`), 27-step `wpai.w1.repo_health` (`1.0.0`) workflow DAG, `health()` public `wpai.repo_health.v1` compatibility facade. |
| CLI & MCP Adapters | `work/wpai-exec/wpai_exec.py` | CLI and dual-era MCP stdio (`2025-06-18`, `2025-11-25`, `2026-07-28`) adapters sharing the single process-local `HOST` (`ExecutionHost`) instance. |

### Explicit Stage 2.0 vs Stage 2.1–2.7 boundary

- **Implemented in Stage 2.0:** Internal `OperationDescriptor` and sealed `OperationRegistry`; bounded stdlib JSON-schema validation; single `ExecutionContext` and single `ExecutionHost` scheduler per SEF process; deterministic DAG preflight and topological execution; reservation retention and `INCOMPLETE` reporting; named `git`/`github_cli` environment allowlists; full W1 recomposition and legacy public facade preservation.
- **Deferred to Stages 2.1–2.7 (not implemented):** Public multi-workflow capability catalog and discovery API (Stage 2.1); generalized cross-workflow policy/capability engine (Stage 2.2); second production workflow (Stage 2.3); agent-submitted declarative workflow plans (Stage 2.4); OS/sandbox isolation backends for untrusted Class B/C operation code (Stage 2.5); fresh offline/live matched benchmarks (Stage 2.6A/2.6B); production installer/upgrade maturity (Stage 2.7).

---

## 2. Operation Contract and Bounded JSON Validation

Each registered operation is described by an immutable `OperationDescriptor`:

- **Identity:** `operation_id` (`[a-z][a-z0-9_.]*[a-z0-9]`) and exact SemVer `version` (`MAJOR.MINOR.PATCH`). Version ranges and implicit substitutions are rejected.
- **Closed schemas:** Both `input_schema` and `output_schema` must be closed root JSON objects (`"type": "object"`, `"additionalProperties": False`) validated with Python's standard library. Unknown fields, missing required fields, and invalid primitive types (including `bool` passed where `integer` is required) are rejected.
- **Bounded JSON data model (`SerializationBounds`):**
  - Default bounds: `max_bytes = 96 KiB` (per-operation input/output bounds override within host ceilings), `max_depth = 16`, `max_collection_items = 256`, `max_string_length = 65536`, `max_key_length = 128`.
  - Duplicate JSON object keys (`duplicate_json_key`), non-finite numbers (`NaN`, `Infinity`, `-Infinity`), cyclic containers (`cyclic_value`), and non-JSON Python objects (`set`, `tuple`, `bytes`, functions, custom classes) are rejected at parse, input, and output boundaries.
- **Access & trust honesty (`ResourceBounds`):**
  - `access_class` in `{"pure_transform", "read_only_local", "read_only_remote", "read_only_hybrid"}` (no write classes exist in Stage 2.0).
  - `capabilities` tuple and `target_scope` (`"trackforge"` or `"internal"`).
  - `trust_class = "trusted_builtin_in_process"` (Roadmap Class A), paired with explicit `enforcement_mode` (`"cooperative_in_process"` for pure transforms; `"cooperative_in_process_with_os_bounded_subprocess"` when `max_subprocesses > 0`). Dishonest combinations or untrusted classes are rejected at descriptor construction.
  - Explicit `error_behavior` (`"prerequisite_gate"`, `"fact_disposition"`, `"strict_fail"`), `cancellation_behavior`, and `evidence_behavior`.

---

## 3. Static Operation Registry

`OperationRegistry` holds only reviewed in-repository built-in descriptors and is sealed (`seal()`) during `ExecutionHost` construction:

- Rejects duplicate `operation_id` registrations, non-descriptor values, and any registration attempt after sealing.
- Resolves exact `(operation_id, version)` pairs; rejects unknown operations, mismatched versions, and range expressions.
- Exposes `catalog()` as a deterministic sorted tuple of detached metadata dicts with `handler` callables omitted. Discovery never executes operation code and never dynamically imports modules.

---

## 4. Shared Execution Context

Every admitted workflow run receives one `ExecutionContext` instance:

- **Identity & provenance:** `run_id`, `workflow_id`, `workflow_version`, `host_id`, immutable `caller_context`, `opened_at`, bounded `events` (max 256), bounded `evidence` (max 128), and run `measurements`.
- **Single monotonic deadline:** `started_monotonic` and `deadline_monotonic = started_monotonic + 24.0` (with injectable `clock` and `wall_clock` for deterministic testing). Operations cannot reset or extend the workflow deadline. Individual command timeouts (`4.0s`) are computed as `min(command_deadline, remaining_workflow_deadline)`.
- **Single cancellation signal:** Combines caller cancellation (`notifications/cancelled`, stdin EOF, broken pipe) with internal deadline expiry, recording the first `cancel_reason` and timestamp.
- **Host-mediated process service:** Context-bound `Reader` and `ProcessLifecycleTracker` tracking total subprocess launches against `WorkflowBudget.max_subprocesses` and tracking active child processes per step.

---

## 5. Single ExecutionHost, Scheduler, and Lifecycle Semantics

Each SEF process creates one authoritative `ExecutionHost` (`repo_health.HOST`, shared by `wpai_exec.py` CLI and `Stdio`). Ceilings (`max_active_runs = 1`, `max_active_steps = 6`) govern that process-local `ExecutionHost` instance and do not claim cross-process machine-wide coordination.

### Preflight and deterministic ordering

Before any worker or `Reader` is constructed (`VALIDATING`), `compile_workflow_plan` and `_execute_compiled_plan` validate:
1. Workflow identity, exact SemVer version, closed input/output schemas, initial input payload, and authorized target (`project == "trackforge"`).
2. Unique `step_id`s, exact operation versions in the sealed registry, capability/target subset compliance, and `max_active_steps <= host.max_active_steps`.
3. Existence and uniqueness of all `depends_on` edges, absence of self-loops or cycles, declaration of all `StepOutputRef`/`StepDispositionRef`/`StepCondition` step references, static input/output schema compatibility (with occurrence-typing null-narrowing for `FieldPresent`-guarded optional steps), and output contract alignment.
4. Deterministic topological order via Kahn's algorithm backed by a lexicographic `heapq` min-heap over `step_id`, making plan order, tie-breaking, and step-record ordering invariant under arbitrary permutations of step declarations.

### Run and step state machines

- **Run states:** `VALIDATING` -> `REFUSED` (zero steps started) or `PLANNED` -> `ADMITTED` -> `RUNNING` -> (`CANCELLING` ->) `FINALIZING` -> `SUCCEEDED` | `PARTIAL` | `FAILED` | `CANCELLED` | `INCOMPLETE`.
- **Step states:** `PENDING`, `READY`, `RUNNING`, `SUCCEEDED`, `FAILED`, `BLOCKED`, `SKIPPED`, `CANCELLED`, `INCOMPLETE`.
- **No nested pools:** Production modules contain zero `ThreadPoolExecutor` or `ProcessPoolExecutor` usage. Thread-local host guards reject any nested `execute_workflow` / `execute_definition` call from inside an active step worker.
- **Reservation truth and `INCOMPLETE` precedence:**
  - Every dispatched step acquires a `StepReservation` on `ExecutionHost` before `Thread.start()`. If `Thread.start()` fails (`RuntimeError`), the reservation is released immediately once and the step becomes `FAILED` (`startup_failure`).
  - Once started, a `StepReservation` is released **only** inside that worker thread's `finally` block and **only** if no unverified child process remains alive for that step, guarded by a boolean latch for exact-once release.
  - On cancellation or deadline expiry, the scheduler enters `CANCELLING`, marks `PENDING`/`READY` steps `CANCELLED`, signals active work, and waits up to bounded `cleanup_grace_seconds`. If an in-process worker thread or child process/pipe pump remains alive after grace, or if a cleanup callback raises an exception (after all callbacks are independently attempted in LIFO order), the run finishes as `INCOMPLETE`. Still-running steps remain `INCOMPLETE` and retain both their `StepReservation` and `RunReservation` on `ExecutionHost` until the worker actually exits.

---

## 6. W1 Workflow DAG (`wpai.w1.repo_health` `1.0.0`)

The W1 workflow composes **20 built-in operations** across **27 static DAG steps** (reusing `github_branch_ref`, `github_workflow_runs`, `github_check_runs`, `github_commit_statuses`, `commit_divergence`, and `github_run_jobs` across multiple steps without duplicating any Git or GitHub subprocess calls):

~~~mermaid
flowchart TD
    IN["Workflow Input: project=trackforge"] --> S01["s01_local_identity"]
    IN --> S02["s02_remote_identity"]

    S01 --> S03["s03_local_head"]
    S01 --> S04["s04_local_worktree"]
    S01 --> S05["s05_local_refs"]
    S01 --> S06["s06_local_main"]
    S03 --> S12["s12_local_commits"]

    S02 --> S07["s07_remote_main"]
    S02 --> S08["s08_live_refs"]
    S02 --> S09["s09_open_pulls"]
    S02 --> S10["s10_workflows"]
    S02 --> S11["s11_runs_main"]

    S07 --> S13["s13_remote_commits"]
    S07 --> S14["s14_checks_main"]
    S07 --> S15["s15_statuses_main"]

    S06 --> S16["s16_local_main_divergence"]
    S07 --> S16

    S03 --> S17["s17_active_divergence (optional: head!=local_main)"]
    S06 -.settled.-> S17
    S07 --> S17

    S02 --> S18["s18_runs_active (optional: branch!=main)"]
    S03 --> S18

    S02 --> S19["s19_remote_active (optional: branch!=main & live_refs truncated)"]
    S03 --> S19
    S08 --> S19

    S03 --> S20["s20_resolve_active_target (optional: branch!=main)"]
    S08 --> S20
    S19 -.settled.-> S20
    S07 -.settled.-> S20

    S20 --> S21["s21_checks_active (optional: checkable_sha present)"]
    S20 --> S22["s22_statuses_active (optional: checkable_sha present)"]

    S11 --> S23["s23_plan_failed_jobs"]
    S18 -.settled.-> S23
    S23 --> S24["s24_failed_jobs_0 (optional)"]
    S23 --> S25["s25_failed_jobs_1 (optional)"]
    S23 --> S26["s26_failed_jobs_2 (optional)"]

    S04 & S05 & S08 & S09 & S10 & S12 & S13 & S14 & S15 & S16 & S17 & S21 & S22 & S24 & S25 & S26 -.settled.-> S27["s27_reconcile_report (12 W1 fields)"]
~~~

### Key W1 dependency and failure invariants

1. **Independent identity gates:** `s01_local_identity` and `s02_remote_identity` use `error_behavior="prerequisite_gate"`. If `s01_local_identity` fails (`PrerequisiteUnavailableError`), all local steps (`s03`–`s06`, `s12`, `s16`–`s22`) transition to `BLOCKED` without launching Git children, while `s02_remote_identity` and all remote steps (`s07`–`s11`, `s13`–`s15`, `s23`–`s26`) still execute. Conversely, `s02_remote_identity` failure blocks only remote-dependent steps while local Git steps complete.
2. **Active-branch and truncated-sample fallback:** When `branch` is `None` or `"main"`, `s18`–`s22` are `SKIPPED`. On a non-`main` branch, `s19_remote_active` runs only when `s08_live_refs` was unavailable or truncated; if `s19_remote_active` fails to resolve the branch SHA, `s20_resolve_active_target` fails with `active_remote_sha`, blocking `s21`/`s22` and projecting `active_remote_sha_unavailable` into `10_applicable_actions`. When the resolved active SHA equals `remote_main`, `s21`/`s22` are `SKIPPED`.
3. **Scheduler-managed job lookups:** `s23_plan_failed_jobs` selects up to three unique failed workflow run IDs across `runs_main` and `runs_active`; `s24`–`s26` execute under the single scheduler, and any fourth or later failed run ID is recorded as `jobs:<id>` in `11_failed_checks.value.incomplete`.
4. **Expected unavailability vs unexpected fault:** Leaf source unavailability returns a typed W1 `fact` (`status="unavailable"`). Prerequisite gate unavailability blocks dependents and yields a `PARTIAL` workflow run that still projects all twelve W1 fields (`status="OK"` at the legacy W1 envelope). Any unexpected exception or output-schema failure blocks `s27_reconcile_report` (`mode="settled"` rejects non-`prerequisite_unavailable` `FAILED` steps), preventing silent conversion into `OK` and returning generic `UNAVAILABLE` (`acquisition_error`) at the public boundary.

---

## 7. Process Environment Profiles and Compatibility Facade

### Named subprocess environment profiles

`Reader` resolves absolute executable paths for `git` and `gh`, disables implicit shells, caps stdout at `512 KiB`, enforces `min(4s, remaining_workflow_deadline)`, and constructs child environments from named allowlists (`ENV_PROFILES`):

- **`git` profile (`git_environment`):** Allowlists only `SYSTEMROOT`, `SYSTEMDRIVE`, `WINDIR`, `COMSPEC`, `OS`, `PATH`, `PATHEXT`, `TEMP`, `TMP`, `TMPDIR`, then sets `GIT_OPTIONAL_LOCKS=0`, `GIT_TERMINAL_PROMPT=0`, `GIT_NO_LAZY_FETCH=1`, `GIT_NO_REPLACE_OBJECTS=1`, `GIT_CONFIG_NOSYSTEM=1`, `GIT_CONFIG_GLOBAL=os.devnull`, and `LC_ALL=C`. Excludes `GH_TOKEN`, `GITHUB_TOKEN`, `GH_CONFIG_DIR`, `APPDATA`, `USERPROFILE`, `GIT_*`, and unrelated host secrets.
- **`github_cli` profile (`github_environment`):** Allowlists OS execution variables, Windows/POSIX profile and XDG paths required by `gh` (`APPDATA`, `LOCALAPPDATA`, `USERPROFILE`, `HOMEDRIVE`, `HOMEPATH`, `HOME`, `USER`, `LOGNAME`, `USERNAME`, `USERDOMAIN`, `XDG_CONFIG_HOME`, `XDG_DATA_HOME`, `XDG_STATE_HOME`), standard TLS/proxy variables (`SSL_CERT_FILE`, `SSL_CERT_DIR`, `HTTP_PROXY`, `HTTPS_PROXY`, `NO_PROXY`), and `GH_CONFIG_DIR` / `GH_TOKEN` / `GITHUB_TOKEN` when present in the host environment; sets `GH_PROMPT_DISABLED=1`, `GH_NO_UPDATE_NOTIFIER=1`, `GH_NO_EXTENSION_UPDATE_NOTIFIER=1`, `GH_PAGER=""`, `NO_COLOR=1`, and strips `GH_DEBUG`. Unrelated tokens (e.g., `HF_TOKEN`, `ANTIGRAVITY_*`) are excluded. Secret values are never logged or recorded in receipts.

### Public compatibility facade

`repo_health.health()` and `wpai_exec.py` preserve the exact Stage 1.1 public surface:
- CLI `wpai_exec.py repo_health_v1 --project trackforge` (exit `0` on `OK`, exit `2` otherwise).
- MCP stdio `wpai_exec.py stdio` across `2025-06-18`, `2025-11-25`, and `2026-07-28`, preserving single-active-call `-32000` busy rejection, `notifications/cancelled`, text/structured parity, `96 KiB` output cap (`field_size_limit`), and stdin-EOF / broken-stdout shutdown.
- Internal run/step lifecycle states (`PLANNED`, `ADMITTED`, `PARTIAL`, `INCOMPLETE`, etc.) remain inside `WorkflowRunResult` and do not leak into or alter the `wpai.repo_health.v1` public schema.
