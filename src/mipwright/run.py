"""Running a run file: each selected output from model files to a checked CMIP7 file.

For each output: every stage (``stages.py``), then written and checked again. A failing output
doesn't stop the others; every failure is reported at the end. Each written file gets a run record
(JSON) under ``<root>/records/<version>/``: inputs, recipe, units, checks, and the versions of the
CMIP tables and vocabulary it was written by.
"""

import json
import math
import os
import time
import uuid
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from typing import Any, Literal

import xarray as xr

from mipwright import __version__, timemethod
from mipwright.errors import MipwrightError, reported
from mipwright.history import History, duration
from mipwright.model import ModelDescription
from mipwright.provenance import cmip_versions, keep, packages_used, planned_record
from mipwright.resources import forget_peak, peak_memory
from mipwright.runfile import RunFile, records_folder
from mipwright.schedule import Lanes, most_first
from mipwright.spec import VariableSpec
from mipwright.stages import (
    Plugins,
    check_units,
    check_years,
    chosen_model,
    compile_spec,
    derived_in,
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
)
from mipwright.summary import Steps, Summary, Watch
from mipwright.units import to_cf
from mipwright.workers import (
    CHUNKS_IN_MEMORY,
    PROCESS_MEMORY,
    TMP_LEFT,
    how_many,
    killed_twice,
    new_worker,
    tried_again,
)
from mipwright.write import (
    GridIdentity,
    changed_attributes,
    chunks,
    new_tracking_id,
    require_free,
    steps_per_chunk,
    write,
    years_covered,
)


@dataclass(frozen=True)
class Effort:
    """What it took to write a file, for the history (ADR 0044). ``read`` and ``size``: bytes of
    the inputs and of the output, not compressed; ``read`` is the file's share of what all files of
    the output read. ``peak_memory``: bytes, the most the process used from the start of the output
    until this file was written; None where the system doesn't say."""

    read: int
    size: int
    seconds: float
    peak_memory: int | None


@dataclass(frozen=True)
class OutputFile:
    """One file of an output. ``kept``: it was there already (``run`` with ``missing``).
    ``summary``: its mean, minimum and maximum. ``effort``: None for a file that was kept."""

    path: Path
    kept: bool = False
    summary: Summary | None = None
    effort: Effort | None = None


@dataclass(frozen=True)
class Outcome:
    """One output: its files, in the order of time, or the error that stopped it. A long run has
    several files (ADR 0040), and those finished before an error are there. ``warnings`` say what
    may be wrong with what was written (``averaging_order``). ``units``: those of the summaries.

    >>> two = Outcome("a", (OutputFile(Path("1850.nc"), kept=True), OutputFile(Path("1851.nc"))))
    >>> two.kept, two.path
    (False, None)
    """

    branded: str
    files: tuple[OutputFile, ...] = ()
    error: MipwrightError | None = None
    warnings: tuple[str, ...] = ()
    units: str = ""

    @property
    def kept(self) -> bool:
        """Whether nothing had to be written."""
        return bool(self.files) and all(f.kept for f in self.files)

    @property
    def path(self) -> Path | None:
        """The file of an output that has just one."""
        return self.files[0].path if len(self.files) == 1 else None

    @property
    def summary(self) -> Summary | None:
        """The summary of an output that has just one file."""
        return self.files[0].summary if len(self.files) == 1 else None


@dataclass(frozen=True)
class OutputDone:
    """What ``run`` tells when an output is finished: its outcome, how long it took, and how many
    of the run's outputs are finished now. As a string, one line for a terminal or a job's log.

    >>> failed = Outcome("a.b", error=MipwrightError("model", "a.b: 1 input file(s) missing"))
    >>> print(OutputDone(failed, seconds=3.4, done=2, total=121))
    [  2/121] FAIL a.b  3 s  [model] 1 input file(s) missing
    """

    outcome: Outcome
    seconds: float
    done: int
    total: int

    def __str__(self) -> str:
        o = self.outcome
        count = f"[{self.done:>{len(str(self.total))}}/{self.total}]"
        line = f"{count} {_verdict(o)} {o.branded}  {duration(self.seconds)}"
        if o.error is None:
            return line
        first = str(o.error).splitlines()[0]
        return f"{line}  {first.replace(f'{o.branded}: ', '', 1)}"


