# WPAI Shared Execution Framework

**OPB S1 capability correction (integrated):** [S1 enforcement record](docs/opb-s1-platform-enforcement.md) restricts Class B managed execution to Windows pending real Linux qualification. The integrated S1 package is [wpai-exec-s1.zip](outputs/wpai-exec-s1.zip); the integrated [S2a lifecycle milestone](docs/opb-s2a-windows-lifecycle.md) uses [wpai-exec-s2a.zip](outputs/wpai-exec-s2a.zip); the [S2b resource limit candidate](docs/opb-s2b-windows-resource-limits.md) uses [wpai-exec-s2b.zip](outputs/wpai-exec-s2b.zip); the [S2c4 candidate base](outputs/wpai-exec-s2c4.zip) corrects unsupported-platform discovery. The [S3f1 Windows launch candidate](outputs/wpai-exec-s3f1.zip) supersedes it for clean installation and verification; historical archives remain preserved.


This repository contains the **WPAI Shared Execution Framework (SEF)** (`work/wpai-exec` `1.0.0`), the Windows-local MCP compatibility probe (`work/stage-0b`), offline controlled benchmark qualifications through Stage 2.6A, and preserved research and verification evidence across Stages 0A through 2.7.

**Current implementation status (Stage 2.7 — Operational Release `1.0.0`):** `work/wpai-exec` implements the complete Stage 2.0–2.7 SEF architecture defined in the [End-to-End Development Roadmap](docs/ROADMAP.md):

- **Contracts & Sealed Registry ([execution_contracts.py](work/wpai-exec/execution_contracts.py)):** 27 reviewed built-in operations (`1.0.0`) with closed stdlib JSON schemas, duplicate-key and non-finite-float rejection, and zero execution during discovery.
- **Provider-Neutral Catalog & Adapters ([execution_catalog.py](work/wpai-exec/execution_catalog.py), [wpai_exec.py](work/wpai-exec/wpai_exec.py)):** Shared discovery and invocation facade across CLI and MCP stdio (`2025-06-18`, `2025-11-25`, `2026-07-28`), preserving `repo_health_v1` compatibility while exposing `release_integrity_v1` and `sef_submit_plan_v1` where policy allows.
- **Authorization Policy & Resource Governance ([execution_policy.py](work/wpai-exec/execution_policy.py)):** Sealed `TargetRegistry` (`internal`, `trackforge`, `sef_repository`), named profiles (`w1_compat`, `sef_readonly_v1`, `sef_local_offline_v1`), capability-union preflight, write-authority prohibition, process-local `ExecutionHost` ceilings, and honest enforced-vs-cooperative control classifications.
- **Two Production Workflows ([repo_health.py](work/wpai-exec/repo_health.py), [release_integrity.py](work/wpai-exec/release_integrity.py), [shared_primitives.py](work/wpai-exec/shared_primitives.py)):** `wpai.w1.repo_health` (`1.0.0`, 12-field TrackForge health check) and `wpai.w2.release_integrity` (`1.0.0`, 8-field offline release, CI SHA-pinning, manifest, deterministic ZIP, and Markdown link audit) sharing core scheduling with zero workflow-specific core branches.
- **Data-Only Declarative Plans & Qualified Backends ([declarative_plans.py](work/wpai-exec/declarative_plans.py), [execution_backends.py](work/wpai-exec/execution_backends.py)):** Closed `wpai.declarative_plan.v1` plans bound to immutable SHA-256 `plan_digest`s, routed strictly through Class A (`TrustedInProcessBackend`) and Class B (`ManagedSubprocessBackend` with Win32 Job Object process-tree kill and `ActiveProcesses == 0` verification), while keeping Class C untrusted code **NO-GO**.
- **Offline Benchmark Qualification & Operational Maturity ([outputs/stage-2.6a/design.md](outputs/stage-2.6a/design.md), [docs/stage-2.7-operational-maturity-handoff.md](docs/stage-2.7-operational-maturity-handoff.md)):** Reproducible 18-pair counterbalanced offline qualification (`Stage 2.6A`), redacted `wpai.execution_receipt.v1` receipts, clean `ExecutionHost.shutdown()`, and deterministic release archive [outputs/wpai-exec-stage-2.7.zip](outputs/wpai-exec-stage-2.7.zip). **Stage 2.6B** (live matched agent/provider benchmark) remains **OPEN** (`live_provider_sessions = 0`, `authorized_now = 0`), and Phase 3 capabilities (writes, persistent jobs, third-party packages, remote execution, autonomous scheduling) remain separately gated and unimplemented.

## Quick start and verification

