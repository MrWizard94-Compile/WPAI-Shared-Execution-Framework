"""Centralized authorization policy, target scopes, capability unions, and layered resource governance."""

from __future__ import annotations

from dataclasses import dataclass, field
import math
from pathlib import Path
import re
from types import MappingProxyType
from typing import Any

from execution_backends import BackendRefusalError
from execution_contracts import (
    CAPABILITY_RE,
    CONTROL_CLASSIFICATIONS,
    DATA_CLASSES,
    EXCLUDED_TRUST_CLASSES,
    OPERATION_ID_RE,
    TARGET_SCOPE_RE,
    TRUST_CLASSES,
)


POLICY_ID_RE = re.compile(r"[a-z][a-z0-9_.-]*[a-z0-9]\Z")

APPROVED_READ_ONLY_CAPABILITIES = frozenset({
    "transform.pure",
    "evidence.project",
    "local.fs.read",
    "local.git.read",
    "git.read.trackforge",
    "remote.github.read",
    "github.read.trackforge",
    "process.git.exec",
    "process.gh.exec",
    "process.python_helper.exec",
})

PROHIBITED_MUTATION_PREFIXES = (
    "write.",
    "local.fs.write",
    "local.git.write",
    "remote.github.write",
    "delete.",
    "mutate.",
    "admin.",
    "process.shell",
    "network.arbitrary",
    "code.dynamic",
)

ENFORCED_CONTROL_LEVELS = frozenset({
    "hard_enforced_os_or_backend",
    "enforced_host_mediated",
})


