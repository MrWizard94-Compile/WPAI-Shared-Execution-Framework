# Stage 1.14 offline reproduction

From the repository root, use either workflow Python version, 3.10.11 or 3.14.3.

```powershell
python -B -W error -m unittest discover -s work/benchmarks/stage-1.14/tests -v
python -B -W error work/benchmarks/stage-1.14/public_evidence.py
```

The verifier reads the repository's protected baseline evidence, checks the provider identities, validates source classifications and exact locators, and reconstructs both JSON matrices and the manifest. It also validates the union of the prior historical inventory and the published Stage 1.13 manifest. The reviewed source ledger is a pinned input. Its provenance is checked against the original provider ledgers and route records. The handoff, architecture, benchmark files and historical inventory are protected by the Stage 1.14 manifest.

To regenerate the two matrices and manifest after an intended editorial update in the Stage 1.14 scope, run the following from the same repository root.

```powershell
python -B -W error work/benchmarks/stage-1.14/public_evidence.py --write
```

The command reads committed-format project evidence and writes only those three generated Stage 1.14 artifacts. The default verification command writes nothing. The benchmark needs Python's standard library and the repository files. Its execution requires zero provider processes, sessions, subscriptions, API calls, or account and configuration changes. The accepted observations retain their original assurance and limitations.
