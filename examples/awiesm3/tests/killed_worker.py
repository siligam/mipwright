"""What the worker processes of ``run`` and ``diagnose`` run in a test; in a module
they can import. A change made in the test's own process doesn't reach them, but its environment
does."""

import os
import signal
from pathlib import Path

from mipwright import diagnose, run, write
from mipwright.diagnose import OutputDiagnosis
from mipwright.errors import MipwrightError
from mipwright.run import Outcome, OutputFile, Planned
from mipwright.runfile import RunFile

LIMIT = "MIPWRIGHT_TEST_FILE_BYTES"
"""Set to the bytes a file may have, before it is cut."""

FAILS = "MIPWRIGHT_TEST_FAILS"
"""Set to a part of the name of the files that can't be written."""

ONCE = "MIPWRIGHT_TEST_KILLED_ONCE"
"""Set to a file that is there from the first time on that a process was killed."""

_plan, _file = run._plan_alone, run._file_alone
_diagnosis = diagnose._one_alone


def _killed(branded: str) -> None:
    """As the system does when the memory runs out."""
    if ".rsut." in branded:
        if once := os.environ.get(ONCE):
            if Path(once).exists():
                return
            Path(once).touch()
        os.kill(os.getpid(), signal.SIGKILL)


def plan_killed_at_rsut(runfile: RunFile, branded: str, missing: bool) -> Planned | Outcome:
    _killed(branded)
    return _plan(runfile, branded, missing)


def file_killed_at_rsut(
    runfile: RunFile, branded: str, missing: bool, target: Path
) -> OutputFile | MipwrightError:
    _killed(branded)
    return _file(runfile, branded, missing, target)


def diagnosis_killed_at_rsut(runfile: RunFile, branded: str) -> OutputDiagnosis:
    _killed(branded)
    return _diagnosis(runfile, branded)


def _limit() -> None:
    setattr(write, "MAX_FILE_BYTES", int(os.environ[LIMIT]))  # noqa: B010 (it is a constant)


def plan_small_files(runfile: RunFile, branded: str, missing: bool) -> Planned | Outcome:
    _limit()
    return _plan(runfile, branded, missing)


def write_small_file(
    runfile: RunFile, branded: str, missing: bool, target: Path
) -> OutputFile | MipwrightError:
    _limit()
    if (part := os.environ.get(FAILS)) and part in target.name:
        return MipwrightError("edge", "can't write it")
    return _file(runfile, branded, missing, target)
