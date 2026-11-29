# Stage 1.14 evidence architecture

The synthesis compares three pinned provider assessments. Every provider remains NO-GO, and every activity and authorization counter is zero. The evidence cutoff is project commit `583ecb5363d8a019497dc96a41f745cbba6d029d`. The frozen Constitution is v6.24.0 at `0adf5ecee5f7f96ce3749944dc097a003731a6e9`.

## Evidence flow

```mermaid
flowchart LR
    H["Stage 1.7 dispositions and earlier evidence"]
    C["Stage 1.11 Codex source ledger and routes"]
    A["Stage 1.12 Antigravity source ledger and routes"]
    G["Stage 1.13 Grok source ledger and routes"]
    L["Stage 1.14 source ledger and protected file hashes"]
    P["Provider matrix with 11 proof dimensions"]
    R["Route comparison with original decisions and proof states"]
    V["Offline consistency and reproduction checks"]
    H --> L
    C --> L
    A --> L
    G --> L
    L --> P
    L --> R
    P --> V
    R --> V
```

The [source ledger](source-ledger.json) registers protected artifacts by revision, path and SHA-256. It identifies claims by original JSON pointer or line range and retains their original evidence classes. The [provider matrix](provider-matrix.json) records reviewed provider-level conclusions against those references. The [route comparison](route-comparison.json) separately transcribes all 45 candidates and retains the original provider route IDs, proof field names, states and details. A dimension without a dedicated source field is `UNKNOWN` and links to the whole original row. Codex's host route maps `pinned_public_support` to `pinned_release_support` and retains its scoped `DISPROVEN` state. A favorable finding from one candidate supplies no proof to another.

Exact release source, exact static binary observations, release metadata, exact official documentation, earlier or current-only documentation, historical repository evidence, inference and unknowns keep distinct classifications. `PARTIAL` records limited proof. `UNKNOWN` records a question the evidence leaves open. `DISPROVEN` records contradiction for the specified claim and route. The offline validator checks protected bytes, provenance and consistent reproduction. The original observations retain the assurance attached to their original methods. See [source ledger](source-ledger.json).

## Common proof requirements

| Dimension | Evidence needed for a single pinned candidate |
| --- | --- |
| Existing-subscription compatibility | Demonstrate use of the already-held grant and show that the supported mechanism uses the same entitlement. |
| Token acquisition source | Identify the supported acquisition path and actual issuer, process and source for that grant. |
| Ordinary credential preservation | Establish that the tested Windows route cannot read or mutate the ordinary credential files or stores. |
| Persistent credential storage | Account for profile, cache, file, keyring, migration, fallback and writeback effects. |
| Windows credential isolation | Establish the effective Windows principal, credential target and any applicable DPAPI scope. |
| Refresh ownership | Identify the renewing process, its authority and when it renews. |
| Refresh persistence destination | Establish the destination and isolation of rotated or replaced material, including fallback. |
| Provider-side effects | Establish the effects on account, session, device, subscription and other clients. |
| Configuration and tool isolation | Establish effective policy and inherited configuration, including MCP, OAuth, plugins, hooks, skills, built-ins and imported tools. |
| Worker and process isolation | Account for workers, leaders, pools, helpers, descendants, Job membership, environment and lifecycle. |
| Pinned-release support | Tie the complete supported mechanism to the exact executable or version-matched source. |

## Provider boundaries

- **Codex 0.166.0.** The exact source describes technical receipt of host-supplied authentication through an explicitly internal protocol. The reviewed executable route rejects callback use. Current documentation establishes a separate current-docs class for host-owned instructions, with host provenance and renewal still unresolved for the existing subscription. The Stage 1.11 public-support disproof stays attached to the pinned host candidate. See [Codex source ledger](../stage-1.11/source-ledger.json) and [route matrix](../stage-1.11/route-matrix.json).
- **Antigravity 1.5.18.** Exact-release evidence identifies the verified official archive and executable member. The committed PE findings saw selected WinCred and DPAPI names as literals and did not find the selected names among normal named imports. Runtime resolution, helpers, store targets, refresh destinations and provider-side effects remain unresolved. Current ACP documentation and cached-sign-in behavior have separate provenance from exact-release implementation. See [Antigravity source ledger](../stage-1.12/source-ledger.json) and [route matrix](../stage-1.12/route-matrix.json).
- **Grok Build 1.0.92.** The exact Windows artifact was identified in the prior assessment and the public mirror revision is unmatched. The archived headless runner linked scratch `GROK_HOME/auth.json` to the ordinary file, and the control recorded `unqualified_or_unapproved_search_tool`. The hash comparison cannot determine transient credential access or provider-side effects. The search event establishes a tool-perimeter exception, with successful lookup and web access unestablished. Native Stage 0C ACP and headless observations ended with exit 1 without genuine EOF. The separately supervised split fixture observed EOF on its own route. Its lifecycle proof does not transfer to headless or ACP. PE findings have the scope of the selected imports and literals, leaving dynamic resolution, other modules, helpers and alternate representations unresolved. See [Grok source ledger](../stage-1.13/source-ledger.json) and [route matrix](../stage-1.13/route-matrix.json).

A separate directory or configuration changes where an application looks for some files. A separate process can still inherit the same Windows identity, environment and access to profile and credential stores, use the same helper, or renew the same provider-side session. A Windows Job Object can establish evidence about contained descendants and termination. The effective logon principal, credential target, DPAPI scope, supported grant source and remote side effects require their own evidence. Even a separate Windows logon would leave the supported source of the already-held grant to establish. New consent, API keys, workload identity and MCP OAuth carry distinct authority. See [source ledger](source-ledger.json), including `note.identity_boundary` and `note.alternate_authority`.
