# Antigravity 1.5.18 cached ACP route

This evidence model covers `antigravity/acp_cached_cli`, the archived Windows stdio route using the existing Google sign-in. The [route matrix](route-matrix.json) retains all eleven proof dimensions. The [source ledger](source-ledger.json) records what was observed, the exact source locations and the limits of each result.

## Archived process and transport

```mermaid
flowchart LR
    D["Historical Python driver"]
    A["Direct agy.exe root"]
    S["Logical ACP session"]
    M["Session-scoped synthetic MCP fixture"]
    W["Native worker, leader or helper"]
    D -->|"Direct child with stdio"| A
    A -->|"ACP v1 initialize and session/new"| S
    S -->|"One registration with no environment overrides"| M
    A -. "Actual launch, identity and ownership unknown" .-> W
    W -. "Actual fixture parent and handle owner unknown" .-> M
```

| Archived input or observation | Evidence |
| --- | --- |
| Executable and launch | The driver invoked the binary named `agy.exe` under the historical `LOCALAPPDATA/agy/bin` path. It selected the `acp` subcommand and passed `--stdio`, `--disable-telemetry`, `--sandbox`, `--include-default-customizations=false`, `--app-data-dir` with a fresh relative name, and `--log-file` with a trial-local path. Python spawned the root directly from the trial workspace and redirected all three stdio streams. |
| Inherited values | The allowlist was `SystemRoot`, `WINDIR`, `ComSpec`, `PATH`, `PATHEXT`, `ProgramFiles`, `ProgramFiles(x86)`, `ProgramData`, `PROCESSOR_ARCHITECTURE`, `SystemDrive`, `NUMBER_OF_PROCESSORS`, `PUBLIC`, `USERPROFILE`, `APPDATA`, `LOCALAPPDATA`, `HOME`, `USERNAME` and `USERDOMAIN` when present. The harness set `TEMP` and `TMP` to the trial and `GIT_TERMINAL_PROMPT` to zero. No actual values were consulted now. |
| Settings and selectors | The historical driver consulted four ordinary files under the user's `.gemini` directory, namely `settings.json`, `config/settings.json`, `config/mcp_config.json` and `antigravity-cli/settings.json`. It blocked overlapping registrations or explicit allow rules. The chosen relative app-data name was intended to resolve under `.gemini` and the trial log was separate. The driver hashed the four files before and after and removed the trial app-data directory. These observations leave provider reads, transient changes and all other files unresolved. |
| Session and credentials | The driver sent `initialize` and `session/new`, with one local Python stdio MCP registration. The request sent no explicit MCP environment overrides and supplied no token or ACP authentication request. The driver assigned the existing-Google-sign-in label after successful session creation. The control and treatment returned an answer under that label. An earlier blocked attempt had no established auth category. |
| Lifetimes | Each accepted root exited zero without forced kill after the driver closed stdin. Each registered fixture recorded a start and an in-process stop with code zero and was sampled as gone by PID later. The fixture's retained identity, OS exit code, actual parent, independent EOF in either direction, Job membership and additional descendants were unobserved. |

