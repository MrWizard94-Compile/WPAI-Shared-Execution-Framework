# WPAI Execution Framework 1.0.0

`work/wpai-exec` (`1.0.0`) is the Windows-local, provider-neutral execution layer of the **WPAI Shared Execution Framework (SEF)** completing Stages 2.0 through 2.7 of the [End-to-End Development Roadmap](../../docs/ROADMAP.md).

It enables AI agents and human operators to discover approved read-only capabilities, invoke versioned static workflows (`repo_health_v1`, `release_integrity_v1`), or submit data-only declarative plans (`wpai.declarative_plan.v1`) over shared CLI and MCP stdio (`2025-06-18`, `2025-11-25`, `2026-07-28`) adapters—backed by centralized policy preflight, deterministic DAG scheduling, explicit Class A / Class B trust backends, bounded JSON validation, and redacted execution receipts.

---

## 1. Architecture and Responsibility Boundaries

`Agent / Operator -> CLI or MCP Stdio Adapter -> WorkflowCatalog -> ExecutionHost (PolicyEngine + Scheduler + BackendRegistry) -> Operations -> Approved Read-Only Resources`

| Module | Responsibility |
|---|---|
| `execution_contracts.py` | Versioned `OperationDescriptor`, `ResourceBounds`, `SerializationBounds`, `TRUST_CLASSES`, `CONTROL_CLASSIFICATIONS`, `DATA_CLASSES`, closed stdlib JSON-schema validation, duplicate-key / non-finite-float rejection, and sealed `OperationRegistry`. |
| `execution_policy.py` | `TargetDescriptor`, sealed `TargetRegistry` (`internal`, `trackforge`, `sef_repository`), `PolicyProfile` (`w1_compat`, `sef_readonly_v1`, `sef_local_offline_v1`), write-capability prohibition, union scope computation, and `HostResourceCeilings` (`process_local_execution_host_instance`). |
| `execution_backends.py` | Mandatory step dispatch via `BackendRegistry`: `TrustedInProcessBackend` (Class A), `ManagedSubprocessBackend` (Class B with Win32 Job Objects, `CREATE_SUSPENDED` pre-resume assignment, `KILL_ON_JOB_CLOSE | ACTIVE_PROCESS`, bounded pipe drains, `ActiveProcesses == 0` check), and explicit `NO-GO` refusal of Class C untrusted code. |
| `execution_core.py` | Run-scoped `ExecutionContext`, `ProcessLifecycleTracker`, immutable `CompiledWorkflowPlan` with canonical SHA-256 `plan_digest`, Kahn + `heapq` deterministic DAG scheduler, `ExecutionHost.shutdown()`, zero retained post-run contexts, and redacted `wpai.execution_receipt.v1` receipts. |
| `declarative_plans.py` | Closed `wpai.declarative_plan.v1` JSON parser (`<= 32 KiB`, `<= 32` steps), rejection of 25 script/shell/import/URL/path/retry escape keys, immutable `ValidatedDeclarativePlan`, and `plan_digest` enforcement. |
| `execution_catalog.py` | Versioned `WorkflowCatalogEntry`, policy-filtered read-only `WorkflowCatalog` (`list_workflows`, `list_operations`, `inspect_capability`, `mcp_tools_list`), and shared `invoke_public` adapter facade. |
| `shared_primitives.py` | Reusable W1/W2 fact envelopes, display sanitization, porcelain v2 parser, and named `git` / `github_cli` / `minimal` subprocess environment allowlists. |
| `repo_health.py` | 20 built-in W1 operations (`1.0.0`), 27-step `wpai.w1.repo_health` (`1.0.0`) workflow, `Reader` acquisition helper, `create_execution_host()`, and legacy `health()` facade. |
| `release_integrity.py` | 7 built-in W2 operations (`1.0.0`), 7-step `wpai.w2.release_integrity` (`1.0.0`) workflow (`wpai.release_integrity.v1`, 8 fields), and standalone `compute_independent_w2_oracle()`. |
| `wpai_exec.py` | Unified local CLI and MCP stdio (`1.0.0`) adapters sharing `HOST` and `CATALOG`. |
| `build_package.py` | Deterministic `ZIP_STORED` release builder emitting `MANIFEST.sha256` with zero external dependencies. |

---

## 2. Supported Platform and Interpreter Matrix

