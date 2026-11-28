"""Inject only the driver failure and verify the witness's independent recovery."""

from contextlib import ExitStack
from functools import lru_cache
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import time

from boundary_110 import (DRIVER_EXIT, FALLBACK_NAME, MISSING, RECOVERY_NAME, SCENARIOS, WITNESS_PATH, WITHHELD,
                          driver_tokens, inspect_attachment, launch, read_journal, read_only, win)
from boundary import OBSERVE_PROCESS, RECOVERY_MS, RUN_SECONDS, rights, wait_until
from contract import require
from driver import pipe
from proof import validate, validate_ready
from scenarios import normal_control
from stage_boundary import PROCESS_TERMINATE, next_status, observe, restrict_child


def read_checkpoint(path, *, writer_live):
    with read_only(path, writer_live=writer_live) as reader:
        return read_journal(reader)[0]


def run_case(case):
    require(case in SCENARIOS, "Unknown Stage 1.10 fault case")
    secret = os.urandom(32)
    with TemporaryDirectory(prefix="wpai-driver-loss-") as private, ExitStack() as stack:
        scratch = Path(private)
        checkpoint_path = scratch.joinpath(*WITNESS_PATH)
        output = checkpoint_path.parent / RECOVERY_NAME
        driver_path = scratch / FALLBACK_NAME
        inbound, outbound = pipe(stack)
        driver = restrict_child(launch("driver_adapter", [case, str(scratch), secret.hex()], [outbound]),
                                stack, inject=True)
        outbound.close()
        require(rights(driver.observer.handle) == OBSERVE_PROCESS and rights(driver.terminator.value) == PROCESS_TERMINATE,
                "Harness did not retain narrowly scoped driver handles")
        retained = driver_tokens(secret, driver.observer.identity)
        witness = None
        driver.resume()
        try:
            packet, _ = next_status(win.Reader(inbound.value), driver.observer, time.monotonic() + RUN_SECONDS)
            require(packet is not None and packet.keys() == {"kind", "pid", "created"} and packet["kind"] == "armed"
                    and type(packet["pid"]) is int and 0 < packet["pid"] <= 0xffffffff
                    and type(packet["created"]) is int and packet["created"] > 0, "Driver did not arm the required checkpoint")
            witness = observe(win.Identity(packet["pid"], packet["created"]), stack)
            require(witness.identity != driver.observer.identity and not witness.signaled(),
                    "Witness must be a distinct live process")
            checkpoint = read_checkpoint(checkpoint_path, writer_live=True)
            validate_ready(read_checkpoint(output, writer_live=True), checkpoint, retained, case)
            require(not driver.observer.signaled(), "Driver exited before fault injection")
            driver.terminate(DRIVER_EXIT)
            deadline = time.monotonic() + RECOVERY_MS / 1000 + 3
            wait_until(driver.observer.signaled, deadline)
            require(driver.observer.exit_code() == DRIVER_EXIT, "Harness did not observe the requested driver exit")
            # Both inspections are after the driver's real process signal. The harness has no job handle.
            initial = inspect_attachment(driver_path, secret)
            wait_until(witness.signaled, deadline)
            require(witness.exit_code() == 0, "Independent driver-loss witness failed")
            driver_data, attachment = inspect_attachment(driver_path, secret)
            require(initial == (driver_data, attachment), "Driver evidence changed after its process exited")
            require(checkpoint == read_checkpoint(checkpoint_path, writer_live=False), "Verified checkpoint changed")
            raw = read_checkpoint(output, writer_live=False)
            result = validate(raw, checkpoint, driver_data, retained, attachment)
            require(result["valid"], f"Independent harness validation failed: {result.get('reason')}")
            require(result["recovery"] == ("unsettled" if case == WITHHELD else "settled")
                    and result["driver_journal"] == ("missing" if case == MISSING else "incomplete"),
                    "Live driver-loss scenario did not meet its evidence contract")
            return raw, checkpoint, driver_data, retained, attachment, result
        finally:
            if not driver.observer.signaled():
                driver.terminate(DRIVER_EXIT)
                wait_until(driver.observer.signaled, time.monotonic() + RECOVERY_MS / 1000)
            if witness is not None and not witness.signaled():
                wait_until(witness.signaled, time.monotonic() + RECOVERY_MS / 1000)


@lru_cache(maxsize=1)
def driver_losses():
    return {case: run_case(case) for case in SCENARIOS}
