# Stage 1.10 driver-loss recovery handoff

The independent Windows witness observed real driver exit 97 through a query-and-wait handle at each of the four required checkpoints. It survived, used its own guard termination handle and verified that the subject, fixture and guard jobs settled within eight seconds. Fixture EOF and the interrupted transaction remained unavailable. [Architecture](architecture.md) · [Evidence](evidence.json)

| Case | Verified result |
|---|---|
| Normal control | Accepted Stage 1.8 transaction completed with genuine fixture EOF and zero exits. |
| Before release | The controller was still suspended. The witness settled subject, fixture and guard with totals of 0, 0 and 1. |
| Actors verified | The witness retained the controller and four verified actor identities and settled all owned jobs. |
| In flight | The driver died after three request observations with the fixture gate held. The witness recovered the owned jobs. |
| Response verified | The driver died after the fixed response and before shutdown. Settlement carried no EOF claim. |
| Fixture observation withheld | Guard termination succeeded and exit evidence remained available. Final accounting stayed null and recovery was unsettled. |
| Driver journal missing | The journal was absent and all file and preservation claims were false. Guard recovery still settled. |

The witness held effective driver access `0x101000` and job access `0x04`, `0x04` and `0x0C` for subject, fixture and guard. The harness injected the driver exit and independently checked both journals. The witness performed guard recovery without driver acknowledgment, cleanup or journal data. Present driver journals were incomplete and had matching fingerprints during read-only inspection. Their preservation flags were false.

The frozen project baseline was `21302b51eec4b15932b4262aaea9d98d6048a6c5`. The canonical Constitution was v6.24.0 at `0adf5ecee5f7f96ce3749944dc097a003731a6e9`. The Stage 1.7 matrix and accepted Stage 1.8.1, 1.9 and 1.9.1 artifacts were checked against the frozen source and evidence. The public measurements came from a real Windows replay under Python 3.14.3.

| Check | State |
|---|---|
| Real and independently observed driver failure at all four checkpoints | PASS |
| Witness survives, owns separate evidence and independently recovers the guard | PASS |
| Exact settled accounting and bounded recovery, with explicitly unsettled negative case | PASS |
| Attachment integrity, absence and mutation rejection | PASS |
| Normal control, historical preservation and deterministic public evidence | PASS |
| Exact hosted implementation workflow | PASS. The `Windows tests` push to `main` at `d0223279419e1a077e2cfccf41055657e724fafd` concluded `success`. Python 3.10.11 and 3.14.3 each passed all twelve verification steps. [Run 46180771548](https://github.com/MrWizard94-Compile/WPAI-Shared-Execution-Framework/actions/runs/46180771548) |
| Exact hosted closeout workflow and final branch/PR inventory | EXTERNAL CHECK |

All 150 historical files matched byte-for-byte. All three native routes remain **NO-GO** and `authorized_now` remains `0`. No provider activity or account changes occurred. [Historical inventory](historical.sha256) · [Publication manifest](manifest.sha256)
