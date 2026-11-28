"""Acquire the limited handles needed after the Stage 1.8 witness disappears."""

import _winapi
from contextlib import ExitStack
import ctypes as c
from ctypes import wintypes as w
from dataclasses import dataclass
import msvcrt
import os
from pathlib import Path
from stat import S_ISREG
import subprocess
import sys
import time

SOURCE = Path(__file__).resolve().parent
STAGE_18 = SOURCE.parent / "stage-1.8"
ROOT = SOURCE.parents[2]
sys.path.append(str(STAGE_18))

from boundary import (ACTORS, CONTROLLER_MASKS, JOBS, OBSERVE_PROCESS, WITNESS_MASKS, checked_jobs,
                      launch, receive, rights, snapshot, win)
from contract import require
from driver import own, pipe
from windows import create_file
from witness import LIMIT, LINE_BYTES


PHASES = ("before_release", "actors_verified", "in_flight", "response_verified")
PRE_JOURNAL_LOSS = "pre_journal_loss"
FALLBACK_PHASES = (*PHASES, PRE_JOURNAL_LOSS)
STORAGE_LIMIT = LIMIT * LINE_BYTES
PROCESS_TERMINATE = 0x01
THREAD_SUSPEND_RESUME = 0x02
THREAD_RESUME_MASK = 0x1002  # The kernel adds THREAD_RESUME to THREAD_SUSPEND_RESUME.
WITNESS_EXIT = 94
PRE_JOURNAL_EXIT = 95
FALLBACK_EXIT = 126
GENERIC_READ, GENERIC_WRITE = 0x80000000, 0x40000000
DELETE_ACCESS = 0x00010000
SHARE_READ, SHARE_WRITE = 1, 2
INVALID_HANDLE = w.HANDLE(-1).value
ERROR_SHARING_VIOLATION = 32
OPEN_EXISTING = 3
FILE_ATTRIBUTE_NORMAL = 0x80


def observe(identity, stack):
    process = win.Process(identity.pid, expected=identity)
    stack.callback(process.close)
    require(rights(process.handle) == OBSERVE_PROCESS, "Process handle exceeded wait and query rights")
    return process


def grants(stack, jobs, masks):
    return [own(stack, win.copy_handle(jobs[name].handle, mask)) for name, mask in masks.items()]


@dataclass
class Startup:
    observer: object
    thread: object
    terminator: object

    def resume(self):
        require(win.resume_thread(self.thread.value) == 1, "Expected one suspended startup thread")
        self.thread.close()

    def terminate(self, code):
        win.checked(win.terminate_process(self.terminator.value, code))


def restrict_child(child, stack, *, inject=False):
    try:
        process = observe(win.identity(child.process.value), stack)
        thread = own(stack, win.copy_handle(child.thread.value, THREAD_SUSPEND_RESUME))
        require(rights(thread.value) == THREAD_RESUME_MASK, "Startup handle exceeded resume rights")
        terminate = None
        if inject:
            terminate = own(stack, win.copy_handle(child.process.value, PROCESS_TERMINATE))
            require(rights(terminate.value) == PROCESS_TERMINATE, "Injection handle exceeded termination rights")
    except BaseException:
        child.close()
        raise
    child.thread.close()
    child.process.close()
    return Startup(process, thread, terminate)


def launch_witness(case, scratch, handles):
    """Boot the fixed adapter with the accepted witness's seven private handles."""
    values = [handle.value for handle in handles]
    argv = [sys.executable, "-I", "-S", "-B", "-W", "error", str(SOURCE / "witness_bridge.py"),
            case, str(scratch), *(str(value) for value in values)]
    info = subprocess.STARTUPINFO()
    info.lpAttributeList = {"handle_list": values}
    try:
        for value in values:
            os.set_handle_inheritable(value, True)
        process, thread, pid, _ = _winapi.CreateProcess(
            sys.executable, subprocess.list2cmdline(argv), None, None, True, win.CREATE_FLAGS,
            {"SystemRoot": os.environ["SystemRoot"]}, str(SOURCE), info)
    finally:
        for value in values:
            os.set_handle_inheritable(value, False)
    return win.Child(process, thread, pid)


