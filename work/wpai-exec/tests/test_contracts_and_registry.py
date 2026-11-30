"""Tests for versioned operation descriptors, closed schemas, JSON bounds, and static registry."""

from __future__ import annotations

import math
import unittest

from execution_contracts import (
    ContractValidationError,
    OperationDescriptor,
    OperationRegistry,
    RegistryError,
    ResourceBounds,
    SerializationBounds,
    parse_bounded_json,
    serialize_bounded_json,
    validate_against_schema,
    validate_schema_definition,
)


CLOSED_INPUT = {
    "type": "object",
    "additionalProperties": False,
    "required": ["project"],
    "properties": {
        "project": {"type": "string", "enum": ["trackforge"]},
        "limit": {"type": "integer", "minimum": 1, "maximum": 10},
    },
}

CLOSED_OUTPUT = {
    "type": "object",
    "additionalProperties": False,
    "required": ["ok"],
    "properties": {"ok": {"type": "boolean"}},
}


def make_descriptor(
    operation_id: str = "wpai.test.sample",
    version: str = "1.0.0",
    *,
    handler=None,
    input_schema=None,
    output_schema=None,
    resources=None,
) -> OperationDescriptor:
    return OperationDescriptor(
        operation_id=operation_id,
        version=version,
        description="Synthetic test operation.",
        input_schema=CLOSED_INPUT if input_schema is None else input_schema,
        output_schema=CLOSED_OUTPUT if output_schema is None else output_schema,
        access_class="pure_transform",
        capabilities=("transform.pure",),
        target_scope="trackforge",
        resources=ResourceBounds() if resources is None else resources,
        handler=(lambda _ctx, _inp: {"ok": True}) if handler is None else handler,
        error_behavior="strict_fail",
        cancellation_behavior="cooperative_check",
        evidence_behavior="derived_projection",
    )


class ContractAndSerializationTests(unittest.TestCase):
    def test_closed_schema_accepts_valid_payload_and_rejects_unknown_or_wrong_types(self):
        validate_against_schema({"project": "trackforge", "limit": 5}, CLOSED_INPUT)
        with self.assertRaises(ContractValidationError) as unknown_ctx:
            validate_against_schema({"project": "trackforge", "extra": 1}, CLOSED_INPUT)
        self.assertEqual(unknown_ctx.exception.code, "unknown_field")

        with self.assertRaises(ContractValidationError) as missing_ctx:
            validate_against_schema({"limit": 5}, CLOSED_INPUT)
        self.assertEqual(missing_ctx.exception.code, "missing_required_field")

        # Booleans must never be accepted as integers.
        with self.assertRaises(ContractValidationError) as bool_int_ctx:
            validate_against_schema({"project": "trackforge", "limit": True}, CLOSED_INPUT)
        self.assertEqual(bool_int_ctx.exception.code, "type_mismatch")

        with self.assertRaises(ContractValidationError) as float_int_ctx:
            validate_against_schema({"project": "trackforge", "limit": 2.0}, CLOSED_INPUT)
        self.assertEqual(float_int_ctx.exception.code, "type_mismatch")

        with self.assertRaises(ContractValidationError) as enum_ctx:
            validate_against_schema({"project": "other"}, CLOSED_INPUT)
        self.assertEqual(enum_ctx.exception.code, "enum_mismatch")

    def test_duplicate_json_keys_and_nonfinite_numbers_rejected(self):
        with self.assertRaises(ContractValidationError) as dup_ctx:
            parse_bounded_json('{"a": 1, "b": {"x": 1, "x": 2}}')
        self.assertEqual(dup_ctx.exception.code, "duplicate_json_key")

        for raw_token in ('{"v": NaN}', '{"v": Infinity}', '{"v": -Infinity}'):
            with self.assertRaises(ContractValidationError) as nf_ctx:
                parse_bounded_json(raw_token)
            self.assertEqual(nf_ctx.exception.code, "nonfinite_number")

        for bad_float in (math.nan, math.inf, -math.inf):
            with self.assertRaises(ContractValidationError) as ser_ctx:
                serialize_bounded_json({"v": bad_float})
            self.assertEqual(ser_ctx.exception.code, "nonfinite_number")

    def test_depth_collection_string_key_and_byte_bounds_enforced(self):
        bounds = SerializationBounds(
            max_bytes=256,
            max_depth=3,
            max_collection_items=4,
            max_string_length=16,
            max_key_length=8,
        )
        self.assertEqual(serialize_bounded_json({"ok": [1, 2, 3]}, bounds), '{"ok":[1,2,3]}')

        # Nesting depth > 3
        with self.assertRaises(ContractValidationError) as depth_ctx:
            serialize_bounded_json({"a": {"b": {"c": {"d": 1}}}}, bounds)
        self.assertEqual(depth_ctx.exception.code, "max_depth_exceeded")

        # Collection size > 4
        with self.assertRaises(ContractValidationError) as list_ctx:
            serialize_bounded_json({"a": [1, 2, 3, 4, 5]}, bounds)
        self.assertEqual(list_ctx.exception.code, "max_collection_items_exceeded")

        # String length > 16
        with self.assertRaises(ContractValidationError) as str_ctx:
            serialize_bounded_json({"a": "x" * 17}, bounds)
        self.assertEqual(str_ctx.exception.code, "max_string_length_exceeded")

        # Key length > 8
        with self.assertRaises(ContractValidationError) as key_ctx:
            serialize_bounded_json({"long_key_name": 1}, bounds)
        self.assertEqual(key_ctx.exception.code, "invalid_key_length")

        # Total serialized bytes > 256
        tight_bytes = SerializationBounds(max_bytes=20)
        with self.assertRaises(ContractValidationError) as bytes_ctx:
            serialize_bounded_json({"message": "0123456789abcdef"}, tight_bytes)
        self.assertEqual(bytes_ctx.exception.code, "max_bytes_exceeded")

        with self.assertRaises(ContractValidationError) as parse_bytes_ctx:
            parse_bounded_json(b'{"message": "0123456789abcdef"}', tight_bytes)
        self.assertEqual(parse_bytes_ctx.exception.code, "max_bytes_exceeded")

    def test_non_serializable_and_cyclic_values_rejected(self):
        for unsupported in ({"s": {1, 2}}, {"t": (1, 2)}, {"b": b"bytes"}, {"fn": lambda: None}, {"o": object()}):
            with self.assertRaises(ContractValidationError) as ctx:
                serialize_bounded_json(unsupported)
            self.assertEqual(ctx.exception.code, "unsupported_value_type")

        cyclic: dict[str, object] = {}
        cyclic["self"] = cyclic
        with self.assertRaises(ContractValidationError) as cyc_ctx:
            serialize_bounded_json(cyclic)
        self.assertEqual(cyc_ctx.exception.code, "cyclic_value")


