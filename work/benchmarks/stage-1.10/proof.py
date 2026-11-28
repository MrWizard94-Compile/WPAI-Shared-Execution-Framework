"""Validate Stage 1.10 causality and independently inspected attachments."""

from boundary_110 import DRIVER_EXIT, MISSING, POLL_MS, SCENARIOS, WITHHELD, phase
from boundary import JOBS, OBSERVE_PROCESS, RECOVERED_EXIT, RECOVERY_MS, WITNESS_MASKS
from contract import require
from fallback_contract import (MASKS as DRIVER_MASKS, SCHEMA as DRIVER_SCHEMA, Proof as DriverProof,
                               checkpoint_prefix, required_roles, scope_roles, snapshot_record)
from journal import Evidence, PIPE_ROLES, VALID_EXIT
from witness import rows, token


SCHEMA = "wpai.benchmark.independent-driver-loss-witness.v1"
BUDGET_NS = RECOVERY_MS * 1_000_000
GAPS = ("fixture_observation_withheld", "deadline", "guard_request_failed", "observation_unavailable")


def job_state(roles, *, active):
    expected = {}
    for scope in JOBS:
        members = scope_roles(scope, roles)
        expected[scope] = {"active": len(members) if active else 0, "members": members if active else [],
                           "total": len(members)}
    return expected


def admission(events, checkpoint, driver_ref):
    require(driver_ref.keys() == {"process", "creation"} and all(token(value) for value in driver_ref.values())
            and driver_ref["process"] != driver_ref["creation"], "Invalid independently retained driver identity")
    proof = Evidence(events)
    opened, _ = proof.expect("start", schema=SCHEMA, case=lambda value: value in SCENARIOS)
    case = opened["case"]
    at = phase(case)
    proof.expect("permissions", driver_access=OBSERVE_PROCESS, jobs=WITNESS_MASKS, poll_ms=POLL_MS,
                 source="NtQueryObject")
    proof.expect("driver_registered", **driver_ref, jobs=[], source="GetProcessId+GetProcessTimes+IsProcessInJob")
    refs = checkpoint_prefix(checkpoint, at)
    expected_roles = ("witness", "controller", *required_roles(at)[3:])
    records = {row["role"]: row for row, _ in rows(checkpoint)[0] if row["event"] == "registered"}
    creations = set()
    for role in expected_roles:
        read = records[role]
        ref = {"process": refs[role], "creation": read["creation"]}
        require(ref["process"] != driver_ref["process"] and ref["creation"] != driver_ref["creation"]
                and ref["creation"] not in creations, "Driver and witness process identities overlap")
        creations.add(ref["creation"])
        proof.expect("registered", role=role, **ref, jobs=read["jobs"], source="retained_handle")
    _, reached = proof.expect("checkpoint", phase=at, controller_released=at != "before_release",
                               fixture_gate_held=at == "in_flight", stage18=snapshot_record(checkpoint))
    return proof, case, at, reached, records


def validate_ready(data, checkpoint, driver_ref, expected_case):
    events, truncated = rows(data)
    require(not truncated, "Witness checkpoint commitment is truncated")
    proof, case, _, _, _ = admission(events, checkpoint, driver_ref)
    require(case == expected_case and proof.index == len(events), "Witness did not durably reach the requested checkpoint")


def driver_journal_state(data, checkpoint, at):
    if data is None:
        return "missing"
    try:
        events, _ = rows(data)
        proof = DriverProof(events)
        proof.expect("start", schema=DRIVER_SCHEMA, phase=at)
        proof.expect("boundary", access=DRIVER_MASKS, bootstrap_closed=True, source="NtQueryObject")
        for role in required_roles(at):
            proof.registered(role)
        proof.expect("checkpoint", phase=at, witness=snapshot_record(checkpoint),
                     refs=checkpoint_prefix(checkpoint, at), released=at != "before_release")
        proof.expect("checkpoint_jobs", jobs=job_state(required_roles(at), active=True),
                     source="WaitForSingleObject+QueryInformationJobObject")
        require(proof.index == len(events), "Driver journal contains an unexpected post-checkpoint record")
    except EOFError:
        return "incomplete"
    except (ValueError, KeyError, AttributeError, TypeError, RecursionError):
        return "invalid"
    return "incomplete"


def attachment_fields(data, attachment, checkpoint, at):
    return {**attachment, "snapshot": snapshot_record(data), "validation": driver_journal_state(data, checkpoint, at),
            "preserved": False, "source": "read_only_after_driver_exit" if data is not None else "path_absence"}


