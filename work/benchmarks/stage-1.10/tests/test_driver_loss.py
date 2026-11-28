"""Exercise real Windows driver deaths and rechained evidence mutations."""

from contextlib import ExitStack
from copy import deepcopy
from pathlib import Path
import sys
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
# Resolve this verifier before the accepted stages add their script directories.
from public_evidence import OUTPUT, check_reference
from boundary_110 import DRIVER_EXIT, MISSING, PHASES, POLL_MS, STAGE_19, WITHHELD, phase, win
from boundary import JOBS, OBSERVE_PROCESS, RECOVERED_EXIT, WITNESS_MASKS
from cases import driver_losses, normal_control
from contract import REQUEST, RESPONSE_MARK, observation, parse
from driver import pipe
from fallback_contract import required_roles
from journal import PIPE_ROLES
from proof import BUDGET_NS, driver_journal_state, job_state, validate
from stage_boundary import observe
from witness import rows
from witness_adapter import DriverLossWitness

sys.path.append(str(STAGE_19.with_name("stage-1.8") / "tests"))
from test_journal import at, rechain


def records(data):
    return [parse(line) for line in data.splitlines()]


class DriverLoss(unittest.TestCase):
    def test_accepted_normal_case_has_genuine_fixture_eof(self):
        result = normal_control()
        self.assertEqual(result["outcome"], "observed_success")
        self.assertEqual(result["fixture_eof"], "observed")
        self.assertEqual(result["wire"], {"request": observation(REQUEST), "response": RESPONSE_MARK})
        self.assertEqual(set(result["exit_codes"].values()), {0})
        self.assertEqual(set(result["actor_terminal_ReadFile"]), set(PIPE_ROLES))

    def test_all_four_real_driver_deaths_recover_independently(self):
        for checkpoint in PHASES:
            with self.subTest(checkpoint=checkpoint):
                raw, prior, driver, refs, attachment, result = driver_losses()[checkpoint]
                by_event = {row["event"]: row for row, _ in rows(raw)[0]}
                self.assertEqual(validate(raw, prior, driver, refs, attachment), result)
                self.assertEqual(by_event["driver_registered"]["process"], refs["process"])
                self.assertEqual(by_event["driver_registered"]["creation"], refs["creation"])
                self.assertEqual(by_event["checkpoint"]["phase"], checkpoint)
                self.assertEqual(by_event["checkpoint"]["fixture_gate_held"], checkpoint == "in_flight")
                self.assertEqual(by_event["permissions"]["driver_access"], OBSERVE_PROCESS)
                self.assertEqual(by_event["permissions"]["jobs"], WITNESS_MASKS)
                self.assertEqual(by_event["permissions"]["poll_ms"], POLL_MS)
                self.assertTrue(all(mask & 1 == 0 for mask in WITNESS_MASKS.values()))
                self.assertEqual(by_event["driver_signal"]["source"], "WaitForSingleObject")
                self.assertEqual(by_event["driver_exit"]["source"], "GetExitCodeProcess")
                self.assertEqual(by_event["guard_termination"]["source"], "TerminateJobObject")
                self.assertEqual(by_event["guard_termination"]["requested_exit"], RECOVERED_EXIT)
                self.assertTrue(result["witness_alive_after_driver_exit"])
                self.assertNotEqual(by_event["witness_active"]["process"], refs["process"])
                self.assertTrue(result["guard_termination_succeeded"])
                self.assertEqual(result["driver_exit"], DRIVER_EXIT)
                owned = set(required_roles(checkpoint)) - {"driver", "witness"}
                self.assertEqual(result["exit_codes"].keys(), owned)
                self.assertEqual(by_event["pre_force_state"]["active_roles"], sorted(owned))
                self.assertEqual(by_event["pre_force_state"]["jobs"], job_state(owned, active=True))
                self.assertEqual(result["jobs"], job_state(owned, active=False))
                self.assertEqual(result["recovery"], "settled")
                self.assertLessEqual(result["elapsed_ns"], BUDGET_NS)
                self.assertEqual(result["outcome"], "unavailable")
                self.assertEqual(result["fixture_eof"], "unavailable")
                self.assertEqual(result["driver_journal"], "incomplete")
                self.assertFalse(result["driver_journal_preserved"])
                self.assertTrue(result["driver_journal_same_file"] and result["driver_journal_read_only"]
                                and result["driver_journal_mutation_denied"])
                self.assertFalse(result["driver_acknowledgment"] or result["driver_journal_used_for_recovery"])
        early = driver_losses()["before_release"][-1]
        self.assertFalse(early["controller_released"])
        self.assertEqual(early["exit_codes"], {"controller": RECOVERED_EXIT})

    def test_withheld_final_fixture_check_stays_unsettled(self):
        _, _, _, _, _, result = driver_losses()[WITHHELD]
        self.assertTrue(result["valid"] and result["guard_termination_succeeded"])
        self.assertEqual(result["gap"], "fixture_observation_withheld")
        self.assertIsNone(result["jobs"])
        self.assertEqual(set(result["exit_codes"]), {"controller", "owner", "server", "root", "relay"})
        self.assertEqual(result["recovery"], "unsettled")
        self.assertEqual(result["outcome"], result["fixture_eof"])
        self.assertEqual(result["outcome"], "unavailable")

    def test_real_missing_driver_journal_does_not_prevent_recovery(self):
        _, _, data, _, attachment, result = driver_losses()[MISSING]
        self.assertIsNone(data)
        self.assertEqual(attachment, {"file": None, "read_only": False, "same_file": False, "mutation_denied": False})
        self.assertEqual(result["driver_journal"], "missing")
        self.assertFalse(result["driver_journal_preserved"])
        self.assertFalse(result["driver_journal_mutation_denied"])
        self.assertEqual(result["recovery"], "settled")
        self.assertEqual(result["jobs"], job_state({"controller"}, active=False))

    def test_actual_pipe_eof_with_a_live_process_is_not_driver_loss(self):
        with ExitStack() as stack:
            receiver, sender = pipe(stack)
            sender.close()
            witness = DriverLossWitness.__new__(DriverLossWitness)
            witness.driver = observe(win.identity(win.current_process()), stack)
            witness.incoming = win.Reader(receiver.value)
            witness.checkpoint_data = b"held"
            witness.deadline = time.monotonic() + 0.1
            self.assertRaises(TimeoutError, witness.next_packet)
            self.assertFalse(witness.driver.signaled())


