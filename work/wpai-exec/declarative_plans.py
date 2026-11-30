"""Stage 2.4 data-only declarative workflow plan parser, validator, and immutable admission helper."""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
from typing import Any

from execution_backends import BackendRefusalError
from execution_contracts import (
    CAPABILITY_RE,
    ContractValidationError,
    OPERATION_ID_RE,
    SEMVER_RE,
    SerializationBounds,
    TARGET_SCOPE_RE,
    parse_bounded_json,
    validate_json_value,
    validate_schema_definition,
)
from execution_core import (
    AllOf,
    AnyOf,
    CompiledWorkflowPlan,
    DependencySpec,
    ExecutionHost,
    FieldAbsent,
    FieldEquals,
    FieldNotEquals,
    FieldPresent,
    InputBinding,
    LiteralInput,
    STEP_ID_RE,
    StepCondition,
    StepDispositionRef,
    StepOutputRef,
    WorkflowBudget,
    WorkflowDefinition,
    WorkflowInputRef,
    WorkflowPreflightError,
    WorkflowRunResult,
    WorkflowStep,
    compile_workflow_plan,
)
from execution_policy import (
    ComputedWorkflowScope,
    PolicyProfile,
    PolicyViolationError,
    is_prohibited_capability,
)


DECLARATIVE_PLAN_SCHEMA_ID = "wpai.declarative_plan.v1"
PLAN_PARSE_BOUNDS = SerializationBounds(
    max_bytes=32 * 1024,
    max_depth=14,
    max_collection_items=128,
    max_string_length=16384,
    max_key_length=128,
)
MAX_DECLARATIVE_STEPS = 32

FORBIDDEN_EXECUTABLE_KEYS = frozenset({
    "script",
    "code",
    "python",
    "shell",
    "command",
    "bash",
    "pwsh",
    "powershell",
    "eval",
    "exec",
    "import",
    "import_path",
    "module",
    "callable",
    "handler",
    "executable",
    "cwd",
    "working_directory",
    "env",
    "environment",
    "url",
    "endpoint",
    "path",
    "retry",
    "retries",
})

ALLOWED_ROOT_KEYS = frozenset({
    "schema",
    "plan_id",
    "version",
    "description",
    "input_schema",
    "output_schema",
    "allowed_targets",
    "target_input_field",
    "requested_capabilities",
    "requested_budget",
    "required_hard_controls",
    "steps",
    "output_step_id",
})
REQUIRED_ROOT_KEYS = frozenset({
    "schema",
    "plan_id",
    "version",
    "description",
    "input_schema",
    "output_schema",
    "allowed_targets",
    "requested_capabilities",
    "steps",
    "output_step_id",
})

ALLOWED_STEP_KEYS = frozenset({
    "step_id",
    "operation_id",
    "operation_version",
    "depends_on",
    "inputs",
    "when",
})
REQUIRED_STEP_KEYS = frozenset({
    "step_id",
    "operation_id",
    "operation_version",
    "inputs",
})

ALLOWED_BUDGET_KEYS = frozenset({
    "deadline_seconds",
    "command_deadline_seconds",
    "cleanup_grace_seconds",
    "max_active_steps",
    "max_subprocesses",
    "max_capture_bytes",
    "max_result_bytes",
})


