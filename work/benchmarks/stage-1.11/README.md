# Stage 1.11 static evidence reproduction

Run from the repository root with Python 3.10.11 or 3.14.3. CI uses each interpreter with warnings treated as errors.

```powershell
python -B -W error work/benchmarks/stage-1.11/public_evidence.py
python -B -W error -m unittest discover -s work/benchmarks/stage-1.11/tests -v
```

The verifier checks versioned ledger provenance, the reviewed claim text and limits, every candidate and its proof gates, zero authorization and activity, historical bytes and deterministic publication hashes. It uses only the Python standard library and local repository files. The mutation tests cover misleading source attribution, unsafe proof promotion, false eligibility, missing approval and historical changes.

To recreate the route matrix and manifest, run the verifier with `--write`. Then run the checks above. The source ledger is a reviewed input. Its exact digest anchors the claims and their limits. The historical inventory is anchored to the accepted baseline and is checked before generation.

For an independent source-byte audit, extract the official public ZIP at commit `6ff1e1ca3b30fc8b914720681fcf5fe62e95f856` and pass its top-level extracted directory to the verifier with `--source-root`. The downloaded ZIP SHA-256 was `465226897b0327c7670faed3cdf92dd960718e8880ad18aeec51f455fb16dcb2`. Locators carry the release commit, file hash, line count and range. The optional audit reads those files without building or running the provider. Rolling official documentation is documented in the ledger by URL, section and access date. [Pinned ZIP](https://codeload.github.com/openai/codex/zip/6ff1e1ca3b30fc8b914720681fcf5fe62e95f856) · [Source ledger](../../../outputs/stage-1.11/source-ledger.json)
