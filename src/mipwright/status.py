"""How far a run file is: which outputs are done, running, out of date, failed or missing
(ADRs 0036, 0043 and 0046).

What is there decides: an output is ``done`` if its file is there and ``mipwright run --missing``
would keep it, and ``out of date`` if this run would make it differently. A long run has several
files, and is done when all of them are. If there is no file, or not every one, the
history of the runs says why: it is ``running``, it ``failed``, or it is ``missing``, because no run
got to it. A run that was killed can't say so. If its process is known to be gone, what it was
writing ``failed``; if that can't be said from here, it stays ``running`` (ADR 0046).

Nothing is computed and no model output is opened, so this takes seconds. Whether an output that is
not there would work now is ``diagnose``'s question.
"""

import json
import re
from collections import Counter
from collections.abc import Mapping, Sequence
from contextlib import suppress
from dataclasses import dataclass, replace
from functools import partial
from itertools import pairwise
from pathlib import Path
from typing import Any, Literal, get_args

from mipwright import mip
from mipwright.errors import MipwrightError, reported
from mipwright.history import duration, histories, last_said, look_for, seconds_since
from mipwright.provenance import keep, planned_record
from mipwright.runfile import RunFile, records_folder
from mipwright.stages import Plugins, chosen_model, compile_spec, find_files, grid_identity, needs
from mipwright.write import (
    changed_attributes,
    cut_as_one_run,
    time_covered,
    time_ranges,
    years_covered,
)

State = Literal["done", "running", "out of date", "failed", "missing"]
STATES: tuple[State, ...] = get_args(State)
_MOMENT = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ")


_ORDER = ("fx", "dec", "yr", "mon", "day", "6hr", "3hr", "1hr")
"""Frequencies as the short report lists them; any other comes after these."""
_SHOWN = 5
"""How many outputs with the same reason the short report names."""


@dataclass(frozen=True)
class OutputStatus:
    """One output: its state, its files that are there, and why it isn't done. ``size``: of these
    files on disk, in bytes. ``seconds``: the time it took to write them, added up; None if the
    histories don't have it for every one."""

    branded: str
    state: State
    files: tuple[Path, ...] = ()
    why: tuple[str, ...] = ()
    size: int = 0
    seconds: float | None = None


@dataclass(frozen=True)
class LastRun:
    """The last run of the run file in this version. ``ended`` is None while it is going, and
    after it was killed. ``killed`` says which, or is None if that can't be said from here; then
    ``look_for`` helps. ``outputs``: how many it was asked for."""

    started: str
    ended: str | None
    outputs: int
    killed: bool | None = False
    look_for: str = ""

    def __str__(self) -> str:
        what = f"last run: {self.outputs} output{'s' * (self.outputs != 1)}"
        since = seconds_since(self.started)
        if self.ended is not None:
            return f"{what}, {self.started}, took {duration(since - seconds_since(self.ended))}"
        what += f", started {duration(since)} ago, at {self.started}"
        if self.killed is None:
            look = f"; look for {self.look_for}" if self.look_for else ""
            return f"{what}, and not ended, or it was killed{look}"
        return f"{what}, {'and was killed' if self.killed else 'still going'}"