class DeclarativePlanError(ValueError):
    """Raised when an agent-submitted declarative plan violates syntax, safety, or policy rules."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True)
class ValidatedDeclarativePlan:
    """Immutable, preflight-validated declarative plan bound to its canonical SHA-256 digest."""

    compiled_plan: CompiledWorkflowPlan
    computed_scope: ComputedWorkflowScope
    plan_digest: str
    policy_profile_id: str
    required_hard_controls: tuple[str, ...]

    def public_summary(self) -> dict[str, Any]:
        wf = self.compiled_plan.workflow
        return {
            "schema": DECLARATIVE_PLAN_SCHEMA_ID,
            "status": "VALIDATED",
            "plan_id": wf.workflow_id,
            "version": wf.version,
            "plan_digest": self.plan_digest,
            "policy_profile": self.policy_profile_id,
            "topological_order": list(self.compiled_plan.topological_order),
            "step_count": len(self.compiled_plan.topological_order),
            "capabilities": sorted(self.computed_scope.capabilities),
            "targets": sorted(self.computed_scope.targets),
            "data_classes": sorted(self.computed_scope.data_classes),
            "trust_classes": sorted(self.computed_scope.trust_classes),
            "required_hard_controls": list(self.required_hard_controls),
            "budget": {
                "deadline_seconds": wf.budget.deadline_seconds,
                "command_deadline_seconds": wf.budget.command_deadline_seconds,
                "cleanup_grace_seconds": wf.budget.cleanup_grace_seconds,
                "max_active_steps": wf.budget.max_active_steps,
                "max_subprocesses": wf.budget.max_subprocesses,
                "max_capture_bytes": wf.budget.max_capture_bytes,
                "max_result_bytes": wf.budget.max_result_bytes,
            },
        }


def _check_closed_keys(
    mapping: Any,
    *,
    allowed: frozenset[str],
    required: frozenset[str],
    context: str,
) -> dict[str, Any]:
    if type(mapping) is not dict:
        raise DeclarativePlanError("invalid_plan_shape", f"{context} must be a JSON object")
    keys = set(mapping)
    forbidden = keys & FORBIDDEN_EXECUTABLE_KEYS - allowed
    if forbidden:
        raise DeclarativePlanError(
            "forbidden_executable_field",
            f"{context} contains forbidden executable/escape fields: {sorted(forbidden)}",
        )
    unknown = keys - allowed
    if unknown:
        raise DeclarativePlanError("unknown_field", f"{context} contains unknown fields: {sorted(unknown)}")
    missing = required - keys
    if missing:
        raise DeclarativePlanError("missing_required_field", f"{context} missing required fields: {sorted(missing)}")
    return mapping


def _parse_input_binding(raw_binding: Any, *, context: str) -> InputBinding:
    if type(raw_binding) is not dict or "kind" not in raw_binding:
        raise DeclarativePlanError("invalid_input_binding", f"{context}: binding must be an object with 'kind'")
    kind = raw_binding["kind"]
    if kind == "literal":
        _check_closed_keys(raw_binding, allowed=frozenset({"kind", "value"}), required=frozenset({"kind", "value"}), context=context)
        try:
            validate_json_value(raw_binding["value"], PLAN_PARSE_BOUNDS)
        except ContractValidationError as exc:
            raise DeclarativePlanError(exc.code, exc.message) from exc
        return LiteralInput(deepcopy(raw_binding["value"]))
    if kind == "workflow_input":
        _check_closed_keys(raw_binding, allowed=frozenset({"kind", "field"}), required=frozenset({"kind", "field"}), context=context)
        field_name = raw_binding["field"]
        if type(field_name) is not str or not field_name:
            raise DeclarativePlanError("invalid_input_binding", f"{context}: workflow_input 'field' must be non-empty string")
        return WorkflowInputRef(field_name)
    if kind == "step_output":
        _check_closed_keys(
            raw_binding,
            allowed=frozenset({"kind", "step_id", "field", "optional"}),
            required=frozenset({"kind", "step_id"}),
            context=context,
        )
        step_id = raw_binding["step_id"]
        field_name = raw_binding.get("field")
        optional = raw_binding.get("optional", False)
        if type(step_id) is not str or not STEP_ID_RE.fullmatch(step_id):
            raise DeclarativePlanError("invalid_input_binding", f"{context}: invalid step_id {step_id!r}")
        if field_name is not None and (type(field_name) is not str or not field_name):
            raise DeclarativePlanError("invalid_input_binding", f"{context}: invalid field {field_name!r}")
        if type(optional) is not bool:
            raise DeclarativePlanError("invalid_input_binding", f"{context}: 'optional' must be boolean")
        return StepOutputRef(step_id=step_id, field=field_name, optional=optional)
    if kind == "step_disposition":
        _check_closed_keys(raw_binding, allowed=frozenset({"kind", "step_id"}), required=frozenset({"kind", "step_id"}), context=context)
        step_id = raw_binding["step_id"]
        if type(step_id) is not str or not STEP_ID_RE.fullmatch(step_id):
            raise DeclarativePlanError("invalid_input_binding", f"{context}: invalid step_id {step_id!r}")
        return StepDispositionRef(step_id=step_id)
    raise DeclarativePlanError("invalid_input_binding", f"{context}: unsupported binding kind {kind!r}")


def _parse_condition_operand(raw_op: Any, *, context: str) -> StepOutputRef | LiteralInput:
    parsed = _parse_input_binding(raw_op, context=context)
    if isinstance(parsed, (StepOutputRef, LiteralInput)):
        return parsed
    raise DeclarativePlanError("invalid_condition", f"{context}: condition operand must be literal or step_output")


def _parse_step_condition(raw_cond: Any, *, context: str, _depth: int = 0) -> StepCondition:
    if _depth > 6:
        raise DeclarativePlanError("invalid_condition", f"{context}: condition nesting depth exceeded")
    if type(raw_cond) is not dict or "op" not in raw_cond:
        raise DeclarativePlanError("invalid_condition", f"{context}: condition must be an object with 'op'")
    op = raw_cond["op"]
    if op in ("field_present", "field_absent"):
        _check_closed_keys(
            raw_cond,
            allowed=frozenset({"op", "step_id", "field"}),
            required=frozenset({"op", "step_id", "field"}),
            context=context,
        )
        sid = raw_cond["step_id"]
        fld = raw_cond["field"]
        if type(sid) is not str or not STEP_ID_RE.fullmatch(sid) or type(fld) is not str or not fld:
            raise DeclarativePlanError("invalid_condition", f"{context}: invalid step_id or field")
        return FieldPresent(sid, fld) if op == "field_present" else FieldAbsent(sid, fld)
    if op in ("field_equals", "field_not_equals"):
        _check_closed_keys(
            raw_cond,
            allowed=frozenset({"op", "left", "right"}),
            required=frozenset({"op", "left", "right"}),
            context=context,
        )
        left = _parse_condition_operand(raw_cond["left"], context=f"{context}.left")
        right = _parse_condition_operand(raw_cond["right"], context=f"{context}.right")
        return FieldEquals(left, right) if op == "field_equals" else FieldNotEquals(left, right)
    if op in ("all_of", "any_of"):
        _check_closed_keys(
            raw_cond,
            allowed=frozenset({"op", "conditions"}),
            required=frozenset({"op", "conditions"}),
            context=context,
        )
        subs = raw_cond["conditions"]
        if type(subs) is not list or not 1 <= len(subs) <= 16:
            raise DeclarativePlanError("invalid_condition", f"{context}: conditions must be 1..16 items")
        parsed_subs = tuple(
            _parse_step_condition(item, context=f"{context}[{idx}]", _depth=_depth + 1)
            for idx, item in enumerate(subs)
        )
        return AllOf(parsed_subs) if op == "all_of" else AnyOf(parsed_subs)
    raise DeclarativePlanError("invalid_condition", f"{context}: unsupported condition op {op!r}")


def parse_declarative_plan_definition(raw_plan: str | bytes | dict[str, Any]) -> tuple[WorkflowDefinition, tuple[str, ...]]:
    """Parse a bounded JSON data-only plan into a WorkflowDefinition without executing any code."""
    if isinstance(raw_plan, (str, bytes)):
        try:
            doc = parse_bounded_json(raw_plan, PLAN_PARSE_BOUNDS)
        except ContractValidationError as exc:
            raise DeclarativePlanError(exc.code, exc.message) from exc
    elif type(raw_plan) is dict:
        try:
            # Round-trip validate bounds and immutably detach from caller dict.
            validate_json_value(raw_plan, PLAN_PARSE_BOUNDS)
        except ContractValidationError as exc:
            raise DeclarativePlanError(exc.code, exc.message) from exc
        doc = deepcopy(raw_plan)
    else:
        raise DeclarativePlanError("invalid_plan_source", "Declarative plan must be UTF-8 JSON bytes/str or dict")

    _check_closed_keys(doc, allowed=ALLOWED_ROOT_KEYS, required=REQUIRED_ROOT_KEYS, context="plan")
    if doc["schema"] != DECLARATIVE_PLAN_SCHEMA_ID:
        raise DeclarativePlanError("invalid_plan_schema", f"Expected schema {DECLARATIVE_PLAN_SCHEMA_ID!r}")

    plan_id = doc["plan_id"]
    version = doc["version"]
    description = doc["description"]
    if type(plan_id) is not str or len(plan_id) > 128 or not OPERATION_ID_RE.fullmatch(plan_id):
        raise DeclarativePlanError("invalid_plan_id", f"Invalid plan_id: {plan_id!r}")
    if type(version) is not str or not SEMVER_RE.fullmatch(version):
        raise DeclarativePlanError("invalid_plan_version", f"Exact SemVer version required: {version!r}")
    if type(description) is not str or not description.strip() or len(description) > 1024:
        raise DeclarativePlanError("invalid_description", "Plan description must be non-empty bounded text")

    try:
        validate_schema_definition(doc["input_schema"], require_closed_root_object=True)
        validate_schema_definition(doc["output_schema"], require_closed_root_object=True)
    except ContractValidationError as exc:
        raise DeclarativePlanError("invalid_plan_schema", exc.message) from exc

    raw_targets = doc["allowed_targets"]
    if (
        type(raw_targets) is not list
        or not raw_targets
        or len(set(raw_targets)) != len(raw_targets)
        or any(type(t) is not str or not TARGET_SCOPE_RE.fullmatch(t) for t in raw_targets)
    ):
        raise DeclarativePlanError("invalid_target_policy", "allowed_targets must be a non-empty list of unique valid target IDs")

    target_input_field = doc.get("target_input_field")
    if target_input_field is not None and type(target_input_field) is not str:
        raise DeclarativePlanError("invalid_target_policy", "target_input_field must be a string or null")

    raw_caps = doc["requested_capabilities"]
    if type(raw_caps) is not list or not raw_caps or len(set(raw_caps)) != len(raw_caps):
        raise DeclarativePlanError("invalid_capability_policy", "requested_capabilities must be a non-empty list of unique IDs")
    for cap in raw_caps:
        if type(cap) is not str or is_prohibited_capability(cap):
            raise DeclarativePlanError("write_authority_prohibited", f"Prohibited or invalid capability requested: {cap!r}")
        if not CAPABILITY_RE.fullmatch(cap):
            raise DeclarativePlanError("invalid_capability_policy", f"Invalid capability ID: {cap!r}")

    raw_hard = doc.get("required_hard_controls", [])
    if type(raw_hard) is not list or any(type(c) is not str or not c for c in raw_hard):
        raise DeclarativePlanError("invalid_hard_controls", "required_hard_controls must be a list of non-empty strings")

    raw_budget = doc.get("requested_budget", {})
    if raw_budget is None:
        raw_budget = {}
    _check_closed_keys(raw_budget, allowed=ALLOWED_BUDGET_KEYS, required=frozenset(), context="requested_budget")
    try:
        budget = WorkflowBudget(**raw_budget)
    except WorkflowPreflightError as exc:
        raise DeclarativePlanError(exc.code, exc.message) from exc

    raw_steps = doc["steps"]
    if type(raw_steps) is not list or not 1 <= len(raw_steps) <= MAX_DECLARATIVE_STEPS:
        raise DeclarativePlanError("invalid_steps", f"Declarative plan must declare 1..{MAX_DECLARATIVE_STEPS} steps")

    parsed_steps: list[WorkflowStep] = []
    for idx, item in enumerate(raw_steps):
        ctx_label = f"steps[{idx}]"
        _check_closed_keys(item, allowed=ALLOWED_STEP_KEYS, required=REQUIRED_STEP_KEYS, context=ctx_label)
        sid = item["step_id"]
        op_id = item["operation_id"]
        op_ver = item["operation_version"]
        if type(sid) is not str or not STEP_ID_RE.fullmatch(sid):
            raise DeclarativePlanError("invalid_step_id", f"{ctx_label}: invalid step_id {sid!r}")
        if type(op_id) is not str or not OPERATION_ID_RE.fullmatch(op_id):
            raise DeclarativePlanError("invalid_operation_id", f"{ctx_label}: invalid operation_id {op_id!r}")
        if type(op_ver) is not str or not SEMVER_RE.fullmatch(op_ver):
            raise DeclarativePlanError("invalid_operation_version", f"{ctx_label}: exact SemVer required, got {op_ver!r}")

        raw_deps = item.get("depends_on", [])
        if type(raw_deps) is not list:
            raise DeclarativePlanError("invalid_dependency", f"{ctx_label}: depends_on must be a list")
        deps: list[DependencySpec | str] = []
        for d_idx, raw_dep in enumerate(raw_deps):
            if type(raw_dep) is str:
                deps.append(raw_dep)
            elif type(raw_dep) is dict:
                _check_closed_keys(
                    raw_dep,
                    allowed=frozenset({"step_id", "mode"}),
                    required=frozenset({"step_id"}),
                    context=f"{ctx_label}.depends_on[{d_idx}]",
                )
                try:
                    deps.append(DependencySpec(step_id=raw_dep["step_id"], mode=raw_dep.get("mode", "succeeded")))
                except WorkflowPreflightError as exc:
                    raise DeclarativePlanError(exc.code, exc.message) from exc
            else:
                raise DeclarativePlanError("invalid_dependency", f"{ctx_label}: invalid dependency item")

        raw_inputs = item["inputs"]
        if type(raw_inputs) is not dict:
            raise DeclarativePlanError("invalid_input_bindings", f"{ctx_label}: inputs must be an object")
        bindings: dict[str, InputBinding] = {}
        for param_name, raw_bind in raw_inputs.items():
            if type(param_name) is not str or not param_name:
                raise DeclarativePlanError("invalid_input_bindings", f"{ctx_label}: empty input parameter name")
            if param_name in FORBIDDEN_EXECUTABLE_KEYS:
                # Allow only if operation schema genuinely defines it later; never execute it here.
                pass
            bindings[param_name] = _parse_input_binding(raw_bind, context=f"{ctx_label}.inputs.{param_name}")

        when_cond = None
        if "when" in item and item["when"] is not None:
            when_cond = _parse_step_condition(item["when"], context=f"{ctx_label}.when")

        parsed_steps.append(
            WorkflowStep(
                step_id=sid,
                operation_id=op_id,
                operation_version=op_ver,
                depends_on=tuple(deps),
                inputs=bindings,
                when=when_cond,
            )
        )

    output_step_id = doc["output_step_id"]
    if type(output_step_id) is not str or not STEP_ID_RE.fullmatch(output_step_id):
        raise DeclarativePlanError("missing_output_step", f"Invalid output_step_id: {output_step_id!r}")

    wf_def = WorkflowDefinition(
        workflow_id=plan_id,
        version=version,
        description=description,
        input_schema=deepcopy(doc["input_schema"]),
        output_schema=deepcopy(doc["output_schema"]),
        allowed_targets=tuple(raw_targets),
        target_input_field=target_input_field,
        allowed_capabilities=tuple(raw_caps),
        budget=budget,
        steps=tuple(parsed_steps),
        output_step_id=output_step_id,
    )
    return wf_def, tuple(dict.fromkeys(raw_hard))


def validate_declarative_plan(
    raw_plan: str | bytes | dict[str, Any],
    *,
    host: ExecutionHost,
    policy: str | PolicyProfile | None = None,
) -> ValidatedDeclarativePlan:
    """Validate and authorize a declarative plan against static operations, policy, and budgets without executing."""
    wf_def, hard_controls = parse_declarative_plan_definition(raw_plan)
    try:
        resolved_policy = host.policy_engine.resolve_profile(policy)
        compiled = compile_workflow_plan(wf_def, host.registry, host_max_active_steps=host.max_active_steps)
        scope = host.policy_engine.authorize_compiled_plan(
            compiled,
            policy=resolved_policy,
            host_ceilings=host.ceilings,
            backend_registry=host.backend_registry,
            is_declarative_plan=True,
            requested_hard_controls=hard_controls,
        )
    except (WorkflowPreflightError, PolicyViolationError, BackendRefusalError) as exc:
        raise DeclarativePlanError(exc.code, exc.message) from exc

    return ValidatedDeclarativePlan(
        compiled_plan=compiled,
        computed_scope=scope,
        plan_digest=compiled.plan_digest,
        policy_profile_id=resolved_policy.profile_id,
        required_hard_controls=hard_controls,
    )


def execute_declarative_plan(
    plan_or_raw: ValidatedDeclarativePlan | str | bytes | dict[str, Any],
    initial_inputs: Any,
    *,
    host: ExecutionHost,
    policy: str | PolicyProfile | None = None,
    cancellation: Any = None,
    caller_context: dict[str, Any] | None = None,
    clock: Any = None,
    wall_clock: Any = None,
    process_factory: Any = None,
) -> WorkflowRunResult:
    """Validate (or verify digest of an already-validated plan) and execute through the single ExecutionHost."""
    if isinstance(plan_or_raw, ValidatedDeclarativePlan):
        validated = plan_or_raw
        effective_policy: str | PolicyProfile | None = policy if policy is not None else validated.policy_profile_id
        return host.execute_definition(
            validated.compiled_plan.workflow,
            initial_inputs,
            cancellation=cancellation,
            caller_context=caller_context or {"adapter": "declarative_plan"},
            policy=effective_policy,
            is_declarative_plan=True,
            requested_hard_controls=validated.required_hard_controls,
            expected_plan_digest=validated.plan_digest,
            clock=clock,
            wall_clock=wall_clock,
            process_factory=process_factory,
        )

    try:
        validated = validate_declarative_plan(plan_or_raw, host=host, policy=policy)
    except DeclarativePlanError as exc:
        now = (wall_clock or host._default_wall_clock)()
        return host._refused_result(
            f"run-refused-{id(exc):x}",
            "<declarative_plan>",
            "0.0.0",
            ["VALIDATING"],
            exc.code,
            exc.message,
            now,
            now,
        )
    return host.execute_definition(
        validated.compiled_plan.workflow,
        initial_inputs,
        cancellation=cancellation,
        caller_context=caller_context or {"adapter": "declarative_plan"},
        policy=validated.policy_profile_id,
        is_declarative_plan=True,
        requested_hard_controls=validated.required_hard_controls,
        expected_plan_digest=validated.plan_digest,
        clock=clock,
        wall_clock=wall_clock,
        process_factory=process_factory,
    )