class Mutations(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw, cls.checkpoint, cls.driver, cls.refs, cls.attachment, cls.result = driver_losses()["response_verified"]

    def reject(self, altered):
        chained = rechain(altered)
        self.assertFalse(rows(chained)[1])
        self.assertEqual(validate(chained, self.checkpoint, self.driver, self.refs, self.attachment)["outcome"], "invalid")

    def mutate(self, event, **fields):
        altered = records(self.raw)
        altered[at(altered, event)].update(fields)
        self.reject(altered)

    def test_rechained_control_and_unsettled_case_are_valid(self):
        self.assertEqual(validate(rechain(records(self.raw)), self.checkpoint, self.driver, self.refs, self.attachment),
                         self.result)
        raw, check, driver, refs, attachment, result = driver_losses()[WITHHELD]
        self.assertEqual(validate(rechain(records(raw)), check, driver, refs, attachment), result)
        changed = records(raw)
        changed[-1]["recovery"] = "settled"
        self.assertEqual(validate(rechain(changed), check, driver, refs, attachment)["outcome"], "invalid")

    def test_no_pipe_status_or_acknowledgment_can_supply_driver_loss(self):
        for basis in ("pipe_eof", "missing_acknowledgment"):
            with self.subTest(basis=basis):
                self.mutate("driver_loss", basis=basis)
        for claim in ("driver_acknowledgment", "driver_cleanup", "driver_journal_used"):
            with self.subTest(claim=claim):
                self.mutate("driver_loss", **{claim: True})

    def test_requires_exact_driver_identity_and_real_exit(self):
        for event, change in (("driver_registered", {"process": "0" * 64}),
                              ("driver_registered", {"creation": "0" * 64}),
                              ("driver_signal", {"role": "witness"}),
                              ("driver_signal", {"source": "ReadFile"}),
                              ("driver_exit", {"creation": "0" * 64}),
                              ("driver_exit", {"code": RECOVERED_EXIT})):
            with self.subTest(event=event, change=change):
                self.mutate(event, **change)
        for event in ("driver_signal", "driver_exit"):
            lines = records(self.raw)
            del lines[at(lines, event)]
            self.reject(lines)
        events = records(self.raw)
        registration = events[at(events, "registered", role="witness")]
        self.mutate("driver_signal", process=registration["process"], creation=registration["creation"])

    def test_cannot_claim_wrong_checkpoint_or_force_before_driver_signal(self):
        self.mutate("checkpoint", phase="in_flight")
        self.mutate("driver_signal", observed_ns=0)
        self.assertEqual(validate(self.raw, driver_losses()["in_flight"][1], self.driver,
                                  self.refs, self.attachment)["outcome"], "invalid")
        events = records(self.raw)
        forced = events.pop(at(events, "guard_termination"))
        events.insert(at(events, "driver_signal"), forced)
        self.reject(events)

    def test_rights_and_guard_result_must_support_recovery(self):
        self.mutate("permissions", driver_access=OBSERVE_PROCESS | 1)
        self.mutate("permissions", jobs={**WITNESS_MASKS, "guard": WITNESS_MASKS["guard"] | 1})
        self.mutate("guard_termination", succeeded=False, error=5)
        self.mutate("guard_termination", succeeded=True, error=5)
        events = records(self.raw)
        del events[at(events, "guard_termination")]
        self.reject(events)

    def test_final_jobs_and_registered_exits_must_be_exact(self):
        for item in ({"total": 6}, {"members": ["phantom"]}, {"active": 1, "members": ["controller"]}):
            with self.subTest(item=item):
                events = records(self.raw)
                events[at(events, "recovery_end")]["jobs"]["guard"].update(item)
                self.reject(events)
        self.mutate("recovery_end", jobs=None)
        events = records(self.raw)
        del events[at(events, "process_exit", role="root")]
        self.reject(events)
        events = records(self.raw)
        events[at(events, "process_exit", role="root")]["role"] = "phantom"
        self.reject(events)

    def test_successful_guard_rejects_wrong_exit_values(self):
        for case, role, code in (("response_verified", "controller", 0), ("actors_verified", "owner", 125),
                                 ("in_flight", "relay", 97), ("before_release", "controller", 0),
                                 (WITHHELD, "server", 125)):
            with self.subTest(case=case, role=role, code=code):
                raw, checkpoint, driver, refs, attachment, result = driver_losses()[case]
                self.assertEqual(result["exit_codes"][role], RECOVERED_EXIT)
                events = records(raw)
                events[at(events, "process_exit", role=role)]["code"] = code
                changed = validate(rechain(events), checkpoint, driver, refs, attachment)
                self.assertEqual(changed["outcome"], "invalid")
                self.assertIn(f"Guard exit for {role}", changed["reason"])

    def test_settled_guard_rejects_missing_exit_even_if_others_match(self):
        events = records(self.raw)
        del events[at(events, "process_exit", role="owner")]
        self.reject(events)

    def test_failed_guard_preserves_only_actually_recorded_exits(self):
        events = [event for event in records(self.raw)
                  if event["event"] != "process_exit" or event["role"] == "controller"]
        events[at(events, "guard_termination")].update(succeeded=False, error=5)
        events[at(events, "process_exit", role="controller")]["code"] = 0
        events[at(events, "recovery_end")].update(jobs=None, gap="guard_request_failed")
        events[at(events, "unavailable")]["process_exits"] = ["owner", "relay", "root", "server"]
        events[at(events, "terminal")]["recovery"] = "unsettled"
        observed = validate(rechain(events), self.checkpoint, self.driver, self.refs, self.attachment)
        self.assertTrue(observed["valid"])
        self.assertFalse(observed["guard_termination_succeeded"])
        self.assertEqual(observed["outcome"], "unavailable")
        self.assertEqual(observed["recovery"], "unsettled")
        self.assertIsNone(observed["jobs"])
        self.assertEqual(observed["exit_codes"], {"controller": 0})

    def test_recovery_clock_and_fixture_outcome_cannot_be_forged(self):
        self.mutate("recovery_end", elapsed_ns=-1)
        events = records(self.raw)
        start = events[at(events, "recovery_start")]["start_ns"]
        overrun = BUDGET_NS + 1
        events[at(events, "recovery_end")].update(ns=start+overrun, end_ns=start+overrun, elapsed_ns=overrun)
        self.reject(events)
        self.mutate("unavailable", fixture_eof="observed")
        self.mutate("terminal", outcome="observed_success")

    def test_attachment_must_match_read_only_file_and_bytes(self):
        for changed in (self.driver[:-1], self.driver + b"invalid\n", b"not canonical\n",
                        driver_losses()["actors_verified"][2], None):
            with self.subTest(attached=changed is not None):
                self.assertEqual(validate(self.raw, self.checkpoint, changed, self.refs, self.attachment)["outcome"], "invalid")
        other_file = {**self.attachment, "file": "0" * 64}
        self.assertEqual(validate(self.raw, self.checkpoint, self.driver, self.refs, other_file)["outcome"], "invalid")
        self.mutate("driver_attachment", read_only=False)
        self.mutate("driver_attachment", preserved=True)
        self.assertEqual(driver_journal_state(self.driver, self.checkpoint, phase("response_verified")), "incomplete")
        self.assertEqual(driver_journal_state(b"invalid\n", self.checkpoint, phase("response_verified")), "invalid")
        self.assertEqual(driver_journal_state(None, self.checkpoint, phase("response_verified")), "missing")

    def test_missing_journal_cannot_claim_preservation_or_mutation_denial(self):
        raw, checkpoint, driver, refs, attachment, _ = driver_losses()[MISSING]
        for key in ("same_file", "mutation_denied", "read_only", "preserved"):
            with self.subTest(key=key):
                events = records(raw)
                events[at(events, "driver_attachment")][key] = True
                self.assertEqual(validate(rechain(events), checkpoint, driver, refs, attachment)["outcome"], "invalid")

    def test_duplicate_reordered_malformed_truncated_or_trailing_records_fail(self):
        events = records(self.raw)
        self.reject(events + [events[-1]])
        self.reject(events[:1] + [events[0]] + events[1:])
        signal, exit_code = at(events, "driver_signal"), at(events, "driver_exit")
        events[signal], events[exit_code] = events[exit_code], events[signal]
        self.reject(events)
        for raw in (self.raw[:-1], b" " + self.raw, self.raw.replace(b'"event":"start"', b'"event":"start","event":"start"', 1)):
            self.assertEqual(validate(raw, self.checkpoint, self.driver, self.refs, self.attachment)["outcome"], "invalid")


class ReferenceEvidence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.reference = parse((OUTPUT / "evidence.json").read_bytes())["measured_windows_reference"]
        cls.results = {case: capture[-1] for case, capture in driver_losses().items()}

    def test_archived_exit_values_must_match_live_replay_in_every_case(self):
        check_reference(self.reference, self.results)
        for case in self.results:
            with self.subTest(case=case):
                changed = deepcopy(self.reference)
                changed["cases"][case]["exit_codes"]["controller"] = 0
                with self.assertRaisesRegex(ValueError, f"{case}: archived exits"):
                    check_reference(changed, self.results)

    def test_reference_rejects_changed_coverage_python_and_snapshot(self):
        missing = deepcopy(self.reference)
        del missing["cases"][MISSING]
        unknown = deepcopy(self.reference)
        unknown["cases"]["unexpected"] = unknown["cases"]["before_release"]
        version = {**self.reference, "python": "3.11.0"}
        fingerprint = deepcopy(self.reference)
        fingerprint["cases"]["in_flight"]["driver_snapshot"]["sha256"] = "malformed"
        for kind, reference in (("missing", missing), ("unknown", unknown), ("version", version),
                                ("fingerprint", fingerprint)):
            with self.subTest(kind=kind):
                with self.assertRaises(ValueError):
                    check_reference(reference, self.results)
