# Offline Aether rename pilot

This opt-in benchmark runs the same frozen, read-only Aether CLI request
directly and through one operation in a **private SEF host**. It does not
add Aether to the production CLI/MCP catalog. The only workflow argument
is the scenario: fresh plan, stale digest, or name collision. The
operation has one sealed target, a fixed argument array, one launch
reservation, bounded output, and an OS Job Object with verified cleanup.
The Aether program remains responsible for semantic planning.

The machine operator supplies a trusted Windows CLI built from Aether
revision `08c90f0c7e95cba0191159792bec024df262aa0e` and its independently
recorded SHA-256. A hash alone is not provenance. The three fixed
fixture files must match the bytes at that source pin; the host copies
only those files into a temporary directory. It rejects unknown inputs
before launch, checks the original and scratch fixture after execution,
and never invokes an Aether apply, Git, network or model capability.
SEF does not claim that a Job Object enforces filesystem or network ACLs.
Production registries, settings, provider qualification and live research
authorization are unchanged.

```powershell
python -B -W error work/benchmarks/aether-rename-pilot/pilot.py --aether-root <approved-pinned-checkout> --aether-cli <trusted-built-aether.exe> --cli-sha256 <verified-binary-sha256>
```

The independent oracle verifies exact declaration and reference byte
spans, before/after source digests, and both known compiled-artifact
digests. The matched comparison records invocation counts, CLI output
bytes, the SEF result-and-receipt envelope bytes, and elapsed time in a
two-order, three-scenario local run. Calls are one versus one by design.
No live providers or model tokens are observed; these are routing and
correctness measurements, not savings or agent effectiveness claims.

The hosted tests cover policy refusal, pinned-input rejection, and the
oracle contract without obtaining or executing an external Aether
binary. Real direct/SEF process qualification is a separate operator-run
Windows check.
