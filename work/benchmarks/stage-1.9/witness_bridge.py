"""Expose accepted witness registrations on its existing private status channel."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import stage_boundary  # Loads the frozen Stage 1.8 modules through their original names.
from boundary import send
import independent


class WitnessWithRegistrations(independent.Independent):
    def register(self, role, identity):
        super().register(role, identity)
        send(self.status, kind="registered", role=role, pid=identity.pid, created=identity.created,
             witness_ref=self.tokens[role])


if __name__ == "__main__":
    independent.Independent = WitnessWithRegistrations
    raise SystemExit(independent.main())