def start(phase, scratch, run):
    case = "normal" if phase in ("before_release", PRE_JOURNAL_LOSS) else phase
    status, publish = pipe(run)
    with ExitStack() as bootstrap:
        telemetry, commands = pipe(bootstrap)
        responses, acknowledgments = pipe(bootstrap)
        bootstrap.callback(publish.close)
        jobs = {name: bootstrap.enter_context(win.Job(limit))
                for name, limit in zip(JOBS, (2, 1, 5), strict=True)}
        driver_grants = grants(run, jobs, WITNESS_MASKS)
        driver_jobs = checked_jobs((handle.value for handle in driver_grants), WITNESS_MASKS)

        # Preserve the existing blocked checkpoint after the witness's ACK handle closes.
        # The driver cannot write an ACK through this zero-access duplicate.
        blockade = own(run, win.copy_handle(acknowledgments.value, 0))
        require(rights(blockade.value) == 0, "Checkpoint hold must have no I/O rights")
        control = launch("controller", case,
                         [commands, responses, *grants(bootstrap, jobs, CONTROLLER_MASKS)], scratch)
        try:
            jobs["guard"].assign(control.pid)
            win.lower_integrity(control.process.value)
            observed = own(bootstrap, win.copy_handle(control.process.value, OBSERVE_PROCESS))
            require(rights(observed.value) == OBSERVE_PROCESS, "Witness's controller handle exceeds observation rights")
        except BaseException:
            control.close()
            raise
        controller = restrict_child(control, run)
        observer = launch_witness(PRE_JOURNAL_LOSS if phase == PRE_JOURNAL_LOSS else case, scratch,
                                  [observed, telemetry, acknowledgments, publish,
                                   *grants(bootstrap, jobs, WITNESS_MASKS)])
        witness = restrict_child(observer, run, inject=True)
    return controller, witness, driver_jobs, win.Reader(status.value), blockade


def next_status(reader, witness, deadline):
    """Check the retained handle while waiting for readiness or a checkpoint."""
    while True:
        if witness.signaled():
            return None, "witness_exited"
        now = time.monotonic()
        if now >= deadline:
            return None, "checkpoint_deadline"
        try:
            row = receive(reader, min(deadline, now + 0.05))
        except TimeoutError:
            continue
        if row is not None:
            return row, None
        # A closed channel alone proves no process termination.
        time.sleep(0.002)


def journal_exists(path):
    try:
        status = path.lstat()
    except FileNotFoundError:
        return False
    require(S_ISREG(status.st_mode), "Witness journal path is not a regular file")
    return True


def read_only(path, *, writer_live):
    share = SHARE_READ | (SHARE_WRITE if writer_live else 0)
    handle = create_file(str(path), GENERIC_READ, share, None, OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, None)
    if handle == INVALID_HANDLE:
        raise c.WinError(c.get_last_error())
    try:
        fd = msvcrt.open_osfhandle(handle, os.O_RDONLY | os.O_BINARY)
    except BaseException:
        win.close_handle(handle)
        raise
    return os.fdopen(fd, "rb", buffering=0)


def read_journal(reader):
    reader.seek(0)
    data = reader.read(STORAGE_LIMIT + 1)
    require(len(data) <= STORAGE_LIMIT, "Witness journal exceeded the frozen size bound")
    stat = os.fstat(reader.fileno())
    require(stat.st_ino > 0, "Witness file identity unavailable")
    return data, (stat.st_dev, stat.st_ino)


def mutation_blocked(path):
    """Probe write and delete access through OPEN_EXISTING without modifying the file."""
    for access in (GENERIC_WRITE, DELETE_ACCESS):
        attempt = create_file(str(path), access, SHARE_READ | SHARE_WRITE, None,
                              OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, None)
        if attempt != INVALID_HANDLE:
            win.close_handle(attempt)
            raise ValueError("Witness journal permitted a mutating handle")
        if c.get_last_error() != ERROR_SHARING_VIOLATION:
            return False
    return True


def job_sample(job, retained):
    pids, active, total = snapshot(job)
    by_pid = {process.identity.pid: role for role, process in retained.items()}
    require(pids <= by_pid.keys(), "Owned job has an unregistered active process")
    return {"active": active, "total": total, "members": sorted(by_pid[pid] for pid in pids)}
