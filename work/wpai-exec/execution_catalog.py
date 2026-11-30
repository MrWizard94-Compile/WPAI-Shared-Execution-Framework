"""Stage 2.1 versioned workflow catalog and provider-neutral CLI/MCP invocation facade."""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
import json
from typing import Any, Callable

from declarative_plans import (
    DECLARATIVE_PLAN_SCHEMA_ID,
    DeclarativePlanError,
    execute_declarative_plan,
    validate_declarative_plan,
)
from execution_contracts import (
    ContractValidationError,
    SerializationBounds,
    serialize_bounded_json,
)
from execution_core import ExecutionHost, WorkflowRunResult
from execution_policy import PolicyProfile, PolicyViolationError


DECLARATIVE_PLAN_TOOL_NAME = "sef_submit_plan_v1"
CATALOG_BOUNDS = SerializationBounds(
    max_bytes=128 * 1024,
    max_depth=20,
    max_collection_items=256,
    max_string_length=65536,
    max_key_length=128,
)


@dataclass(frozen=True)
class WorkflowCatalogEntry:
    """Public, versioned, read-only catalog contract for an approved SEF workflow."""

    public_name: str
    workflow_id: str
    version: str
    contract_id: str
    description: str
    annotations: dict[str, Any]
    mcp_output_schema: dict[str, Any]
    limitations: tuple[str, ...]
    mcp_input_schema: dict[str, Any] | None = None
    result_projector: Callable[[WorkflowRunResult, dict[str, Any]], dict[str, Any]] | None = None

    def to_mcp_tool_spec(self, input_schema: dict[str, Any]) -> dict[str, Any]:
        effective_in = self.mcp_input_schema if self.mcp_input_schema is not None else input_schema
        return {
            "name": self.public_name,
            "description": self.description,
            "annotations": deepcopy(self.annotations),
            "inputSchema": deepcopy(effective_in),
            "outputSchema": deepcopy(self.mcp_output_schema),
        }


DECLARATIVE_PLAN_MCP_TOOL_SPEC: dict[str, Any] = {
    "name": DECLARATIVE_PLAN_TOOL_NAME,
    "description": (
        "Validate or execute a bounded JSON data-only declarative workflow plan (wpai.declarative_plan.v1) "
        "composed strictly from approved built-in SEF operations within caller policy and host ceilings. "
        "No scripts, expressions, shell commands, or arbitrary targets are accepted."
    ),
    "annotations": {"readOnlyHint": True, "destructiveHint": False, "openWorldHint": True},
    "inputSchema": {
        "type": "object",
        "additionalProperties": False,
        "required": ["mode", "plan"],
        "properties": {
            "mode": {"type": "string", "enum": ["validate", "execute"]},
            "plan": {"type": "object"},
            "inputs": {"type": "object"},
            "include_receipt": {"type": "boolean"},
        },
    },
    "outputSchema": {
        "type": "object",
        "required": ["contract", "status"],
        "properties": {
            "contract": {"type": "string", "const": DECLARATIVE_PLAN_SCHEMA_ID},
            "status": {"type": "string"},
            "plan_digest": {"type": "string"},
            "result": {"type": "object"},
            "receipt": {"type": "object"},
        },
    },
}