class PolicyViolationError(ValueError):
    """Raised during policy preflight when authority, target, trust, or budget rules reject a request."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True)
class TargetDescriptor:
    """Trusted, host-configured, strictly read-only target definition."""

    target_id: str
    description: str
    local_root: Path | None = None
    remote_repo: str | None = None
    remote_repo_id: int | None = None
    data_class: str = "private_repo_metadata"
    read_only: bool = True

    def __post_init__(self) -> None:
        if type(self.target_id) is not str or not TARGET_SCOPE_RE.fullmatch(self.target_id):
            raise PolicyViolationError("invalid_target_scope", f"Invalid target_id: {self.target_id!r}")
        if type(self.description) is not str or not self.description.strip() or len(self.description) > 512:
            raise PolicyViolationError("invalid_target_scope", "Target description must be non-empty bounded text")
        if self.local_root is not None and not isinstance(self.local_root, Path):
            raise PolicyViolationError("invalid_target_scope", "local_root must be a Path or None")
        if self.data_class not in DATA_CLASSES:
            raise PolicyViolationError("invalid_data_class", f"Invalid target data_class: {self.data_class!r}")
        if self.read_only is not True:
            raise PolicyViolationError("write_authority_prohibited", "Stage 2 targets must be strictly read_only=True")

    def public_metadata(self) -> dict[str, Any]:
        return {
            "target_id": self.target_id,
            "description": self.description,
            "has_local_root": self.local_root is not None,
            "remote_repo": self.remote_repo,
            "remote_repo_id": self.remote_repo_id,
            "data_class": self.data_class,
            "read_only": self.read_only,
        }


class TargetRegistry:
    """Sealed host registry of approved fixed targets. Never accepts caller-supplied paths or URLs."""

    def __init__(self, targets: tuple[TargetDescriptor, ...] = (), *, seal: bool = False):
        self._targets: dict[str, TargetDescriptor] = {}
        self._sealed = False
        for target in targets:
            self.register(target)
        if seal:
            self.seal()

    @property
    def is_sealed(self) -> bool:
        return self._sealed

    def seal(self) -> None:
        self._sealed = True

    def register(self, target: TargetDescriptor) -> None:
        if self._sealed:
            raise PolicyViolationError("target_registry_sealed", "Cannot register target on a sealed TargetRegistry")
        if type(target) is not TargetDescriptor:
            raise PolicyViolationError("invalid_target_scope", "Expected a TargetDescriptor")
        if target.target_id in self._targets:
            raise PolicyViolationError("duplicate_target_id", f"Duplicate target_id: {target.target_id!r}")
        self._targets[target.target_id] = target

    def resolve(self, target_id: str) -> TargetDescriptor:
        if type(target_id) is not str or target_id not in self._targets:
            raise PolicyViolationError("denied_target", f"Target {target_id!r} is not registered on this host")
        return self._targets[target_id]

    def catalog(self) -> tuple[dict[str, Any], ...]:
        return tuple(self._targets[tid].public_metadata() for tid in sorted(self._targets))


@dataclass(frozen=True)
class HostResourceCeilings:
    """Process-local ceilings for one ExecutionHost instance (never machine-wide cross-process limits)."""

    max_active_runs: int = 1
    max_active_steps: int = 6
    max_owned_subprocesses: int = 64
    max_result_bytes: int = 96 * 1024
    scope: str = "process_local_execution_host_instance"

    def __post_init__(self) -> None:
        if type(self.max_active_runs) is not int or not 1 <= self.max_active_runs <= 32:
            raise ValueError("max_active_runs must be between 1 and 32")
        if type(self.max_active_steps) is not int or not 1 <= self.max_active_steps <= 32:
            raise ValueError("max_active_steps must be between 1 and 32")
        if type(self.max_owned_subprocesses) is not int or not 0 <= self.max_owned_subprocesses <= 256:
            raise ValueError("max_owned_subprocesses must be between 0 and 256")
        if type(self.max_result_bytes) is not int or not 1024 <= self.max_result_bytes <= 512 * 1024:
            raise ValueError("max_result_bytes must be between 1024 and 524288")
        if self.scope != "process_local_execution_host_instance":
            raise ValueError("Host ceilings must declare process_local_execution_host_instance scope")

    def public_metadata(self) -> dict[str, Any]:
        return {
            "scope": self.scope,
            "cross_process_machine_wide": False,
            "max_active_runs": self.max_active_runs,
            "max_active_steps": self.max_active_steps,
            "max_owned_subprocesses": self.max_owned_subprocesses,
            "max_result_bytes": self.max_result_bytes,
        }


@dataclass(frozen=True)
class PolicyProfile:
    """Named caller authorization profile constraining discovery, composition, targets, and budgets."""

    profile_id: str
    description: str
    allowed_capabilities: frozenset[str]
    allowed_targets: frozenset[str]
    allowed_data_classes: frozenset[str]
    allowed_trust_classes: frozenset[str]
    allowed_workflows: frozenset[str] | None = None
    allowed_public_tools: frozenset[str] | None = None
    allowed_operations: frozenset[str] | None = None
    allow_declarative_plans: bool = False
    max_workflow_deadline_seconds: float = 24.0
    max_workflow_active_steps: int = 6
    max_workflow_subprocesses: int = 64
    max_result_bytes: int = 96 * 1024
    required_hard_controls: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if type(self.profile_id) is not str or not POLICY_ID_RE.fullmatch(self.profile_id):
            raise PolicyViolationError("invalid_policy", f"Invalid policy profile_id: {self.profile_id!r}")
        if type(self.description) is not str or not self.description.strip():
            raise PolicyViolationError("invalid_policy", "Policy description must be non-empty")
        for cap in self.allowed_capabilities:
            if is_prohibited_capability(cap):
                raise PolicyViolationError(
                    "write_authority_prohibited",
                    f"Policy profile {self.profile_id!r} cannot grant prohibited capability {cap!r}",
                )
            if not CAPABILITY_RE.fullmatch(cap):
                raise PolicyViolationError("invalid_policy", f"Invalid capability in policy: {cap!r}")
        if self.allowed_trust_classes & EXCLUDED_TRUST_CLASSES:
            raise PolicyViolationError(
                "untrusted_code_not_qualified",
                "Policy profile cannot authorize unqualified Class C untrusted third-party code",
            )
        if not self.allowed_trust_classes.issubset(TRUST_CLASSES):
            raise PolicyViolationError("unsupported_trust_class", "Policy profile contains unknown trust class")
        if not self.allowed_data_classes.issubset(DATA_CLASSES):
            raise PolicyViolationError("invalid_data_class", "Policy profile contains unknown data class")
        if (
            type(self.max_workflow_deadline_seconds) not in (int, float)
            or type(self.max_workflow_deadline_seconds) is bool
            or not math.isfinite(self.max_workflow_deadline_seconds)
            or self.max_workflow_deadline_seconds <= 0
        ):
            raise PolicyViolationError("invalid_policy", "max_workflow_deadline_seconds must be positive finite")
        for field_name in ("max_workflow_active_steps", "max_result_bytes"):
            val = getattr(self, field_name)
            if type(val) is not int or val <= 0:
                raise PolicyViolationError("invalid_policy", f"{field_name} must be a positive integer")
        if type(self.max_workflow_subprocesses) is not int or self.max_workflow_subprocesses < 0:
            raise PolicyViolationError("invalid_policy", "max_workflow_subprocesses must be a non-negative integer")

    def allows_workflow(self, workflow_id: str) -> bool:
        return self.allowed_workflows is None or workflow_id in self.allowed_workflows

    def allows_public_tool(self, tool_name: str) -> bool:
        return self.allowed_public_tools is None or tool_name in self.allowed_public_tools

    def allows_operation(self, operation_id: str) -> bool:
        return self.allowed_operations is None or operation_id in self.allowed_operations

    def public_metadata(self) -> dict[str, Any]:
        return {
            "profile_id": self.profile_id,
            "description": self.description,
            "allow_declarative_plans": self.allow_declarative_plans,
            "allowed_workflows": sorted(self.allowed_workflows) if self.allowed_workflows is not None else "*",
            "allowed_public_tools": sorted(self.allowed_public_tools) if self.allowed_public_tools is not None else "*",
            "allowed_capabilities": sorted(self.allowed_capabilities),
            "allowed_targets": sorted(self.allowed_targets),
            "allowed_data_classes": sorted(self.allowed_data_classes),
            "allowed_trust_classes": sorted(self.allowed_trust_classes),
            "budgets": {
                "max_workflow_deadline_seconds": self.max_workflow_deadline_seconds,
                "max_workflow_active_steps": self.max_workflow_active_steps,
                "max_workflow_subprocesses": self.max_workflow_subprocesses,
                "max_result_bytes": self.max_result_bytes,
            },
            "required_hard_controls": list(self.required_hard_controls),
        }


@dataclass(frozen=True)
class ComputedWorkflowScope:
    """Exact union of authority, target, data, trust, and subprocess bounds across all steps in a plan."""

    capabilities: frozenset[str]
    targets: frozenset[str]
    data_classes: frozenset[str]
    trust_classes: frozenset[str]
    access_classes: frozenset[str]
    sum_step_max_subprocesses: int
    control_summary: MappingProxyType[str, dict[str, str]] = field(default_factory=lambda: MappingProxyType({}))


def is_prohibited_capability(capability: str) -> bool:
    if type(capability) is not str:
        return True
    if any(capability == p or capability.startswith(p) for p in PROHIBITED_MUTATION_PREFIXES):
        return True
    if capability.endswith((".write", ".delete", ".mutate", ".admin")):
        return True
    return False


def build_default_target_registry(*, sef_root: Path | None = None, trackforge_root: Path | None = None) -> TargetRegistry:
    resolved_sef = (sef_root or Path(__file__).resolve().parents[2]).resolve()
    resolved_tf = trackforge_root or Path("C:/WPAI/Software/TrackForge")
    return TargetRegistry(
        (
            TargetDescriptor(
                target_id="internal",
                description="Pure in-memory workflow projection and derived reconciliation scope.",
                local_root=None,
                data_class="derived_summary",
            ),
            TargetDescriptor(
                target_id="trackforge",
                description="Fixed allowlisted TrackForge checkout and private GitHub repository.",
                local_root=resolved_tf,
                remote_repo="MrWizard94-Compile/TrackForge",
                remote_repo_id=1351477573,
                data_class="private_repo_metadata",
            ),
            TargetDescriptor(
                target_id="sef_repository",
                description="Fixed allowlisted WPAI Shared Execution Framework repository root.",
                local_root=resolved_sef,
                remote_repo="MrWizard94-Compile/WPAI-Shared-Execution-Framework",
                remote_repo_id=None,
                data_class="public_metadata",
            ),
        ),
        seal=True,
    )


W1_COMPAT_POLICY = PolicyProfile(
    profile_id="w1_compat",
    description="Default W1 compatibility profile exposing only repo_health_v1 for TrackForge.",
    allowed_workflows=frozenset({"wpai.w1.repo_health"}),
    allowed_public_tools=frozenset({"repo_health_v1"}),
    allow_declarative_plans=False,
    allowed_capabilities=frozenset({
        "local.git.read",
        "git.read.trackforge",
        "remote.github.read",
        "github.read.trackforge",
        "process.git.exec",
        "process.gh.exec",
        "transform.pure",
        "evidence.project",
    }),
    allowed_targets=frozenset({"internal", "trackforge"}),
    allowed_data_classes=frozenset({"public_metadata", "private_repo_metadata", "derived_summary"}),
    allowed_trust_classes=frozenset({"trusted_builtin_in_process", "class_a_trusted_in_process"}),
    max_workflow_deadline_seconds=24.0,
    max_workflow_active_steps=6,
    max_workflow_subprocesses=64,
    max_result_bytes=96 * 1024,
)

SEF_READONLY_V1_POLICY = PolicyProfile(
    profile_id="sef_readonly_v1",
    description="Standard provider-neutral read-only profile for approved SEF workflows and declarative plans.",
    allowed_workflows=None,
    allowed_public_tools=None,
    allow_declarative_plans=True,
    allowed_capabilities=APPROVED_READ_ONLY_CAPABILITIES,
    allowed_targets=frozenset({"internal", "trackforge", "sef_repository"}),
    allowed_data_classes=frozenset({"public_metadata", "private_repo_metadata", "derived_summary"}),
    allowed_trust_classes=frozenset({
        "trusted_builtin_in_process",
        "class_a_trusted_in_process",
        "class_b_constrained_subprocess",
    }),
    max_workflow_deadline_seconds=24.0,
    max_workflow_active_steps=6,
    max_workflow_subprocesses=64,
    max_result_bytes=96 * 1024,
)

SEF_LOCAL_OFFLINE_V1_POLICY = PolicyProfile(
    profile_id="sef_local_offline_v1",
    description="Strict offline read-only profile prohibiting remote network or GitHub CLI capabilities.",
    allowed_workflows=None,
    allowed_public_tools=None,
    allow_declarative_plans=True,
    allowed_capabilities=frozenset({
        "transform.pure",
        "evidence.project",
        "local.fs.read",
        "local.git.read",
        "git.read.trackforge",
        "process.git.exec",
        "process.python_helper.exec",
    }),
    allowed_targets=frozenset({"internal", "trackforge", "sef_repository"}),
    allowed_data_classes=frozenset({"public_metadata", "private_repo_metadata", "derived_summary"}),
    allowed_trust_classes=frozenset({
        "trusted_builtin_in_process",
        "class_a_trusted_in_process",
        "class_b_constrained_subprocess",
    }),
    max_workflow_deadline_seconds=24.0,
    max_workflow_active_steps=6,
    max_workflow_subprocesses=32,
    max_result_bytes=96 * 1024,
)

BUILTIN_POLICY_PROFILES: dict[str, PolicyProfile] = {
    p.profile_id: p
    for p in (W1_COMPAT_POLICY, SEF_READONLY_V1_POLICY, SEF_LOCAL_OFFLINE_V1_POLICY)
}


class PolicyEngine:
    """Centralized authorization and budget preflight engine shared across all adapters."""

    def __init__(
        self,
        *,
        target_registry: TargetRegistry | None = None,
        profiles: dict[str, PolicyProfile] | None = None,
    ):
        self.target_registry = target_registry or build_default_target_registry()
        self._profiles: dict[str, PolicyProfile] = dict(BUILTIN_POLICY_PROFILES)
        if profiles:
            for profile in profiles.values():
                self.register_profile(profile)

    def register_profile(self, profile: PolicyProfile) -> None:
        if type(profile) is not PolicyProfile:
            raise PolicyViolationError("invalid_policy", "Expected a PolicyProfile instance")
        self._profiles[profile.profile_id] = profile

    def resolve_profile(self, profile_or_id: str | PolicyProfile | None) -> PolicyProfile:
        if profile_or_id is None:
            return SEF_READONLY_V1_POLICY
        if type(profile_or_id) is PolicyProfile:
            return profile_or_id
        if type(profile_or_id) is str and profile_or_id in self._profiles:
            return self._profiles[profile_or_id]
        raise PolicyViolationError("unknown_policy_profile", f"Unknown policy profile: {profile_or_id!r}")

    def list_profiles(self) -> tuple[dict[str, Any], ...]:
        return tuple(self._profiles[pid].public_metadata() for pid in sorted(self._profiles))

    def compute_scope(self, descriptors_by_step: dict[str, Any], backend_registry: Any = None) -> ComputedWorkflowScope:
        caps: set[str] = set()
        targets: set[str] = set()
        data_classes: set[str] = set()
        trust_classes: set[str] = set()
        access_classes: set[str] = set()
        total_subprocs = 0
        controls_by_trust: dict[str, dict[str, str]] = {}

        for desc in descriptors_by_step.values():
            for cap in desc.capabilities:
                if is_prohibited_capability(cap):
                    raise PolicyViolationError(
                        "write_authority_prohibited",
                        f"Operation {desc.operation_id!r} requests prohibited capability {cap!r}",
                    )
                caps.add(cap)
            targets.add(desc.target_scope)
            target_desc = self.target_registry.resolve(desc.target_scope)
            data_classes.add(desc.data_class)
            data_classes.add(target_desc.data_class)
            trust_classes.add(desc.resources.trust_class)
            access_classes.add(desc.access_class)
            total_subprocs += desc.resources.max_subprocesses
            if backend_registry is not None and desc.resources.trust_class not in controls_by_trust:
                backend = backend_registry.resolve(desc.resources.trust_class)
                controls_by_trust[desc.resources.trust_class] = dict(backend.capabilities.control_classifications)

        return ComputedWorkflowScope(
            capabilities=frozenset(caps),
            targets=frozenset(targets),
            data_classes=frozenset(data_classes),
            trust_classes=frozenset(trust_classes),
            access_classes=frozenset(access_classes),
            sum_step_max_subprocesses=total_subprocs,
            control_summary=MappingProxyType(controls_by_trust),
        )

    def authorize_compiled_plan(
        self,
        plan: Any,
        *,
        policy: PolicyProfile,
        host_ceilings: HostResourceCeilings,
        backend_registry: Any = None,
        is_declarative_plan: bool = False,
        requested_hard_controls: tuple[str, ...] = (),
    ) -> ComputedWorkflowScope:
        """Enforce capability union, target scope, data class, trust class, budgets, and hard-control honesty."""
        workflow = plan.workflow
        if is_declarative_plan:
            if not policy.allow_declarative_plans:
                raise PolicyViolationError(
                    "declarative_plans_denied",
                    f"Policy profile {policy.profile_id!r} does not permit agent-authored declarative plans",
                )
        else:
            if not policy.allows_workflow(workflow.workflow_id):
                raise PolicyViolationError(
                    "unauthorized_workflow",
                    f"Policy profile {policy.profile_id!r} does not authorize workflow {workflow.workflow_id!r}",
                )

        for sid, desc in plan.descriptors.items():
            if not policy.allows_operation(desc.operation_id):
                raise PolicyViolationError(
                    "unauthorized_operation",
                    f"Step {sid!r} operation {desc.operation_id!r} denied by policy {policy.profile_id!r}",
                )

        scope = self.compute_scope(plan.descriptors, backend_registry=backend_registry)

        # Verify declared workflow targets exist in TargetRegistry and are allowed by caller policy.
        for wf_target in workflow.allowed_targets:
            target_desc = self.target_registry.resolve(wf_target)
            if wf_target not in policy.allowed_targets:
                raise PolicyViolationError(
                    "denied_target",
                    f"Workflow target {wf_target!r} denied by policy {policy.profile_id!r}",
                )
            if target_desc.data_class not in policy.allowed_data_classes:
                raise PolicyViolationError(
                    "denied_data_class",
                    f"Target {wf_target!r} data_class {target_desc.data_class!r} denied by policy {policy.profile_id!r}",
                )

        missing_caps = scope.capabilities - policy.allowed_capabilities
        if missing_caps:
            raise PolicyViolationError(
                "missing_capability",
                f"Policy {policy.profile_id!r} denies capabilities {sorted(missing_caps)}",
            )

        denied_targets = scope.targets - (policy.allowed_targets | {"internal"})
        if denied_targets:
            raise PolicyViolationError(
                "denied_target",
                f"Policy {policy.profile_id!r} denies step targets {sorted(denied_targets)}",
            )

        denied_data = scope.data_classes - policy.allowed_data_classes
        if denied_data:
            raise PolicyViolationError(
                "denied_data_class",
                f"Policy {policy.profile_id!r} denies data classes {sorted(denied_data)}",
            )

        if scope.trust_classes & EXCLUDED_TRUST_CLASSES:
            raise PolicyViolationError(
                "untrusted_code_not_qualified",
                "Class C untrusted third-party operations remain NO-GO",
            )
        denied_trust = scope.trust_classes - policy.allowed_trust_classes
        if denied_trust:
            raise PolicyViolationError(
                "denied_trust_class",
                f"Policy {policy.profile_id!r} denies trust classes {sorted(denied_trust)}",
            )

        # Three-layer budget governance: workflow <= policy <= host_ceilings.
        budget = workflow.budget
        if budget.deadline_seconds > policy.max_workflow_deadline_seconds:
            raise PolicyViolationError(
                "budget_exceeds_policy",
                f"Workflow deadline ({budget.deadline_seconds}s) exceeds policy limit ({policy.max_workflow_deadline_seconds}s)",
            )
        if budget.max_active_steps > min(policy.max_workflow_active_steps, host_ceilings.max_active_steps):
            raise PolicyViolationError(
                "budget_exceeds_ceiling",
                f"Workflow max_active_steps ({budget.max_active_steps}) exceeds allowed ceiling",
            )
        if budget.max_subprocesses > min(policy.max_workflow_subprocesses, host_ceilings.max_owned_subprocesses):
            raise PolicyViolationError(
                "budget_exceeds_ceiling",
                f"Workflow max_subprocesses ({budget.max_subprocesses}) exceeds allowed ceiling",
            )
        if budget.max_result_bytes > min(policy.max_result_bytes, host_ceilings.max_result_bytes):
            raise PolicyViolationError(
                "budget_exceeds_ceiling",
                f"Workflow max_result_bytes ({budget.max_result_bytes}) exceeds allowed ceiling",
            )

        # Honest enforcement check: refuse any required hard control that a step's backend cannot enforce.
        all_required_hard = tuple(dict.fromkeys((*policy.required_hard_controls, *requested_hard_controls)))
        if all_required_hard and backend_registry is not None:
            for sid, desc in plan.descriptors.items():
                backend = backend_registry.resolve(desc.resources.trust_class)
                classifications = backend.capabilities.control_classifications
                for control_name in all_required_hard:
                    level = classifications.get(control_name, "unavailable")
                    if level not in ENFORCED_CONTROL_LEVELS:
                        raise PolicyViolationError(
                            "unsupported_hard_control",
                            f"Step {sid!r} backend {backend.capabilities.backend_id!r} classifies "
                            f"required hard control {control_name!r} as {level!r}",
                        )

        return scope

    def can_discover_workflow(
        self,
        plan: Any,
        *,
        public_name: str,
        policy: PolicyProfile,
        host_ceilings: HostResourceCeilings,
        backend_registry: Any = None,
    ) -> bool:
        if not policy.allows_public_tool(public_name):
            return False
        try:
            self.authorize_compiled_plan(
                plan,
                policy=policy,
                host_ceilings=host_ceilings,
                backend_registry=backend_registry,
                is_declarative_plan=False,
            )
            return True
        except (PolicyViolationError, BackendRefusalError):
            # Discovery filters unavailable backends; it does not admit execution.
            return False
