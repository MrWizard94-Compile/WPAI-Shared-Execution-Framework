# Stage 1.9 driver-owned fallback recovery

The driver independently observed witness exit 94 in all four checkpoint cases. It then terminated the guard and verified all three owned Windows jobs empty within eight seconds. The witness journals stayed byte-identical and incomplete. Each driver-owned fallback journal validated as unavailable with a separate settled or unsettled recovery result. [Evidence](evidence.json) · [Architecture](architecture.md)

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
| A21 | PASS | The Stage 1.9 closeout push to `main` at `d3858dc4fe08a888379efd7b3027e7b92918a1d8` concluded `success`. Both Python 3.10.11 and 3.14.3 passed every verification step. [Run 46175509171](https://github.com/MrWizard94-Compile/WPAI-Shared-Execution-Framework/actions/runs/46175509171) |
| A22 | PASS | Initial inventory was `main` only with zero pull requests. Final inventory is checked with closeout. |
| A23 | PASS | Codex, Antigravity and Grok remain NO-GO with zero authorization. |

## Stage 1.9.1 pre-journal failure correction

A real Windows startup exit reproduced a false preservation claim in the accepted driver and validator. The journal was missing and both snapshots were null, but `same_file` and `witness_journal_preserved` were true. The corrected fallback requires proof of file identity, byte length, SHA-256 and denied write and delete access before claiming preservation.

In the new `pre_journal_loss` case, the witness adapter exits with code 95 before invoking the independent witness. The driver observes the retained process signal and exit without a witness termination request or acknowledgment. The controller remains alive and suspended until guard termination, then exits 126. Subject, fixture and guard settle with zero active processes, empty membership lists and totals of 0, 0 and 1.

The fallback outcome and fixture EOF remain unavailable. With no witness journal, both attachment snapshots are null, the attachment is `missing`, and `same_file`, `mutation_denied` and `witness_journal_preserved` are all false. Existing incomplete journals keep their byte fingerprints, and malformed present bytes remain distinct from absence.

The verifier checks the four accepted checkpoint results, their measurements, and the withheld fixture result against the original public evidence hash. The withheld case stays unsettled. The historical inventory still covers the same 137 byte-identical files. This test covers a synthetic startup exit before journal creation. System failure and native-provider activity remain outside its scope. [Evidence](evidence.json) · [Manifest](manifest.sha256)

The correction's `Windows tests` push to `main` at `b66f78153d1bbecf53c54e9930661335f878719d` concluded `success`. Python 3.10.11 and 3.14.3 each passed all eleven verification steps. The separate closeout push requires its own exact-SHA verification. [Run 46177616525](https://github.com/MrWizard94-Compile/WPAI-Shared-Execution-Framework/actions/runs/46177616525)
