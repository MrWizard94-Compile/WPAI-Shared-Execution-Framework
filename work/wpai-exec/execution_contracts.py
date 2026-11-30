"""Versioned operation contracts, bounded JSON validation, and static operation registry."""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
import json
import math
import re
from typing import Any, Callable


OPERATION_ID_RE = re.compile(r"[a-z][a-z0-9_.]*[a-z0-9]\Z")
SEMVER_RE = re.compile(r"(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)\Z")
CAPABILITY_RE = re.compile(r"[a-z][a-z0-9_.-]*[a-z0-9]\Z")
TARGET_SCOPE_RE = re.compile(r"[a-z][a-z0-9_.-]*[a-z0-9]\Z")

ACCESS_CLASSES = frozenset({
    "pure_transform",
    "read_only_local",
    "read_only_remote",
    "read_only_hybrid",
})
TRUST_CLASSES = frozenset({
    "trusted_builtin_in_process",
    "class_a_trusted_in_process",
    "class_b_constrained_subprocess",
})
EXCLUDED_TRUST_CLASSES = frozenset({
    "class_c_untrusted_third_party",
    "untrusted_third_party",
})
ENFORCEMENT_MODES = frozenset({
    "cooperative_in_process",
    "cooperative_in_process_with_os_bounded_subprocess",
    "hard_enforced_os_subprocess",
})
CONTROL_CLASSIFICATIONS = frozenset({
    "hard_enforced_os_or_backend",
    "enforced_host_mediated",
    "cooperative_operation",
    "observed_not_enforced",
    "unavailable",
})
DATA_CLASSES = frozenset({
    "public_metadata",
    "private_repo_metadata",
    "derived_summary",
})
ERROR_BEHAVIORS = frozenset({
    "prerequisite_gate",
    "fact_disposition",
    "strict_fail",
})
CANCELLATION_BEHAVIORS = frozenset({
    "cooperative_check",
    "cooperative_context_and_subprocess_kill",
    "os_job_tree_kill",
})
EVIDENCE_BEHAVIORS = frozenset({
    "emits_provenance_fact",
    "derived_projection",
})

PRIMITIVE_SCHEMA_TYPES = frozenset({
    "object",
    "array",
    "string",
    "integer",
    "number",
    "boolean",
    "null",
    "json_value",
})
SCHEMA_KEYWORDS = frozenset({
    "type",
    "properties",
    "required",
    "additionalProperties",
    "propertyValueSchema",
    "items",
    "minItems",
    "maxItems",
    "minLength",
    "maxLength",
    "pattern",
    "enum",
    "const",
    "minimum",
    "maximum",
    "anyOf",
    "description",
})


class ContractValidationError(ValueError):
    """Raised when a schema, JSON payload, or contract bound is violated."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


class RegistryError(ValueError):
    """Raised when operation registration or exact-version resolution fails."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True)
class SerializationBounds:
    """Explicit bounds for JSON-compatible inputs, outputs, and intermediate values."""

    max_bytes: int = 96 * 1024
    max_depth: int = 16
    max_collection_items: int = 256
    max_string_length: int = 65536
    max_key_length: int = 128

    def __post_init__(self) -> None:
        for field_name in (
            "max_bytes",
            "max_depth",
            "max_collection_items",
            "max_string_length",
            "max_key_length",
        ):
            value = getattr(self, field_name)
            if type(value) is not int or value <= 0:
                raise ContractValidationError(
                    "invalid_bounds",
                    f"{field_name} must be a positive integer",
                )


DEFAULT_BOUNDS = SerializationBounds()