def validate(data, checkpoint, driver_data, driver_ref, attachment):
    try:
        events, truncated = rows(data)
        require(not truncated, "Witness recovery journal is truncated")
        proof, case, at, reached, records = admission(events, checkpoint, driver_ref)
        signal, seen = proof.expect("driver_signal", role="driver", **driver_ref, status=0,
                                   observed_ns=lambda value: type(value) is int, source="WaitForSingleObject")
        detected = signal["observed_ns"]
        require(reached <= detected <= seen, "Driver detection preceded the checkpoint")
        proof.expect("driver_exit", role="driver", **driver_ref, code=DRIVER_EXIT, source="GetExitCodeProcess")
        proof.expect("driver_loss", phase=at, cause="driver_terminated", basis="retained_signal_and_exit",
                     driver_acknowledgment=False, driver_cleanup=False, driver_journal_used=False)
        proof.expect("witness_active", role="witness", process=records["witness"]["process"],
                     creation=records["witness"]["creation"], source="WaitForSingleObject+GetProcessTimes")
        roles = set(records) - {"witness"}
        proof.expect("pre_force_state", active_roles=sorted(roles), jobs=job_state(roles, active=True),
                     source="WaitForSingleObject+QueryInformationJobObject")
        proof.expect("recovery_start", start_ns=detected, target="guard", budget_ms=RECOVERY_MS)
        force, force_at = proof.expect("guard_termination", target="guard", requested_exit=RECOVERED_EXIT,
                                       succeeded=lambda value: type(value) is bool,
                                       error=lambda value: type(value) is int and value >= 0,
                                       source="TerminateJobObject")
        require(force["succeeded"] is (force["error"] == 0), "Guard termination result is contradictory")
        exits = {}
        observed_until = force_at
        for role in sorted(roles):
            if proof.next_kind() != "process_exit" or proof.events[proof.index][0].get("role") != role:
                continue
            exit_row, observed_until = proof.expect(
                "process_exit", role=role, process=records[role]["process"], creation=records[role]["creation"],
                code=VALID_EXIT, source="WaitForSingleObject+GetExitCodeProcess")
            if force["succeeded"]:
                require(exit_row["code"] == RECOVERED_EXIT,
                        f"Guard exit for {role} was {exit_row['code']}, expected {RECOVERED_EXIT}")
            exits[role] = exit_row["code"]
        final, recorded = proof.expect("recovery_end", end_ns=lambda value: type(value) is int,
                                      elapsed_ns=lambda value: type(value) is int and value >= 0,
                                      jobs=lambda value: value is None or type(value) is dict,
                                      gap=lambda value: value is None or value in GAPS,
                                      source="QueryInformationJobObject")
        elapsed = final["elapsed_ns"]
        require(observed_until <= final["end_ns"] <= recorded and final["end_ns"] - detected == elapsed,
                "Invalid driver recovery clock")
        settled = final["gap"] is None
        if settled:
            require(force["succeeded"] and elapsed <= BUDGET_NS and roles == exits.keys(),
                    "Unproved or unbounded guard settlement")
            require(type(final["jobs"]) is dict and final["jobs"].keys() == set(JOBS),
                    "Settled recovery requires every job observation")
            for scope, expected in job_state(roles, active=False).items():
                job = final["jobs"][scope]
                require(type(job) is dict and job == expected and type(job["active"]) is int and type(job["total"]) is int,
                        "Invalid final job accounting")
        else:
            require(final["jobs"] is None and (final["gap"] == "guard_request_failed") == (not force["succeeded"]),
                    "Unsettled recovery cannot claim final accounting")
        if case == WITHHELD:
            require(final["gap"] == "fixture_observation_withheld" and force["succeeded"]
                    and roles == exits.keys() and elapsed <= BUDGET_NS, "Withheld observation did not stay unavailable")
        if case == MISSING:
            require(driver_data is None, "Missing-journal scenario unexpectedly has an attachment")
        present = driver_data is not None
        require(attachment.keys() == {"file","read_only","same_file","mutation_denied"}
                and all(attachment[key] is present for key in ("read_only","same_file","mutation_denied"))
                and (token(attachment["file"]) if present else attachment["file"] is None),
                "Invalid independent attachment inspection")
        fields = attachment_fields(driver_data, attachment, checkpoint, at)
        proof.expect("driver_attachment", **fields)
        proof.expect("unavailable", fixture_eof="unavailable", actor_terminal_reads=list(PIPE_ROLES),
                     process_exits=sorted(roles - exits.keys()))
        proof.expect("terminal", case=case, phase=at, recovery="settled" if settled else "unsettled",
                     outcome="unavailable", process=records["witness"]["process"])
        require(proof.index == len(events), "Duplicate or trailing witness records")
        return {
            "valid": True, "case": case, "phase": at, "outcome": "unavailable",
            "recovery": "settled" if settled else "unsettled", "gap": final["gap"],
            "driver_exit": DRIVER_EXIT, "driver_observation_access": OBSERVE_PROCESS,
            "witness_alive_after_driver_exit": True, "guard_termination_succeeded": force["succeeded"],
            "guard_exit_requested": RECOVERED_EXIT, "controller_released": at != "before_release",
            "jobs": final["jobs"], "exit_codes": exits, "elapsed_ns": elapsed, "fixture_eof": "unavailable",
            "driver_journal": fields["validation"], "driver_journal_preserved": False,
            "driver_journal_read_only": attachment["read_only"], "driver_journal_same_file": attachment["same_file"],
            "driver_journal_mutation_denied": attachment["mutation_denied"], "driver_acknowledgment": False,
            "driver_journal_used_for_recovery": False,
        }
    except (ValueError, EOFError, KeyError, AttributeError, TypeError, TimeoutError, RecursionError) as error:
        return {"valid": False, "outcome": "invalid", "reason": str(error)}