def run(
    runfile: RunFile,
    found: Plugins | None = None,
    progress: Callable[[str], None] = lambda _: None,
    *,
    finished: Callable[[OutputDone], None] = lambda _: None,
    jobs: int | Literal["auto"] = 1,
    memory: int | None = None,
    missing: bool = False,
) -> list[Outcome]:
    """Run every selected output of ``runfile``; nothing raised for one output's failure.

    ``progress`` gets the name of each output when it is started, ``finished`` an ``OutputDone``
    when it is finished. Neither is called while the other is still going, also with ``jobs``.

    With ``jobs`` over 1, that many files at a time, each in a process of its own (ADR 0044): all
    outputs are prepared first (``progress`` gets a line about that too), then the files with the
    most work are written first. Those processes look the installed plugins up themselves, so
    ``found`` can't be given then. They import the script that calls this, which so needs its
    ``if __name__ == "__main__":``.

    ``jobs="auto"`` takes as many as there are cores and memory for (``automatic``).

    ``memory``, in bytes, is for all these processes together: fewer files are written at a time
    when they need more (ADR 0045). A file whose process is killed is tried once more at the end,
    alone (``progress`` gets a line). With one job, neither is done.

    With ``missing``, an output whose file is there is kept, if this run would write the same
    (ADR 0033); without it, or if anything differs, it fails.
    """
    jobs, memory, chosen = how_many(jobs, memory, found)
    found = found or Plugins.installed()
    model = chosen_model(runfile, found)
    about = {
        "mipwright": __version__,
        "code": packages_used(
            {"mipwright.models": [runfile.model], "mipwright.readers": model.readers}
        ),
        "cmip": cmip_versions(),
        "run_file": str(runfile.path),
        "model": model.name,
        "version": runfile.version,
        "years": list(runfile.years),
        "jobs": jobs,
        "memory": memory,
        "missing": missing,
    }
    history = History(runfile.output_root, about, runfile.select, progress)
    if chosen:
        progress(chosen)
    since: dict[str, float] = {}
    done = 0

    def begin(branded: str, started: float | None = None) -> None:
        since[branded] = time.monotonic() if started is None else started
        history.add(branded, "running")
        progress(branded)

    def end(outcome: Outcome) -> None:
        nonlocal done
        seconds = time.monotonic() - since[outcome.branded]
        done += 1
        _tell(history, outcome)
        finished(OutputDone(outcome, seconds, done, len(runfile.select)))

    try:
        if jobs > 1:
            progress(f"preparing {len(runfile.select)} output{'s' * (len(runfile.select) > 1)}")
            return _side_by_side(runfile, jobs, memory, missing, begin, end, progress)
        outcomes = []
        for branded in runfile.select:
            begin(branded)
            outcomes.append(_caught(runfile, model, found, branded, missing))
            end(outcomes[-1])
        return outcomes
    finally:
        history.end()


def _caught(
    runfile: RunFile, model: ModelDescription, found: Plugins, branded: str, missing: bool
) -> Outcome:
    """One output, its failure too: a damaged file or a plugin's bug stops one output, not all."""
    there: list[OutputFile] = []
    try:
        return _one(runfile, model, found, branded, missing, there)
    except Exception as err:
        return Outcome(branded, tuple(there), error=reported(err))


def _tell(history: History, outcome: Outcome) -> None:
    said: dict[str, Any] = {"files": [str(f.path) for f in outcome.files]}
    if effort := {f.path.name: asdict(f.effort) for f in outcome.files if f.effort}:
        said["effort"] = effort
    if outcome.error is not None:
        history.add(outcome.branded, "failed", error=str(outcome.error), **said)
    else:
        history.add(outcome.branded, "kept" if outcome.kept else "written", **said)


@dataclass(frozen=True)
class Planned:
    """What the preparing of an output says to the process that hands out the work: every file in
    the order of time, with the work it takes and the memory its process will need, and those that
    can stay."""

    work: Mapping[Path, int]
    memory: Mapping[Path, int]
    kept: Mapping[Path, OutputFile]
    warnings: tuple[str, ...]
    units: str