@dataclass(frozen=True)
class ResourceBounds:
    """Declared per-operation resource requirements and honesty metadata."""

    max_input_bytes: int = 16 * 1024
    max_output_bytes: int = 96 * 1024
    max_duration_seconds: float = 4.0
    max_subprocesses: int = 0
    trust_class: str = "trusted_builtin_in_process"
    enforcement_mode: str = "cooperative_in_process"

    def __post_init__(self) -> None:
        if type(self.max_input_bytes) is not int or self.max_input_bytes <= 0 or self.max_input_bytes > 512 * 1024:
            raise ContractValidationError("invalid_resource_bounds", "max_input_bytes out of bounds")
        if type(self.max_output_bytes) is not int or self.max_output_bytes <= 0 or self.max_output_bytes > 512 * 1024:
            raise ContractValidationError("invalid_resource_bounds", "max_output_bytes out of bounds")
        if type(self.max_duration_seconds) not in (int, float) or not math.isfinite(self.max_duration_seconds) or self.max_duration_seconds <= 0:
            raise ContractValidationError("invalid_resource_bounds", "max_duration_seconds must be positive and finite")
        if type(self.max_subprocesses) is not int or self.max_subprocesses < 0 or self.max_subprocesses > 64:
            raise ContractValidationError("invalid_resource_bounds", "max_subprocesses out of bounds")
        if self.trust_class not in TRUST_CLASSES:
            raise ContractValidationError("unsupported_trust_class", f"Unsupported trust class: {self.trust_class!r}")
        if self.enforcement_mode not in ENFORCEMENT_MODES:
            raise ContractValidationError("invalid_enforcement_mode", f"Invalid enforcement mode: {self.enforcement_mode!r}")
        if self.max_subprocesses > 0 and self.enforcement_mode not in (
            "cooperative_in_process_with_os_bounded_subprocess",
            "hard_enforced_os_subprocess",
        ):
            raise ContractValidationError(
                "invalid_enforcement_mode",
                "Subprocess-capable operations must declare an OS-bounded subprocess enforcement mode",
            )
        if self.trust_class == "class_b_constrained_subprocess" and (
            self.max_subprocesses <= 0 or self.enforcement_mode != "hard_enforced_os_subprocess"
        ):
            raise ContractValidationError(
                "invalid_enforcement_mode",
                "Class B constrained subprocess operations must declare max_subprocesses>=1 and hard_enforced_os_subprocess",
            )


def _unique_json_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ContractValidationError("duplicate_json_key", f"Duplicate JSON object key: {key!r}")
        result[key] = value
    return result


def _reject_nonfinite_constant(token: str) -> Any:
    raise ContractValidationError("nonfinite_number", f"Non-finite JSON constant rejected: {token!r}")


def validate_json_value(
    value: Any,
    bounds: SerializationBounds = DEFAULT_BOUNDS,
    *,
    _depth: int = 0,
    _active_ids: set[int] | None = None,
) -> None:
    """Verify `value` uses only strict JSON-compatible types within explicit bounds."""
    if _depth > bounds.max_depth:
        raise ContractValidationError("max_depth_exceeded", f"Nesting depth exceeds {bounds.max_depth}")
    val_type = type(value)
    if value is None or val_type is bool or val_type is int:
        return
    if val_type is float:
        if not math.isfinite(value):
            raise ContractValidationError("nonfinite_number", "Floating-point value must be finite")
        return
    if val_type is str:
        if len(value) > bounds.max_string_length:
            raise ContractValidationError(
                "max_string_length_exceeded",
                f"String length {len(value)} exceeds {bounds.max_string_length}",
            )
        return
    active = set() if _active_ids is None else _active_ids
    obj_id = id(value)
    if obj_id in active:
        raise ContractValidationError("cyclic_value", "Cyclic container reference rejected")
    if val_type is list:
        if len(value) > bounds.max_collection_items:
            raise ContractValidationError(
                "max_collection_items_exceeded",
                f"Array length {len(value)} exceeds {bounds.max_collection_items}",
            )
        active.add(obj_id)
        try:
            for item in value:
                validate_json_value(item, bounds, _depth=_depth + 1, _active_ids=active)
        finally:
            active.remove(obj_id)
        return
    if val_type is dict:
        if len(value) > bounds.max_collection_items:
            raise ContractValidationError(
                "max_collection_items_exceeded",
                f"Object member count {len(value)} exceeds {bounds.max_collection_items}",
            )
        active.add(obj_id)
        try:
            for key, item in value.items():
                if type(key) is not str:
                    raise ContractValidationError("non_string_key", "JSON object keys must be strings")
                if not key or len(key) > bounds.max_key_length:
                    raise ContractValidationError(
                        "invalid_key_length",
                        f"Object key length must be between 1 and {bounds.max_key_length}",
                    )
                validate_json_value(item, bounds, _depth=_depth + 1, _active_ids=active)
        finally:
            active.remove(obj_id)
        return
    raise ContractValidationError("unsupported_value_type", f"Unsupported non-JSON type: {val_type.__name__}")


