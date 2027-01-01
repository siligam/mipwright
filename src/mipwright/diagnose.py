"""Diagnose a run file against the real input: every problem ``mipwright run`` would meet, in one
pass, with nothing written.

``run`` stops an output at its first failing stage. ``diagnose`` runs the same stages
(``stages.py``) and goes on with every stage whose inputs exist, so a new model or recipe can be
fixed in one pass instead of one error at a time:

1. **recipe**: the recipe parses against the model's inputs; one grid; reader and grid provider
   registered.
2. **spec**: what CMIP asks for the output, from the grid's declared layout (no file needed).
3. **identity**: the run file's identity, the grid label and the output's DRS path and global
   attributes against the CMIP7 vocabularies (as ``write`` makes them; nothing written).
4. **files**: every file the run needs; all missing ones listed.
5. **read**: the reader's canonical dataset; per input its dimensions, units (and where they came
   from when not the file), time steps and bounds; years read that the run leaves out. The grid
   has the number of cells its label is registered with (ADR 0049).
6. **years**: the data covers the run's years from start to end (a file missing at either end
   leaves no gap for the reader to see). Time, units and finish don't wait for it.
7. **time**: each input's time method (the file's, the model description's, or assumed
   ``mean``, shown) is the one the output's ``cell_methods`` asks for (ADR 0015).
8. **units**: the recipe's units convert to the spec's; nothing computed. Doesn't wait for time.
9. **finish**: the recipe evaluated lazily and finished, every check run; the output path and
   whether it exists already (``run`` refuses to overwrite).

A stage that can't run says which earlier stage it waits for. Not checked: the written file.

With ``jobs``, several outputs are diagnosed at a time, in the lanes ``run`` uses (ADRs 0044, 0045).
"""

import dataclasses
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from typing import Any, Literal

import xarray as xr

from mipwright import canonical, mip
from mipwright.errors import MipwrightError, reported
from mipwright.finish import Finished
from mipwright.provenance import cmip_versions, untested
from mipwright.runfile import RunFile
from mipwright.schedule import Lanes
from mipwright.stages import (
    LevelTerm,
    Needs,
    Plugins,
    Timing,
    check_units,
    check_years,
    chosen_model,
    compile_spec,
    find_files,
    finish_output,
    grid_identity,
    level_terms,
    needs,
    no_step_before,
    output_files,
    over_time_summary,
    read_inputs,
    start_assumption,
    take_time,
    yearly_states,
)
from mipwright.timemethod import assumption
from mipwright.units import to_cf
from mipwright.workers import PROCESS_MEMORY, how_many, killed_twice, new_worker, tried_again
from mipwright.write import (
    overlapping,
    split,
)

Status = Literal["ok", "failed", "skipped"]
NOT_CHECKED = "the written file (diagnose writes nothing)"


@dataclass(frozen=True)
class Stage:
    """One stage of one output: ``ok``, ``failed`` with its problems, or ``skipped``.

    >>> s = Stage.failed("files", MipwrightError("model", "1 input file(s) missing", ("a.nc",)))
    >>> s.status, s.problems
    ('failed', ('[model] 1 input file(s) missing', 'a.nc'))
    >>> Stage.skipped("read", "files").notes
    ('needs the files stage',)
    """

    name: str
    status: Status
    problems: tuple[str, ...] = ()
    notes: tuple[str, ...] = ()

    @classmethod
    def failed(cls, name: str, err: MipwrightError, notes: Sequence[str] = ()) -> Stage:
        """A stage that raised ``err``, with every problem in it."""
        return cls(name, "failed", (f"[{err.layer}] {err.message}", *err.problems), tuple(notes))

    @classmethod
    def skipped(cls, name: str, waits_for: str) -> Stage:
        """A stage that can't run, because the stage ``waits_for`` failed."""
        return cls(name, "skipped", notes=(f"needs the {waits_for} stage",))