def _side_by_side(
    runfile: RunFile,
    jobs: int,
    memory: int | None,
    missing: bool,
    begin: Callable[..., None],
    end: Callable[[Outcome], None],
    progress: Callable[[str], None],
) -> list[Outcome]:
    """The outcomes in the order of ``select``. Every output is prepared before the first file is
    written, so what can't work is said early, and the files with the most work go first, whichever
    output they are of (ADR 0044). An output has begun when its first file is started."""
    done: dict[str, Outcome] = {}
    plans: dict[str, Planned] = {}
    started: dict[str, float] = {}
    written: dict[str, dict[Path, OutputFile]] = {}
    failed: dict[str, dict[Path, MipwrightError]] = {}
    left: dict[str, int] = {}
    begun: set[str] = set()

    def prepare(branded: str) -> Callable[[], Planned | Outcome]:
        started.setdefault(branded, time.monotonic())
        return partial(_plan_alone, runfile, branded, missing)

    def prepared(branded: str, plan: Planned | Outcome) -> None:
        if isinstance(plan, Planned):
            plans[branded] = plan
            if len(plan.kept) < len(plan.work):
                return
            plan = Outcome(branded, tuple(plan.kept.values()), None, plan.warnings, plan.units)
        done[branded] = plan
        begin(branded, started[branded])
        end(plan)

    def not_prepared(branded: str, again: bool) -> None:
        if again:
            progress(tried_again(branded))
        else:
            prepared(branded, Outcome(branded, error=killed_twice()))

    def write_file(task: tuple[str, Path]) -> Callable[[], OutputFile | MipwrightError] | None:
        branded, target = task
        if failed[branded]:  # --missing goes on from what is there
            finish_file(branded)
            return None
        if branded not in begun:
            begun.add(branded)
            begin(branded)
        return partial(_file_alone, runfile, branded, missing, target)

    def file_done(task: tuple[str, Path], one: OutputFile | MipwrightError) -> None:
        branded, target = task
        if isinstance(one, OutputFile):
            written[branded][target] = one
        else:
            failed[branded][target] = one
        finish_file(branded)

    def file_died(task: tuple[str, Path], again: bool) -> None:
        if again:
            progress(tried_again(task[1].name))
        else:
            file_done(task, killed_twice(TMP_LEFT))

    def finish_file(branded: str) -> None:
        left[branded] -= 1
        if not left[branded]:
            done[branded] = _together(branded, plans[branded], written[branded], failed[branded])
            end(done[branded])

    with Lanes(jobs, new_worker, memory) as lanes:
        lanes.each(runfile.select, prepare, prepared, not_prepared, lambda _: PROCESS_MEMORY)
        work = {
            (branded, target): plans[branded].work[target]
            for branded in runfile.select
            if branded not in done
            for target in plans[branded].work
            if target not in plans[branded].kept
        }
        for branded, _target in work:
            written.setdefault(branded, {})
            failed.setdefault(branded, {})
            left[branded] = left.get(branded, 0) + 1
        lanes.each(
            most_first(work),
            write_file,
            file_done,
            file_died,
            lambda task: plans[task[0]].memory[task[1]],
            last=True,
        )
    return [done[branded] for branded in runfile.select]


def _together(
    branded: str,
    plan: Planned,
    written: Mapping[Path, OutputFile],
    failed: Mapping[Path, MipwrightError],
) -> Outcome:
    """The outcome of an output whose files were written side by side: the files in the order of
    time, and every error, since several may have been under way when the first one failed."""
    there = {**plan.kept, **written}
    files = tuple(there[target] for target in plan.work if target in there)
    errors = [(target, failed[target]) for target in plan.work if target in failed]
    if not errors:
        return Outcome(branded, files, None, plan.warnings, plan.units)
    error = errors[0][1]
    if len(errors) > 1:
        problems = (f"{t.name}: {line}" for t, e in errors for line in (e.message, *e.problems))
        error = MipwrightError(error.layer, f"{len(errors)} files failed", tuple(problems))
    return Outcome(branded, files, error)


def _plan_alone(runfile: RunFile, branded: str, missing: bool) -> Planned | Outcome:
    """Prepare one output in a worker process: what there is to write, or why it can't be."""
    try:
        found = Plugins.installed()
        ready = _prepare(runfile, chosen_model(runfile, found), found, branded, missing)
        work = {target: ready.read[target] + ready.size(target) for target in ready.pieces}
        memory = {
            target: PROCESS_MEMORY + CHUNKS_IN_MEMORY * ready.chunk(target) for target in work
        }
        return Planned(work, memory, ready.kept, ready.warnings, ready.units)
    except Exception as err:
        return Outcome(branded, error=reported(err))


