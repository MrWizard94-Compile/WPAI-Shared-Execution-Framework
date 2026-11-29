# Grok Build 1.0.92 Windows account-state assessment

**NO-GO.** The observed headless subscription route shared ordinary credential state through a symbolic link. Its control also recorded an out-of-scope search-tool event. No alternate route proves isolated acquisition and renewal of that same grant. The accepted Stage 1.7 classification remains `PARTIAL_ISOLATION`. [Claim ledger](source-ledger.json) · [Route matrix](route-matrix.json)

## Artifact and source provenance

| Evidence | Established scope |
|---|---|
| Official executable | The public Windows x64 file at the recorded URL has 187,417,232 bytes and SHA-256 `060e51f93743b540e59c5cf9c81c0ce7b48b61c263f09235d981a6ababb1c9d7`. The AMD64 PE32+ header and complete `1.0.92 (b06756fd6256)` label were observed after digest validation. The label begins at file offset `0x9124ec8` in `.rdata`. [Official artifact](https://x.ai/cli/grok-1.0.92-windows-x86_64.exe) |
| Static import and literal observations | The normal directory has 18 library descriptors, including process, token, Job Object and loader imports. The delay directory contains Projected File System imports. None of the targeted named WinCred or DPAPI/DPAPI-NG functions appeared in either named import table or as targeted ASCII/UTF-16LE literals in `.rdata`. Ordinals, dynamic resolution, separate modules and other representations were outside that negative observation. Credential, storage and worker literal offsets and all section ranges are in the ledger. [Claim ledger](source-ledger.json) |
| Public mirror | The frozen mirror commit is `2bdd1d6a6369de0e8c68132ea4539e9abd9e14a8`. Its verified `SOURCE_REV` is `559751fdcec02d413e4c57c8832ab275e4f44980`, distinct from build marker `b06756fd6256`. No exact source correspondence was independently established. The mirror's file storage, refresh lock, external helper and minted-token slots, config layering, MCP pool and leader implementations are context for open questions. [Mirror marker](https://github.com/xai-org/grok-build/blob/2bdd1d6a6369de0e8c68132ea4539e9abd9e14a8/SOURCE_REV) · [Mirror storage](https://github.com/xai-org/grok-build/blob/2bdd1d6a6369de0e8c68132ea4539e9abd9e14a8/crates/codegen/xai-grok-login/src/storage.rs#L41-L112) |
| Release notes | The official 1.0.92 entry dated November 19, 2026 covers headless MCP image results and inspection of headless hooks, including trust-gated hooks. This entry supplies no auth implementation or refresh guarantee. The 1.0.14 entry documents proactive OIDC refresh as a default in that earlier release. [Official changelog](https://x.ai/changelog/build) |

## Acquisition, renewal and provider state

```mermaid
flowchart LR
    Ordinary["Ordinary .grok/auth.json"]
    Scratch["Scratch GROK_HOME/auth.json"]
    Driver["Historical Python driver"]
    Root["Grok 1.0.92 headless root"]
    Token["Pinned token owner and cache"]
    Authority["Provider authorization state"]
    Driver -->|"Reads and hashes"| Ordinary
    Driver -->|"Creates link and launches root"| Scratch
    Scratch -->|"Symbolic link to same file"| Ordinary
    Driver -->|"Starts headless process"| Root
    Root -. "Native auth load and fallback unobserved" .-> Token
    Token -. "Refresh trigger, lock and destination unknown" .-> Authority
```

- **Historical file access.** The runner read the ordinary file to check for an xAI OAuth entry and take a before hash. It used `Path.symlink_to` for the scratch file and blocked if linking failed. It compared end bytes and removed the link. The reported unchanged end hash cannot attest absence of access, transient writes, refresh, fallback, migration or server-side mutation. A change to the scratch path may resolve to the same ordinary credential target. The implementation of the pinned provider's reads and writes through that link was unobserved. [Archived setup](../../work/benchmarks/stage-1.2/agent_trials.py#L374-L397) · [Archived cleanup](../../work/benchmarks/stage-1.2/agent_trials.py#L467-L477)
- **Windows and DPAPI.** Credential Manager selects a typed named entry in the credential set associated with the current token's logon session. Selecting a new home or ordinary child process does not change that principal. Exact Grok target name and its dependence on installation, user, home, profile or account are unknown. DPAPI can be user- or machine-scoped. Its participation, protection flags and files are unproven. General crypto and token imports do not establish credential-store calls. Separate logon establishes an OS boundary only and still needs an authorized producer of the existing grant. [CredReadW](https://learn.microsoft.com/en-us/windows/win32/api/wincred/nf-wincred-credreadw) · [DPAPI](https://learn.microsoft.com/en-us/windows/win32/api/dpapi/nf-dpapi-cryptprotectdata) · [Windows process context](https://learn.microsoft.com/en-us/windows/win32/api/processthreadsapi/nf-processthreadsapi-createprocessw)
- **Storage and alternate files.** The unmatched mirror contains a distribution-aware file reader, and the executable contains `auth.json` and token vocabulary. The pinned runtime's file paths outside the selected home, encrypted stores, fallback order, replacement, migration and deletions are unknown. Neither caching a token nor the literal `ephemeral` proves memory-only credential acquisition or storage. The mirror's configurable token slots cannot establish a pinned existing-subscription producer. [Source ledger](source-ledger.json)
- **Acquisition by mode.** Archived headless used the linked ordinary OAuth route. The Stage 0C ACP control separately reports cached sign-in. Current docs describe browser, device and external helper sign-in. Current session interoperability describes conversation storage, with no support guarantee for an isolated TUI-to-headless, ACP/editor or host token transfer. Current auth precedence is configured per-model key, model environment key, active session token, then `XAI_API_KEY`. Exact 1.0.92 precedence and process profile scope remain unknown. [Current authentication](https://docs.x.ai/build/enterprise#authentication) · [Current sessions](https://docs.x.ai/build/features/sessions)
- **Refresh, clearing and remote effects.** Exact token lifetime, proactive refresh or refresh after authorization errors, ownership, locking, rotation, replay protection and persistence destination remain unresolved. The public mirror's file-lock code has no demonstrated relationship to this executable. Current policy docs describe rejecting or clearing nonconforming credentials on reuse and renewal. The pinned effects of login, refresh, logout, deletion, account switching, background reuse and device registration are unknown. No applicable vendor assurance establishes preservation of existing provider-side sessions or ordinary clients. [Earlier release notes](https://x.ai/changelog/build) · [Current managed authentication](https://docs.x.ai/build/enterprise)

## Headless route and process ownership

```mermaid
flowchart LR
    D["Stage 1.2 Python driver"]
    R["Direct Grok headless root"]
    M["One configured stdio Python MCP fixture"]
    W["Native worker, pool, leader or helper"]
    O["Stage 0C independent owner"]
    F["Stage 0C split-route fixture"]
    D -->|"Popen, disabled stdin and captured streaming JSON"| R
    R -. "MCP start and registration recorded, parent unobserved" .-> M
    R -. "Pinned descendant and Job membership unknown" .-> W
    W -. "Pool ownership and lifetime unknown" .-> M
    O -->|"Owns fixture input writer and controls EOF separately"| F
```

Stage 1.2 launched no TUI or ACP. The driver supplied a qualified MCP allow rule, explicit denies including search, narrowed built-ins, requested disabled web search, memory and subagents, and used one synthetic stdio repository-health fixture. Scope checks observed scratch trust, one MCP name, no enabled plugins or hooks, and user/project configuration paths inside the trial. The historical `inspect` gate did not enumerate every built-in or inherited tool. The treatment completed the qualified operation and recorded no extra event. The control recorded `unqualified_or_unapproved_search_tool`, a concrete counterexample to complete exclusion. It establishes a tool event, with no claim of successful web access. [Archived runner](../../work/benchmarks/stage-1.2/agent_trials.py#L398-L449) · [Treatment](../stage-1.2/runs/grok-treatment.json) · [Control](../stage-1.2/runs/grok-control.json#L146-L153)

The driver tracked the direct child and registered the Python fixture through client config. No complete native launcher chain, worker/pool owner, child rights, environment filtering, inherited handles, Job membership, breakaway, cleanup or account-state observations were captured. Current docs describe background commands, loops, monitors, subagents and saved workflows. The public mirror contains parent-pool inheritance and an in-process leader agent. Neither establishes what the pinned headless route invokes, whether it retains credentials or tools, or what outlives prompt, session or root shutdown. [Mirror pool](https://github.com/xai-org/grok-build/blob/2bdd1d6a6369de0e8c68132ea4539e9abd9e14a8/crates/codegen/xai-grok-shell/src/session/acp_session_impl/spawn.rs#L1138-L1156) · [Mirror leader](https://github.com/xai-org/grok-build/blob/2bdd1d6a6369de0e8c68132ea4539e9abd9e14a8/crates/codegen/xai-grok-shell/src/leader/in_process.rs#L1-L28) · [Current background tasks](https://docs.x.ai/build/features/background-tasks)

Stage 0C separately observed native ACP and native headless probe exit 1 without genuine EOF even though both roots exited 0. The split-route owner held and closed fixture input independently and observed genuine EOF and exit 0 on its own fixture. Neither observation promotes the historical headless route to account isolation. [Stage 0C comparison](../wpai-stage-0b-0c-compatibility.md#grok-shutdown-follow-up) · [Separate owner evidence](../stage-0c-grok-supervised-evidence.json)

## Configuration and tool surfaces

| Surface | Evidence and remaining gap |
|---|---|
| Home, environment and policy | The binary contains `GROK_HOME`, `GROK_CONFIG` and `GROK_CONFIG_PATH`. The historical runner set only its scoped home and selected switches. The unmatched mirror has environment overlays below requirements. Current docs specify user and project config, managed defaults and policy requirements, including system-wide examples. The exact Windows system paths, precedence, policy enforcement, import and fallback behavior remain unknown. Managed policy retains authority. [Settings](https://docs.x.ai/build/settings) · [Enterprise settings](https://docs.x.ai/build/enterprise) |
| MCP, OAuth and child environment | Current docs describe stdio and remote connectors, user/project/managed and compatibility sources, env and header interpolation and OAuth tokens under `~/.grok/mcp_credentials.json`. MCP OAuth serves the tool, not the ordinary xAI account. Pinned credential refresh, environment allowlisting, inherited tool inventory, MCP pool ownership and launch parentage were not established. [MCP](https://docs.x.ai/build/features/mcp-servers) |
| Plugins, hooks, trust and built-ins | Current guidance describes global and project files, imported hooks and skills, marketplace/plugins, agents and trust-gated registrations. The archived runner excluded named import families, disabled a named plugin, used scratch trust and tried to deny built-in search. The extra event prevents claiming this was a complete exclusion. Exact client/server search dispatch, hook and tool discoverability, tool allowlist merge and native subprocess filtering remain unresolved. [Plugins and skills](https://docs.x.ai/build/features/skills-plugins-marketplaces) · [Hooks](https://docs.x.ai/build/features/hooks) · [CLI reference](https://docs.x.ai/build/cli/reference) |
| Session, memory, updates and service state | Current guides describe persisted sessions, resume, compaction, auto-update controls, and workflows and background execution. The historical run used a dedicated session ID, disabled memory and requested updater suppression. Exact coverage of sessions, cache, context/memory, DB, logs and updater state is unknown. The selected import names and markers do not establish whether helpers run, self-replace, survive root exit or share an account. [Sessions](https://docs.x.ai/build/features/sessions) · [Headless guide](https://docs.x.ai/build/cli/headless-scripting) · [Modes and workflows](https://docs.x.ai/build/modes-and-commands) |

## Why the alternatives remain NO-GO

Fresh home, separately persisted profiles, Windows keyring or DPAPI and distinct Windows logon have no proven independent token producer. Shared mode or worker reuse retains the account question. Browser or device sign-in requests fresh authorization. API keys, enterprise or workload credentials, and MCP OAuth serve distinct authorization scopes. The current external provider command accepts a separately sourced credential and establishes no supported 1.0.92 route for this existing grant or untouched storage. Current account linking involves account management and does not supply the existing local grant to a new Windows process. The matrix keeps each route's mechanism conditions and eleven proof gates separately. [Route matrix](route-matrix.json) · [Current enterprise auth](https://docs.x.ai/build/enterprise) · [Current account linking](https://docs.x.ai/x-subscription/unify-accounts)
