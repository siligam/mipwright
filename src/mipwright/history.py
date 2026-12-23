"""What happened in each run, failures included: one small file per run (ADR 0034).

A record (``run.py``) says how a file was made; an output that failed has none. The history has
every output a run was asked for, and is brought up to date when one is started and when it is
finished, so a run that is killed leaves what it got to.
"""

import json
import os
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
            "started": started,
            "ended": None,
            "outputs": {branded: {"status": "not reached"} for branded in outputs},
        }
        self._say: Callable[[str], None] | None = say
        self._lock = threading.Lock()
        self._write()

    def add(self, branded: str, status: str, **more: str | list[str]) -> None:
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


def last_said(root: Path, run_file: Path, version: str) -> dict[str, dict[str, Any]]:
    """What the histories under ``root`` say last about each output of ``run_file`` in
    ``version``: its entry, with ``started`` and ``ended`` of that run. A file that can't be read
    is passed over: the history explains, it decides nothing."""
    said: dict[str, dict[str, Any]] = {}
    for file in sorted((root / FOLDER).glob("*.json")):
        try:
            history = json.loads(file.read_text(encoding="utf-8"))
            if (history["run_file"], history["version"]) != (str(run_file), version):
                continue
            run = {"started": history["started"], "ended": history["ended"]}
            for branded, entry in history["outputs"].items():
                one = {"at": run["started"], **entry, **run}
                if branded not in said or said[branded]["at"] <= one["at"]:
                    said[branded] = one
        except OSError, ValueError, KeyError, TypeError, AttributeError:
            continue
    return said
