# Stages 2.1 & 2.2 — Capability Catalog, Provider-Neutral Adapters, and Policy Governance

- **Stages:** 2.1 (Capability catalog and provider-neutral adapters) and 2.2 (Authorization policy, capability scopes, and resource governance)
- **Modules:** [execution_catalog.py](../work/wpai-exec/execution_catalog.py), [execution_policy.py](../work/wpai-exec/execution_policy.py), [execution_core.py](../work/wpai-exec/execution_core.py), [wpai_exec.py](../work/wpai-exec/wpai_exec.py)
- **Related Documents:** [Roadmap Revision 1.1](ROADMAP.md) · [Stage 2.0 Architecture](stage-2.0-architecture.md) · [Stage 2.7 Operational Handoff](stage-2.7-operational-maturity-handoff.md)

---

## 1. Stage 2.1 — Versioned Workflow Catalog and Shared Adapter Facade

`WorkflowCatalog` ([execution_catalog.py](../work/wpai-exec/execution_catalog.py)) provides a single read-only discovery and invocation layer shared identically by the local CLI and the MCP stdio server ([wpai_exec.py](../work/wpai-exec/wpai_exec.py)). Neither CLI nor `Stdio` contains workflow-specific execution logic.

### Catalog entries and read-only discovery

Each public workflow is registered via an immutable `WorkflowCatalogEntry` binding a stable public tool name (`repo_health_v1`, `release_integrity_v1`) to an exact compiled `(workflow_id, version)` in `ExecutionHost`, its contract identifier, bounded input/output JSON schemas, limitations, and optional compatibility projector.

- **Policy-filtered visibility:** `list_workflows(policy=...)`, `list_operations(policy=...)`, `inspect_capability(name, policy=...)`, and `mcp_tools_list(policy=...)` expose only capabilities whose full step union (`capabilities`, `targets`, `data_classes`, `trust_classes`, and `budgets`) satisfies the caller's `PolicyProfile` and `HostResourceCeilings`.
- **Zero execution on discovery:** Discovery inspects static `OperationDescriptor` and `CompiledWorkflowPlan` metadata only. No operation handler, `Reader`, or child process is constructed or invoked during catalog listing or capability inspection.
- **Bounded, deterministic responses:** Entries are sorted lexicographically by `public_name` / `operation_id` and verified against `CATALOG_BOUNDS` (`96 KiB`) before return.

### Unified CLI and MCP stdio invocation

Both adapters route every execution request through `WorkflowCatalog.invoke_public(...)`:

- **CLI subcommands:**
  - `wpai_exec.py catalog list [--include-operations] [--profile <id>]`
  - `wpai_exec.py catalog inspect <workflow_or_tool> [--profile <id>]`
  - `wpai_exec.py invoke <workflow_or_tool> [--input-json <json|@file>] [--profile <id>] [--receipt]`
  - `wpai_exec.py repo_health_v1 --project trackforge [--receipt]`
  - `wpai_exec.py release_integrity_v1 [--target sef_repository] [--profile <id>] [--receipt]`
- **MCP stdio (`2025-06-18`, `2025-11-25`, `2026-07-28`):**
  - Default `wpai_exec.py stdio` uses `w1_compat`, preserving byte-exact `[TOOL_SPEC]` (`repo_health_v1`) discovery compatibility for legacy Stage 1.1 clients.
  - `wpai_exec.py stdio --profile sef_readonly_v1` exposes `release_integrity_v1`, `repo_health_v1`, and `sef_submit_plan_v1` across all three MCP protocol eras with semantically identical refusal, cancellation, timeout, partial, and structured-output mappings.
  - `wpai_exec.py stdio --profile sef_local_offline_v1` exposes `release_integrity_v1` and `sef_submit_plan_v1` while filtering out `repo_health_v1` because remote GitHub capabilities are denied under offline policy.

---

## 2. Stage 2.2 — Centralized Policy Engine, Capability Scopes, and Budgets

`PolicyEngine` ([execution_policy.py](../work/wpai-exec/execution_policy.py)) enforces authorization and resource ceilings at preflight inside `ExecutionHost` before any worker thread, backend reservation, or child process starts.