class RegistryTests(unittest.TestCase):
    def test_registration_exact_resolution_and_zero_execution_discovery(self):
        executed = False

        def poison_handler(_ctx, _inp):
            nonlocal executed
            executed = True
            raise AssertionError("Discovery must never execute operation handlers")

        op_b = make_descriptor("wpai.test.beta", "1.2.3", handler=poison_handler)
        op_a = make_descriptor("wpai.test.alpha", "1.0.0", handler=poison_handler)
        registry = OperationRegistry((op_b, op_a), seal=True)

        self.assertTrue(registry.is_sealed)
        self.assertEqual(len(registry), 2)
        resolved = registry.resolve("wpai.test.beta", "1.2.3")
        self.assertIs(resolved, op_b)

        catalog = registry.catalog()
        self.assertEqual([entry["operation_id"] for entry in catalog], ["wpai.test.alpha", "wpai.test.beta"])
        self.assertFalse(executed)
        for entry in catalog:
            self.assertNotIn("handler", entry)

        # Mutating returned catalog metadata cannot mutate internal descriptor schemas.
        catalog[0]["input_schema"]["properties"]["injected"] = {"type": "string"}
        self.assertNotIn("injected", registry.resolve("wpai.test.alpha", "1.0.0").input_schema["properties"])

    def test_duplicate_ids_sealed_mutation_and_version_errors_rejected(self):
        op1 = make_descriptor("wpai.test.dup", "1.0.0")
        op2 = make_descriptor("wpai.test.dup", "2.0.0")
        registry = OperationRegistry((op1,))

        with self.assertRaises(RegistryError) as dup_ctx:
            registry.register(op2)
        self.assertEqual(dup_ctx.exception.code, "duplicate_operation_id")

        with self.assertRaises(RegistryError) as bad_desc_ctx:
            registry.register("not-a-descriptor")  # type: ignore[arg-type]
        self.assertEqual(bad_desc_ctx.exception.code, "invalid_descriptor")

        registry.seal()
        with self.assertRaises(RegistryError) as sealed_ctx:
            registry.register(make_descriptor("wpai.test.other", "1.0.0"))
        self.assertEqual(sealed_ctx.exception.code, "registry_sealed")

        with self.assertRaises(RegistryError) as unknown_ctx:
            registry.resolve("wpai.test.missing", "1.0.0")
        self.assertEqual(unknown_ctx.exception.code, "unknown_operation")

        with self.assertRaises(RegistryError) as mismatch_ctx:
            registry.resolve("wpai.test.dup", "1.0.1")
        self.assertEqual(mismatch_ctx.exception.code, "version_mismatch")

        for range_expr in ("^1.0.0", ">=1.0.0", "1.x", "latest", "1.0"):
            with self.assertRaises(RegistryError) as ver_ctx:
                registry.resolve("wpai.test.dup", range_expr)
            self.assertEqual(ver_ctx.exception.code, "invalid_version")

    def test_invalid_descriptors_rejected_at_construction(self):
        # Open root schema must be rejected.
        with self.assertRaises(ContractValidationError):
            validate_schema_definition({"type": "object", "properties": {}}, require_closed_root_object=True)

        with self.assertRaises(ContractValidationError) as id_ctx:
            make_descriptor("Invalid-UpperCase", "1.0.0")
        self.assertEqual(id_ctx.exception.code, "invalid_operation_id")

        with self.assertRaises(ContractValidationError) as ver_ctx:
            make_descriptor("wpai.test.op", "v1.0.0")
        self.assertEqual(ver_ctx.exception.code, "invalid_operation_version")

        # Subprocess capability with pure in-process enforcement mode is dishonest and rejected.
        with self.assertRaises(ContractValidationError) as enf_ctx:
            ResourceBounds(max_subprocesses=1, enforcement_mode="cooperative_in_process")
        self.assertEqual(enf_ctx.exception.code, "invalid_enforcement_mode")

        # Untrusted third-party class is rejected in Stage 2.0.
        with self.assertRaises(ContractValidationError) as trust_ctx:
            ResourceBounds(trust_class="untrusted_third_party")
        self.assertEqual(trust_ctx.exception.code, "unsupported_trust_class")


if __name__ == "__main__":
    unittest.main()