def serialize_bounded_json(value: Any, bounds: SerializationBounds = DEFAULT_BOUNDS) -> str:
    """Validate and deterministically serialize a JSON-compatible value within byte bounds."""
    validate_json_value(value, bounds)
    try:
        encoded = json.dumps(value, ensure_ascii=True, separators=(",", ":"), allow_nan=False)
    except (TypeError, ValueError, RecursionError) as exc:
        raise ContractValidationError("serialization_error", "Value could not be serialized to strict JSON") from exc
    if len(encoded) > bounds.max_bytes:
        raise ContractValidationError(
            "max_bytes_exceeded",
            f"Serialized JSON length {len(encoded)} exceeds {bounds.max_bytes} bytes",
        )
    return encoded


def parse_bounded_json(raw: str | bytes, bounds: SerializationBounds = DEFAULT_BOUNDS) -> Any:
    """Parse UTF-8 JSON rejecting duplicate keys, non-finite constants, and oversized/deep inputs."""
    if isinstance(raw, bytes):
        if len(raw) > bounds.max_bytes:
            raise ContractValidationError("max_bytes_exceeded", f"Input exceeds {bounds.max_bytes} bytes")
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise ContractValidationError("invalid_utf8", "Input is not valid UTF-8") from exc
    elif type(raw) is str:
        if len(raw.encode("utf-8", errors="surrogatepass")) > bounds.max_bytes:
            raise ContractValidationError("max_bytes_exceeded", f"Input exceeds {bounds.max_bytes} bytes")
        text = raw
    else:
        raise ContractValidationError("invalid_json_source", "Raw JSON input must be str or bytes")
    try:
        parsed = json.loads(
            text,
            object_pairs_hook=_unique_json_pairs,
            parse_constant=_reject_nonfinite_constant,
        )
    except ContractValidationError:
        raise
    except (ValueError, RecursionError) as exc:
        raise ContractValidationError("invalid_json", "Invalid JSON input") from exc
    validate_json_value(parsed, bounds)
    return parsed


