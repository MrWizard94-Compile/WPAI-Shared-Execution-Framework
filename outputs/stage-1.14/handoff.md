# Stage 1.14 handoff

## Decision

All three providers and all 45 previously assessed routes remain **NO-GO**. No route is eligible for live preflight or native qualification. Every activity counter is zero, including `authorized_now: 0`. This stage used committed project evidence and offline verification only.

| Provider | Pinned Windows client | Stage 1.7 classification | Decision |
| --- | --- | --- | --- |
| Codex | 0.166.0, `codex.exe` | `PARTIAL_ISOLATION` | NO-GO |
| Google Antigravity | 1.5.18, `agy.exe` | `UNKNOWN` | NO-GO |
| Grok Build | 1.0.92, `grok.exe` | `PARTIAL_ISOLATION` | NO-GO |

## Frozen inputs

- Project baseline `583ecb5363d8a019497dc96a41f745cbba6d029d`. The baseline was live on `main` and its Stage 1.13 closeout passed both Windows jobs. [Stage 1.13 hosted closeout](https://github.com/MrWizard94-Compile/WPAI-Shared-Execution-Framework/actions/runs/46224803394)
- Accepted Constitution v6.24.0 at `0adf5ecee5f7f96ce3749944dc097a003731a6e9`. The canonical head and frozen mirror were independently checked. [Frozen Constitution](https://github.com/MrWizard94-Compile/Agents-Constitution/tree/0adf5ecee5f7f96ce3749944dc097a003731a6e9)
- The protected inventory covers 260 byte-verified files. It carries forward every Stage 1.13 historical entry and adds every published Stage 1.13 output and benchmark artifact, including its manifest. [Historical inventory](historical.sha256)

## Provider findings

- **Codex.** Version-matched source establishes technical receipt of host-supplied authentication and the specific support restriction on that protocol. The pinned protocol explicitly limits its intended use to OpenAI internal callers, and the reviewed executable route rejects callbacks. The source does not establish a supported external client that can acquire the existing grant, renew it into isolated storage, and prove ordinary credential and account isolation. Current host-owned documentation retains its own evidence class. [Codex source evidence](../stage-1.11/source-ledger.json)
- **Antigravity.** The committed assessment establishes the exact official archive and member identity and records bounded static observations. The selected WinCred and DPAPI names appear as literals and were absent from the selected normal named imports. That evidence leaves runtime use of those APIs, storage and renewal ownership unresolved. Current ACP documentation and prior cached sign-in do not supply exact-release implementation proof. [Antigravity source evidence](../stage-1.12/source-ledger.json)
- **Grok.** The prior assessment establishes the pinned executable identity, limited PE observations and some separate configuration controls. The historical scratch profile linked its auth file to the ordinary credential file. The control recorded an out-of-scope search-tool event. The unchanged ordinary-file hash is evidence about the sampled endpoints. Credential access, transient writes and remote effects remain unestablished. The unmatched mirror cannot establish exact-release behavior. Native ACP and headless probes and the supervised split fixture retain separate lifecycle findings. [Grok source evidence](../stage-1.13/source-ledger.json)

## Evidence still needed

A candidate would need positive, pinned-release evidence for the supported source of the same grant, access exclusion for ordinary credentials, actual Windows principal and store boundaries, persistence and refresh destinations, provider-side effects, effective tool and configuration policy, and worker and lifecycle independence. The eleven dimensions are evaluated on each candidate separately. Ledger and manifest verification establishes reproducibility against committed bytes. The evidence class and original observation determine the scope of each finding. See [architecture](architecture.md), [provider matrix](provider-matrix.json), [route comparison](route-comparison.json) and [source ledger](source-ledger.json).

Keep all three provider gates closed. Any further work should start with a separately scoped evidence review for one exact route and its unresolved proof requirements. Any later proposal would require positive evidence for every applicable dimension and a separate director decision. The frozen repeatability plan and historical session counts are unchanged.

## Verification and publication

The Windows tests workflow passed on the exact implementation commit `f6a200e960a10826dc9cb52b6e0cdb7d3052bd8f`. The run was triggered by a push to `main` and concluded `success`. Python 3.10.11 and Python 3.14.3 each passed all 16 verification steps, including Stage 1.14 and every prior step. [Hosted run 46251171697](https://github.com/MrWizard94-Compile/WPAI-Shared-Execution-Framework/actions/runs/46251171697)

Local Windows verification ran all 30 offline workflow commands. Each of Python 3.10.11 and 3.14.3 passed 290 tests, including all 17 Stage 1.14 tests, with warnings treated as errors. The two JSON matrices and nine-entry manifest reproduce byte-for-byte.