def default_workflow_result_projector(
    run_result: WorkflowRunResult,
    *,
    contract_id: str,
    include_receipt: bool = False,
) -> dict[str, Any]:
    """Project any domain-neutral WorkflowRunResult into a stable, bounded public envelope."""
    state = run_result.state
    if state in ("SUCCEEDED", "PARTIAL") and run_result.output is not None:
        payload = deepcopy(run_result.output)
        payload.setdefault("contract", contract_id)
        payload["run_state"] = state
        payload["plan_digest"] = run_result.plan_digest
        if include_receipt:
            payload["receipt"] = run_result.to_execution_receipt()
        return payload

    if state == "REFUSED":
        refusal_code = run_result.refusal_code or "refused"
        if refusal_code in (
            "denied_target",
            "unauthorized_workflow",
            "unauthorized_operation",
            "missing_capability",
            "denied_data_class",
            "denied_trust_class",
            "declarative_plans_denied",
            "write_authority_prohibited",
            "untrusted_code_not_qualified",
        ):
            pub_status = "DENIED"
        elif refusal_code == "invalid_arguments":
            pub_status = "INVALID_ARGUMENTS"
        else:
            pub_status = "REFUSED"
        out: dict[str, Any] = {
            "contract": contract_id,
            "status": pub_status,
            "run_state": "REFUSED",
            "reason": refusal_code,
            "message": run_result.refusal_message or "Request refused by execution preflight",
        }
        if include_receipt:
            out["receipt"] = run_result.to_execution_receipt()
        return out

    if state == "INCOMPLETE":
        # Never mask INCOMPLETE cleanup or unresponsive worker state as clean cancellation!
        out = {
            "contract": contract_id,
            "status": "INCOMPLETE",
            "run_state": "INCOMPLETE",
            "reason": "unverified_termination_or_cleanup",
        }
        if include_receipt:
            out["receipt"] = run_result.to_execution_receipt()
        return out

    if state == "CANCELLED":
        out = {
            "contract": contract_id,
            "status": "CANCELLED",
            "run_state": "CANCELLED",
            "reason": run_result.cancel_reason or "caller_cancelled",
        }
        if include_receipt:
            out["receipt"] = run_result.to_execution_receipt()
        return out

    out = {
        "contract": contract_id,
        "status": "UNAVAILABLE",
        "run_state": state,
        "reason": "workflow_execution_failed",
    }
    if include_receipt:
        out["receipt"] = run_result.to_execution_receipt()
    return out


