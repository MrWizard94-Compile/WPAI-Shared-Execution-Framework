"""Observe the actual driver handle and recover independently after it signals."""

from contextlib import ExitStack
import ctypes as c
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
from boundary_110 import (FALLBACK_NAME, POLL_MS, RECOVERY_NAME, SCENARIOS, WITNESS_PATH, WITHHELD,
                          driver_tokens, inspect_attachment, phase, read_journal, read_only, win)
from boundary import (JOBS, OBSERVE_PROCESS, RECOVERED_EXIT, RECOVERY_MS, WITNESS_MASKS, checked_jobs, deny_network,
                      receive, received, rights, wait_until)
from contract import require
from fallback_contract import checkpoint_prefix, scope_roles, snapshot_record
from independent import ControllerClosed
from journal import PIPE_ROLES
from proof import BUDGET_NS, SCHEMA, attachment_fields, validate
from witness import Ledger
from witness_bridge import WitnessWithRegistrations


class RetainedDriver(win.Process):
    def __init__(self, handle, expected):
        require(rights(handle) == OBSERVE_PROCESS, "Witness received excessive driver access")
        self.handle = handle
        self.identity = win.identity(handle)
        require(self.identity == expected and not self.signaled(), "Retained driver identity differs")


class DriverExited(Exception):
    def __init__(self, observed_ns, code):
        self.observed_ns, self.code = observed_ns, code