@dataclass(frozen=True)
class OutputDiagnosis:
    """Every stage of one output, in order, and the files a run would write, in the order of time:
    also those that are there already, and none if a stage failed. If its process was killed, there
    is only one stage, ``process``: which one it was in isn't known."""

    branded: str
    stages: tuple[Stage, ...]
    would_write: tuple[Path, ...] = ()

    @property
    def ok(self) -> bool:
        """Whether nothing failed."""
        return all(s.status == "ok" for s in self.stages)

    def __getitem__(self, name: str) -> Stage:
        return next(s for s in self.stages if s.name == name)


@dataclass(frozen=True)
class Diagnosis:
    """The diagnosis of a run file: one entry per selected output."""

    run_file: str
    model: str
    outputs: tuple[OutputDiagnosis, ...]
    cmip: Mapping[str, str | bool]
    note: str | None = None
    warnings: tuple[str, ...] = ()

    @property
    def ok(self) -> bool:
        """Whether nothing failed."""
        return all(o.ok for o in self.outputs)

    def __getitem__(self, branded: str) -> OutputDiagnosis:
        return next(o for o in self.outputs if o.branded == branded)

    def as_dict(self) -> dict[str, Any]:
        """The same report as plain data, JSON-ready."""
        return {
            "run_file": self.run_file,
            "model": self.model,
            "cmip": dict(self.cmip),
            "warnings": list(self.warnings),
            "ok": self.ok,
            "outputs": [
                {
                    "branded": o.branded,
                    "ok": o.ok,
                    "would_write": [str(f) for f in o.would_write],
                    "stages": [dataclasses.asdict(s) for s in o.stages],
                }
                for o in self.outputs
            ],
            "not_checked": [NOT_CHECKED],
        }

    def __str__(self) -> str:
        lines = [f"diagnose {self.run_file} (model {self.model})"]
        lines.append(
            f"CMIP tables {self.cmip['tables']}, vocabulary {self.cmip['vocabulary']}, "
            f"universe {self.cmip['universe']}"
        )
        if self.note:
            lines.append(f"note: {self.note}")
        lines += [f"warning: {w}" for w in self.warnings]
        for o in self.outputs:
            lines.append(f"{'ok  ' if o.ok else 'FAIL'} {o.branded}")
            for s in o.stages:
                lines.append(f"  {s.name:<9}{s.status}")
                lines += [f"    {p}" for p in s.problems]
                lines += [f"    note: {n}" for n in s.notes]
        lines.append(f"not checked: {NOT_CHECKED}")
        return "\n".join(lines)


def diagnose(
    runfile: RunFile,
    found: Plugins | None = None,
    progress: Callable[[str], None] = lambda _: None,
    *,
    jobs: int | Literal["auto"] = 1,
    memory: int | None = None,
) -> Diagnosis:
    """Run every stage of every selected output of ``runfile`` that can run; write nothing.

    An unknown model or grid is raised (there is nothing to diagnose); every other problem is
    reported.

    ``progress`` gets the name of each output when it is started. ``jobs`` and ``memory`` are those
    of ``run``, for outputs instead of files: with ``jobs`` over 1, that many at a time, each in a
    process of its own. The report is the same, in the order of ``select``.
    """
    jobs, memory, chosen = how_many(jobs, memory, found)
    found = found or Plugins.installed()
    model = chosen_model(runfile, found)
    if chosen:
        progress(chosen)
    if jobs > 1:
        outputs = _side_by_side(runfile, jobs, memory, progress)
    else:
        outputs = []
        for branded in runfile.select:
            progress(branded)
            outputs.append(_one(runfile, model, found, branded))
    return Diagnosis(
        str(runfile.path),
        model.name,
        tuple(outputs),
        cmip_versions(),
        untested(),
        runfile.warnings,
    )


def _one(runfile: RunFile, model: Any, found: Plugins, branded: str) -> OutputDiagnosis:
    targets: list[Path] = []
    stages = _stages(runfile, model, found, branded, targets)
    if any(s.status != "ok" for s in stages):  # finish can work where the years are wrong
        targets = []
    return OutputDiagnosis(branded, tuple(stages), tuple(targets))


def _one_alone(runfile: RunFile, branded: str) -> OutputDiagnosis:
    """Diagnose one output in a worker process."""
    found = Plugins.installed()
    return _one(runfile, chosen_model(runfile, found), found, branded)