class WorkflowCatalog:
    """Read-only, policy-filtered capability catalog and shared invocation facade for CLI and MCP."""

    def __init__(self, host: ExecutionHost, entries: tuple[WorkflowCatalogEntry, ...] = ()):
        self.host = host
        self._by_public_name: dict[str, WorkflowCatalogEntry] = {}
        self._by_workflow_id: dict[str, WorkflowCatalogEntry] = {}
        for entry in entries:
            self.register(entry)

    def register(self, entry: WorkflowCatalogEntry) -> None:
        if entry.public_name in self._by_public_name:
            raise ValueError(f"Duplicate catalog public_name: {entry.public_name!r}")
        if entry.workflow_id in self._by_workflow_id:
            raise ValueError(f"Duplicate catalog workflow_id: {entry.workflow_id!r}")
        compiled = self.host.get_compiled_workflow(entry.workflow_id)
        if compiled is None or compiled.workflow.version != entry.version:
            raise ValueError(f"Catalog entry {entry.public_name!r} does not match registered workflow {entry.workflow_id}@{entry.version}")
        self._by_public_name[entry.public_name] = entry
        self._by_workflow_id[entry.workflow_id] = entry

    def resolve_entry(self, name_or_workflow_id: str) -> WorkflowCatalogEntry | None:
        if name_or_workflow_id in self._by_public_name:
            return self._by_public_name[name_or_workflow_id]
        return self._by_workflow_id.get(name_or_workflow_id)

    def list_workflows(self, *, policy: str | PolicyProfile | None = None) -> list[dict[str, Any]]:
        """Return deterministic, bounded workflow metadata visible to `policy` without executing handlers."""
        resolved_policy = self.host.policy_engine.resolve_profile(policy)
        items: list[dict[str, Any]] = []
        for public_name in sorted(self._by_public_name):
            entry = self._by_public_name[public_name]
            compiled = self.host.get_compiled_workflow(entry.workflow_id)
            if compiled is None:
                continue
            if not self.host.policy_engine.can_discover_workflow(
                compiled,
                public_name=entry.public_name,
                policy=resolved_policy,
                host_ceilings=self.host.ceilings,
                backend_registry=self.host.backend_registry,
            ):
                continue
            scope = self.host.policy_engine.compute_scope(compiled.descriptors, backend_registry=self.host.backend_registry)
            items.append({
                "public_name": entry.public_name,
                "workflow_id": entry.workflow_id,
                "version": entry.version,
                "contract_id": entry.contract_id,
                "plan_digest": compiled.plan_digest,
                "description": entry.description,
                "access_classes": sorted(scope.access_classes),
                "required_capabilities": sorted(scope.capabilities),
                "allowed_targets": list(compiled.workflow.allowed_targets),
                "data_classes": sorted(scope.data_classes),
                "trust_classes": sorted(scope.trust_classes),
                "step_count": len(compiled.topological_order),
                "limitations": list(entry.limitations),
            })
        serialize_bounded_json(items, CATALOG_BOUNDS)
        return items

    def list_operations(self, *, policy: str | PolicyProfile | None = None) -> list[dict[str, Any]]:
        """Return deterministic operation metadata authorized for declarative composition under `policy`."""
        resolved_policy = self.host.policy_engine.resolve_profile(policy)
        if not resolved_policy.allow_declarative_plans:
            return []
        ops: list[dict[str, Any]] = []
        for meta in self.host.registry.catalog():
            op_id = meta["operation_id"]
            if not resolved_policy.allows_operation(op_id):
                continue
            if not set(meta["capabilities"]).issubset(resolved_policy.allowed_capabilities):
                continue
            if meta["target_scope"] not in (resolved_policy.allowed_targets | {"internal"}):
                continue
            if meta["data_class"] not in resolved_policy.allowed_data_classes:
                continue
            if meta["resources"]["trust_class"] not in resolved_policy.allowed_trust_classes:
                continue
            ops.append(meta)
        serialize_bounded_json(ops, CATALOG_BOUNDS)
        return ops

    def inspect_capability(
        self,
        name_or_workflow_id: str,
        *,
        policy: str | PolicyProfile | None = None,
    ) -> dict[str, Any]:
        """Return full contract, schema, capability, control-honesty, and limitation details for an authorized workflow."""
        resolved_policy = self.host.policy_engine.resolve_profile(policy)
        entry = self.resolve_entry(name_or_workflow_id)
        if entry is None:
            raise PolicyViolationError("unknown_workflow", f"Unknown capability or workflow: {name_or_workflow_id!r}")
        compiled = self.host.get_compiled_workflow(entry.workflow_id)
        assert compiled is not None
        if not self.host.policy_engine.can_discover_workflow(
            compiled,
            public_name=entry.public_name,
            policy=resolved_policy,
            host_ceilings=self.host.ceilings,
            backend_registry=self.host.backend_registry,
        ):
            raise PolicyViolationError(
                "unauthorized_workflow",
                f"Policy profile {resolved_policy.profile_id!r} cannot inspect {entry.public_name!r}",
            )
        scope = self.host.policy_engine.compute_scope(compiled.descriptors, backend_registry=self.host.backend_registry)
        wf = compiled.workflow
        detail = {
            "public_name": entry.public_name,
            "workflow_id": entry.workflow_id,
            "version": entry.version,
            "contract_id": entry.contract_id,
            "plan_digest": compiled.plan_digest,
            "description": entry.description,
            "input_schema": deepcopy(wf.input_schema),
            "output_schema": deepcopy(entry.mcp_output_schema),
            "topological_order": list(compiled.topological_order),
            "required_capabilities": sorted(scope.capabilities),
            "allowed_targets": list(wf.allowed_targets),
            "data_classes": sorted(scope.data_classes),
            "trust_classes": sorted(scope.trust_classes),
            "control_classifications": {k: dict(v) for k, v in scope.control_summary.items()},
            "budget": {
                "deadline_seconds": wf.budget.deadline_seconds,
                "command_deadline_seconds": wf.budget.command_deadline_seconds,
                "cleanup_grace_seconds": wf.budget.cleanup_grace_seconds,
                "max_active_steps": wf.budget.max_active_steps,
                "max_subprocesses": wf.budget.max_subprocesses,
                "max_capture_bytes": wf.budget.max_capture_bytes,
                "max_result_bytes": wf.budget.max_result_bytes,
            },
            "host_ceilings": self.host.ceilings.public_metadata(),
            "limitations": list(entry.limitations),
        }
        serialize_bounded_json(detail, CATALOG_BOUNDS)
        return detail

    def mcp_tools_list(self, *, policy: str | PolicyProfile | None = None) -> list[dict[str, Any]]:
        """Return deterministic MCP `tools/list` specs filtered strictly by caller policy."""
        resolved_policy = self.host.policy_engine.resolve_profile(policy)
        specs: list[dict[str, Any]] = []
        for public_name in sorted(self._by_public_name):
            entry = self._by_public_name[public_name]
            compiled = self.host.get_compiled_workflow(entry.workflow_id)
            if compiled is None:
                continue
            if self.host.policy_engine.can_discover_workflow(
                compiled,
                public_name=entry.public_name,
                policy=resolved_policy,
                host_ceilings=self.host.ceilings,
                backend_registry=self.host.backend_registry,
            ):
                specs.append(entry.to_mcp_tool_spec(compiled.workflow.input_schema))
        if resolved_policy.allow_declarative_plans and resolved_policy.allows_public_tool(DECLARATIVE_PLAN_TOOL_NAME):
            specs.append(deepcopy(DECLARATIVE_PLAN_MCP_TOOL_SPEC))
        return specs

    def invoke_public(
        self,
        name_or_workflow_id: str,
        arguments: Any,
        *,
        version: str | None = None,
        policy: str | PolicyProfile | None = None,
        cancellation: Any = None,
        caller_context: dict[str, Any] | None = None,
        include_receipt: bool = False,
        clock: Any = None,
        wall_clock: Any = None,
        process_factory: Any = None,
    ) -> tuple[dict[str, Any], str]:
        """Shared provider-neutral invocation path used identically by CLI and MCP stdio."""
        resolved_policy = self.host.policy_engine.resolve_profile(policy)

        if name_or_workflow_id == DECLARATIVE_PLAN_TOOL_NAME:
            return self._invoke_declarative_plan_tool(
                arguments,
                policy=resolved_policy,
                cancellation=cancellation,
                caller_context=caller_context,
                clock=clock,
                wall_clock=wall_clock,
                process_factory=process_factory,
            )

        entry = self.resolve_entry(name_or_workflow_id)
        if entry is None:
            payload = {
                "contract": "wpai.execution.error.v1",
                "status": "REFUSED",
                "run_state": "REFUSED",
                "reason": "unknown_workflow",
                "message": f"Unknown tool or workflow: {name_or_workflow_id!r}",
            }
            return payload, json.dumps(payload, ensure_ascii=True, separators=(",", ":"), allow_nan=False)

        if not resolved_policy.allows_public_tool(entry.public_name):
            payload = {
                "contract": entry.contract_id,
                "status": "DENIED",
                "run_state": "REFUSED",
                "reason": "unauthorized_workflow",
                "message": f"Policy {resolved_policy.profile_id!r} denies {entry.public_name!r}",
            }
            return payload, json.dumps(payload, ensure_ascii=True, separators=(",", ":"), allow_nan=False)

        effective_version = entry.version if version is None else version
        run_res = self.host.execute_workflow(
            entry.workflow_id,
            effective_version,
            arguments,
            cancellation=cancellation,
            caller_context=caller_context or {"adapter": "shared_catalog"},
            policy=resolved_policy,
            clock=clock,
            wall_clock=wall_clock,
            process_factory=process_factory,
        )

        if entry.result_projector is not None and not include_receipt:
            payload = entry.result_projector(run_res, arguments if isinstance(arguments, dict) else {})
        else:
            if entry.result_projector is not None:
                payload = entry.result_projector(run_res, arguments if isinstance(arguments, dict) else {})
                payload["receipt"] = run_res.to_execution_receipt()
            else:
                payload = default_workflow_result_projector(
                    run_res,
                    contract_id=entry.contract_id,
                    include_receipt=include_receipt,
                )

        max_bytes = min(resolved_policy.max_result_bytes, self.host.ceilings.max_result_bytes)
        raw = serialize_bounded_json(payload, SerializationBounds(max_bytes=max_bytes))
        return payload, raw

    def _invoke_declarative_plan_tool(
        self,
        arguments: Any,
        *,
        policy: PolicyProfile,
        cancellation: Any,
        caller_context: dict[str, Any] | None,
        clock: Any,
        wall_clock: Any,
        process_factory: Any,
    ) -> tuple[dict[str, Any], str]:
        if not policy.allow_declarative_plans or not policy.allows_public_tool(DECLARATIVE_PLAN_TOOL_NAME):
            payload = {
                "contract": DECLARATIVE_PLAN_SCHEMA_ID,
                "status": "DENIED",
                "reason": "declarative_plans_denied",
                "message": f"Policy {policy.profile_id!r} denies declarative plans",
            }
            return payload, json.dumps(payload, ensure_ascii=True, separators=(",", ":"), allow_nan=False)
        if type(arguments) is not dict or "mode" not in arguments or "plan" not in arguments:
            payload = {
                "contract": DECLARATIVE_PLAN_SCHEMA_ID,
                "status": "INVALID_ARGUMENTS",
                "reason": "invalid_arguments",
                "message": "Expected object with 'mode' and 'plan'",
            }
            return payload, json.dumps(payload, ensure_ascii=True, separators=(",", ":"), allow_nan=False)
        unknown = set(arguments) - {"mode", "plan", "inputs", "include_receipt"}
        if unknown or arguments["mode"] not in ("validate", "execute"):
            payload = {
                "contract": DECLARATIVE_PLAN_SCHEMA_ID,
                "status": "INVALID_ARGUMENTS",
                "reason": "invalid_arguments",
                "message": "Invalid mode or unexpected argument keys",
            }
            return payload, json.dumps(payload, ensure_ascii=True, separators=(",", ":"), allow_nan=False)

        mode = arguments["mode"]
        raw_plan = arguments["plan"]
        include_receipt = bool(arguments.get("include_receipt", False))
        try:
            validated = validate_declarative_plan(raw_plan, host=self.host, policy=policy)
        except DeclarativePlanError as exc:
            status = "DENIED" if exc.code in (
                "denied_target",
                "missing_capability",
                "unauthorized_operation",
                "denied_data_class",
                "denied_trust_class",
                "declarative_plans_denied",
                "write_authority_prohibited",
                "untrusted_code_not_qualified",
            ) else "REFUSED"
            payload = {
                "contract": DECLARATIVE_PLAN_SCHEMA_ID,
                "status": status,
                "reason": exc.code,
                "message": exc.message,
            }
            return payload, json.dumps(payload, ensure_ascii=True, separators=(",", ":"), allow_nan=False)

        if mode == "validate":
            summary = validated.public_summary()
            payload = {
                "contract": DECLARATIVE_PLAN_SCHEMA_ID,
                "status": "OK",
                "plan_digest": validated.plan_digest,
                "result": summary,
            }
            raw = serialize_bounded_json(payload, SerializationBounds(max_bytes=policy.max_result_bytes))
            return payload, raw

        plan_inputs = arguments.get("inputs", {})
        run_res = execute_declarative_plan(
            validated,
            plan_inputs,
            host=self.host,
            policy=policy,
            cancellation=cancellation,
            caller_context=caller_context or {"adapter": "declarative_plan_tool"},
            clock=clock,
            wall_clock=wall_clock,
            process_factory=process_factory,
        )
        projected = default_workflow_result_projector(
            run_res,
            contract_id=DECLARATIVE_PLAN_SCHEMA_ID,
            include_receipt=include_receipt,
        )
        status_out = "OK" if run_res.state in ("SUCCEEDED", "PARTIAL") else projected.get("status", run_res.state)
        payload = {
            "contract": DECLARATIVE_PLAN_SCHEMA_ID,
            "status": status_out,
            "plan_digest": validated.plan_digest,
            "result": projected,
        }
        if include_receipt:
            payload["receipt"] = run_res.to_execution_receipt()
        raw = serialize_bounded_json(payload, SerializationBounds(max_bytes=policy.max_result_bytes))
        return payload, raw