def validate_schema_definition(schema: Any, *, require_closed_root_object: bool = False, _depth: int = 0) -> None:
    """Validate that a schema definition belongs to the supported closed JSON schema subset."""
    if _depth > 16:
        raise ContractValidationError("invalid_schema", "Schema nesting depth limit exceeded")
    if type(schema) is not dict or not schema:
        raise ContractValidationError("invalid_schema", "Schema must be a non-empty dict")
    unknown = set(schema) - SCHEMA_KEYWORDS
    if unknown:
        raise ContractValidationError("invalid_schema", f"Unsupported schema keywords: {sorted(unknown)}")
    if "anyOf" in schema:
        if require_closed_root_object:
            raise ContractValidationError("invalid_schema", "Root contract schema must be a closed object")
        variants = schema["anyOf"]
        if type(variants) is not list or len(variants) < 2 or len(variants) > 8:
            raise ContractValidationError("invalid_schema", "anyOf must be a list of 2..8 subschemas")
        for sub in variants:
            validate_schema_definition(sub, _depth=_depth + 1)
        return

    declared = schema.get("type")
    if type(declared) is str:
        allowed_types = (declared,)
    elif type(declared) is list and declared and all(type(item) is str for item in declared):
        if len(set(declared)) != len(declared):
            raise ContractValidationError("invalid_schema", "Duplicate type names in union")
        allowed_types = tuple(declared)
    else:
        raise ContractValidationError("invalid_schema", "Schema must declare a valid 'type'")

    for item in allowed_types:
        if item not in PRIMITIVE_SCHEMA_TYPES:
            raise ContractValidationError("invalid_schema", f"Unknown schema type: {item!r}")
    if "json_value" in allowed_types and len(allowed_types) > 1:
        raise ContractValidationError("invalid_schema", "'json_value' cannot be combined in a type union")

    if require_closed_root_object:
        if allowed_types != ("object",) or schema.get("additionalProperties") is not False or "propertyValueSchema" in schema:
            raise ContractValidationError(
                "invalid_schema",
                "Root input/output schema must be a closed object with additionalProperties=False",
            )

    if "object" in allowed_types:
        addl = schema.get("additionalProperties")
        if addl is not False:
            raise ContractValidationError("invalid_schema", "Object schemas must set additionalProperties=False")
        props = schema.get("properties", {})
        if type(props) is not dict or any(type(k) is not str or not k for k in props):
            raise ContractValidationError("invalid_schema", "'properties' must map non-empty strings to schemas")
        for prop_schema in props.values():
            validate_schema_definition(prop_schema, _depth=_depth + 1)
        req = schema.get("required", [])
        if type(req) is not list or any(type(k) is not str for k in req) or len(set(req)) != len(req):
            raise ContractValidationError("invalid_schema", "'required' must be a list of unique property names")
        if not set(req).issubset(props):
            raise ContractValidationError("invalid_schema", "'required' names must exist in 'properties'")
        if "propertyValueSchema" in schema:
            if props or req:
                raise ContractValidationError(
                    "invalid_schema",
                    "propertyValueSchema cannot be combined with fixed properties",
                )
            validate_schema_definition(schema["propertyValueSchema"], _depth=_depth + 1)

    if "array" in allowed_types:
        if "items" not in schema:
            raise ContractValidationError("invalid_schema", "Array schemas must declare 'items'")
        validate_schema_definition(schema["items"], _depth=_depth + 1)
        for bound_key in ("minItems", "maxItems"):
            if bound_key in schema and (type(schema[bound_key]) is not int or schema[bound_key] < 0):
                raise ContractValidationError("invalid_schema", f"{bound_key} must be a non-negative integer")

    if "pattern" in schema:
        if type(schema["pattern"]) is not str:
            raise ContractValidationError("invalid_schema", "'pattern' must be a string")
        try:
            re.compile(schema["pattern"])
        except re.error as exc:
            raise ContractValidationError("invalid_schema", f"Invalid regex pattern: {exc}") from exc

    for len_key in ("minLength", "maxLength"):
        if len_key in schema and (type(schema[len_key]) is not int or schema[len_key] < 0):
            raise ContractValidationError("invalid_schema", f"{len_key} must be a non-negative integer")

    for num_key in ("minimum", "maximum"):
        if num_key in schema and (
            type(schema[num_key]) not in (int, float)
            or type(schema[num_key]) is bool
            or not math.isfinite(schema[num_key])
        ):
            raise ContractValidationError("invalid_schema", f"{num_key} must be a finite number")

    if "enum" in schema:
        enum_vals = schema["enum"]
        if type(enum_vals) is not list or not enum_vals:
            raise ContractValidationError("invalid_schema", "'enum' must be a non-empty list")
        for item in enum_vals:
            validate_json_value(item)
    if "const" in schema:
        validate_json_value(schema["const"])


def _matches_primitive_type(value: Any, expected: str) -> bool:
    val_type = type(value)
    if expected == "json_value":
        return True
    if expected == "null":
        return value is None
    if expected == "boolean":
        return val_type is bool
    if expected == "integer":
        return val_type is int
    if expected == "number":
        return val_type in (int, float) and (val_type is int or math.isfinite(value))
    if expected == "string":
        return val_type is str
    if expected == "array":
        return val_type is list
    if expected == "object":
        return val_type is dict
    return False