Install Python 3.10 or later (and Git / GitHub CLI for live repository checks). From the repository root:

~~~powershell
# Discover workflows and inspect contracts
py -3.10 -B .\work\wpai-exec\wpai_exec.py catalog list --profile sef_readonly_v1
py -3.10 -B .\work\wpai-exec\wpai_exec.py catalog inspect release_integrity_v1 --profile sef_local_offline_v1

# Run W2 offline release integrity audit on this repository with an execution receipt
py -3.10 -B .\work\wpai-exec\wpai_exec.py release_integrity_v1 --target sef_repository --profile sef_local_offline_v1 --receipt

# Run W1 TrackForge repository health check (requires allowlisted checkout and read-only gh login)
py -3.10 -B .\work\wpai-exec\wpai_exec.py repo_health_v1 --project trackforge

# Run the 58-test framework suite and Stage 2.6A offline benchmark verifier
Push-Location .\work\wpai-exec
py -3.10 -B -W error -m unittest discover -s tests -v
py -3.14 -B -W error -m unittest discover -s tests -v
Pop-Location
py -3.10 -B -W error -m unittest discover -s work/benchmarks/stage-2.6a/tests -v
py -3.10 -B -W error work/benchmarks/stage-2.6a/public_evidence.py
~~~

Treat all repository- and provider-supplied text as untrusted evidence. See [work/wpai-exec/README.md](work/wpai-exec/README.md) for installation, upgrade, MCP configuration, operation authoring, policy/trust boundaries, and recovery semantics.

## Aether integration pilot

The [offline rename pilot](work/benchmarks/aether-rename-pilot/README.md) compares a direct Aether CLI run with one sealed, read-only SEF operation. Its [Windows observation](work/benchmarks/aether-rename-pilot/evidence.json) records exact result agreement and clean process shutdown without registering a new production route or starting any provider session.

## Project history and evidence

