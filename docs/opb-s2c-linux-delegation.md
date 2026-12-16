# OPB S2c1 — Linux delegated cgroup qualification

Status: S2c1b positive kernel fixture qualification PASS on the recorded delegated host; S2c2a SEF-context candidate pending. Production S2c/G1 remain OPEN. S2b exact c29dc1b14707fee9b111b742675fd8e3172ca979 passed staging workflows 49614697441, 49614697389, 49614698206 and was integrated. Canonical law observed 0b9c52ee9026bee33aa4a01c5e61c6c2723455d6; full local mirror/SOP/gate verification remains open.

## Selection and boundary

Linux cgroup v2 provides hierarchical memory.max, pids.max (tasks, including threads), cgroup.kill and cgroup.events populated. Windows job commit limits are not equivalent to Linux charged memory. Disable swap for the fixed fixture, verify exact readback and report memory.events/pids.events. No process-group-only fallback, no sudo, no host policy edits. See https://docs.kernel.org/admin-guide/cgroup-v2.html and https://systemd.io/CGROUP_DELEGATION/.

The local execution container has cgroup2 mounted read-only and root UID; it cannot qualify delegation. The experimental harness requires a fresh dedicated non-root systemd scope with user.delegate marker and memory/pids controllers, only the supervisor present, no existing subgroups. It moves its own supervisor into a separate leaf and enables controllers only under that scope. Host-provided delegation is a prerequisite, not something arbitrary workload input can select.

A fixed trusted Python trampoline waits on a private inherited pipe; supervisor verifies process membership and caps before granting the byte permitting exec. On failure, closing the gate prevents workload execution. The trampoline's initial allocations occur outside the job; this is not atomic clone3 placement or a hard bound on bootstrap memory. Workloads are reviewed fixed fixtures, not hostile code. Same-UID cgroup migration privileges, external supervisor death, strict startup timeout, and cleanup recovery are not qualified; production admission must stay closed. Future production design must address membership escape, owner crash, inherited file descriptors, resource reservations and registry binding.

## Qualification

Positive actual-kernel fixtures: small allocation vs OOM-killed oversized allocation with memory.events evidence; fork success vs pids.max EAGAIN with counter; session-detached descendant after root exit; timeout; cancellation; bounded capture; injected pre-attachment refusal and empty cgroup proof. Each fixture independently checks cgroup.events and pids.current and removes its job leaf. Negative tests run independently of delegation. Workflow OPB S2c Linux delegation probe attempts a user scope on Ubuntu 24.04, prints PASS/OPEN evidence, fails on unexpected errors. A green run with OPEN is not positive qualification. No workflow credentials or privileged provisioning requested.

Run on a host with existing user delegation:
```sh
systemd-run --user --scope --property=Delegate=yes python3 -B -W error work/benchmarks/opb-s2c/probe.py --report /tmp/sef-s2c-report.json
```
Use a fresh scope. Exit 77 means missing prerequisites, not success. Preserve the report and actual environment identity before accepting. If the CI host cannot supply delegation, run this on an authorized appropriately delegated Linux machine; do not weaken the check or change host policies.

## Next

Qualify actual kernel results, then integrate a host-owned Linux execution backend with verified authority and no arbitrary cgroup selection, lifecycle/resource accounting and actual OPB-compatible job. Preserve Windows and all historical tests. No package source changes or new production admission in this increment; S2b distribution remains current. No paid inference, no constitutional amendment.

## S2c1 CI disposition and S2c1b prerequisite correction

Integrated harness 50f1d39512345543247cc0e6c8448a54dd0ce5fa: staging runs 49688142628, 49688142633, 49688143010 and 49688142794 all succeeded as workflows. Kernel probe job 153054662026 executed three negative controls, but explicitly returned OPEN ("cannot verify delegated scope"); no positive enforcement evidence. Integration preserves test infrastructure only, not Linux admission. Local Git DNS remains unavailable and cgroup2 is read-only with root UID.

S2c1b queries the fixed systemd user manager for Id, ActiveState, Delegate and ControlGroup, binds them to actual /proc membership, and checks the delegation xattr where available. An absent/unsupported marker alone is not disqualifying when exact manager identity matches; contradictory marker or access failure remains a refusal. systemd documents the marker as conditional on kernel/systemd support (https://systemd.io/CGROUP_DELEGATION/). Require exact sole process, no child groups, real write access, available memory/pids controllers, verified supervisor migration, and actual controller readback before creating fixture jobs. Report specific failed check and errno plus bounded host evidence; never interpret a manager property as kernel enforcement. New negative controls cover mismatched unit identity, absent marker, conflicting marker and access failure. No privilege changes or production backend modification.

Fresh actual-kernel evidence still required. If prerequisites remain OPEN, identify the exact unavailable facility and use a separately authorized delegated host; no green-color substitution. Constitutional mirror/SOP/gate verification remains open; no canonical amendment.

## S2c1b actual-kernel acceptance and S2c2a candidate

Exact 87f7f7e6689c21c16cd360dce43a7e3a9769ffed passed all four staging workflows and was integrated. Linux run 49690005314, job 153060991631 produced real PASS on Linux 7.0.0-1020-azure / Python 3.14.3, non-root UID 1001, delegated memory and pids controllers, absent optional marker (errno 61). The 64 MiB oversized allocation reached the memory ceiling, produced OOM group-kill and exit -9; task-limit denial recorded pids.events max=1; detached descendant, timeout, cancellation, bounded capture and attachment refusal passed. All eight workload cgroups ended empty (pids.current=0). [Exact emitted report](../outputs/opb-s2c/kernel-qualification-87f7f7e.json) retained with run and commit identity. Six portable negative controls passed. This is not production admission.

S2c2a adds an opt-in, serial, host-owned candidate using the existing Job primitive, ManagedCommandSpec, ExecutionContext, host reservations and ProcessLifecycleTracker. Actual process membership and kernel limits precede workload exec. Nonblocking binary stdin and stdout/stderr, bounded input/capture, runtime and startup checks, exact kernel evidence and cgroup removal precede verified reservation refund. Unresolved cleanup holds the reservation and blocks reuse; no claim of automatic recovery. A separate Linux outcome preserves charged-memory/task semantics rather than inventing Windows process totals. Scope ownership is rechecked on each call; no ambient environment, arbitrary scope passed through an operation, or production registry admission. Trampoline pre-placement allocations and blocked Popen remain outside hard startup enforcement; same-UID migration/owner crash remain OPEN. Native fixture tests exercise real SEF-context binary parity, blocked stdin timeout/cancellation, memory/task ceilings, detached cleanup, capture budget, failed attachment and quota/env/production refusals. Existing kernel fixtures and all Windows, Aether, historical package gates unchanged. Candidate is not shipped in the current distribution; no production backend or registry modification. Fresh kernel report must contain nine candidate cases to claim candidate PASS. If prerequisites are unavailable, disposition stays OPEN.

Next: qualify supervisor-loss cleanup and membership escape boundary for reviewed workloads; move the reusable runner into the package with separately authorized host selection and real OPB-compatible workload, then qualify before enabling Linux. Local Git DNS, law mirror, SOP and Section 0 gate verification remain outstanding; canonical law observed 0b9c52ee9026bee33aa4a01c5e61c6c2723455d6. No constitutional amendment or privilege expansion.
