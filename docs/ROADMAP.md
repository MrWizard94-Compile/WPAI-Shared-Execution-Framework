# WPAI Shared Execution Framework — End-to-End Development Roadmap

- **Document status:** Stage 2.0–2.7 framework complete (`wpai-exec` `1.0.0`); Stage 2.6B live benchmark `OPEN`; Phase 3 separately gated
- **Revision:** 1.2
- **Revision date:** November 30, 2026 (initial assessment: November 29, 2026)
- **Repository:** `MrWizard94-Compile/WPAI-Shared-Execution-Framework`
- **Stage 2.7 implementation baseline:** `main` / `5f6975cd76f78fe32d036cd6f5dd6e4e3aac86c4` (`wpai-exec` `1.0.0`)
- **Revision 1.1 source baseline:** `main` / `6e4593fd0517b1c6ed7711598f19f390dc2b3c59`
- **Original implementation baseline:** `a4ed508a6303cded3973e3d9cc250d9bf6c8eaff`
- **Canonical WPAI Constitution verified across Stages 2.0–2.7:** `v6.25.0` / `8c5c2f48f0344f5e2dbbde265624704e4f891cc4`
- **CMSP architecture reference:** `main` / `35e061114be9b45c0615c0597e56f90aeea8d925`

This document is the end-to-end plan for moving SEF from a bounded single-operation prototype to a reusable, provider-neutral, controlled execution framework. It records the verified starting point, target architecture, CMSP-informed design principles, implementation order, prerequisites, deliverables, tests, exit gates, risks, and future capabilities that remain separately gated.

This roadmap is a plan, not a claim that future features already exist. Each implementation stage still requires a bounded objective, a verified baseline, explicit acceptance criteria, appropriate authorization, and an evidence-backed closeout. The Constitution SHA above records the law used for this revision; each later implementation invocation must resolve and verify the then-current accepted Constitution `main` rather than assuming this revision remains current. This document does not authorize provider sessions, write operations, destructive actions, third-party code execution, purchases, credential changes, or remote deployment.

---

## Revision history

- **Revision 1.2 — November 30, 2026:** Director-approved closeout synchronization after Stage 2.0–2.7 execution. Records completion of Stages 2.0, 2.1, 2.2, 2.3 (`wpai.w2.release_integrity` `1.0.0`), 2.4, 2.5, 2.6A, and 2.7 (`wpai-exec` `1.0.0`); preserves Sections 2.1–2.3 as the historical November 29 pre-Stage-2.0 baseline while adding Section 2.6 (`Current implementation posture`); adds explicit `Status:` lines on every Stage 2 section (`Completed` vs `OPEN` on Stage 2.6B); adds the `S25 --> S27` dependency edge in the Section 6 Mermaid diagram to match Stage 2.7's prose dependency on trust declarations; and updates Section 13 (`Immediate next action`) from Stage 2.0 to the separately gated Stage 2.6B / Phase 3 posture. Compatibility, read-only defaults, process-local host ceilings, Class C `NO-GO`, Stage 2.6B `OPEN` (`live_provider_sessions = 0`, `authorized_now = 0`), and Phase 3 authorization boundaries are unchanged; only Revision 1.1's pre-implementation snapshot assumptions are superseded.
- **Revision 1.1 — November 29, 2026:** incorporates the end-to-end roadmap audit. It makes W1 identity prerequisites and dependent acquisition explicit; establishes one concurrency owner; defines run/step lifecycle and cleanup truth; limits host ceilings to one execution-host process; pins exact initial operation versions and JSON-compatible contracts; adds subprocess environment/credential controls; separates offline benchmark qualification from live, route-qualified, explicitly authorized trials; and repairs six relative links to historical output evidence.
- **Revision 1.0 — November 29, 2026:** established the original end-to-end plan from the Stage 1 implementation baseline. Its source-code baseline was `a4ed508a6303cded3973e3d9cc250d9bf6c8eaff`; its initial documentation publication was `6e4593fd0517b1c6ed7711598f19f390dc2b3c59`.

---

## 1. Executive direction

SEF exists so an AI agent can decide what work needs doing and delegate execution to a dependable shared framework. The agent should not have to manually coordinate every low-level command, API read, validation step, or data transformation. It should be able to discover approved capabilities, select or describe a bounded workflow, submit it, and receive a compact result with explicit facts, evidence, limitations, and execution measurements.

The intended division of responsibility is:

- **Agent:** understands the task, chooses an approach, interprets results, and decides what to do next.
- **Adapter:** exposes approved framework capabilities to an agent client or human operator.
- **Execution core:** validates requests, checks authority, plans and supervises work, tracks budgets, handles cancellation, and produces the run result.
- **Workflow:** composes approved operations and declares their dependencies.
- **Operation:** performs one bounded unit of work through the shared execution context and approved host interfaces.

The target relationship is:

**Agent → Adapter → Execution Core → Workflow → Operations**

The framework must be provider-neutral. Ordinary execution must not depend on Codex, Grok, Gemini, Claude, Antigravity, ACP, a particular model, or a particular subscription route.

The core must also be domain-neutral. Repository inspection is the first useful workload, not the identity of the execution engine. Operations may understand Git, files, APIs, or other domains. The execution core should understand contracts, dependencies, authority, lifecycle, resource budgets, evidence, and results—not each operation's domain-specific internals.

### 1.1 Strategic outcome

The objective is not abstraction for its own sake. SEF must demonstrate that composing approved operations improves execution over equivalent manual agent coordination without sacrificing correctness, security, observability, or human control.

Efficiency must be measured across the complete agent task, not only the time spent inside Python. Fewer tool calls are useful only when equivalent work is completed, the answer remains accurate, and verification quality does not decline.

### 1.2 Immediate direction

1. Preserve the Stage 1 foundation and historical evidence.
2. Stop expanding provider-isolation research as the default next activity.
3. Build a reusable execution core around the working W1 operation.
4. Prove the core through a real composed workflow.
5. Expose useful capabilities through stable, provider-neutral adapters.
6. Add policy and budgets before broadening agent-directed composition.
7. Prove reuse with a second genuinely useful workflow.
8. Allow agents to compose only validated declarative plans from approved capabilities.
9. Qualify execution trust boundaries before admitting untrusted code or consequential side effects.
10. Run a fresh matched effectiveness and efficiency study.
11. Harden, document, package, and qualify the resulting framework.
12. Treat provider-client route qualification, writes, persistent jobs, third-party packages, remote execution, and autonomous scheduling as separately gated work. A live benchmark may justify a specific route qualification, but neither this roadmap nor a successful SEF build authorizes provider activity.

---

## 2. Verified starting point

### 2.1 Repository baseline

Revision 1.1 was prepared against the verified pre-edit `main` head `6e4593fd0517b1c6ed7711598f19f390dc2b3c59`.

