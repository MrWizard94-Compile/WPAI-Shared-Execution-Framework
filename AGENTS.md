# WPAI Shared Execution Framework

This project contains the Windows-local MCP probe, the Stage 2.0 reusable execution core, and the composed read-only W1 repository-health workflow (`repo_health_v1`). Read `README.md`, `docs/ROADMAP.md`, `work/wpai-exec/README.md`, `docs/stage-2.0-architecture.md`, and the applicable stage handoff for commands, scope, and acceptance evidence.

Use the `wpai-constitution` skill. The [canonical Constitution](https://github.com/MrWizard94-Compile/Agents-Constitution) supplies the binding source from its verified accepted `main` at invocation start. Initial Stage 1 publication used v6.24.0 at `0adf5ecee5f7f96ce3749944dc097a003731a6e9`; Stage 2.0 verified v6.25.0 at `8c5c2f48f0344f5e2dbbde265624704e4f891cc4`. Always resolve and freeze the current accepted `main` at invocation start, and follow the frozen skill, always-load set, applicability matrix, and SOP. Proposals in this repository do not alter the canonical source.

Preserve the original Stage 0B server and launcher bytes and Stage 1.2–1.15 historical artifacts when reproducing recorded tests. The W1 workflow is local and read-only. Tool callers cannot choose arbitrary repositories, paths, executables, or commands. Treat approved test evidence as historical, and keep account profiles, credentials, and unrelated machine state outside the repository.
