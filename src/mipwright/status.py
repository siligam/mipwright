"""How far a run file is: which outputs are done, out of date, failed or missing (ADR 0036).

What is there decides: an output is ``done`` if its file is there and ``mipwright run --missing``
would keep it, and ``out of date`` if this run would make it differently. If there is no file, the
history of the runs says why: it ``failed``, or it is ``missing``, because no run got to it.

Nothing is computed and no model output is opened, so this takes seconds. Whether an output that is
not there would work now is ``diagnose``'s question.
"""

from collections import Counter
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, get_args

from mipwright.errors import MipwrightError, reported
from mipwright.history import last_said
from mipwright.run import (
    Needs,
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
from mipwright.write import changed_attributes, path, time_ranges

State = Literal["done", "out of date", "failed", "missing"]
STATES: tuple[State, ...] = get_args(State)


@dataclass(frozen=True)
class OutputStatus:
    """One output: its state, its file if there is one, and why it isn't done."""

    branded: str
    state: State
    file: Path | None = None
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
                    "file": str(o.file) if o.file else None,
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
    file, others = _file(runfile, unranged, fixed=spec.frequency == "fx")
    if file is None and others:
        return OutputStatus(branded, "out of date", others[0], _other_time(runfile, others))
    if file is None:
        return _not_there(branded, said)
    try:
        _compare(
            runfile,
            model,
            found,
            need,
            file,
            lambda: changed_attributes(file, spec, runfile.identity, grid),
        )
    except Exception as err:
        problem = reported(err)
        return OutputStatus(branded, "out of date", file, problem.problems or (problem.message,))
    return OutputStatus(branded, "done", file)


def _compare(
    runfile: RunFile,
    model: Any,
    found: Plugins,
    need: Needs,
    file: Path,
    changed: Callable[[], list[str]],
) -> None:
    """Raises with what this run would do differently from the one that wrote ``file``."""
    try:
        by_variable = find_files(runfile, model, found, need)
    except MipwrightError as err:
        gone = tuple(str(err).splitlines())
        raise MipwrightError(err.layer, err.message, gone) from err
    keep(
        file,
        records_folder(runfile) / f"{file.stem}.json",
        planned_record(runfile, model, found, need, by_variable),
        files_read(need, by_variable),
        changed,
        planned=True,
    )


def _span(runfile: RunFile) -> tuple[str, str]:
    """The run's first and last month, as file names write them."""
    ends = zip(runfile.years, runfile.months, strict=True)
    first, last = (f"{year:04d}{month:02d}" for year, month in ends)
    return first, last


def _file(runfile: RunFile, unranged: Path, *, fixed: bool) -> tuple[Path | None, list[Path]]:
    """The output's file over the run's time, else those over some of it. Yearly file names have
    only the years, and the finer ones more than the month."""
    if fixed:
        return (unranged if unranged.is_file() else None), []
    first, last = _span(runfile)
    others = []
    for file, (start, end) in time_ranges(unranged).items():
        n = min(len(start), len(first))
        if (start[:n], end[:n]) == (first[:n], last[:n]):
            return file, []
        if start[:n] <= last[:n] and first[:n] <= end[:n]:
            others.append(file)
    return None, others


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
