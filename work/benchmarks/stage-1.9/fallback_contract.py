"""Strict, separate driver journal bound to the untouched witness bytes."""

from hashlib import sha256

from stage_boundary import (ACTORS, FALLBACK_EXIT, FALLBACK_PHASES, JOBS, OBSERVE_PROCESS, PRE_JOURNAL_EXIT,
                            PRE_JOURNAL_LOSS, PROCESS_TERMINATE, THREAD_RESUME_MASK, WITNESS_EXIT)
from boundary import MEMBERSHIP, RECOVERY_MS, WITNESS_MASKS
from contract import require
from journal import Evidence, PIPE_ROLES, VALID_EXIT, validate as validate_stage18
from witness import rows, token


SCHEMA = "wpai.benchmark.driver-witness-loss-fallback.v1"
NANOSECONDS = RECOVERY_MS * 1_000_000
FIXED = ("driver", "controller", "witness")
MASKS = {"jobs": WITNESS_MASKS, "process_observe": OBSERVE_PROCESS, "witness_terminate": PROCESS_TERMINATE,
         "thread_resume": THREAD_RESUME_MASK, "checkpoint_hold": 0}
CAUSES = ("injected", "witness_exited", "checkpoint_deadline")
GAPS = ("fixture_observation_failed", "job_observation_unavailable", "process_exit_unavailable", "deadline",
        "guard_request_failed")
TRIGGER_SOURCES = {"injected": "checkpoint", "witness_exited": "process_handle",
                   "checkpoint_deadline": "bounded_status_wait"}


def scope_roles(scope, roles):
    return sorted(role for role in roles if scope in MEMBERSHIP.get(role, ()))


def required_roles(phase):
    return FIXED if phase in ("before_release", PRE_JOURNAL_LOSS) else (*FIXED, *ACTORS)


def snapshot_record(data):
    if data is None:
        return None
    return {"bytes": len(data), "sha256": sha256(data).hexdigest()}


def classify_witness(data):
    if data is None:
        return "missing"
    result = validate_stage18(data)
    require(not result["valid"] and result["outcome"] in ("incomplete", "invalid"),
            "Fallback cannot certify a finalized witness journal")
    return result["outcome"]


def checkpoint_prefix(data, phase):
    """Reuse Stage 1.8.1's causal parser up to its existing suspended fault gate."""
    require(data is not None, "Missing witness journal at fault checkpoint")
    events, truncated = rows(data)
    end = "witness_ready" if phase == "before_release" else "checkpoint"
    require(events and not truncated and events[-1][0]["event"] == end, "Unsafe or incomplete checkpoint")
    proof = Evidence(events)
    try:
        proof.boot("normal" if phase == "before_release" else phase)
        if phase != "before_release":
            proof.fault(phase)
    except EOFError:
        require(proof.index == len(events), "Unexpected witness checkpoint evidence")
    else:
        raise ValueError("A completed witness journal cannot be a fault checkpoint")
    return proof.identities


class Proof(Evidence):
    def expect(self, event, **fields):
        return super().expect(event, actor="driver", **fields)

    def registered(self, role):
        row, _ = self.expect("registered", role=role, jobs=list(MEMBERSHIP.get(role, ())), process=token,
                             creation=token, source="GetProcessTimes+IsProcessInJob")
        require(row["process"] not in self.identities.values() and row["creation"] not in self.creations,
                "Reused fallback process or creation identity")
        self.identities[role] = row["process"]
        self.creations.add(row["creation"])