def _side_by_side(
    runfile: RunFile, jobs: int, memory: int | None, progress: Callable[[str], None]
) -> list[OutputDiagnosis]:
    """The diagnoses in the order of ``select``, whichever is finished first."""
    done: dict[str, OutputDiagnosis] = {}
    begun: set[str] = set()

    def start(branded: str) -> Callable[[], OutputDiagnosis]:
        if branded not in begun:  # the second try has a line of its own
            begun.add(branded)
            progress(branded)
        return partial(_one_alone, runfile, branded)

    def died(branded: str, again: bool) -> None:
        if again:
            progress(tried_again(branded))
        else:
            done[branded] = OutputDiagnosis(branded, (Stage.failed("process", killed_twice()),))

    with Lanes(jobs, new_worker, memory) as lanes:
        lanes.each(
            runfile.select, start, done.__setitem__, died, lambda _: PROCESS_MEMORY, last=True
        )
    return [done[branded] for branded in runfile.select]


def _stages(
    runfile: RunFile, model: Any, found: Plugins, branded: str, targets: list[Path]
) -> list[Stage]:
    """The stages of one output; the files it would write are added to ``targets``."""
    stages: list[Stage] = []

    def attempt(name: str, call: Callable[[], Any], notes: Callable[[Any], Sequence[str]]) -> Any:
        try:
            value = call()
        except Exception as err:  # a damaged file or a plugin's bug: the next stages still run
            stages.append(Stage.failed(name, reported(err)))
            return None
        try:
            said = tuple(notes(value))
        except Exception as err:  # such as no file name, for a label the identity stage refuses
            said = (f"can't say more: {reported(err)}",)
        stages.append(Stage(name, "ok", notes=said))
        return value

    def none(_: object) -> Sequence[str]:
        return ()

    need: Needs | None = attempt(
        "recipe",
        lambda: needs(runfile.recipes, model, found, branded),
        lambda n: [
            *(f"{name}: stream {why}" for name, why in sorted(n.streams.items())),
            *(
                f"level term {term}, {part.recipe.text}: {name}: stream {why}"
                for term, part in sorted(n.terms.items())
                for name, why in sorted(part.streams.items())
            ),
            *(
                f"derived input {name}, {part.recipe.text}: {of}: stream {why}"
                for p in n.written
                for name, part in p.derived.items()
                for of, why in sorted(part.streams.items())
            ),
            *dict.fromkeys(  # two averages can have the same one
                f"mask {mask}, {p.grid.masks[mask].rule}: {name}: stream {why}"
                for p in n.parts
                for mask, part in p.masks.items()
                for name, why in part.streams.items()
            ),
        ],
    )
    if need is None:
        later = ("spec", "identity", "files", "read", "years", "time", "units", "finish")
        return [*stages, *(Stage.skipped(s, "recipe") for s in later)]

    spec = attempt(
        "spec",
        lambda: compile_spec(found, need),
        lambda s: [f"note in the file's comment: {s.note}"] if s.note else [],
    )
    if spec is None:
        stages.append(Stage.skipped("identity", "spec"))
    else:
        attempt("identity", lambda: _identity(runfile, need, spec), none)

    by_variable = attempt(
        "files", lambda: find_files(runfile, found, need), lambda f: _file_notes(f)
    )
    data = None
    if by_variable is None:
        stages += [Stage.skipped("read", "files"), Stage.skipped("years", "files")]
    else:
        data = attempt(
            "read",
            lambda: [read_inputs(model, found, part, by_variable) for part in need.taken],
            lambda d: _of_each(need, lambda p, x: _read_notes(x, p, runfile.years), d),
        )
        if data is None:
            stages.append(Stage.skipped("years", "read"))
        else:
            read = data
            cut = attempt(
                "years",
                lambda: [
                    check_years(runfile, part, d) for part, d in zip(need.taken, read, strict=True)
                ],
                lambda c: _of_each(
                    need,
                    lambda p, r, x: [*_cut_notes(r, x), *_start_notes(runfile, found, p, x)],
                    read,
                    c,
                ),
            )
            data = read if cut is None else cut  # failing, the later stages see what was read

    if spec is None or data is None:
        waits = "spec" if spec is None else "read"
        return [*stages, *(Stage.skipped(s, waits) for s in ("time", "units", "finish"))]
    taken = attempt(
        "time", lambda: take_time(found, need, data, spec), lambda t: _time_notes(t.timing)
    )
    if taken is None and need.averages:
        return [*stages, *(Stage.skipped(s, "time") for s in ("units", "finish"))]
    inputs = data[0] if taken is None else taken.inputs
    if attempt("units", lambda: check_units(found, need, inputs, spec), _units_notes) is None:
        return [*stages, Stage.skipped("finish", "units")]
    if taken is None:
        return [*stages, Stage.skipped("finish", "time")]
    attempt(
        "finish",
        lambda: _finished(
            runfile,
            found,
            taken.need,
            taken.data,
            spec,
            taken.timing,
            level_terms(runfile, model, found, need, by_variable, spec),
        ),
        lambda finished: _output_notes(runfile, need, spec, finished.dataset, targets),
    )
    return stages


