"""Verify real Windows faults and semantic mutations of their sealed evidence."""

from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from stage_boundary import FALLBACK_EXIT, JOBS, PHASES, STAGE_18, WITNESS_EXIT
from contract import REQUEST, RESPONSE_MARK, observation, parse
from fallback_contract import MASKS, NANOSECONDS, required_roles, scope_roles, validate_fallback
from journal import PIPE_ROLES, validate as validate_witness
from scenarios import fault_cases, normal_control
from witness import rows

sys.path.append(str(STAGE_18 / "tests"))
from test_journal import at, rechain


class WitnessLoss(unittest.TestCase):
    def test_accepted_normal_control_has_genuine_eof(self):
        result = normal_control()
        self.assertEqual(result["outcome"], "observed_success")
        self.assertEqual(result["fixture_eof"], "observed")
        self.assertEqual(result["wire"], {"request": observation(REQUEST), "response": RESPONSE_MARK})
        self.assertEqual(set(result["actor_terminal_ReadFile"]), set(PIPE_ROLES))
        self.assertEqual(set(result["exit_codes"].values()), {0})

    def test_each_witness_termination_settles_the_owned_jobs(self):
        for phase in PHASES:
            with self.subTest(phase=phase):
                raw, witness, result = fault_cases()[phase]
                records = [item for item, _ in rows(raw)[0]]
                by_event = {item["event"]: item for item in records}
                self.assertEqual(by_event["boundary"]["access"], MASKS)
                self.assertTrue(by_event["boundary"]["bootstrap_closed"])
                self.assertTrue(all(mask & 1 == 0 for mask in MASKS["jobs"].values()))
                self.assertEqual(len({row["process"] for row in records if row["event"] == "registered"}),
                                 len(required_roles(phase)))
                self.assertEqual(by_event["witness_signaled"]["source"], "WaitForSingleObject")
                self.assertEqual(by_event["guard_termination"]["requested_exit"], FALLBACK_EXIT)
                self.assertTrue(result["valid"] and result["guard_termination_succeeded"])
                self.assertEqual(result["witness_exit"], WITNESS_EXIT)
                self.assertEqual(result["recovery"], "settled")
                self.assertLessEqual(result["elapsed_ns"], NANOSECONDS)
                self.assertEqual(result["controller_released"], phase != "before_release")
                self.assertFalse(result["controller_signaled_before_guard"])
                expected = required_roles(phase)
                self.assertEqual(result["registered"], list(expected))
                self.assertEqual(by_event["pre_guard_jobs"]["active_roles"], sorted(set(expected) - {"driver", "witness"}))
                self.assertEqual(by_event["pre_guard_jobs"]["jobs"], by_event["checkpoint_jobs"]["jobs"])
                self.assertEqual(result["exit_codes"].keys(), set(expected) - {"driver", "witness"})
                self.assertEqual(result["exit_codes"]["controller"], FALLBACK_EXIT)
                self.assertEqual(result["jobs"], {
                    scope: {"members": [], "active": 0, "total": len(scope_roles(scope, expected))} for scope in JOBS
                })
                self.assertEqual(result["outcome"], "unavailable")
                self.assertEqual(result["fixture_eof"], "unavailable")
                self.assertTrue(by_event["witness_attachment"]["mutation_denied"])
                self.assertEqual(by_event["checkpoint"]["witness"], by_event["witness_attachment"]["at_loss"])
                self.assertEqual(by_event["witness_attachment"]["at_loss"], by_event["witness_attachment"]["after_recovery"])
                self.assertEqual(validate_witness(witness)["outcome"], "incomplete")

    def test_withheld_fixture_observation_remains_unsettled(self):
        _, _, result = fault_cases()["fixture_observation_failed"]
        self.assertTrue(result["valid"] and result["guard_termination_succeeded"])
        self.assertEqual(result["witness_exit"], WITNESS_EXIT)
        self.assertEqual(result["gap"], "fixture_observation_failed")
        self.assertEqual(result["recovery"], "unsettled")
        self.assertEqual(result["outcome"], "unavailable")
        self.assertIsNone(result["jobs"])
        self.assertEqual(result["fixture_eof"], "unavailable")


