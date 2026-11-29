# Antigravity CLI 1.5.18 Windows account-state assessment

The official 1.5.18 Windows x64 ZIP contains a single AMD64 executable whose SHA-512 equals the historical installer-manifest digest. The match identifies the exact executable previously named `agy.exe` by the installer evidence. The static review did not establish how a second process obtains the existing personal Google subscription without using ordinary account state. The provider remains **NO-GO** with the historical classification `UNKNOWN`. [Source ledger](source-ledger.json) · [Route matrix](route-matrix.json)

## Release and evidence boundaries

| Evidence | What it establishes |
|---|---|
| Official release and archived updater digest | The GitHub release ZIP matches its published SHA-256. Its only member, `antigravity.exe`, matches the archived SHA-512. The rolling Windows manifest returned 1.5.19 during this review, so it cannot attest the older bytes independently. [Official release](https://github.com/google-antigravity/antigravity-cli/releases/tag/1.5.18) · [ZIP asset metadata](https://api.github.com/repos/google-antigravity/antigravity-cli/releases/assets/794515569) · [Current manifest](https://antigravity-cli-auto-updater-974169037036.us-central1.run.app/manifests/windows_amd64.json) |
| Exact public release record | Official tag `1.5.18` resolves to `81cbba094c9c075ec930a5e6ee2cd6c958d2f952`. Its public tree contains 22 entries consisting of release notes, examples, repository templates and artwork. The generated source archive represents that tag tree. It does not supply the shipped credential, configuration, updater or worker implementation. Exact release notes describe cross-drive plugin loading and file-URI permission fixes. [Pinned release notes](https://github.com/google-antigravity/antigravity-cli/blob/81cbba094c9c075ec930a5e6ee2cd6c958d2f952/CHANGELOG.md#L7-L14) · [Public tag tree](https://api.github.com/repos/google-antigravity/antigravity-cli/git/trees/81cbba094c9c075ec930a5e6ee2cd6c958d2f952?recursive=1) |
| Version-matched static binary | After validating both digests, the Python inspector read the ZIP member in memory. It checked the COFF machine field and recorded exact ASCII positions and counts within `.rdata`. Credential Manager and DPAPI names are present as literals and absent as named imports from the normal PE import directory. That measurement does not determine dynamic resolution, call sites, usage or target naming. No executable was written to disk or run. [Static observations](source-ledger.json) |
| Other release and rolling guides | The pinned tag retains the prior 1.5.17 note about proactive OAuth refresh, retry before streaming and a separate remote MCP OAuth change. Those notes do not prove the pinned build's writeback or runtime behavior. The current vendor guides are classified as current-only and dated in the ledger. [Earlier release notes](https://github.com/google-antigravity/antigravity-cli/blob/81cbba094c9c075ec930a5e6ee2cd6c958d2f952/CHANGELOG.md#L16-L29) · [Rolling changelog](https://antigravity.google/docs/changelog/) |

## Credential acquisition, persistence and refresh

```mermaid
flowchart LR
    A["Ordinary App, IDE, CLI or SDK sign-in"]
    K["OS credential set selected by current logon token"]
    P["Independent Windows CLI process"]
    M["Process-local token profile"]
    G["Google authorization service"]
    S["Credential destination or broker"]
    A -. "Current guide describes shared auth" .-> K
    K -. "Pinned target and acquisition path unknown" .-> P
    A -. "Supported memory-only handoff unproven" .-> M
    P -. "Profile initialization and fallback unknown" .-> M
    M -. "Pinned refresh owner and trigger unknown" .-> G
    G -. "Writeback and session effects unknown" .-> S
```

- **Windows semantics.** Windows selects the credential set through the current token's logon session. Target name and type identify a record in that set. Persist governs availability beyond the current session. A user, account, installation or data path affects naming only if the application makes it an input. An alternate `HOME`, application-data root, log, PID or worker alone does not create a separate Windows principal. Reads, writes and deletes have distinct Win32 contracts. [CredReadW](https://learn.microsoft.com/en-us/windows/win32/api/wincred/nf-wincred-credreadw) · [CREDENTIALW](https://learn.microsoft.com/en-us/windows/win32/api/wincred/ns-wincred-credentialw) · [CredWriteW](https://learn.microsoft.com/en-us/windows/win32/api/wincred/nf-wincred-credwritew) · [CredDeleteW](https://learn.microsoft.com/en-us/windows/win32/api/wincred/nf-wincred-creddeletew)
- **Pinned implementation gap.** API name bytes establish neither a wrapper's reachability nor its arguments. Exact target derivation and whether App, CLI, IDE or ACP share the same entry are unknown. No identified producer seeds a second process with the ordinary grant in memory without opening ordinary storage. Whether this build uses a keyring, app-state file, migration, encrypted fallback, broker or another cache to acquire and persist a token profile is unverified for the archived route. The archived existing-auth result supplies no credential lookup trace. [Source ledger](source-ledger.json)
- **Current sign-in and cleanup.** The current guide describes silent native-keyring retrieval of a valid saved profile and local sharing across App, CLI, IDE extensions and SDK. The current ACP guide describes reuse of cached CLI credentials. The authentication guide describes local credential and cache cleanup and explicit disconnect purging saved keyring profiles. Exact 1.5.18 acquisition, fallback, affected entries, startup or shutdown writes and provider revocation were not established. [Authentication](https://antigravity.google/docs/install/) · [ACP guide](https://antigravity.google/docs/ide/extensions/acp/)
- **Renewal and provider state.** The pinned callback/worker owner, credential lifetime, credential re-read, rotation, collision handling and writeback destination are unknown. Normal use, refresh, browser sign-in, terminal-code sign-in, cross-surface reuse, worker reuse and logout have no applicable vendor guarantee of unchanged Google account, device registry, existing sessions or ordinary clients for this route. Generic Google OAuth documents renewal and invalidation conditions, but local isolation cannot settle a provider-side consequence. [Google OAuth lifecycle](https://developers.google.com/identity/protocols/oauth2) · [Current sign-in and logout](https://antigravity.google/docs/install/)

## Historical ACP and current process guidance

```mermaid
flowchart LR
    D["Historical Python driver"]
    A["Direct agy.exe ACP root"]
    L["One logical ACP session"]
    M["One session-scoped stdio MCP fixture"]
    W["Provider workers, leader or shared service"]
    D -->|"Popen, stdio, wait for direct child"| A
    A -->|"initialize and session/new"| L
    L -->|"Registers one fixture over ACP"| M
    A -. "Pinned ownership and descendants unknown" .-> W
    W -. "MCP parent, inheritance and lifetime unknown" .-> M
```

The historical driver directly launched the ACP root with a bounded environment, working directory, relative app-data name and disposable log. It created one logical session, registered a local Python fixture with no explicit MCP environment overrides, and bounded its tool permission decisions. It closed the root's stdin and waited or killed the direct child. It did not count child processes, query job membership, observe a Windows token or prove isolation of worker and RPC pipe lifetimes. An empty MCP override list also does not prove an empty or filtered inherited environment. [Archived spawn and close](../../work/benchmarks/stage-1.2/agent_trials.py#L63-L124) · [Archived selectors and session](../../work/benchmarks/stage-1.2/agent_trials.py#L242-L371)

Current editor guidance describes an optional process-per-session worker, required for editor-configured HTTP MCP, and a distinct named editor ACP surface also appears in vendor release notes. The archived route used CLI stdio and did not select that worker option or HTTP MCP. The literal flag in the pinned executable does not prove the default, worker creation or credentials. PID separation supplies no Windows identity change. Worker spawning, reuse, leader or service lifetime, retention of tools or credentials, effective security tokens, MCP parentage, inherited handles, and shutdown or restart mutations all remain unknown. [Current ACP options](https://antigravity.google/docs/ide/extensions/acp/) · [Windows process creation](https://learn.microsoft.com/en-us/windows/win32/api/processthreadsapi/nf-processthreadsapi-createprocessw)

## Files, policy and tools

| Surface | Current guide or historical observation | Pinned evidence boundary |
|---|---|---|
| User settings and trust | CLI preferences and keybindings under `~/.gemini/antigravity-cli`. Global `.gemini/config` and project `.agents` load customizations. Current CLI can normalize settings on startup. The historical driver hashed four ordinary candidate files before and after. | Those bounded hashes cannot show read access, temporary writes or exclusion of other configuration. Exact trust rules, settings merge and project selection remain unknown. [Settings](https://antigravity.google/docs/settings) |
| System and managed policy | Admin and enterprise controls cover aspects of tools, plugins and permissions. Project and session requests can supply other inputs. | System and cloud source locations, priority, offline or failure policies, imported grants and effective policy are unknown for this executable. Managed policy remains binding. [Permissions](https://antigravity.google/docs/agent-permissions) · [Changelog](https://antigravity.google/docs/changelog/) |
| MCP and its OAuth | Current CLI supports global, workspace and plugin MCP registrations, local stdio or remote HTTP, per-server environment overrides, headers, ADC and OAuth. Running duplicate names can retain the already running server. Some tool schema data stays under app-data. | The historical session reported one MCP registration. It supplies no complete inventory of built-ins and inherited registrations, distinct credential-store proof or MCP OAuth/refresh trace. Current remote OAuth docs do not establish token paths or child environment filtering for 1.5.18. [MCP](https://antigravity.google/docs/mcp?tab=cli) |
| Hooks, plugins and imported tools | Current hooks can load from workspace, global and plugin configuration and run at session or tool boundaries. Current plugins can add MCP, skills and capabilities and import customizations from other clients. | The historical customization flag and approved tool operation do not identify every provider-loaded built-in, imported or policy tool. Trust and policy applicability remain unverified. [Hooks](https://antigravity.google/docs/hooks) · [Plugins](https://antigravity.google/docs/plugins?tab=cli) |
| Local state and updater | Current hooks identify surface-specific transcript and artifact roots. Current commands describe resume and persisted history. The pinned binary contains an updater endpoint marker. | The relative app-data selector and log target do not locate every history, session, memory, cache, DB, updater or App/IDE shared path. Update triggers, helper ownership and environmental overrides beyond the archived driver are unknown. [State paths](https://antigravity.google/docs/hooks) · [CLI reference](https://antigravity.google/docs/cli-reference?hl=en) · [Releases](https://antigravity.google/releases) |

## Route decisions

- **Existing local state.** A fresh directory has no credential producer. Keyring reuse requires access to the stored profile by construction. App/IDE sharing and cached ACP lack a pinned safe acquisition and renewal method. An actually distinct Windows logon would still need a supported way to obtain this grant. No such memory-only or host-provided path was established. [Route matrix](route-matrix.json)
- **Fresh personal authorization.** Browser, explicit ACP and remote SSH/terminal-code login may use the same plan entitlement. Each presents a new authorization or exchange rather than demonstrating reuse of the already-held grant. Writeback and provider-side effects stay unresolved. [Sign-in options](https://antigravity.google/docs/install/) · [ACP authentication](https://antigravity.google/docs/ide/extensions/acp/)
- **Other authorization or execution.** Gemini API keys use API entitlements. ADC resolves Cloud-selected credentials from a configured file, a local ADC file or an attached identity, and enterprise sign-in uses organization or project entitlement. SDK local models do not use the existing personal subscription. Remote Control attaches to a running instance and Remote Agents run outside the separate local Windows boundary. [Authentication](https://antigravity.google/docs/install/) · [ADC precedence](https://docs.cloud.google.com/docs/authentication/application-default-credentials) · [Remote Agents](https://antigravity.google/docs/remote-agents/)

Every candidate has at least one unresolved or disproven proof gate. The route matrix records the mechanism's prerequisites separately from isolation proof. There is no authorized live preflight.