@dataclass(frozen=True)
class RunStatus:
    """The status of a run file: one entry per selected output, in its order. As text, it is
    short: how many outputs are in which state, by realm and frequency, and why the others aren't
    done. ``listing`` has a line for every output.

    >>> outputs = (
    ...     OutputStatus("atmos.tas.tavg-h2m-hxy-u.mon.glb", "done"),
    ...     OutputStatus("atmos.rsut.tavg-u-hxy-u.mon.glb", "failed", why=("no input",)),
    ... )
    >>> now = RunStatus("run.yaml", "v20261220", outputs)
    >>> print(now)
                done  failed
    atmos  mon     1       1
    <BLANKLINE>
    failed (1)
      atmos.rsut.tavg-u-hxy-u.mon.glb
        no input
    <BLANKLINE>
    run.yaml, v20261220: 1 of 2 done, 1 failed
    >>> print(now.listing(states=["failed"]))
    failed       atmos.rsut.tavg-u-hxy-u.mon.glb
      no input
    <BLANKLINE>
    1 of 2 outputs shown
    run.yaml, v20261220: 1 of 2 done, 1 failed
    """

    run_file: str
    version: str
    outputs: tuple[OutputStatus, ...]
    note: str | None = None
    last_run: LastRun | None = None

    @property
    def ok(self) -> bool:
        """Whether every output is done."""
        return all(o.state == "done" for o in self.outputs)

    @property
    def counts(self) -> dict[str, int]:
        """How many outputs are in each state, 0 included."""
        count = Counter(o.state for o in self.outputs)
        return {state: count[state] for state in STATES}

    def chosen(self, part: str = "", states: Sequence[str] = ()) -> tuple[OutputStatus, ...]:
        """The outputs with ``part`` in their name that are in one of ``states`` (default: any)."""
        return tuple(
            o for o in self.outputs if part in o.branded and (not states or o.state in states)
        )

    def as_dict(self, part: str = "", states: Sequence[str] = ()) -> dict[str, Any]:
        """The same report as plain data, JSON-ready. Only ``outputs`` is narrowed down by ``part``
        and ``states`` (``chosen``)."""
        last = self.last_run
        return {
            "run_file": self.run_file,
            "version": self.version,
            "ok": self.ok,
            "note": self.note,
            "counts": self.counts,
            "last_run": last
            and {
                "started": last.started,
                "ended": last.ended,
                "killed": last.killed,
                "look_for": last.look_for,
                "outputs": last.outputs,
            },
            "outputs": [
                {
                    "branded": o.branded,
                    "state": o.state,
                    "files": [str(f) for f in o.files],
                    "why": list(o.why),
                    "size": o.size,
                    "seconds": o.seconds,
                }
                for o in self.chosen(part, states)
            ],
        }

    def listing(self, part: str = "", states: Sequence[str] = ()) -> str:
        """A line for each output that is ``chosen``: its state, its name, the size of its files
        and the time they took, and all that is known about why it isn't done."""
        shown = self.chosen(part, states)
        lines = []
        for o in shown:
            facts = [readable_size(o.size)] if o.files else []
            facts += [duration(o.seconds)] if o.seconds is not None else []
            lines.append("  ".join([f"{o.state:<11}", o.branded, *facts]))
            lines += [f"  {line}" for line in o.why]
        lines += [""] if lines else []
        if len(shown) < len(self.outputs):
            lines.append(f"{len(shown)} of {len(self.outputs)} outputs shown")
        return "\n".join([*lines, *self._totals()])

    def __str__(self) -> str:
        return "\n".join([*_table(self.outputs), "", *self.reasons(), *self._totals()])

    def reasons(self, before: str = "") -> list[str]:
        """Why outputs aren't done, by state, as lines; ``before`` begins each heading."""
        lines = []
        for state in STATES[1:]:
            if not (those := self.chosen(states=[state])):
                continue
            lines.append(f"{before}{state} ({len(those)})")
            for names, why in _by_reason(those):
                shown = names if len(names) <= _SHOWN else names[: _SHOWN - 1]
                lines += [f"  {name}" for name in shown]
                if more := len(names) - len(shown):
                    lines.append(f"  and {more} more")
                lines += [f"    {line}" for line in why]
            lines.append("")
        return lines

    def _totals(self) -> list[str]:
        """The last lines, where they are seen however long the report is."""
        return [
            *([f"note: {self.note}"] if self.note else []),
            *([str(self.last_run)] if self.last_run else []),
            f"{self.run_file}, {self.version}: {_summed(self.counts)}",
        ]


