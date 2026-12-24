"""How far a run file is: which outputs are done, running, out of date, failed or missing
(ADRs 0036 and 0043).

What is there decides: an output is ``done`` if its file is there and ``mipwright run --missing``
would keep it, and ``out of date`` if this run would make it differently. A long run has several
files, and is done when all of them are. If there is no file, or not every one, the
history of the runs says why: it is ``running``, it ``failed``, or it is ``missing``, because no run
got to it. A run that was killed can't say so, and what it was writing stays ``running``.

Nothing is computed and no model output is opened, so this takes seconds. Whether an output that is
not there would work now is ``diagnose``'s question.
"""

import json
import re
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass, replace
from functools import partial
from itertools import pairwise
from pathlib import Path
from typing import Any, Literal, get_args

from mipwright.errors import reported
from mipwright.history import duration, last_said, seconds_since
from mipwright.run import (
    Plugins,
    RunFile,
    chosen_model,
    compile_spec,
    files_read,
    find_files,
    grid_identity,
    keep,
    needs,
    planned_record,
    records_folder,
)
from mipwright.write import (
    changed_attributes,
    cut_as_one_run,
    path,
    time_ranges,
    years_in_name,
)

State = Literal["done", "running", "out of date", "failed", "missing"]
STATES: tuple[State, ...] = get_args(State)
_FILE_TIME = re.compile(r"_(\d+)-(\d+)\.nc$")


@dataclass(frozen=True)
class OutputStatus:
    """One output: its state, its files that are there, and why it isn't done."""

    branded: str
    state: State
    files: tuple[Path, ...] = ()
    why: tuple[str, ...] = ()


@dataclass(frozen=True)
class RunStatus:
    """The status of a run file: one entry per selected output, in its order.

    >>> outputs = (OutputStatus("a", "done"), OutputStatus("b", "failed", why=("no input",)))
    >>> print(RunStatus("run.yaml", "v20261220", outputs))
    run.yaml, v20261220: 1 of 2 done, 1 failed
    done         a
    failed       b
      no input
    """

    run_file: str
    version: str
    outputs: tuple[OutputStatus, ...]
    note: str | None = None

    @property
    def ok(self) -> bool:
        """Whether every output is done."""
        return all(o.state == "done" for o in self.outputs)

    def as_dict(self) -> dict[str, Any]:
        """The same report as plain data, JSON-ready."""
        return {
            "run_file": self.run_file,
            "version": self.version,
            "ok": self.ok,
            "note": self.note,
            "outputs": [
                {
                    "branded": o.branded,
                    "state": o.state,
                    "files": [str(f) for f in o.files],
                    "why": list(o.why),
                }
                for o in self.outputs
            ],
        }

    def __str__(self) -> str:
        count = Counter(o.state for o in self.outputs)
        others = [f"{count[s]} {s}" for s in STATES[1:] if count[s]]
        done = f"{count['done']} of {len(self.outputs)} done"
        lines = [f"{self.run_file}, {self.version}: {', '.join([done, *others])}"]
        if self.note:
            lines.append(f"note: {self.note}")
        for o in self.outputs:
            lines.append(f"{o.state:<11}  {o.branded}")
            lines += [f"  {line}" for line in o.why]
        return "\n".join(lines)


def status(runfile: RunFile, found: Plugins | None = None) -> RunStatus:
    """The state of every selected output of ``runfile``; writes nothing. An unknown model or grid
    is raised, as ``run`` does."""
    found = found or Plugins.installed()
    model = chosen_model(runfile, found)
    said = last_said(runfile.output_root, runfile.path, runfile.version)
    outputs = tuple(_one(runfile, model, found, b, said.get(b)) for b in runfile.select)
    return RunStatus(str(runfile.path), runfile.version, outputs, _other_versions(runfile))


def _one(
    runfile: RunFile, model: Any, found: Plugins, branded: str, said: Mapping[str, Any] | None
) -> OutputStatus:
    try:
        need = needs(runfile.recipes, model, found, branded)
        spec = compile_spec(found, need)
        grid = grid_identity(need.grid)
        unranged = runfile.output_root / path(
            spec, runfile.identity, grid, time_range=None, version=runfile.version
        )
    except Exception as err:  # a plugin's bug too: the other outputs have a status
        why = ("a run would stop at once:", *str(reported(err)).splitlines())
        return OutputStatus(branded, "failed", why=why)
    files, absent, others = _files(runfile, unranged, spec.out_name, spec.frequency)
    if others:
        why = _other_time(runfile, others)
        return OutputStatus(branded, "out of date", (*files, *others), why)
    if not files:
        return _not_there(branded, said)
    differs: list[str] = []
    try:
        by_variable = find_files(runfile, model, found, need)
        planned = planned_record(runfile, model, found, need, by_variable)
    except Exception as err:
        why = tuple(str(reported(err)).splitlines())
        return OutputStatus(branded, "out of date", files, why)
    for file in files:
        try:
            keep(
                file,
                records_folder(runfile) / f"{file.stem}.json",
                planned,
                files_read(need, by_variable),
                partial(changed_attributes, file, spec, runfile.identity, grid),
                partial(find_files, runfile, model, found, need, years_in_name(file)),
                planned=True,
            )
        except Exception as err:
            problem = reported(err)
            differs += [f"{file.name}:"] if len(files) > 1 else []
            differs += problem.problems or (problem.message,)
    if differs:
        return OutputStatus(branded, "out of date", files, tuple(differs))
    if absent:
        rest = _not_there(branded, said)
        there = f"{len(files)} of {len(files) + len(absent)} files are there, not {absent[0]}"
        there += f" and {len(absent) - 1} more" if len(absent) > 1 else ""
        return replace(rest, files=files, why=(there, *rest.why))
    return OutputStatus(branded, "done", files)


