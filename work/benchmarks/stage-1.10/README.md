# Stage 1.10 Windows reproduction

Run these commands from the repository root on Windows 11 or Windows Server 2025 with Python 3.10.11 or 3.14.3 and a disposable NTFS temporary directory.

```powershell
python -B -W error -m unittest discover -s work/benchmarks/stage-1.10/tests -v
python -B -W error work/benchmarks/stage-1.10/public_evidence.py
```

The tests replay the frozen normal control, all four driver failures and the separate withheld-observation and missing-journal cases. The evidence verifier repeats those runs, checks the historical inventory and verifies the Stage 1.10 publication hashes.

Use `--write` to regenerate the evidence and manifest with the archived measurements. Use `--capture` to replace the Stage 1.10 reference sample with an actual Windows replay. The sample identifies its Python version. Scheduling, process exit races and file fingerprints may vary between runs.

[Architecture](../../../outputs/stage-1.10/architecture.md) · [Handoff](../../../outputs/stage-1.10/handoff.md)
