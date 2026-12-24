"""What this process may use of the computer it is on, and what it has used.

A batch system such as Slurm, or a container, gives a process a part of the computer. It says so in
the process's CPU affinity and in its control groups (cgroup v2), so no batch system has to be known
here. A limit can be set at any level above the process's own group, and holds for all below it, so
every level is read. ``root`` is only for the tests, which bring files of their own.
"""

import os
from collections.abc import Iterator
from contextlib import suppress
from pathlib import Path

_SELF = Path("/proc/self")
_ROOT = Path("/")


def cores(root: Path = _ROOT) -> int:
    """How many cores this process may use, at least 1. Two threads of one core count once: writing
    a file keeps a core busy, and a second one on the same core gains little."""
    if hasattr(os, "sched_getaffinity"):
        cpus = os.sched_getaffinity(0)
    else:
        cpus = set(range(os.cpu_count() or 1))
    number = len({_core(root, cpu) for cpu in cpus})
    for group in _groups(root):
        with suppress(OSError, ValueError):  # no such limit at this level, or "max"
            quota, period = (group / "cpu.max").read_text().split()
            number = min(number, int(quota) // int(period))
    return max(number, 1)


def free_memory(root: Path = _ROOT) -> int | None:
    """How much more memory this process and those it starts can use, in bytes: what the computer
    has free, or what is left below a limit, whichever is less. None where the system doesn't say
    (only Linux does)."""
    free = []
    with suppress(OSError, ValueError, KeyError):
        free.append(_numbers(root / "proc/meminfo")["MemAvailable:"] * 1024)
    for group in _groups(root):
        for name in ("memory.max", "memory.high"):  # over "high" it is slowed down, not killed
            with suppress(OSError, ValueError, KeyError):
                limit = int((group / name).read_text())
                used = int((group / "memory.current").read_text())
                files = _numbers(group / "memory.stat")  # what was read is dropped when needed
                used -= files["active_file"] + files["inactive_file"]
                free.append(max(limit - max(used, 0), 0))
    return min(free, default=None)


def _core(root: Path, cpu: int) -> str:
    """The core a CPU of the system is a thread of, named by all its threads (``0,128``)."""
    with suppress(OSError):
        topology = root / f"sys/devices/system/cpu/cpu{cpu}/topology"
        return (topology / "thread_siblings_list").read_text().strip()
    return str(cpu)


def _groups(root: Path) -> Iterator[Path]:
    """The control group of this process and every one above it."""
    top = root / "sys/fs/cgroup"
    with suppress(OSError):
        for line in (root / "proc/self/cgroup").read_text().splitlines():
            if line.startswith("0::/"):  # version 2; the older one has other numbers
                own = Path(line.removeprefix("0::/"))
                yield from (top / group for group in (own, *own.parents))


def _numbers(path: Path) -> dict[str, int]:
    """The first number after each name, in a file with a name and a number per line."""
    lines = (line.split() for line in path.read_text().splitlines())
    return {line[0]: int(line[1]) for line in lines if len(line) > 1}


def forget_peak() -> None:
    """Start measuring ``peak_memory`` anew, from what this process uses now."""
    with suppress(OSError):  # then the peak is the one since the process was started
        (_SELF / "clear_refs").write_text("5")


def peak_memory() -> int | None:
    """The most memory this process has used, in bytes, since ``forget_peak``. None where the
    system doesn't say (only Linux does). Not ``getrusage``: a new process inherits that number
    from the one that started it, and it can't be reset."""
    with suppress(OSError, ValueError, IndexError):
        for line in (_SELF / "status").read_text().splitlines():
            if line.startswith("VmHWM:"):
                return int(line.split()[1]) * 1024
    return None