def _span(runfile: RunFile) -> tuple[str, str]:
    """The run's first and last month, as file names write them."""
    ends = zip(runfile.years, runfile.months, strict=True)
    first, last = (f"{year:04d}{month:02d}" for year, month in ends)
    return first, last


def _files(
    runfile: RunFile, unranged: Path, name: str, frequency: str
) -> tuple[tuple[Path, ...], list[str], list[Path]]:
    """The output's files over the run's time, the names of those that should be there too, and
    the files over some of that time that belong to another run. A file of several says in its
    record which ones they are (``output_files``). Separate runs, of a year each for example, say
    it only of their own, so their files are the output's if one run would cut them the same."""
    if frequency == "fx":
        return ((unranged,) if unranged.is_file() else ()), [], []
    times = {f: t for f, t in time_ranges(unranged).items() if _overlaps(runfile, *t)}
    there = [*times]
    for file in there:
        listed = _output_files(records_folder(runfile) / f"{file.stem}.json") or [file.name]
        start, end = (_FILE_TIME.findall(n) for n in (listed[0], listed[-1]))
        if start and end and _is_span(runfile, start[0][0], end[0][1]):
            files = tuple(f for f in there if f.name in listed)
            absent = [n for n in listed if not (unranged.parent / n).is_file()]
            return files, absent, [f for f in there if f.name not in listed]
    if _without_gap(runfile, [*times.values()]):
        try:
            same = cut_as_one_run(there, name, frequency)
        except OSError, ValueError, KeyError:
            same = True  # ``keep`` says which file can't be read
        if same:
            return tuple(there), [], []
    return (), [], there


def _without_gap(runfile: RunFile, times: list[tuple[str, str]]) -> bool:
    """Whether files with these ``times`` in their names cover the run's, each from the start of
    a year to the end of one, apart from the run's own start and end."""
    if not times or not _is_span(runfile, times[0][0], times[-1][1]):
        return False
    return all(
        int(start[:4]) == int(end[:4]) + 1 and end[4:6] in ("", "12") and start[4:6] in ("", "01")
        for (_, end), (start, _) in pairwise(times)
    )


def _is_span(runfile: RunFile, start: str, end: str) -> bool:
    """Whether a file name's time is the run's. Yearly names have only the years, and the finer
    ones more than the month."""
    first, last = _span(runfile)
    n = min(len(start), len(first))
    return (start[:n], end[:n]) == (first[:n], last[:n])


def _overlaps(runfile: RunFile, start: str, end: str) -> bool:
    first, last = _span(runfile)
    n = min(len(start), len(first))
    return start[:n] <= last[:n] and first[:n] <= end[:n]


def _output_files(record: Path) -> list[str]:
    """Every file of an output that has several, as a record of one of them says; else empty."""
    try:
        return [str(name) for name in json.loads(record.read_text())["output_files"]]
    except OSError, ValueError, KeyError, TypeError:
        return []


def _other_time(runfile: RunFile, files: list[Path]) -> tuple[str, ...]:
    first, last = _span(runfile)
    return tuple(f"{f.name}: over another time than this run, {first}-{last}" for f in files)


def _not_there(branded: str, said: Mapping[str, Any] | None) -> OutputStatus:
    """No file: what the last run that was asked for the output says."""
    if said is None:
        return OutputStatus(branded, "missing", why=("no run of this file was asked for it",))
    match said.get("status"):
        case "failed":
            why = (f"at {said['at']}:", *str(said.get("error", "")).splitlines())
            return OutputStatus(branded, "failed", why=why)
        case "written" | "kept":
            return OutputStatus(
                branded, "missing", why=(f"it was there at {said['at']}, and is gone",)
            )
        case "running" if said["ended"]:
            why = (f"the run was stopped at {said['ended']} while it was writing this",)
            return OutputStatus(branded, "missing", why=why)
        case "running":
            ago = duration(seconds_since(said["at"]))
            why = (f"started {ago} ago, at {said['at']}, unless the run was killed since",)
            return OutputStatus(branded, "running", why=why)
    how = "was stopped before it" if said["ended"] else "is still going, or it was killed"
    return OutputStatus(branded, "missing", why=(f"the run started at {said['started']} {how}",))


def _other_versions(runfile: RunFile) -> str | None:
    """Nothing written in this version, but in others: the default version is today's date."""
    here = records_folder(runfile)
    if here.is_dir() or not here.parent.is_dir():
        return None
    there = sorted(p.name for p in here.parent.glob("v*") if p.is_dir())
    if not there:
        return None
    return (
        f"nothing written as {here.name} yet, but as {', '.join(there)}; output.version in the run "
        "file says which one to look at (default: today)"
    )
