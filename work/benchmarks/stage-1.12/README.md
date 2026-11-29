# Stage 1.12 static evidence reproduction

Run from the repository root with Python 3.10.11 or 3.14.3. The verifier is offline by default and uses the Python standard library. Nothing launches a provider.

```powershell
python -B -W error work/benchmarks/stage-1.12/public_evidence.py
python -B -W error -m unittest discover -s work/benchmarks/stage-1.12/tests -v
```

Use `--write` to regenerate the route matrix and publication manifest, then rerun verification. The reviewed ledger is a deterministic input. Source record classes include exact static binary, pinned release records, another release's documentation, current-only documentation, historical repository evidence, inference and unknown. There is no independently matched CLI implementation source for this release in the ledger.

To repeat the independent static measurement, save the official ZIP and pinned changelog in a disposable directory. Pass `--archive <ZIP path>` and `--changelog <Markdown path>` to the verifier. It checks both archive and member digests before interpreting the PE, reads the member in memory, and compares byte offsets and counts in `.rdata` and the normal named import observation. It does not interpret delay or runtime dynamic imports, disassemble credential flows or access any installation. The archive and binary are excluded from the published evidence. [Official Windows ZIP](https://github.com/google-antigravity/antigravity-cli/releases/download/1.5.18/agy_cli_windows_x64.zip) · [Pinned raw changelog](https://raw.githubusercontent.com/google-antigravity/antigravity-cli/81cbba094c9c075ec930a5e6ee2cd6c958d2f952/CHANGELOG.md)

Each route has ten proof gates. `PROVEN` requires sufficient evidence for the isolation objective. `PARTIAL` describes bounded evidence, `UNKNOWN` retains an unresolved claim and `DISPROVEN` identifies an incompatible mechanism or proven absence of the required property. Route conditions separately describe what each mechanism requires. A condition marked `NOT_REQUIRED_BY_MECHANISM` does not attest runtime nonaccess. A nonzero counter, a changed historical file, unsupported proof promotion, or an unauthorized GO fails validation.
