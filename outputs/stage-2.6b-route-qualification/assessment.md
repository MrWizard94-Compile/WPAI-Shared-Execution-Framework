# Stage 2.6B — Read-Only Agent-Client/Provider Route Qualification Assessment

- **Assessment Date:** `2026-12-01`
- **Assessment Posture:** Read-only, non-authorizing qualification assessment (`authorized_now = 0`, `live_provider_sessions = 0`)
- **SEF Repository Baseline:** `MrWizard94-Compile/WPAI-Shared-Execution-Framework` (`main` at `6a2dc80f855a23b5509fbeb0478643cb911e4eb8`)
- **Governing WPAI Constitution:** `MrWizard94-Compile/Agents-Constitution` (`v6.27.0` at `aabb32d3d9697249b1b6a343f81098ded3e41299`, verified byte-exact at start)
- **Machine-Readable Companions:** [route-matrix.json](route-matrix.json) · [source-ledger.json](source-ledger.json) · [manifest.sha256](manifest.sha256)

---

## 1. Executive Finding

**No currently installed agent-client/provider route on this workstation qualifies for the SEF Stage 2.6B live matched benchmark (`0` routes `QUALIFIED_FOR_SEPARATE_DIRECTOR_REVIEW`), and no currently verified route provides complete, unambiguous per-task token telemetry across all required partitions without dynamic reconciliation; keep Stage 2.6B `OPEN`.**

Independent read-only evaluation of the primary candidate **`antigravity_cli/mcp_stdio`** (`agy.exe` `1.5.20` using headless `-p` / `--input-format stream-json` and local `stdio` MCP) establishes that it is a genuinely distinct execution mechanism from the archived and rejected Stage 1.15 route **`antigravity/acp_cached_cli`** (`agy.exe` `1.5.18`), which remains **`NO-GO`**. Native Antigravity CLI `1.5.20` exposes useful tool-integration controls—local `stdio` MCP (`~/.gemini/config/mcp_config.json` and `<workspace>/.agents/mcp_config.json`), fine-grained `mcp(server/tool)` permissions, ephemeral `--settings` overrides, and default lazy MCP schema caching. However, under the mandatory Q1–Q12 qualification gate, **`antigravity_cli/mcp_stdio` is `CONDITIONAL_NOT_QUALIFIED`** (`0 PASS`, `7 PARTIAL`, `0 FAIL`, `5 UNKNOWN`):

1. **Telemetry incompleteness and partition ambiguity (`Q11: PARTIAL`):** Interactive `/usage` (`/quota`), `/credits`, and `/context` do **not** measure per-task token consumption. Headless `--output-format json` / `stream-json` emits a 5-field `usage` block (`input_tokens`, `output_tokens`, `thinking_tokens`, `cache_read_tokens`, `total_tokens`), but **omits** `cache_creation_tokens`, `provider_cost_usd`, and direct `model_call_count` (`num_turns` counts user prompts, not model calls). Critically, official `headless.md` examples exhibit undocumented/inconsistent partition arithmetic: Turn 2 (`input_tokens: 278`, `cache_read_tokens: 30214`, `output_tokens: 4`, `total_tokens: 282`) **excludes** all `30,214` cached input tokens from `total_tokens`, leaving the exact input/cache/thinking normalization contract unproven for `1.5.20`.
2. **Unverified Windows process, pipe, and cancellation lifecycle (`Q6/Q7/Q8: UNKNOWN`):** Bundled documentation states that Antigravity's internal Language Server spawns `stdio` MCP child processes, while Antigravity's Windows `AppContainer` terminal sandbox (`CreateProcessSecurityEnvironment`) applies only to agent shell commands (and fails with `Access is denied` in this host environment). Whether `agy.exe -p` in `1.5.20` places MCP children in a Windows Job Object, delivers genuine `stdin` EOF on normal exit, propagates `Ctrl+C`/`--print-timeout` to terminate server trees, or leaves background router/Language Server processes alive is completely unverified.
3. **Unresolved account and credential boundaries (`Q3/Q4: UNKNOWN`):** Antigravity shares OS keyring credentials (Windows Credential Manager) across App, CLI, IDE, and SDK surfaces by design and inherits host environment variables into `stdio` MCP children unless overridden. Without reading credentials or starting provider sessions, active principal identity, subscription/quota sharing, refresh writeback, and child environment cleanliness remain `UNKNOWN`.
4. **Release-provenance and documentation version drift (`Q1/Q5/Q12: PARTIAL`):** `google-antigravity/antigravity-cli` publishes release notes and binaries without Go source code or PDBs; `antigravity.google/docs/changelog.md` lags at `v1.5.16`, `cli/reference.md` omits the `--settings` flag present in `agy.exe 1.5.20 --help`, and GitHub Releases has already advanced to `1.5.21`.

Across the five other agent clients already installed on this machine (inspected passively without launching any secondary client session):
- **`gemini_cli/mcp_stdio`** (`@google/gemini-cli` `0.71.1`) -> **`CONDITIONAL_NOT_QUALIFIED`** (`1 PASS`, `6 PARTIAL`, `0 FAIL`, `5 UNKNOWN`): open-source JS bundle with per-model `totalRequests` (`model_call_count`) and `prompt`/`cached`/`candidates`/`thoughts`/`tool` token fields in `--output-format json`, but omits `cache_creation_tokens` and `provider_cost_usd`, lacks verified Windows `cmd.exe -> node.exe -> stdio` tree/EOF cleanup, uses server-wide `trust: true` confirmation bypass, and has `UNKNOWN` entitlement/credential isolation.
- **`codex_cli/mcp_stdio`** (`codex.exe` `0.166.0`) -> **`NO_GO`** (`2 PASS`, `7 PARTIAL`, `2 FAIL`, `1 UNKNOWN`): exact `0.166.0` release already proven in Stage 1.3 (`stdio_server_launcher.rs` kills the Windows MCP process before closing `stdin` -> `Q7 FAIL`) and Stage 1.11/1.14 (`embedded_exec` disproven for isolated existing-subscription credential handoff/refresh -> `Q4 FAIL`), with 3 unrelated MCP servers and `danger-full-access` active in `~/.codex/config.toml` and missing `model_call_count`/`cache_creation_tokens`/`provider_cost_usd` in `turn.completed`.
- **`grok_cli/mcp_stdio`** (`grok.exe` `1.0.92`) -> **`NO_GO`** (`2 PASS`, `5 PARTIAL`, `3 FAIL`, `2 UNKNOWN`): byte-identical (`SHA-256` verified) to the Stage 1.13 `1.0.92` binary proven in Stage 0C to kill native Windows `stdio` MCP probes with exit code `1` and no EOF (`Q7/Q8 FAIL`) and ruled `NO-GO` on existing-subscription credential isolation (`Q4 FAIL`) and control-arm `search_tool` perimeter (`Q5 PARTIAL`), despite exposing the richest client-side token partition telemetry (`Q11 PARTIAL`).
- **`claude_code/mcp_stdio`** (`claude.exe` `2.1.243.0`) -> **`NO_GO`** (`3 PASS`, `6 PARTIAL`, `3 FAIL`, `0 UNKNOWN`): paused since Stage 0C with no eligible paid subscription or API key (`Q3 FAIL`), and official Anthropic documentation (`mcp.md`) explicitly confirms that **before `v2.1.296`**, Claude Code on Windows terminated `stdio` MCP server process trees immediately without closing `stdin` first (`Q7/Q8 FAIL` on installed `2.1.243.0`), while folding thinking tokens into `outputTokens`.
- **`copilot_cli/mcp_stdio`** (`@github/copilot` `1.0.60`) -> **`INSUFFICIENT_EVIDENCE`** (`0 PASS`, `3 PARTIAL`, `0 FAIL`, `9 UNKNOWN`): unsigned npm shim with automatic `gh` CLI / `GH_TOKEN` credential fallback, heuristic-only directory scoping, built-in GitHub MCP server enabled by default, incomplete standard JSON token partitions without OpenTelemetry, and zero prior SEF compatibility evidence.

