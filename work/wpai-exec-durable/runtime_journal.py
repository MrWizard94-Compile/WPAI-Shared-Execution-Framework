"""S3b: host-bound runtime receipts over the qualified private journal.

A receipt is an atomic private-store result, not proof of an arbitrary external
effect. Trusted host code owns the dispatch, current authorization and result
oracle. No request supplies a command, callback, path, or retry authority.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
import json
import re

from journal import Journal, ExecutionIdentity, digest, refuse, MAX_RESULT

CONTRACT = "wpai.execution.runtime-receipt.v1"
MAX_PAYLOAD = 128 * 1024


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True,
                      allow_nan=False).encode("ascii")


@dataclass(frozen=True)
class Binding:
    operation_id: str
    operation_version: str
    artifact_sha256: str
    vm_sha256: str
    gate_sha256: str
    entry: str
    policy_source_sha256: str
    grant_sha256: str
    memory_max: int
    tasks_max: int
    output_max: int

    def __post_init__(self):
        for name in ("operation_id","operation_version","entry"):
            if type(getattr(self,name)) is not str or not re.fullmatch(r"[A-Za-z0-9_.-]{1,128}",getattr(self,name)):
                refuse("invalid_binding",name)
        for name in ("artifact_sha256","vm_sha256","gate_sha256","policy_source_sha256","grant_sha256"):
            if type(getattr(self,name)) is not str or not re.fullmatch(r"[0-9a-f]{64}",getattr(self,name)):
                refuse("invalid_binding",name)
        if (type(self.memory_max) is not int or not 32*1024**2 <= self.memory_max <= 512*1024**2
                or self.memory_max % 4096 or type(self.tasks_max) is not int or not 1 <= self.tasks_max <= 64
                or type(self.output_max) is not int or not 1 <= self.output_max <= MAX_PAYLOAD):
            refuse("invalid_binding","resource bounds")

    @property
    def policy_sha256(self):
        # Durable identity binds the whole reviewed execution profile, not
        # just guest bytes. The host still verifies current external policy.
        return digest(canonical({"contract":CONTRACT,**asdict(self)}))

    def matches(self, identity):
        return (type(identity) is ExecutionIdentity and
                identity.operation_id == self.operation_id and
                identity.operation_version == self.operation_version and
                identity.artifact_sha256 == self.artifact_sha256 and
                identity.policy_sha256 == self.policy_sha256 and
                identity.grant_sha256 == self.grant_sha256)


@dataclass(frozen=True)
class Observation:
    result: bytes
    reason: str
    returncode: int
    truncated: bool
    stderr_empty: bool
    verified_cleanup: bool
    populated: bool
    live_tasks: int
    memory_max: int
    tasks_max: int
    memory_peak: int
    oom_kills: int
    task_denials: int
    launches: int
    active: int
    unverified: int
    reservations: tuple[str,...]


def observe_linux(outcome, tracker, reservations):
    """Project the actual host-owned S2 Linux outcome; not caller JSON."""
    k=outcome.kernel
    c=tracker.snapshot_counts()
    return Observation(outcome.stdout,outcome.reason,outcome.returncode,
        outcome.stdout_truncated or outcome.stderr_truncated,not outcome.stderr,
        outcome.verified_tree_cleanup,k["populated"],k["pids_current"],
        k["memory_max"],k["tasks_max"],k["memory_peak"],
        k["memory_events"]["oom_kill"],k["pids_events"]["max"],
        c["total_launches"],c["active_processes"],c["unverified_processes"],
        tuple(reservations))


def checked_receipt(binding, identity, observation):
    if type(observation) is not Observation or not binding.matches(identity):
        refuse("invalid_runtime_evidence","Binding mismatch")
    o=observation
    if type(o.result) is not bytes or not 1 <= len(o.result) <= binding.output_max:
        refuse("invalid_runtime_evidence","Result bound")
    if (o.reason != "exit" or type(o.returncode) is not int or o.returncode != 0
        or o.truncated is not False or o.stderr_empty is not True
        or o.verified_cleanup is not True or o.populated is not False
        or o.reservations != ("reserve","release")):
        refuse("invalid_runtime_evidence","Unverified or unsuccessful execution")
    for name in ("live_tasks","active","unverified","oom_kills","task_denials"):
        if type(getattr(o,name)) is not int or getattr(o,name)!=0:
            refuse("invalid_runtime_evidence",name)
    if (type(o.launches) is not int or o.launches!=1
        or type(o.memory_max) is not int or o.memory_max!=binding.memory_max
        or type(o.tasks_max) is not int or o.tasks_max!=binding.tasks_max
        or type(o.memory_peak) is not int or not 0<o.memory_peak<=binding.memory_max):
        refuse("invalid_runtime_evidence","Kernel limit/launch witness")
    evidence=asdict(o)
    del evidence["result"]
    evidence["reservations"]=list(o.reservations)
    receipt={"contract":CONTRACT,"identity_sha256":digest(identity.canonical()),
             "binding_sha256":binding.policy_sha256,"result_hex":o.result.hex(),
             "result_sha256":digest(o.result),"evidence":evidence}
    raw=canonical(receipt)
    if len(raw)>MAX_RESULT:
        refuse("invalid_runtime_evidence","Receipt size")
    return raw


def decode_receipt(binding,identity,raw):
    try:
        receipt=json.loads(raw)
        result=bytes.fromhex(receipt["result_hex"])
        evidence=dict(receipt["evidence"])
        evidence["reservations"]=tuple(evidence["reservations"])
        observation=Observation(result=result,**evidence)
        if checked_receipt(binding,identity,observation)!=raw:
            refuse("corrupt_runtime_receipt","Noncanonical or substituted receipt")
    except (ValueError,TypeError,KeyError,UnicodeError) as exc:
        # S3a raw result bytes are not S3b receipts, even if digest-valid.
        from journal import JournalRefusal
        raise JournalRefusal("corrupt_runtime_receipt","Runtime receipt verification failed") from exc
    return receipt


class RuntimeJournal:
    """Host-only coordinator. Use a dedicated private journal directory."""
    _journal_type=Journal
    _encode_receipt=staticmethod(checked_receipt)
    _decode_receipt=staticmethod(decode_receipt)

    def __init__(self,directory,binding,authorize,dispatch,verify_result,*,create=False):
        if type(binding) is not Binding or not all(callable(x) for x in (authorize,dispatch,verify_result)):
            refuse("authority_required","Trusted host binding and callbacks required")
        self._binding=binding
        self._dispatch=dispatch
        self._verify=verify_result
        self._journal=self._journal_type(directory,lambda i,a: binding.matches(i) and authorize(i,a) is True,create=create)

    def execute(self,identity,packet,*,expected_generation):
        if (not self._binding.matches(identity) or type(packet) is not bytes
                or not 1<=len(packet)<=2*1024**2 or digest(packet)!=identity.input_sha256):
            refuse("identity_mismatch","Packet or reviewed execution profile mismatch")
        self._journal.admit(identity,expected_generation=expected_generation)
        self._journal.start(identity)
        # RUNNING is durable before dispatch. Any exception, cancellation or
        # failed evidence remains unresolved; never retry or refund on restart.
        observation=self._dispatch(identity,packet)
        return self._finish(identity,packet,observation)

    def _finish(self,identity,packet,observation):
        raw=self._encode_receipt(self._binding,identity,observation)
        if self._verify(identity,packet,observation.result) is not True:
            refuse("result_rejected","Independent result oracle refused")
        return self._journal.commit_result(identity,raw)

    def inspect(self,identity):
        record=self._journal.inspect(identity)
        if record.disposition!="VERIFIED_RESULT":
            return {"disposition":record.disposition,"state":record.state,
                    "reservation_disposition":"UNRESOLVED" if record.disposition=="UNRESOLVED" else "NOT_ESTABLISHED"}
        receipt=self._decode_receipt(self._binding,identity,record.result)
        return {"disposition":record.disposition,"state":record.state,
                "reservation_disposition":"VERIFIED_RELEASE",
                "receipt_sha256":record.result_sha256,"receipt":receipt}

    def acknowledge(self,identity,expected_receipt_sha256):
        record=self.inspect(identity)
        if record.get("receipt_sha256")!=expected_receipt_sha256:
            refuse("result_mismatch","Acknowledgment requires verified receipt digest")
        self._journal.acknowledge(identity,expected_receipt_sha256)

    def retire(self,identity):
        self.inspect(identity)
        self._journal.retire(identity)
