"""Fixed startup and attachment inspection for the driver-loss experiment."""

import _winapi
from hashlib import sha256
import hmac
import os
from pathlib import Path
import subprocess
import sys

SOURCE = Path(__file__).resolve().parent
ROOT = SOURCE.parents[2]
STAGE_19 = SOURCE.parent / "stage-1.9"
sys.path.append(str(STAGE_19))

from stage_boundary import PHASES, journal_exists, mutation_blocked, read_journal, read_only, win
from contract import canonical, require
from fallback_driver import FALLBACK_NAME, WITNESS_PATH


DRIVER_EXIT = 97
POLL_MS = 25
WITHHELD = "fixture_observation_withheld"
MISSING = "driver_journal_missing"
SCENARIOS = (*PHASES, WITHHELD, MISSING)
RECOVERY_NAME = "driver-loss-witness.jsonl"


def phase(case):
    return {WITHHELD: "actors_verified", MISSING: "before_release"}.get(case, case)


def identity_token(secret, label, *fields):
    return hmac.new(secret, canonical([label, *fields]), sha256).hexdigest()


def driver_tokens(secret, identity):
    return {"process": identity_token(secret, "driver-process", identity.pid),
            "creation": identity_token(secret, "driver-creation", identity.pid, identity.created)}


def launch(role, args, handles):
    require(role in ("driver_adapter", "witness_adapter"), "Unexpected Stage 1.10 startup role")
    values = [handle.value for handle in handles]
    argv = [sys.executable, "-I", "-S", "-B", "-W", "error", str(SOURCE / (role + ".py")),
            *args, *(str(value) for value in values)]
    startup = subprocess.STARTUPINFO()
    startup.lpAttributeList = {"handle_list": values}
    try:
        for value in values:
            os.set_handle_inheritable(value, True)
        process, thread, pid, _ = _winapi.CreateProcess(
            sys.executable, subprocess.list2cmdline(argv), None, None, True, win.CREATE_FLAGS,
            {"SystemRoot": os.environ["SystemRoot"]}, str(SOURCE), startup)
    finally:
        for value in values:
            os.set_handle_inheritable(value, False)
    return win.Child(process, thread, pid)


def inspect_attachment(path, secret):
    """Use only after observing the driver process exit."""
    if not journal_exists(path):
        return None, {"file": None, "read_only": False, "same_file": False, "mutation_denied": False}
    with read_only(path, writer_live=False) as guard:
        data, file_id = read_journal(guard)
        require(mutation_blocked(path), "Driver journal allowed write or delete access")
        with read_only(path, writer_live=False) as second:
            require((data, file_id) == read_journal(guard) == read_journal(second),
                    "Driver journal changed during read-only inspection")
    return data, {"file": identity_token(secret, "driver-file", *file_id),
                  "read_only": True, "same_file": True, "mutation_denied": True}
