"""Expose accepted witness registrations on its existing private status channel."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from stage_boundary import PRE_JOURNAL_EXIT, PRE_JOURNAL_LOSS
from boundary import send
import independent


class WitnessWithRegistrations(independent.Independent):
    def register(self, role, identity):
        super().register(role, identity)
        send(self.status, kind="registered", role=role, pid=identity.pid, created=identity.created,
             witness_ref=self.tokens[role])


if __name__ == "__main__":
    if sys.argv[1] == PRE_JOURNAL_LOSS:
        raise SystemExit(PRE_JOURNAL_EXIT)
    independent.Independent = WitnessWithRegistrations
    raise SystemExit(independent.main())
