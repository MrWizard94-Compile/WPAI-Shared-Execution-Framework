"""Run the bounded Windows recovery experiment with a driver-owned ledger."""

from contextlib import ExitStack
import ctypes as c
from hashlib import sha256
import hmac
import os
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
from stage_boundary import (FALLBACK_EXIT, FALLBACK_PHASES, JOBS, PRE_JOURNAL_LOSS, WITNESS_EXIT, job_sample,
                            journal_exists, mutation_blocked, next_status, observe, read_journal, read_only, start, win)
from boundary import MEMBERSHIP, RECOVERY_MS, RUN_SECONDS, deny_network, rights, wait_until
from contract import canonical, prepare, require
from fallback_contract import (FIXED, MASKS, NANOSECONDS, SCHEMA, TRIGGER_SOURCES, checkpoint_prefix, classify_witness,
                               required_roles, scope_roles, snapshot_record, validate_fallback)
from journal import PIPE_ROLES
from witness import Ledger, token


WITNESS_PATH = ("journal", "witness.jsonl")
FALLBACK_NAME = "driver.jsonl"


class Driver:
    def __init__(self, ledger, phase, stack, jobs, controller, witness):
        self.ledger, self.phase, self.stack, self.jobs = ledger, phase, stack, jobs
        self.controller, self.witness = controller, witness
        self.self_identity = win.identity(win.current_process())
        self.secret = os.urandom(32)
        self.processes, self.tokens, self.witness_refs = {}, {}, {}
        self.released = False

    def add(self, event, **fields):
        self.ledger.add(event, actor="driver", **fields)

    def register(self, role, handle, identity):
        scopes = tuple(scope for scope in JOBS if win.in_job(handle, self.jobs[scope]))
        require(scopes == MEMBERSHIP.get(role, ()) and win.identity(handle) == identity, "Driver identity or job mismatch")
        process = hmac.new(self.secret, canonical([self.ledger.run, "process", identity.pid]), sha256).hexdigest()
        creation = hmac.new(self.secret, canonical([self.ledger.run, "creation", identity.pid, identity.created]),
                            sha256).hexdigest()
        require(role not in self.tokens and process not in self.tokens.values(), "Repeated fallback process identity")
        self.tokens[role] = process
        self.add("registered", role=role, jobs=list(scopes), process=process, creation=creation,
                 source="GetProcessTimes+IsProcessInJob")

    def retain(self, role, process):
        self.register(role, process.handle, process.identity)
        self.processes[role] = process

    def register_packet(self, packet):
        role = packet.get("role")
        order = ("witness", "controller", *required_roles(self.phase)[len(FIXED):])
        require(packet.keys() == {"kind", "role", "pid", "created", "witness_ref"}
                and len(self.witness_refs) < len(order) and role == order[len(self.witness_refs)]
                and type(packet["pid"]) is int and 0 < packet["pid"] <= 0xffffffff
                and type(packet["created"]) is int and packet["created"] > 0 and token(packet["witness_ref"]),
                "Unexpected private witness registration")
        identity = win.Identity(packet["pid"], packet["created"])
        if role in self.processes:
            require(self.processes[role].identity == identity, "Witness registration disagrees with driver bootstrap")
        else:
            self.retain(role, observe(identity, self.stack))
        self.witness_refs[role] = packet["witness_ref"]

    def await_checkpoint(self, statuses):
        ready = False
        deadline = time.monotonic() + RUN_SECONDS
        while True:
            packet, cause = next_status(statuses, self.witness.observer, deadline)
            if cause is not None:
                return cause
            require(self.phase != PRE_JOURNAL_LOSS, "Pre-journal witness emitted a status")
            if packet.get("kind") == "registered":
                self.register_packet(packet)
            elif packet == {"kind": "ready"}:
                require(not ready and self.witness_refs.keys() == {"witness", "controller"},
                        "Witness readiness lacked bootstrap identities")
                ready = True
                if self.phase == "before_release":
                    return "injected"
                self.controller.resume()
                self.released = True
            else:
                require(ready and packet == {"kind": "inject", "case": self.phase}
                        and tuple(self.tokens) == required_roles(self.phase), "Unexpected synthetic checkpoint")
                return "injected"

    def active_jobs(self, roles):
        require(all(not self.processes[role].signaled() for role in roles),
                "An owned process exited before the fault")
        live = {scope: job_sample(job, self.processes) for scope, job in self.jobs.items()}
        for scope, job in live.items():
            members = scope_roles(scope, self.processes)
            require(job == {"active": len(members), "members": members, "total": len(members)},
                    "Checkpoint job membership differs")
        return live

    def checkpoint(self, data):
        require(checkpoint_prefix(data, self.phase) == self.witness_refs,
                "Durable witness prefix disagrees with its registrations")
        live = self.active_jobs(self.processes)
        self.add("checkpoint", phase=self.phase, witness=snapshot_record(data), refs=self.witness_refs,
                 released=self.released)
        self.add("checkpoint_jobs", jobs=live, source="WaitForSingleObject+QueryInformationJobObject")

    def recover(self, started, *, omit_fixture):
        guard = self.jobs["guard"].handle
        self.add("recovery_started", target="guard", start_ns=started - self.ledger.origin, budget_ms=RECOVERY_MS)
        succeeded = bool(win.terminate_job(guard, FALLBACK_EXIT))
        error = 0 if succeeded else c.get_last_error()
        self.add("guard_termination", target="guard", requested_exit=FALLBACK_EXIT, succeeded=succeeded, error=error,
                 source="TerminateJobObject")
        final, gap = None, None
        if succeeded:
            try:
                deadline = (started + NANOSECONDS) / 1_000_000_000
                wait_until(lambda: all(job.accounting().active == 0 for scope, job in self.jobs.items()
                                       if not omit_fixture or scope != "fixture"), deadline)
                wait_until(lambda: all(process.signaled() for role, process in self.processes.items()
                                       if role != "witness"), deadline)
                if omit_fixture:
                    gap = "fixture_observation_failed"
                else:
                    final = {scope: job_sample(job, self.processes) for scope, job in self.jobs.items()}
                    require(all(job == {"active": 0, "members": [], "total": len(scope_roles(scope, self.processes))}
                                for scope, job in final.items()), "Independent job accounting disagrees")
            except TimeoutError:
                gap = "deadline"
            except (OSError, ValueError):
                gap = "job_observation_unavailable"
        else:
            gap = "guard_request_failed"
        exits = {}
        for role, process in self.processes.items():
            if role == "witness":
                continue
            try:
                if process.signaled():
                    exits[role] = process.exit_code()
            except OSError:
                gap = gap or "process_exit_unavailable"
        ended = time.monotonic_ns()
        if succeeded and ended - started > NANOSECONDS:
            gap = "deadline"
        self.add("recovery_observed", end_ns=ended - self.ledger.origin, elapsed_ns=ended - started,
                 jobs=final if gap is None else None, exits=exits, gap=gap,
                 source="QueryInformationJobObject+GetExitCodeProcess")
        return exits, gap

    def run(self, status, witness_path, blockade, *, omit_fixture):
        self.add("start", schema=SCHEMA, phase=self.phase)
        access = {"jobs": {scope: rights(job.handle) for scope, job in self.jobs.items()},
                  "process_observe": rights(self.controller.observer.handle),
                  "witness_terminate": rights(self.witness.terminator.value),
                  "thread_resume": rights(self.witness.thread.value), "checkpoint_hold": rights(blockade.value)}
        require(access == MASKS and access["process_observe"] == rights(self.witness.observer.handle)
                and access["thread_resume"] == rights(self.controller.thread.value),
                "Driver's effective recovery rights differ")
        self.add("boundary", access=access, bootstrap_closed=True, source="NtQueryObject")
        self.register("driver", win.current_process(), self.self_identity)
        self.retain("controller", self.controller.observer)
        self.retain("witness", self.witness.observer)
        self.witness.resume()
        cause = self.await_checkpoint(status)
        initial = None
        if cause == "injected":
            reader = self.stack.enter_context(read_only(witness_path, writer_live=True))
            initial = read_journal(reader)
            self.checkpoint(initial[0])
        witness_token = self.tokens["witness"]
        self.add("trigger", cause=cause, process=witness_token, source=TRIGGER_SOURCES[cause])
        if cause != "witness_exited":
            self.witness.terminate(WITNESS_EXIT)
            self.add("witness_termination", process=witness_token, requested_exit=WITNESS_EXIT, succeeded=True,
                     source="TerminateProcess")
        wait_until(self.witness.observer.signaled, time.monotonic() + RECOVERY_MS / 1000)
        started = time.monotonic_ns()
        witness_exit = self.witness.observer.exit_code()
        self.add("witness_signaled", process=witness_token, status=0, observed_ns=started - self.ledger.origin,
                 source="WaitForSingleObject")
        self.add("witness_exit", process=witness_token, code=witness_exit, source="GetExitCodeProcess")
        self.add("witness_loss", process=witness_token, basis="retained_signal_and_exit")
        self.add("controller_state", process=self.tokens["controller"], signaled=self.controller.observer.signaled(),
                 released=self.released, source="WaitForSingleObject")
        if cause == "injected" or self.phase == PRE_JOURNAL_LOSS:
            remaining = sorted(self.processes.keys() - {"witness"})
            self.add("pre_guard_jobs", active_roles=remaining, jobs=self.active_jobs(remaining),
                     source="WaitForSingleObject+QueryInformationJobObject")

        sealed = None
        at_loss = (None, None)
        if journal_exists(witness_path):
            sealed = self.stack.enter_context(read_only(witness_path, writer_live=False))
            at_loss = read_journal(sealed)
        exits, gap = self.recover(started, omit_fixture=omit_fixture)
        if initial is not None:
            require(initial == at_loss == read_journal(reader), "Witness journal changed during termination")
        attached = sealed is not None
        if attached:
            require(mutation_blocked(witness_path), "Kernel did not deny witness journal write and delete access")
            with read_only(witness_path, writer_live=False) as fresh:
                require(at_loss == read_journal(sealed) == read_journal(fresh), "Witness journal changed during recovery")
        else:
            require(not journal_exists(witness_path), "A witness journal appeared after witness loss")
        journal_bytes = at_loss[0]
        attachment = snapshot_record(journal_bytes)
        self.add("witness_attachment", at_loss=attachment, after_recovery=attachment, same_file=attached,
                 mutation_denied=attached, validation=classify_witness(journal_bytes),
                 source="read_only_descriptor" if attached else "path_absence")
        self.add("observations_unavailable", fixture_eof="unavailable", actor_terminal_reads=list(PIPE_ROLES),
                 exits=sorted(self.processes.keys() - {"witness"} - exits.keys()),
                 registrations=sorted(set(required_roles(self.phase)) - self.tokens.keys()))
        require(win.identity(win.current_process()) == self.self_identity, "Driver identity changed")
        self.add("terminal", phase=self.phase, outcome="unavailable", recovery="settled" if gap is None else "unsettled",
                 process=self.tokens["driver"])
        return journal_bytes