@dataclass(frozen=True)
class SeveralStatus:
    """The status of several run files, such as the batches of a long run: a line for each, why
    outputs aren't done, and the totals of all.

    >>> a = RunStatus("a.yaml", "v1", (OutputStatus("x", "done"), OutputStatus("y", "done")))
    >>> b = RunStatus("b.yaml", "v1", (OutputStatus("x", "failed", why=("no input",)),))
    >>> print(SeveralStatus((a, b)))
            done  failed
    a.yaml     2       .
    b.yaml     .       1
    <BLANKLINE>
    b.yaml: failed (1)
      x
        no input
    <BLANKLINE>
    2 run files: 2 of 3 done, 1 failed
    """

    runs: tuple[RunStatus, ...]

    @property
    def ok(self) -> bool:
        """Whether every output of every run file is done."""
        return all(run.ok for run in self.runs)

    @property
    def counts(self) -> dict[str, int]:
        """How many outputs of all run files are in each state, 0 included."""
        return {state: sum(run.counts[state] for run in self.runs) for state in STATES}

    def chosen(self, part: str = "", states: Sequence[str] = ()) -> tuple[OutputStatus, ...]:
        """The outputs of all run files as ``RunStatus.chosen`` has them."""
        return tuple(o for run in self.runs for o in run.chosen(part, states))

    def as_dict(self, part: str = "", states: Sequence[str] = ()) -> dict[str, Any]:
        """The same report as plain data: ``run_files`` has that of each."""
        runs = [run.as_dict(part, states) for run in self.runs]
        return {"ok": self.ok, "counts": self.counts, "run_files": runs}

    def listing(self, part: str = "", states: Sequence[str] = ()) -> str:
        """The listing of each run file, and the totals of all."""
        listings = [run.listing(part, states) for run in self.runs]
        return "\n\n".join([*listings, self._total()])

    def __str__(self) -> str:
        states = [s for s in STATES if s == "done" or self.counts[s]]
        rows: dict[tuple[str, ...], dict[str, int]]
        rows = {(run.run_file,): run.counts for run in self.runs}
        lines = [*_columns(rows, states), ""]
        for run in self.runs:
            lines += [f"{run.run_file}: note: {run.note}", ""] if run.note else []
            going = run.last_run is not None and run.last_run.ended is None
            lines += [f"{run.run_file}: {run.last_run}", ""] if going else []
            lines += run.reasons(f"{run.run_file}: ")
        return "\n".join([*lines, self._total()])

    def _total(self) -> str:
        return f"{len(self.runs)} run files: {_summed(self.counts)}"


def _summed(counts: Mapping[str, int]) -> str:
    others = [f"{n} {state}" for state, n in counts.items() if n and state != "done"]
    return ", ".join([f"{counts['done']} of {sum(counts.values())} done", *others])


def _table(outputs: Sequence[OutputStatus]) -> list[str]:
    """How many outputs are in which state: a row for each realm and frequency, long intervals
    first, and a column for each state there is."""
    count = Counter((*_group(o.branded), o.state) for o in outputs)
    rows = sorted(
        {_group(o.branded) for o in outputs},
        key=lambda g: (g[0], _ORDER.index(g[1]) if g[1] in _ORDER else len(_ORDER), g[1]),
    )
    states = [s for s in STATES if s == "done" or any(o.state == s for o in outputs)]
    return _columns({(*g,): {s: count[*g, s] for s in states} for g in rows}, states)


def _columns(rows: Mapping[tuple[str, ...], Mapping[str, int]], states: Sequence[str]) -> list[str]:
    """A table: the parts of each row's name, and its number for each of ``states``."""
    left = [max(map(len, column)) for column in zip(*rows, strict=True)]
    lines = ["  ".join([" " * (sum(left) + 2 * (len(left) - 1)), *states])]
    for name, count in rows.items():
        parts = [f"{part:<{w}}" for part, w in zip(name, left, strict=True)]
        numbers = [(str(count[s]) if count[s] else ".").rjust(len(s)) for s in states]
        lines.append("  ".join([*parts, *numbers]))
    return lines


def _group(branded: str) -> tuple[str, str]:
    """The realm and the frequency in a branded name, which may be one CMIP doesn't have."""
    try:
        name = mip.parse(branded)
    except MipwrightError:
        return branded.split(".")[0], "?"
    return name.group, name.frequency


