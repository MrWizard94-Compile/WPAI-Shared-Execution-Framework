# Stage 1.15 offline verification

This benchmark covers the single archived Antigravity CLI 1.5.18 candidate `acp_cached_cli`. The project tests and CI use committed evidence and Python's standard library.

From the repository root, run either Python 3.10.11 or 3.14.3 with warnings as errors.

```powershell
python -B -W error -m unittest discover -s work/benchmarks/stage-1.15/tests -v
python -B -W error work/benchmarks/stage-1.15/public_evidence.py
```

After an authorized edit to a Stage 1.15 document, regenerate its matrix and manifest with `python -B -W error work/benchmarks/stage-1.15/public_evidence.py --write`. The default mode validates both generated files without writing. The reviewed ledger is a pinned input. The validator checks source locators, hashes, classifications, the archived caveats, zero authorization and all 270 historical files.

## Optional exact artifact reproduction

Use the public 1.5.18 Windows x64 ZIP in a disposable research directory outside the project. The inspector checks the ZIP size and SHA-256, sole member identity and size, and member SHA-512 before parsing PE or Go data. It reads the member into memory.

```powershell
python -B -W error work/benchmarks/stage-1.15/inspect_binary.py <path-to-verified-release-zip>
python -B -W error work/benchmarks/stage-1.15/public_evidence.py --archive <path-to-verified-release-zip>
```

The second command compares deterministic measurements with the reviewed ledger. The data includes PE import entries and offsets, bounded strings in both encodings, Go function coordinates and verified relative call bytes. Byte-pattern candidates have a separate field. Offline DUMPBIN 14.51.36260.0 independently confirmed named-function instruction ranges and four selected RIP-relative instructions during the investigation. The ledger stores the decoded instruction sites and start addresses. Rechecks can use `/DISASM:BYTES` and `/RANGE` on an inert copy of the verified member in the disposable research directory. No artifact download is part of CI. All provider activity and authorization counters stay zero.
