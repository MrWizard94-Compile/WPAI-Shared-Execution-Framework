# Stage 1.9 Windows reproduction

Run from the repository root on Windows 11 or Windows Server 2025 using Python 3.10.11 or 3.14.3. The test needs a writable disposable NTFS temporary directory, nested Windows Job Objects, token integrity labels and anonymous pipes. It runs the frozen synthetic fixture and needs no provider setup.

```powershell
python -B -W error -m unittest discover -s work/benchmarks/stage-1.9/tests -v
python -B -W error work/benchmarks/stage-1.9/public_evidence.py
```

The tests run the accepted normal control, four new process trees for witness termination and another tree with the final fixture job observation withheld. The evidence verifier repeats those cases, checks the historical inventory and compares the stable results and publication hashes.

Use `--write` with the verifier to regenerate the deterministic evidence and manifest while keeping the archived Windows measurements. Use `--capture` to replace the measurements with a fresh Windows run. Scheduling, exit races and journal fingerprints can vary across runs.

[Architecture](../../../outputs/stage-1.9/architecture.md) · [Handoff](../../../outputs/stage-1.9/handoff.md)