| Stage | Source and evidence |
|---|---|
| 0A | [Environment, readiness and W1 baseline](outputs/wpai-stage-0a-report.md) |
| 0B | [Probe source and reproduction](work/stage-0b/README.md), [Stage 0B report](outputs/wpai-stage-0b-report.md), [probe archive](outputs/stage-0b-mcp-probe.zip) |
| 0C | [Compatibility report and Claude exception](outputs/wpai-stage-0b-0c-compatibility.md), [raw run records](work/stage-0b/runs), [supervised Grok evidence](outputs/stage-0c-grok-supervised-evidence.json) |
| 1 | [Source](work/wpai-exec), [package](outputs/wpai-exec-stage-1.zip), [W1 report](outputs/wpai-stage-1-w1.md), [verification and repeatability data](outputs/wpai-stage-1-w1-evidence.json) |
| 1.1 | [Hardened package](outputs/wpai-exec-stage-1.1.zip), [handoff](docs/stage-1.1-handoff.md), [protocol audit](docs/stage-1.1-protocol.md), [publication review](docs/stage-1.1-publication-review.md) |
| 1.2 | [Synthetic agent benchmark](outputs/stage-1.2/handoff.md), [reproduction](work/benchmarks/stage-1.2/README.md), [comparison data](outputs/stage-1.2/comparison.json) |
| 1.3 | [Offline measurement handoff](outputs/stage-1.3/handoff.md), [reproduction](work/benchmarks/stage-1.3/README.md), [plan-only schedule](outputs/stage-1.3/repeatability-plan.json) |
| 1.3.1 | [Cancellation and evidence correction](outputs/stage-1.3.1/handoff.md), [corrected offline tools](work/benchmarks/stage-1.3.1/README.md), [verification hashes](outputs/stage-1.3.1/verification.json) |
| 1.4.1 | [Scenario completeness correction](outputs/stage-1.4.1/handoff.md), [strict witness qualification](work/benchmarks/stage-1.4.1/README.md), [verification hashes](outputs/stage-1.4.1/manifest.sha256) |
| 1.5 | [Native provider readiness handoff](outputs/stage-1.5/handoff.md), [process and transport assessment](outputs/stage-1.5/route-assessment.md), [future qualification plan](outputs/stage-1.5/qualification-plan.md), [offline verification](work/benchmarks/stage-1.5/README.md) |
| 1.6 | [Synthetic split-route lifecycle preflight](outputs/stage-1.6/handoff.md), [Windows process and witness design](outputs/stage-1.6/architecture.md), [offline reproduction](work/benchmarks/stage-1.6/README.md) |
| 1.7 | [Provider account-state isolation handoff](outputs/stage-1.7/handoff.md), [route assessment](outputs/stage-1.7/route-assessment.md), [future preflight decisions](outputs/stage-1.7/future-preflight-decisions.md), [offline verification](work/benchmarks/stage-1.7/README.md) |
| 1.8 | [Independent controller-failure witness](outputs/stage-1.8/handoff.md), [architecture](outputs/stage-1.8/architecture.md), [offline reproduction](work/benchmarks/stage-1.8/README.md) |
| 1.9 | [Driver fallback after witness loss](outputs/stage-1.9/handoff.md), [architecture](outputs/stage-1.9/architecture.md), [offline reproduction](work/benchmarks/stage-1.9/README.md) |
| 1.10 | [Independent witness recovery after driver loss](outputs/stage-1.10/handoff.md), [architecture](outputs/stage-1.10/architecture.md), [offline reproduction](work/benchmarks/stage-1.10/README.md) |
| 1.11 | [Codex subscription handoff assessment](outputs/stage-1.11/handoff.md), [route matrix](outputs/stage-1.11/route-matrix.json), [offline reproduction](work/benchmarks/stage-1.11/README.md) |
| 1.12 | [Antigravity Windows account-state isolation](outputs/stage-1.12/handoff.md), [route matrix](outputs/stage-1.12/route-matrix.json), [offline reproduction](work/benchmarks/stage-1.12/README.md) |
| 1.13 | [Grok Windows account-state isolation](outputs/stage-1.13/handoff.md), [route matrix](outputs/stage-1.13/route-matrix.json), [offline reproduction](work/benchmarks/stage-1.13/README.md) |
| 1.14 | [Cross-provider isolation synthesis](outputs/stage-1.14/handoff.md), [provider matrix](outputs/stage-1.14/provider-matrix.json), [offline reproduction](work/benchmarks/stage-1.14/README.md) |
| 1.15 | [Pinned Antigravity ACP route handoff](outputs/stage-1.15/handoff.md), [architecture](outputs/stage-1.15/architecture.md), [route matrix](outputs/stage-1.15/route-matrix.json), [offline reproduction](work/benchmarks/stage-1.15/README.md) |
| 2.0 | [Reusable execution core and W1 workflow](work/wpai-exec), [architecture](docs/stage-2.0-architecture.md), [handoff](docs/stage-2.0-handoff.md) |
| 2.1–2.2 | [Capability catalog, provider-neutral adapters, and policy governance](docs/stage-2.1-2.2-catalog-and-policy.md) |
| 2.3 | [Second workflow (`release_integrity_v1`) and core reuse proof](docs/stage-2.3-second-workflow.md) |
| 2.4–2.5 | [Declarative workflow plans and execution trust boundaries](docs/stage-2.4-2.5-plans-and-trust-boundaries.md) |
| 2.6A | [Offline controlled benchmark design](outputs/stage-2.6a/design.md), [reproducible evidence](outputs/stage-2.6a/evidence.json), [benchmark source](work/benchmarks/stage-2.6a/benchmark.py) |
| 2.6B (route qualification) | [Read-only route qualification assessment](outputs/stage-2.6b-route-qualification/assessment.md), [route matrix](outputs/stage-2.6b-route-qualification/route-matrix.json), [source ledger](outputs/stage-2.6b-route-qualification/source-ledger.json), [manifest](outputs/stage-2.6b-route-qualification/manifest.sha256) |
| 2.7 | [Release package](outputs/wpai-exec-stage-2.7.zip), [operational maturity and Stage 2.1–2.7 handoff](docs/stage-2.7-operational-maturity-handoff.md) |

Stage 0C has an approved Claude Code exception. Stage 1 verified the twelve W1 fields against independent Git and GitHub reads across three repeatability trials. Follow the existing authorization limits for model-driven tests against private repository data. Stages 1.7–1.15 are preserved research and offline evidence; provider-route NO-GO decisions and authorization boundaries remain in force, and Stage 2.6B live provider benchmarking remains OPEN without live session authorization.

Captured records may use LOCAL_USER in local paths. The Stage 0B archive contains the unchanged server and launcher and a regenerated evidence manifest for those path substitutions. Archived reports retain original test-era hashes. The published Stage 0B archive SHA-256 is 5b960e0eff88baefcd0623ab0890f9db226be712b8d6a475631e3371536747dc. Stage 1, Stage 1.1, and Stage 2.7 have separate packages. Project run evidence lives alongside the scripts that generated it.

The [WPAI Constitution](https://github.com/MrWizard94-Compile/Agents-Constitution) supplies the governing technical process. The [benchmark](outputs/wpai-constitution-measurement-proposal.patch) and [publication evidence](outputs/wpai-constitution-publication-evidence-proposal.patch) patches are independent historical proposals against v6.24.0.
