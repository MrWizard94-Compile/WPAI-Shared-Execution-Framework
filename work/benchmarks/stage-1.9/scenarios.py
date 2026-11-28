"""Own the disposable test space outside the fallback driver's process."""

from functools import lru_cache
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from stage_boundary import FALLBACK_PHASES, PHASES, PRE_JOURNAL_LOSS, SOURCE, STORAGE_LIMIT, journal_exists
from contract import require
from driver import run_case as run_stage18
from fallback_contract import validate_fallback
from fallback_driver import FALLBACK_NAME, WITNESS_PATH


def read_capture(path):
    with path.open("rb") as stream:
        result = stream.read(STORAGE_LIMIT + 1)
    require(len(result) <= STORAGE_LIMIT, "Capture exceeded its journal limit")
    return result


def run_fault(phase, *, omit_fixture=False):
    require(phase in FALLBACK_PHASES and (not omit_fixture or phase == "actors_verified"), "Unknown fallback scenario")
    mode = "withhold-fixture" if omit_fixture else "all"
    with TemporaryDirectory(prefix="wpai-witness-loss-") as fresh:
        scratch = Path(fresh)
        command = [sys.executable, "-I", "-S", "-B", "-W", "error", str(SOURCE/"fallback_driver.py"),
                   phase, str(scratch), mode]
        subprocess.run(command, cwd=SOURCE, env={"SystemRoot": os.environ["SystemRoot"]},
                       check=True, timeout=65)
        fallback = read_capture(scratch / FALLBACK_NAME)
        witness_path = scratch.joinpath(*WITNESS_PATH)
        witness = read_capture(witness_path) if journal_exists(witness_path) else None
        result = validate_fallback(fallback, witness)
        require(result["valid"], f"Independent fallback validation failed: {result.get('reason')}")
        expected_cause = "witness_exited" if phase == PRE_JOURNAL_LOSS else "injected"
        require(result["recovery"] == ("unsettled" if omit_fixture else "settled")
                and result["cause"] == expected_cause, "Required fault scenario did not complete")
        return fallback, witness, result


@lru_cache(maxsize=1)
def fault_cases():
    return {**{phase: run_fault(phase) for phase in PHASES},
            "fixture_observation_failed": run_fault("actors_verified", omit_fixture=True),
            PRE_JOURNAL_LOSS: run_fault(PRE_JOURNAL_LOSS)}


def normal_control():
    return run_stage18("normal")[1]