def validate_fallback(data, witness_data):
    """Validate the recovery proof and the actual presence or absence of witness bytes."""
    try:
        events, truncated = rows(data)
        require(events and not truncated, "Fallback evidence is empty or truncated")
        proof = Proof(events)
        head, _ = proof.expect("start", schema=SCHEMA, phase=lambda value: value in FALLBACK_PHASES)
        phase = head["phase"]
        pre_journal = phase == PRE_JOURNAL_LOSS
        proof.expect("boundary", access=MASKS, bootstrap_closed=True, source="NtQueryObject")
        for role in FIXED:
            proof.registered(role)
        for role in required_roles(phase)[len(FIXED):]:
            if proof.next_kind() != "registered":
                break
            proof.registered(role)
        expected_roles = required_roles(phase)
        roles = tuple(proof.identities)
        boot_roles = set(roles) - {"driver", "witness"}
        witness = proof.identities["witness"]
        controller = proof.identities["controller"]
        driver = proof.identities["driver"]
        sampled = {}
        for scope in JOBS:
            members = scope_roles(scope, roles)
            sampled[scope] = {"active": len(members), "members": members, "total": len(members)}
        checkpointed = proof.next_kind() == "checkpoint"
        if checkpointed:
            require(not pre_journal, "Pre-journal loss cannot have a witness checkpoint")
            require(roles == expected_roles, "Checkpoint has missing process registrations")
            refs = checkpoint_prefix(witness_data, phase)
            proof.expect("checkpoint", phase=phase, witness=snapshot_record(witness_data), refs=refs,
                         released=phase != "before_release")
            proof.expect("checkpoint_jobs", jobs=sampled, source="WaitForSingleObject+QueryInformationJobObject")
        trigger, _ = proof.expect("trigger", cause=lambda value: value in CAUSES, process=witness,
                                  source=lambda value: value in ("checkpoint", "process_handle", "bounded_status_wait"))
        cause = trigger["cause"]
        require(trigger["source"] == TRIGGER_SOURCES[cause] and checkpointed == (cause == "injected"),
                "Witness fault trigger lacks its independent basis")
        if pre_journal:
            require(cause == "witness_exited" and witness_data is None,
                    "Pre-journal loss requires an independent exit and an absent journal")
        if cause != "witness_exited":
            proof.expect("witness_termination", process=witness, requested_exit=WITNESS_EXIT, succeeded=True,
                         source="TerminateProcess")
        signal, signaled_at = proof.expect("witness_signaled", process=witness, status=0, source="WaitForSingleObject",
                                           observed_ns=lambda value: type(value) is int and value >= 0)
        require(signal["observed_ns"] <= signaled_at, "Invalid witness detection clock")
        witness_exit, _ = proof.expect("witness_exit", process=witness, code=VALID_EXIT, source="GetExitCodeProcess")
        if cause == "injected":
            require(witness_exit["code"] == WITNESS_EXIT, "Wrong injected witness exit")
        if pre_journal:
            require(witness_exit["code"] == PRE_JOURNAL_EXIT, "Wrong pre-journal witness exit")
        proof.expect("witness_loss", process=witness, basis="retained_signal_and_exit")
        controller_state, _ = proof.expect("controller_state", process=controller,
                                           signaled=lambda value: type(value) is bool,
                                           released=lambda value: type(value) is bool,
                                           source="WaitForSingleObject")
        if cause == "injected" or pre_journal:
            released = phase not in ("before_release", PRE_JOURNAL_LOSS)
            require(not controller_state["signaled"] and controller_state["released"] == released,
                    "The controller did not survive until driver recovery")
            proof.expect("pre_guard_jobs", active_roles=sorted(boot_roles), jobs=sampled,
                         source="WaitForSingleObject+QueryInformationJobObject")
        start, begin = proof.expect("recovery_started", start_ns=lambda value: type(value) is int and value >= 0,
                                    target="guard", budget_ms=RECOVERY_MS)
        require(start["start_ns"] == signal["observed_ns"] <= begin, "Recovery did not start at witness detection")
        force, force_at = proof.expect("guard_termination", target="guard", requested_exit=FALLBACK_EXIT,
                                       succeeded=lambda value: type(value) is bool,
                                       error=lambda value: type(value) is int and value >= 0,
                                       source="TerminateJobObject")
        require(force["succeeded"] is (force["error"] == 0), "Inconsistent guard termination result")
        observed, recorded_at = proof.expect(
            "recovery_observed", end_ns=lambda value: type(value) is int and value >= 0,
            elapsed_ns=lambda value: type(value) is int and value >= 0,
            jobs=lambda value: value is None or type(value) is dict,
            exits=lambda value: type(value) is dict, gap=lambda value: value is None or value in GAPS,
            source="QueryInformationJobObject+GetExitCodeProcess")
        elapsed = observed["elapsed_ns"]
        require(force_at <= observed["end_ns"] <= recorded_at and observed["end_ns"] - start["start_ns"] == elapsed,
                "Recovery clock is inconsistent")
        exits = observed["exits"]
        require(exits.keys() <= boot_roles and all(VALID_EXIT(code) for code in exits.values()),
                "Unregistered or invalid fallback exit")
        settled = observed["gap"] is None
        if settled:
            jobs = observed["jobs"]
            require(force["succeeded"] and elapsed <= NANOSECONDS and jobs is not None and set(jobs) == set(JOBS)
                    and exits.keys() == boot_roles, "Unproved or unbounded fallback settlement")
            if pre_journal:
                require(exits["controller"] == FALLBACK_EXIT, "Wrong suspended controller exit")
            for scope, job in jobs.items():
                total = len(scope_roles(scope, roles))
                require(type(job) is dict and job.keys() == {"active", "members", "total"}
                        and type(job["active"]) is int and job["active"] == 0 and job["members"] == []
                        and type(job["total"]) is int and job["total"] == total, "Fallback job accounting differs")
        else:
            require(observed["jobs"] is None and (observed["gap"] == "guard_request_failed") == (not force["succeeded"]),
                    "Unsettled recovery must preserve its unavailable accounting")
        attachment = snapshot_record(witness_data)
        attached = attachment is not None
        journal_state = classify_witness(witness_data)
        proof.expect("witness_attachment", at_loss=attachment, after_recovery=attachment, validation=journal_state,
                     same_file=attached, mutation_denied=attached,
                     source="read_only_descriptor" if attached else "path_absence")
        proof.expect("observations_unavailable", fixture_eof="unavailable", actor_terminal_reads=list(PIPE_ROLES),
                     exits=sorted(boot_roles - exits.keys()), registrations=sorted(set(expected_roles) - set(roles)))
        proof.expect("terminal", phase=phase, outcome="unavailable", recovery="settled" if settled else "unsettled",
                     process=driver)
        require(proof.index == len(events), "Duplicate or trailing fallback events")
        return {"valid": True, "phase": phase, "outcome": "unavailable", "recovery": "settled" if settled else "unsettled",
                "witness_exit": witness_exit["code"], "controller_released": controller_state["released"],
                "controller_signaled_before_guard": controller_state["signaled"], "cause": cause,
                "guard_termination_succeeded": force["succeeded"], "jobs": observed["jobs"], "registered": list(roles),
                "exit_codes": exits, "elapsed_ns": elapsed, "gap": observed["gap"], "witness_journal": journal_state,
                "witness_journal_preserved": attached, "fixture_eof": "unavailable"}
    except (ValueError, EOFError, KeyError, AttributeError, TypeError, TimeoutError, RecursionError) as error:
        return {"valid": False, "outcome": "invalid", "reason": str(error)}