---

## 2. Frozen Baselines, Mandatory Constitution Freeze, and Repository State

### 2.1 SEF Repository Baseline
- **Repository:** `MrWizard94-Compile/WPAI-Shared-Execution-Framework`
- **Verified Branch & `HEAD`:** `main` at `6a2dc80f855a23b5509fbeb0478643cb911e4eb8` (`origin/main` verified identical at `6a2dc80f855a23b5509fbeb0478643cb911e4eb8` — matches expected baseline).
- **Pre-Assessment `git status --short --untracked-files=all`:**
  ```text
  ?? outputs/stage-1.16/historical.sha256
  ?? outputs/stage-1.16/source-ledger.json
  ```
- **Preserved Pre-Existing Untracked Work (`outputs/stage-1.16/`):**
  - `outputs/stage-1.16/historical.sha256`: `30,937` bytes, SHA-256 `e43ed3fafe7cec49c530042c83bb72056a9d15de86b78e63b0c540cb60641bb2`
  - `outputs/stage-1.16/source-ledger.json`: `70,544` bytes, SHA-256 `1d16f5378245b1a6f62effe5090159a432cbb53283f8eecde0d4fb5f86251d0e`
- **Destination Preflight:** Verified `outputs/stage-2.6b-route-qualification/` did **not** exist prior to creating these four review-only deliverables.
- **Post-Assessment Repository State:** `HEAD` remains `6a2dc80f855a23b5509fbeb0478643cb911e4eb8` on `main`; zero tracked files are staged or modified; `outputs/stage-1.16/` remains byte-identical; only untracked `outputs/stage-2.6b-route-qualification/` (`assessment.md`, `route-matrix.json`, `source-ledger.json`, `manifest.sha256`) was added locally without git staging, commits, branches, or pushes.

