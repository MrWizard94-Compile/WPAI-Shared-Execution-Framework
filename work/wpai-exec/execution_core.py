"""Shared execution context, single-host scheduler, and deterministic workflow runner."""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass, field
import hashlib
import heapq
import json
import math
import threading
import time
from types import MappingProxyType
from typing import Any, Callable
from uuid import uuid4

from execution_backends import BackendRefusalError, BackendRegistry
from execution_contracts import (
    CAPABILITY_RE,
    ContractValidationError,
    OPERATION_ID_RE,
    OperationDescriptor,
    OperationRegistry,
    RegistryError,
    SEMVER_RE,
    SerializationBounds,
    TARGET_SCOPE_RE,
    schemas_type_compatible,
    serialize_bounded_json,
    validate_against_schema,
    validate_json_value,
    validate_schema_definition,
)
from execution_policy import (
    HostResourceCeilings,
    PolicyEngine,
    PolicyProfile,
    PolicyViolationError,
    TargetDescriptor,
)


RUN_STATES = (
    "VALIDATING",
    "REFUSED",
    "PLANNED",
    "ADMITTED",
    "RUNNING",
    "CANCELLING",
    "FINALIZING",
    "SUCCEEDED",
    "PARTIAL",
    "FAILED",
    "CANCELLED",
    "INCOMPLETE",
)
TERMINAL_RUN_STATES = frozenset({"REFUSED", "SUCCEEDED", "PARTIAL", "FAILED", "CANCELLED", "INCOMPLETE"})

STEP_STATES = (
    "PENDING",
    "READY",
    "RUNNING",
    "SUCCEEDED",
    "FAILED",
    "BLOCKED",
    "SKIPPED",
    "CANCELLED",
    "INCOMPLETE",
)
SETTLED_STEP_STATES = frozenset({"SUCCEEDED", "FAILED", "BLOCKED", "SKIPPED"})
DEPENDENCY_MODES = frozenset({"succeeded", "settled"})

STEP_ID_RE = OPERATION_ID_RE
MAX_CONTEXT_EVENTS = 256
MAX_CONTEXT_EVIDENCE = 128

STEP_DISPOSITION_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["state", "output", "failure_kind", "failure_reason", "evidence"],
    "properties": {
        "state": {"type": "string", "enum": list(STEP_STATES)},
        "output": {"type": "json_value"},
        "failure_kind": {"type": ["string", "null"]},
        "failure_reason": {"type": ["string", "null"]},
        "evidence": {"type": "json_value"},
    },
}

_THREAD_LOCAL = threading.local()


class WorkflowPreflightError(ValueError):
    """Raised internally during preflight validation to produce a structured REFUSED result."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


class PrerequisiteUnavailableError(Exception):
    """Raised by a prerequisite_gate operation when an expected source/identity check fails."""

    def __init__(self, code: str, *, evidence: dict[str, Any] | None = None):
        super().__init__(code)
        self.code = code
        self.evidence = evidence


class NestedSchedulingError(RuntimeError):
    """Raised if an operation handler attempts nested workflow scheduling."""


@dataclass(frozen=True)
class LiteralInput:
    """Static bounded JSON-compatible constant supplied to a step input field."""

    value: Any


@dataclass(frozen=True)
class WorkflowInputRef:
    """Typed reference to a field in the validated initial workflow input object."""

    field: str


@dataclass(frozen=True)
class StepOutputRef:
    """Typed reference to a declared upstream step's validated output object or field."""

    step_id: str
    field: str | None = None
    optional: bool = False


@dataclass(frozen=True)
class StepDispositionRef:
    """Typed reference to a settled upstream step's structured outcome record."""

    step_id: str


InputBinding = LiteralInput | WorkflowInputRef | StepOutputRef | StepDispositionRef


@dataclass(frozen=True)
class FieldPresent:
    """True when `step_id` succeeded and `output[field]` is not None."""

    step_id: str
    field: str


@dataclass(frozen=True)
class FieldAbsent:
    """True when `step_id` did not succeed or `output.get(field)` is None."""

    step_id: str
    field: str


@dataclass(frozen=True)
class FieldEquals:
    """True when `left` and `right` evaluate to equal JSON values."""

    left: StepOutputRef | LiteralInput
    right: StepOutputRef | LiteralInput


@dataclass(frozen=True)
class FieldNotEquals:
    """True when `left` and `right` evaluate to non-equal JSON values."""

    left: StepOutputRef | LiteralInput
    right: StepOutputRef | LiteralInput


@dataclass(frozen=True)
class AllOf:
    """Logical conjunction of static step conditions."""

    conditions: tuple["StepCondition", ...]


@dataclass(frozen=True)
class AnyOf:
    """Logical disjunction of static step conditions."""

    conditions: tuple["StepCondition", ...]


StepCondition = FieldPresent | FieldAbsent | FieldEquals | FieldNotEquals | AllOf | AnyOf


@dataclass(frozen=True)
class DependencySpec:
    """Explicit prerequisite edge between two workflow steps."""

    step_id: str
    mode: str = "succeeded"

    def __post_init__(self) -> None:
        if type(self.step_id) is not str or not STEP_ID_RE.fullmatch(self.step_id):
            raise WorkflowPreflightError("invalid_step_id", f"Invalid dependency step_id: {self.step_id!r}")
        if self.mode not in DEPENDENCY_MODES:
            raise WorkflowPreflightError("invalid_dependency_mode", f"Invalid dependency mode: {self.mode!r}")


@dataclass(frozen=True)
class WorkflowStep:
    """Single statically declared step in a workflow DAG."""

    step_id: str
    operation_id: str
    operation_version: str
    depends_on: tuple[DependencySpec | str, ...] = ()
    inputs: dict[str, InputBinding] = field(default_factory=dict)
    when: StepCondition | None = None


@dataclass(frozen=True)
class WorkflowBudget:
    """Resource and concurrency limits governing one workflow run."""

    deadline_seconds: float = 24.0
    command_deadline_seconds: float = 4.0
    cleanup_grace_seconds: float = 2.0
    max_active_steps: int = 6
    max_subprocesses: int = 64
    max_capture_bytes: int = 512 * 1024
    max_result_bytes: int = 96 * 1024

    def __post_init__(self) -> None:
        for name in ("deadline_seconds", "command_deadline_seconds", "cleanup_grace_seconds"):
            val = getattr(self, name)
            if type(val) not in (int, float) or type(val) is bool or not math.isfinite(val) or val <= 0:
                raise WorkflowPreflightError("invalid_budget", f"{name} must be positive and finite")
        for name in ("max_active_steps", "max_capture_bytes", "max_result_bytes"):
            val = getattr(self, name)
            if type(val) is not int or val <= 0:
                raise WorkflowPreflightError("invalid_budget", f"{name} must be a positive integer")
        if type(self.max_subprocesses) is not int or self.max_subprocesses < 0:
            raise WorkflowPreflightError("invalid_budget", "max_subprocesses must be a non-negative integer")
        if self.max_result_bytes > 512 * 1024:
            raise WorkflowPreflightError("invalid_budget", "max_result_bytes exceeds host limit")


@dataclass(frozen=True)
class WorkflowDefinition:
    """Trusted, statically authored workflow composition."""

    workflow_id: str
    version: str
    description: str
    input_schema: dict[str, Any]
    output_schema: dict[str, Any]
    allowed_targets: tuple[str, ...]
    target_input_field: str | None
    allowed_capabilities: tuple[str, ...]
    budget: WorkflowBudget
    steps: tuple[WorkflowStep, ...]
    output_step_id: str


@dataclass(frozen=True)
class CompiledWorkflowPlan:
    """Validated, deterministic execution plan produced before any step starts."""

    workflow: WorkflowDefinition
    topological_order: tuple[str, ...]
    topological_ranks: MappingProxyType[str, int]
    step_map: MappingProxyType[str, WorkflowStep]
    dependencies: MappingProxyType[str, tuple[DependencySpec, ...]]
    dependents: MappingProxyType[str, tuple[str, ...]]
    descriptors: MappingProxyType[str, OperationDescriptor]
    plan_digest: str = ""


