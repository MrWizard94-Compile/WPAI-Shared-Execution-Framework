# Stage 2.3 — Second Production Workflow (`release_integrity_v1`) and Core Reuse Proof

- **Stage:** 2.3 (Second real workflow and reuse proof)
- **Modules:** [release_integrity.py](../work/wpai-exec/release_integrity.py), [shared_primitives.py](../work/wpai-exec/shared_primitives.py), [repo_health.py](../work/wpai-exec/repo_health.py)
- **Related Documents:** [Roadmap Revision 1.1](ROADMAP.md) · [Stages 2.1 & 2.2 Catalog and Policy](stage-2.1-2.2-catalog-and-policy.md) · [Stages 2.4 & 2.5 Plans and Backends](stage-2.4-2.5-plans-and-trust-boundaries.md)

---

## 1. Candidate Workload Comparison and Selection

Per Roadmap Stage 2.3, three concrete read-only WPAI workloads were evaluated before implementation:

| Criterion | Candidate 1: **W2 Release, CI Supply-Chain, Archive & Docs Integrity (`wpai.w2.release_integrity`)** | Candidate 2: Remote Issue & Discussion Triage (`wpai.w2.issue_triage`) | Candidate 3: Historical Benchmark JSON Aggregator (`wpai.w2.bench_summary`) |
|---|---|---|---|
| **Concrete WPAI operator value** | High — verifies release readiness, GitHub Actions SHA pinning, `persist-credentials: false`, SHA-256 manifests, deterministic ZIP distributions, and Markdown link closure in one call. | Medium — summarizes GitHub issues/PR comments, overlapping partially with W1 field `08_open_pull_requests`. | Low — thin wrapper around existing `public_evidence.py` scripts. |
| **Read-only feasibility** | 100% read-only; mutates zero files, Git state, or network endpoints. | 100% read-only via `gh api`. | 100% read-only local JSON reads. |
| **Distinctness from W1** | High — purely local/offline (`sef_local_offline_v1`), combines Class B Job-Object Git inspection with 4 distinct static-analysis/archive/manifest domains, zero GitHub API calls. | Low — reuses almost identical `gh api` pagination patterns as W1. | Medium — local JSON reads only; exercises no subprocess backend. |
| **Required permissions** | `local.fs.read`, `local.git.read`, `process.git.exec`, `transform.pure`, `evidence.project` on `sef_repository`. | Authenticated `github.read.*` network token. | `local.fs.read`, `transform.pure`. |
| **Independent verification oracle** | Exact standalone `compute_independent_w2_oracle(root)` over content-addressed clean and planted-defect snapshots. | Requires mocked `gh api` fixtures similar to W1. | Trivial JSON sum check. |
| **Maintenance & security risk** | Low — stdlib `zipfile`, `hashlib`, `re`, and bounded path containment (`_safe_contained_path`) rejecting symlinks and `..` traversal. | Medium — GitHub GraphQL/REST schema churn and private-repo auth coupling. | Low, but insufficient architectural stress test. |

**Selection:** **Candidate 1 (`wpai.w2.release_integrity` `1.0.0`, public tool `release_integrity_v1`, contract `wpai.release_integrity.v1`)** was selected because it delivers immediate release-engineering value for SEF itself, operates completely offline under `sef_local_offline_v1`, exercises both Class A and Class B backends in parallel, and admits a rigorous standalone verification oracle.

---

## 2. Shared Primitives and Core Domain-Neutrality

Genuine cross-workflow primitives were extracted into [shared_primitives.py](../work/wpai-exec/shared_primitives.py) and shared by both `repo_health.py` (W1) and `release_integrity.py` (W2):

- Closed JSON fact schemas (`FACT_SCHEMA`, `FACT_ENVELOPE_SCHEMA`, `COUNTS_SCHEMA`, `STEP_DISPOSITION_SCHEMA`) and `fact(...)` constructor.
- Terminal/control-character sanitization (`display_text`, `display_facts`) and `utc_now`.
- NUL-delimited `git status --porcelain=v2 -z` parser (`parse_git_porcelain_v2_counts`).
- Named subprocess environment allowlist builders (`git_environment`, `github_environment`, `minimal_process_environment`, `ENV_PROFILES`).

Automated AST and source inspection tests (`test_catalog_policy_and_w2.py`) verify that the six core framework modules (`execution_contracts.py`, `execution_core.py`, `execution_policy.py`, `execution_backends.py`, `execution_catalog.py`, and `declarative_plans.py`) contain **zero** references to `repo_health`, `release_integrity`, `trackforge`, or workflow-specific branch conditionals.

---

## 3. W2 Operations, Workflow DAG, and 8-Field Result Contract

`wpai.w2.release_integrity` (`1.0.0`) composes **7 built-in operations** (`1.0.0`) across a 7-step fan-out/fan-in DAG under the same `ExecutionHost` scheduler:

~~~mermaid
flowchart TD
    IN["Workflow Input: target=sef_repository"] --> S01["s01_verify_target (Class A prerequisite_gate)"]
    S01 --> S02["s02_git_posture (Class B Win32 Job Object git)"]
    S01 --> S03["s03_ci_workflows (Class A YAML supply-chain audit)"]
    S01 --> S04["s04_sha256_manifests (Class A manifest digest audit)"]
    S01 --> S05["s05_zip_distributions (Class A in-memory ZIP audit)"]
    S01 --> S06["s06_markdown_links (Class A relative link closure)"]
    S02 & S03 & S04 & S05 & S06 & S01 -.settled.-> S07["s07_reconcile_integrity (Class A 8-field projection)"]
~~~

### Eight-field `wpai.release_integrity.v1` contract

1. `01_target_identity` — Resolved read-only `target_id`, `data_class`, and `.git` / `README.md` marker presence (never exposing host user paths).
2. `02_git_worktree_posture` — `HEAD` SHA, active branch, porcelain v2 `staged`/`unstaged`/`untracked`/`conflicted` counts, and `clean_tracked` boolean via Class B managed `git`.
3. `03_ci_workflow_hygiene` — `.github/workflows/*.yml` count, total `uses:` references, unpinned non-40-hex-SHA actions, `actions/checkout` steps missing `persist-credentials: false`, and write/broad token permissions.
4. `04_sha256_manifests` — Checked `.sha256` manifests (`MANIFEST.sha256`, `outputs/stage-1.15/historical.sha256`, `manifests/*.sha256`), verified entry count, digest mismatches, missing files, unsafe paths, and malformed lines.
5. `05_zip_distributions` — In-memory inspection (never extracting to disk) of `outputs/*.zip` for path-traversal/drive-prefixed/symlink members, pre-2020 deterministic ZIP timestamps, and embedded `MANIFEST.sha256` parity.
6. `06_markdown_links` — Relative link closure across `README.md`, `AGENTS.md`, and `docs/*.md`, flagging broken targets or root-escaping relative links.
7. `07_policy_findings` — Structured rollup of `total_findings`, `finding_categories`, and `unavailable_sections`.
8. `08_release_verdict` — Deterministic verdict (`"clean"`, `"findings_present"`, or `"incomplete_evidence"`) and `ready_for_release` boolean matched against `compute_independent_w2_oracle(root)`.