class FallbackMutations(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw, cls.witness, _ = fault_cases()["response_verified"]

    def records(self):
        return [parse(line) for line in self.raw.splitlines()]

    def reject(self, records, witness=None):
        altered = rechain(records)
        self.assertFalse(rows(altered)[1])
        self.assertEqual(validate_fallback(altered, self.witness if witness is None else witness)["outcome"], "invalid")

    def test_rechained_original_has_the_same_result(self):
        self.assertEqual(validate_fallback(rechain(self.records()), self.witness),
                         validate_fallback(self.raw, self.witness))

    def test_loss_requires_retained_signal_and_exit(self):
        for event in ("witness_signaled", "witness_exit", "witness_loss"):
            with self.subTest(event=event):
                records = self.records()
                del records[at(records, event)]
                self.reject(records)
        records = self.records()
        records[at(records, "witness_signaled")]["process"] = records[at(records, "registered", role="controller")]["process"]
        self.reject(records)
        records = self.records()
        records[at(records, "witness_exit")]["code"] = 0
        self.reject(records)

    def test_rejects_unregistered_or_omitted_settled_exits(self):
        records = self.records()
        records[at(records, "recovery_observed")]["exits"]["unknown"] = FALLBACK_EXIT
        self.reject(records)
        records = self.records()
        del records[at(records, "recovery_observed")]["exits"]["relay"]
        self.reject(records)

    def test_rejects_phantom_accounting_and_nonempty_settled_jobs(self):
        for fields in ({"total": 6}, {"members": ["unknown"]}, {"active": 1, "members": ["controller"]}):
            with self.subTest(fields=fields):
                records = self.records()
                records[at(records, "recovery_observed")]["jobs"]["guard"].update(fields)
                self.reject(records)
        early, witness, _ = fault_cases()["before_release"]
        records = [parse(line) for line in early.splitlines()]
        records[at(records, "recovery_observed")]["jobs"]["subject"]["total"] = 2
        self.reject(records, witness)

    def test_no_assignment_or_false_guard_termination(self):
        records = self.records()
        records[at(records, "boundary")]["access"]["jobs"]["guard"] |= 1
        self.reject(records)
        records = self.records()
        del records[at(records, "guard_termination")]
        self.reject(records)
        records = self.records()
        records[at(records, "guard_termination")].update(succeeded=False, error=5)
        self.reject(records)
        records = self.records()
        del records[at(records, "pre_guard_jobs")]
        self.reject(records)

    def test_recovery_clock_rejects_invalid_and_unbounded_duration(self):
        records = self.records()
        records[at(records, "recovery_observed")]["elapsed_ns"] = -1
        self.reject(records)
        records = self.records()
        start = records[at(records, "recovery_started")]["start_ns"]
        elapsed = NANOSECONDS + 1
        records[at(records, "recovery_observed")].update(ns=start + elapsed, end_ns=start + elapsed, elapsed_ns=elapsed)
        self.reject(records)

    def test_no_false_eof_or_success_after_witness_loss(self):
        records = self.records()
        records[at(records, "observations_unavailable")]["fixture_eof"] = "observed"
        self.reject(records)
        records = self.records()
        records[-1]["outcome"] = "observed_success"
        self.reject(records)
        raw, witness, _ = fault_cases()["fixture_observation_failed"]
        records = [parse(line) for line in raw.splitlines()]
        records[-1]["recovery"] = "settled"
        self.reject(records, witness)

    def test_attachment_rejects_changed_rechained_or_replaced_witness_bytes(self):
        changed = [parse(line) for line in self.witness.splitlines()]
        changed[at(changed, "checkpoint")]["fixture_gate_held"] = True
        self.reject(self.records(), rechain(changed))
        self.reject(self.records(), self.witness[:-1])
        records = self.records()
        records[at(records, "witness_attachment")]["mutation_denied"] = False
        self.reject(records)
        self.reject(self.records(), fault_cases()["in_flight"][1])

    def test_duplicate_order_hash_and_truncation_checks(self):
        records = self.records()
        records.append(records[-1])
        self.reject(records)
        records = self.records()
        records[0], records[1] = records[1], records[0]
        self.reject(records)
        for data in (self.raw[:-1], self.raw.replace(b'"event":"start"', b'"event":"other"', 1),
                     self.raw.replace(b'"event":"start"', b'"event":"start","event":"start"', 1)):
            self.assertEqual(validate_fallback(data, self.witness)["outcome"], "invalid")
