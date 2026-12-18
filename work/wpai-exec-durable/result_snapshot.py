"""Read an exact result against an independent host pin, without acknowledging it."""
from dataclasses import dataclass
import re

from journal import ExecutionIdentity, Journal, MAX_RESULT, digest, refuse


@dataclass(frozen=True)
class ResultPin:
    identity_sha256: str
    result_sha256: str
    size: int

    def __post_init__(self):
        for value in (self.identity_sha256, self.result_sha256):
            if type(value) is not str or not re.fullmatch("[0-9a-f]{64}", value):
                refuse("invalid_pin", "Expected a lowercase SHA-256 digest")
        if type(self.size) is not int or not 0 <= self.size <= MAX_RESULT:
            refuse("invalid_pin", "Result length outside journal limits")


def read_pinned(journal: Journal, identity: ExecutionIdentity, pin: ResultPin) -> bytes:
    """The caller must obtain the pin separately from the store being inspected.

    Preserve the journal's current inspect authority, including its generation
    and integrity checks. Return no partial data and never retry unresolved work.
    """
    return _verified(journal, identity, pin, current=False)


def read_current(journal: Journal, identity: ExecutionIdentity, pin: ResultPin) -> bytes:
    """Only non-retired results are eligible at the instant of inspection.

    A successor requires prior retirement. Check the state from the very same
    snapshot as the bytes. This grants no lease over subsequent transitions.
    """
    return _verified(journal, identity, pin, current=True)


def _verified(journal, identity, pin, *, current):
    if type(pin) is not ResultPin or type(identity) is not ExecutionIdentity:
        refuse("invalid_pin", "Expected exact identity and result pin")
    if digest(identity.canonical()) != pin.identity_sha256:
        refuse("pin_mismatch", "Different execution")
    record = journal.inspect(identity)
    if record.disposition != "VERIFIED_RESULT" or record.result is None:
        refuse("result_unavailable", "No verified result")
    if current and record.state not in ("COMMITTED", "ACKNOWLEDGED"):
        refuse("stale_result", "Live result required")
    payload = record.result
    if (record.identity_sha256 != pin.identity_sha256 or len(payload) != pin.size
            or record.result_sha256 != pin.result_sha256 or digest(payload) != pin.result_sha256):
        refuse("pin_mismatch", "Different result")
    return payload


def read_for_input(journal: Journal, identity: ExecutionIdentity, pin: ResultPin,
                   observed: bytes) -> bytes:
    """Require the exact input bytes at consumption, even for equivalent outputs.

    The host pins input_sha256 before transport. Recomputing the identity from
    untrusted delivery would defeat this check. No decoding or normalization.
    """
    if type(identity) is not ExecutionIdentity or type(observed) is not bytes:
        refuse("invalid_input", "Expected an execution identity and immutable bytes")
    if digest(observed) != identity.input_sha256:
        refuse("input_mismatch", "Delivery differs from admitted input")
    return read_current(journal, identity, pin)
