# WPAI Shared Execution Framework

This repository contains the Windows-local MCP compatibility probe, the Stage 2.0 reusable execution core and composed W1 repository-health workflow, and the research and verification evidence through Stage 2.0.

**Current implementation status (Stage 2.0):** `work/wpai-exec` (`0.2.0`) implements the minimum reusable SEF execution core: versioned operation descriptors with closed JSON-compatible schemas ([execution_contracts.py](work/wpai-exec/execution_contracts.py)), a static sealed operation registry, a single run-scoped `ExecutionContext`, one authoritative `ExecutionHost` step scheduler per SEF process ([execution_core.py](work/wpai-exec/execution_core.py)), named `git` and `github_cli` subprocess environment profiles, and the 27-step deterministic `wpai.w1.repo_health` (`1.0.0`) workflow ([repo_health.py](work/wpai-exec/repo_health.py)). Public CLI and MCP entry points ([wpai_exec.py](work/wpai-exec/wpai_exec.py)) expose `repo_health_v1` (`wpai.repo_health.v1`) for the fixed allowlisted TrackForge checkout/repository as a compatibility facade over that workflow. Public capability catalogs and generalized discovery (Stage 2.1), full policy/budget governance (Stage 2.2), a second production workflow (Stage 2.3), agent-authored declarative plans (Stage 2.4), untrusted-code isolation backends (Stage 2.5), fresh comparative benchmarks (Stage 2.6), and release packaging maturity (Stage 2.7) remain planned future stages and are not yet implemented.

**Development plan:** see the [End-to-End Development Roadmap](docs/ROADMAP.md). It defines the target architecture, Stage 2 sequence, CGP-inspired design decisions, dependencies, security boundaries, acceptance gates, and later separately gated capabilities. The roadmap is a plan, not a claim that future capabilities already exist.

## Run the repository health check

Install Python 3.10 or later, Git, and GitHub CLI. `repo_health_v1` uses the allowlisted TrackForge checkout and an existing GitHub login with read access to that repository. From the repository root, run the CLI or its tests.

~~~powershell
py -3.10 -B .\work\wpai-exec\wpai_exec.py repo_health_v1 --project trackforge
Push-Location .\work\wpai-exec
py -3.10 -B -W error -m unittest discover -s tests -v
py -3.14 -B -W error -m unittest discover -s tests -v
Pop-Location
~~~

The same `wpai.repo_health.v1` operation is available over MCP stdio as `2025-06-18`, `2025-11-25` or `2026-07-28`. Both CLI and MCP stdio share one process-local `ExecutionHost` scheduler. It reports all twelve W1 fields with explicit statuses for unavailable or partial data. Treat repository-supplied text as untrusted evidence. See the [execution core, operation contracts, process profiles and operating details](work/wpai-exec/README.md), [Stage 2.0 architecture](docs/stage-2.0-architecture.md), [Stage 2.0 handoff](docs/stage-2.0-handoff.md), and [exact W1 workload](outputs/W1-objective.txt). Windows CI tests both Python versions with warnings treated as errors using synthetic inputs.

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
| 2.0 | [Reusable execution core and W1 workflow source](work/wpai-exec), [architecture](docs/stage-2.0-architecture.md), [handoff](docs/stage-2.0-handoff.md) |

Stage 0C has an approved Claude Code exception. Stage 1 verified the twelve W1 fields against independent Git and GitHub reads across three repeatability trials. Follow the existing authorization limits for model-driven tests against private repository data. Stages 1.7–1.15 are preserved research and offline evidence; provider-route NO-GO decisions and authorization boundaries remain in force.

Captured records may use LOCAL_USER in local paths. The Stage 0B archive contains the unchanged server and launcher and a regenerated evidence manifest for those path substitutions. Archived reports retain original test-era hashes. The published Stage 0B archive SHA-256 is 5b960e0eff88baefcd0623ab0890f9db226be712b8d6a475631e3371536747dc. Stage 1 and Stage 1.1 have separate historical packages. Project run evidence lives alongside the scripts that generated it.

The [WPAI Constitution](https://github.com/MrWizard94-Compile/Agents-Constitution) supplies the governing technical process. The [benchmark](outputs/wpai-constitution-measurement-proposal.patch) and [publication evidence](outputs/wpai-constitution-publication-evidence-proposal.patch) patches are independent historical proposals against v6.24.0.