### Explicit capability, target, and data-class model

1. **Read-only capability taxonomy:** Distinguishes pure in-memory transforms (`transform.pure`, `evidence.project`), local filesystem and Git reads (`local.fs.read`, `local.git.read`, `git.read.trackforge`), remote GitHub metadata reads (`remote.github.read`, `github.read.trackforge`), and host-mediated subprocess profiles (`process.git.exec`, `process.gh.exec`, `process.python_helper.exec`). Any capability matching mutation prefixes/suffixes (`*.write`, `*.delete`, `*.mutate`, `*.admin`, `network.raw`, `shell.*`) is rejected by `is_prohibited_capability(...)`.
2. **Sealed `TargetRegistry`:** Permits only fixed, reviewed read-only target descriptors (`internal`, `trackforge`, and `sef_repository`). Callers cannot pass arbitrary filesystem paths, repository slugs, URLs, or executable names; operations resolve paths strictly via `ctx.resolve_target(target_id)`.
3. **Union preflight (`compute_scope`):** For every static workflow or declarative plan, `PolicyEngine.authorize_compiled_plan(...)` computes the union of `capabilities`, `targets`, `data_classes`, `trust_classes`, and `max_subprocesses` across all steps. Composition never grants authority beyond the caller's `PolicyProfile`, and untrusted strings returned by an upstream step remain data.

### Built-in policy profiles

| Profile ID | Workflows / Tools Exposed | Declarative Plans | Allowed Targets | Network / GitHub CLI | Max Subprocesses |
|---|---|---|---|---|---|
| `w1_compat` | `repo_health_v1` (`wpai.w1.repo_health`) | No | `internal`, `trackforge` | TrackForge `gh api` read-only | `64` |
| `sef_readonly_v1` | All approved read-only workflows | Yes (`sef_submit_plan_v1`) | `internal`, `trackforge`, `sef_repository` | TrackForge `gh api` read-only | `64` |
| `sef_local_offline_v1` | Offline read-only workflows (`release_integrity_v1`) | Yes (`sef_submit_plan_v1`) | `internal`, `trackforge`, `sef_repository` | Denied (`0` remote capabilities) | `32` |

### Three-layer budget hierarchy and scope honesty

1. **Operation bounds (`ResourceBounds`):** Per-step input/output byte caps, sub-deadline, subprocess quota, trust class, and enforcement mode.
2. **Workflow budget (`WorkflowBudget`):** Single monotonic run deadline (`<= 24.0s`), `max_active_steps` (`<= 6`), aggregate `max_subprocesses`, `max_capture_bytes`, and `max_result_bytes` (`<= 96 KiB`). Operations cannot reset or extend the workflow deadline.
3. **Execution-host-instance ceilings (`HostResourceCeilings`):** Enforces `max_active_runs`, `max_active_steps`, `max_owned_subprocesses`, and `max_result_bytes` across all CLI/MCP admissions inside one `ExecutionHost` instance. Metadata explicitly sets `"scope": "process_local_execution_host_instance"` and `"cross_process_machine_wide": False`; separate OS processes do not share counters.

### Enforced vs cooperative control classification

Every control is labeled using `CONTROL_CLASSIFICATIONS` ([execution_contracts.py](../work/wpai-exec/execution_contracts.py)):

- `hard_enforced_os_or_backend` — e.g., Windows Job Object process-tree kill (`JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`) and active-process cap (`JOB_OBJECT_LIMIT_ACTIVE_PROCESS`) on Class B subprocesses.
- `enforced_host_mediated` — e.g., preflight schema/byte bounds, host admission slots, and subprocess launch reservations.
- `cooperative_operation` — e.g., Class A in-process Python step cancellation and monotonic deadline checks (`ctx.cancelled`).
- `observed_only` / `unavailable` — e.g., in-process Python per-step memory isolation (`unavailable`). Requesting an unenforceable `required_hard_controls` entry causes deterministic preflight `REFUSED` (`unenforceable_hard_control`).
