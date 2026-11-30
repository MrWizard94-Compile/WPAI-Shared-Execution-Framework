# Stage 2.6A — Offline Controlled Benchmark Qualification Design

- **Study Schema:** `wpai.benchmark.stage-2.6a-offline-qualification.v1`
- **Qualification Scope:** Offline controlled framework qualification only (`live_provider_sessions = 0`, `authorized_now = 0`)
- **Stage 2.6B Status:** `OPEN` (separately gated on independent agent-client route qualification and explicit Human Director live-session/budget approval)

## 1. Objective and Claim Boundary

Stage 2.6A evaluates whether the SEF Stage 2.0–2.5 execution core consolidates caller-facing orchestration boundaries across two distinct production workflows (`repo_health_v1` and `release_integrity_v1`) while preserving 100% oracle accuracy, completeness, deterministic output bounds, policy isolation, and resource cleanup.

In strict compliance with Roadmap Section 7 (`Stage 2.6A` vs `Stage 2.6B`):

- This study establishes **offline framework properties**: caller tool-call consolidation, internal operation execution counts, host-mediated process/API attempt counts, wire-serialized UTF-8 byte sizes, independent oracle agreement, and post-run reservation/process cleanup.
- Wire-serialized UTF-8 bytes are **not** used as a proxy for model tokens or provider billing.
- All model/provider metrics (`agent_turns`, `model_call_count`, `model_input_tokens`, `model_cached_input_tokens`, `model_cache_creation_tokens`, `model_output_tokens`, `reasoning_tokens`, `provider_cost_usd`) are explicitly recorded as `"classification": "unavailable"` with value `null` (never `0`).
- No live agent-efficiency or generalized cross-provider savings claim is made while Stage 2.6B remains `OPEN`.

## 2. Predeclared Workloads and Oracles

1. **`w1_repo_health` (`wpai.w1.repo_health` `1.0.0`, contract `wpai.repo_health.v1`, 12 fields)**
   - **Source Snapshot:** Content-addressed `W1_SNAPSHOT_SPEC` representing `trackforge` on active branch `feat/stage-2-6a` (`ahead = 2`, `behind = 0`, open PR `#42`, failed workflow run `#901` with job `#9010`).
   - **Policy Profile:** `sef_readonly_v1`.
   - **Correctness Oracle:** Exact 12-field structural and semantic verification of `01_repo_identity` through `12_verdict_evidence`.
2. **`w2_clean_release` (`wpai.w2.release_integrity` `1.0.0`, contract `wpai.release_integrity.v1`, 8 fields)**
   - **Source Snapshot:** Content-addressed deterministic directory snapshot containing SHA-pinned GitHub Actions YAML (`contents: read`, `persist-credentials: false`), valid `MANIFEST.sha256`, deterministic `ZIP_STORED` archive `outputs/release.zip`, and closed relative Markdown links across `AGENTS.md`, `README.md`, and `docs/guide.md`.
   - **Policy Profile:** `sef_local_offline_v1` (network and GitHub capabilities denied).
   - **Correctness Oracle:** Standalone `compute_independent_w2_oracle(root)` verifying `verdict == "clean"` and `total_findings == 0`.
3. **`w2_planted_findings` (`wpai.w2.release_integrity` `1.0.0`, contract `wpai.release_integrity.v1`, 8 fields)**
   - **Source Snapshot:** Content-addressed release snapshot with planted defects across all four integrity dimensions: unpinned `actions/checkout@v4`, `contents: write`, missing `persist-credentials: false`, `../unsafe.txt` ZIP path-traversal member, post-manifest `README.md` SHA-256 mismatch, and broken relative Markdown link `does-not-exist.md`.
   - **Policy Profile:** `sef_local_offline_v1`.
   - **Correctness Oracle:** Standalone `compute_independent_w2_oracle(root)` verifying `verdict == "findings_present"` and exact finding counts.

## 3. Experimental Arms, Counterbalancing, and Exclusion Rules

- **Control Arm (`control_manual_atomic`):** Caller invokes each atomic step sequentially as a separate 1-step validated request through `WorkflowCatalog.invoke_public`, manually routing prior outputs and evaluating static branch conditions in the caller.
- **Treatment Arm (`treatment_workflow` / `treatment_declarative_plan`):**
  - For W1: single `repo_health_v1` workflow invocation through `WorkflowCatalog.invoke_public`.
  - For W2: both single `release_integrity_v1` static workflow invocation and single `sef_submit_plan_v1` multi-step declarative plan invocation (`wpai.agent.w2_declarative_audit`).
- **Counterbalanced Schedule & Sample Size Rationale:** Six paired replications (`ABBAAB`: `control_first`, `treatment_first`, `treatment_first`, `control_first`, `control_first`, `treatment_first`) per scenario (`18` paired replications total). Because offline snapshot execution involves zero stochastic LLM sampling, 6 counterbalanced pairs verify deterministic repeatability, order independence, and absence of cross-run state retention on `ExecutionHost`.
- **Inclusion / Exclusion Rule (`verify_pair_matching`):** Every pair verifies identical before/after snapshot SHA-256 digests and identical policy profile scopes. Any pair with a snapshot mutation or policy mismatch is rejected as unmatched rather than counted as a completed comparison.

## 4. Reproduction Commands

```powershell
python -B -W error -m unittest discover -s work/benchmarks/stage-2.6a/tests -v
python -B -W error work/benchmarks/stage-2.6a/public_evidence.py
```
