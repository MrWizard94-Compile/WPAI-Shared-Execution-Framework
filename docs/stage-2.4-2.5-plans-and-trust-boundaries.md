# Stages 2.4 & 2.5 — Declarative Workflow Plans and Execution Trust Boundaries

- **Stages:** 2.4 (Agent-authored declarative workflow plans) and 2.5 (Execution trust boundaries and backend qualification)
- **Modules:** [declarative_plans.py](../work/wpai-exec/declarative_plans.py), [execution_backends.py](../work/wpai-exec/execution_backends.py), [execution_contracts.py](../work/wpai-exec/execution_contracts.py), [execution_core.py](../work/wpai-exec/execution_core.py)
- **Related Documents:** [Roadmap Revision 1.2](ROADMAP.md) · [Stages 2.1 & 2.2 Catalog and Policy](stage-2.1-2.2-catalog-and-policy.md) · [Stage 2.3 Second Workflow](stage-2.3-second-workflow.md)

---

## 1. Stage 2.4 — Data-Only Declarative Workflow Plans (`wpai.declarative_plan.v1`)

`declarative_plans.py` ([declarative_plans.py](../work/wpai-exec/declarative_plans.py)) allows an AI agent or CLI caller to compose approved registered operations into a custom DAG without prewriting a dedicated Python workflow, while keeping SEF in complete control of validation, authorization, scheduling, and bounds.

### Closed data-only grammar and escape rejection

- **Bounded input (`PLAN_PARSE_BOUNDS`):** Plans must be valid UTF-8 JSON objects `<= 32 KiB`, nesting depth `<= 14`, collection items `<= 128`, and `1..32` steps (`MAX_DECLARATIVE_STEPS = 32`), rejecting duplicate keys and non-finite numbers.
- **Zero executable content:** `_check_closed_keys` enforces closed key sets at root, budget, step, dependency, binding, and condition levels, explicitly flagging `forbidden_executable_field` on any script/escape key (`script`, `code`, `python`, `shell`, `command`, `bash`, `pwsh`, `powershell`, `eval`, `exec`, `import`, `import_path`, `module`, `callable`, `handler`, `executable`, `cwd`, `working_directory`, `env`, `environment`, `url`, `endpoint`, `path`, `retry`, `retries`).
- **Typed bindings & conditions only:** Step inputs support only `literal`, `workflow_input`, `step_output`, and `step_disposition`. Optional step guards support only `field_present`, `field_absent`, `field_equals`, `field_not_equals`, `all_of`, and `any_of`.

### Immutable `ValidatedDeclarativePlan` and `plan_digest`

`validate_declarative_plan(raw_plan, host=..., policy=...)` compiles the plan through the exact same `compile_workflow_plan(...)` Kahn + `heapq` compiler and `PolicyEngine.authorize_compiled_plan(...)` gate as static workflows:

1. Deep-copies all schemas, steps, bindings, and literal payloads into frozen structures (`CompiledWorkflowPlan`) and computes a canonical SHA-256 `plan_digest` over the normalized plan specification.
2. Mutating the caller's Python dictionary after `validate_declarative_plan(...)` has zero effect on `execute_declarative_plan(...)`.
3. `ExecutionHost.execute_definition(..., expected_plan_digest=...)` verifies `compiled.plan_digest == expected_plan_digest` immediately before admission and refuses (`plan_digest_mismatch`) with zero step starts if tampered.

---

## 2. Stage 2.5 — Execution Trust Classes and Backend Qualification

Every step admitted by `ExecutionHost` is routed through `BackendRegistry` ([execution_backends.py](../work/wpai-exec/execution_backends.py)); `execution_core.py` never calls `descriptor.handler` directly.

### Trust classes and enforcement honesty

| Trust Class | Descriptor Value | Backend | Qualified Scope & Enforced Controls | Unenforced / Cooperative Limits |
|---|---|---|---|---|
| **Class A — Trusted built-in in-process** | `class_a_trusted_in_process` / `trusted_builtin_in_process` | `TrustedInProcessBackend` | Reviewed in-repo Python handlers; host-mediated schema, byte, reservation, and subprocess counters. | Runs in host Python interpreter; cancellation/deadlines are cooperative (`ctx.cancelled`); unverified hung threads report `INCOMPLETE` and hold their slot. Cannot enforce `hard_cpu_kill`, `hard_memory_limit`, or `filesystem_sandbox`. |
| **Class B — Constrained subprocess** | `class_b_constrained_subprocess` | `ManagedSubprocessBackend` | Approved resolved executable (`shutil.which`), shell-free `argv` (`shell=False`), explicit `cwd`, named allowlist `env`, bounded pipe-drain threads (`<= 512 KiB`), and OS-enforced process-tree termination. | Does not provide filesystem virtualization or arbitrary third-party sandboxing; refuses `hard_memory_limit` and `filesystem_sandbox`. |
| **Class C — Untrusted third-party code** | `class_c_untrusted_third_party` / `untrusted_third_party` | **NONE (`NO-GO`)** | **Excluded.** Deterministically refused at descriptor creation, `PolicyProfile`, `PolicyEngine`, and `BackendRegistry` (`untrusted_code_not_qualified`). | Requires a separately designed and OS-qualified isolation boundary in a future phase before admission. |

### Windows Job Object lifecycle for Class B (`ManagedSubprocessBackend`)

On Windows (`os.name == "nt"`), `run_managed_subprocess(...)` enforces strict process-tree ownership and verified cleanup rather than relying on parent PID disappearance:

1. **Suspended spawn & Job assignment before resume:** Spawns the child with `CREATE_NO_WINDOW | CREATE_SUSPENDED` (`0x08000004`), creates an unnamed Win32 Job Object (`CreateJobObjectW`), configures `JOB_OBJECT_EXTENDED_LIMIT_INFORMATION` with `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE | JOB_OBJECT_LIMIT_ACTIVE_PROCESS` (`ActiveProcessLimit = max_process_tree_size`), calls `AssignProcessToJobObject` while the child's primary thread is still suspended (preventing any pre-assignment grandchild escape race), and only then resumes the child via `ntdll.NtResumeProcess`.
2. **Bounded I/O drain:** Dedicated daemon helper threads drain `stdout` and `stderr` up to `max_stdout_bytes` / `max_stderr_bytes` (`<= 512 KiB`) so verbose children cannot deadlock OS pipe buffers.
3. **Timeout/cancellation & `ActiveProcesses == 0` proof:** On command deadline, workflow deadline, or `ctx.cancelled`, `_WindowsJobGuard.terminate_and_verify(...)` invokes `TerminateJobObject(handle, 1)`, waits on the child process handle (`WaitForSingleObject`), polls `QueryInformationJobObject(JobObjectBasicAccountingInformation)` until `ActiveProcesses == 0`, and closes handles. If any descendant process or pipe thread remains alive past `shutdown_grace_seconds`, `verified_tree_cleanup` is `False` and the workflow step transitions to `INCOMPLETE` rather than falsely claiming clean cancellation.
