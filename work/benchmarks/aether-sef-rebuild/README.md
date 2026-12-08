# Aether SEF Rebuild Qualification Bridge

This benchmark suite validates live differential parity between the Python baseline in [work/wpai-exec](../../wpai-exec/README.md) and the pure-Aether `.aeth` SEF rebuild in `MrWizard94-Compile/Aether` pinned to commit `4a86c735f8c1ff42c31c3cff399dd5e239cd7961`.

## Coverage

- All 12 run states, 9 step states, and 25 forbidden executable escape keys match identically across Python SEF and `sef-core.aeth`.
- Stage-2 read-only capability refusals match `execution_policy.py` and reject mutation prefixes and unqualified Class C trust classes fail-closed.
- `wpai.declarative_plan.v1` topological ordering and cycle rejection (`ERR:CYCLE:`) execute inside `sef-engine.aeth`.
- Phase 3 capabilities (`wpai.write_envelope.v1`, `wpai.checkpoint.v1`, and fuel/work-capped `Class C Verified Aether Guest`) execute and enforce invariants inside `.aeth` bytecode without Rust, including `content_len=<N>` host framing, concurrent `.wpai.lock` rejection, and full-state checkpoint digest binding.
