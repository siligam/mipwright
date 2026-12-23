"""What a worker process of ``run(jobs=...)`` runs in a test; in a module it can import."""

import os
import signal

from mipwright.run import Outcome, RunFile


def killed_at_rsut(runfile: RunFile, branded: str, missing: bool) -> Outcome:
    """As the system does when the memory runs out."""
    if ".rsut." in branded:
        os.kill(os.getpid(), signal.SIGKILL)
    return Outcome(branded)