See [launch and selectors](../../work/benchmarks/stage-1.2/agent_trials.py#L242-L265), [session](../../work/benchmarks/stage-1.2/agent_trials.py#L340-L371), [control](../stage-1.2/runs/antigravity-control.json), [treatment](../stage-1.2/runs/antigravity-treatment.json) and [earlier attempt](../stage-1.2/attempts/antigravity-control-attempt2.json).

## Exact release and method

Official tag `1.5.18` resolves to `81cbba094c9c075ec930a5e6ee2cd6c958d2f952`. The verified 85,458,447-byte ZIP contains one 245,461,240-byte `antigravity.exe` member. The full archive SHA-256 and member SHA-512 match the official asset metadata and the prior updater-manifest record, respectively. The asset and the archived installer identify the same payload. The public tag tree and sampled release history publish notes and examples. The reviewed tree and release assets do not establish an implementation source revision, dependency lockfile, reproducible build recipe, matching public PDB or versioned ACP credential contract. The exact notes describe plugin and URI-permission fixes. The earlier 1.5.17 notes describe renewal changes and remain earlier-release context. [Official release](https://github.com/google-antigravity/antigravity-cli/releases/tag/1.5.18) · [Tag tree](https://api.github.com/repos/google-antigravity/antigravity-cli/git/trees/81cbba094c9c075ec930a5e6ee2cd6c958d2f952?recursive=1) · [Release notes](https://github.com/google-antigravity/antigravity-cli/blob/81cbba094c9c075ec930a5e6ee2cd6c958d2f952/CHANGELOG.md)

An offline parser read the verified member as data and recorded file offsets, RVAs, import metadata, ASCII and UTF-16LE probes, and CodeView identity. The outer PE has zero delay-import RVA and size. The CodeView record names `cli.pdb` and the raw COFF symbol table is absent. The embedded Go metadata preserves compiler and function information and has an empty module record. Bounded DUMPBIN disassembly started at identified function boundaries. It confirmed direct-call instructions and four sampled RIP-relative references. The parser reproduces the selected direct calls from their addresses, names and instruction bytes. The ledger keeps the broader byte-pattern candidates separate from decoded instructions. Indirect dispatch, unreviewed ranges, other modules and runtime branch outcomes remain outside the static coverage. [Static measurements and method](source-ledger.json)

## Credential acquisition, store and renewal

| Evidence level | Finding |
| --- | --- |
| Exact static call edges | ACP's auth adapter calls `EnsureAuthenticated`, which calls silent method selection. The latter can load a persisted method. An ACP backend token-store constructor calls `NewCompositeTokenStorage`. These are code paths for method selection and storage. The archive supplies no winning token producer or profile. |
| Exact linked keyring and file code | `windowsKeychain.Get` calls `GetGenericCredential`, which calls the WinCred read wrapper and reaches `SyscallN`. Separate keyring methods call the write and delete wrappers. The composite store links keyring loads, file healing, keyring writes and migration. A compiled migration routine calls both file writing and quiet keyring removal. A CLI file-store routine directly calls `WriteFile`. |
| API and platform scope | Normal named imports contain resolver APIs. Selected WinCred and DPAPI spellings appear as data, with selected DPAPI-NG names absent in the bounded probes. Resolver calls and credential wrapper calls are individually established. Their presence alone leaves the actual dispatch target, credential record or protection parameters for this route unknown. |
| Renewal scope | Compiled CLI auth functions call a saving token source. The separate refresh callback has a call to `applyStoredToken`. A bounded OAuth helper references `refresh_token`. The archived route's effective caller, trigger, authority, race handling, destination and removal or reuse of old state remain unknown. |
| Current documentation | The vendor currently describes cached CLI sign-in in ACP and native keyring reuse on supported platforms. Windows platform documentation defines the Windows credential set by effective logon token and describes target, type and persistence. Standard DPAPI may use user or machine scope, while DPAPI-NG uses a protection descriptor. These descriptions supply context for the proof requirements. |

File selectors, sandbox flags and worker PIDs cannot establish a separate Windows principal. The archive has no effective logon identity measurement or Credential Manager target naming and persistence proof. No route-specific DPAPI operation, flag or descriptor was established. The session label and local artifact measurements leave provider-side device, session, account, other-client and subscription effects unknown. See [static calls and limits](source-ledger.json), [current ACP authentication](https://antigravity.google/docs/ide/extensions/acp/#authentication), [current keyring documentation](https://antigravity.google/docs/install/#local-silent-keyring-sign-in), [CredReadW](https://learn.microsoft.com/en-us/windows/win32/api/wincred/nf-wincred-credreadw), [DPAPI](https://learn.microsoft.com/en-us/windows/win32/api/dpapi/nf-dpapi-cryptprotectdata) and [DPAPI-NG](https://learn.microsoft.com/en-us/windows/win32/api/ncryptprotect/nf-ncryptprotect-ncryptprotectsecret).

## Workers, policy and tools

The pinned ACP flag registration supplies a static reference to `process-per-session`. Compiled code calls `Serve` and `runRouter` on distinct branches. The examined worker launcher creates stdin and stdout pipes and starts a command. Current editor guidance describes the worker flag as opt-in. The archived harness supplied no such flag, and the pinned default and effective route choice remain unverified. The session-new handler has a direct MCP preload and spec-loading path. Neither fact identifies the fixture's Windows parent, the set of helpers, workers or leaders, or their tokens, Job boundaries, inherited environments, handle lifetimes or cleanup. Synthetic lifecycle studies have their own separate evidence. [Static calls](source-ledger.json) · [Current ACP flags](https://antigravity.google/docs/ide/extensions/acp/#acp-flags)

The archive records requested sandboxing and customization settings, one registered fixture, scoped permissions and the observed fixture operations. It leaves exact global/project/managed policy and trust precedence, MCP subprocess environment, plugin, hook, skill and built-in availability, session/memory paths and update or background behavior unresolved. The rolling guides describe possible configuration layers. The pinned release notes and executable markers do not identify every effective setting. [Settings](https://antigravity.google/docs/settings) · [MCP configuration](https://antigravity.google/docs/mcp?tab=cli) · [Permissions](https://antigravity.google/docs/permissions) · [Hooks](https://antigravity.google/docs/hooks) · [Plugins](https://antigravity.google/docs/plugins?tab=cli)

The decision remains **NO-GO**. All five authorization and activity counters are zero.