class ProcessLifecycleTracker:
    """Tracks owned child processes and helper pipe pumps across a workflow run."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._active_by_step: dict[str, int] = {}
        self._unverified_count = 0
        self._launch_attempts: list[str] = []
        self._total_launches = 0

    def reserve_launch(self, kind: str, *, max_launches: int) -> None:
        with self._lock:
            if self._total_launches >= max_launches:
                raise RuntimeError("workflow_subprocess_budget_exceeded")
            self._total_launches += 1
            self._launch_attempts.append(kind)

    def record_attempt_without_reservation(self, kind: str) -> None:
        with self._lock:
            self._total_launches += 1
            self._launch_attempts.append(kind)

    def mark_started(self, step_id: str) -> str:
        token = uuid4().hex
        with self._lock:
            self._active_by_step[step_id] = self._active_by_step.get(step_id, 0) + 1
        return token

    def mark_terminated(self, step_id: str, *, verified: bool) -> None:
        with self._lock:
            current = self._active_by_step.get(step_id, 0)
            if current > 0:
                self._active_by_step[step_id] = current - 1
            if not verified:
                self._unverified_count += 1

    def mark_unverified(self) -> None:
        with self._lock:
            self._unverified_count += 1

    def step_has_live_processes(self, step_id: str) -> bool:
        with self._lock:
            return self._active_by_step.get(step_id, 0) > 0

    def has_unverified_work(self) -> bool:
        with self._lock:
            return self._unverified_count > 0 or any(count > 0 for count in self._active_by_step.values())

    def snapshot_counts(self) -> dict[str, int]:
        with self._lock:
            return {
                "total_launches": self._total_launches,
                "git_attempts": self._launch_attempts.count("git"),
                "github_get_attempts": self._launch_attempts.count("github_get"),
                "active_processes": sum(self._active_by_step.values()),
                "unverified_processes": self._unverified_count,
            }


@dataclass
class RunReservation:
    reservation_id: str
    run_id: str
    released: bool = False
    release_count: int = 0


@dataclass
class StepReservation:
    reservation_id: str
    run_id: str
    step_id: str
    released: bool = False
    release_count: int = 0


class ExecutionContext:
    """Single run-scoped execution context shared across all steps of one workflow invocation."""

    def __init__(
        self,
        *,
        run_id: str,
        workflow_id: str,
        workflow_version: str,
        host_id: str,
        caller_context: dict[str, Any],
        budget: WorkflowBudget,
        clock: Callable[[], float],
        wall_clock: Callable[[], str],
        external_cancellation: threading.Event | None,
        process_factory: Callable[["ExecutionContext"], Any],
        target_resolver: Callable[[str], TargetDescriptor] | None = None,
        host_reserve_subprocess: Callable[[], None] | None = None,
        host_release_subprocess: Callable[[], None] | None = None,
    ):
        self.run_id = run_id
        self.workflow_id = workflow_id
        self.workflow_version = workflow_version
        self.host_id = host_id
        self.caller_context = MappingProxyType(dict(caller_context))
        self.budget = budget
        self._clock = clock
        self._wall_clock = wall_clock
        self.started_monotonic = float(clock())
        self.deadline_monotonic = self.started_monotonic + float(budget.deadline_seconds)
        self.opened_at = wall_clock()
        self._external_cancellation = external_cancellation
        self._internal_cancellation = threading.Event()
        self._lock = threading.Lock()
        self._cancel_reason: str | None = None
        self._cancelled_at_monotonic: float | None = None
        self._events: list[dict[str, Any]] = []
        self._evidence: list[dict[str, Any]] = []
        self._cleanup_callbacks: list[Callable[[], None]] = []
        self._owned_workers: dict[str, threading.Thread] = {}
        self._target_resolver = target_resolver
        self.host_reserve_subprocess = host_reserve_subprocess
        self.host_release_subprocess = host_release_subprocess
        self.process_tracker = ProcessLifecycleTracker()
        self.process = process_factory(self)

    def resolve_target(self, target_id: str) -> TargetDescriptor:
        if self._target_resolver is None:
            raise PolicyViolationError("denied_target", f"No target resolver available for {target_id!r}")
        return self._target_resolver(target_id)

    @property
    def clock(self) -> Callable[[], float]:
        return self._clock

    def now_utc(self) -> str:
        return self._wall_clock()

    def remaining_seconds(self) -> float:
        return max(0.0, self.deadline_monotonic - float(self._clock()))

    def deadline_expired(self) -> bool:
        return float(self._clock()) >= self.deadline_monotonic

    def is_cancelled(self) -> bool:
        if self._internal_cancellation.is_set():
            return True
        if self._external_cancellation is not None and self._external_cancellation.is_set():
            self.signal_cancel("caller_cancelled")
            return True
        return False

    def signal_cancel(self, reason: str) -> None:
        with self._lock:
            if self._cancel_reason is None:
                self._cancel_reason = reason
                self._cancelled_at_monotonic = float(self._clock())
            self._internal_cancellation.set()

    def wait_cancelled(self, timeout: float) -> bool:
        if self.is_cancelled():
            return True
        deadline = float(self._clock()) + max(0.0, timeout)
        while True:
            if self.is_cancelled():
                return True
            remaining = deadline - float(self._clock())
            if remaining <= 0:
                return self.is_cancelled()
            slice_wait = remaining if self._external_cancellation is None else min(remaining, 0.02)
            if self._internal_cancellation.wait(slice_wait):
                return True

    @property
    def cancel_reason(self) -> str | None:
        if self._external_cancellation is not None and self._external_cancellation.is_set():
            self.signal_cancel("caller_cancelled")
        with self._lock:
            return self._cancel_reason

    @property
    def current_step_id(self) -> str | None:
        return getattr(_THREAD_LOCAL, "active_step_id", None)

    def register_cleanup(self, callback: Callable[[], None]) -> None:
        if not callable(callback):
            raise TypeError("Cleanup callback must be callable")
        with self._lock:
            self._cleanup_callbacks.append(callback)

    def record_event(self, event_type: str, **fields: Any) -> None:
        entry = {"type": event_type, "at_ms": round((float(self._clock()) - self.started_monotonic) * 1000.0, 2)}
        for key, val in fields.items():
            if type(val) in (str, int, float, bool) or val is None:
                entry[key] = val
        with self._lock:
            if len(self._events) < MAX_CONTEXT_EVENTS:
                self._events.append(entry)

    def record_evidence(self, step_id: str, source: str, status: str) -> None:
        with self._lock:
            if len(self._evidence) < MAX_CONTEXT_EVIDENCE:
                self._evidence.append({"step_id": step_id, "source": source, "status": status})

    def register_worker(self, step_id: str, worker: threading.Thread) -> None:
        with self._lock:
            self._owned_workers[step_id] = worker

    def live_worker_steps(self) -> list[str]:
        with self._lock:
            return sorted(step_id for step_id, worker in self._owned_workers.items() if worker.is_alive())

    def snapshot_events(self) -> tuple[dict[str, Any], ...]:
        with self._lock:
            return tuple(dict(item) for item in self._events)

    def snapshot_evidence(self) -> tuple[dict[str, Any], ...]:
        with self._lock:
            return tuple(dict(item) for item in self._evidence)


@dataclass
class StepExecutionRecord:
    """Mutable scheduler-internal state for one step, projected immutably at run completion."""

    step_id: str
    operation_id: str
    operation_version: str
    topological_rank: int
    state: str = "PENDING"
    state_history: list[str] = field(default_factory=lambda: ["PENDING"])
    output: dict[str, Any] | None = None
    failure_kind: str | None = None
    failure_reason: str | None = None
    failure_evidence: dict[str, Any] | None = None
    incomplete_evidence: bool = False

    def transition(self, new_state: str) -> None:
        if new_state not in STEP_STATES:
            raise ValueError(f"Unknown step state: {new_state!r}")
        self.state = new_state
        self.state_history.append(new_state)

    def disposition_dict(self) -> dict[str, Any]:
        return {
            "state": self.state,
            "output": deepcopy(self.output) if self.output is not None else None,
            "failure_kind": self.failure_kind,
            "failure_reason": self.failure_reason,
            "evidence": deepcopy(self.failure_evidence) if self.failure_evidence is not None else None,
        }

    def public_record(self) -> dict[str, Any]:
        return {
            "step_id": self.step_id,
            "operation_id": self.operation_id,
            "operation_version": self.operation_version,
            "state": self.state,
            "state_history": list(self.state_history),
            "output": deepcopy(self.output) if self.output is not None else None,
            "failure_kind": self.failure_kind,
            "failure_reason": self.failure_reason,
            "incomplete_evidence": self.incomplete_evidence,
        }


@dataclass(frozen=True)
class WorkflowRunResult:
    """Immutable, bounded result of one workflow invocation."""

    run_id: str
    workflow_id: str
    workflow_version: str
    state: str
    state_history: tuple[str, ...]
    refusal_code: str | None
    refusal_message: str | None
    cancel_reason: str | None
    opened_at: str
    closed_at: str
    output: dict[str, Any] | None
    steps: MappingProxyType[str, dict[str, Any]]
    topological_order: tuple[str, ...]
    measurements: MappingProxyType[str, Any]
    events: tuple[dict[str, Any], ...]
    plan_digest: str = ""
    host_id: str = ""

    def to_execution_receipt(self) -> dict[str, Any]:
        """Return a redacted, bounded, JSON-compatible machine-readable execution receipt (Stage 2.7)."""
        step_summaries = {}
        for sid in self.topological_order:
            rec = self.steps.get(sid, {})
            step_summaries[sid] = {
                "operation_id": rec.get("operation_id"),
                "operation_version": rec.get("operation_version"),
                "state": rec.get("state"),
                "state_history": list(rec.get("state_history", ())),
                "failure_kind": rec.get("failure_kind"),
                "failure_reason": rec.get("failure_reason"),
                "incomplete_evidence": bool(rec.get("incomplete_evidence", False)),
            }
        return {
            "schema": "wpai.execution_receipt.v1",
            "run_id": self.run_id,
            "workflow_id": self.workflow_id,
            "workflow_version": self.workflow_version,
            "plan_digest": self.plan_digest,
            "host_id": self.host_id,
            "host_ceiling_scope": "process_local_execution_host_instance",
            "state": self.state,
            "state_history": list(self.state_history),
            "refusal_code": self.refusal_code,
            "refusal_message": self.refusal_message,
            "cancel_reason": self.cancel_reason,
            "opened_at": self.opened_at,
            "closed_at": self.closed_at,
            "topological_order": list(self.topological_order),
            "steps": step_summaries,
            "measurements": dict(self.measurements),
        }


def _narrowed_fields_from_condition(condition: StepCondition | None) -> set[tuple[str, str]]:
    if condition is None:
        return set()
    if isinstance(condition, FieldPresent):
        return {(condition.step_id, condition.field)}
    if isinstance(condition, AllOf):
        combined: set[tuple[str, str]] = set()
        for sub in condition.conditions:
            combined.update(_narrowed_fields_from_condition(sub))
        return combined
    return set()


def _validate_condition_refs(
    condition: StepCondition,
    *,
    declared_deps: dict[str, str],
    descriptors: dict[str, OperationDescriptor],
) -> None:
    if isinstance(condition, (FieldPresent, FieldAbsent)):
        if condition.step_id not in declared_deps:
            raise WorkflowPreflightError(
                "undeclared_step_reference",
                f"Condition references undeclared step {condition.step_id!r}",
            )
        props = descriptors[condition.step_id].output_schema.get("properties", {})
        if condition.field not in props:
            raise WorkflowPreflightError(
                "missing_output_field",
                f"Condition references unknown field {condition.field!r} on {condition.step_id!r}",
            )
        return
    if isinstance(condition, (FieldEquals, FieldNotEquals)):
        for operand in (condition.left, condition.right):
            if isinstance(operand, LiteralInput):
                validate_json_value(operand.value)
            elif isinstance(operand, StepOutputRef):
                if operand.step_id not in declared_deps:
                    raise WorkflowPreflightError(
                        "undeclared_step_reference",
                        f"Condition references undeclared step {operand.step_id!r}",
                    )
                if operand.field is not None:
                    props = descriptors[operand.step_id].output_schema.get("properties", {})
                    if operand.field not in props:
                        raise WorkflowPreflightError(
                            "missing_output_field",
                            f"Condition references unknown field {operand.field!r} on {operand.step_id!r}",
                        )
            else:
                raise WorkflowPreflightError("invalid_condition", "Unsupported condition operand")
        return
    if isinstance(condition, (AllOf, AnyOf)):
        if type(condition.conditions) is not tuple or not condition.conditions or len(condition.conditions) > 16:
            raise WorkflowPreflightError("invalid_condition", "Compound condition must contain 1..16 subconditions")
        for sub in condition.conditions:
            _validate_condition_refs(sub, declared_deps=declared_deps, descriptors=descriptors)
        return
    raise WorkflowPreflightError("invalid_condition", f"Unsupported step condition: {type(condition).__name__}")


def _evaluate_operand(
    operand: StepOutputRef | LiteralInput,
    records: dict[str, StepExecutionRecord],
) -> Any:
    if isinstance(operand, LiteralInput):
        return operand.value
    rec = records[operand.step_id]
    if rec.state != "SUCCEEDED" or rec.output is None:
        if operand.optional:
            return None
        raise KeyError(f"Step {operand.step_id!r} output unavailable")
    if operand.field is None:
        return rec.output
    return rec.output.get(operand.field)


def _evaluate_condition(condition: StepCondition, records: dict[str, StepExecutionRecord]) -> bool:
    if isinstance(condition, FieldPresent):
        rec = records[condition.step_id]
        return rec.state == "SUCCEEDED" and rec.output is not None and rec.output.get(condition.field) is not None
    if isinstance(condition, FieldAbsent):
        rec = records[condition.step_id]
        return rec.state != "SUCCEEDED" or rec.output is None or rec.output.get(condition.field) is None
    if isinstance(condition, FieldEquals):
        return _evaluate_operand(condition.left, records) == _evaluate_operand(condition.right, records)
    if isinstance(condition, FieldNotEquals):
        return _evaluate_operand(condition.left, records) != _evaluate_operand(condition.right, records)
    if isinstance(condition, AllOf):
        return all(_evaluate_condition(sub, records) for sub in condition.conditions)
    if isinstance(condition, AnyOf):
        return any(_evaluate_condition(sub, records) for sub in condition.conditions)
    raise ValueError(f"Unsupported condition: {condition!r}")


def compile_workflow_plan(
    workflow: WorkflowDefinition,
    registry: OperationRegistry,
    *,
    host_max_active_steps: int,
) -> CompiledWorkflowPlan:
    """Validate an entire workflow graph deterministically before any operation starts."""
    if type(workflow) is not WorkflowDefinition:
        raise WorkflowPreflightError("invalid_workflow", "Expected a WorkflowDefinition instance")
    if type(workflow.workflow_id) is not str or len(workflow.workflow_id) > 128 or not OPERATION_ID_RE.fullmatch(workflow.workflow_id):
        raise WorkflowPreflightError("invalid_workflow_id", f"Invalid workflow_id: {workflow.workflow_id!r}")
    if type(workflow.version) is not str or not SEMVER_RE.fullmatch(workflow.version):
        raise WorkflowPreflightError("invalid_workflow_version", f"Invalid exact SemVer workflow version: {workflow.version!r}")
    if type(workflow.description) is not str or not workflow.description.strip() or len(workflow.description) > 1024:
        raise WorkflowPreflightError("invalid_workflow", "Workflow description must be non-empty bounded text")

    try:
        validate_schema_definition(workflow.input_schema, require_closed_root_object=True)
        validate_schema_definition(workflow.output_schema, require_closed_root_object=True)
    except ContractValidationError as exc:
        raise WorkflowPreflightError("invalid_workflow_schema", exc.message) from exc

    if (
        type(workflow.allowed_targets) is not tuple
        or not workflow.allowed_targets
        or any(type(t) is not str or not TARGET_SCOPE_RE.fullmatch(t) for t in workflow.allowed_targets)
    ):
        raise WorkflowPreflightError("invalid_target_policy", "Workflow allowed_targets must be non-empty valid target IDs")

    if workflow.target_input_field is not None:
        if workflow.target_input_field not in workflow.input_schema.get("properties", {}):
            raise WorkflowPreflightError("invalid_target_policy", "target_input_field missing from workflow input_schema")

    if (
        type(workflow.allowed_capabilities) is not tuple
        or not workflow.allowed_capabilities
        or any(type(c) is not str or not CAPABILITY_RE.fullmatch(c) for c in workflow.allowed_capabilities)
    ):
        raise WorkflowPreflightError("invalid_capability_policy", "Workflow allowed_capabilities must be non-empty valid IDs")

    if type(workflow.budget) is not WorkflowBudget:
        raise WorkflowPreflightError("invalid_budget", "workflow.budget must be a WorkflowBudget instance")
    if workflow.budget.max_active_steps > host_max_active_steps:
        raise WorkflowPreflightError(
            "budget_exceeds_host_ceiling",
            f"Workflow max_active_steps ({workflow.budget.max_active_steps}) exceeds host ceiling ({host_max_active_steps})",
        )

    if type(workflow.steps) is not tuple or not workflow.steps or len(workflow.steps) > 128:
        raise WorkflowPreflightError("invalid_steps", "Workflow must declare 1..128 steps")

    step_map: dict[str, WorkflowStep] = {}
    descriptors: dict[str, OperationDescriptor] = {}
    allowed_caps = set(workflow.allowed_capabilities)
    allowed_targets = set(workflow.allowed_targets) | {"internal"}

    for step in workflow.steps:
        if type(step) is not WorkflowStep:
            raise WorkflowPreflightError("invalid_step", "Each workflow step must be a WorkflowStep")
        if type(step.step_id) is not str or len(step.step_id) > 128 or not STEP_ID_RE.fullmatch(step.step_id):
            raise WorkflowPreflightError("invalid_step_id", f"Invalid step_id: {step.step_id!r}")
        if step.step_id in step_map:
            raise WorkflowPreflightError("duplicate_step_id", f"Duplicate step_id: {step.step_id!r}")
        try:
            descriptor = registry.resolve(step.operation_id, step.operation_version)
        except RegistryError as exc:
            raise WorkflowPreflightError(exc.code, exc.message) from exc
        if not set(descriptor.capabilities).issubset(allowed_caps):
            raise WorkflowPreflightError(
                "unauthorized_operation_capability",
                f"Step {step.step_id!r} requires unauthorized capabilities",
            )
        if descriptor.target_scope not in allowed_targets:
            raise WorkflowPreflightError(
                "unauthorized_operation_target",
                f"Step {step.step_id!r} targets unauthorized scope {descriptor.target_scope!r}",
            )
        step_map[step.step_id] = step
        descriptors[step.step_id] = descriptor

    if workflow.output_step_id not in step_map:
        raise WorkflowPreflightError("missing_output_step", f"Output step {workflow.output_step_id!r} not in workflow")

    out_desc = descriptors[workflow.output_step_id]
    if out_desc.output_schema != workflow.output_schema:
        raise WorkflowPreflightError(
            "output_contract_mismatch",
            "Output step schema must match workflow output_schema exactly",
        )

    normalized_deps: dict[str, tuple[DependencySpec, ...]] = {}
    dependents_acc: dict[str, set[str]] = {sid: set() for sid in step_map}

    for sid in sorted(step_map):
        step = step_map[sid]
        descriptor = descriptors[sid]
        seen_deps: dict[str, DependencySpec] = {}
        for raw_dep in step.depends_on:
            dep = DependencySpec(raw_dep) if type(raw_dep) is str else raw_dep
            if type(dep) is not DependencySpec:
                raise WorkflowPreflightError("invalid_dependency", f"Invalid dependency on step {sid!r}")
            if dep.step_id == sid:
                raise WorkflowPreflightError("dependency_cycle", f"Step {sid!r} cannot depend on itself")
            if dep.step_id not in step_map:
                raise WorkflowPreflightError(
                    "missing_dependency",
                    f"Step {sid!r} depends on missing step {dep.step_id!r}",
                )
            if dep.step_id in seen_deps:
                raise WorkflowPreflightError(
                    "ambiguous_dependency",
                    f"Duplicate/ambiguous dependency {dep.step_id!r} on step {sid!r}",
                )
            seen_deps[dep.step_id] = dep
            dependents_acc[dep.step_id].add(sid)

        ordered_deps = tuple(seen_deps[dep_id] for dep_id in sorted(seen_deps))
        normalized_deps[sid] = ordered_deps
        dep_modes = {dep.step_id: dep.mode for dep in ordered_deps}

        if step.when is not None:
            _validate_condition_refs(step.when, declared_deps=dep_modes, descriptors=descriptors)
        narrowed_non_null = _narrowed_fields_from_condition(step.when)

        if type(step.inputs) is not dict:
            raise WorkflowPreflightError("invalid_input_bindings", f"Step {sid!r} inputs must be a dict")
        expected_props = descriptor.input_schema.get("properties", {})
        required_props = set(descriptor.input_schema.get("required", []))
        unknown_inputs = set(step.inputs) - set(expected_props)
        if unknown_inputs:
            raise WorkflowPreflightError(
                "unknown_input_binding",
                f"Step {sid!r} binds unknown fields {sorted(unknown_inputs)}",
            )
        missing_inputs = required_props - set(step.inputs)
        if missing_inputs:
            raise WorkflowPreflightError(
                "missing_input_binding",
                f"Step {sid!r} omits required fields {sorted(missing_inputs)}",
            )

        input_bounds = SerializationBounds(max_bytes=descriptor.resources.max_input_bytes)
        for param_name, binding in step.inputs.items():
            target_prop_schema = expected_props[param_name]
            if isinstance(binding, LiteralInput):
                try:
                    validate_against_schema(binding.value, target_prop_schema, bounds=input_bounds, path=f"{sid}.{param_name}")
                except ContractValidationError as exc:
                    raise WorkflowPreflightError("type_mismatch", exc.message) from exc
            elif isinstance(binding, WorkflowInputRef):
                wf_props = workflow.input_schema.get("properties", {})
                if binding.field not in wf_props:
                    raise WorkflowPreflightError(
                        "missing_workflow_input",
                        f"Step {sid!r} references missing workflow input {binding.field!r}",
                    )
                wf_required = binding.field in workflow.input_schema.get("required", [])
                if not schemas_type_compatible(wf_props[binding.field], target_prop_schema, allow_null=not wf_required):
                    raise WorkflowPreflightError(
                        "type_mismatch",
                        f"Workflow input {binding.field!r} incompatible with {sid}.{param_name}",
                    )
            elif isinstance(binding, StepOutputRef):
                if binding.step_id not in dep_modes:
                    raise WorkflowPreflightError(
                        "undeclared_step_reference",
                        f"Step {sid!r} binds output of undeclared dependency {binding.step_id!r}",
                    )
                if dep_modes[binding.step_id] == "settled" and not binding.optional:
                    raise WorkflowPreflightError(
                        "ambiguous_reference",
                        f"Step {sid!r} must mark settled StepOutputRef({binding.step_id!r}) optional=True",
                    )
                up_schema = descriptors[binding.step_id].output_schema
                if binding.field is None:
                    src_schema = up_schema
                    is_narrowed = False
                else:
                    up_props = up_schema.get("properties", {})
                    if binding.field not in up_props:
                        raise WorkflowPreflightError(
                            "missing_output_field",
                            f"Step {sid!r} references missing field {binding.field!r} on {binding.step_id!r}",
                        )
                    src_schema = up_props[binding.field]
                    is_narrowed = (binding.step_id, binding.field) in narrowed_non_null
                if not schemas_type_compatible(
                    src_schema,
                    target_prop_schema,
                    allow_null=binding.optional,
                    narrow_null=is_narrowed and not binding.optional,
                ):
                    raise WorkflowPreflightError(
                        "type_mismatch",
                        f"Incompatible type binding {binding.step_id}.{binding.field} -> {sid}.{param_name}",
                    )
            elif isinstance(binding, StepDispositionRef):
                if dep_modes.get(binding.step_id) != "settled":
                    raise WorkflowPreflightError(
                        "ambiguous_reference",
                        f"StepDispositionRef({binding.step_id!r}) on {sid!r} requires a 'settled' dependency",
                    )
                if target_prop_schema != STEP_DISPOSITION_SCHEMA and target_prop_schema.get("type") != "json_value":
                    raise WorkflowPreflightError(
                        "type_mismatch",
                        f"StepDispositionRef({binding.step_id!r}) target {sid}.{param_name} must accept STEP_DISPOSITION_SCHEMA",
                    )
            else:
                raise WorkflowPreflightError("invalid_input_binding", f"Unsupported input binding on {sid}.{param_name}")

    # Deterministic Kahn topological sort using lexicographic min-heap (independent of declaration order).
    in_degree = {sid: len(normalized_deps[sid]) for sid in step_map}
    ready_heap = [sid for sid in sorted(step_map) if in_degree[sid] == 0]
    heapq.heapify(ready_heap)
    topo_order: list[str] = []

    while ready_heap:
        current = heapq.heappop(ready_heap)
        topo_order.append(current)
        for child in sorted(dependents_acc[current]):
            in_degree[child] -= 1
            if in_degree[child] == 0:
                heapq.heappush(ready_heap, child)

    if len(topo_order) != len(step_map):
        raise WorkflowPreflightError("dependency_cycle", "Cycle detected in workflow step dependencies")

    topo_tuple = tuple(topo_order)
    ranks = MappingProxyType({sid: idx for idx, sid in enumerate(topo_tuple)})
    frozen_dependents = MappingProxyType({sid: tuple(sorted(dependents_acc[sid])) for sid in sorted(dependents_acc)})

    # Deep-copy mutable structures inside WorkflowDefinition and WorkflowSteps so post-compile caller mutation cannot alter plan identity.
    frozen_steps_by_id: dict[str, WorkflowStep] = {}
    for sid in topo_tuple:
        orig_step = step_map[sid]
        copied_inputs: dict[str, InputBinding] = {}
        for k in sorted(orig_step.inputs):
            b = orig_step.inputs[k]
            copied_inputs[k] = LiteralInput(deepcopy(b.value)) if isinstance(b, LiteralInput) else b
        frozen_steps_by_id[sid] = WorkflowStep(
            step_id=orig_step.step_id,
            operation_id=orig_step.operation_id,
            operation_version=orig_step.operation_version,
            depends_on=normalized_deps[sid],
            inputs=copied_inputs,
            when=deepcopy(orig_step.when),
        )

    frozen_workflow = WorkflowDefinition(
        workflow_id=workflow.workflow_id,
        version=workflow.version,
        description=workflow.description,
        input_schema=deepcopy(workflow.input_schema),
        output_schema=deepcopy(workflow.output_schema),
        allowed_targets=tuple(workflow.allowed_targets),
        target_input_field=workflow.target_input_field,
        allowed_capabilities=tuple(workflow.allowed_capabilities),
        budget=workflow.budget,
        steps=tuple(frozen_steps_by_id[sid] for sid in topo_tuple),
        output_step_id=workflow.output_step_id,
    )
    digest = _compute_plan_digest(frozen_workflow, topo_tuple, normalized_deps)

    return CompiledWorkflowPlan(
        workflow=frozen_workflow,
        topological_order=topo_tuple,
        topological_ranks=ranks,
        step_map=MappingProxyType(frozen_steps_by_id),
        dependencies=MappingProxyType(normalized_deps),
        dependents=frozen_dependents,
        descriptors=MappingProxyType(descriptors),
        plan_digest=digest,
    )


def _binding_to_canonical(binding: InputBinding) -> dict[str, Any]:
    if isinstance(binding, LiteralInput):
        return {"kind": "literal", "value": binding.value}
    if isinstance(binding, WorkflowInputRef):
        return {"kind": "workflow_input", "field": binding.field}
    if isinstance(binding, StepOutputRef):
        return {"kind": "step_output", "step_id": binding.step_id, "field": binding.field, "optional": binding.optional}
    if isinstance(binding, StepDispositionRef):
        return {"kind": "step_disposition", "step_id": binding.step_id}
    raise TypeError(f"Unsupported binding: {binding!r}")


def _condition_to_canonical(cond: StepCondition | None) -> dict[str, Any] | None:
    if cond is None:
        return None
    if isinstance(cond, FieldPresent):
        return {"op": "field_present", "step_id": cond.step_id, "field": cond.field}
    if isinstance(cond, FieldAbsent):
        return {"op": "field_absent", "step_id": cond.step_id, "field": cond.field}
    if isinstance(cond, FieldEquals):
        return {"op": "field_equals", "left": _binding_to_canonical(cond.left), "right": _binding_to_canonical(cond.right)}
    if isinstance(cond, FieldNotEquals):
        return {"op": "field_not_equals", "left": _binding_to_canonical(cond.left), "right": _binding_to_canonical(cond.right)}
    if isinstance(cond, AllOf):
        return {"op": "all_of", "conditions": [_condition_to_canonical(c) for c in cond.conditions]}
    if isinstance(cond, AnyOf):
        return {"op": "any_of", "conditions": [_condition_to_canonical(c) for c in cond.conditions]}
    raise TypeError(f"Unsupported condition: {cond!r}")


def _compute_plan_digest(
    workflow: WorkflowDefinition,
    topo_order: tuple[str, ...],
    normalized_deps: dict[str, tuple[DependencySpec, ...]],
) -> str:
    step_lookup = {s.step_id: s for s in workflow.steps}
    canonical_doc = {
        "workflow_id": workflow.workflow_id,
        "version": workflow.version,
        "input_schema": workflow.input_schema,
        "output_schema": workflow.output_schema,
        "allowed_targets": sorted(workflow.allowed_targets),
        "target_input_field": workflow.target_input_field,
        "allowed_capabilities": sorted(workflow.allowed_capabilities),
        "budget": {
            "deadline_seconds": workflow.budget.deadline_seconds,
            "command_deadline_seconds": workflow.budget.command_deadline_seconds,
            "cleanup_grace_seconds": workflow.budget.cleanup_grace_seconds,
            "max_active_steps": workflow.budget.max_active_steps,
            "max_subprocesses": workflow.budget.max_subprocesses,
            "max_capture_bytes": workflow.budget.max_capture_bytes,
            "max_result_bytes": workflow.budget.max_result_bytes,
        },
        "output_step_id": workflow.output_step_id,
        "topological_order": list(topo_order),
        "steps": [
            {
                "step_id": sid,
                "operation_id": step_lookup[sid].operation_id,
                "operation_version": step_lookup[sid].operation_version,
                "depends_on": [{"step_id": d.step_id, "mode": d.mode} for d in normalized_deps[sid]],
                "inputs": {k: _binding_to_canonical(step_lookup[sid].inputs[k]) for k in sorted(step_lookup[sid].inputs)},
                "when": _condition_to_canonical(step_lookup[sid].when),
            }
            for sid in topo_order
        ],
    }
    raw = json.dumps(canonical_doc, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False).encode("ascii")
    return hashlib.sha256(raw).hexdigest()


def _contains_incomplete_fact(value: Any) -> bool:
    if type(value) is dict:
        if value.get("status") in ("partial", "unavailable") and "source" in value and "observed_at" in value:
            return True
        return any(_contains_incomplete_fact(item) for item in value.values())
    if type(value) is list:
        return any(_contains_incomplete_fact(item) for item in value)
    return False


class ExecutionHost:
    """Single authoritative execution host and step concurrency scheduler per SEF process."""

    def __init__(
        self,
        *,
        registry: OperationRegistry,
        workflows: tuple[WorkflowDefinition, ...] = (),
        max_active_steps: int = 6,
        max_active_runs: int = 1,
        max_owned_subprocesses: int = 64,
        policy_engine: PolicyEngine | None = None,
        backend_registry: BackendRegistry | None = None,
        process_factory: Callable[[ExecutionContext], Any] | None = None,
        clock: Callable[[], float] = time.monotonic,
        wall_clock: Callable[[], str] | None = None,
        host_id: str | None = None,
    ):
        if type(registry) is not OperationRegistry:
            raise TypeError("registry must be an OperationRegistry")
        if type(max_active_steps) is not int or max_active_steps <= 0 or max_active_steps > 32:
            raise ValueError("max_active_steps must be between 1 and 32")
        if type(max_active_runs) is not int or max_active_runs <= 0 or max_active_runs > 32:
            raise ValueError("max_active_runs must be between 1 and 32")

        self.host_id = host_id or f"host-{uuid4().hex[:12]}"
        self.registry = registry
        if not self.registry.is_sealed:
            self.registry.seal()
        self.max_active_steps = max_active_steps
        self.max_active_runs = max_active_runs
        self.ceilings = HostResourceCeilings(
            max_active_runs=max_active_runs,
            max_active_steps=max_active_steps,
            max_owned_subprocesses=max_owned_subprocesses,
        )
        self.policy_engine = policy_engine or PolicyEngine()
        self.backend_registry = backend_registry or BackendRegistry()
        self._default_clock = clock
        self._default_wall_clock = wall_clock or (lambda: time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime()))
        self._default_process_factory = process_factory or (lambda _ctx: None)

        self._lock = threading.Condition()
        self._shut_down = False
        self._live_contexts: dict[str, ExecutionContext] = {}
        self._active_runs: dict[str, RunReservation] = {}
        self._active_steps: dict[str, StepReservation] = {}
        self._active_owned_subprocesses = 0
        self._peak_owned_subprocesses = 0
        self._retained_incomplete_runs: dict[str, set[str]] = {}
        self._total_step_acquisitions = 0
        self._total_step_releases = 0
        self._peak_active_steps = 0

        self._workflows: dict[str, CompiledWorkflowPlan] = {}
        for wf in workflows:
            self.register_workflow(wf)

    @property
    def is_shut_down(self) -> bool:
        with self._lock:
            return self._shut_down

    def shutdown(self, grace_seconds: float = 2.0) -> dict[str, Any]:
        """Signal all active runs to cancel, block future admissions, and wait bounded grace for terminal cleanup."""
        with self._lock:
            self._shut_down = True
            contexts = list(self._live_contexts.values())
        for live_ctx in contexts:
            live_ctx.signal_cancel("host_shutdown")
        deadline = time.monotonic() + max(0.0, grace_seconds)
        with self._lock:
            self._lock.notify_all()
            while (self._active_runs or self._active_steps or self._active_owned_subprocesses > 0):
                rem = deadline - time.monotonic()
                if rem <= 0:
                    break
                self._lock.wait(timeout=min(rem, 0.02))
            return {
                "host_id": self.host_id,
                "shut_down": True,
                "active_runs": len(self._active_runs),
                "active_steps": len(self._active_steps),
                "active_owned_subprocesses": self._active_owned_subprocesses,
                "clean": (
                    len(self._active_runs) == 0
                    and len(self._active_steps) == 0
                    and self._active_owned_subprocesses == 0
                ),
            }

    def _reserve_host_subprocess(self) -> None:
        with self._lock:
            if self._active_owned_subprocesses >= self.ceilings.max_owned_subprocesses:
                raise RuntimeError("host_subprocess_ceiling_exceeded")
            self._active_owned_subprocesses += 1
            if self._active_owned_subprocesses > self._peak_owned_subprocesses:
                self._peak_owned_subprocesses = self._active_owned_subprocesses

    def _release_host_subprocess(self) -> None:
        with self._lock:
            if self._active_owned_subprocesses > 0:
                self._active_owned_subprocesses -= 1
            self._lock.notify_all()

    def register_workflow(self, workflow: WorkflowDefinition) -> CompiledWorkflowPlan:
        if workflow.workflow_id in self._workflows:
            raise WorkflowPreflightError("duplicate_workflow_id", f"Duplicate workflow: {workflow.workflow_id!r}")
        plan = compile_workflow_plan(workflow, self.registry, host_max_active_steps=self.max_active_steps)
        self._workflows[workflow.workflow_id] = plan
        return plan

    def get_compiled_workflow(self, workflow_id: str) -> CompiledWorkflowPlan | None:
        return self._workflows.get(workflow_id)

    def list_compiled_workflows(self) -> tuple[CompiledWorkflowPlan, ...]:
        return tuple(self._workflows[wid] for wid in sorted(self._workflows))

    def accounting_snapshot(self) -> dict[str, int]:
        with self._lock:
            return {
                "active_runs": len(self._active_runs),
                "active_steps": len(self._active_steps),
                "active_owned_subprocesses": self._active_owned_subprocesses,
                "peak_owned_subprocesses": self._peak_owned_subprocesses,
                "total_step_acquisitions": self._total_step_acquisitions,
                "total_step_releases": self._total_step_releases,
                "peak_active_steps": self._peak_active_steps,
            }

    def _release_step_reservation_locked(self, step_res: StepReservation, run_res: RunReservation) -> None:
        if step_res.released:
            return
        step_res.released = True
        step_res.release_count += 1
        self._active_steps.pop(step_res.reservation_id, None)
        self._total_step_releases += 1
        retained = self._retained_incomplete_runs.get(run_res.reservation_id)
        if retained is not None:
            retained.discard(step_res.reservation_id)
            if not retained:
                self._retained_incomplete_runs.pop(run_res.reservation_id, None)
                self._release_run_reservation_locked(run_res)
        self._lock.notify_all()

    def _release_run_reservation_locked(self, run_res: RunReservation) -> None:
        if run_res.released:
            return
        run_res.released = True
        run_res.release_count += 1
        self._active_runs.pop(run_res.reservation_id, None)
        self._lock.notify_all()

    def execute_workflow(
        self,
        workflow_id: str,
        version: str,
        initial_inputs: Any,
        *,
        cancellation: threading.Event | None = None,
        caller_context: dict[str, Any] | None = None,
        policy: str | PolicyProfile | None = None,
        requested_hard_controls: tuple[str, ...] = (),
        clock: Callable[[], float] | None = None,
        wall_clock: Callable[[], str] | None = None,
        process_factory: Callable[[ExecutionContext], Any] | None = None,
    ) -> WorkflowRunResult:
        """Validate, admit, schedule, and finalize a statically registered workflow."""
        if getattr(_THREAD_LOCAL, "active_host_id", None) is not None:
            raise NestedSchedulingError("Operations must not invoke nested workflow scheduling")
        effective_clock = clock or self._default_clock
        effective_wall = wall_clock or self._default_wall_clock
        opened_at = effective_wall()
        run_id = f"run-{uuid4().hex}"
        state_history = ["VALIDATING"]

        if self.is_shut_down:
            return self._refused_result(
                run_id, str(workflow_id), str(version), state_history,
                "host_shut_down", "ExecutionHost has been shut down", opened_at, effective_wall(),
            )
        if type(workflow_id) is not str or not OPERATION_ID_RE.fullmatch(workflow_id):
            return self._refused_result(
                run_id, str(workflow_id), str(version), state_history,
                "unknown_workflow", "Invalid workflow identifier", opened_at, effective_wall(),
            )
        if type(version) is not str or not SEMVER_RE.fullmatch(version):
            return self._refused_result(
                run_id, workflow_id, str(version), state_history,
                "invalid_workflow_version", "Exact SemVer workflow version required", opened_at, effective_wall(),
            )
        plan = self._workflows.get(workflow_id)
        if plan is None:
            return self._refused_result(
                run_id, workflow_id, version, state_history,
                "unknown_workflow", f"Unknown workflow {workflow_id!r}", opened_at, effective_wall(),
            )
        if plan.workflow.version != version:
            return self._refused_result(
                run_id, workflow_id, version, state_history,
                "workflow_version_mismatch",
                f"Workflow {workflow_id!r} is {plan.workflow.version!r}, requested {version!r}",
                opened_at, effective_wall(),
            )
        return self._execute_compiled_plan(
            plan,
            initial_inputs,
            run_id=run_id,
            state_history=state_history,
            opened_at=opened_at,
            cancellation=cancellation,
            caller_context=caller_context or {"adapter": "internal"},
            policy=policy,
            is_declarative_plan=False,
            requested_hard_controls=requested_hard_controls,
            clock=effective_clock,
            wall_clock=effective_wall,
            process_factory=process_factory or self._default_process_factory,
        )

    def execute_definition(
        self,
        workflow: WorkflowDefinition,
        initial_inputs: Any,
        *,
        cancellation: threading.Event | None = None,
        caller_context: dict[str, Any] | None = None,
        policy: str | PolicyProfile | None = None,
        is_declarative_plan: bool = False,
        requested_hard_controls: tuple[str, ...] = (),
        expected_plan_digest: str | None = None,
        clock: Callable[[], float] | None = None,
        wall_clock: Callable[[], str] | None = None,
        process_factory: Callable[[ExecutionContext], Any] | None = None,
    ) -> WorkflowRunResult:
        """Compile and execute an explicit WorkflowDefinition through full preflight."""
        if getattr(_THREAD_LOCAL, "active_host_id", None) is not None:
            raise NestedSchedulingError("Operations must not invoke nested workflow scheduling")
        effective_clock = clock or self._default_clock
        effective_wall = wall_clock or self._default_wall_clock
        opened_at = effective_wall()
        run_id = f"run-{uuid4().hex}"
        state_history = ["VALIDATING"]
        wf_id = getattr(workflow, "workflow_id", "<invalid>")
        wf_ver = getattr(workflow, "version", "<invalid>")
        if self.is_shut_down:
            return self._refused_result(
                run_id, str(wf_id), str(wf_ver), state_history,
                "host_shut_down", "ExecutionHost has been shut down", opened_at, effective_wall(),
            )
        try:
            plan = compile_workflow_plan(workflow, self.registry, host_max_active_steps=self.max_active_steps)
        except WorkflowPreflightError as exc:
            return self._refused_result(
                run_id, str(wf_id), str(wf_ver), state_history,
                exc.code, exc.message, opened_at, effective_wall(),
            )
        if expected_plan_digest is not None and plan.plan_digest != expected_plan_digest:
            return self._refused_result(
                run_id, plan.workflow.workflow_id, plan.workflow.version, state_history,
                "plan_digest_mismatch",
                "Submitted plan mutated after validation; digest mismatch refused",
                opened_at, effective_wall(),
                plan_digest=plan.plan_digest,
            )
        return self._execute_compiled_plan(
            plan,
            initial_inputs,
            run_id=run_id,
            state_history=state_history,
            opened_at=opened_at,
            cancellation=cancellation,
            caller_context=caller_context or {"adapter": "internal"},
            policy=policy,
            is_declarative_plan=is_declarative_plan,
            requested_hard_controls=requested_hard_controls,
            clock=effective_clock,
            wall_clock=effective_wall,
            process_factory=process_factory or self._default_process_factory,
        )

    def _refused_result(
        self,
        run_id: str,
        workflow_id: str,
        workflow_version: str,
        state_history: list[str],
        code: str,
        message: str,
        opened_at: str,
        closed_at: str,
        *,
        plan_digest: str = "",
    ) -> WorkflowRunResult:
        state_history.append("REFUSED")
        return WorkflowRunResult(
            run_id=run_id,
            workflow_id=workflow_id,
            workflow_version=workflow_version,
            state="REFUSED",
            state_history=tuple(state_history),
            refusal_code=code,
            refusal_message=message,
            cancel_reason=None,
            opened_at=opened_at,
            closed_at=closed_at,
            output=None,
            steps=MappingProxyType({}),
            topological_order=(),
            measurements=MappingProxyType({
                "elapsed_ms": 0.0,
                "git_process_attempts": 0,
                "github_get_process_attempts": 0,
                "max_concurrent_steps_observed": 0,
                "provider_usage": "unavailable",
            }),
            events=(),
            plan_digest=plan_digest,
            host_id=self.host_id,
        )

    def _execute_compiled_plan(
        self,
        plan: CompiledWorkflowPlan,
        initial_inputs: Any,
        *,
        run_id: str,
        state_history: list[str],
        opened_at: str,
        cancellation: threading.Event | None,
        caller_context: dict[str, Any],
        policy: str | PolicyProfile | None = None,
        is_declarative_plan: bool = False,
        requested_hard_controls: tuple[str, ...] = (),
        clock: Callable[[], float],
        wall_clock: Callable[[], str],
        process_factory: Callable[[ExecutionContext], Any],
    ) -> WorkflowRunResult:
        workflow = plan.workflow

        # Verify every step maps to a qualified backend and enforce PolicyEngine preflight before any step starts.
        try:
            for desc in plan.descriptors.values():
                self.backend_registry.resolve(desc.resources.trust_class)
            if policy is not None or is_declarative_plan or requested_hard_controls:
                resolved_policy = self.policy_engine.resolve_profile(policy)
                self.policy_engine.authorize_compiled_plan(
                    plan,
                    policy=resolved_policy,
                    host_ceilings=self.ceilings,
                    backend_registry=self.backend_registry,
                    is_declarative_plan=is_declarative_plan,
                    requested_hard_controls=requested_hard_controls,
                )
        except (PolicyViolationError, BackendRefusalError) as exc:
            return self._refused_result(
                run_id, workflow.workflow_id, workflow.version, state_history,
                exc.code, exc.message, opened_at, wall_clock(),
                plan_digest=plan.plan_digest,
            )

        input_bounds = SerializationBounds(max_bytes=min(16 * 1024, workflow.budget.max_result_bytes))
        try:
            validate_against_schema(initial_inputs, workflow.input_schema, bounds=input_bounds)
        except ContractValidationError as exc:
            return self._refused_result(
                run_id, workflow.workflow_id, workflow.version, state_history,
                "invalid_arguments", exc.message, opened_at, wall_clock(),
                plan_digest=plan.plan_digest,
            )

        if workflow.target_input_field is not None:
            requested_target = initial_inputs.get(workflow.target_input_field)
            if requested_target not in workflow.allowed_targets:
                return self._refused_result(
                    run_id, workflow.workflow_id, workflow.version, state_history,
                    "denied_target", f"Target {requested_target!r} is not authorized", opened_at, wall_clock(),
                    plan_digest=plan.plan_digest,
                )

        state_history.append("PLANNED")

        with self._lock:
            if self._shut_down:
                return self._refused_result(
                    run_id, workflow.workflow_id, workflow.version, state_history,
                    "host_shut_down",
                    "ExecutionHost has been shut down",
                    opened_at, wall_clock(),
                    plan_digest=plan.plan_digest,
                )
            if len(self._active_runs) >= self.max_active_runs:
                return self._refused_result(
                    run_id, workflow.workflow_id, workflow.version, state_history,
                    "host_run_capacity_exhausted",
                    "ExecutionHost active-run ceiling reached",
                    opened_at, wall_clock(),
                    plan_digest=plan.plan_digest,
                )
            if len(self._active_steps) >= self.max_active_steps:
                return self._refused_result(
                    run_id, workflow.workflow_id, workflow.version, state_history,
                    "host_step_capacity_exhausted",
                    "ExecutionHost active-step ceiling reached",
                    opened_at, wall_clock(),
                    plan_digest=plan.plan_digest,
                )
            run_res = RunReservation(reservation_id=f"runres-{uuid4().hex}", run_id=run_id)
            self._active_runs[run_res.reservation_id] = run_res

        state_history.append("ADMITTED")
        validated_inputs = deepcopy(initial_inputs)

        try:
            ctx = ExecutionContext(
                run_id=run_id,
                workflow_id=workflow.workflow_id,
                workflow_version=workflow.version,
                host_id=self.host_id,
                caller_context=caller_context,
                budget=workflow.budget,
                clock=clock,
                wall_clock=wall_clock,
                external_cancellation=cancellation,
                process_factory=process_factory,
                target_resolver=self.policy_engine.target_registry.resolve,
                host_reserve_subprocess=self._reserve_host_subprocess,
                host_release_subprocess=self._release_host_subprocess,
            )
        except Exception:
            with self._lock:
                self._release_run_reservation_locked(run_res)
            raise

        with self._lock:
            self._live_contexts[run_id] = ctx

        records: dict[str, StepExecutionRecord] = {
            sid: StepExecutionRecord(
                step_id=sid,
                operation_id=plan.step_map[sid].operation_id,
                operation_version=plan.step_map[sid].operation_version,
                topological_rank=plan.topological_ranks[sid],
            )
            for sid in plan.topological_order
        }
        run_active_reservations: dict[str, StepReservation] = {}
        run_workers: dict[str, threading.Thread] = {}
        run_peak_concurrency = 0
        run_state = "RUNNING"
        state_history.append("RUNNING")
        ctx.record_event("run_started", workflow_id=workflow.workflow_id)

        def enter_cancelling(reason: str) -> None:
            nonlocal run_state
            ctx.signal_cancel(reason)
            if run_state == "RUNNING":
                run_state = "CANCELLING"
                state_history.append("CANCELLING")
                ctx.record_event("run_cancelling", reason=reason)
            for sid in plan.topological_order:
                rec = records[sid]
                if rec.state in ("PENDING", "READY"):
                    rec.transition("CANCELLED")

        def evaluate_graph_progress_locked() -> list[str]:
            """Propagate BLOCKED/SKIPPED/READY deterministically and return sorted READY step IDs."""
            changed = True
            while changed and run_state == "RUNNING":
                changed = False
                for sid in plan.topological_order:
                    rec = records[sid]
                    if rec.state != "PENDING":
                        continue
                    deps = plan.dependencies[sid]
                    should_block = False
                    saw_skipped_prereq = False
                    all_ready = True
                    for dep in deps:
                        up = records[dep.step_id]
                        if dep.mode == "succeeded":
                            if up.state in ("FAILED", "BLOCKED", "CANCELLED", "INCOMPLETE"):
                                should_block = True
                                break
                            if up.state == "SKIPPED":
                                saw_skipped_prereq = True
                                continue
                            if up.state != "SUCCEEDED":
                                all_ready = False
                        else:  # mode == "settled"
                            if up.state in ("CANCELLED", "INCOMPLETE"):
                                should_block = True
                                break
                            if up.state == "FAILED" and up.failure_kind != "prerequisite_unavailable":
                                should_block = True
                                break
                            if up.state not in SETTLED_STEP_STATES:
                                all_ready = False
                    if should_block:
                        rec.transition("BLOCKED")
                        ctx.record_event("step_blocked", step_id=sid)
                        changed = True
                    elif all_ready:
                        step_def = plan.step_map[sid]
                        if saw_skipped_prereq:
                            if step_def.when is not None and not _evaluate_condition(step_def.when, records):
                                rec.transition("SKIPPED")
                                ctx.record_event("step_skipped", step_id=sid)
                            else:
                                rec.transition("BLOCKED")
                                ctx.record_event("step_blocked", step_id=sid)
                            changed = True
                        elif step_def.when is not None and not _evaluate_condition(step_def.when, records):
                            rec.transition("SKIPPED")
                            ctx.record_event("step_skipped", step_id=sid)
                            changed = True
                        else:
                            rec.transition("READY")
                            changed = True

            return [
                sid
                for sid in plan.topological_order
                if records[sid].state == "READY"
            ]

        def resolve_step_inputs_locked(sid: str) -> dict[str, Any]:
            step_def = plan.step_map[sid]
            resolved: dict[str, Any] = {}
            for param_name, binding in step_def.inputs.items():
                if isinstance(binding, LiteralInput):
                    resolved[param_name] = deepcopy(binding.value)
                elif isinstance(binding, WorkflowInputRef):
                    resolved[param_name] = deepcopy(validated_inputs.get(binding.field))
                elif isinstance(binding, StepOutputRef):
                    up_rec = records[binding.step_id]
                    if up_rec.state != "SUCCEEDED" or up_rec.output is None:
                        if binding.optional:
                            resolved[param_name] = None
                        else:
                            raise RuntimeError(f"Required step output missing for {binding.step_id!r}")
                    elif binding.field is None:
                        resolved[param_name] = deepcopy(up_rec.output)
                    else:
                        resolved[param_name] = deepcopy(up_rec.output.get(binding.field))
                elif isinstance(binding, StepDispositionRef):
                    resolved[param_name] = records[binding.step_id].disposition_dict()
            return resolved

        def make_step_worker(
            sid: str,
            descriptor: OperationDescriptor,
            step_inputs: dict[str, Any],
            step_res: StepReservation,
        ) -> Callable[[], None]:
            def _worker() -> None:
                _THREAD_LOCAL.active_host_id = self.host_id
                _THREAD_LOCAL.active_step_id = sid
                try:
                    if ctx.is_cancelled():
                        with self._lock:
                            if records[sid].state == "RUNNING":
                                records[sid].transition("CANCELLED")
                        return
                    if ctx.deadline_expired():
                        ctx.signal_cancel("deadline_exceeded")
                        with self._lock:
                            if records[sid].state == "RUNNING":
                                records[sid].transition("CANCELLED")
                        return

                    in_bounds = SerializationBounds(max_bytes=descriptor.resources.max_input_bytes)
                    validate_against_schema(step_inputs, descriptor.input_schema, bounds=in_bounds, path=f"{sid}.input")

                    backend = self.backend_registry.resolve(descriptor.resources.trust_class)
                    raw_output = backend.execute(ctx, descriptor, step_inputs)

                    if ctx.is_cancelled() and records[sid].state == "RUNNING":
                        with self._lock:
                            if records[sid].state == "RUNNING":
                                records[sid].transition("CANCELLED")
                        return

                    out_bounds = SerializationBounds(max_bytes=descriptor.resources.max_output_bytes)
                    validate_against_schema(raw_output, descriptor.output_schema, bounds=out_bounds, path=f"{sid}.output")
                    incomplete = _contains_incomplete_fact(raw_output)
                    detached_output = deepcopy(raw_output)

                    with self._lock:
                        rec = records[sid]
                        if rec.state == "RUNNING":
                            rec.output = detached_output
                            rec.incomplete_evidence = incomplete
                            rec.transition("SUCCEEDED")
                            ctx.record_event("step_succeeded", step_id=sid)
                            ctx.record_evidence(sid, descriptor.operation_id, "partial" if incomplete else "observed")
                except PrerequisiteUnavailableError as exc:
                    if descriptor.error_behavior == "prerequisite_gate":
                        if ctx.is_cancelled() and exc.code in ("request_cancelled", "operation_deadline"):
                            with self._lock:
                                if records[sid].state == "RUNNING":
                                    records[sid].transition("CANCELLED")
                        else:
                            safe_evidence: dict[str, Any] | None = None
                            if exc.evidence is not None:
                                try:
                                    serialize_bounded_json(
                                        exc.evidence,
                                        SerializationBounds(max_bytes=descriptor.resources.max_output_bytes),
                                    )
                                    safe_evidence = deepcopy(exc.evidence)
                                except ContractValidationError:
                                    safe_evidence = None
                            with self._lock:
                                rec = records[sid]
                                if rec.state == "RUNNING":
                                    rec.failure_kind = "prerequisite_unavailable"
                                    rec.failure_reason = str(exc.code)[:128]
                                    rec.failure_evidence = safe_evidence
                                    rec.transition("FAILED")
                                    ctx.record_event("step_prerequisite_unavailable", step_id=sid, reason=rec.failure_reason)
                                    ctx.record_evidence(sid, descriptor.operation_id, "unavailable")
                    else:
                        with self._lock:
                            rec = records[sid]
                            if rec.state == "RUNNING":
                                rec.failure_kind = "unexpected_exception"
                                rec.failure_reason = "undeclared_prerequisite_error"
                                rec.transition("FAILED")
                                ctx.record_event("step_failed", step_id=sid, kind="unexpected_exception")
                except ContractValidationError as exc:
                    with self._lock:
                        rec = records[sid]
                        if rec.state == "RUNNING":
                            rec.failure_kind = "output_contract_error"
                            rec.failure_reason = exc.code
                            rec.transition("FAILED")
                            ctx.record_event("step_failed", step_id=sid, kind="output_contract_error", code=exc.code)
                except Exception:
                    with self._lock:
                        rec = records[sid]
                        if rec.state == "RUNNING":
                            rec.failure_kind = "unexpected_exception"
                            rec.failure_reason = "operation_exception"
                            rec.transition("FAILED")
                            ctx.record_event("step_failed", step_id=sid, kind="unexpected_exception")
                finally:
                    _THREAD_LOCAL.active_host_id = None
                    _THREAD_LOCAL.active_step_id = None
                    has_live_child = ctx.process_tracker.step_has_live_processes(sid)
                    with self._lock:
                        run_active_reservations.pop(sid, None)
                        if has_live_child:
                            rec = records[sid]
                            if rec.state != "INCOMPLETE":
                                rec.transition("INCOMPLETE")
                            ctx.process_tracker.mark_unverified()
                        else:
                            self._release_step_reservation_locked(step_res, run_res)
                        self._lock.notify_all()

            return _worker

        cancelling_started_at: float | None = None

        with self._lock:
            while True:
                if ctx.is_cancelled():
                    if run_state == "RUNNING":
                        enter_cancelling(ctx.cancel_reason or "caller_cancelled")
                        cancelling_started_at = float(clock())
                elif ctx.deadline_expired():
                    if run_state == "RUNNING":
                        enter_cancelling("deadline_exceeded")
                        cancelling_started_at = float(clock())

                if run_state == "RUNNING":
                    ready_ids = evaluate_graph_progress_locked()
                    for sid in ready_ids:
                        if len(run_active_reservations) >= workflow.budget.max_active_steps:
                            break
                        if len(self._active_steps) >= self.max_active_steps:
                            break
                        descriptor = plan.descriptors[sid]
                        try:
                            step_inputs = resolve_step_inputs_locked(sid)
                        except Exception:
                            rec = records[sid]
                            rec.failure_kind = "unexpected_exception"
                            rec.failure_reason = "input_resolution_failed"
                            rec.transition("FAILED")
                            continue

                        step_res = StepReservation(
                            reservation_id=f"stepres-{uuid4().hex}",
                            run_id=run_id,
                            step_id=sid,
                        )
                        self._active_steps[step_res.reservation_id] = step_res
                        self._total_step_acquisitions += 1
                        if len(self._active_steps) > self._peak_active_steps:
                            self._peak_active_steps = len(self._active_steps)
                        run_active_reservations[sid] = step_res
                        if len(run_active_reservations) > run_peak_concurrency:
                            run_peak_concurrency = len(run_active_reservations)

                        records[sid].transition("RUNNING")
                        ctx.record_event("step_started", step_id=sid, operation_id=descriptor.operation_id)
                        worker = threading.Thread(
                            target=make_step_worker(sid, descriptor, step_inputs, step_res),
                            name=f"sef-{run_id[-6:]}-{sid}",
                            daemon=True,
                        )
                        ctx.register_worker(sid, worker)
                        try:
                            worker.start()
                        except RuntimeError:
                            run_active_reservations.pop(sid, None)
                            self._release_step_reservation_locked(step_res, run_res)
                            rec = records[sid]
                            rec.failure_kind = "startup_failure"
                            rec.failure_reason = "worker_thread_start_failed"
                            rec.transition("FAILED")
                            ctx.record_event("step_failed", step_id=sid, kind="startup_failure")
                            continue
                        run_workers[sid] = worker
                    # Re-evaluate once if any startup failure occurred so dependents block promptly.
                    evaluate_graph_progress_locked()

                unfinished_graph = any(
                    records[sid].state in ("PENDING", "READY")
                    for sid in plan.topological_order
                )
                if not unfinished_graph and not run_active_reservations:
                    break

                if run_state == "CANCELLING":
                    assert cancelling_started_at is not None
                    elapsed_cancel = float(clock()) - cancelling_started_at
                    wait_slice = workflow.budget.cleanup_grace_seconds - elapsed_cancel
                    if wait_slice <= 0:
                        break
                    self._lock.wait(timeout=min(wait_slice, 0.02))
                else:
                    remaining_deadline = ctx.remaining_seconds()
                    if remaining_deadline <= 0:
                        enter_cancelling("deadline_exceeded")
                        cancelling_started_at = float(clock())
                        continue
                    wait_cap = remaining_deadline if cancellation is None else min(remaining_deadline, 0.02)
                    self._lock.wait(timeout=wait_cap)

            run_state = "FINALIZING"
            state_history.append("FINALIZING")
            ctx.record_event("run_finalizing")

        # Reap completed worker threads outside the host lock; if CANCELLING already exhausted grace, use a minimal reap check.
        join_budget = 0.02 if cancelling_started_at is not None else min(workflow.budget.cleanup_grace_seconds, 0.5)
        grace_deadline = time.monotonic() + join_budget
        for sid in plan.topological_order:
            worker = run_workers.get(sid)
            if worker is not None and worker.is_alive():
                remaining_join = max(0.0, grace_deadline - time.monotonic())
                worker.join(timeout=remaining_join)

        # Execute registered cleanup callbacks independently in LIFO order.
        cleanup_failed = False
        for callback in reversed(ctx._cleanup_callbacks):
            try:
                callback()
            except Exception:
                cleanup_failed = True
                ctx.record_event("cleanup_callback_failed")

        with self._lock:
            still_alive_step_res_ids: set[str] = set()
            for sid in plan.topological_order:
                worker = run_workers.get(sid)
                rec = records[sid]
                held_res = run_active_reservations.get(sid)
                if (worker is not None and worker.is_alive()) or held_res is not None:
                    if rec.state != "INCOMPLETE":
                        rec.transition("INCOMPLETE")
                    if held_res is not None and not held_res.released:
                        still_alive_step_res_ids.add(held_res.reservation_id)

            unverified_processes = ctx.process_tracker.has_unverified_work()
            has_incomplete_step = any(records[sid].state == "INCOMPLETE" for sid in plan.topological_order)

            if still_alive_step_res_ids or unverified_processes:
                # Retain RunReservation and live StepReservations until the stuck work actually exits.
                if still_alive_step_res_ids:
                    self._retained_incomplete_runs[run_res.reservation_id] = still_alive_step_res_ids
                terminal_state = "INCOMPLETE"
            else:
                self._release_run_reservation_locked(run_res)
                if cleanup_failed or has_incomplete_step:
                    terminal_state = "INCOMPLETE"
                elif ctx.is_cancelled() or "CANCELLING" in state_history:
                    terminal_state = "CANCELLED"
                else:
                    terminal_state = self._classify_non_cancelled_outcome(plan, records)
            self._live_contexts.pop(run_id, None)

            state_history.append(terminal_state)
            ctx.record_event("run_finished", state=terminal_state)

            out_rec = records[workflow.output_step_id]
            final_output: dict[str, Any] | None = None
            if terminal_state in ("SUCCEEDED", "PARTIAL") and out_rec.state == "SUCCEEDED" and out_rec.output is not None:
                try:
                    serialize_bounded_json(
                        out_rec.output,
                        SerializationBounds(max_bytes=workflow.budget.max_result_bytes),
                    )
                    final_output = deepcopy(out_rec.output)
                except ContractValidationError:
                    final_output = None
                    if not any(
                        sid != workflow.output_step_id and records[sid].state == "SUCCEEDED"
                        for sid in plan.topological_order
                    ):
                        terminal_state = "FAILED"
                    else:
                        terminal_state = "PARTIAL"
                    state_history[-1] = terminal_state

            ordered_steps = MappingProxyType({
                sid: records[sid].public_record()
                for sid in plan.topological_order
            })

        proc_counts = ctx.process_tracker.snapshot_counts()
        closed_at = wall_clock()
        elapsed_ms = round(max(0.0, float(clock()) - ctx.started_monotonic) * 1000.0, 1)
        measurements = MappingProxyType({
            "elapsed_ms": elapsed_ms,
            "git_process_attempts": proc_counts["git_attempts"],
            "github_get_process_attempts": proc_counts["github_get_attempts"],
            "total_process_launches": proc_counts["total_launches"],
            "max_concurrent_steps_observed": run_peak_concurrency,
            "steps_succeeded": sum(records[s].state == "SUCCEEDED" for s in plan.topological_order),
            "steps_failed": sum(records[s].state == "FAILED" for s in plan.topological_order),
            "steps_blocked": sum(records[s].state == "BLOCKED" for s in plan.topological_order),
            "steps_skipped": sum(records[s].state == "SKIPPED" for s in plan.topological_order),
            "steps_cancelled": sum(records[s].state == "CANCELLED" for s in plan.topological_order),
            "steps_incomplete": sum(records[s].state == "INCOMPLETE" for s in plan.topological_order),
            "provider_usage": "unavailable",
        })

        return WorkflowRunResult(
            run_id=run_id,
            workflow_id=workflow.workflow_id,
            workflow_version=workflow.version,
            state=terminal_state,
            state_history=tuple(state_history),
            refusal_code=None,
            refusal_message=None,
            cancel_reason=ctx.cancel_reason,
            opened_at=opened_at,
            closed_at=closed_at,
            output=final_output,
            steps=ordered_steps,
            topological_order=plan.topological_order,
            measurements=measurements,
            events=ctx.snapshot_events(),
            plan_digest=plan.plan_digest,
            host_id=self.host_id,
        )

    @staticmethod
    def _classify_non_cancelled_outcome(
        plan: CompiledWorkflowPlan,
        records: dict[str, StepExecutionRecord],
    ) -> str:
        states = [records[sid].state for sid in plan.topological_order]
        any_failed_or_blocked = any(st in ("FAILED", "BLOCKED") for st in states)
        any_succeeded = any(st == "SUCCEEDED" for st in states)
        any_incomplete_evidence = any(records[sid].incomplete_evidence for sid in plan.topological_order)
        output_succeeded = records[plan.workflow.output_step_id].state == "SUCCEEDED"

        if output_succeeded and not any_failed_or_blocked and not any_incomplete_evidence:
            return "SUCCEEDED"
        if any_succeeded:
            return "PARTIAL"
        return "FAILED"