def _file_alone(
    runfile: RunFile, branded: str, missing: bool, target: Path
) -> OutputFile | MipwrightError:
    """Write one file of an output in a worker process. The output is prepared again: what is open
    can't be handed from one process to another."""
    forget_peak()
    try:
        found = Plugins.installed()
        model = chosen_model(runfile, found)
        ready = _prepare(runfile, model, found, branded, missing, only=target)
        return _write_one(runfile, found, ready, target)
    except Exception as err:
        return reported(err)


@dataclass(frozen=True)
class Prepared:
    """An output that is ready to be written: its files with their part of the time, those that can
    stay (``kept``), and the record they share. ``steps``: the time steps per chunk, the same in all
    files, None without a time axis. ``read``: the bytes of the inputs each file needs,
    as its share of the output."""

    spec: VariableSpec
    grid: GridIdentity
    pieces: Mapping[Path, xr.Dataset]
    kept: Mapping[Path, OutputFile]
    steps: int | None
    record: Mapping[str, Any]
    read: Mapping[Path, int]
    warnings: tuple[str, ...]
    units: str

    def size(self, target: Path) -> int:
        """The bytes of one file's variable, not compressed."""
        return self.pieces[target][self.spec.out_name].nbytes

    def chunk(self, target: Path) -> int:
        """The bytes of one chunk of it, which is what is in memory at a time."""
        var = self.pieces[target][self.spec.out_name]
        return math.prod(chunks(var.shape, var.dtype.itemsize, self.steps)) * var.dtype.itemsize


def _one(
    runfile: RunFile,
    model: ModelDescription,
    found: Plugins,
    branded: str,
    missing: bool,
    there: list[OutputFile],
) -> Outcome:
    """Prepare the output, then write its files one after the other. ``there`` gets each file
    that is in place with its record, so the caller knows them when a later one fails."""
    forget_peak()
    ready = _prepare(runfile, model, found, branded, missing)
    for target in ready.pieces:
        # ``started`` and ``input_files`` stay the output's: its inputs were opened then
        there.append(ready.kept.get(target) or _write_one(runfile, found, ready, target))
    return Outcome(branded, tuple(there), warnings=ready.warnings, units=ready.units)