def _by_reason(outputs: Sequence[OutputStatus]) -> list[tuple[list[str], tuple[str, ...]]]:
    """The names of the outputs with the same reason, and that reason, in the order of the first.
    An output's own name in it makes no other reason, nor does a time: it becomes the first and
    the last there are.

    >>> gone = "it was there at 2026-12-24T16:{}:00Z, and is gone"
    >>> two = [OutputStatus(f"v{m}", "missing", why=(gone.format(m),)) for m in (50, 49)]
    >>> _by_reason(two)[0][1]
    ('it was there at 2026-12-24T16:49:00Z to 2026-12-24T16:50:00Z, and is gone',)
    """
    groups: dict[str, tuple[list[str], list[list[str]]]] = {}
    for o in outputs:
        why = "\n".join(o.why).replace(f"{o.branded}: ", "")
        names, moments = groups.setdefault(_MOMENT.sub("\0", why), ([], []))
        names.append(o.branded)
        moments.append(_MOMENT.findall(why))
    found = []
    for why, (names, moments) in groups.items():
        for times in zip(*moments, strict=True):
            first, last = min(times), max(times)
            why = why.replace("\0", first if first == last else f"{first} to {last}", 1)
        found.append((names, tuple(why.splitlines())))
    return found


def readable_size(size: int) -> str:
    """A size to read, in steps of 1000 as disk space is counted.

    >>> readable_size(700), readable_size(82_400_000), readable_size(1_260_000_000_000)
    ('700 B', '82.4 MB', '1.3 TB')
    """
    number, unit = float(size), "B"
    for larger in ("kB", "MB", "GB", "TB"):
        if number < 1000:
            break
        number, unit = number / 1000, larger
    return f"{size} B" if unit == "B" else f"{number:.1f} {unit}"


def status(runfile: RunFile, found: Plugins | None = None) -> RunStatus:
    """The state of every selected output of ``runfile``; writes nothing. An unknown model or grid
    is raised, as ``run`` does."""
    found = found or Plugins.installed()
    model = chosen_model(runfile, found)
    runs = histories(runfile.output_root, runfile.path, runfile.version)
    said = last_said(runs)
    outputs = tuple(
        _measured(_one(runfile, model, found, b, said.get(b)), said.get(b)) for b in runfile.select
    )
    last = runs[-1] if runs else None
    return RunStatus(
        str(runfile.path),
        runfile.version,
        outputs,
        _other_versions(runfile),
        LastRun(
            last["started"], last["ended"], len(last["outputs"]), last["killed"], look_for(last)
        )
        if last
        else None,
    )


def _measured(one: OutputStatus, said: Mapping[str, Any] | None) -> OutputStatus:
    """``one`` with the size of its files, and the time they took as the histories have it."""
    size = 0
    for file in one.files:
        with suppress(OSError):  # removed since
            size += file.stat().st_size
    seconds = None
    if one.files and said is not None:
        with suppress(KeyError, TypeError, ValueError):  # not every file is in a history
            seconds = sum(float(said["effort"][file.name]["seconds"]) for file in one.files)
    return replace(one, size=size, seconds=seconds)


def _one(
    runfile: RunFile, model: Any, found: Plugins, branded: str, said: Mapping[str, Any] | None
) -> OutputStatus:
    try:
        need = needs(runfile.recipes, model, found, branded)
        spec = compile_spec(found, need)
        grid = grid_identity(need.file_grid, spec)
        unranged = runfile.output_root / mip.active().path(
            spec, runfile.identity, grid, time_range=None, version=runfile.version
        )
    except Exception as err:  # a plugin's bug too: the other outputs have a status
        why = ("a run would stop at once:", *str(reported(err)).splitlines())
        return OutputStatus(branded, "failed", why=why)
    files, absent, others = _files(
        runfile, unranged, spec.out_name, spec.frequency, at_year_end=spec.at_year_end
    )
    if others:
        why = _other_time(runfile, others)
        return OutputStatus(branded, "out of date", (*files, *others), why)
    if not files:
        return _not_there(branded, said)
    differs: list[str] = []
    try:
        by_variable = find_files(runfile, found, need)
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
                partial(changed_attributes, file, spec, runfile.identity, grid),
                partial(
                    find_files,
                    runfile,
                    found,
                    need,
                    years_covered(file, spec.frequency, at_year_end=spec.at_year_end),
                ),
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


def _span(runfile: RunFile, *, at_year_end: bool = False) -> tuple[str, str]:
    """The run's first and last month, as file names write them. ``at_year_end``: for states at the
    end of a year, which a run that stops inside its last year doesn't have for that one."""
    (start, stop), months = runfile.years, runfile.months
    if at_year_end and months[1] != 12:
        stop, months = stop - 1, (months[0], 12)
    ends = zip((start, stop), months, strict=True)
    first, last = (f"{year:04d}{month:02d}" for year, month in ends)
    return first, last


