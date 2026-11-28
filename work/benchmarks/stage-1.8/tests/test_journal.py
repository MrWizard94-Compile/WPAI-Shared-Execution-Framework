"""Mutate and rechain real evidence so semantic validation is tested independently."""

from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from boundary import INJECTED_EXIT, RECOVERY_MS
from contract import canonical, parse
from driver import run_case
from journal import validate
from witness import INITIAL, LINE_BYTES, LIMIT, seal


def at(records, event, **extra):
    return next(index for index, row in enumerate(records)
                if row["event"] == event and all(row.get(key) == value for key, value in extra.items()))


def rechain(records):
    previous = INITIAL
    result = []
    timestamp = 0
    for seq, original in enumerate(records, 1):
        row = {key: value for key, value in original.items() if key != "hash"}
        timestamp = max(timestamp, row["ns"])
        row.update(seq=seq, prev=previous, ns=timestamp)
        row = seal(row)
        previous = row["hash"]
        result.append(canonical(row) + b"\n")
    return b"".join(result)


class StrictJournal(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.normal = run_case("normal")[0]
        cls.failure = run_case("response_verified")[0]
        cls.early = run_case("normal", unexpected_loss=True)[0]

    def records(self, data=None):
        return [parse(line) for line in (data or self.failure).splitlines()]

    def reject(self, records):
        result = validate(rechain(records))
        self.assertFalse(result["valid"])
        self.assertEqual(result["outcome"], "invalid")

    def test_rechained_unmodified_control(self):
        self.assertTrue(validate(rechain(self.records()))["valid"])

    def test_forged_success_and_false_eof_fail(self):
        forged = self.records()
        forged[-1]["outcome"] = "observed_success"
        self.reject(forged)
        false_eof = self.records()
        entry = at(false_eof, "observation_unavailable", channel="fixture_request")
        false_eof[entry].update(event="terminal_read", status=109, bytes=0)
        self.reject(false_eof)

    def test_loss_requires_independent_terminal_pipe_and_retained_signal(self):
        for event in ("controller_pipe_terminal", "controller_lost", "signaled"):
            with self.subTest(event=event):
                records = self.records()
                del records[at(records, event)]
                self.reject(records)
        records = self.records()
        signal = records.pop(at(records, "signaled", role="controller"))
        records.insert(at(records, "exit", role="controller") + 1, signal)
        self.reject(records)

    def test_job_accounting_and_rights_cannot_be_relabelled(self):
        records = self.records()
        records[at(records, "job", scope="guard", phase="final")]["active"] = 1
        self.reject(records)
        records = self.records()
        records[at(records, "job", scope="fixture", phase="checkpoint")]["members"] = []
        self.reject(records)
        records = self.records()
        records[at(records, "witness_rights")]["jobs"]["guard"] |= 1
        self.reject(records)

    def test_recovery_bounds_and_causal_order_are_enforced(self):
        records = self.records()
        records[at(records, "recovery_settled")]["elapsed_ns"] = RECOVERY_MS * 1_000_000 + 1
        self.reject(records)
        records = self.records()
        records[at(records, "recovery_started")]["budget_ms"] = RECOVERY_MS * 2
        self.reject(records)
        records = self.records()
        force = records.pop(at(records, "recovery_force"))
        records.insert(at(records, "controller_lost"), force)
        self.reject(records)

    def test_duplicate_events_and_false_finalization_fail(self):
        records = self.records()
        records.insert(2, records[1])
        self.reject(records)
        records = self.records()
        self.reject(records + [records[-1]])
        records[-1]["process"] = "0" * 64
        self.reject(records)
        self.assertEqual(validate(rechain(self.records()[:-1]))["outcome"], "incomplete")

    def test_emergency_records_still_have_strict_prefix_and_terminal(self):
        records = self.records(self.early)
        records[at(records, "witness_ready")].update(forged=True)
        self.reject(records)
        records = self.records(self.early)
        records[at(records, "emergency")]["controller_terminal"] = None
        self.reject(records)

    def test_live_early_emergency_has_exact_totals_and_controller_exit(self):
        original = validate(self.early)
        self.assertEqual(validate(rechain(self.records(self.early))), original)
        self.assertTrue(original["valid"] and original["bounded_recovery"])
        self.assertEqual(original["outcome"], "unavailable")
        self.assertEqual(original["fixture_eof"], "unavailable")
        self.assertEqual(original["exit_codes"], {"controller": INJECTED_EXIT})
        self.assertEqual(original["final_job_accounting"], {
            scope: {"total": total, "active": 0, "members": []}
            for scope, total in (("subject", 0), ("fixture", 0), ("guard", 1))
        })

    def test_emergency_job_totals_reject_phantom_processes(self):
        for totals in ({"subject": 2}, {"fixture": 1}, {"guard": 0}, {"guard": 2},
                       {"subject": 2, "fixture": 1, "guard": 5}):
            with self.subTest(totals=totals):
                records = self.records(self.early)
                jobs = records[at(records, "emergency")]["jobs"]
                for scope, total in totals.items():
                    jobs[scope]["total"] = total
                self.reject(records)

    def test_emergency_exits_require_the_known_controller_and_registered_roles(self):
        for exits in ({}, {"controller": 0}, {"controller": 124},
                      {"controller": INJECTED_EXIT, "server": 124},
                      {"controller": INJECTED_EXIT, "unknown": 124}):
            with self.subTest(exits=exits):
                records = self.records(self.early)
                records[at(records, "emergency")]["exits"] = exits
                self.reject(records)

    def test_emergency_settlement_requires_empty_jobs(self):
        for fields in ({"active": 1}, {"members": ["controller"]}, {"active": 1, "members": ["controller"]}):
            with self.subTest(fields=fields):
                records = self.records(self.early)
                records[at(records, "emergency")]["jobs"]["guard"].update(fields)
                self.reject(records)

    def test_settled_emergency_rejects_invalid_duration_and_success(self):
        for elapsed_ns in (-1, RECOVERY_MS * 1_000_000 + 1):
            with self.subTest(elapsed_ns=elapsed_ns):
                records = self.records(self.early)
                records[at(records, "emergency")]["elapsed_ns"] = elapsed_ns
                self.reject(records)
        records = self.records(self.early)
        records[-1]["outcome"] = "observed_success"
        self.reject(records)

    def test_unsettled_emergency_preserves_unavailable_observations(self):
        records = self.records(self.early)
        emergency = records[at(records, "emergency")]
        emergency.update(reason="bounded_deadline", settled=False, jobs=None, exits={},
                         controller_terminal=None, elapsed_ns=RECOVERY_MS * 1_000_000 + 1)
        result = validate(rechain(records))
        self.assertTrue(result["valid"])
        self.assertEqual(result["outcome"], "unavailable")
        self.assertEqual(result["fixture_eof"], "unavailable")
        self.assertFalse(result["bounded_recovery"])
        self.assertEqual(result["exit_codes"], {})
        self.assertIsNone(result["controller_ReadFile"])
        self.assertIsNone(result["final_job_accounting"])
        emergency["jobs"] = {}
        self.reject(records)

    def test_later_emergency_agrees_with_prior_kernel_observations(self):
        # Use actual retained exits and job samples from a planned loss, stopping before its terminal proof.
        records = self.records()
        settled = records[at(records, "recovery_settled")]
        exits = {row["role"]: row["code"] for row in records if row["event"] == "exit"}
        jobs = {row["scope"]: {key: row[key] for key in ("total", "active", "members")}
                for row in records if row["event"] == "job" and row["phase"] == "final"}
        terminal = {**records[-1], "outcome": "unavailable", "reason": "unscripted_loss_or_unsettled"}
        emergency = {**self.records(self.early)[-2], "run": terminal["run"], "ns": settled["ns"],
                     "elapsed_ns": settled["elapsed_ns"], "reason": "invalid_or_unsettled",
                     "controller_terminal": records[at(records, "controller_pipe_terminal")]["status"],
                     "jobs": jobs, "exits": exits}
        records[at(records, "recovery_settled"):] = [emergency, terminal]
        result = validate(rechain(records))
        self.assertTrue(result["valid"] and result["bounded_recovery"])
        self.assertEqual(result["outcome"], "unavailable")
        self.assertEqual(result["exit_codes"], exits)
        known = exits["relay"]
        emergency["exits"] = {**exits, "relay": known + 1}
        self.reject(records)
        emergency.update(exits=exits, controller_terminal=None)
        self.reject(records)
        emergency["controller_terminal"] = result["controller_ReadFile"]
        emergency["ns"] += RECOVERY_MS * 1_000_000 + 1
        self.reject(records)
        emergency.update(settled=False, jobs=None)
        partial = validate(rechain(records))
        self.assertTrue(partial["valid"])
        self.assertEqual(partial["exit_codes"], exits)
        self.assertFalse(partial["bounded_recovery"])
        emergency["exits"] = {role: code for role, code in exits.items() if role != "relay"}
        self.reject(records)

    def test_emergency_counts_use_only_the_registered_partial_startup(self):
        records = self.records(self.normal)
        startup = records[:at(records, "registered", role="owner") + 1]
        emergency, terminal = self.records(self.early)[-2:]
        emergency["run"] = terminal["run"] = startup[0]["run"]
        terminal["process"] = startup[at(startup, "registered", role="witness")]["process"]
        emergency["jobs"]["guard"]["total"] = 2
        fault = self.records()
        emergency["exits"]["owner"] = fault[at(fault, "exit", role="owner")]["code"]
        startup.extend((emergency, terminal))
        result = validate(rechain(startup))
        self.assertTrue(result["valid"] and result["bounded_recovery"])
        self.assertEqual(result["final_job_accounting"], emergency["jobs"])
        emergency["jobs"]["fixture"]["total"] = 1
        self.reject(startup)

    def test_emergency_rejects_unconsumed_rows_after_partial_actor_trace(self):
        records = self.records(self.normal)
        incomplete = records[:at(records, "actor_trace")]
        emergency, terminal = self.records(self.early)[-2:]
        emergency["run"] = terminal["run"] = incomplete[0]["run"]
        terminal["process"] = incomplete[at(incomplete, "registered", role="witness")]["process"]
        emergency.update(reason="bounded_deadline", jobs=None, settled=False, exits={}, controller_terminal=None)
        self.assertTrue(validate(rechain([*incomplete, emergency, terminal]))["valid"])
        records = [*incomplete, records[at(records, "controller_finished")], emergency, terminal]
        self.reject(records)

    def test_wire_checks_are_inherited_from_stage_16(self):
        records = self.records(self.normal)
        row = next(row for row in records if row.get("observation", {}).get("boundary") == "relay_response_write")
        row["observation"]["sha256"] = "0" * 64
        self.reject(records)

    def test_integrity_bounds_duplicate_keys_and_truncation(self):
        raw = self.normal
        for damaged in (b" " + raw, raw.replace(b'"event":"start"', b'"event":"start","event":"start"', 1),
                        raw.replace(b'"event":"start"', b'"event":"tampered"', 1),
                        b"a" * (LIMIT * LINE_BYTES + 1), b"a" * LINE_BYTES + b"\n"):
            self.assertEqual(validate(damaged)["outcome"], "invalid")
        self.assertEqual(validate(raw[:-1])["outcome"], "incomplete")