def _prepare(
    runfile: RunFile,
    model: ModelDescription,
    found: Plugins,
    branded: str,
    missing: bool,
    only: Path | None = None,
) -> Prepared:
    """Every stage of an output before the writing. Raises unless every file can be written: free
    names, and files to keep that can stay. With ``only``, one file of an output that was prepared
    before: just its name is looked at, since the others may be there by now."""
    started = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    need = needs(runfile.recipes, model, found, branded)
    spec = compile_spec(found, need)
    by_variable = find_files(runfile, found, need)
    planned = planned_record(runfile, model, found, need, by_variable)  # before a file is opened
    read = [
        check_years(runfile, part, read_inputs(model, found, part, by_variable))
        for part in need.taken
    ]
    taken = take_time(found, need, read, spec)
    timing = taken.timing
    units, convert, assumed = check_units(found, need, taken.inputs, spec)
    terms = level_terms(runfile, model, found, need, by_variable, spec)
    finished = finish_output(runfile, found, taken.need, taken.data, spec, timing, terms)
    methods = {k: m for t in terms.values() for k, m in t.timing.methods.items()} | timing.methods
    warned = (*timing.warnings, *(w for t in terms.values() for w in t.timing.warnings))
    read_as = {str(n): v for t in terms.values() for n, v in t.data.variables.items()}
    read_as |= {str(n): v for data in read for n, v in data.variables.items()}
    datasets = (*read, *(t.data for t in terms.values()))
    derived = [d for ds in datasets for d in derived_in(ds).values()]
    said_of: dict[str, Any] = {n: a for d in derived for n, a in d.inputs.items()}
    said_of |= {n: v.attrs for n, v in read_as.items()}  # a mask is read, its variable not kept
    starts = (start_assumption(runfile, p, d) for p, d in zip(need.taken, read, strict=True))
    assumed_start = next(filter(None, starts), "")
    no_before = no_step_before(runfile, found, need, read[0])
    assumed_time = [a for n, m in methods.items() if (a := timemethod.assumption(n, m))]
    record = {
        **planned,
        "inputs": {
            name: {**said, **{k: str(a) for k, a in said_of.get(name, {}).items()}}
            for name, said in planned["inputs"].items()
        },
        "derived_units": to_cf(units),
        "output_units": spec.units,
        "conversion": {"scale": convert.scale, "offset": convert.offset},
        **({"assumed_scale": assumed} if assumed else {}),
        "time_method": {n: f"{m.method} ({m.source})" for n, m in methods.items()},
        **({"assumed_time_method": assumed_time} if assumed_time else {}),
        **({"assumed_start": [assumed_start]} if assumed_start else {}),
        **({"no_step_before": [no_before]} if no_before else {}),
        **({"extreme_from_means": list(timing.from_means)} if timing.from_means else {}),
        **({"averaging_order": list(warned)} if warned else {}),
        **over_time_summary(timing),
        "checks": {r.name: r.status for r in finished.results},
        "values": None,  # once it is written
        "started": started,
        "written": "",
    }
    records = records_folder(runfile)
    try:
        records.mkdir(parents=True, exist_ok=True)
    except OSError as err:
        raise MipwrightError("edge", f"can't make the records folder: {err}") from err
    grid_said = grid_identity(need.file_grid, spec)
    pieces = output_files(runfile, spec, grid_said, finished.dataset)
    if len(pieces) > 1:
        record["output_files"] = [target.name for target in pieces]
    if only is not None and only not in pieces:
        raise MipwrightError(
            "model", f"{branded}: the inputs changed during the run, {only.name} is no longer due"
        )
    kept = {}
    for target in pieces if only is None else [only]:
        if missing and only is None and target.exists():
            old = keep(
                target,
                records / f"{target.stem}.json",
                record,
                partial(changed_attributes, target, spec, runfile.identity, grid_said),
                partial(
                    find_files,
                    runfile,
                    found,
                    need,
                    years_covered(target, spec.frequency, at_year_end=spec.at_year_end),
                ),
            )
            kept[target] = OutputFile(
                target, kept=True, summary=Summary.from_record(old.get("values"))
            )
        else:
            require_free(target)
    json.dumps(record)  # an output must not be there without its record: fail before writing it
    names = {v.name for p in (need, *need.terms.values()) for v in p.variables}
    size_read = sum(read_as[n].nbytes for n in names) + sum(d.nbytes for d in derived)
    sizes = {target: piece[spec.out_name].nbytes for target, piece in pieces.items()}
    whole = sum(sizes.values()) or 1
    return Prepared(
        spec=spec,
        grid=grid_said,
        pieces=pieces,
        kept=kept,
        steps=steps_per_chunk(list(pieces.values()), spec.out_name),
        record=record,
        read={target: size_read * size // whole for target, size in sizes.items()},
        warnings=(*warned, *([no_before] if no_before else [])),
        units=spec.units + (f", positive {spec.positive}" if spec.positive else ""),
    )


def _write_one(runfile: RunFile, found: Plugins, ready: Prepared, target: Path) -> OutputFile:
    """Write one file and its record: both are there afterwards, or neither."""
    since = time.monotonic()
    spec, piece, record = ready.spec, ready.pieces[target], dict(ready.record)
    records = records_folder(runfile)
    watch = Watch(piece, spec.out_name)
    tracking_id = new_tracking_id()
    written = write(
        piece,
        spec,
        runfile.identity,
        ready.grid,
        found.kinds,
        root=runfile.output_root,
        version=runfile.version,
        tracking_id=tracking_id,
        steps=ready.steps,
        watch=watch,
        refuse=watch.problems,
    )
    record["output"] = str(written)
    record["tracking_id"] = tracking_id
    summary = watch.summary()
    record["values"] = summary.as_dict() if summary else None
    record["written"] = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    try:
        _write_record(records / f"{written.stem}.json", record)
    except BaseException as err:  # an interrupt too: no output without its record
        written.unlink(missing_ok=True)
        if isinstance(err, OSError):
            raise MipwrightError(
                "edge", f"can't write the run record, so {written.name} was removed again: {err}"
            ) from err
        raise
    effort = Effort(
        ready.read[target], ready.size(target), round(time.monotonic() - since, 1), peak_memory()
    )
    return OutputFile(written, summary=summary, effort=effort)


def _write_record(file: Path, record: Mapping[str, Any]) -> None:
    """Write ``record`` in one step: a write that fails leaves an older record as it was."""
    temporary = file.with_name(f".{file.name}.{uuid.uuid4().hex}.tmp")
    try:
        temporary.write_text(json.dumps(record, indent=2) + "\n")
        os.replace(temporary, file)
    finally:
        temporary.unlink(missing_ok=True)


def report(outcomes: Sequence[Outcome]) -> str:
    """One line per output (``kept``: it was there already), then a table of the values, each
    output's warnings and each failure in full."""
    lines = [
        f"{_verdict(o)} {o.branded}"
        + (f" -> {_where(o.files)}" if o.files and o.error is None else "")
        for o in outcomes
    ]
    lines += _values_table(outcomes)
    for o in outcomes:
        if warnings := (*o.warnings, *_unmasked(o), *_odd_steps(o)):
            lines += ["", f"{o.branded}:", *(f"warning: {w}" for w in warnings)]
        if o.error is not None:
            lines += ["", f"{o.branded}:", str(o.error)]
            if o.files:
                n = len(o.files)
                there = "1 of its files is" if n == 1 else f"{n} of its files are"
                lines.append(f"{there} there; run --missing writes the rest")
    return "\n".join(lines)


def _unmasked(o: Outcome) -> list[str]:
    """The output is for a part of the globe, and there are values everywhere (ADR 0059)."""
    parts = sorted({f.summary.unmasked for f in o.files if f.summary and f.summary.unmasked})
    return [
        f"CMIP wants values only where there is {part.replace('_', ' ')}, but every cell of the "
        "globe has one. If the model writes 0 elsewhere, set those cells to missing"
        for part in parts
    ]


def _odd_steps(o: Outcome) -> list[str]:
    """Time steps without a value, or with infinite ones (ADR 0069)."""
    seen = [f.summary for f in o.files if f.summary]
    empty = _said_of_steps([s.empty for s in seen if s.empty], len(o.files), "no value")
    infinite = _said_of_steps(
        [s.infinite for s in seen if s.infinite], len(o.files), "infinite values"
    )
    return [
        *(
            f"{said}. That can be right, such as for sea ice in a month without any; else look "
            "at the model's output"
            for said in empty
        ),
        *(f"{said}. Look at the model's output and the recipe" for said in infinite),
    ]


def _said_of_steps(found: Sequence[Steps], files: int, what: str) -> list[str]:
    """One line for all files of an output, or none.

    >>> _said_of_steps([Steps(2, 12, "1990-03-16 12:00")], 1, "no value")
    ['2 of 12 time steps have no value, the first is 1990-03-16 12:00']
    >>> _said_of_steps([Steps(1, 12, "1990-03-16 12:00")], 5, "infinite values")
    ['1 time step in 1 of 5 files has infinite values, the first is 1990-03-16 12:00']
    >>> _said_of_steps([Steps(1, 1)], 1, "infinite values")
    ['the field has infinite values']
    """
    if not found:
        return []
    first = found[0].first
    if first is None:
        return [f"the field has {what}"]
    count = sum(steps.count for steps in found)
    if files == 1:
        steps = f"{count} of {found[0].of} time steps"
    else:
        steps = f"{count} time step{'s' if count > 1 else ''} in {len(found)} of {files} files"
    return [f"{steps} {'have' if count > 1 else 'has'} {what}, the first is {first}"]


def _verdict(o: Outcome) -> str:
    return "FAIL" if o.error is not None else "kept" if o.kept else "ok  "


def _where(files: Sequence[OutputFile]) -> str:
    if len(files) == 1:
        return str(files[0].path)
    kept = sum(f.kept for f in files)
    return (
        f"{len(files)} files{f' ({kept} kept)' if 0 < kept < len(files) else ''}, "
        f"{files[0].path} to {files[-1].path.name}"
    )


def _values_table(outcomes: Sequence[Outcome]) -> list[str]:
    """What nobody but a person can check: is the sign right, and the size (ADR 0035)?"""
    rows = [
        (o.branded if o.path and not o.error else f"{o.branded} {time}", f.summary, o.units)
        for o in outcomes
        for f in o.files
        if f.summary is not None
        for time in [f.path.stem.rpartition("_")[2]]
    ]
    if not rows:
        return []
    width = max(len(name) for name, _, _ in rows)
    lines = ["", f"{'':{width}}  {'mean':>10}  {'minimum':>10}  {'maximum':>10}"]
    for name, s, units in rows:
        numbers = "  ".join(f"{v:>10.4g}" for v in (s.mean, s.minimum, s.maximum))
        note = "" if "area" in s.weights else " (mean not weighted by area)"
        lines.append(f"{name:{width}}  {numbers}  {units}{note}")
    return lines
