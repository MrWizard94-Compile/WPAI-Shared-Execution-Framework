"""Run the accepted Stage 1.9 driver up to its verified held checkpoint."""

from contextlib import ExitStack
from pathlib import Path
import sys
import time
from types import SimpleNamespace
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parent))
from boundary_110 import FALLBACK_NAME, MISSING, SCENARIOS, WITNESS_PATH, launch, phase, win
from boundary import OBSERVE_PROCESS, RUN_SECONDS, deny_network, received, rights, send, wait_until
from contract import prepare, require
from driver import own
from fallback_driver import Driver
import stage_boundary
from witness import Ledger


class HeldDriver(Driver):
    def __init__(self, *args, status, journal):
        super().__init__(*args)
        self.outer_status, self.record_to_disk = status, journal

    def add(self, event, **fields):
        if self.record_to_disk:
            super().add(event, **fields)

    def await_checkpoint(self, statuses):
        result = super().await_checkpoint(statuses)
        require(result == "injected", "Witness did not reach the held checkpoint")
        return result

    def checkpoint(self, data):
        super().checkpoint(data)
        identity = self.witness.observer.identity
        send(self.outer_status, kind="armed", pid=identity.pid, created=identity.created)
        # No acknowledgment can release the driver into its Stage 1.9 recovery path.
        wait_until(self.witness.observer.signaled, time.monotonic() + RUN_SECONDS)
        raise ValueError("Held driver outlived its witness")

    def recover(self, *_args, **_kwargs):
        raise ValueError("Only the independent witness may recover from driver loss")


def run(case, scratch, secret, status):
    require(case in SCENARIOS and scratch.is_dir() and not any(scratch.iterdir()), "Invalid synthetic setup")
    deny_network()
    prepare(scratch / "fixture")
    checkpoint = scratch.joinpath(*WITNESS_PATH)
    checkpoint.parent.mkdir()
    win.protect_scratch(checkpoint.parent)
    (checkpoint.parent / "write-canary").write_bytes(b"Stage 1.10 synthetic write-isolation canary\n")
    with ExitStack() as stack:
        journal = case != MISSING
        if journal:
            output = stack.enter_context(win.open_evidence(scratch / FALLBACK_NAME))
            ledger = Ledger(output)
        else:
            ledger = SimpleNamespace(run=uuid4().hex)
        identity = win.identity(win.current_process())
        grant = own(stack, win.copy_handle(win.current_process(), OBSERVE_PROCESS))
        require(rights(grant.value) == OBSERVE_PROCESS, "Driver observation handle exceeded its grant")

        def witness_bootstrap(witness_case, directory, handles):
            require(witness_case == ("normal" if phase(case) == "before_release" else phase(case)),
                    "Unexpected accepted witness phase")
            return launch("witness_adapter", [case, str(directory), secret, str(identity.pid), str(identity.created)],
                          [*handles, grant])

        # The accepted startup has one fixed witness-launch seam. The substitution is local to this driver.
        original = stage_boundary.launch_witness
        stage_boundary.launch_witness = witness_bootstrap
        try:
            controller, witness, jobs, statuses, blockade = stage_boundary.start(phase(case), scratch, stack)
        finally:
            stage_boundary.launch_witness = original
        grant.close()
        driver = HeldDriver(ledger, phase(case), stack, jobs, controller, witness, status=status, journal=journal)
        driver.run(statuses, checkpoint, blockade, omit_fixture=False)
        raise ValueError("The held driver returned")


if __name__ == "__main__":
    selected, directory, nonce, *handles = sys.argv[1:]
    with ExitStack() as owned:
        channel, = received(owned, handles, 1)
        run(selected, Path(directory), nonce, channel)