def _finished(
    runfile: RunFile,
    found: Plugins,
    need: Needs,
    data: xr.Dataset,
    spec: Any,
    timing: Timing,
    terms: Mapping[str, LevelTerm],
) -> Finished:
    """The finished output; ``run`` can write it only if it can be split into files."""
    finished = finish_output(runfile, found, need, data, spec, timing, terms)
    split(finished.dataset, spec.out_name, spec.frequency)
    return finished


def _identity(runfile: RunFile, need: Needs, spec: Any) -> None:
    """The DRS path and global attributes ``write`` would make, checked against the
    vocabularies; raises with every attribute problem."""
    grid = grid_identity(need.file_grid, spec)
    problems = []
    try:
        mip.active().path(spec, runfile.identity, grid, time_range=None, version=runfile.version)
    except MipwrightError as err:
        problems += [err.message, *err.problems]
    attrs = mip.active().global_attributes(
        spec,
        runfile.identity,
        grid,
        tracking_id=mip.active().tracking_prefix + "00000000-0000-0000-0000-000000000000",
        creation_date=datetime.now(UTC),
    )
    problems += mip.active().attribute_problems(attrs)
    if problems:
        raise MipwrightError(
            "edge", f"{need.branded}: file name and global attributes", tuple(problems)
        )


def _file_notes(by_variable: Mapping[str, list[Any]]) -> list[str]:
    notes = [f"{name}: {len(files)} file(s)" for name, files in sorted(by_variable.items())]
    distinct = {f for files in by_variable.values() for f in files}
    total = sum(len(files) for files in by_variable.values())
    if len(distinct) < total:
        notes.append(f"{len(distinct)} distinct file(s) for {total}: some hold several variables")
    return notes


def _of_each(need: Needs, notes: Callable[..., Sequence[str]], *data: Sequence[Any]) -> list[str]:
    """The notes on each of the data that are read at once (``need.taken``); with the recipe's
    operation they are for, if there are several."""
    return [
        f"{text}: {said}" if text else said
        for text, part, *each in zip(need.averages or [""], need.taken, *data, strict=True)
        for said in notes(part, *each)
    ]


