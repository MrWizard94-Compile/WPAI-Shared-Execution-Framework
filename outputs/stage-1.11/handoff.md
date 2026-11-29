# Stage 1.11 Codex subscription handoff assessment

**Decision: NO-GO.** Static review of Codex CLI 0.166.0 did not establish a supported way for an independently launched process to use an already signed-in ChatGPT subscription in memory while preserving ordinary credential storage and provider-side session state. Codex stays `PARTIAL_ISOLATION`. Antigravity and Grok also remain **NO-GO**. [Architecture](architecture.md) · [Fifteen candidate routes](route-matrix.json)

- **Fresh ephemeral store.** A new process starts with an empty memory store. Effective ephemeral does not fall back to persistent auth, but configuration and auth-input precedence still apply.
- **Standalone app-server.** The experimental interface can accept and retain a host's ChatGPT access token in memory. The host must already have the grant and handle refresh. Neither a supported existing-session token producer nor the host's refresh and storage guarantees were established.
- **Noninteractive exec.** It starts an embedded app-server and explicitly rejects the external token refresh callback. Its thread ephemerality flag does not determine credential storage.
- **Existing signed-in first-party process.** The legacy status RPC can conditionally return a bearer token. Its managed auth path can refresh, the response does not delegate refresh, and a supported nonmutating handoff from an ordinary running application was unproven.
- **Persistent reuse or a new grant.** File and keyring reuse touch ordinary credentials. Browser, device and preview integrations require new authorization. Alternate environment, workload and MCP credentials do not provide the requested handoff.

The unresolved prerequisites are a supported source for already-held credentials, a refresh owner that can preserve ordinary storage, an applicable vendor guarantee about unchanged provider-side account and device state, and verified effective policy and shared-state boundaries. An in-memory receiver proves no more than its own local storage behavior. [Pinned source claims and current official documentation](source-ledger.json)

## Verification and publication

| Check | Evidence |
|---|---|
| Project baseline | `6df1d311015868947291cd9a6f189d39cd264a68`. The Stage 1.7 isolation matrix and Stage 1.10.1 reference evidence matched their accepted hashes. |
| Governance | WPAI Constitution v6.24.0 at `0adf5ecee5f7f96ce3749944dc097a003731a6e9`. The frozen source and all 23 declared mirror files matched. |
| Release provenance | The official `rust-v0.166.0` tag resolved to `6ff1e1ca3b30fc8b914720681fcf5fe62e95f856`. All pinned source locators were checked against the extracted public archive. [Pinned release](https://github.com/openai/codex/releases/tag/rust-v0.166.0) |
| Offline verification | The claim checks, mutation tests and deterministic regeneration passed locally on Windows with Python 3.10 and 3.14. All 163 historical files matched byte-for-byte. [Reproduction](../../work/benchmarks/stage-1.11/README.md) · [Historical inventory](historical.sha256) · [Manifest](manifest.sha256) |
| Hosted implementation workflow | PASS. The `Windows tests` push to `main` at `ed4eba257633d69a8693b9024cb4ed55d0a51022` concluded `success`. Python 3.10.11 and 3.14.3 each passed all 13 verification steps, including Stage 1.11. [Run 46213380484](https://github.com/MrWizard94-Compile/WPAI-Shared-Execution-Framework/actions/runs/46213380484) |
| Hosted closeout workflow | The separate closeout commit requires its own exact-SHA verification. |

`authorized_now`, `provider_processes_started`, `live_provider_sessions`, `provider_api_calls` and `account_or_config_changes` are all `0`. This was a static review of public material and frozen repository evidence.