def run(phase, scratch, *, omit_fixture=False):
    require(phase in FALLBACK_PHASES and (not omit_fixture or phase == "actors_verified"), "Unknown synthetic experiment")
    require(scratch.is_dir() and not any(scratch.iterdir()), "Experiment requires fresh disposable scratch")
    deny_network()
    prepare(scratch / "fixture")
    witness_path = scratch.joinpath(*WITNESS_PATH)
    witness_path.parent.mkdir()
    win.protect_scratch(witness_path.parent)
    (witness_path.parent / "write-canary").write_bytes(b"Stage 1.9 synthetic write-isolation canary\n")
    fallback_path = scratch / FALLBACK_NAME
    with ExitStack() as stack:
        writer = stack.enter_context(win.open_evidence(fallback_path))
        controller, witness, jobs, statuses, blockade = start(phase, scratch, stack)
        driver = Driver(Ledger(writer), phase, stack, jobs, controller, witness)
        try:
            witness_bytes = driver.run(statuses, witness_path, blockade, omit_fixture=omit_fixture)
            result = validate_fallback(fallback_path.read_bytes(), witness_bytes)
            require(result["valid"], f"Driver rejected its fallback journal: {result.get('reason')}")
        finally:
            # Recovery normally records this request itself. This path also protects readers after an internal error.
            if not witness.observer.signaled():
                witness.terminate(WITNESS_EXIT)
                wait_until(witness.observer.signaled, time.monotonic() + RECOVERY_MS / 1000)
            if jobs["guard"].accounting().active:
                win.checked(win.terminate_job(jobs["guard"].handle, FALLBACK_EXIT))
                wait_until(lambda: jobs["guard"].accounting().active == 0, time.monotonic() + RECOVERY_MS / 1000)
            blockade.close()


if __name__ == "__main__":
    selected, directory, observation = sys.argv[1:]
    require(observation in ("all", "withhold-fixture"), "Unknown observation mode")
    run(selected, Path(directory), omit_fixture=observation == "withhold-fixture")
