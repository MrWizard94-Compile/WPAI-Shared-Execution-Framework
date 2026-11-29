# Stage 1.15 handoff

**Decision: NO-GO** for `antigravity/acp_cached_cli`, the archived stdio ACP route with an existing Google sign-in. Two proof dimensions remain `PARTIAL` and nine remain `UNKNOWN`. Eligibility, live preflight and native qualification remain closed. All five authorization and provider activity counters stayed at zero. [Route matrix](route-matrix.json)

## Frozen inputs

- Project `main` started at `ce95007343796b8c1e4a6f7b5713cc70f64a0f9a`, with the Stage 1.14 Windows closeout green on both Python versions. [Stage 1.14 hosted closeout](https://github.com/MrWizard94-Compile/WPAI-Shared-Execution-Framework/actions/runs/46251462946)
- Canonical WPAI Constitution v6.24.0 was verified at `0adf5ecee5f7f96ce3749944dc097a003731a6e9`. The protected inventory covers 270 files, including the Stage 1.14 manifest with the director-confirmed content SHA-256 `dbd965045e7b2fb8b154c6d8b637f8f5e1cd60d16106f9b1cd8fee389119633b`. [Historical inventory](historical.sha256)

## What the evidence supports

- **Archived route.** The Python driver directly spawned the installed `agy.exe` 1.5.18 stdio ACP root. It supplied an explicit trial workspace and selectors, registered one fixture and recorded the existing Google sign-in label after `session/new`. The label supplies no credential lookup or renewal trace. Both roots exited zero, and the fixtures recorded clean stops and were later sampled as gone. Complete descendant and pipe coverage remains open. [Archived route reconstruction](architecture.md#archived-process-and-transport)
- **Pinned release.** The official tag commit is `81cbba094c9c075ec930a5e6ee2cd6c958d2f952`. The official ZIP SHA-256 is `3f705965ba256add649a68be8834f73185034bdf206a457255b8a3d3c0497cac`. Its sole `antigravity.exe` member has SHA-512 `53605db7013dfed51e8c416d51e0c17a3b5ad0750c13da5669954ba4a281318746be0cf8cde2b256cfdb4bfbdade4badad1a0503931f8458416184549afa06b6`, matching the archived installer identity. The public tag and assets establish neither corresponding implementation source nor a matching public PDB. [Exact release identity](source-ledger.json) · [Official release](https://github.com/google-antigravity/antigravity-cli/releases/tag/1.5.18)
- **New static findings.** The outer PE has an empty delay-import directory. Verified Go function information and bounded disassembly establish linked Windows keyring wrappers, ACP credential method selection, conditional file and keyring migration code, refresh-related calls, and distinct server and router branches. A selected worker launcher creates pipes and starts a process. The actual credential and worker selections for the archive remain unobserved. [Static methods and observations](architecture.md#exact-release-and-method)

Evidence gaps remain for the credential source and target, actual Windows principal and protection scope, renewal ownership and destination, provider-side effects, effective tool policy and the complete native process and pipe graph. Current guidance describes keyring and worker behavior for its documented release surface. The pinned evaluation retains that guidance as current-only and leaves the unsolved gates open. [Source ledger](source-ledger.json)

The qualification decision is unchanged. Further review would need exact-route evidence for the missing credential and worker branch values and a complete supported contract tied to this build.