def _files(
    runfile: RunFile, unranged: Path, name: str, frequency: str, *, at_year_end: bool
) -> tuple[tuple[Path, ...], list[str], list[Path]]:
    """The output's files over the run's time, the names of those that should be there too, and
    the files over some of that time that belong to another run. A file of several says in its
    record which ones they are (``output_files``). Separate runs, of a year each for example, say
    it only of their own, so their files are the output's if one run would cut them the same."""
    if frequency == "fx":
        return ((unranged,) if unranged.is_file() else ()), [], []
    span = _span(runfile, at_year_end=at_year_end)
    ranges = time_ranges(unranged, frequency, at_year_end=at_year_end)
    times = {f: t for f, t in ranges.items() if _overlaps(span, *t)}
    there = [*times]
    for file in there:
        listed = _output_files(records_folder(runfile) / f"{file.stem}.json") or [file.name]
        start, end = (
            time_covered(n, frequency, at_year_end=at_year_end) for n in (listed[0], listed[-1])
        )
        if start and end and _is_span(span, start[0], end[1]):
            files = tuple(f for f in there if f.name in listed)
            absent = [n for n in listed if not (unranged.parent / n).is_file()]
            return files, absent, [f for f in there if f.name not in listed]
    if _without_gap(span, [*times.values()]):
        try:
            same = cut_as_one_run(there, name, frequency)
        except OSError, ValueError, KeyError:
            same = True  # ``keep`` says which file can't be read
        if same:
            return tuple(there), [], []
    return (), [], there


def _without_gap(span: tuple[str, str], times: list[tuple[str, str]]) -> bool:
    """Whether files that cover these ``times`` cover the run's, each from the start of
    a year to the end of one, apart from the run's own start and end."""
    if not times or not _is_span(span, times[0][0], times[-1][1]):
        return False
    return all(
        int(start[:4]) == int(end[:4]) + 1 and end[4:6] in ("", "12") and start[4:6] in ("", "01")
        for (_, end), (start, _) in pairwise(times)
    )


def _is_span(span: tuple[str, str], start: str, end: str) -> bool:
    """Whether the time a file covers is the run's. Yearly names have only the years, and the finer
    ones more than the month."""
    first, last = span
    n = min(len(start), len(first))
    return (start[:n], end[:n]) == (first[:n], last[:n])


def _overlaps(span: tuple[str, str], start: str, end: str) -> bool:
    first, last = span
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
    """No file: what the last run that got to the output says, and a later one that didn't."""
    if said is None:
        return OutputStatus(branded, "missing", why=("no run of this file was asked for it",))
    later = (_not_reached(said["later"]),) if "later" in said else ()
    match said.get("status"):
        case "failed":
            why = (f"at {said['at']}:", *str(said.get("error", "")).splitlines(), *later)
            return OutputStatus(branded, "failed", why=why)
        case "written" | "kept":
            why = (f"it was there at {said['at']}, and is gone", *later)
            return OutputStatus(branded, "missing", why=why)
        case "running" if said["ended"]:
            why = (f"the run was stopped at {said['ended']} while it was writing this", *later)
            return OutputStatus(branded, "missing", why=why)
        case "running" if said["killed"]:
            why = (f"the run was killed while it was writing this, started at {said['at']}", *later)
            return OutputStatus(branded, "failed", why=why)
        case "running":
            going = f"started {duration(seconds_since(said['at']))} ago, at {said['at']}"
            if said["killed"] is None:
                going += ", unless the run was killed since"
                going += f"; look for {said['look_for']}" if said["look_for"] else ""
            return OutputStatus(branded, "running", why=(going, *later))
    return OutputStatus(branded, "missing", why=(_not_reached(said),))


def _not_reached(run: Mapping[str, Any]) -> str:
    """What became of a run that didn't get to an output."""
    if run["ended"]:
        how = "was stopped before it"
    elif run["killed"] is None:
        how = "is still going, or it was killed"
    else:
        how = "was killed before it" if run["killed"] else "is still going"
    return f"the run started at {run['started']} {how}"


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