- **Operating System:** Windows 10 / Windows 11 / Windows Server 2025 (`x64`, `os.name == "nt"` required for Win32 Job Object Class B process-tree enforcement; pure Class A operations and portable tests also run on standard Python POSIX hosts; Class B explicitly refuses Linux, macOS and other unsupported platforms before reservation or launch. S2a supervises stdin asynchronously, terminates descendants after root exit, and verifies cleanup after failed attachment; S2b adds mandatory per-job aggregate committed-memory caps (32–512 MiB, default 512 MiB) and active-process limits (1–64, default 8), verified by kernel readback. These are not RSS, host-wide limits or Linux qualification).
- **Python Interpreters:** CPython `3.10.11` through `3.14.3` (standard library only; **zero** third-party PyPI dependencies).
- **Optional External Binaries (resolved from trusted `PATH`):**
  - `git` (Git for Windows) — required for live W1 local repository inspection and W2 `02_git_worktree_posture`.
  - `gh` (GitHub CLI, authenticated read-only) — required only for live `repo_health_v1` remote GitHub metadata reads against `MrWizard94-Compile/TrackForge`. Not required for `release_integrity_v1`, `sef_local_offline_v1`, or the test suite.

---

## 3. Clean Installation, Verification, and Upgrade Guide

### Clean installation from `wpai-exec-s3f1.zip`

1. Verify the SHA-256 digest of `outputs/wpai-exec-s3f1.zip` before extraction. The S2c4 and Stage 2.7 archives are historical and must not be used for current Class B admission.
2. Extract the archive into a clean target directory (for example `C:\WPAI\Tools\wpai-exec-1.0.0`). All files extract under `wpai-exec\`.
3. Verify embedded file integrity from PowerShell inside `wpai-exec\`:
   ```powershell
   Get-Content .\MANIFEST.sha256 | ForEach-Object {
     $expected, $rel = $_ -split '  ', 2
     $actual = (Get-FileHash -Algorithm SHA256 -LiteralPath $rel).Hash.ToLowerInvariant()
     if ($actual -ne $expected) { throw "Digest mismatch: $rel" }
   }
   ```
4. Run the self-contained verification suite on Windows (requires no private checkout, network access, or credentials):
   ```powershell
   py -3.10 -B -W error -m unittest discover -s tests -v
   ```

### Upgrade procedure (`0.1.x` / `0.2.0` -> `1.0.0`)

1. Stop any running `wpai_exec.py stdio` client processes cleanly (closing `stdin` triggers `ExecutionHost.shutdown()`).
2. Extract `1.0.0` into a new versioned directory rather than overwriting an existing directory in place, then update the MCP client `args` path to the new `wpai_exec.py`.
3. **Compatibility guarantees:** Default `wpai_exec.py stdio` retains the `w1_compat` profile (`tools/list` exposes `repo_health_v1` identically to `0.1.1` / `0.2.0`). Opt into multi-workflow and declarative-plan discovery explicitly by passing `--profile sef_readonly_v1` or `--profile sef_local_offline_v1`.

---

## 4. CLI and MCP Stdio Usage

### CLI commands (run from `work/wpai-exec`)

```powershell
# List authorized workflows (and operations) under a policy profile
py -3.10 -B .\wpai_exec.py catalog list --profile sef_readonly_v1 --include-operations

# Inspect full schema, capabilities, budgets, and control honesty for a workflow
py -3.10 -B .\wpai_exec.py catalog inspect release_integrity_v1 --profile sef_local_offline_v1

# Execute W1 TrackForge repository health check (compatibility command)
py -3.10 -B .\wpai_exec.py repo_health_v1 --project trackforge

# Execute W2 offline release integrity audit with redacted execution receipt (and optional --require-clean gate)
py -3.10 -B .\wpai_exec.py release_integrity_v1 --target sef_repository --profile sef_local_offline_v1 --receipt --require-clean