class DriverLossWitness(WitnessWithRegistrations):
    def __init__(self, *args, driver, secret, case, checkpoint, output):
        super().__init__(*args)
        self.driver, self.secret, self.scenario = driver, secret, case
        self.checkpoint_path, self.output = checkpoint, output
        self.checkpoint_data = None
        self.registrations = {}
        self.driver_ref = driver_tokens(secret, driver.identity)

    def emit(self, event, **fields):
        self.output.add(event, actor="witness", **fields)

    def record(self, event, actor="witness", **fields):
        super().record(event, actor=actor, **fields)
        if event == "registered":
            self.registrations[fields["role"]] = {key: fields[key] for key in ("process", "creation")}
            self.emit("registered", **fields)
        if event == "checkpoint" or (event == "witness_ready" and phase(self.scenario) == "before_release"):
            at = phase(self.scenario)
            with read_only(self.checkpoint_path, writer_live=True) as reader:
                self.checkpoint_data, _ = read_journal(reader)
            require(checkpoint_prefix(self.checkpoint_data, at) == self.tokens, "Witness checkpoint identities differ")
            self.emit("checkpoint", phase=at, controller_released=at != "before_release",
                      fixture_gate_held=at == "in_flight", stage18=snapshot_record(self.checkpoint_data))

    def check_driver(self):
        if self.driver.signaled():
            observed = time.monotonic_ns()
            require(win.identity(self.driver.handle) == self.driver.identity, "Driver creation identity changed")
            raise DriverExited(observed, self.driver.exit_code())

    def watched_read(self):
        while True:
            self.check_driver()
            now = time.monotonic()
            if now >= self.deadline:
                raise TimeoutError("Driver signal not observed before the checkpoint deadline")
            try:
                packet = receive(self.incoming, min(self.deadline, now + POLL_MS / 1000))
            except TimeoutError:
                continue
            self.check_driver()
            return packet

    def await_driver_exit(self):
        def still_waiting():
            self.check_driver()
            return False

        wait_until(still_waiting, self.deadline)

    def next_packet(self):
        packet = self.watched_read()
        if packet is None:
            if self.checkpoint_data is not None:
                self.await_driver_exit()
            raise ControllerClosed("Controller closed before a verified driver-loss checkpoint")
        return packet

    def detect_terminal(self):
        require(self.watched_read() is None, "Unexpected controller packet at the held checkpoint")
        self.await_driver_exit()

    def emit_start(self):
        scopes = [scope for scope, job in self.jobs.items() if win.in_job(self.driver.handle, job)]
        require(not scopes, "Driver belongs to a synthetic job")
        self.emit("start", schema=SCHEMA, case=self.scenario)
        self.emit("permissions", driver_access=rights(self.driver.handle),
                  jobs={scope: rights(job.handle) for scope, job in self.jobs.items()}, poll_ms=POLL_MS,
                  source="NtQueryObject")
        self.emit("driver_registered", **self.driver_ref, jobs=scopes,
                  source="GetProcessId+GetProcessTimes+IsProcessInJob")

    def settle(self, started, roles):
        deadline = (started + BUDGET_NS) / 1_000_000_000
        withheld = self.scenario == WITHHELD
        wait_until(lambda: all(job.accounting().active == 0 for scope, job in self.jobs.items()
                               if not withheld or scope != "fixture")
                   and all(self.processes[role].signaled() for role in roles), deadline)
        if withheld:
            return None, "fixture_observation_withheld"
        return {scope: self.sample(scope, [], len(scope_roles(scope, roles))) for scope in JOBS}, None

    def recover_driver(self, observation):
        require(self.checkpoint_data is not None, "Driver died before the verified checkpoint")
        at = phase(self.scenario)
        started = observation.observed_ns
        self.emit("driver_signal", role="driver", **self.driver_ref, status=0,
                  observed_ns=started - self.output.origin, source="WaitForSingleObject")
        self.emit("driver_exit", role="driver", **self.driver_ref, code=observation.code, source="GetExitCodeProcess")
        self.emit("driver_loss", phase=at, cause="driver_terminated", basis="retained_signal_and_exit",
                  driver_acknowledgment=False, driver_cleanup=False, driver_journal_used=False)
        self.assert_active("witness")
        self.emit("witness_active", role="witness", **self.registrations["witness"],
                  source="WaitForSingleObject+GetProcessTimes")
        roles = sorted(self.processes.keys() - {"witness"})
        for role in roles:
            self.assert_active(role)
        live = {}
        for scope in JOBS:
            members = scope_roles(scope, roles)
            live[scope] = self.sample(scope, members, len(members))
        self.emit("pre_force_state", active_roles=roles, jobs=live, source="WaitForSingleObject+QueryInformationJobObject")
        self.emit("recovery_start", start_ns=started - self.output.origin, target="guard", budget_ms=RECOVERY_MS)
        succeeded = bool(win.terminate_job(self.jobs["guard"].handle, RECOVERED_EXIT))
        error = 0 if succeeded else c.get_last_error()
        self.emit("guard_termination", target="guard", requested_exit=RECOVERED_EXIT,
                  succeeded=succeeded, error=error, source="TerminateJobObject")
        jobs, gap = None, "guard_request_failed"
        if succeeded:
            try:
                jobs, gap = self.settle(started, roles)
            except TimeoutError:
                gap = "deadline"
            except (OSError, ValueError):
                gap = "observation_unavailable"
        exits = {}
        for role in roles:
            try:
                process = self.processes[role]
                require(win.identity(process.handle) == process.identity, "Retained process identity changed")
                if process.signaled():
                    exits[role] = process.exit_code()
            except (OSError, ValueError):
                gap = gap or "observation_unavailable"
            if role in exits:
                self.emit("process_exit", role=role, **self.registrations[role], code=exits[role],
                          source="WaitForSingleObject+GetExitCodeProcess")
        ended = time.monotonic_ns()
        if succeeded and ended - started > BUDGET_NS:
            gap = "deadline"
        self.emit("recovery_end", end_ns=ended - self.output.origin, elapsed_ns=ended - started,
                  jobs=jobs if gap is None else None, gap=gap, source="QueryInformationJobObject")
        return sorted(set(roles) - exits.keys()), gap

    def run(self, report, driver_path):
        self.emit_start()
        try:
            self.observe()
        except DriverExited as loss:
            unavailable, gap = self.recover_driver(loss)
        else:
            raise ValueError("Fault witness completed without observing driver loss")
        # Driver bytes play no role in detecting the failure or recovering the guard.
        data, attachment = inspect_attachment(driver_path, self.secret)
        at = phase(self.scenario)
        self.emit("driver_attachment", **attachment_fields(data, attachment, self.checkpoint_data, at))
        self.emit("unavailable", fixture_eof="unavailable", actor_terminal_reads=list(PIPE_ROLES),
                  process_exits=unavailable)
        self.assert_active("witness")
        self.emit("terminal", case=self.scenario, phase=at, outcome="unavailable",
                  recovery="settled" if gap is None else "unsettled", process=self.tokens["witness"])
        result = validate(report.read_bytes(), self.checkpoint_data, data, self.driver_ref, attachment)
        require(result["valid"], f"Witness rejected its driver-loss evidence: {result.get('reason')}")


def main():
    case, directory, nonce, pid, creation, *handles = sys.argv[1:]
    require(case in SCENARIOS, "Unknown driver-loss case")
    secret = bytes.fromhex(nonce)
    require(len(secret) == 32, "Invalid private run identity")
    deny_network()
    scratch = Path(directory)
    checkpoint = scratch.joinpath(*WITNESS_PATH)
    report = checkpoint.parent / RECOVERY_NAME
    with ExitStack() as stack:
        controller, incoming, ack, status, *grants, parent = received(stack, handles, 8)
        driver = RetainedDriver(parent, win.Identity(int(pid), int(creation)))
        jobs = checked_jobs(grants, WITNESS_MASKS)
        with win.open_evidence(checkpoint) as accepted_writer, win.open_evidence(report) as recovery_writer:
            at = phase(case)
            witness = DriverLossWitness("normal" if at == "before_release" else at, Ledger(accepted_writer),
                                        controller, incoming, ack, status, jobs, stack, driver=driver, secret=secret,
                                        case=case, checkpoint=checkpoint, output=Ledger(recovery_writer))
            witness.run(report, scratch / FALLBACK_NAME)


if __name__ == "__main__":
    main()
