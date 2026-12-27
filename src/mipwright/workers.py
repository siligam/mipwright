"""The processes that ``run``, ``diagnose`` and ``crosscheck`` work with side by side: how many
there is room for (ADR 0045), how one is started, and what is said when one is killed.

In which order they get their work is in ``schedule.py``.
"""

from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context
from typing import Literal

from mipwright import mip
from mipwright.errors import MipwrightError
from mipwright.resources import cores, free_memory
from mipwright.stages import Plugins


def how_many(
    jobs: int | Literal["auto"], memory: int | None, found: Plugins | None
) -> tuple[int, int | None, str]:
    """The number of jobs, the memory for them, and for ``auto`` the line that says why. Refuses
    what makes no sense, and plugins given by the caller with more than one job: the processes
    look the installed ones up themselves."""
    if jobs != "auto" and jobs < 1:
        raise MipwrightError("edge", f"jobs: {jobs}, expected 1 or more")
    if memory is not None and memory < 1:
        raise MipwrightError("edge", f"memory: {memory} bytes, expected 1 or more")
    if jobs != 1 and found is not None:
        raise MipwrightError("edge", "jobs: with plugins given by the caller, only 1 is possible")
    return automatic(memory) if jobs == "auto" else (jobs, memory, "")


def automatic(memory: int | None = None) -> tuple[int, int, str]:
    """How many processes to have at a time, the memory for them, and a line that says why: one per
    core, but no more than ``memory`` is enough for. Without ``memory``, it is what is free now,
    except a tenth, since the estimates can be too low and others may use this computer too."""
    if memory is None:
        free = free_memory()
        if free is None:
            raise MipwrightError(
                "edge", "jobs: auto needs the free memory, which this system doesn't say; give it"
            )
        memory = free * 9 // 10
    number = cores()
    jobs = max(1, min(number, memory // PROCESS_MEMORY))
    why = f"{number} core{'s' * (number > 1)} and {memory / 2**30:.1f} GB of memory to use"
    return jobs, memory, f"{jobs} job{'s' * (jobs > 1)}: {why}"


PROCESS_MEMORY = 1_700_000_000
"""What a process needs, in bytes, however small its file: 0.7 to 1.6 GB for 111 files below 20 GB
of input and output (Levante, 2026-12-24; ADR 0045)."""

CHUNKS_IN_MEMORY = 4
"""How many chunks of its file a process needs on top of that. Measured on files with chunks of
240 MB: 2.1 GB at most, so this leaves some room."""


def new_worker() -> ProcessPoolExecutor:
    """One new process, using this one's tables and vocabulary. Started afresh and not forked:
    a fork would share open databases and HDF5's locks."""
    return ProcessPoolExecutor(
        1,
        mp_context=get_context("spawn"),
        initializer=_use_versions,
        initargs=(mip.active().era, mip.active().chosen()),
    )


def _use_versions(era: str, versions: dict[str, str]) -> None:
    if problems := mip.use(era).choose(versions):
        raise MipwrightError("spec", f"can't use {era} as the run does", tuple(problems))


def tried_again(name: str) -> str:
    """The line that says so when a process was killed for the first time."""
    return (
        f"{name}: its process was killed, most likely because the memory ran out; it is tried once "
        "more at the end, alone"
    )


def killed_twice(left: str = "") -> MipwrightError:
    """The error of what is given up. ``left`` says what the two tries may have left behind."""
    return MipwrightError(
        "edge",
        "its process was killed twice, the second time with no other beside it, most likely "
        f"because the memory ran out: it needs more than there is here{left}",
    )


TMP_LEFT = ". A hidden .tmp file of each try may be left in the output folder"
