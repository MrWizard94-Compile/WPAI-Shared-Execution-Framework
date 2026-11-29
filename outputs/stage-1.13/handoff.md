# Stage 1.13 Grok Windows account-state isolation

**Grok Build 1.0.92 remains `PARTIAL_ISOLATION` and NO-GO.** The archived headless runner's scratch auth file was a symbolic link to ordinary OAuth credentials. The control recorded an unapproved search-tool event despite its configured scope. No route established independent acquisition and renewal of the same subscription grant. [Architecture](architecture.md) · [Claim ledger](source-ledger.json) · [15 route decisions](route-matrix.json)

| Check | Result |
|---|---|
| Baselines | Project `b699ea87f8abeee7cd0b351a5cc0968fc73c9a36`, accepted Stage 1.12 closeout with both Windows jobs passing, and WPAI Constitution v6.24.0 at `0adf5ecee5f7f96ce3749944dc097a003731a6e9`. [Stage 1.12 run](https://github.com/MrWizard94-Compile/WPAI-Shared-Execution-Framework/actions/runs/46218634136) |
| Exact Windows binary | The official 187,417,232-byte AMD64 PE32+ file matches SHA-256 `060e51f93743b540e59c5cf9c81c0ce7b48b61c263f09235d981a6ababb1c9d7`. Its embedded build label is `1.0.92 (b06756fd6256)`. [Official artifact](https://x.ai/cli/grok-1.0.92-windows-x86_64.exe) |
| Exact source | Public mirror `2bdd1d6a6369de0e8c68132ea4539e9abd9e14a8` has verified `SOURCE_REV` `559751fdcec02d413e4c57c8832ab275e4f44980`. Correspondence to the binary was not established. [Mirror marker](https://github.com/xai-org/grok-build/blob/2bdd1d6a6369de0e8c68132ea4539e9abd9e14a8/SOURCE_REV) |
| Exact static scope | Normal and delay PE imports, sections and literal offsets reproduced. The examined Credential Manager and DPAPI names were absent from the measured named-import and literal sets. Actual calls, targets, encryption, file fallback, refresh and writeback remain unknown. |
| Historical process and tools | Stage 1.2 used streaming JSON headless with one stdio fixture and no ACP/TUI. The unexpected control event prevents a complete tool-isolation claim. Direct native shutdown observations and the split fixture's independent EOF remain separate. [Control](../stage-1.2/runs/grok-control.json#L146-L153) · [Stage 0C](../wpai-stage-0b-0c-compatibility.md#grok-shutdown-follow-up) |
| Evidence preservation | All 249 protected files matched byte-for-byte. This covers the 173 prior entries, all 11 Stage 1.12 publication files including its manifest, and 65 Stage 0C paths. Scope, matrix and manifest reproduce offline. [History](historical.sha256) · [Manifest](manifest.sha256) · [Reproduction](../../work/benchmarks/stage-1.13/README.md) |

Current guidance on settings, managed policy, MCP OAuth, plugins, hooks and background workers does not resolve the pinned effective tool set or worker ownership. The 1.0.14 OIDC refresh note and 1.0.92 release notes supply limited version-scoped context. Exact token production, persistence, refresh and provider-side account, device and session effects remain unresolved. [Official changelog](https://x.ai/changelog/build) · [Current enterprise guidance](https://docs.x.ai/build/enterprise)

`authorized_now`, `provider_processes_started`, `live_provider_sessions`, `provider_api_calls` and `account_or_config_changes` are all `0`. No live preflight was authorized or performed.
