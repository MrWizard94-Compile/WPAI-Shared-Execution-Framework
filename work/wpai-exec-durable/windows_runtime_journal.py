"""S3f1: distinct Windows success evidence, opt-in durable logical quota.

Trusted host supplies reviewed binding, dispatch and result oracle. Windows
Job Object accounting is not Linux cgroup accounting. This adapter does not
claim Windows interruption recovery, sandboxing or sealed artifact execution.
"""
from dataclasses import asdict, dataclass
import json

from journal import MAX_RESULT, JournalRefusal, digest, refuse
from runtime_journal import Binding, RuntimeJournal, canonical
from quota_journal import QuotaJournal, QuotaRuntimeJournal

CONTRACT="wpai.execution.windows-runtime-receipt.v1"


@dataclass(frozen=True)
class WindowsObservation:
    result: bytes
    returncode: int
    timed_out: bool
    cancelled: bool
    stdout_truncated: bool
    stderr_truncated: bool
    stderr_empty: bool
    process_handle_signaled: bool
    pipes_closed_cleanly: bool
    verified_tree_cleanup: bool
    descendant_cleanup_required: bool
    job_total_processes: int
    job_final_active_processes: int
    job_active_process_limit: int
    job_memory_limit_bytes: int
    job_peak_memory_bytes: int
    launches: int
    active: int
    unverified: int
    reservations: tuple[str,...]


def observe_windows(outcome,tracker,reservations):
    """Trusted host projection of an actual ManagedProcessOutcome."""
    from execution_backends import IS_WINDOWS, ManagedProcessOutcome
    if not IS_WINDOWS or type(outcome) is not ManagedProcessOutcome:
        refuse("invalid_runtime_evidence","Native Windows outcome required")
    c=tracker.snapshot_counts()
    return WindowsObservation(outcome.stdout,outcome.returncode,outcome.timed_out,
        outcome.cancelled,outcome.stdout_truncated,outcome.stderr_truncated,not outcome.stderr,
        outcome.process_handle_signaled,outcome.pipes_closed_cleanly,outcome.verified_tree_cleanup,
        outcome.descendant_cleanup_required,outcome.job_total_processes,outcome.job_final_active_processes,
        outcome.job_active_process_limit,outcome.job_memory_limit_bytes,outcome.job_peak_memory_bytes,
        c["total_launches"],c["active_processes"],c["unverified_processes"],tuple(reservations))


def checked_windows_receipt(binding,identity,observation):
    if type(binding) is not Binding or not binding.matches(identity) or type(observation) is not WindowsObservation:
        refuse("invalid_runtime_evidence","Windows binding or observation mismatch")
    o=observation
    if type(o.result) is not bytes or not 1<=len(o.result)<=binding.output_max:
        refuse("invalid_runtime_evidence","Result bound")
    if type(o.returncode) is not int or o.returncode!=0:
        refuse("invalid_runtime_evidence","Successful root exit required")
    for field in ("timed_out","cancelled","stdout_truncated","stderr_truncated","descendant_cleanup_required"):
        if getattr(o,field) is not False:
            refuse("invalid_runtime_evidence",field)
    for field in ("stderr_empty","process_handle_signaled","pipes_closed_cleanly","verified_tree_cleanup"):
        if getattr(o,field) is not True:
            refuse("invalid_runtime_evidence",field)
    for field in ("job_final_active_processes","active","unverified"):
        if type(getattr(o,field)) is not int or getattr(o,field)!=0:
            refuse("invalid_runtime_evidence",field)
    if (type(o.job_total_processes) is not int or o.job_total_processes!=1
            or type(o.launches) is not int or o.launches!=1
            or type(o.job_active_process_limit) is not int or o.job_active_process_limit!=binding.tasks_max
            or type(o.job_memory_limit_bytes) is not int or o.job_memory_limit_bytes!=binding.memory_max
            or type(o.job_peak_memory_bytes) is not int or not 0<o.job_peak_memory_bytes<=binding.memory_max
            or o.reservations!=("reserve","release")):
        refuse("invalid_runtime_evidence","Windows job limits, process counts or reservation witness")
    evidence=asdict(o)
    del evidence["result"]
    evidence["reservations"]=list(o.reservations)
    raw=canonical({"contract":CONTRACT,"identity_sha256":digest(identity.canonical()),
        "binding_sha256":binding.policy_sha256,"result_hex":o.result.hex(),
        "result_sha256":digest(o.result),"evidence":evidence})
    if len(raw)>MAX_RESULT:
        refuse("invalid_runtime_evidence","Receipt size")
    return raw


def decode_windows_receipt(binding,identity,raw):
    try:
        receipt=json.loads(raw)
        evidence=dict(receipt["evidence"])
        evidence["reservations"]=tuple(evidence["reservations"])
        obs=WindowsObservation(result=bytes.fromhex(receipt["result_hex"]),**evidence)
        if checked_windows_receipt(binding,identity,obs)!=raw:
            refuse("corrupt_runtime_receipt","Noncanonical Windows receipt")
    except (ValueError,TypeError,KeyError,UnicodeError,RecursionError) as exc:
        raise JournalRefusal("corrupt_runtime_receipt","Windows receipt verification failed") from exc
    return receipt


class WindowsQuotaJournal(QuotaJournal):
    _quota_contract="wpai.execution.windows-quota.v1"
    _result_decoder=staticmethod(decode_windows_receipt)

    def _schema(self,db):
        super()._schema(db)
        if db.execute("SELECT 1 FROM cleanups LIMIT 1").fetchone():
            refuse("store_schema_mismatch","Windows success adapter does not admit cleanup evidence")

    def _record_cleanup(self,*args,**kwargs):
        refuse("unsupported_cleanup_contract","Windows cleanup settlement is not qualified")


class WindowsRuntimeJournal(QuotaRuntimeJournal):
    """Dedicated Windows quota store, no Linux cleanup/closure semantics."""
    _quota_type=WindowsQuotaJournal
    _encode_receipt=staticmethod(checked_windows_receipt)
    _decode_receipt=staticmethod(decode_windows_receipt)

    def _finish(self,identity,packet,observation):
        # No conversion of Linux cancellation evidence into Windows receipts.
        return RuntimeJournal._finish(self,identity,packet,observation)

    def reconcile_orphan(self,*args,**kwargs):
        refuse("unsupported_cleanup_contract","Windows orphan reconciliation is not qualified")

    def release_orphan_quota(self,*args,**kwargs):
        refuse("unsupported_cleanup_contract","Windows orphan settlement is not qualified")
