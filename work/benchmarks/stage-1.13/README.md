# Stage 1.13 static evidence reproduction

Run from the repository root with Python 3.10.11 or 3.14.3. These commands use the standard library and local evidence.

```powershell
python -B -W error work/benchmarks/stage-1.13/public_evidence.py
python -B -W error -m unittest discover -s work/benchmarks/stage-1.13/tests -v
```

Use `--write` to regenerate the route matrix and stage manifest, then re-run verification. The frozen ledger binds exact artifact identity and reviewed conclusions. The verifier checks the archived control search event independently of the generated matrix and compares every historical file to its frozen digest.

For independent byte measurement, download the official Windows executable into a disposable research directory for static reading only and pass its path with `--binary`. The inspector checks the complete SHA-256 and length before interpreting any PE data. It reads the executable as bytes, verifies the full label, extracts section and directory metadata and compares bounded ASCII and UTF-16LE markers. It never loads or runs the artifact. A missing selected name supplies no evidence about dynamic resolution or another executable. [Official Windows artifact](https://x.ai/cli/grok-1.0.92-windows-x86_64.exe)

The optional `--mirror-archive` flag accepts the frozen public mirror ZIP. It verifies the archive digest, raw `SOURCE_REV` and cited source file bytes. This reproduces context from an unmatched source tree. No exact pinned auth implementation is asserted. The executable and archives are excluded from publication. [Frozen mirror archive](https://codeload.github.com/xai-org/grok-build/zip/2bdd1d6a6369de0e8c68132ea4539e9abd9e14a8) · [Machine-readable evidence](../../../outputs/stage-1.13/source-ledger.json)

Every route has eleven proof gates. `PARTIAL` indicates limited evidence, `UNKNOWN` an unresolved gate and `DISPROVEN` an incompatible or contradicted requirement. Route conditions describe the mechanism and do not certify runtime nonaccess. All gates must be `PROVEN` for eligibility, and this package authorizes zero activity.