### 2.2 Mandatory WPAI Constitution Freeze (`GOV-FREEZE-001`)
- **Canonical Repository:** `MrWizard94-Compile/Agents-Constitution`
- **Previously Verified Reference in Prompt:** `v6.25.0` at `8c5c2f48f0344f5e2dbbde265624704e4f891cc4`
- **Live Accepted `main` Resolved at Invocation Start:** **`v6.27.0` at `aabb32d3d9697249b1b6a343f81098ded3e41299`** (incorporating accepted PR #54 `v6.26.0` `SEC-PRIV-001` and PR #55 `v6.27.0` `GOV-CHANGE-001`).
- **Byte-Exact Validation Evidence:**
  - `tools/check-frozen-load.py --sha aabb32d3d9697249b1b6a343f81098ded3e41299 --loader ~/.gemini/config/skills/wpai-constitution/SKILL.md` -> **`PASS`** (`is byte-exact frozen revision aabb32d3d969 (skill 6.27.0; 23 binding files hashed); LOADER: running skill-version 6.27.0 matches frozen law 6.27.0`).
  - `tools/validate-source.py` -> **`PASS: WPAI Constitution source v6.27.0 validated`** (`SOURCE.json`, `VERSION`, mirror manifest, and rule registry verified).
  - Complete binding law read byte-exact from `aabb32d3d9697249b1b6a343f81098ded3e41299`: `SKILL.md`, `SOURCE.json`, `VERSION`, `references/always-load.md`, `AGENTS.md`, `SOP.md`, `governance/EVOLUTION.md`, `law/ENGINEERING.md`, `law/SECURITY.md`, `law/OPERATIONS.md`, `law/COLLABORATION.md`, and `law/SPECIALIST.md`.
  - **Governance Gate Status:** **CLOSED / VERIFIED** (canonical `Agents-Constitution` untouched per task-specific read-only instruction).

---

## 3. Scope, Exclusions, Stage 2.6A Boundary, and Stage 1.15 Separation

### 3.1 Authoritative SEF Baseline Reviewed
Read directly from frozen SEF revision `6a2dc80f855a23b5509fbeb0478643cb911e4eb8`:
- [docs/ROADMAP.md](../../docs/ROADMAP.md) (Revision 1.2)
- [docs/stage-2.7-operational-maturity-handoff.md](../../docs/stage-2.7-operational-maturity-handoff.md) (`wpai-exec` `1.0.0`, `21` YAML workflow step entries / `25` GitHub Actions job step records)
- [docs/stage-2.0-handoff.md](../../docs/stage-2.0-handoff.md) (Stage 2.0 `wpai-exec` `0.2.0` migration under Revision 1.1)
- [outputs/stage-2.6a/design.md](../stage-2.6a/design.md) and [outputs/stage-2.6a/evidence.json](../stage-2.6a/evidence.json)
- [outputs/wpai-stage-0b-0c-compatibility.md](../wpai-stage-0b-0c-compatibility.md) and [outputs/stage-1.3/handoff.md](../stage-1.3/handoff.md) / [usage-reference.json](../stage-1.3/usage-reference.json)
- [outputs/stage-1.11/route-matrix.json](../stage-1.11/route-matrix.json), [outputs/stage-1.13/route-matrix.json](../stage-1.13/route-matrix.json), and [outputs/stage-1.14/handoff.md](../stage-1.14/handoff.md) / [architecture.md](../stage-1.14/architecture.md)
- [outputs/stage-1.15/handoff.md](../stage-1.15/handoff.md), [architecture.md](../stage-1.15/architecture.md), [route-matrix.json](../stage-1.15/route-matrix.json), and [source-ledger.json](../stage-1.15/source-ledger.json)

### 3.2 Stage 2.6A Offline Claim Boundary
Stage 2.6A is complete and establishes **offline controlled framework consolidation** only:
- **W1 (`wpai.w1.repo_health` `1.0.0`):** caller-facing tool calls consolidated `24 -> 1` (`19,868 -> 7,412` UTF-8 wire bytes) across `6` counterbalanced `ABBAAB` pairs.
- **W2 (`wpai.w2.release_integrity` `1.0.0`):** caller-facing tool calls consolidated `7 -> 1` in both static workflow and declarative plan (`wpai.declarative_plan.v1`) arms (`5,818 -> 2,319 / 2,463` bytes on clean snapshots; `7,527 -> 3,557 / 3,701` bytes on planted-findings snapshots) across `12` counterbalanced pairs (`18` total pairs).
- **Correctness and Cleanup:** `1.0` exact independent oracle accuracy and `1.0` verified cleanup across all `18` pairs.
- **Strict Non-Equivalence:** `agent_turns`, `model_call_count`, `model_input_tokens`, `model_cached_input_tokens`, `model_cache_creation_tokens`, `model_output_tokens`, `reasoning_tokens`, and `provider_cost_usd` are all `null` (`"unavailable"`). Stage 2.6A results are **not** model-token savings, live agent-efficiency savings, or provider cost savings.

### 3.3 Separation from Archived Stage 1.15 `antigravity/acp_cached_cli` (`NO-GO`)
The archived Stage 1.15 route **`antigravity/acp_cached_cli`** (`agy.exe` `1.5.18` invoked via `agy acp --stdio` with session-registered ACP fixtures and cached Google sign-in) **remains `NO-GO`** (`2 PARTIAL`, `9 UNKNOWN`). Nothing in this assessment reopens `antigravity/acp_cached_cli`, reuses its historical successful replies as route qualification, or transfers ACP observations onto **`antigravity_cli/mcp_stdio`**. Moreover, passive local inspection confirmed that `~/AppData/Local/agy/bin/agy.exe` is now **`1.5.20`** (`246,657,264` bytes), while the `245,461,240`-byte `1.5.18` binary exists only as an inactive updater backup (`agy.exe.1795974984086632500.old`).

### 3.4 Strict Adherence to Read-Only Prohibitions
Throughout this assessment:
- **Zero** live benchmark sessions, extra model/provider inference calls, subagent spawns, or quota-spending tests occurred.
- **Zero** MCP servers were launched, connected, registered, or invoked.
- **Zero** secondary agent clients (`codex.exe`, `grok.exe`, `claude.exe`, `gemini.cmd`, `copilot.cmd`) were launched; only documented non-networking `agy.exe --version`, `agy.exe --help`, and `agy.exe mcp --help` were executed for the primary candidate.
- **Zero** credential stores (Windows Credential Manager, DPAPI, keyrings, browser profiles, `auth.json`, `~/.claude.json`, OAuth token files, or external session logs) were opened, hashed, or queried.
- **Zero** CLI installations, updates, permission relaxations, telemetry changes, SEF code/doc edits, or git commits/branches/PRs occurred.
- The active Antigravity session executing this read-only review is **not** counted as a route-qualification experiment.

---

## 4. Candidate Route Inventory and Technical Descriptions

```mermaid
flowchart LR
    subgraph Primary["Primary Candidate (Assessed Independently)"]
        P1["antigravity_cli/mcp_stdio (agy.exe 1.5.20)"]
    end
    subgraph Archived["Archived Historical Baseline (Not Reopened)"]
        A1["antigravity/acp_cached_cli (agy.exe 1.5.18) — NO-GO"]
    end
    subgraph Installed["Other Installed Local Candidates (Passive Inspection Only)"]
        C1["gemini_cli/mcp_stdio (@google/gemini-cli 0.71.1)"]
        C2["codex_cli/mcp_stdio (codex.exe 0.166.0)"]
        C3["grok_cli/mcp_stdio (grok.exe 1.0.92)"]
        C4["claude_code/mcp_stdio (claude.exe 2.1.243.0)"]
        C5["copilot_cli/mcp_stdio (@github/copilot 1.0.60)"]
    end
    P1 -. "Distinct CLI + MCP mechanism & newer binary" .- A1
```

### 4.1 Primary Candidate: `antigravity_cli/mcp_stdio` (Google Antigravity CLI `1.5.20`)
- **Executable Identity:**
  - Path: `~/AppData/Local/agy/bin/agy.exe` (`agy` / `agy.exe` on `PATH`)
  - Installed Version: **`1.5.20`** (verified via non-networking `agy.exe --version`; static Go buildinfo marker `go1.28-20261102-`; modified `2026-11-29T17:56:28Z` alongside `245,461,240`-byte backup `agy.exe.1795974984086632500.old`).
  - Binary Size & Digests: `246,657,264` bytes | SHA-256 `60c16388d756f661f0286eef2a1911bda8d6e4ed82e810eee528803b2fed709d` | SHA-512 `6211afaf34960ef8b25650297d160362e1cc3fdab13747f84da1c33f32869a44165666f3fdbf813dc11796fcb9bbe7f7c0eac43d1ccee535bce86b95d0ad3fc5`.
  - Authenticode Signature: **`Valid`** — `CN=Google LLC, O=Google LLC, L=Mountain View, S=California, C=US` (Thumbprint `607A3EDAA64933E94422FC8F0C80388E0590986C`; PE `FileVersion`/`ProductVersion` fields null, typical of Go binaries).
  - Official Release Correspondence: GitHub tag `1.5.20` resolves to commit `461050d898841425e602823fafef8ca6148fea56` (published `2026-11-29T03:17:42Z`, asset `agy_cli_windows_x64.zip` `85,815,490` bytes, `sha256:a5980b15ee373157734f78b897a37e27e3868af4341a3ef97f247ec6185c9d5f`). Because downloading executables is prohibited in this task, the inner archive member was not fetched for hash comparison, and `google-antigravity/antigravity-cli` publishes no Go source code or PDB.
  - Documentation Version Drift: On `2026-12-01`, `antigravity.google/docs/changelog.md` stops at `v1.5.16` (November 24, 2026), GitHub Releases has already published `1.5.21` (`13590744bc42143886bfb04850cfa29064539ecb`), and `antigravity.google/docs/cli/reference.md` omits the `--settings` flag exposed by `agy.exe 1.5.20 --help`.
- **Route & Native MCP Architecture (`https://antigravity.google/docs/mcp`, `cli/headless`, `permissions?tab=cli`):**
  - **CLI Invocation:** Non-interactive headless mode via `agy.exe -p "<prompt>" --output-format json|stream-json` (single-turn) or `agy.exe --input-format stream-json --output-format stream-json` (multi-turn over `stdin`), with `--model <slug>`, `--effort <low|medium|high|xhigh|max>`, `--mode <accept-edits|auto|plan>`, `--print-timeout <dur>`, `--disable-slash-commands`, and `--settings <json_or_path>` (ephemeral per-session settings override).
  - **MCP Transport & Config Locations:** Supports local **`stdio`** (`command`, `args`, `env`, `cwd`, `timeoutSeconds` default `180s` call / `300s` connect, `disabled`, `enabledTools`, `disabledTools`, `tools.<toolName>.eager`, `tools.<toolName>.background`) and remote **Streamable HTTP** (`serverUrl`/`url`, `headers`, `authProviderType`, `oauth`; legacy HTTP+SSE is unsupported). Loaded from `~/.gemini/config/mcp_config.json` (global), `<workspace>/.agents/mcp_config.json` (workspace), and `<plugin-root>/mcp_config.json` (enabled plugins).
  - **Sanitized Local Configuration State:**
    - `~/.gemini/config/mcp_config.json`: exists, **`0` bytes** (`0` configured servers).
    - `<sef_workspace>/.agents/mcp_config.json` and `.agent/mcp_config.json`: **absent**.
    - `~/.gemini/config/plugins/` and `<sef_workspace>/.agents/plugins/`: **no plugin MCP configs**.
    - `~/.gemini/antigravity-cli/settings.json`: exists with top-level keys `["colorScheme", "model", "permissions", "trustedWorkspaces"]`; `permissions.allow` contains `11` `command(...)` entries, `0` `ask` entries, `0` `deny` entries, and **`0` `mcp(...)` rules**; neither `agentMode`, `toolPermission`, `enableTerminalSandbox`, nor `modelProvider` is set.
  - **Lazy vs. Eager Tool Discovery & Model Disclosure:** By default, MCP tools are **lazy-loaded**: on server connection, Antigravity caches each tool schema to `~/.gemini/antigravity-cli/mcp/<serverName>/<toolName>.json` (plus optional `instructions.md`) and injects only the directory path and grouped `Eager`/`Lazy` tool names into the system prompt; the model reads `<toolName>.json` and calls `call_mcp_tool` on demand. Setting `tools.<toolName>.eager = true` registers `mcp_<serverName>_<toolName>` directly in the model's tool declarations on every turn. If Antigravity cannot write the schema files to disk, it **automatically falls back to eager loading** for all enabled tools on that server.
  - **Effective Permissions in Headless Mode:** Evaluation follows **`Deny > Ask > Allow`**. Unconfigured `mcp(...)` actions default to **`Ask`**. In headless `-p` mode, any tool action requiring interactive approval that is not pre-authorized by `permissions.allow` (e.g., `mcp(wpai/*)`) or `--dangerously-skip-permissions` is **soft-denied while `agy -p` still exits `0`**. Additionally, because Windows AppContainer sandboxing (`CreateProcessSecurityEnvironment`) fails with `Access is denied` in this host environment, `auto` mode and `proceed-in-sandbox` fall back to `default` / `request-review` (`v1.4.4+`).

### 4.2 Installed Comparison Candidates (Passive Non-Launching Inspection)

| Candidate Route ID | Installed Client & Version | Executable / Shim & SHA-256 | Provenance & Signature | Documented MCP Stdio & Permission Surface | Local Sanitized Config State |
|---|---|---|---|---|---|
| `gemini_cli/mcp_stdio` | Google Gemini CLI `0.71.1` | `~/AppData/Roaming/npm/gemini.cmd` (`ed3d5b26...a6064c5`) -> `bundle/gemini.js` (`ff83fe9c...5982e`) | npm `@google/gemini-cli@0.71.1` (`package.json` `ae79b5c8...75d5c`); unsigned script | `settings.json` `mcpServers` (`command`, `args`, `env` with `$VAR`/`%VAR%`, `cwd`, `timeout`, boolean `trust`, `includeTools`, `excludeTools`); `--approval-mode` / `--yolo` | `~/.gemini/settings.json` absent (`0` servers) |
| `codex_cli/mcp_stdio` | OpenAI Codex CLI `0.166.0` | `~/.codex/packages/standalone/releases/0.166.0-x86_64-pc-windows-msvc/bin/codex.exe` (`9d563ee4...ca4eb42`, `371,735,856` B) | Valid Authenticode (`OpenAI OpCo, LLC`); matches Rust commit `6ff1e1ca3b30` | `config.toml` `[mcp_servers.<id>]` (`command`, `args`, `env`, `env_vars`, `enabled_tools`, `disabled_tools`, `approval_mode`); `codex exec --json --sandbox read-only` | `~/.codex/config.toml` has **`3` active MCP servers** (`minecraft_mod_mcp`, `node_repl`, `unityMCP`) & `danger-full-access` |
| `grok_cli/mcp_stdio` | xAI Grok Build CLI `1.0.92` | `~/.grok/bin/grok.exe` (`060e51f9...b1c9d7`, `187,417,232` B) | Valid Authenticode (`X Corp.`); byte-identical to Stage 1.13 `1.0.92` | `config.toml` `[mcp_servers]` & `.cursor/mcp.json`; `grok --no-auto-update -p --output-format streaming-json --allow MCPTool(...) --deny ... --tools ...` | `~/.grok/config.toml` has `0` MCP servers |
| `claude_code/mcp_stdio` | Anthropic Claude Code `2.1.243.0` | `~/.local/bin/claude.exe` (`895a32a6...8c200`, `370,827,424` B) | Valid Authenticode (`Anthropic, PBC`); PE `FileVersion` `2.1.243.0` | `claude -p --strict-mcp-config --mcp-config <file> --allowedTools ... --disallowedTools ... --permission-mode dontAsk --output-format stream-json` | `~/.claude.json` skipped (credential privacy rule); signed out / paused in Stage 0C |
| `copilot_cli/mcp_stdio` | GitHub Copilot CLI `1.0.60` | `~/AppData/Roaming/npm/copilot.cmd` (`959e8ea2...01c8f8`) -> `npm-loader.js` (`75608f8c...5e479b`) | npm `@github/copilot@1.0.60` (`package.json` `eea3cbff...812607`); unsigned script | `copilot -p --output-format=json --allow-tool='Server(tool)' --deny-tool=...`; built-in GitHub MCP server active by default | Private state untouched; `0` prior SEF tests |

---

## 5. Mandatory Route Qualification Matrix (Q1–Q12)

Full per-cell provenance (`evidence_refs`, `evidence_classes`, `version_or_revision`, `establishes`, `does_not_establish`, and `remaining_proof_requirement`) is encoded in [route-matrix.json](route-matrix.json). No `UNKNOWN` or `PARTIAL` cell is promoted by inference, and any unresolved critical gate disqualifies a route.

| Dim | Qualification Requirement | `antigravity_cli/mcp_stdio` (`1.5.20`) | `gemini_cli/mcp_stdio` (`0.71.1`) | `codex_cli/mcp_stdio` (`0.166.0`) | `grok_cli/mcp_stdio` (`1.0.92`) | `claude_code/mcp_stdio` (`2.1.243.0`) | `copilot_cli/mcp_stdio` (`1.0.60`) |
|---|---|---|---|---|---|---|---|
| **Q1** | Exact client identity | `PARTIAL` | `PASS` | `PASS` | `PARTIAL` | `PASS` | `PARTIAL` |
| **Q2** | Exact execution route | `PARTIAL` | `PARTIAL` | `PARTIAL` | `PASS` | `PASS` | `PARTIAL` |
| **Q3** | Account & entitlement boundary | `UNKNOWN` | `UNKNOWN` | `UNKNOWN` | `UNKNOWN` | `FAIL` | `UNKNOWN` |
| **Q4** | Credential isolation | `UNKNOWN` | `UNKNOWN` | `FAIL` | `FAIL` | `PARTIAL` | `UNKNOWN` |
| **Q5** | Configuration & permissions | `PARTIAL` | `PARTIAL` | `PARTIAL` | `PARTIAL` | `PARTIAL` | `PARTIAL` |
| **Q6** | Process ownership | `UNKNOWN` | `UNKNOWN` | `PARTIAL` | `UNKNOWN` | `PARTIAL` | `UNKNOWN` |
| **Q7** | Pipe ownership | `UNKNOWN` | `UNKNOWN` | `FAIL` | `FAIL` | `FAIL` | `UNKNOWN` |
| **Q8** | Cancellation & shutdown | `UNKNOWN` | `UNKNOWN` | `PARTIAL` | `FAIL` | `FAIL` | `UNKNOWN` |
| **Q9** | Data disclosure | `PARTIAL` | `PARTIAL` | `PARTIAL` | `PARTIAL` | `PARTIAL` | `UNKNOWN` |
| **Q10** | Observable events | `PARTIAL` | `PARTIAL` | `PARTIAL` | `PASS` | `PASS` | `UNKNOWN` |
| **Q11** | Usage / token telemetry | `PARTIAL` | `PARTIAL` | `PARTIAL` | `PARTIAL` | `PARTIAL` | `UNKNOWN` |
| **Q12** | Independent verification | `PARTIAL` | `PARTIAL` | `PASS` | `PARTIAL` | `PARTIAL` | `UNKNOWN` |
| — | **Final Decision** | **`CONDITIONAL_NOT_QUALIFIED`** | **`CONDITIONAL_NOT_QUALIFIED`** | **`NO_GO`** | **`NO_GO`** | **`NO_GO`** | **`INSUFFICIENT_EVIDENCE`** |

---

## 6. Token and Efficiency Telemetry Analysis (First-Class Gate)

### 6.1 Separation of the 15 Distinct Measurement Categories
Reducing SEF tool calls (`24 -> 1` in W1; `7 -> 1` in W2) or shrinking server UTF-8 payload bytes does **not** prove fewer model turns, smaller model input token counts, or lower provider cost. Each of the 15 categories below has a distinct observation boundary:

| # | Measurement Category | SEF Server Receipt (`wpai.execution_receipt.v1`) | `antigravity_cli/mcp_stdio` (`1.5.20` Headless JSON) | `gemini_cli/mcp_stdio` (`0.71.1` JSON + Local OTel) | `codex_cli/mcp_stdio` (`0.166.0` `--json`) | `grok_cli/mcp_stdio` (`1.0.92` `streaming-json`) | `claude_code/mcp_stdio` (`2.1.243.0` `stream-json`) |
|---:|---|---|---|---|---|---|---|
| 1 | Caller-facing tool invocations | Server-observed only | `PARTIAL` (`step_update` `tool`; lazy `call_mcp_tool` adds read+call steps) | `PARTIAL` (`stats.tools.totalCalls` / `byName`) | `PARTIAL` (`item.*` events) | `DIRECT` (client event stream) | `DIRECT` (`tool_use` blocks) |
| 2 | MCP tool invocations | `DIRECT` (`WorkflowCatalog.invoke_public`) | `PARTIAL` (`call_mcp_tool` vs eager `mcp_<srv>_<tool>`) | `PARTIAL` (`stats.tools.byName` + OTel `tool_type=mcp`) | `PARTIAL` (`item.*` MCP items) | `DIRECT` (`MCPTool` events) | `DIRECT` (`mcp__<srv>__<tool>`) |
| 3 | Internal SEF workflow invocations | `DIRECT` (`ExecutionHost` run receipt) | Not client-visible | Not client-visible | Not client-visible | Not client-visible | Not client-visible |
| 4 | Internal SEF operation executions | `DIRECT` (`ExecutionReceipt.measurements`) | Not client-visible | Not client-visible | Not client-visible | Not client-visible | Not client-visible |
| 5 | Agent turns / supervision cycles | `UNAVAILABLE` | `PARTIAL` (`num_turns` = user turns only; `step_update` cycles unverified in `1.5.20`) | `UNKNOWN` in summary JSON (`PARTIAL` via OTel logs) | `PARTIAL` (`turn.*` = user turn, not inner tool rounds) | `DIRECT` (`agent_turns`) | `PARTIAL` (deduped `assistant` steps) |
| 6 | Model calls | `UNAVAILABLE` | **`UNKNOWN` / `PARTIAL`** (no `model_calls` counter; hidden `checkpoint` calls exist) | `PARTIAL` (`stats.models.<m>.api.totalRequests` — doc unpinned vs `0.71.1`) | **`UNAVAILABLE`** (`null` in Stage 1.3) | `DIRECT` (`model_calls`) | `PARTIAL` (deduped `message.id` on main loop; subagents separate) |
| 7 | Model input tokens | `UNAVAILABLE` | **`PARTIAL` (ambiguous partition)** (`input_tokens` vs `cache_read_tokens` inconsistent in docs) | `PARTIAL` (`tokens.prompt` includes `cached`; doc unpinned) | `DIRECT` (`input_tokens` includes `cached_input_tokens`) | `DIRECT` (`raw_input_tokens` uncached + derived inclusive total) | `DIRECT` (`modelUsage.<m>.inputTokens`) |
| 8 | Cached input tokens | `UNAVAILABLE` | `PARTIAL` (`cache_read_tokens`, excluded from `total_tokens` in multi-turn doc example) | `PARTIAL` (`tokens.cached`) | `DIRECT` (`cached_input_tokens`) | `DIRECT` (`cached_input_tokens`) | `DIRECT` (`cacheReadInputTokens`) |
| 9 | Cache-creation tokens | `UNAVAILABLE` | **`UNAVAILABLE`** (absent from schema) | **`UNAVAILABLE`** (absent from schema) | **`UNAVAILABLE`** (absent from schema) | `DIRECT` (`cache_creation_tokens`) | `DIRECT` (`cacheCreationInputTokens`) |
| 10 | Output tokens | `UNAVAILABLE` | `PARTIAL` (`output_tokens`; relation to `thinking_tokens` undocumented) | `PARTIAL` (`tokens.candidates`) | `DIRECT` (`output_tokens`) | `DIRECT` (`output_tokens`) | `PARTIAL` (`outputTokens` includes thinking tokens; per-step is placeholder) |
| 11 | Reasoning tokens | `UNAVAILABLE` | `PARTIAL` (`thinking_tokens`) | `PARTIAL` (`tokens.thoughts`) | `DIRECT` (`reasoning_output_tokens`) | `DIRECT` (`reasoning_tokens`) | **`UNAVAILABLE` as separate counter** (folded into `outputTokens`) |
| 12 | Provider-reported cost | `UNAVAILABLE` | **`UNAVAILABLE`** (absent) | **`UNAVAILABLE`** (absent) | **`UNAVAILABLE`** (absent) | `CLIENT_ESTIMATE` (CLI USD telemetry, not invoice/quota) | `CLIENT_ESTIMATE` (`costUSD` list-price estimate, not bill) |
| 13 | Whole-task elapsed time | `UNAVAILABLE` (server-only) | `DIRECT` (`duration_seconds` + external wall clock) | `DIRECT` (external wall clock + `totalLatencyMs`) | `DIRECT` (external wall clock) | `DIRECT` (external wall clock) | `DIRECT` (`duration_ms` + external wall clock) |
| 14 | Framework execution & round-trip overhead | `DIRECT` (`ExecutionReceipt` + MCP wire timings) | `PARTIAL` (`step_update.duration_seconds` on tool step) | `PARTIAL` (`stats.tools.totalDurationMs`) | `UNAVAILABLE` in client JSON (use SEF receipt) | `UNAVAILABLE` in client JSON (use SEF receipt) | `UNAVAILABLE` in client JSON (use SEF receipt) |
| 15 | Serialized result & evidence bytes | `DIRECT` (UTF-8 wire & JSON byte counters; **never** a token proxy) | `PARTIAL` (`tool_info.output` string; not a token proxy) | `UNAVAILABLE` in summary JSON | `UNAVAILABLE` in normalized JSON | `UNAVAILABLE` in normalized JSON | `UNAVAILABLE` in summary JSON |

### 6.2 Telemetry Source Provenance and Boundary Audit

| Telemetry Surface | Source & Version | Observation Boundary | Provenance Class | Token Partitions Distinguished | Delayed Revision / Drift Risk | Exportable & Independently Reconcilable? | What It Does **Not** Measure |
|---|---|---|---|---|---|---|---|
| **Antigravity `/usage` (`/quota`)** | `antigravity.google/docs/cli/commands/usage` (retrieved `2026-12-01`) | Account model-group rolling 5-hour & weekly quota windows | Backend quota poll rendered in interactive TUI | **None** (quota remaining only) | Shared across Gemini/Claude/GPT groups and concurrent IDE/App activity; periodic background refresh | **No** (interactive TUI only; rejected in `stream-json`) | Any per-task input, cached, cache-write, output, or reasoning tokens, model calls, or single-run cost |
| **Antigravity `/credits`** | `antigravity.google/docs/cli/commands/credits` (retrieved `2026-12-01`) | Account billing-cycle AI Premium credit pool | Backend balance summary in interactive TUI | **None** | Shared across all surfaces/sessions in billing cycle | **No** (interactive TUI only) | Per-task token partitions, free/plan-included usage, or per-call attribution |
| **Antigravity `/context`** | `antigravity.google/docs/cli/commands/context` (retrieved `2026-12-01`) | Active in-window token occupancy snapshot | Client/harness context-window breakdown in TUI | Category occupancy (`User`, `Agent`, `Tool calls`, `MCP tools`, `Checkpoint buffer`) — **not** billed API tokens | Compaction replaces prior turns with a summary buffer, erasing cumulative turn-by-turn input replay totals | **No** (interactive TUI panel) | Cumulative multi-turn input tokens billed across tool loops, cache hits vs misses, or subagent/background token spend |
| **Antigravity `agy -p --output-format json\|stream-json` `usage`** | `antigravity.google/docs/cli/headless` (retrieved `2026-12-01`) vs `agy.exe` `1.5.20` | Per-step (`step_update.usage`) and cumulative session (`result.usage`) | Undocumented whether raw provider usage or harness-aggregated | `input_tokens`, `output_tokens`, `thinking_tokens`, `cache_read_tokens`, `total_tokens` (**missing** `cache_creation_tokens`) | **Partition ambiguity:** `headless.md` line 68 (`10415 + 657 = 11072` with `cache_read=8113`) vs line 294 (`input=278`, `cache_read=30214`, `output=4`, `total=282` omitting `30,214` cached tokens!) | **Partial** (NDJSON exportable, but no secondary CLI/API ledger to reconcile internal `checkpoint` or subagent calls) | `cache_creation_tokens`, `provider_cost_usd`, explicit `model_call_count`, and unambiguous normalized total input tokens |
| **Gemini CLI `--output-format json` & Local OTel** | `google-gemini.github.io/gemini-cli/docs/cli/headless.html` & `telemetry.html` vs `0.71.1` | Per-process session (`stats.models`) & per-API-response (`gemini_cli.api_response`) | API response metadata aggregated by open-source client | `prompt` (inclusive of `cached`), `cached`, `candidates`, `thoughts`, `tool`, `total`, plus `api.totalRequests` | Rolling docs may differ from `0.71.1`; flash fallback can split across multiple models | **Partial** (JSON stdout + local OTel outfile cross-checkable if `0.71.1` matches docs) | `cache_creation_tokens`, `provider_cost_usd`, and attributable subscription quota |
| **Codex CLI `codex exec --json`** | `developers.openai.com/codex/noninteractive` & Stage 1.3 vs `0.166.0` | Per user turn (`turn.completed.usage`) | Provider Responses API usage forwarded by client | `input_tokens` (includes `cached_input_tokens`), `cached_input_tokens`, `output_tokens`, `reasoning_output_tokens` | None observed within turn, but inner tool-round model calls are aggregated | **Partial** (JSONL + `~/.codex/sessions` rollout, but inner `model_call_count` missing) | `cache_creation_tokens`, `model_call_count`, `provider_cost_usd`, and subscription quota delta |
| **Grok Build `grok -p --output-format streaming-json`** | `docs.grok.com/build/cli/headless-scripting` & Stage 0C/1.3 vs `1.0.92` | Per-session / per-turn stream + `grok usage <session_id>` | Provider token counts + **client-derived** USD field | Uncached `input_tokens`, `cached_input_tokens`, `cache_creation_tokens`, `output_tokens`, `reasoning_tokens`, `model_calls` | USD is client telemetry, not invoice; subscription quota delta unavailable | **Partial** (stream reconciles with `grok usage <id>`, but route fails Q4/Q7/Q8) | Actual billed invoice USD and subscription quota consumption |
| **Claude Code `claude -p --output-format stream-json`** | `code.claude.com/docs/en/agent-sdk/cost-tracking` vs `2.1.243.0` | Per-step (`assistant` `BetaMessage.usage`) & whole-call (`result.modelUsage`) | API token fields + **client-side list-price estimate** `costUSD` | `inputTokens`, `cacheReadInputTokens`, `cacheCreationInputTokens`, `outputTokens` (**thinking folded into `outputTokens`**) | Crash (`error_during_execution`) can zero `result` totals; resumed sessions include historical spend (`v2.1.277+`) | **Partial** (stream + OTel exportable, but `2.1.243.0` fails Q3/Q7/Q8) | Dedicated `reasoning_tokens` split, per-step `output_tokens` (placeholder), and authoritative invoice billing |

### 6.3 Evaluation of Antigravity Lazy MCP Schema Loading
`antigravity.google/docs/mcp` documents that lazy loading avoids injecting full MCP JSON parameter schemas into every turn by writing `~/.gemini/antigravity-cli/mcp/<serverName>/<toolName>.json` and listing only tool names and the cache directory path in the system prompt. While this **may** reduce static per-turn schema overhead when large tool catalogs are connected, **it cannot be claimed to save tokens here** for three reasons:
1. Invoking a lazy-loaded tool requires the agent to read `<toolName>.json` from disk and invoke `call_mcp_tool`, adding an extra tool-read turn (which replays the conversation prefix!) compared to calling an eager tool directly in one turn (`mcp.md` lines 199–206).
2. In SEF Stage 2.6B's treatment arm, only a tiny surface (e.g., `repo_health_v1` or `release_integrity_v1`) needs to be exposed, where an extra lazy file-read turn could **increase** rather than decrease total billed input/cache-read tokens.
3. If disk schema writing fails during startup, Antigravity silently falls back to eager loading (`mcp.md` line 210). Without trustworthy, normalized model-facing token accounting, any lazy-loading savings claim is unverified speculation.

**First-Class Telemetry Gate Finding:** Because every candidate either fails hard eligibility/lifecycle/credential gates (`codex_cli`, `grok_cli`, `claude_code`) or leaves critical token partitions (`cache_creation_tokens`, `model_call_count`, and normalized `input_tokens` vs `cache_read_tokens` inclusion) unverified or unavailable (`antigravity_cli`, `gemini_cli`, `copilot_cli`), **no currently verified route on this machine is qualified to substantiate a live model-token-savings claim.**

---

## 7. Process, Security, and Lifecycle Analysis

Official documentation of `Ctrl+C`, `--print-timeout`, `timeoutSeconds`, or terminal sandboxes does **not** prove clean process-tree termination or genuine `stdio` pipe EOF. Evaluating the 11 mandatory lifecycle questions across the primary candidate and comparison routes establishes:

| # | Lifecycle / Security Question | `antigravity_cli/mcp_stdio` (`1.5.20`) Status & Evidence | Comparison Route Findings |
|---:|---|---|---|
| 1 | **Who owns the root agent-client process?** | **Known (`DIRECT_LOCAL_OBSERVATION`):** The benchmark harness / shell invoking `agy.exe -p` owns the root `agy.exe` OS process. | Caller owns `codex.exe`, `grok.exe`, `claude.exe`, or `cmd.exe` shim (`gemini.cmd` / `copilot.cmd`). |
| 2 | **Who creates and owns MCP server processes?** | **`UNKNOWN` on `1.5.20`:** Bundled `mcp_servers.md` says *"The Language Server spawns the process"*; Stage 1.15 static analysis of `1.5.18` found distinct `Serve`, `runRouter`, and worker-launcher code paths. Actual parent PID in `1.5.20 -p` is unobserved. | `codex.exe` `0.166.0` owns via `rmcp-client` Job Object/handle; `gemini.cmd`/`copilot.cmd` add an intermediate `cmd.exe -> node.exe` layer. |
| 3 | **May descendants or worker processes outlive the root?** | **`UNKNOWN`:** Whether `agy.exe -p` leaves a shared Language Server, `remote-control` helper, or MCP child alive after exit is undocumented; SEF's own Class B children are Job-Object-bound (`KILL_ON_JOB_CLOSE`) *only* if SEF's Python host itself terminates or receives cancellation. | `claude -p` can wait up to `10 min` for background work and drops backgrounded MCP tasks at exit (`headless.md` lines 79–106). |
| 4 | **Who owns `stdin`, `stdout`, and `stderr`?** | **`UNKNOWN` for inner MCP pipes:** Outer caller-to-`agy` pipes are caller-owned; inner MCP pipe handle ownership and inheritance across Go routines/child helpers in `1.5.20` are undocumented. | Unverified without handle inspection on `gemini_cli`/`copilot_cli`; non-EOF kill proven on `codex` `0.166.0`, `grok` `1.0.92`, and `claude` `2.1.243.0`. |
| 5 | **What happens when the user interrupts an agent turn?** | **`UNKNOWN`:** `headless.md` states `SIGINT` produces status `INTERRUPTED`, but does not document child MCP signaling or pipe teardown. | `claude -p` documents `SIGTERM` (exit `143`, kills Bash tree) vs `SIGINT`, but `2.1.243.0` predates graceful Windows MCP `stdin` close. |
| 6 | **Does a cancelled tool call terminate its server-side operation?** | **`UNKNOWN`:** `mcp.md` documents `"MCP tool call to server ... timed out after 3m0s"`, not whether JSON-RPC `notifications/cancelled` is transmitted before abandoning the call. | SEF `wpai_exec.py` honors JSON-RPC `notifications/cancelled` and `stdin` EOF, **provided** the client actually sends one or closes `stdin`. |
| 7 | **Is the MCP process tree terminated or merely abandoned?** | **`UNKNOWN`:** Undocumented in `antigravity.google/docs/mcp` and `cli/headless`. | `codex` `0.166.0`, `grok` `1.0.92`, and `claude` `2.1.243.0` forcibly kill on Windows without prior EOF; `gemini_cli` `0.71.1` is `UNKNOWN`. |
| 8 | **Do pipe handles close and is genuine EOF observed?** | **`UNKNOWN`:** Zero evidence for `antigravity_cli/mcp_stdio` on `1.5.20` (Stage 1.2/1.15 ACP observations are excluded and lacked OS exit/parent proof anyway). | **`FAIL`** on native `codex.exe` `0.166.0`, `grok.exe` `1.0.92`, and `claude.exe` `2.1.243.0` (`< v2.1.296`); **`PASS` only via SEF's external supervisor relay** (`Stage 0C` / `Stage 1.3.1`). |
| 9 | **Can the MCP server remain alive after client disconnect?** | **`UNKNOWN`:** If an internal Language Server/daemon pools MCP connections or leaks a duplicated `stdin` write handle, the MCP server will block on `stdin.readline()` past `agy.exe` exit. | Plausible wherever helper processes inherit handles without `PROC_THREAD_ATTRIBUTE_HANDLE_LIST`. |
| 10 | **Can the next session start without overlapping stale workers?** | **`UNKNOWN`:** Unproven without consecutive run-and-snapshot process/handle verification. | Unproven natively across candidates without an external supervisor. |
| 11 | **Is cleanup independently observable?** | **Not natively; requires external supervisor:** Client exit code `0` does **not** prove MCP child termination or pipe EOF (and `agy -p` even exits `0` on soft-denied tool permissions!). | Stage 1.3 proved in-band wrappers killed by a parent Job Object emit no receipt; **only an out-of-tree supervisor (`Stage 1.3.1` v2 receipt + outer Job Object) makes cleanup independently observable.** |

### 7.1 Terminal Sandbox Boundary Reality
Antigravity's `sandbox.md` documents Windows `AppContainer` isolation (`CreateProcessSecurityEnvironment`) requiring **Windows 11 24H2+ (August 2026 update+)**. Direct local execution in this host environment proved `exebox: creating sandbox: CreateProcessSecurityEnvironment: Access is denied..`, meaning Antigravity's Windows terminal sandbox is **unavailable on this host context** (`--sandbox` and `enableTerminalSandbox` become no-ops in `v1.4.4+`). Furthermore, even on hosts where `AppContainer` is active, it wraps **agent terminal commands (`run_command`)**, **not** local `stdio` MCP servers configured in `mcp_config.json`. Claiming MCP process isolation from Antigravity's terminal sandbox preset would be factually false.

---

## 8. Ranked Hard Blockers and Evidence Gaps

1. **Blocker 1 — Incomplete and Ambiguous Per-Task Token Telemetry (`Impact: Critical — Blocks Efficiency Claim Across All Candidates`):**
   - *Gap:* `antigravity_cli/mcp_stdio` (`1.5.20`) omits `cache_creation_tokens`, `provider_cost_usd`, and direct `model_call_count`, and its official `headless.md` examples contradictorily exclude `30,214` `cache_read_tokens` from `total_tokens` (`282`) on Turn 2. `gemini_cli` (`0.71.1`) and `codex_cli` (`0.166.0`) also omit `cache_creation_tokens` and cost; `claude_code` (`2.1.243.0`) folds thinking tokens into `outputTokens`.
   - *Required to close:* Exact-version empirical/source proof of token field definitions (`uncached_input`, `cache_read`, `cache_write`, `output`, `thinking`, `model_calls`), verification that internal `checkpoint`/subagent calls are accounted for, and explicit Human Director sign-off if unavailable provider fields (`cache_creation_tokens`, `provider_cost_usd`) are scoped out of the primary hypothesis.
2. **Blocker 2 — Unverified or Disproven Native Windows Stdio MCP Lifecycle & Pipe EOF (`Impact: Critical — Blocks Safe Execution & Cleanup Proof`):**
   - *Gap:* Native Windows `stdio` teardown is **disproven (`FAIL`)** for graceful EOF on installed `codex.exe` `0.166.0`, `grok.exe` `1.0.92`, and `claude.exe` `2.1.243.0` (`< v2.1.296`), and completely **`UNKNOWN`** on `antigravity_cli/mcp_stdio` `1.5.20`, `gemini_cli` `0.71.1`, and `copilot_cli` `1.0.60`.
   - *Required to close:* Separately authorized Phase B dynamic lifecycle qualification pairing an out-of-tree Windows Job Object process-graph observer with SEF's Stage 1.3.1 v2 named-pipe/stdio relay supervisor across normal exit, `Ctrl+C`, tool timeout, and immediate re-entry.
3. **Blocker 3 — Unproven Account, Entitlement, and Credential Isolation (`Impact: High — Blocks Uncontaminated Provider Sessions`):**
   - *Gap:* Under read-only rules, active account/subscription state is `UNKNOWN` (`FAIL` on paused `claude.exe` `2.1.243.0`). Antigravity shares Windows Credential Manager profiles across App/CLI/IDE/SDK and passes host environment variables to `stdio` MCP children; Codex `0.166.0` and Grok `1.0.92` are `FAIL`/`NO-GO` for isolated existing-subscription reuse.
   - *Required to close:* Human Director selection and authorization of an explicit credential boundary (e.g., dedicated scoped API key such as `GEMINI_API_KEY` with `"modelProvider": "gemini"` in an ephemeral `--settings` file, or an explicitly accepted shared-account boundary with environment-allowlisted MCP wrapper) plus Phase B child-environment variable-name verification.
4. **Blocker 4 — Client Version Drift, Closed-Source Provenance, and Soft-Denial / Config Contamination (`Impact: Medium-High — Blocks Reproducibility`):**
   - *Gap:* `agy.exe` `1.5.20` has no public source code, its `85.8 MB` release archive was not downloaded under task rules, rolling docs lag/lead `1.5.20` (`--settings` undocumented in `cli/reference.md`; `changelog.md` stuck at `v1.5.16`), and headless `-p` exits `0` on soft-denied `Ask` tools. Meanwhile `~/.codex/config.toml` has `3` active unrelated MCP servers and `danger-full-access`.
   - *Required to close:* Hash-verify `agy_cli_windows_x64.zip` (`1.5.20`) offline when permitted, pin `--settings` + `<isolated_workspace>/.agents/mcp_config.json` + `--disable-slash-commands`, and verify `init.tools` / `init.permission_mode` in Phase B.

---

## 9. Future Qualification Plan (Proposal Only — Non-Executing)

Route qualification and live benchmarking **must remain strictly separate authorization gates**. Do not combine Phase B dynamic route qualification with Phase C benchmark trials, and do not assume historical Stage 1.3 five-pair session counts remain authorized.

```mermaid
flowchart TD
    G0["Current State: Stage 2.6B OPEN (0 Qualified Routes)"] --> PA["Phase A: Documentary & Artifact Completion (No Provider Calls)"]
    PA -->|"Director Gate 1: Approve Exact Candidate, Credential Mode & Phase B Cap"| PB["Phase B: Dynamic Route Qualification (Synthetic Probe Only — Zero Benchmark Data)"]
    PB -->|"Pass Q1-Q12 + Stage 1.3.1 v2 Lifecycle + Telemetry Reconciliation"| G2{"Director Gate 2: Approve Phase C Study Protocol & Budget?"}
    G2 -->|"Approved"| PC["Phase C: Live Stage 2.6B Matched Benchmark (W1 + W2)"]
    G2 -->|"Not Approved or Telemetry Insufficient"| OPEN["Keep Stage 2.6B OPEN (Publish Offline 2.6A Claims Only)"]
```

### Phase A — Documentary Qualification (Pre-Dynamic, Zero Provider Activity)
1. **Select candidate and auth posture with Human Director:** Decide whether to pursue (a) `antigravity_cli/mcp_stdio` pinned at `agy.exe` `1.5.20` using an isolated `GEMINI_API_KEY` (`"modelProvider": "gemini"` via `--settings` so Windows Credential Manager and shared App/IDE sessions are untouched), (b) `gemini_cli/mcp_stdio` with exact `v0.71.1` tag source audit, or (c) an authorized upgrade of Claude Code (`>= v2.1.296`) if an eligible API key is provisioned.
2. **Close static archive identity (if `agy.exe` `1.5.20` is chosen):** Obtain permission to verify `agy_cli_windows_x64.zip` (`sha256:a5980b15ee373157734f78b897a37e27e3868af4341a3ef97f247ec6185c9d5f`) member digest against installed `~/AppData/Local/agy/bin/agy.exe` (`60c16388...ed709d`).
3. **Predeclare exact permission & MCP contract:** Author a reviewable, read-only ephemeral `--settings` JSON and disposable workspace `.agents/mcp_config.json` that allow **only** the target MCP tools (`mcp(wpai_probe/*)` in Phase B; `mcp(wpai_sef/*)` in Phase C), deny shell/write/web/browser actions (`command(*)`, `write_file(*)`, `read_url(*)`, `execute_url(*)`), disable slash commands (`--disable-slash-commands`), and test both `eager: true` and default `lazy` schema modes explicitly if relevant.
4. **Predeclare telemetry acceptance threshold:** Confirm with the Human Director whether a route lacking `cache_creation_tokens` and `provider_cost_usd` can qualify *if and only if* `uncached_input_tokens`, `cached_input_tokens`, `output_tokens`, `reasoning_tokens`, and `model_call_count` are proven exact and reconcilable.

### Phase B — Separately Authorized Dynamic Route Qualification (Synthetic Probe Only)
*Requires explicit Human Director authorization naming the exact binary hash, model slug, credential source, and a tiny bounded probe budget (e.g., `<= 4` minimal synthetic probe sessions; **zero** W1/W2 benchmark prompts).*
1. **Exact client, route, and principal capture:** Record binary SHA-256, `init` event (`cwd`, `tools`, `permission_mode`, `model`), and non-secret credential-mode confirmation (verifying ordinary user config/keyring hashes remain unchanged before/after).
2. **Sanitized child-environment & data-disclosure audit:** Connect only SEF's synthetic Stage 0B/1.3 probe via SEF's external named-pipe/stdio supervisor (`v2` receipt). Record **variable names only** (never values) in the spawned MCP environment to prove absence of unrelated secrets, and verify whether `~/.gemini/antigravity-cli/mcp/` wrote lazy schemas or fell back to eager.
3. **Process-tree, pipe-EOF, cancellation, and re-entry matrix:** Using an outer Windows Job Object + `CreateToolhelp32Snapshot`/ETW process monitor + `Stage 1.3.1` v2 pipe-pump witness, verify:
   - Exact parent PID and descendant set of the MCP relay/server during and after normal `-p` completion (`ActiveProcesses == 0`, genuine `stdin` EOF, OS exit `0` on all pumps).
   - Behavior under `Ctrl+C` (`SIGINT`) and `--print-timeout` mid-tool-call (whether `notifications/cancelled` or `stdin` EOF reaches the server and all processes exit within bound).
   - Clean back-to-back re-entry with zero overlapping workers or locked files.
4. **Telemetry capture and arithmetic reconciliation:** Cross-check `stream-json` per-step `step_update.usage` and terminal `result.usage` (plus direct Gemini API `usageMetadata` headers/logs if using `GOOGLE_GEMINI_BASE_URL` local loopback witness in API-key mode, if authorized) to prove the exact arithmetic relationship among `input_tokens`, `cache_read_tokens`, `output_tokens`, `thinking_tokens`, `total_tokens`, and `checkpoint` steps.
5. **Hard Gate:** Stop after Phase B and submit a Phase B Qualification Report. Even a 100% Phase B pass does **not** authorize running Stage 2.6B.

### Phase C — Separately Authorized Live Stage 2.6B Matched Benchmark
*Requires Phase B acceptance AND a separate, explicit Human Director authorization specifying exact qualified route(s), pinned model version and effort level, session count, target repository/snapshot scope, and maximum token/USD budget.*
1. **Workloads & Matched Arms:**
   - **W1 (`wpai.w1.repo_health` `1.0.0`, 12 fields)** under `sef_readonly_v1` and **W2 (`wpai.w2.release_integrity` `1.0.0`, 8 fields)** under `sef_local_offline_v1` (clean and planted-findings targets).
   - **Control arm:** Agent invokes approved atomic SEF catalog operations (`20` W1 operations / `7` W2 operations) over the qualified MCP route with all built-in shell/file/web/subagent tools denied.
   - **Treatment arm:** Agent invokes composed `repo_health_v1` / `release_integrity_v1` (and separately predeclared `sef_submit_plan_v1` arm for W2 if approved) under identical model slug, effort, system prompt, workspace state, and permissions (`eager: true` vs `lazy` held constant across matched pairs so tool-loading mode does not confound orchestration consolidation).
2. **Source-State Matching & Independent Oracles:**
   - Pin immutable content-addressed snapshots for W2 and record pre/post local Git + remote GitHub state digests within each W1 pair. Any mid-pair remote drift marks the pair **`UNMATCHED_EXCLUDED`** (reported transparently, never silently dropped or treated as matched).
   - Score every arm against SEF's standalone 12-field W1 and 8-field `compute_independent_w2_oracle()` verifiers (`accuracy == 1.0` required; fewer calls with degraded accuracy is a failure).
3. **Counterbalancing, Sample-Size Rationale, and Stopping Rules:**
   - Use counterbalanced pair ordering (`ABBA` / `ABBAAB` blocks) with fresh stateless conversations (`--no-session-persistence` / fresh `conversation_id`, no `--continue`).
   - Predeclare whether the study is **descriptive pilot** (e.g., `6` matched pairs per workload = `24`–`36` sessions, reporting exact paired medians, IQRs, and min/max ranges without p-value overclaims) or **confirmatory** (power-sized from Phase B variance estimates with nonparametric paired Wilcoxon / permutation intervals). Never reuse Stage 1.3's historic 5-pair count by default.
   - Hard stop immediately on any budget ceiling breach, unexpected credential/config mutation, out-of-scope tool call, or unverified process/pipe cleanup (`INCOMPLETE`).

---

## 10. Recommended Immediate Next Step

Keep Stage 2.6B **`OPEN`** (`0` eligible routes at present). Present this qualification package to the Human Director for a single, narrow **Gate 1 (Phase A -> Phase B) decision**: whether to authorize downloading the `1.5.20` release ZIP for offline member-hash verification and running a **4-session synthetic-probe-only Phase B dynamic qualification** of `antigravity_cli/mcp_stdio` (`agy.exe` `1.5.20` under an isolated ephemeral `--settings` + SEF Stage 1.3.1 v2 external stdio supervisor, ideally with an isolated `GEMINI_API_KEY` so shared desktop keyring state remains untouched), **or** to leave Stage 2.6B `OPEN` indefinitely and retain Stage 2.6A's verified offline consolidation claims as SEF `1.0.0`'s sole efficiency claim.