def _read_notes(data: xr.Dataset, need: Needs, years: tuple[int, int]) -> list[str]:
    notes = []
    covers = {v.name: v.one_number_for for v in need.variables}
    for name in sorted(need.recipe.inputs):
        var = data[name]
        sizes = ", ".join(f"{d}={n}" for d, n in var.sizes.items())
        units = var.attrs.get("units")
        source = var.attrs.get("units_source")
        if source:
            units = f"{units} ({source}: {var.attrs.get('units_note', '')})"
        fill = var.attrs.get("missing_means")
        filled = (
            f"; missing means {fill:g} ({var.attrs.get('missing_note', '')})"
            if fill is not None
            else ""
        )
        if "missing_at_floor" in var.attrs:
            filled += f"; missing at the sea floor ({var.attrs['missing_at_floor']})"
        if "at_end_of_step" in var.attrs:
            filled += f"; over a step, given at its end ({var.attrs['at_end_of_step']})"
        mask = f"; mask {var.attrs['mask']}" if "mask" in var.attrs else ""
        if "outside" in var.attrs:
            mask += f", {var.attrs['outside']:g} outside ({var.attrs['outside_note']})"
        number = f"; the model's number for {covers[name]}" if covers.get(name) else ""
        notes.append(f"{name}: {sizes}; units {units}{filled}{mask}{number}")
    if canonical.TIME in data.dims:
        times = [canonical.timestamp(t) for t in data[canonical.TIME].values]
        bounds = "with" if canonical.TIME_BOUNDS in data else "without"
        notes.append(f"time: {len(times)} steps, {times[0]} to {times[-1]}, {bounds} bounds")
        at_year_end = yearly_states(need, data)  # 00:00 on January 1 is the end of a year then
        starts = [at_year_end and canonical.clock(t)[1:] == (1, 1, 0, 0, 0) for t in times]
        held = sorted({t.year - begins for t, begins in zip(times, starts, strict=True)})
        outside = [y for y in held if not years[0] <= y <= years[1]]
        if outside:
            notes.append(
                f"the files hold {held[0]}-{held[-1]}; input.years takes {years[0]}-{years[1]}: "
                f"{len(outside)} year(s) read that the run leaves out (the years stage cuts them)"
            )
    return notes


def _cut_notes(read: xr.Dataset, cut: xr.Dataset) -> list[str]:
    if canonical.TIME not in read.dims or cut.sizes[canonical.TIME] == read.sizes[canonical.TIME]:
        return []
    times = [canonical.timestamp(t) for t in cut[canonical.TIME].values]
    return [
        f"cut to the run: {len(times)} of {read.sizes[canonical.TIME]} time steps, "
        f"{times[0]} to {times[-1]}"
    ]


def _start_notes(runfile: RunFile, found: Plugins, need: Needs, cut: xr.Dataset) -> list[str]:
    assumed = start_assumption(runfile, need, cut)
    no_before = no_step_before(runfile, found, need, cut)
    return [
        *([f"assumed start: {assumed}"] if assumed else []),
        *([f"warning: {no_before}"] if no_before else []),
    ]


def _units_notes(value: tuple[Any, Any, list[str]]) -> list[str]:
    units, convert, assumed = value
    note = f"recipe gives {to_cf(units)}"
    if (convert.scale, convert.offset) != (1.0, 0.0):
        note += f"; converted by scale {convert.scale}, offset {convert.offset}"
    return [note, *(f"assumed scale: {a}" for a in assumed)]


def _time_notes(timing: Timing) -> list[str]:
    methods = timing.methods
    notes = [f"{n}: steps {s}" for n, s in sorted(timing.steps.items())]
    notes += [f"{n}: {m.method} ({m.source})" for n, m in sorted(methods.items())]
    notes += [
        f"assumed time method: {a}" for n, m in sorted(methods.items()) if (a := assumption(n, m))
    ]
    notes += timing.from_means
    for op, made in over_time_summary(timing).items():
        notes.append(
            f"{op}: {made['periods']} {made['to']} periods from {made['input_steps']} "
            f"input steps, {made['from']} until {made['until']}"
        )
    return notes + [f"warning: {w}" for w in timing.warnings]


def _output_notes(
    runfile: RunFile, need: Needs, spec: Any, ds: xr.Dataset, targets: list[Path]
) -> list[str]:
    grid = grid_identity(need.file_grid, spec)
    targets += output_files(runfile, spec, grid, ds)
    if len(targets) == 1:
        notes = [f"would write {targets[0]}"]
        exist = ["that file exists: run refuses to overwrite it"]
    else:
        notes = [f"would write {len(targets)} files, {targets[0]} to {targets[-1].name}"]
        exist = [f"{t.name} exists: run refuses to overwrite it" for t in targets if t.exists()]
    if any(t.exists() for t in targets):
        notes += exist
    others = {file: None for target in targets for file in overlapping(target)}
    notes += [
        f"{file.name} has some of the same time: run refuses to write both in one version"
        for file in others
    ]
    return notes
