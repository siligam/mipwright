"""What this computer has, and what a process has used of it."""

from contextlib import suppress
from pathlib import Path

_SELF = Path("/proc/self")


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