# Validate or execute a data-only declarative workflow plan (wpai.declarative_plan.v1)
py -3.10 -B .\wpai_exec.py plan --validate-only --plan-json @my_plan.json --profile sef_local_offline_v1
py -3.10 -B .\wpai_exec.py plan --execute --plan-json @my_plan.json --input-json "{\"target\":\"sef_repository\"}" --receipt
```

### MCP stdio configuration

```toml
[mcp_servers.wpai_exec]
command = 'C:\Path\To\python.exe'
args = ['-B', 'C:\Path\To\wpai_exec.py', 'stdio', '--profile', 'sef_readonly_v1']
startup_timeout_sec = 10
tool_timeout_sec = 30
```

Supports MCP protocol versions `2025-06-18`, `2025-11-25`, and `2026-07-28` (`initialize` + `notifications/initialized` for 2025 clients; capability/version request metadata and `server/discover` for July 2026 clients).

---

## 5. Authoring Operations, Workflows, and Versioning Rules

### Authoring a built-in operation

1. Define closed JSON object schemas (`"type": "object"`, `"additionalProperties": False`) for inputs and outputs.
2. Choose the narrowest `access_class`, `capabilities`, `target_scope` (must exist in `TargetRegistry`), `data_class`, and `ResourceBounds` (`class_a_trusted_in_process` for pure/in-process work; `class_b_constrained_subprocess` via `run_managed_subprocess` for external child binaries).
3. Accept `(ctx: ExecutionContext, inputs: dict[str, Any]) -> dict[str, Any]`. Never spawn `ThreadPoolExecutor` / `ProcessPoolExecutor` inside handlers, never copy raw `os.environ`, and check `ctx.cancelled` at loop boundaries.
4. Register the `OperationDescriptor` in `create_execution_host()` before `registry.seal()`.

### Contract compatibility and SemVer rules

- Every operation, workflow, and public wire contract carries an explicit SemVer (`MAJOR.MINOR.PATCH`) or `vN` contract tag.
- Adding required input fields, removing output fields, changing field types/semantics, or widening required capabilities requires a **major** version bump and deliberate consumer migration.
- Unknown fields are rejected at parse/validation boundaries (`additionalProperties: False`) so undeclared fields never silently acquire meaning.

---

## 6. Policy Profiles, Trust Classes, Failure, Cancellation, and Receipts

- **Policy Profiles:** `w1_compat` (default legacy MCP surface; `repo_health_v1` only), `sef_readonly_v1` (W1 + W2 + declarative plans), and `sef_local_offline_v1` (offline local reads only; remote GitHub capabilities denied).
- **Trust Classes:** Class A (`TrustedInProcessBackend`, cooperative Python cancellation/deadlines), Class B (`ManagedSubprocessBackend`, Win32 Job Object hard tree kill + `ActiveProcesses == 0` proof + named env allowlists), and Class C (`untrusted_third_party`, **NO-GO / refused**).
- **Run Lifecycle & Recovery:** `VALIDATING -> REFUSED` (zero step starts) or `PLANNED -> ADMITTED -> RUNNING -> (CANCELLING ->) FINALIZING -> SUCCEEDED | PARTIAL | FAILED | CANCELLED | INCOMPLETE`.
  - Step failures block dependent steps (`BLOCKED`) while independent branches finish cleanly.
  - `CANCELLED` is reported **only** when all active workers and child processes are verified terminal within grace. If an in-process Class A thread or child cleanup remains unverified, the run reports `INCOMPLETE` and holds its active reservation slot until actual termination.
  - `ExecutionHost` retains zero completed run state (`_live_contexts` is cleared in `finally`), allowing repeatable re-entry after failed runs, and `ExecutionHost.shutdown()` blocks new admissions while cancelling active runs.
- **Execution Receipts & Redaction (`wpai.execution_receipt.v1`):** Passing `--receipt` (or `"include_receipt": true`) attaches run/step IDs, `plan_digest`, policy profile, step states/durations, process counts, and redacted bounded events (`<= 256` events). Environment values, tokens (`*TOKEN*`, `*SECRET*`, `*KEY*`, `*PASSWORD*`, `*CREDENTIAL*`, `*AUTH*`), and raw file contents are never emitted in receipts.

---

## 7. Reproduction Commands and Known Limitations

```powershell
# Unit, integration, policy, declarative-plan, and Job-Object backend suite (58 tests)
py -3.10 -B -W error -m unittest discover -s tests -v
py -3.14 -B -W error -m unittest discover -s tests -v

# Build and verify deterministic Stage 2.7 package (do NOT overwrite frozen stage-1*.zip archives)
py -3.10 -B -W error build_package.py --output ..\..\outputs\wpai-exec-s3f1.zip
py -3.10 -B -W error build_package.py --verify ..\..\outputs\wpai-exec-s3f1.zip
```

### Known limitations and deferred Phase 3 gates

1. **Process-local host ceilings:** `HostResourceCeilings` govern one `ExecutionHost` OS process and do not aggregate across separately launched OS processes.
2. **Stage 2.6B live provider benchmark (`OPEN`):** Offline framework qualification (`Stage 2.6A`) is complete, but live LLM/provider agent benchmarking remains separately gated (`live_provider_sessions = 0`, `authorized_now = 0`; Stage 1.15 cached ACP route remains `NO-GO`). No live token/cost savings claims are made.
3. **Phase 3 exclusions:** Write-capable operations, persistent/resumable background jobs, third-party operation packages (Class C), remote/distributed workers, and autonomous scheduling are out of scope and unimplemented.
4. **Stage 0C historical note:** The deferred Claude Code compatibility check against unchanged `wpai.probe.v1` (`d0e4a3e01218720002ebbf5d668972634c9f5726f8dec04f353eae4023357770`) remains open until separately authorized.
