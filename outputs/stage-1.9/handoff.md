# Stage 1.9 driver-owned fallback recovery

The driver independently observed witness exit 94 in all four fault cases. It then terminated the guard and verified all three owned Windows jobs empty within eight seconds. The witness journals stayed byte-identical and incomplete. Each driver-owned fallback journal validated as unavailable with a separate settled or unsettled recovery result. [Evidence](evidence.json) · [Architecture](architecture.md)

| Scenario | Observed outcome |
|---|---|
| Normal control | Frozen Stage 1.8 operation completed successfully with genuine fixture EOF and zero exits. |
| Before controller release | The witness died while the controller was still suspended. Job totals were subject 0, fixture 0 and guard 1. |
| Actors verified | The driver retained and checked all four actor identities. Job totals were subject 2, fixture 1 and guard 5. |
| In flight | Three request observations were verified while the fixture gate was held. The controller remained live until driver recovery. |
| Response verified | The fixed response was verified before normal shutdown began. Fixture EOF remained unavailable. |
| Fixture observation withheld | The guard termination request succeeded and process exits were retained. Final job accounting stayed null and recovery remained unsettled. |

The project baseline was `42a6bbce98fe3b27604229dede034614f00b23dd`, and the frozen Constitution was v6.24.0 at `0adf5ecee5f7f96ce3749944dc097a003731a6e9`. The Stage 1.7 isolation matrix and repeatability plan matched their frozen hashes. All three native routes remain **NO-GO** and `authorized_now` remains `0`. No native provider, access to credentials or account changes were involved.

| ID | Status | Evidence |
|---|---|---|
| A01 | PASS | Verified exact live project and Constitution revisions. |
| A02 | PASS | Verified frozen isolation matrix and zero authorization. |
| A03 | PASS | Stage 1.8.1 source, evidence and manifest matched their accepted bytes. |
| A04 | PASS | Three separate retained driver, controller and witness identities verified. |
| A05 | PASS | Effective restricted job, process and startup-handle rights checked by the kernel. |
| A06 | PASS | Runtime driver job rights exclude assignment. |
| A07 | PASS | Real witness termination injected at all four required checkpoints. |
| A08 | PASS | Retained handle independently supplied the actual signal and exit. |
| A09 | PASS | Guard recovery completed without either peer's acknowledgment. |
| A10 | PASS | Guard and nested jobs verified empty inside the deadline on each settled run. |
| A11 | PASS | Independent retained exits and exact job accounting captured. |
| A12 | PASS | Withheld accounting and unavailable reads remained explicit. |
| A13 | PASS | Faults reported fixture EOF unavailable. The normal control demonstrated actual EOF. |
| A14 | PASS | Distinct fallback writer and unchanged read-only witness attachment verified. |
| A15 | PASS | Live settled and deliberately unsettled recovery distinguished. |
| A16 | PASS | Canonical chain, timing, ordering, attachment and mutation tests passed. |
| A17 | PASS | Frozen Stage 1.8 tests and normal control passed. |
| A18 | PASS | 137 historical source and evidence files matched byte-for-byte. [Inventory](historical.sha256) |
| A19 | PASS | Replayed stable evidence and verified the publication hashes. [Manifest](manifest.sha256) |
| A20 | PASS | The `Windows tests` push workflow on `main` at `5c5561b45ad24553ac1343d77ecfa955a5c4375c` concluded `success`. Python 3.10.11 and 3.14.3 each passed all eleven verification steps. [Run 46175176098](https://github.com/MrWizard94-Compile/WPAI-Shared-Execution-Framework/actions/runs/46175176098) |
| A21 | EXTERNAL CHECK | The final closeout push requires independent exact-SHA Windows verification. |
| A22 | PASS | Initial inventory was `main` only with zero pull requests. Final inventory is checked with closeout. |
| A23 | PASS | Codex, Antigravity and Grok remain NO-GO with zero authorization. |