def _exact_json_equal(left: Any, right: Any) -> bool:
    if type(left) is not type(right):
        return False
    if type(left) is dict:
        return left.keys() == right.keys() and all(_exact_json_equal(left[k], right[k]) for k in left)
    if type(left) is list:
        return len(left) == len(right) and all(_exact_json_equal(a, b) for a, b in zip(left, right))
    return left == right


def validate_against_schema(
    value: Any,
    schema: dict[str, Any],
    *,
    bounds: SerializationBounds = DEFAULT_BOUNDS,
    path: str = "$",
    _root: bool = True,
) -> None:
    """Validate `value` against a validated closed schema and serialization bounds."""
    if _root:
        serialize_bounded_json(value, bounds)

    if "anyOf" in schema:
        for variant in schema["anyOf"]:
            try:
                validate_against_schema(value, variant, bounds=bounds, path=path, _root=False)
                return
            except ContractValidationError:
                continue
        raise ContractValidationError("schema_mismatch", f"{path}: value did not match anyOf variants")

    declared = schema["type"]
    allowed_types = (declared,) if type(declared) is str else tuple(declared)
    if not any(_matches_primitive_type(value, item) for item in allowed_types):
        raise ContractValidationError(
            "type_mismatch",
            f"{path}: expected {allowed_types}, got {type(value).__name__}",
        )

    if "const" in schema and not _exact_json_equal(value, schema["const"]):
        raise ContractValidationError("const_mismatch", f"{path}: value does not match const")

    if "enum" in schema and not any(_exact_json_equal(value, candidate) for candidate in schema["enum"]):
        raise ContractValidationError("enum_mismatch", f"{path}: value not in allowed enum")

    val_type = type(value)
    if val_type is str:
        if "minLength" in schema and len(value) < schema["minLength"]:
            raise ContractValidationError("string_too_short", f"{path}: string shorter than {schema['minLength']}")
        if "maxLength" in schema and len(value) > schema["maxLength"]:
            raise ContractValidationError("string_too_long", f"{path}: string longer than {schema['maxLength']}")
        if "pattern" in schema and not re.fullmatch(schema["pattern"], value):
            raise ContractValidationError("pattern_mismatch", f"{path}: string does not match pattern")
    elif val_type in (int, float):
        if "minimum" in schema and value < schema["minimum"]:
            raise ContractValidationError("number_too_small", f"{path}: value below minimum {schema['minimum']}")
        if "maximum" in schema and value > schema["maximum"]:
            raise ContractValidationError("number_too_large", f"{path}: value above maximum {schema['maximum']}")
    elif val_type is list and "array" in allowed_types:
        if "minItems" in schema and len(value) < schema["minItems"]:
            raise ContractValidationError("too_few_items", f"{path}: fewer than {schema['minItems']} items")
        if "maxItems" in schema and len(value) > schema["maxItems"]:
            raise ContractValidationError("too_many_items", f"{path}: more than {schema['maxItems']} items")
        item_schema = schema["items"]
        for idx, item in enumerate(value):
            validate_against_schema(item, item_schema, bounds=bounds, path=f"{path}[{idx}]", _root=False)
    elif val_type is dict and "object" in allowed_types:
        if "propertyValueSchema" in schema:
            val_schema = schema["propertyValueSchema"]
            for key, item in value.items():
                validate_against_schema(item, val_schema, bounds=bounds, path=f"{path}.{key}", _root=False)
            return
        props = schema.get("properties", {})
        required = schema.get("required", [])
        missing = [key for key in required if key not in value]
        if missing:
            raise ContractValidationError("missing_required_field", f"{path}: missing required {missing}")
        unknown = [key for key in value if key not in props]
        if unknown:
            raise ContractValidationError("unknown_field", f"{path}: unknown fields {unknown} rejected")
        for key, item in value.items():
            validate_against_schema(item, props[key], bounds=bounds, path=f"{path}.{key}", _root=False)