- The default branch is `main`; its only branch at assessment was `main`.
- No open pull requests were present. The branch was not protected by a required-status-check ruleset at assessment.
- Revision 1.0's publication changed only `README.md` and `docs/ROADMAP.md`; it did not change the executable implementation. The original W1 implementation baseline therefore remains `a4ed508a6303cded3973e3d9cc250d9bf6c8eaff`.
- The exact Revision 1.0 publication commit `6e4593fd0517b1c6ed7711598f19f390dc2b3c59` passed the Windows Actions matrix on Python 3.10.11 and Python 3.14.3 in [run 46293993520](https://github.com/MrWizard94-Compile/WPAI-Shared-Execution-Framework/actions/runs/46293993520).
- The workflow includes production-operation tests and the historical offline verifiers through Stage 1.15.
- The canonical Constitution accepted `main` at this assessment was v6.25.0, commit `8c5c2f48f0344f5e2dbbde265624704e4f891cc4`.

The revision assessment was read-only. The only authorized repository change for this revision is this roadmap file; the root README and implementation are not changed.

### 2.2 What was implemented at the Revision 1.0/1.1 baseline

At the pre-Stage-2.0 baseline (`a4ed508a6303cded3973e3d9cc250d9bf6c8eaff`), the executable implementation under `work/wpai-exec/` provided:

- A local Python CLI.
- An MCP stdio server supporting protocol revisions 2025-06-18, 2025-11-25, and 2026-07-28.
- One production operation: repo_health_v1.
- One public result contract: wpai.repo_health.v1.
- One allowlisted project selector: trackforge.
- Bounded local Git acquisition and authenticated read-only GitHub metadata acquisition for the fixed TrackForge repository.
- Explicit observed, partial, unavailable, denied, and invalid-input behavior.
- Field-level source, target, and observation-time provenance.
- A bounded acquisition deadline, per-command deadlines, subprocess output caps, result-size caps, cancellation, and transport lifecycle handling.
- Synthetic tests for operation behavior, protocol behavior, cancellation, output failure, and shutdown.
- Windows CI on two pinned Python versions with warnings treated as errors.

The existing Reader in repo_health.py coordinates Git and GitHub CLI process execution. Its process, deadline, output, cancellation, and measurement behavior is valuable and should be generalized carefully rather than replaced with a competing process framework.

### 2.3 What was not yet implemented at the Revision 1.0/1.1 baseline

At that November 29, 2026 assessment baseline, the following did not yet exist as reusable framework capabilities (see Section 2.6 for current post-Stage-2.7 implementation status):

- A static operation registry.
- A general operation contract system.
- A shared execution context independent of W1.
- A general workflow definition and runner.
- A reusable workflow dependency graph.
- Generalized step scheduling and output propagation.
- A reusable authorization and capability policy engine.
- Shared workflow and execution-host-instance resource accounting (not machine-wide cross-process quotas).
- An agent-facing catalog of capabilities and workflows.
- Agent-submitted declarative workflow plans.
- A qualified execution backend for untrusted operation code.
- A second real production workflow.
- A fresh, fully qualified end-to-end comparison of the new framework against equivalent manual agent work.

At the Revision 1.0/1.1 baseline, SEF was therefore a bounded single-operation prototype rather than a multi-operation execution platform.

### 2.4 Historical research: preserve, do not mistake for runtime capability

Stages 1.2 through 1.15 produced evidence about agent calls, MCP compatibility, cancellation, Windows process ownership, provider account isolation, static provider-route feasibility, and measurement quality.

This work remains valuable as historical research and reproducible offline verification. It is not the same thing as production execution functionality.

Stage 1.2 reported promising synthetic pilot results, including twelve control calls versus one treatment call for selected matched runs with exact answers. Stage 1.3's later evidence reconciliation tightened lifecycle and measurement admission criteria and did not admit any archived pair as a fully qualified resource comparison. Historical pilot figures must not be presented as settled, general SEF savings.

Stage 1.15 records the Antigravity cached ACP route as NO-GO. Two proof dimensions remained partial and nine remained unknown; the five authorization/activity counters remained zero. Native provider qualification is not a prerequisite for building the provider-neutral execution core.

**Planning decision:** freeze the Stage 1.7–1.15 provider-isolation line as historical evidence. Do not start Stage 1.16 as the next development stage. Reopen a provider route only when a concrete framework capability requires it, its exact proof gaps are identified, and the necessary authorization exists.

### 2.5 Documentation discrepancy — resolved in Revision 1.0

The original assessment found that the root README's historical index stopped at Stage 1.13 despite Stage 1.14 and Stage 1.15 evidence existing. Revision 1.0 corrected the index and linked the roadmap. The README at Revision 1.1's source baseline includes both Stage 1.14 and Stage 1.15; this is a completed historical discrepancy, not outstanding work.

Key source records for this baseline include the [Stage 1.15 handoff](../outputs/stage-1.15/handoff.md), [Stage 1.15 architecture](../outputs/stage-1.15/architecture.md), [W1 workload definition](../outputs/W1-objective.txt), [Stage 1.2 pilot comparison](../outputs/stage-1.2/comparison.json), [Stage 1.3 measurement qualification handoff](../outputs/stage-1.3/handoff.md), and [Stage 1.3.1 evidence correction](../outputs/stage-1.3.1/handoff.md). The original implementation baseline's [Windows CI run 46269543059](https://github.com/MrWizard94-Compile/WPAI-Shared-Execution-Framework/actions/runs/46269543059) passed on `a4ed508a6303cded3973e3d9cc250d9bf6c8eaff`. The subsequent documentation-only Revision 1.0 commit passed on both Python versions in [run 46293993520](https://github.com/MrWizard94-Compile/WPAI-Shared-Execution-Framework/actions/runs/46293993520).

### 2.6 Current implementation posture (Revision 1.2 — Stage 2.7 complete)

As of November 30, 2026, Stages 2.0, 2.1, 2.2, 2.3, 2.4, 2.5, 2.6A, and 2.7 are implemented and verified in `work/wpai-exec` (`1.0.0`):

- **27 statically registered built-in `1.0.0` operations** with closed JSON-compatible schemas in [execution_contracts.py](../work/wpai-exec/execution_contracts.py).
- **Two production workflows** sharing one process-local `ExecutionHost` scheduler ([execution_core.py](../work/wpai-exec/execution_core.py)) and [shared_primitives.py](../work/wpai-exec/shared_primitives.py) with zero workflow-specific core branches: `wpai.w1.repo_health` (`1.0.0`, 12-field `repo_health_v1`) and `wpai.w2.release_integrity` (`1.0.0`, 8-field offline `release_integrity_v1` in [release_integrity.py](../work/wpai-exec/release_integrity.py)).
- **Shared catalog and provider-neutral adapters** ([execution_catalog.py](../work/wpai-exec/execution_catalog.py), [wpai_exec.py](../work/wpai-exec/wpai_exec.py)) across CLI and MCP stdio (`2025-06-18`, `2025-11-25`, `2026-07-28`), centralized `PolicyEngine` ([execution_policy.py](../work/wpai-exec/execution_policy.py)), closed `wpai.declarative_plan.v1` admission ([declarative_plans.py](../work/wpai-exec/declarative_plans.py)), and mandatory Class A / Win32 Job Object Class B backend dispatch ([execution_backends.py](../work/wpai-exec/execution_backends.py)) with Class C untrusted code kept `NO-GO`.
- **Stage 2.6A offline controlled benchmark** ([design.md](../outputs/stage-2.6a/design.md), [evidence.json](../outputs/stage-2.6a/evidence.json)) and **Stage 2.7 operational release** ([wpai-exec-stage-2.7.zip](../outputs/wpai-exec-stage-2.7.zip), [stage-2.7-operational-maturity-handoff.md](stage-2.7-operational-maturity-handoff.md)).
- **Remaining open / separately gated items:** Stage 2.6B live matched agent benchmarking remains **`OPEN`** (`live_provider_sessions = 0`, `authorized_now = 0`), and all Phase 3 capabilities (Section 8) remain unimplemented behind separate future gates.

---

## 3. Product and engineering boundaries

### 3.1 Core requirements

SEF must be:

- **Provider-neutral:** operations and workflows do not depend on the model vendor that requested them.
- **Composable:** operations combine without workflows reaching into their implementations.
- **Deterministic where possible:** the same validated workflow definition produces the same plan, dependency order, and result ordering. External observations may naturally change over time.
- **Bounded:** inputs, outputs, execution time, concurrency, and resource consumption have explicit limits, enforced by one scheduler and one execution-host instance rather than nested, independently accounted pools.
- **Evidence-preserving:** observed facts, derived values, partial observations, unavailable information, and failures remain distinct.
- **Least-privilege by default:** authority is explicit, narrow, and attached to operations and targets.
- **Inspectable:** the framework can explain what was planned, admitted, executed, skipped, refused, or left incomplete.
- **Backward-compatible:** W1 and supported MCP behavior remain intact unless a deliberate versioned migration is approved.
- **Caller-driven:** work starts because an authorized caller requested it; no hidden autonomous polling or scheduling.
- **Maintainable:** shared abstractions remove real duplication and support real use cases rather than hypothetical extensions.
- **Contract-safe:** operation inputs and outputs use bounded JSON-compatible values, closed schemas, and exact operation-version pins in the initial static workflows.

### 3.2 Initial non-goals

The initial framework does not attempt to become:

- A model, reasoning engine, or autonomous agent.
- A general-purpose operating-system shell.
- A remote job service or distributed scheduler.
- A marketplace or dynamic plugin ecosystem.
- A package manager or artifact registry.
- A database-backed workflow-history platform.
- A security sandbox merely because an operation declares permissions.
- A background agent that independently starts work.
- A transaction manager for arbitrary external side effects.

### 3.3 Security reality

A static Python registry is an architectural control, not a sandbox. Trusted in-process Python code can potentially use the filesystem, network, operating system, imported libraries, and process environment. A cooperative deadline cannot forcibly preempt an arbitrary stuck Python function.

The initial registry must therefore contain trusted, reviewed, in-repository operations. Operations should use the framework context and approved interfaces by contract, and code review/tests should check that they do not bypass those interfaces.

A future isolation backend may provide stronger controls for process-based or untrusted execution, but it must prove the controls it claims. If a backend cannot enforce a requested limit or revoke a requested capability, the framework must refuse that policy rather than imply that the limit was applied.

### 3.4 Read-only default

The initial execution model remains read-only. Read-only is not risk-free: a read may expose private project information, send data to an external provider, consume quota, or retrieve prompt-injection content.

The framework must separately consider:

- What target may be read.
- What data class may be returned.
- Where the result may be sent.
- Which caller or provider may receive it.
- Whether the read can incur external cost or quota consumption.

An operation's read-only classification does not grant permission to share its result with every model or service.

### 3.5 Process environment and credential flow

Subprocesses are a security and data boundary. The current implementation resolves Git and GitHub CLI executables to absolute paths, uses a deliberately restricted Git environment, and constructs the GitHub CLI environment from the inherited process environment. That inherited environment is a material review item before the acquisition layer is generalized.

The shared process service must use named, reviewed environment profiles per executable/service; it must not pass a blanket copy of `os.environ` by default. Before changing the current GitHub CLI profile, inventory which environment-variable names and platform profile paths are actually required for its existing authenticated read behavior and verify the resulting behavior with the real installed CLI in an authorized read-only test. Do not guess an allowlist that silently breaks authentication or expands account access.

The Git profile must not receive GitHub authentication variables. Any GitHub credential environment variables, if required, are scoped to the specific approved GitHub child process and target; credentials must never be returned, logged, included in execution receipts, or propagated to unrelated operations. Tests inspect variable names and presence/absence without recording secret values. Executable paths, working directories, arguments, and environment profiles are selected by trusted host configuration, never caller input.

---

## 4. Target architecture

The following are logical components. They do not need to be separate processes or packages in the first release. Boundaries should be visible in contracts while implementation remains as small as practical.

### 4.1 Operation contract

An operation is one registered, versioned unit of work.

Its descriptor should identify:

- Stable operation ID and version.
- Closed input schema and output schema defined over the JSON data model.
- A bounded serialization contract: finite numbers only; string object keys; no custom Python objects, executable objects, NaN, or infinity; explicit limits for serialized bytes, nesting depth, collection size, and string size.
- Input and output values that can be validated and serialized without executing operation-provided code.
- Declared required capabilities and target scopes.
- Read/write and data-access classification.
- Resource requirements and maximums.
- Execution handler or backend binding.
- Error and cancellation semantics.
- Evidence and measurement behavior.

Inputs and outputs must be closed and validated. Unknown fields are rejected. The first release uses an explicit, small JSON-compatible schema vocabulary, one documented validation strategy, and exact operation-version pins; it does not implement compatibility ranges or automatic version substitution. Avoid a new validation dependency unless the selected schema contract demonstrates a need the standard library cannot meet cleanly. Duplicate JSON keys and non-finite numbers are rejected at parse/serialization boundaries. An operation cannot accept arbitrary paths, repository names, commands, executable paths, or API endpoints merely because the caller supplied them.

The first registry is built in and explicit. No runtime code discovery, dynamic imports, arbitrary Python modules, or remote operation installation is allowed.

### 4.2 Operation registry

The registry is the authoritative set of operations available to the framework.

It should:

- Register approved built-ins explicitly during host construction.
- Reject duplicate IDs and incompatible versions.
- Validate descriptor completeness.
- Resolve operation versions deliberately.
- Expose stable internal metadata.
- Keep operation implementation details private to the execution layer.
- Never load code merely because a manifest or request names it.

An operation is not automatically callable by an agent merely because it exists in the registry. Exposure is a separate policy decision.

### 4.3 Workflow contract

A workflow is a versioned composition of registered operations.

A workflow definition describes:

- Workflow ID and version.
- Named steps.
- Exact operation ID and version for each step. Initial workflows pin exact versions; compatibility ranges and implicit substitution are deferred until a concrete use case and compatibility test suite justify them.
- Explicit dependencies.
- Typed input mappings from initial arguments or prior outputs, with values restricted to the bounded JSON-compatible contract.
- Final result projection.
- Required capability scope and budget envelope.

Initial workflow definitions are trusted, statically authored structures. Arbitrary scripts, embedded expressions, executable templates, user-supplied code, and dynamic imports are excluded.

Where a declarative schema is later exposed to agents, it must be parsed as data into the same validated internal graph. It must not become a second execution engine.

### 4.4 Workflow preflight and deterministic planning

Before any operation starts, the framework validates the complete workflow:

1. Resolve the exact workflow and operation IDs/versions; no range-based substitution in the initial release.
2. Parse and validate initial input against a closed JSON-compatible schema.
3. Check unique step IDs and every input/output reference.
4. Validate declared input/output compatibility and JSON serialization constraints.
5. Resolve dependencies and explicit prerequisite outcomes.
6. Reject missing or ambiguous dependencies.
7. Detect cycles.
8. Validate requested capabilities and target scopes.
9. Calculate effective operation, workflow, and execution-host-instance budgets.
10. Produce a deterministic execution plan with stable ready-step ordering and explicit admission limits.

Tie-breaking must not depend on dictionary insertion order, filesystem enumeration order, or asynchronous completion order. A stable step ID or an explicitly defined ordering rule decides otherwise equivalent ready steps.

An invalid graph or unacceptable authority is rejected before partial execution begins.

### 4.5 Shared execution context

Each workflow run receives one shared execution context containing:

- Unique run ID.
- Workflow identity and exact version.
- Invocation identity and trusted caller context.
- Monotonic start time and one absolute run deadline.
- One cancellation signal and cancellation-request timestamp/reason.
- Remaining operation and workflow budgets.
- The execution-host instance identity and shared admission controller.
- The sole step scheduler's active-work accounting and reservations.
- Host-mediated acquisition and process services with named environment profiles.
- Owned worker/process identities and observed termination state.
- Structured lifecycle events.
- Bounded evidence/provenance collection.
- Run-scoped measurements.

Operations must not create independent, unaccounted workflow budgets. Nested/dependent execution must not reset the deadline or execution-host-instance ceilings. The context exposes narrow methods and data, not broad process, filesystem, network, credential, or environment handles.

### 4.6 Execution core and scheduler

The execution core owns request validation, policy preflight, workflow compilation, dependency resolution, admission, resource reservation, step dispatch, output validation, dependency blocking, cancellation, deadline propagation, cleanup, and final result assembly.

**There is exactly one authoritative concurrency scheduler per execution-host instance.** A production SEF process creates one live `ExecutionHost` admission controller shared by every CLI/MCP adapter; adapters do not create independent controllers. It owns all workflow-step admission and enforces the aggregate active-step limit. Operation handlers are leaves: they must not create their own `ThreadPoolExecutor`, nested scheduler, or unmanaged worker pool. Bounded helper threads required by the shared subprocess/pipe service remain inside that service, have explicit ownership, and are accounted for separately. The current W1 `batch()` thread pools must be decomposed into DAG steps or otherwise migrated under this single scheduler; they must not remain nested beneath a second workflow-level pool.

The initial scheduler may use bounded in-process concurrency for trusted operations. It must never create unbounded workers or permit workflows to multiply concurrency through nested calls. Tie-breaking and result projection remain deterministic even when independent steps finish in a different order.

The initial lifecycle contract is explicit:

| Run state | Meaning |
|---|---|
| `VALIDATING` | Request, contracts, caller context, and workflow are being checked. |
| `REFUSED` | Validation or policy rejected the request before any operation was admitted. |
| `PLANNED` | The complete deterministic graph and resource plan are valid. |
| `ADMITTED` | Policy and budgets passed; execution may start. |
| `RUNNING` | One or more steps are executing. |
| `CANCELLING` | New admission has stopped and cancellation has been signalled to active work. |
| `FINALIZING` | New admission has stopped; bounded cleanup/termination checks and result assembly are underway. |
| `SUCCEEDED` | All required steps succeeded and cleanup was verified. |
| `PARTIAL` | Useful valid outputs exist, but one or more steps failed, were blocked, or returned incomplete evidence. |
| `FAILED` | Execution failed without a valid partial result suitable for use. |
| `CANCELLED` | Cancellation completed and all owned work/cleanup was verified terminal. |
| `INCOMPLETE` | A worker, process, pipe pump, or cleanup action could not be verified terminal/complete. |

Each step uses `PENDING`, `READY`, `RUNNING`, `SUCCEEDED`, `FAILED`, `BLOCKED`, `SKIPPED`, `CANCELLED`, or `INCOMPLETE`. `SKIPPED` is limited to a statically optional step whose typed prerequisite proves it is not applicable; it is not a general expression or scripting feature. A failed prerequisite blocks descendants before they start. Source unavailability that is part of an operation's declared result contract is represented as `unavailable`/`partial` data, not automatically as an orchestration failure.

The allowed progression is `VALIDATING` → `REFUSED` or `PLANNED` → `ADMITTED` → `RUNNING` → `FINALIZING`, with `RUNNING` able to enter `CANCELLING` before finalization. Terminal outcomes are selected only after cleanup checks: `SUCCEEDED`, `PARTIAL`, `FAILED`, `CANCELLED`, or `INCOMPLETE`. `INCOMPLETE` takes precedence whenever owned work termination or cleanup cannot be verified. `PARTIAL` is used when valid outputs remain usable despite failed/blocked steps; `FAILED` is used when no usable partial result remains. A refusal starts no operation.

For the first W1 workflow, independent local and remote branches continue independently. An identity failure prevents only dependent acquisitions on that same branch; it does not suppress the other branch. A failed step blocks its dependents while already-running independent steps may finish and valid outputs are retained. The first runner does not add implicit retry or a hidden fail-fast policy.

Explicit cancellation or deadline expiry stops new admission, signals all active work, and starts bounded cooperative cleanup. A run is not `CANCELLED` merely because its event was set or its MCP reply was suppressed. Reservations remain held until the associated operation and owned child processes are confirmed stopped. If arbitrary in-process work remains alive after the cleanup bound, the run is `INCOMPLETE`; the execution-host instance continues counting that work and must not re-admit capacity as though it had exited. The initial in-process backend cannot claim forced pre-emption.

Retries are not automatic initially. A future retry policy must declare retryable failure classes, maximum attempts, backoff bounds, and idempotency. External side effects must not be retried merely because a timeout occurred; the remote outcome may be unknown.

### 4.7 Operation execution boundary

All operations execute through the core and a declared execution path.

Initial trusted built-ins may execute in-process but must be clearly identified as trusted. Any operation requiring an enforceable process timeout, process-tree cleanup, or OS-level boundary must use a backend capable of providing it. The shared process service selects exact executables, working directories, argument arrays, and environment profiles from trusted host configuration; it never accepts those choices directly from a workflow input. Environment inheritance and credential propagation follow Section 3.5.

A future backend may route trusted in-process operations and constrained subprocess operations differently while preserving operation/workflow contracts.

No untrusted third-party code is admitted until an isolation approach is selected, implemented, tested against escape/resource-limit scenarios, and qualified on supported platforms.

### 4.8 Result and evidence model

The public result is compact, structured, versioned, and sufficient for an agent to decide what to do next.

It should identify:

- Run and workflow identity.
- Overall status.
- Start/end time and elapsed duration.
- Each step's status.
- Valid step outputs or bounded evidence references.
- Failure or refusal reason.
- Cancellation/deadline outcome.
- Resource and execution measurements.
- Truncation/completeness indicators.

Distinguish:

- **Observed:** directly obtained from a named source.
- **Derived:** calculated from identified observations.
- **Partial:** useful evidence exists, but declared scope was incomplete.
- **Unavailable:** a source or measurement could not be obtained.
- **Refused:** policy, contract, or validation prevented the action.
- **Failed:** execution was attempted but did not complete correctly.

An empty collection is not proof of absence unless acquisition scope and completeness support that conclusion. The execution result's overall state uses the run-state meanings in Section 4.6; legacy W1 `OK` and its twelve field-level statuses remain unchanged at the compatibility boundary. An adapter must not translate `INCOMPLETE` or unverified cleanup into successful cancellation.

Repository, provider, file, and tool output remains untrusted data. It is evidence, not instruction. Preserve enough source metadata to let an agent assess the result without returning unnecessary raw content.

### 4.9 Adapters

CLI and MCP stdio are the initial adapters. Future adapters call the same execution API rather than reimplement scheduling or policy.

Adapter responsibilities are limited to protocol handshake/validation, caller identity and request correlation, authorized capability discovery, input decoding, invocation/cancellation forwarding, output projection, and protocol-specific error mapping.

An adapter must not reach into an operation's internal functions to bypass the core.

The existing MCP revisions and public W1 contract remain supported during migration.

### 4.10 Conceptual execution flow

~~~mermaid
flowchart TD
    A[Agent or CLI caller] --> B[Provider-neutral adapter]
    B --> C[Validate caller and request]
    C --> D[Resolve approved workflow]
    D --> E[Preflight contracts, dependencies, policy and budgets]
    E -->|Refused| R[Structured refusal]
    E -->|Admitted| F[Create shared execution context]
    F --> G[Deterministic bounded scheduler]
    G --> H[Operation execution boundary]
    H --> I[Trusted or qualified backend]
    I --> J[Validate outputs and collect evidence]
    J --> K{Dependencies remain?}
    K -->|Yes| G
    K -->|No| L[Finalize and clean up]
    L --> M[Bounded structured run result]
    M --> B
~~~

---

## 5. CMSP architecture to reuse

CMSP is a separate project and remains a separate implementation. Its accepted architecture is a useful precedent because it has already confronted composition and execution problems SEF will also face.

The inspected CMSP baseline is main commit 35e061114be9b45c0615c0597e56f90aeea8d925. Useful references include accepted [ADR 0002](https://github.com/MrWizard94-Compile/Composable-Modularized-Software-Platform/blob/main/docs/adr/0002-manifest-slots-and-resolution.md), [ADR 0003](https://github.com/MrWizard94-Compile/Composable-Modularized-Software-Platform/blob/main/docs/adr/0003-execution-trust-and-lifecycle.md), [ADR 0004](https://github.com/MrWizard94-Compile/Composable-Modularized-Software-Platform/blob/main/docs/adr/0004-ordered-dispatch.md), [ADR 0010](https://github.com/MrWizard94-Compile/Composable-Modularized-Software-Platform/blob/main/docs/adr/0010-execution-boundary.md), [ADR 0012](https://github.com/MrWizard94-Compile/Composable-Modularized-Software-Platform/blob/main/docs/adr/0012-cross-backend-and-budgets.md), [ADR 0014](https://github.com/MrWizard94-Compile/Composable-Modularized-Software-Platform/blob/main/docs/adr/0014-accounting-and-third-party-guests.md), [ADR 0015](https://github.com/MrWizard94-Compile/Composable-Modularized-Software-Platform/blob/main/docs/adr/0015-deterministic-steps.md), and [ADR 0016](https://github.com/MrWizard94-Compile/Composable-Modularized-Software-Platform/blob/main/docs/adr/0016-simulation-integrity.md), plus [current CMSP status](https://github.com/MrWizard94-Compile/Composable-Modularized-Software-Platform/blob/main/docs/STATUS.md) and the [package architecture synthesis](https://github.com/MrWizard94-Compile/Composable-Modularized-Software-Platform/blob/main/docs/studies/synthesis/002-cgp-package-architecture-review-and-implementation-boundary.md).

### 5.1 Explicit versioned contracts — borrow

CMSP describes identity, versions, requirements, and connection contracts instead of relying on hidden imports or naming conventions.

**SEF adaptation:** operations and workflows have stable IDs, versions, closed input/output schemas, and declared dependencies.

Do not copy CMSP's module manifest format or TypeScript package runtime.

### 5.2 Deterministic dependency resolution — borrow

CMSP validates dependencies, detects cycles, refuses ambiguous providers, and uses stable topological ordering.

**SEF adaptation:** compile the entire workflow DAG before execution. Reject missing steps, duplicate IDs, ambiguous bindings, incompatible types, and cycles. Return the resolved plan and ordering rationale as structured metadata.

Do not copy every CMSP slot kind or its full module dependency system. SEF needs only typed operation inputs/outputs and workflow dependencies.

### 5.3 Composition through declared interfaces — borrow

CMSP modules communicate through owned slots and contracts rather than being handed another module's implementation.

**SEF adaptation:** workflow steps consume declared outputs through typed mappings. They do not import or call one another's private implementation.

### 5.4 Explicit lifecycle and cleanup — borrow

CMSP defines preparation, validation, registration, initialization, run, shutdown, rollback, and reverse cleanup behavior.

**SEF adaptation:** define run/step states, admission, start, completion, cancellation, dependency failure, and finalization. If cleanup is incomplete, report it. A cleanup failure must not prevent independent cleanup actions from being attempted.

A read-only operation failure does not require rollback of external changes. A future mutating workflow requires a separate side-effect and compensation model.

### 5.5 Honest execution boundaries — borrow

CMSP ADR 0010 makes clear that in-process JavaScript is trusted and is not a sandbox. It refuses policies requiring limits that the selected backend cannot enforce. ADR 0012 distinguishes composition budgets from backend/host ceilings.

**SEF adaptation:** distinguish trusted in-process Python, constrained subprocess work, and any future isolated execution. Mark each limit as enforced or cooperative. Refuse policy when the selected backend cannot meet a required limit.

### 5.6 Layered resource accounting — borrow

CMSP uses composition budgets and host ceilings, with reservations held during in-flight work and released exactly once.

**SEF adaptation:** track operation limits, workflow budgets, and execution-host-instance ceilings independently. An execution-host instance is the single `ExecutionHost` admission controller shared by all adapters in one SEF process. Its ceilings cover all runs and operations admitted through that instance. They are not machine-wide Windows limits and do not aggregate across separately launched SEF processes. Cross-process machine-wide coordination is outside this roadmap and would require a separate, justified host service and tests.

Account for in-flight reservations so concurrent starts cannot over-admit that instance. A reservation remains held until the associated operation and owned process/worker cleanup is observed terminal. Cleanup and cancellation release each reservation exactly once, including when failure and shutdown race. A stuck in-process operation cannot release its slot early merely because its caller stopped waiting.

The roadmap borrows the invariant, not an assumption that CMSP's exact code is portable to Python.

### 5.7 Caller-driven work — borrow

CMSP's simulation runner advances only when explicitly called; it does not hide an autonomous loop in Foundations.

**SEF adaptation:** workflows begin only through an approved caller request. No hidden polling, periodic execution, agent loop, or background scheduler is added to the core.

### 5.8 Explicitly do not borrow now

Do not import or recreate CMSP's Node/TypeScript runtime, package release toolchain, local package store, catalog, lockfiles, retention pins, leases, garbage collection, WASM guest runtime, browser console, or game-oriented slot semantics.

A future need for external operations may justify its own package/provenance design. It does not justify coupling SEF to CMSP.

### 5.9 Architecture correspondence

| CMSP concept | SEF counterpart | Transfer decision |
|---|---|---|
| Foundations host | Execution core | Borrow responsibility separation |
| Module | Operation | Borrow explicit identity and contract |
| Manifest | Operation descriptor | Adapt; do not copy schema wholesale |
| Module-owned slot | Typed operation interface | Borrow declared interface ownership |
| Dependency resolution | Workflow DAG validation | Borrow deterministic resolution |
| Composition | Workflow | Borrow preflight/composition semantics |
| ExecutionBackend | Operation execution boundary | Borrow backend honesty and routing |
| Lifecycle/shutdown | Run and step lifecycle | Borrow explicit cleanup guarantees |
| Aggregate budgets | Workflow and host ceilings | Borrow layered accounting |
| Diagnostics | Structured run/step evidence | Borrow stable diagnostics |
| Package store and lockfiles | No current counterpart | Deliberately exclude |
| WASM guest packages | No current counterpart | Research only if isolation needs justify it |

---

## 6. Stage map and dependencies

The default development sequence is:

~~~mermaid
flowchart TD
    S0[Stage 0: Baseline and roadmap] --> S20[Stage 2.0: Execution core and W1]
    S20 --> S21[Stage 2.1: Catalog and adapters]
    S21 --> S22[Stage 2.2: Policy and budgets]
    S22 --> S23[Stage 2.3: Second real workflow]
    S23 --> S24[Stage 2.4: Agent-authored declarative plans]
    S24 --> S25[Stage 2.5: Execution trust boundaries]
    S24 --> S26A[Stage 2.6A: Offline benchmark]
    S25 --> S26B[Stage 2.6B: Live route-qualified benchmark]
    S26A --> S26B
    S25 --> S27[Stage 2.7: Operational maturity and release]
    S26A --> S27
    S27 --> S3[Phase 3: Separately gated expansions]
~~~

Research and test preparation may proceed in parallel, but implementation gates remain ordered where later capabilities depend on earlier contracts.

Stage 2.5 is a mandatory prerequisite for admitting untrusted third-party operation code or any capability whose safety depends on OS-enforced isolation. It is not permission to add those operations automatically.

---

## 7. Detailed implementation roadmap

# Stage 0 — Baseline, assessment, and roadmap

**Status:** Completed as of November 29, 2026.

### Objective

Establish the verified starting point, distinguish production capability from historical research, define the target architecture, and record remaining engineering work.

### Outputs

- Current SEF commit and CI baseline identified.
- Canonical Constitution revision identified.
- Existing W1 implementation and contract reviewed.
- Historical stages and provider qualification gates reviewed.
- CMSP architecture inspected against accepted ADRs.
- Current implementation gaps and target stages documented.
- Stage 1.14/1.15 README index discrepancy identified and corrected in the Revision 1.0 publication.

### Exit condition

This roadmap is published to SEF main and linked from the root README. Stage 2.0 begins against a freshly verified post-roadmap commit.

---

# Stage 2.0 — Reusable execution core and first composable workflow

- **Status:** Completed on November 30, 2026 ([architecture](stage-2.0-architecture.md), [handoff](stage-2.0-handoff.md)).
- **Priority:** First implementation stage
- **Primary outcome:** W1 runs through the new reusable execution architecture without breaking existing public behavior.

### Objective

Introduce the minimum shared execution primitives needed to execute more than one operation and compose them into a real workflow. Do not attempt to build the whole future framework in one stage.

### 2.0.1 Baseline and compatibility lock

Before changing implementation:

- Verify current main SHA and clean worktree.
- Verify canonical Constitution SHA.
- Record current W1 output contract and public CLI/MCP behavior.
- Identify existing functions, acquisition boundaries, and tests that must remain behaviorally equivalent.
- Preserve historical benchmark and provider evidence.

If the baseline differs from the expected predecessor, stop and reconcile rather than applying the plan blindly.

### 2.0.2 Define the internal operation contract

Create a small internal representation for an operation:

- Stable ID and version.
- Closed input validation.
- Declared output schema.
- Declared capability/access class.
- Resource requirements and bounds.
- Execution handler accepting shared context.
- Structured result and error behavior.

Keep registration explicit and static. Do not introduce third-party plugin loading, import-by-path behavior, remote discovery, arbitrary shell operation, or user-defined code.

### 2.0.3 Implement the static operation registry

The registry must reject duplicate IDs and incompatible definitions, validate required contract fields, resolve an exact operation/version deliberately, and expose a read-only internal catalog. It must never silently choose between ambiguous providers or execute code during discovery.

The first operations should come from meaningful separations in W1 acquisition, not artificial one-function wrappers.

### 2.0.4 Introduce a shared execution context

Create the run-scoped context described in Section 4.5. It must use one monotonic deadline and one cancellation signal for the complete workflow. Existing command deadlines remain sub-limits of that shared deadline; the current W1 total acquisition deadline and per-command deadline are compatibility constraints until an evidence-backed revision is approved.

Reuse the existing `Reader`'s proven subprocess behavior where practical. Refactor only where needed to make ownership, budgets, cancellation, environment profiles, and evidence explicit. Do not create competing process-runner abstractions. Inventory the inherited environment used by Git and GitHub CLI before changing it; preserve authenticated read behavior while excluding GitHub credentials from unrelated children and operations.

Use injected clocks and deterministic test controls for deadline/cancellation tests.

### 2.0.5 Implement a minimal deterministic workflow runner

The first runner supports trusted, statically declared workflow definitions with exact operation-version pins and bounded JSON-compatible mappings.

It must validate the full graph before starting steps; validate input/output mappings and JSON serialization constraints; detect missing references, invalid versions, incompatible types, cycles, and ambiguous dependencies; produce deterministic topological ordering; enforce one scheduler-owned concurrency limit; propagate the shared deadline and cancellation; validate operation outputs; block dependent work after a failed prerequisite; preserve completed and independently running results; apply the run/step lifecycle contract in Section 4.6; and assemble a bounded stable final result.

The runner is the sole owner of workflow-step scheduling. Operations do not create nested work pools. The scheduler tracks actual running work until it terminates; it does not release capacity because a caller timed out or stopped awaiting a result. Cleanup failure or unverified worker termination produces `INCOMPLETE`, not clean cancellation.

Avoid a general expression language, user-supplied scripts, YAML execution, dynamic imports, remote scheduling, queues, and distributed workers.

### 2.0.6 Recompose W1 as the first real workflow

Use the existing twelve-field W1 workload and acquisition logic.

Candidate boundaries to evaluate:

1. Local Git identity and repository-state acquisition.
2. Remote GitHub identity and metadata acquisition.
3. Dependent reads for commits, refs, pull requests, and CI/check state.
4. Cross-source reconciliation and final W1 result projection.

Final boundaries must follow actual dependencies and avoid duplicated Git/GitHub reads. Local and remote identity are independent prerequisites and must be checked before their respective dependent collection paths are admitted. If local identity is unavailable or mismatched, local-dependent steps are not admitted and their W1 field states record the correct unavailable reason; the remote branch remains eligible when remote identity passes. The inverse applies when remote identity fails. Dependent steps must consume the exact identity/commit outputs that were validated, not re-read mutable identifiers or accept caller-provided targets.

The current W1 implementation fans acquisition work through `batch()` and a six-worker `ThreadPoolExecutor`. The composed graph must represent the existing fan-out and prerequisite edges under the single scheduler described in Section 4.6. Do not place the existing `batch()` pools inside workflow steps. Keep subprocess pipe-drain/write helper threads confined to the shared process service.

The W1 twelve-field result remains the compatibility oracle. Preserve field meanings, status semantics, provenance, target identity, and bounded output behavior.

### 2.0.7 Preserve existing entry points

The existing CLI command and MCP operation remain available. The old public operation becomes a compatibility facade over the new execution path rather than a second independently maintained implementation.

Preserve repo_health_v1, wpai.repo_health.v1, trackforge, all twelve W1 fields and semantics, all three supported MCP revisions, input validation/refusal behavior, output/process limits, cancellation, transport shutdown, and error behavior.

### Verification and acceptance

Required tests include:

- Registry success, duplicate IDs, invalid descriptors, exact-version mismatch, and unknown operation.
- Closed JSON-compatible input/output validation, finite-number enforcement, duplicate-key rejection, serialization depth/size limits, and rejection of non-serializable operation outputs.
- Deterministic dependency order independent of declaration order.
- Missing dependency, ambiguity, duplicate step, type mismatch, and cycle refusal.
- Shared deadline and cancellation propagation.
- Single-scheduler concurrency under concurrent W1 fan-out; regression proving operations cannot create nested/unmanaged work pools.
- Reservation retention until worker/process termination and exactly-once release after cleanup.
- Dependency failure while independent work completes.
- Output/result-size caps.
- Exception containment and cleanup failure reporting.
- Every run/step lifecycle transition, including preflight `REFUSED` with zero step starts, statically justified `SKIPPED`, and a deliberately unresponsive in-process step that must remain `INCOMPLETE` and continue consuming its actual admission slot.
- Independent local/remote identity outcomes, proving one branch's identity failure does not admit its descendants or suppress the other valid branch.
- Git/GitHub child environment profiles, proving Git does not receive GitHub credentials and no secret values enter logs/receipts.
- Existing W1 exact field contract and legacy projections.
- Existing CLI and all three MCP protocol revisions.
- Security checks proving requests cannot expand repository, path, executable, or API scope.
- Deterministic fixtures with injected clocks and fake acquisition services.

Run the complete offline suite on Python 3.10.11 and 3.14.3 with warnings as errors. Preserve historical offline checks in CI.

Any authorized local TrackForge read-only smoke test is recorded separately from synthetic CI evidence. Do not invoke model-provider sessions or modify credentials/configuration.

### Stage 2.0 exit gate

Complete only when a real W1 run passes through the registry, shared context, and workflow runner; the complete W1 public result remains compatible; dependency, cancellation, deadline, concurrency, failure, and cleanup behavior are tested; existing CLI/MCP behavior remains intact; both Python matrices and historical verifiers pass; and an architecture note/handoff records boundaries, limitations, and exact evidence.

---

# Stage 2.1 — Capability catalog and provider-neutral adapters

- **Status:** Completed on November 30, 2026 ([catalog and policy](stage-2.1-2.2-catalog-and-policy.md)).
- **Dependency:** Stage 2.0 accepted.

### Objective

Make approved workflows discoverable and invocable through stable interfaces without duplicating execution logic inside adapters.

### Deliverables

1. A versioned workflow catalog with stable IDs, versions, descriptions, accepted inputs, result contract, access classification, and limitations.
2. Capability discovery that exposes only workflows the caller is authorized to see.
3. A shared invocation API used by CLI and MCP.
4. CLI support for listing workflows, inspecting contracts, and invoking approved workflows.
5. MCP discovery/invocation mapping public tool names to workflow IDs.
6. Stable mapping of refusal, validation, cancellation, timeout, partial, and execution errors into each supported protocol.
7. Compatibility mapping for repo_health_v1.

### Design rules

- Adapters expose workflow/capability contracts, not Python implementation objects.
- A public tool name is a stable adapter identifier, not permission to invoke arbitrary internal operations.
- Discovery does not execute operations or acquire provider data.
- Adapter validation does not replace core validation.
- Every invocation is revalidated by the core.
- Untrusted catalog descriptions and operation output remain data, never trusted instructions.
- Catalog responses are bounded and deterministic.

### Tests

- Same workflow visible through CLI and MCP where policy allows.
- Protocol revisions receive semantically equivalent results.
- Discovery is read-only and does not initialize handlers.
- Unknown and unauthorized workflows are refused.
- Adapter arguments cannot bypass core validation.
- Legacy W1 behavior remains compatible.
- Repeated listing returns stable identities and ordering.

### Exit gate

A caller can discover and invoke the first workflow through the shared catalog and adapters. Adapters contain no duplicate workflow execution logic.

---

# Stage 2.2 — Authorization policy, capability scopes, and resource governance

- **Status:** Completed on November 30, 2026 ([catalog and policy](stage-2.1-2.2-catalog-and-policy.md)).
- **Dependency:** Stage 2.1 accepted.

### Objective

Formalize which operations may run, against which targets, with which authority and resources. Policy must constrain composition rather than merely annotate it.

### 2.2.1 Capability and target model

Represent authority as explicit capabilities and target scopes. Distinguish local file/repository reads, Git metadata reads, authenticated GitHub metadata reads, process execution through named approved services, network access through approved adapters, and data classes allowed in outputs.

The first release continues to allow only current fixed read-only targets. Arbitrary paths, repositories, API endpoints, commands, and executable names remain rejected.

### 2.2.2 Operation and workflow access declarations

Each operation declares needed capabilities. Each workflow declares the combined set needed by its steps. The core computes the union and checks caller authorization, policy, and host configuration before execution.

A workflow cannot gain extra authority because it chains operations or because a step returns a path, URL, token-like value, or other untrusted string.

### 2.2.3 Operation, workflow, and execution-host-instance budgets

**Operation limits:** maximum duration/sub-deadline, input/output size, process launch/command limits, and acquisition limits. Per-operation quotas are enforced by the single scheduler; an operation does not own a separate concurrency pool.

**Workflow limits:** one absolute monotonic wall-clock deadline, maximum active steps, aggregate process/acquisition attempts, aggregate result/evidence size, and aggregate work/resource budget.

**Execution-host-instance ceilings:** maximum simultaneous workflow runs and total active operation work admitted through one process-local `ExecutionHost`; aggregate child-process count for processes it owns; and memory limits only where the selected backend can genuinely measure/enforce them. These ceilings do not aggregate across separately launched SEF processes and must never be described as machine-wide Windows limits.

Do not add persistent queues simply to model admission. A bounded in-memory admission wait is sufficient initially; a cross-process broker is not.

### 2.2.4 Enforced versus cooperative controls

Every control is classified honestly:

- Hard-enforced by the OS or selected backend.
- Enforced by a bounded host-mediated resource.
- Cooperative and dependent on operation code.
- Observed but not enforced.
- Unavailable.

An in-process Python deadline is not proof arbitrary Python can be stopped. A required but unenforceable control causes refusal.

### 2.2.5 Reservations and cleanup

Reserve resources before starting work. Account for in-flight operations. Release every reservation exactly once across normal completion, startup failure, timeout, cancellation, and host shutdown—but only after the associated operation and owned child processes are verified terminal. A caller timeout, cancellation request, or suppressed response is not proof of worker termination.

The same concurrency budget applies to all workflow-step work admitted by the execution-host instance. The initial design has one scheduler and no nested operation-owned worker pools. Bounded process-I/O helper threads remain within the shared process service and have separately visible ownership/lifecycle.

### Tests

- Missing capability, denied target, widened target, invalid scope, and policy conflict.
- Workflow capability union and refusal before any step starts.
- Nested/dependent steps cannot reset workflow or execution-host-instance budgets.
- Concurrent admissions across all CLI/MCP adapters in one SEF process cannot exceed that instance's ceilings; separately launched SEF processes are distinct instances and are not aggregated.
- Reservation race, double release, startup failure, and shutdown cleanup.
- Unsupported hard-limit request is refused.
- Read-only operation cannot acquire write authority through undeclared fields or returned values.
- Sensitive evidence is not exposed outside approved result projections.

### Exit gate

Policy and resource controls are enforced at the core boundary; composition cannot expand authority; limitations are surfaced rather than overstated.

---

# Stage 2.3 — Second real workflow and reuse proof

- **Status:** Completed on November 30, 2026 — selected `wpai.w2.release_integrity` `1.0.0` ([second workflow](stage-2.3-second-workflow.md)).
- **Dependency:** Stage 2.2 accepted.

### Objective

Demonstrate the execution core is reusable beyond W1.

### Selection process

Before implementation, compare candidate WPAI workloads using concrete user value, read-only feasibility, distinctness from W1, required sources/permissions, operation shape, result contract, independent verification oracle, risk, and maintenance cost.

Choose one workflow that exercises different acquisition or validation behavior. Do not select an artificially trivial workflow simply to create a second catalog entry.

The exact workflow is selected at this gate; this roadmap does not invent a domain requirement that has not been validated.

### Deliverables

- Written workload definition and independent expected-result oracle.
- Reusable operations where a second genuine use exists.
- A second workflow using the same registry, context, policy, scheduler, and result model.
- Shared operation contracts extracted where actual reuse justifies them.
- Tests proving the core does not contain workflow-specific branches.

### Tests

- Same execution lifecycle and failure semantics as W1.
- No second scheduler, policy engine, process manager, or adapter-only bypass.
- Exact result correctness against an independent oracle.
- Failure/cancellation/deadline and partial-result coverage.
- Resource use remains within workflow and host limits.

### Exit gate

A second useful workflow is complete without requiring a redesign or special-case fork of the execution core.

---

# Stage 2.4 — Agent-authored declarative workflow plans

- **Status:** Completed on November 30, 2026 ([plans and trust boundaries](stage-2.4-2.5-plans-and-trust-boundaries.md)).
- **Dependency:** Stages 2.1, 2.2, and 2.3 accepted.

### Objective

Allow an agent to choose and compose approved capabilities rather than requiring every combination to be prewritten as a dedicated workflow. This advances the intended model: the agent decides what it needs; SEF validates and executes the proposed plan.

### Input model

An agent may submit a data-only plan containing approved operation IDs and versions, unique step IDs, explicit dependencies, validated input values and references to prior outputs, requested output projections, and a requested budget within caller-authorized ceilings.

The agent does not submit Python, shell, JavaScript, YAML scripts, arbitrary expressions, import paths, executable paths, or arbitrary URLs for execution.

### Planning and admission

The core must parse bounded input; resolve operations from the static registry; validate versions/contracts/mappings/dependencies; reject cycles, ambiguity, and missing references; compute capability/target scope; apply caller/workflow/host budgets; produce a reviewable execution plan; and admit the plan only after full preflight succeeds.

The interface must not silently execute while validation is incomplete.

### Safety properties

- No code execution from the plan.
- No dynamic operation registration.
- No implicit authority escalation.
- No arbitrary target selection.
- No hidden retry.
- No implicit writes.
- No unbounded output.
- No step bypasses the shared context.
- The validated plan identity corresponds to the exact plan admitted, not a later mutated object.

### Tests

Valid single/multi-step plans; independent steps; missing/ambiguous references; version mismatch; cycles; invalid mappings; unexpected fields; attempted code/shell/filesystem/URL escape; plan mutation after validation; deterministic plan identity/order; policy denial before execution; bounded plan/result/evidence size.

### Exit gate

An agent can submit a data-only plan from approved capabilities. The core independently validates, authorizes, schedules, and executes it without accepting arbitrary executable content.

---

# Stage 2.5 — Execution trust boundaries and backend qualification

- **Status:** Completed on November 30, 2026 — Class A (`TrustedInProcessBackend`) and Win32 Job Object Class B (`ManagedSubprocessBackend`) qualified; Class C remains `NO-GO` ([plans and trust boundaries](stage-2.4-2.5-plans-and-trust-boundaries.md)).
- **Dependency:** Core, policy, and declarative-plan behavior are stable.
- **Mandatory before:** Untrusted third-party operation code or capabilities whose safety depends on OS-enforced isolation.

### Objective

Make execution trust explicit and define which operation classes can run under which backends.

### Initial trust classes

**Class A — Trusted built-in in-process operations**

Reviewed and shipped with SEF; statically registered; expected to use the shared context; subject to code review and tests. They do not claim hard isolation from the Python host or forceful cancellation of arbitrary stuck functions. This is the only operation-code trust class required for the first framework stages.

**Class B — Constrained subprocess operations**

A future managed process backend may run an approved executable/helper with exact executable identity/path, argument-array invocation without an implicit shell, explicit working directory, environment allowlist, bounded stdin/stdout/stderr, startup/runtime/shutdown deadlines, process-tree ownership/termination, explicit exit/pipe evidence, and cleanup/recovery tests.

On Windows, process ownership must be verified against actual Job Object and process-handle behavior. A child PID disappearing is not proof of complete tree cleanup.

**Class C — Untrusted third-party operation code**

Not admitted by the initial framework. It remains NO-GO until an isolation boundary is selected and qualified. A registry, manifest, subprocess wrapper, or permission list alone is insufficient.

### Backend contract

If a backend abstraction is introduced, its contract states which resources it can grant/withhold, which limits it enforces, how cancellation/termination work, how resources are reserved/released, how failures are reported, how cleanup completion is observed, and which platforms are supported.

A backend unable to enforce a required policy must reject the request.

### CMSP influence

Use CMSP ADR 0010 and ADR 0012 as references for backend honesty, routing, aggregate budgets, and host ceilings. Do not port its WASM runtime or assume WASM automatically solves SEF isolation requirements.

A time-bounded research decision should compare viable Windows-local isolation mechanisms only when a real operation needs them. The chosen mechanism must be tested rather than assumed secure from its description.

### Tests

No operation bypasses backend dispatch; unsupported policy refuses before execution; process timeout kills owned process tree; blocked/unread pipes do not hang unboundedly; cleanup failures remain visible; cancellation/completion race without double release; environment allowlists are inspected; resource limits are measured at the scope they control; untrusted code cannot be admitted under a trusted label.

### Exit gate

SEF can state precisely which trust class an operation uses and which controls are actually enforced. Untrusted code remains excluded unless separately qualified.

---

# Stage 2.6 — Fresh end-to-end effectiveness and efficiency qualification

- **Status:** Stage 2.6A (offline controlled benchmark) completed on November 30, 2026 ([design](../outputs/stage-2.6a/design.md), [evidence](../outputs/stage-2.6a/evidence.json)); Stage 2.6B (live matched agent benchmark) remains **`OPEN`** (`live_provider_sessions = 0`, `authorized_now = 0`).
- **Dependency for the complete stage:** Stages 2.0–2.5 accepted; workload definitions and measurement schema stable. Stage 2.6A may be conducted after Stages 2.0–2.4. Stage 2.6B additionally requires a separately qualified agent-client/provider route and explicit Human Director authorization for the exact live sessions, targets, and budget.

### Objective

Determine whether the new framework makes agent-driven work materially more efficient without reducing accuracy or verification quality. Separate offline framework qualification from live agent/provider evaluation; one must not be reported as the other.

### 2.6A — Offline and controlled benchmark qualification

This gate may begin after Stages 2.0–2.4 are accepted. Use deterministic synthetic fixtures or immutable, content-addressed source snapshots to test W1 and the independently selected second workflow. Compare the framework execution path with an equivalent control path using identical source bytes, expected outputs, permissions, and validation oracles.

This phase can establish correctness, operation counts, process/API attempts visible to SEF, framework overhead, bounded output, lifecycle behavior, and reproducibility. Without a live agent-client route, it cannot establish model-token savings, provider cost, agent-turn reductions, or live agent productivity. Do not market offline fixture results as live agent-efficiency results.

### 2.6B — Live matched agent benchmark

This gate requires Stage 2.5 acceptance, completion of the 2.6A offline benchmark, and independent qualification of the exact agent-client/provider route selected for the benchmark. Route qualification is separate from SEF's execution-backend qualification. It must establish the exact client/version and route; effective account/principal and credential access/persistence boundaries; loaded tools, permissions, and configuration; process/descendant and pipe ownership; cancellation, shutdown, and cleanup; actual data disclosed to the provider; observable tool/model events; and the provenance and limits of usage/cost telemetry.

Stage 1.15's Antigravity cached ACP route remains NO-GO. No route is qualified by the presence of a provider name, successful reply, synthetic fixture, or green SEF CI. Route-specific qualification sessions and live benchmark sessions require separate explicit authorization. Do not reuse Stage 1.3's historical five-pair schedule or any previous session count as current authorization. The exact routes, model/client versions, session count, target data, and total budget must be approved before live inference begins. If no route qualifies or is authorized, 2.6B remains OPEN and no live/generalized savings claim is made.

### Benchmark design

Use at least two workloads: W1 with its exact twelve-field definition, and the independently selected second workflow. Define the control and treatment procedures, correctness oracle, primary efficiency outcome, secondary measures, inclusion/exclusion rules, and stopping rule before collecting confirmatory results.

For offline trials, use identical fixture bytes or a pinned source snapshot and record its digest. For live trials against changing repositories or services, capture the exact observed source identities and state within each pair. A pair is not matched when the relevant inputs or scope differ; report it as unmatched/excluded with the reason, not as a completed comparison.

Use matched conditions: same model/provider and exact client route within each live pair; same model/version and exposed reasoning settings; same task definition and expected result; same source-state snapshot or demonstrably equivalent input; same authorization/access scope; balanced run order; repeated independent trials; fresh baseline/treatment executions; independent answer verification; and lifecycle evidence for client, adapter, framework, and owned child processes.

Before trials, state why the sample size is adequate for the intended claim. Distinguish exploratory/descriptive trials from confirmatory comparisons. Five pairs or another small convenience sample may describe observed outcomes, but cannot establish statistical significance or generalizable savings by itself. Select uncertainty intervals or other statistical summaries appropriate to the design; do not invent a numeric sample-size threshold after seeing the results.

Provider comparisons do not substitute for matched within-provider comparisons.

### Measurements

Where exposed, collect agent-visible tool calls; workflow invocations; operation executions; process/API attempts; retries/failures; agent turns/supervision cycles; model-call count; input, cached input, cache creation, output, and reasoning tokens; provider-reported cost/usage; whole-task and phase elapsed time; framework acquisition/processing/round-trip time; result/evidence bytes; verification coverage, accuracy, completeness, discrepancy rate; and failure/timeout/cancellation/cleanup outcomes. Identify the observation source, collection boundary, units, and classification for every metric. An operation's server-side result bytes are not a proxy for model tokens or provider billing.

Every measurement is labeled directly measured, derived, estimated, or unavailable. Provider-specific token partitions are not blended without a documented normalization rule. Missing telemetry remains unavailable, not zero.

### Safeguards

Do not inspect hidden model state, private session files, or credentials to manufacture telemetry. Do not claim model-token savings from server-side result bytes. Do not compare dissimilar tasks or scopes. Do not omit failed/cancelled attempts without accounting for them. Do not treat a fixture as proof of a live provider route. Do not make provider calls without explicit route/session-budget authorization. Do not infer provider qualification from Stage 2.5 or from a successful SEF workflow. Keep sensitive transcripts and private data out of broadly readable evidence.

### Analysis

Report per-workload and per-provider paired outcomes, not just an aggregate percentage. A successful result preserves correctness and verification quality. Fewer calls with missed findings, unsupported claims, or hidden cleanup failures is not an efficiency improvement.

Separate framework cost from model planning/interpretation cost. Include setup, preflight, and lifecycle overhead in whole-task comparisons where appropriate.

### Exit gate

2.6A is complete only when the controlled comparison is reproducible, the independent W1 and second-workflow oracles pass, framework-side measurements have documented sources/limits, and observed overhead and failure modes are reported. 2.6B is complete only when a separately qualified route is explicitly authorized for the exact live study, matched trials are valid under the predeclared design, lifecycle and correctness evidence pass, and the analysis reports uncertainty and telemetry gaps. If 2.6B cannot be run safely or lawfully, it remains OPEN; 2.6A must not be promoted as a substitute. No generalized savings claim is accepted without adequate matched live evidence.

---

# Stage 2.7 — Reliability, packaging, documentation, and operational maturity

- **Status:** Completed on November 30, 2026 — `wpai-exec` `1.0.0` packaged, clean-install verified, and published ([handoff](stage-2.7-operational-maturity-handoff.md), [package](../outputs/wpai-exec-stage-2.7.zip)).
- **Dependency:** Core workflows, policies, trust declarations, and Stage 2.6A offline benchmark qualification are stable. Stage 2.6B live provider benchmarking is a separately gated evidence activity; it does not block packaging/release of the framework when no route is qualified or authorized, but no live agent-efficiency or generalized savings claim may be made while 2.6B remains open.

### Objective

Make SEF installable, diagnosable, maintainable, and dependable outside the original development/test setup.

### Deliverables

**Packaging and installation**
- Reproducible package/build procedure.
- Exact dependency and interpreter requirements.
- Package contents and integrity manifest.
- Clean installation and upgrade instructions.
- No hidden developer-only scaffolding for normal use.

**Runtime reliability**
- Defined startup and shutdown behavior.
- Bounded worker/thread/process lifecycle.
- Normal, failure, timeout, cancellation, and host-exit cleanup.
- Clear partial-result behavior.
- No resource reservation leaks.
- No unbounded queues or retained run data.
- Repeatable re-entry after failed runs.

**Diagnostics and evidence**
- Stable run and step IDs.
- Machine-readable execution receipts.
- Clear distinction among plan refusal, operation failure, partial success, and cleanup failure.
- Redaction and bounded retention rules.
- No credentials, private environment dumps, or unnecessary raw content in diagnostics.

**Documentation**
- Architecture and responsibility boundaries.
- Operation/workflow authoring guidance.
- Contract compatibility/versioning rules.
- Policy and trust-class documentation.
- Failure, cancellation, and recovery semantics.
- Supported platform/interpreter matrix.
- Installation/upgrade guide.
- Reproduction instructions for tests and benchmarks.
- Known limitations and deferred capabilities.

**CI and release**
- Preserve applicable historical offline verifiers.
- Test all supported Python versions.
- Warnings treated as errors.
- Security-relevant tests on the actual supported OS.
- Deterministic fixtures and independent output oracles.
- Build/package reproduction and integrity checks.
- Exact-commit Actions evidence for closeout.

### Exit gate

A clean install can discover and execute supported workflows through documented interfaces. Verification passes, failures are diagnosable, cleanup is accounted for, and public claims match implementation.

---

## 8. Phase 3 — Future expansions behind separate gates

These are possible directions after Stage 2.7. They are not implied deliverables of the current roadmap and must not be pulled into Stage 2 merely because the architecture could eventually support them.

### 8.1 Write-capable operations

Write support changes the risk profile substantially and requires a separate design, approval, and test programme.

Required controls should include:

- Explicitly classified mutating operation.
- Exact target and action scope.
- Human authorization for consequential external actions.
- Read-only preflight and proposed action plan.
- Dry-run/preview where meaningful.
- Approval bound to exact target, arguments, and proposed change.
- Preconditions and stale-state checks.
- Idempotency key or duplicate-action control where supported.
- Auditable before/after evidence.
- Failure and ambiguous-outcome semantics.
- Recovery, compensation, or manual intervention instructions.

A timeout after a remote write does not prove the write failed. The framework must not blindly retry it.

A future write design may consider prepare/commit/abort and compensation patterns but must not claim universal rollback for external systems that do not provide it.

### 8.2 Long-running and resumable workflows

Add persistent execution only if real workloads cannot reasonably finish inside a bounded request.

A separate design must define durable run identity, checkpoint semantics, resume eligibility, lease/ownership behavior, cancellation after restart, stale-run detection, duplicate invocation control, result retention/privacy, and version compatibility when a workflow changes during a paused run.

Do not add a database, background service, or persistent scheduler pre-emptively.

### 8.3 Third-party operation packages

External operations need supply-chain and trust controls absent from the initial static registry.

Before implementation, specify author identity/provenance, immutable artifact identity, version/compatibility contract, signature or trusted-source policy where required, installation/update authorization, revocation/removal, dependency closure, runtime isolation, resource accounting, and audit/recovery.

CMSP package studies can inform separation of metadata, immutable bytes, exact project pins, and retention roots. They must not be transplanted as a prebuilt SEF package manager.

### 8.4 Provider-specific adapters and native routes

Provider-specific adapters may eventually improve integration, lifecycle observation, or telemetry. They remain optional edges around the provider-neutral core.

A native route must be qualified independently for exact client/version identity, actual execution route, process/resource ownership, cancellation/shutdown, credential/account-state boundaries, data access/provider-side effects, tool-result observability, usage/token telemetry, and required authorization.

Stage 1.15's NO-GO findings remain in force until exact gaps are closed. A provider's name or successful response is not evidence of safe isolation. Stage 2.5 qualifies SEF's own operation execution boundaries only; it does not qualify Codex, Grok, Gemini, Antigravity, ACP, or any other agent-client route. A selected agent-client route requires its own version-, account-, lifecycle-, permissions-, data-flow-, and telemetry-specific qualification before live benchmark use.

### 8.5 Remote and distributed execution

Remote workers, shared queues, multi-host scheduling, and distributed execution introduce network trust, identity, replay, durability, and deployment concerns. They require a separate architecture and threat model.

Keep the initial SEF core local and bounded until measured workloads demonstrate that remote execution is necessary.

### 8.6 Autonomous scheduling

No autonomous scheduler is part of this roadmap. Any periodic/background execution requires separate authorization, run ownership, budget, notification, cancellation, and audit semantics.

---

## 9. Cross-cutting engineering requirements

These requirements apply to every implementation stage.

### 9.1 Contract and version discipline

- Public contracts are versioned.
- Breaking changes require deliberate migration.
- Input/output schemas are closed by default.
- Unknown fields do not silently gain meaning.
- Compatibility is tested at the actual consumer boundary.
- Legacy W1 remains an explicit compatibility surface until separately approved migration removes it.

### 9.2 Determinism

- Deterministic planning and result ordering.
- Stable tie-breaking.
- No reliance on incidental dictionary, filesystem, or thread completion order.
- Injectable clocks and resource controls in tests.
- No wall-clock sleeps as the sole synchronization oracle.
- External observations retain timestamps and source identity.

### 9.3 Failure semantics

For each new operation/workflow behavior, test invalid input, missing dependency, ambiguous dependency, cyclic workflow, source unavailable, partial source response, operation exception, deadline, cancellation, host shutdown, oversized output, downstream block, independent sibling success, cleanup failure, and duplicate/concurrent invocation where relevant.

The framework must never label incomplete cleanup as clean success.

### 9.4 Security and privacy

- Treat repository, provider, file, and agent-supplied values as untrusted.
- Validate shape, size, encoding, paths, identifiers, and allowed values.
- Never turn untrusted output into instructions or executable code.
- Never commit credentials or private account state.
- Use the narrowest possible process, filesystem, account, and network authority.
- Keep CI read-only and disable credential persistence unless a documented test requires otherwise.
- Review logs, artifacts, and public documentation for private data before publication.

### 9.5 Testing and evidence

- Write tests against intended behavior, not merely current behavior.
- Preserve independent correctness oracles.
- Test the actual adapter/consumer, not only internal functions.
- Retain warnings-as-errors.
- Re-run affected historical checks when their source/dependencies change.
- Label source tests, synthetic integration tests, live local tests, provider tests, and deployment tests as distinct evidence classes.
- A successful suite does not prove a provider route, production deployment, or untested platform.

### 9.6 Maintainability

- Prefer a small number of cohesive primitives.
- Generalize only where actual reuse exists or a concrete boundary requires it.
- Avoid duplicate process management, duplicate schemas, and multiple execution paths with subtly different semantics.
- Do not introduce dependencies without demonstrated need, pinned provenance, and license/security review.
- Keep the core domain-neutral and operations domain-specific.

### 9.7 Stage execution and version control

At the start of each stage:

1. Recheck remote main and branch inventory.
2. Verify expected predecessor commit or reconcile a moved baseline.
3. Freeze the applicable canonical Constitution revision.
4. Read current project instructions and affected contracts.
5. Record scope, acceptance criteria, risks, and rollback/recovery approach.
6. Identify actions requiring additional human authorization.

During a stage, work in coherent buildable checkpoints, keep unrelated changes out, do not overwrite unexpected remote changes, preserve historical evidence unless a correction is necessary, and update documentation with implementation changes.

At closeout, run local tests and the required warnings-as-errors matrix; run applicable historical verifiers; verify package/build artifacts where applicable; inspect the full diff for security, privacy, scope, and documentation errors; publish only authorized scope; verify exact resulting main SHA and hosted checks; and record skipped, unavailable, and failed checks.

A green CI run applies only to the exact commit and test surface that ran.

---

## 10. Risk register and mitigations

| Risk | Why it matters | Required mitigation |
|---|---|---|
| Overengineering | Framework becomes larger than the problems it solves | Build only abstractions needed by W1 and a second real workflow |
| W1 regression | Historical correctness and compatibility can be lost | Preserve twelve-field oracle, protocol tests, and legacy facade |
| Duplicated execution paths | Old/new process handling diverges | Reuse and generalize the existing acquisition boundary |
| False sandbox claims | In-process Python can bypass cooperative controls | Explicit trust classes and enforced/cooperative labels |
| Nested schedulers | W1 pools combine with a workflow scheduler and exceed intended concurrency | One execution-host-instance scheduler owns all step admission; migrate W1 fan-out beneath it |
| False cancellation success | The caller stops waiting while an in-process worker remains alive | Explicit lifecycle states; hold reservations until termination; report `INCOMPLETE` when termination is unverified |
| Budget scope overstatement | Process-local counters are described as machine-wide limits | Define ceilings per `ExecutionHost` process; add cross-process coordination only as a separate justified design |
| Environment credential leakage | Broad inherited environment exposes credentials to unrelated subprocesses | Named process environment profiles; scope authentication to the approved child; test variable visibility without logging values |
| Budget reset through composition | Nested steps exceed total host limits | Shared context, reservations, and execution-host-instance ceilings |
| Nondeterministic workflows | Plans/results become hard to reproduce | Static definitions, stable topological order, deterministic result order |
| Misrepresented partial results | Agents act on incomplete evidence | Explicit status, completeness, and provenance |
| Untrusted text influences agent | Repository/provider output contains prompt injection | Treat output as data; preserve source labels |
| Retry duplicates effects | Timeout leaves remote outcome unknown | No automatic retry initially; require idempotency |
| Premature write support | External mutations are consequential and hard to reverse | Separate authority, preview, approval, and recovery |
| Provider research consumes roadmap | Research expands without improving core capability | Freeze provider line until capability requires requalification |
| Unmeasured efficiency claims | Fewer calls may hide correctness/lifecycle regression | Fresh matched trials and independent oracle |
| Third-party code escapes limits | Registry is not a sandbox | No untrusted code before isolation is qualified |
| Persistent infrastructure too early | Databases/queues create operational complexity | Add only when real long-running workflows require them |
| Historical evidence drift | New code makes old reports misleading | Preserve hashes, label historical evidence, rerun affected verifiers |

---

## 11. Overall definition of done

The current roadmap's end state is reached when all of the following are demonstrated.

### Capability
- More than one meaningful registered operation exists.
- Multiple workflows compose those operations.
- A second real workflow proves core reuse.
- An agent can discover approved workflows and submit a validated declarative plan.
- The execution core controls every admitted step.

### Control
- Operations and workflows have closed, bounded JSON-compatible contracts and exact initial version pins.
- Dependency graphs are validated deterministically before work starts.
- Capability and target scopes are centrally checked.
- One scheduler owns step concurrency per execution-host instance; operations cannot create unaccounted work pools.
- Workflow budgets and execution-host-instance ceilings are shared and bounded; no machine-wide guarantee is implied across multiple processes.
- Unsupported security/resource guarantees cause refusal.
- Subprocess environment profiles and credential boundaries are explicit and tested.
- Read-only remains the default.

### Reliability
- Run and step lifecycle transitions are explicit and tested.
- Cancellation and deadlines propagate across a run; `CANCELLED` requires verified termination, and unresolved workers/cleanup produce `INCOMPLETE`.
- Step failure blocks dependents while preserving valid independent results.
- Resource reservations remain held until owned work is terminal and are released exactly once.
- Cleanup is reported accurately.
- Results are bounded and preserve provenance.
- CLI and MCP adapters share one execution path.

### Compatibility and evidence
- W1 retains its established contract or has an approved migration.
- Supported Python and MCP compatibility tests pass.
- Historical offline verifiers remain valid or receive documented evidence-backed corrections.
- A controlled offline benchmark (2.6A) measures correctness and framework-side cost on immutable inputs.
- The framework delivery definition of done does not require live provider activity: 2.6B remains a separately gated live-evidence qualification, and no live agent-efficiency or generalized savings claim is permitted until its route and study gates pass.
- Claims are traceable to evidence and known limits.

### Operational maturity
- Installation and package reproduction are documented.
- Supported environments and trust boundaries are explicit.
- Failure and recovery behavior is documented.
- Diagnostics do not expose secrets or unnecessary private data.
- Exact-commit CI and handoff evidence are available.

Reaching this definition of done does not automatically authorize writes, untrusted packages, remote execution, or autonomous scheduling. Those remain separate decisions.

---

## 12. Roadmap governance and change control

This document is the authoritative development sequence for SEF unless the Human Director changes its scope or approves a reasoned revision.

A revision identifies what changed, why the existing plan no longer fits the evidence or intent, which dependencies/acceptance criteria changed, whether compatibility/security/authorization boundaries changed, and which assumptions are superseded.

Do not silently skip a stage because an implementation appears to work. If a stage is merged, split, deferred, or cancelled, record the reason and evidence.

Each stage receives its own focused implementation objective derived from this roadmap. The objective names exact components/files in scope, explicit non-goals, acceptance criteria, test commands, evidence artifacts, and stop conditions. This roadmap does not replace stage-level engineering instructions.

Provider qualification, write authority, third-party execution, persistent jobs, remote execution, and autonomous scheduling require separate authorization where applicable. A future stage description is not permission to perform those actions.

---

## 13. Immediate next action

Stages **2.0, 2.1, 2.2, 2.3, 2.4, 2.5, 2.6A, and 2.7** (`wpai-exec` `1.0.0`) are complete and verified on `main` (see [stage-2.7-operational-maturity-handoff.md](stage-2.7-operational-maturity-handoff.md)).

No further unapproved implementation or live provider activity is scheduled automatically. Any subsequent objective must be explicitly scoped and authorized behind one of two separate gates:

1. **Stage 2.6B — Live matched agent benchmark (`OPEN`):** Requires (a) independent qualification of a concrete agent-client/provider route for exact client/version identity, account/credential boundaries, process/pipe lifecycle, data disclosure, and usage telemetry (Stage 1.15's cached Antigravity ACP route remains `NO-GO`), and (b) explicit Human Director authorization for exact routes, model versions, session count, target data, and total budget before any live inference runs. Until 2.6B passes, no live agent-efficiency or generalized savings claim may be made.
2. **Phase 3 expansions (Section 8.1–8.6):** Write-capable operations, long-running/resumable workflows, third-party Class C operation packages, provider-specific native routes, remote/distributed execution, and autonomous scheduling each require their own dedicated design, threat model, and Human Director approval before implementation begins.

Every future invocation must resolve and verify the then-current accepted canonical WPAI Constitution `main` SHA at invocation start, preserve all frozen historical artifacts (`outputs/stage-1.15/historical.sha256`), and maintain `repo_health_v1`, `release_integrity_v1`, and MCP (`2025-06-18`, `2025-11-25`, `2026-07-28`) compatibility unless a deliberate migration is approved.

**The agent decides what work is needed. SEF validates the request and provides the controlled machinery to execute it. The result must be bounded, observable, and verifiable.**

That is the system this roadmap builds and governs.
