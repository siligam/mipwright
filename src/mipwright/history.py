"""What happened in each run, failures included: one small file per run (ADR 0034).

A record (``provenance.py``) says how a file was made; an output that failed has none. The history
has every output a run was asked for, and is brought up to date when one is started and when it is
finished, so a run that is killed leaves what it got to.
"""

import json
import os
import socket
import threading
import uuid
from collections.abc import Callable, Mapping, Sequence
from contextlib import suppress
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

FOLDER = Path("records") / "runs"
"""Under the output root, next to the records of each version."""


def _now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def seconds_since(at: str) -> float:
    """How long ago a time in a history was. Never negative: another computer's clock may differ."""
    then = datetime.strptime(at, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
    return max(0.0, (datetime.now(UTC) - then).total_seconds())


def duration(seconds: float) -> str:
    """A time span to read, in its two largest units.

    >>> duration(3.4), duration(130), duration(3600 * 5 + 60 * 7 + 12)
    ('3 s', '2 min 10 s', '5 h 07 min')
    """
    minutes, s = divmod(round(seconds), 60)
    hours, m = divmod(minutes, 60)
    if hours:
        return f"{hours} h {m:02d} min"
    return f"{m} min {s:02d} s" if m else f"{s} s"


def _where() -> dict[str, Any]:
    """The computer, the process and the Slurm job of this run (ADR 0046)."""
    return {
        "host": socket.gethostname(),
        "pid": os.getpid(),
        "pid_started": _process(os.getpid()),
        "slurm_job": os.environ.get("SLURM_JOB_ID"),
    }


def _process(pid: int | str) -> str | None:
    """What tells a process from a later one with the same number: when the computer was started,
    which processes it counts with (a container can have numbers of its own), and when it was
    started itself. None where the system doesn't say, which only Linux does."""
    try:
        boot = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
        space = os.readlink("/proc/self/ns/pid")
        # the name in brackets can have spaces and brackets itself
        state, *fields = Path(f"/proc/{pid}/stat").read_text().rpartition(")")[2].split()
        return f"{boot} {space} {'ended' if state in 'ZX' else fields[18]}"
    except OSError, IndexError, ValueError:
        return None


def _killed(history: Mapping[str, Any]) -> bool | None:
    """Whether a run without an end was killed: its process is gone. None if that can't be said
    from here: it was on another computer, or the system doesn't say."""
    pid, then = history.get("pid"), history.get("pid_started")
    if history.get("host") != socket.gethostname() or not isinstance(pid, int) or pid < 1:
        return None
    here = _process(os.getpid())
    if isinstance(then, str) and here is not None:
        if then.split()[0] != here.split()[0]:
            return True  # the computer was started again since
        if then.split()[1] != here.split()[1]:
            return None
    try:
        os.kill(pid, 0)  # signal 0 does nothing, it only asks
    except ProcessLookupError:
        return True
    except OSError:
        pass  # it is there, but another user's
    now = _process(pid)
    return None if now is None or then is None else now != then


class History:
    """The file of one run. A problem writing it goes to ``say`` once and stops nothing: the
    outputs matter more. Outputs that run side by side may call it at the same time."""

    def __init__(
        self,
        root: Path,
        about: Mapping[str, Any],
        outputs: Sequence[str],
        say: Callable[[str], None],
    ) -> None:
        started = _now()
        name = f"{started.translate({ord(c): None for c in '-:'})}-{uuid.uuid4().hex[:8]}.json"
        self.file = root / FOLDER / name
        self._content: dict[str, Any] = {
            **about,
            **_where(),
            "started": started,
            "ended": None,
            "outputs": {branded: {"status": "not reached"} for branded in outputs},
        }
        self._say: Callable[[str], None] | None = say
        self._lock = threading.Lock()
        self._write()

    def add(self, branded: str, status: str, **more: Any) -> None:
        """What one output is now: ``running``, and then ``written``, ``kept`` or ``failed``."""
        with self._lock:
            self._content["outputs"][branded] = {"status": status, "at": _now(), **more}
            self._write()

    def end(self) -> None:
        """The run is over, also when it was interrupted. A killed run never gets here."""
        with self._lock:
            self._content["ended"] = _now()
            self._write()

    def _write(self) -> None:
        if self._say is None:
            return
        temporary = self.file.with_name(f".{self.file.name}.tmp")
        try:
            self.file.parent.mkdir(parents=True, exist_ok=True)
            temporary.write_text(json.dumps(self._content, indent=2) + "\n", encoding="utf-8")
            os.replace(temporary, self.file)
        except (OSError, TypeError, ValueError) as err:
            with suppress(OSError):
                temporary.unlink(missing_ok=True)
            self._say(f"no history of this run: {err}")
            self._say = None


def histories(root: Path, run_file: Path, version: str) -> list[dict[str, Any]]:
    """The histories under ``root`` of the runs of ``run_file`` in ``version``, oldest first, each
    with ``killed``: whether the run was, or None if that can't be said. A file that can't be read
    is passed over: the history explains, it decides nothing."""
    found = []
    for file in sorted((root / FOLDER).glob("*.json")):
        try:
            history = _read(file)
            if (history["run_file"], history["version"]) != (str(run_file), version):
                continue
            killed = False if history["ended"] else _killed(history)
            if killed:  # or it came to its end after the file was read
                history = _read(file)
                killed = not history["ended"]
            found.append({**history, "killed": killed})
        except OSError, ValueError, KeyError, TypeError:
            continue
    return found


def _read(file: Path) -> dict[str, Any]:
    history = json.loads(file.read_text(encoding="utf-8"))
    seconds_since(history["started"])  # a time that can be read
    return {"ended": None, **history, "outputs": dict(history["outputs"])}


def look_for(history: Mapping[str, Any]) -> str:
    """Where to look for a run, as far as its history says it.

    >>> look_for({"host": "l40012", "pid": 4711, "slurm_job": "30218564"})
    'Slurm job 30218564, process 4711 on l40012'
    >>> look_for({})
    ''
    """
    job, pid, host = (history.get(key) for key in ("slurm_job", "pid", "host"))
    process = [f"process {pid} on {host}"] if pid and host else []
    return ", ".join([*([f"Slurm job {job}"] if job else []), *process])


def last_said(runs: Sequence[Mapping[str, Any]]) -> dict[str, dict[str, Any]]:
    """What ``runs`` (``histories``) say last about each output: its entry, with ``started``,
    ``ended`` and ``killed`` of that run, and where to ``look_for`` it. A run that came to its end
    or was killed before it reached an output says nothing about it: what an earlier run said
    stays, with that run as ``later``. ``effort`` has every file any of them wrote, as it was
    written last: the run that kept a file doesn't know what it took."""
    said: dict[str, dict[str, Any]] = {}
    effort: dict[str, dict[str, Any]] = {}
    for history in runs:
        run = {key: history[key] for key in ("started", "ended", "killed")}
        run["look_for"] = look_for(history)
        for branded, entry in history["outputs"].items():
            try:
                one = {"at": run["started"], **entry, **run}
                effort.setdefault(branded, {}).update(one.get("effort", {}))
                before = said.get(branded)
                if before is not None and before["at"] > one["at"]:
                    continue
                over = one["ended"] or one["killed"]
                passed_by = over and one.get("status") == "not reached"
                if passed_by and before and before.get("status") != "not reached":
                    said[branded] = {**before, "later": run}
                else:
                    said[branded] = one
            except TypeError, ValueError:
                continue
    return {branded: {**one, "effort": effort[branded]} for branded, one in said.items()}