def schema_types(schema: dict[str, Any]) -> frozenset[str]:
    """Return the set of primitive JSON types accepted by `schema` for static preflight checks."""
    if "anyOf" in schema:
        merged: set[str] = set()
        for sub in schema["anyOf"]:
            merged.update(schema_types(sub))
        return frozenset(merged)
    declared = schema["type"]
    if declared == "json_value":
        return PRIMITIVE_SCHEMA_TYPES - {"json_value"}
    if type(declared) is str:
        types = {declared}
    else:
        types = set(declared)
    if "integer" in types:
        types.add("integer")
    return frozenset(types)


def schemas_type_compatible(
    source_schema: dict[str, Any],
    target_schema: dict[str, Any],
    *,
    allow_null: bool = False,
    narrow_null: bool = False,
) -> bool:
    """Check whether values produced by `source_schema` can satisfy `target_schema` statically."""
    if target_schema.get("type") == "json_value":
        return True
    src = set(schema_types(source_schema))
    if narrow_null:
        src.discard("null")
        if not src:
            return False
    if allow_null:
        src.add("null")
    dst = set(schema_types(target_schema))
    if "number" in dst and "integer" in src:
        dst.add("integer")
    if not src.issubset(dst):
        return False
    return True


@dataclass(frozen=True)
class OperationDescriptor:
    """Explicit, versioned, closed contract for one built-in SEF operation."""

    operation_id: str
    version: str
    description: str
    input_schema: dict[str, Any]
    output_schema: dict[str, Any]
    access_class: str
    capabilities: tuple[str, ...]
    target_scope: str
    resources: ResourceBounds
    handler: Callable[[Any, dict[str, Any]], dict[str, Any]]
    error_behavior: str
    cancellation_behavior: str
    evidence_behavior: str
    data_class: str = "private_repo_metadata"

    def __post_init__(self) -> None:
        if type(self.operation_id) is not str or len(self.operation_id) > 128 or not OPERATION_ID_RE.fullmatch(self.operation_id):
            raise ContractValidationError("invalid_operation_id", f"Invalid operation_id: {self.operation_id!r}")
        if type(self.version) is not str or not SEMVER_RE.fullmatch(self.version):
            raise ContractValidationError("invalid_operation_version", f"Invalid exact SemVer version: {self.version!r}")
        if type(self.description) is not str or not self.description.strip() or len(self.description) > 1024:
            raise ContractValidationError("invalid_description", "Operation description must be non-empty bounded text")
        validate_schema_definition(self.input_schema, require_closed_root_object=True)
        validate_schema_definition(self.output_schema, require_closed_root_object=True)
        if self.access_class not in ACCESS_CLASSES:
            raise ContractValidationError("invalid_access_class", f"Invalid access_class: {self.access_class!r}")
        if self.data_class not in DATA_CLASSES:
            raise ContractValidationError("invalid_data_class", f"Invalid data_class: {self.data_class!r}")
        if (
            type(self.capabilities) is not tuple
            or not self.capabilities
            or len(set(self.capabilities)) != len(self.capabilities)
            or any(type(cap) is not str or len(cap) > 128 or not CAPABILITY_RE.fullmatch(cap) for cap in self.capabilities)
        ):
            raise ContractValidationError("invalid_capabilities", "Capabilities must be a non-empty tuple of unique valid IDs")
        if type(self.target_scope) is not str or len(self.target_scope) > 128 or not TARGET_SCOPE_RE.fullmatch(self.target_scope):
            raise ContractValidationError("invalid_target_scope", f"Invalid target_scope: {self.target_scope!r}")
        if type(self.resources) is not ResourceBounds:
            raise ContractValidationError("invalid_resources", "resources must be a ResourceBounds instance")
        if not callable(self.handler):
            raise ContractValidationError("invalid_handler", "Operation handler must be callable")
        if self.error_behavior not in ERROR_BEHAVIORS:
            raise ContractValidationError("invalid_error_behavior", f"Invalid error_behavior: {self.error_behavior!r}")
        if self.cancellation_behavior not in CANCELLATION_BEHAVIORS:
            raise ContractValidationError("invalid_cancellation_behavior", f"Invalid cancellation_behavior: {self.cancellation_behavior!r}")
        if self.evidence_behavior not in EVIDENCE_BEHAVIORS:
            raise ContractValidationError("invalid_evidence_behavior", f"Invalid evidence_behavior: {self.evidence_behavior!r}")
        object.__setattr__(self, "input_schema", deepcopy(self.input_schema))
        object.__setattr__(self, "output_schema", deepcopy(self.output_schema))

    def public_metadata(self) -> dict[str, Any]:
        """Return a detached, JSON-serializable metadata view without exposing the callable handler."""
        return {
            "operation_id": self.operation_id,
            "version": self.version,
            "description": self.description,
            "input_schema": deepcopy(self.input_schema),
            "output_schema": deepcopy(self.output_schema),
            "access_class": self.access_class,
            "data_class": self.data_class,
            "capabilities": list(self.capabilities),
            "target_scope": self.target_scope,
            "resources": {
                "max_input_bytes": self.resources.max_input_bytes,
                "max_output_bytes": self.resources.max_output_bytes,
                "max_duration_seconds": self.resources.max_duration_seconds,
                "max_subprocesses": self.resources.max_subprocesses,
                "trust_class": self.resources.trust_class,
                "enforcement_mode": self.resources.enforcement_mode,
            },
            "error_behavior": self.error_behavior,
            "cancellation_behavior": self.cancellation_behavior,
            "evidence_behavior": self.evidence_behavior,
        }


class OperationRegistry:
    """Trusted, statically populated registry of reviewed in-repository operations."""

    def __init__(self, descriptors: tuple[OperationDescriptor, ...] | list[OperationDescriptor] = (), *, seal: bool = False):
        self._by_id: dict[str, OperationDescriptor] = {}
        self._sealed = False
        for descriptor in descriptors:
            self.register(descriptor)
        if seal:
            self.seal()

    @property
    def is_sealed(self) -> bool:
        return self._sealed

    def seal(self) -> None:
        """Freeze registration after host construction so runtime code cannot mutate built-ins."""
        self._sealed = True

    def register(self, descriptor: OperationDescriptor) -> None:
        if self._sealed:
            raise RegistryError("registry_sealed", "Cannot register operations on a sealed registry")
        if type(descriptor) is not OperationDescriptor:
            raise RegistryError("invalid_descriptor", "Expected an OperationDescriptor instance")
        if descriptor.operation_id in self._by_id:
            raise RegistryError(
                "duplicate_operation_id",
                f"Duplicate operation identity rejected: {descriptor.operation_id!r}",
            )
        self._by_id[descriptor.operation_id] = descriptor

    def resolve(self, operation_id: str, version: str) -> OperationDescriptor:
        """Resolve an exact `(operation_id, version)` pair without executing handler code."""
        if type(operation_id) is not str or not OPERATION_ID_RE.fullmatch(operation_id):
            raise RegistryError("invalid_operation_id", f"Invalid operation_id: {operation_id!r}")
        if type(version) is not str or not SEMVER_RE.fullmatch(version):
            raise RegistryError("invalid_version", f"Exact SemVer version required, got {version!r}")
        descriptor = self._by_id.get(operation_id)
        if descriptor is None:
            raise RegistryError("unknown_operation", f"Unknown operation: {operation_id!r}")
        if descriptor.version != version:
            raise RegistryError(
                "version_mismatch",
                f"Operation {operation_id!r} registered as {descriptor.version!r}, requested {version!r}",
            )
        return descriptor

    def catalog(self) -> tuple[dict[str, Any], ...]:
        """Return deterministic, read-only internal catalog metadata without executing handlers."""
        return tuple(
            self._by_id[op_id].public_metadata()
            for op_id in sorted(self._by_id)
        )

    def __len__(self) -> int:
        return len(self._by_id)
