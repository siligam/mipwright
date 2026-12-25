"""Running a run file: each selected output from model files to a checked CMIP7 file.

A run file (YAML) says what changes with every run::

    model: awiesm3-lr                # a registered model description
    recipes: recipes.yaml            # branded name -> recipe; relative to this file
    identity: {activity_id: CMIP, ...}
    input: {directory: outdata/oifs, years: [1850, 1851]}   # months: [1, 3] optional, see below
    output: {root: cmorized, version: v20261220}   # version: optional, default today
    select: [atmos.tas.tavg-h2m-hxy-u.mon.glb]     # optional, default every recipe
    cmip: {tables: DR-1.2.2.6-v1.0.1, vocabulary: 2.5.11}   # optional, default the tested ones

For each output: recipe parsed against the model's variables, spec compiled with the horizontal
kind of the grid's layout, files found, read by the model's reader, checked to cover the run's years
and cut to them, time steps and time methods checked, units checked against the spec before
computing, recipe evaluated, finished, written and checked again. A failing
output doesn't stop the others; every failure is reported at the end. Each written file gets a
run record (JSON) under ``<root>/records/<version>/``: inputs, recipe, units, checks, and the
versions of the CMIP tables and vocabulary it was written by.

``input.months`` (default ``[1, 12]``): for a short test run, the input holds the run's first
year from month ``first`` and its last year up to month ``last``. The data must cover that span,
and the years stage cuts it to that span: a file holding more is read, but only the run's time
steps are written.

``input.grids`` (``{core3: /path/to/mesh}``) says where the files of a grid are on this machine, for
a grid built from files of its own; it comes before a ``path`` in the model description (ADR 0027).

``cmip.tables`` and ``cmip.vocabulary`` name the versions of the CMOR tables and the CMIP7
vocabulary, used exactly (ADR 0024); they must be installed (``mipwright versions``). A process
uses one version of each, so run files naming different ones need a process each.
"""

import json
import math
import os
import re
import time
import uuid
from collections.abc import Callable, Iterable, Mapping, Sequence
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict, dataclass, field, replace
from datetime import UTC, datetime
from functools import partial
from multiprocessing import get_context
from pathlib import Path
from typing import Any, Literal

import numpy as np
import xarray as xr
import yaml

from mipwright import __version__, canonical, fingerprint, plugins, timemethod
from mipwright.canonical import Clock, clock, days_from
from mipwright.errors import MipwrightError, reported
from mipwright.finish import Finished, finish
from mipwright.history import History, duration
from mipwright.kinds import AxisKind, as_seconds
from mipwright.kinds.time import STEP_DAYS, step_days
from mipwright.model import (
    IN_FILE,
    Geometry,
    Grid,
    GridProvider,
    ModelDescription,
    ModelVariable,
    Reader,
    file_finder,
)
from mipwright.recipe import Operation, Recipe, non_linear_uses, parse
from mipwright.recipe.evaluate import derive_units, evaluate, time_periods
from mipwright.recipe.timemean import Periods
from mipwright.resources import cores, forget_peak, free_memory, peak_memory
from mipwright.schedule import Lanes, most_first
from mipwright.spec import VariableSpec, tables, vocab
from mipwright.spec.compile import compile_variable
from mipwright.summary import Summary, Watch
from mipwright.units import Conversion, Unit, conversion, scale_assumption, to_cf
from mipwright.write import (
    GridIdentity,
    Identity,
    changed_attributes,
    chunks,
    new_tracking_id,
    path,
    require_free,
    split,
    time_range,
    write,
    years_in_name,
)


@dataclass(frozen=True)
class RunFile:
    """A parsed run file; paths are absolute."""

    path: Path
    model: str
    recipes: Mapping[str, str]
    identity: Identity
    input_directory: Path
    years: tuple[int, int]
    output_root: Path
    version: str
    select: tuple[str, ...]
    months: tuple[int, int] = (1, 12)
    grid_paths: Mapping[str, Path] = field(default_factory=dict)

    @classmethod
    def load(cls, path: Path, today: datetime | None = None) -> RunFile:
        """Read and check a run file; every problem at once. Fixes the tables and the
        vocabulary this process uses to the ones the file names."""
        path = Path(path).resolve()
        here = path.parent
        try:
            data = yaml.safe_load(path.read_text(encoding="utf-8"))
        except (OSError, yaml.YAMLError) as err:
            raise MipwrightError("edge", f"{path}: {err}") from err
        if not isinstance(data, Mapping):
            raise MipwrightError("edge", f"{path}: expected a mapping at the top")
        known = ("model", "recipes", "identity", "input", "output", "select", "cmip")
        problems = [
            f"{k}: unknown key (known: {', '.join(known)})"
            for k in sorted(data, key=str)
            if k not in known
        ]
        problems += [f"{k}: missing" for k in known[:5] if k not in data]
        recipes: dict[str, str] = {}
        if "recipes" in data:
            file = here / str(data["recipes"])
            try:
                loaded = yaml.safe_load(file.read_text(encoding="utf-8"))
            except (OSError, yaml.YAMLError, ValueError) as err:
                problems.append(f"recipes: {file}: {err}")
            else:
                if not isinstance(loaded, Mapping) or not loaded:
                    problems.append(f"recipes: {file}: expected branded names with their recipes")
                else:
                    empty = [k for k, v in loaded.items() if v is None]
                    problems += [f"recipes: {file}: {k}: no recipe after the name" for k in empty]
                    recipes = {str(k): str(v) for k, v in loaded.items()}
        inp = _section(data, "input", ("directory", "years", "months", "grids"), problems)
        out = _section(data, "output", ("root", "version"), problems)
        years = inp.get("years")
        if not (
            isinstance(years, list)
            and len(years) == 2
            and all(_whole(y) for y in years)
            and years[0] <= years[1]
        ):
            problems.append(f"input.years: {years!r}, expected [first, last]")
        months = inp.get("months", [1, 12])
        if not (
            isinstance(months, list)
            and len(months) == 2
            and all(_whole(m) and 1 <= m <= 12 for m in months)
            and not (isinstance(years, list) and years[:1] == years[1:] and months[0] > months[1])
        ):
            problems.append(f"input.months: {months!r}, expected [first, last] in 1-12")
        grids = inp.get("grids", {})
        if not isinstance(grids, Mapping) or not all(
            isinstance(k, str) and isinstance(v, str) and v for k, v in grids.items()
        ):
            problems.append(f"input.grids: {grids!r}, expected a mapping of grid names to paths")
            grids = {}
        for section, key, value in (("input", "directory", inp), ("output", "root", out)):
            if key not in value:
                problems.append(f"{section}.{key}: missing")
            elif not isinstance(value[key], str) or not value[key].strip():
                problems.append(f"{section}.{key}: {value[key]!r}, expected a path")
        version = out.get("version")
        if version is not None and not _is_version(str(version)):
            problems.append(f"output.version: {version!r}, expected v and a date, like v20261222")
        select = tuple(sorted(recipes))
        if "select" in data:  # an empty list is a mistake, not every output
            chosen = data["select"]
            if not isinstance(chosen, list) or not chosen:
                problems.append(
                    f"select: {chosen!r}, expected a list of branded names; leave select out for "
                    "every recipe"
                )
            else:
                select = tuple(dict.fromkeys(map(str, chosen)))
                problems += [f"select: {s!r} is listed twice" for s in _repeated(chosen)]
        problems += [f"select: no recipe for {s!r}" for s in select if recipes and s not in recipes]
        identity = None
        unusable = _use_cmip(data.get("cmip"))
        problems += unusable
        if not isinstance(data.get("identity"), Mapping | None):
            problems.append(f"identity: {data['identity']!r}, expected a mapping")
        elif not unusable:  # the identity is checked against the vocabulary
            try:
                identity = Identity.from_mapping(data.get("identity") or {})
            except MipwrightError as err:
                problems += err.problems or (err.message,)
        if problems or identity is None or not isinstance(years, list):
            raise MipwrightError("edge", f"{path}: problems in the run file", tuple(problems))
        today = today or datetime.now(UTC)
        return cls(
            path=path,
            model=str(data["model"]),
            recipes=recipes,
            identity=identity,
            input_directory=here / str(inp["directory"]),
            years=(years[0], years[1]),
            output_root=here / str(out["root"]),
            version=str(version or today.strftime("v%Y%m%d")),
            select=select,
            months=(months[0], months[1]),
            grid_paths={name: here / where for name, where in sorted(grids.items())},
        )


def _section(
    data: Mapping[str, Any], name: str, known: Sequence[str], problems: list[str]
) -> Mapping[str, Any]:
    """A section of the run file; not a mapping, or keys it doesn't have, are problems."""
    section = data.get(name)
    if section is None:
        return {}
    if not isinstance(section, Mapping):
        problems.append(f"{name}: {section!r}, expected a mapping ({', '.join(known)})")
        return {}
    problems += [
        f"{name}.{k}: unknown key (known: {', '.join(known)})"
        for k in sorted(section, key=str)
        if k not in known
    ]
    return section


def _whole(value: Any) -> bool:
    """Whether a run file's value is a whole number; YAML's true is one for Python."""
    return isinstance(value, int) and not isinstance(value, bool)


def _is_version(text: str) -> bool:
    """Whether ``text`` is v and a date.

    >>> _is_version("v20261222"), _is_version("v20261322"), _is_version("20261222")
    (True, False, False)
    """
    if not re.fullmatch(r"v\d{8}", text):
        return False
    try:
        datetime.strptime(text, "v%Y%m%d")
    except ValueError:
        return False
    return True


def _repeated(names: Sequence[Any]) -> list[str]:
    """What is in ``names`` more than once, sorted."""
    return sorted({str(n) for n in names if names.count(n) > 1})


def _use_cmip(cmip: Any) -> list[str]:
    """Use the versions a run file's ``cmip`` names, or the tested ones; the problems if that
    can't be done, and then nothing is chosen."""
    cmip = {} if cmip is None else cmip
    if not isinstance(cmip, Mapping):
        return [f"cmip: {cmip!r}, expected a mapping (tables, vocabulary)"]
    known = ("tables", "vocabulary")
    problems = [
        f"cmip.{k}: unknown key (known: {', '.join(known)})"
        for k in sorted(map(str, cmip))
        if k not in known
    ]
    chosen: list[tuple[Any, str]] = []
    for key, source, default, fixed in (
        ("tables", tables, tables.TAG, tables.FIXED_TAG),
        ("vocabulary", vocab, vocab.DB_VERSION, vocab.FIXED_VERSION),
    ):
        version = cmip.get(key, default)
        if not isinstance(version, str) or not fixed.fullmatch(version):
            problems.append(
                f"cmip.{key}: {version!r} is not a fixed version like {default}; mipwright "
                "versions update writes the newest versions' numbers into the run file"
            )
            continue
        try:
            source.find(version)
        except MipwrightError as err:
            problems.append(f"cmip.{key}: {err.message}")
        chosen.append((source, version))
    if not problems:
        for source, version in chosen:
            source.use(version)
    return problems


@dataclass(frozen=True)
class Plugins:
    """Everything a run looks up by name."""

    models: Mapping[str, object]
    readers: Mapping[str, Reader]
    grids: Mapping[str, GridProvider]
    kinds: Mapping[str, AxisKind]
    operations: Mapping[str, Operation]

    @classmethod
    def installed(cls) -> Plugins:
        """The plugins of every installed package; the problems of all groups are raised at once."""
        loaded: dict[str, dict[str, Any]] = {}
        errors: list[MipwrightError] = []
        for group in ("models", "readers", "grids", "kinds", "operations"):
            try:
                loaded[group] = plugins.load(f"mipwright.{group}")
            except MipwrightError as err:
                errors.append(err)
        if len(errors) == 1:
            raise errors[0]
        if errors:
            raise MipwrightError(
                "plugin",
                f"{len(errors)} plugin groups with problems",
                tuple(f"{e.message}: {p}" for e in errors for p in e.problems),
            )
        return cls(**loaded)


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


def model_description(found: object, name: str) -> ModelDescription:
    """A registered model is a description or a function returning one."""
    model = found() if callable(found) else found
    if not isinstance(model, ModelDescription):
        raise MipwrightError(
            "plugin", f"model {name!r} is a {type(model).__name__}, not a ModelDescription"
        )
    return model


def chosen_model(runfile: RunFile, found: Plugins) -> ModelDescription:
    """The model the run file names, with the grid paths it gives."""
    if runfile.model not in found.models:
        raise MipwrightError(
            "plugin",
            f"no model {runfile.model!r}; registered: {', '.join(sorted(found.models)) or 'none'}",
        )
    model = model_description(found.models[runfile.model], runfile.model)
    from_files = sorted(n for n, g in model.grids.items() if g.provider != IN_FILE.name)
    known = ", ".join(from_files) or "none"
    problems = tuple(
        f"input.grids.{name}: {model.name} has no grid of that name built from files of its own "
        f"(such grids: {known})"
        for name in runfile.grid_paths
        if name not in from_files
    )
    if problems:
        raise MipwrightError("edge", f"{runfile.path}: problems in the run file", problems)
    given = {n: replace(model.grids[n], path=str(p)) for n, p in runfile.grid_paths.items()}
    return replace(model, grids={**model.grids, **given})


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
        "code": _packages(
            {"mipwright.models": [runfile.model], "mipwright.readers": [model.reader]}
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


def new_worker() -> ProcessPoolExecutor:
    """One new process, using this one's tables and vocabulary. Started afresh and not forked:
    a fork would share open databases and HDF5's locks."""
    return ProcessPoolExecutor(
        1,
        mp_context=get_context("spawn"),
        initializer=_use_versions,
        initargs=(tables.version(), vocab.versions()["vocabulary"]),
    )


def _use_versions(tag: str, vocabulary: str) -> None:
    tables.use(tag)
    vocab.use(vocabulary)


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


@dataclass(frozen=True)
class Needs:
    """What one output needs from the model: its recipe, the model variables and grid fields it
    reads, and the one grid they are on. ``streams`` says, for each variable, which stream it is
    read from and why (ADR 0020)."""

    branded: str
    recipe: Recipe
    variables: tuple[ModelVariable, ...]
    fields: tuple[str, ...]
    grid: Grid
    streams: Mapping[str, str] = field(default_factory=dict)


# The stages of one output, in order. ``run`` stops an output at the first stage that raises;
# each stage raises one MipwrightError with every problem it found.


def needs(
    recipes: Mapping[str, str], model: ModelDescription, found: Plugins, branded: str
) -> Needs:
    """Stage recipe: parse the output's recipe, choose the stream each variable is read from
    (by the output's frequency, the fourth part of its branded name; ADR 0020), find its grid
    and the plugins it needs."""
    recipe = parse(recipes[branded], model.inputs(), found.operations)
    fields = tuple(n for n in recipe.inputs if model.field_grid(n))
    parts = branded.split(".")
    frequency = parts[3] if len(parts) == 5 else None
    chosen: dict[str, tuple[str, str]] = {}
    unchosen: list[str] = []
    for n in recipe.inputs:
        if n not in fields:
            try:
                chosen[n] = model.choose_stream(n, frequency)
            except MipwrightError as err:
                unchosen.append(err.message)
    if unchosen:
        raise MipwrightError("recipe", f"{branded}: no stream for an input", tuple(unchosen))
    variables = tuple(model.resolve(n, frequency) for n in chosen)
    _refuse_masks(branded, {v.name: v.mask for v in variables})
    on = {v.grid for v in variables} | {g.name for f in fields if (g := model.field_grid(f))}
    if len(on) != 1:
        raise MipwrightError(
            "model", f"{branded}: inputs on {len(on)} grids ({', '.join(sorted(on))})"
        )
    grid = model.grids[on.pop()]
    absent = []
    if variables and model.reader not in found.readers:
        absent.append(f"no reader {model.reader!r} for model {model.name!r}")
    if grid.provider not in found.grids:
        absent.append(f"no grid provider {grid.provider!r} for grid {grid.name!r}")
    if absent:
        raise MipwrightError("plugin", "; ".join(absent))
    streams = {n: f"{s} ({why})" for n, (s, why) in chosen.items()}
    return Needs(branded, recipe, variables, fields, grid, streams)


def _refuse_masks(branded: str, masks: Mapping[str, str | None]) -> None:
    """Refuse inputs that are valid only where a mask is true: nothing applies the mask yet, so
    what the model wrote outside it would be written as data."""
    masked = tuple(f"{n}: mask {m!r}" for n, m in sorted(masks.items()) if m is not None)
    if masked:
        raise MipwrightError(
            "model",
            f"{branded}: masks are not applied yet; the reader must leave out (set to missing) the "
            "values that are not valid, and the model description must name no mask",
            masked,
        )


def find_files(
    runfile: RunFile,
    model: ModelDescription,
    found: Plugins,
    need: Needs,
    years: tuple[int, int] | None = None,
) -> dict[str, list[Path]]:
    """Stage files: each model variable's files for the run's years, or for ``years`` of them;
    all must exist."""
    first, last = years or runfile.years
    reader = found.readers.get(model.reader)
    find = file_finder(reader)
    by_variable = {
        v.name: list(  # each file once: a year's files may include one of the year before
            dict.fromkeys(
                f for y in range(first, last + 1) for f in find(v, runfile.input_directory, y)
            )
        )
        for v in need.variables
    }
    missing = [f for f in _distinct(by_variable) if not f.is_file()]
    if missing:
        raise MipwrightError(
            "model",
            f"{need.branded}: {len(missing)} input file(s) missing",
            tuple(str(f) for f in missing),
        )
    return by_variable


def read_inputs(
    model: ModelDescription, found: Plugins, need: Needs, by_variable: Mapping[str, list[Path]]
) -> xr.Dataset:
    """Stage read: the reader's dataset with the grid's fields, required canonical. Where the
    model description says what a missing value means (``missing_means``), it is filled in,
    lazily, and the variable says so (``missing_means``, ``missing_note``; ADR 0016). The files'
    calendar must be the description's (``canonical.calendar_problem``)."""
    geometry = found.grids[need.grid.provider].geometry(need.grid, None)
    absent = [f for f in need.fields if f not in geometry.fields]
    if absent:
        raise MipwrightError(
            "plugin",
            f"{need.branded}: grid provider {need.grid.provider!r} gave no {', '.join(absent)}",
        )
    if need.variables:
        data = found.readers[model.reader].read(_distinct(by_variable), need.variables, geometry)
        data = _with_fields(data, geometry, need)
    else:  # a fixed field: the grid is all there is
        data = _grid_only(geometry, need.fields)
    data = canonical.require(data, f"grid {need.grid.name!r} with fields")
    _refuse_masks(need.branded, {v.name: data[v.name].attrs.get("mask") for v in need.variables})
    if problem := canonical.calendar_problem(data, model.calendar):
        raise MipwrightError("model", f"{need.branded}: {problem}")
    for v in need.variables:
        if v.missing_means is not None:
            attrs = dict(data[v.name].attrs)
            attrs |= {
                "missing_means": v.missing_means.value,
                "missing_note": v.missing_means.reason,
            }
            data[v.name] = data[v.name].fillna(v.missing_means.value).assign_attrs(attrs)
    if canonical.layout(data) != need.grid.layout:
        raise MipwrightError(
            "model",
            f"{need.branded}: grid {need.grid.name!r} is {need.grid.layout}, "
            f"the data read is {canonical.layout(data) or 'without a horizontal dimension'}",
        )
    return data


def _with_fields(data: xr.Dataset, geometry: Geometry, need: Needs) -> xr.Dataset:
    """``data`` with the grid's fields, cell by cell and level by level. xarray would line them up
    by exact coordinate value and leave a level out where the file's (float32) and the grid's
    differ in the last digit; here the sizes must be the same and the coordinates agree."""
    problems = []
    fields = {}
    for name in need.fields:
        given = geometry.fields[name]
        for dim in map(str, given.dims):
            if dim not in data.dims:
                continue
            if data.sizes[dim] != given.sizes[dim]:
                problems.append(f"{name}: {given.sizes[dim]} on {dim}, the data {data.sizes[dim]}")
            elif dim in data.coords and dim in given.coords:
                have, want = (np.asarray(x[dim].values, "float64") for x in (data, given))
                if not np.allclose(have, want, rtol=1e-6, atol=1e-6):
                    problems.append(f"{name}: its {dim} values are not the data's")
        ours = [c for c in given.coords if c in data.coords]
        fields[name] = given.drop_vars(ours)
    if problems:
        raise MipwrightError(
            "model",
            f"{need.branded}: the fields of grid {need.grid.name!r} don't fit the data",
            tuple(problems),
        )
    return data.assign(fields)


def longest_step(frequencies: Iterable[str], calendar: str | None) -> float:
    """The longest time step of any of ``frequencies``, in days.

    >>> longest_step(["mon", "day"], "standard"), longest_step(["mon"], "360_day")
    (31.0, 30.0)
    """
    return max(step_days(f, calendar)[1] for f in frequencies)


def check_years(runfile: RunFile, need: Needs, data: xr.Dataset) -> xr.Dataset:
    """Stage years: the data covers the run's span, ``input.years`` (and ``input.months``) from
    start to end, and is cut to it. With time bounds, from the first day of the span to the first
    day after it; without (snapshots), the first and the last stamp are at most one time step
    away from them, since a model may stamp at either end of a step; stamps outside the span don't
    count: one from a file read for its last snapshot, or one at the very end, which is cut. A
    file missing at either end leaves no gap in the time series, so the reader can't see it. Data
    beyond the span is no error: it is cut (``cut_to_run``). No time axis: nothing to cover."""
    if canonical.TIME not in data.dims:
        return data
    (first, last), (m1, m2) = runfile.years, runfile.months
    bounded = canonical.TIME_BOUNDS in data
    values = (data[canonical.TIME_BOUNDS] if bounded else data[canonical.TIME]).values.ravel()
    since, until = _span(runfile)
    if not bounded:
        values = [t for t in values if since <= clock(t) < until] or values
    start, end = min(values), max(values)
    if bounded:
        late, early = clock(start) > since, clock(end) < until
        far = ""
    else:
        frequencies = [v.frequency for v in need.variables if v.frequency in STEP_DAYS]
        step = longest_step(frequencies, canonical.calendar(data))
        late, early = (
            days_from(since, start) > step,
            days_from(until, end) < -step,
        )
        far = f"more than one step ({step * 24:g} h) " if step < 1 else "more than one step "
    problems = []
    if late:
        problems.append(f"starts {_day(clock(start))}, {far}after {_day(since)}")
    if early:
        problems.append(f"ends {_day(clock(end))}, {far}before {_day(until)}")
    if problems:
        span = f"{first}-{last}" + ("" if (m1, m2) == (1, 12) else f", months {m1}-{m2}")
        raise MipwrightError(
            "model",
            f"{need.branded}: the data doesn't cover the run ({span}; "
            f"{'time bounds' if bounded else 'time stamps, no bounds'}): missing files?",
            tuple(problems),
        )
    return cut_to_run(runfile, need, data)


def start_assumption(runfile: RunFile, need: Needs, data: xr.Dataset) -> str:
    """Why the run is only assumed to have its first snapshot, or ``""``: the first one read (of
    the data cut to the run) comes a whole time step or more after the start, so one at the start
    itself may be missing. A model that stamps at the end of each step writes that one into the
    file before; one that starts there never wrote it. The files read can't tell."""
    if canonical.TIME not in data.dims or canonical.TIME_BOUNDS in data:
        return ""
    since, _until = _span(runfile)
    after = days_from(since, min(data[canonical.TIME].values))
    calendar = canonical.calendar(data)
    step = min(
        step_days(v.frequency, calendar)[0] for v in need.variables if v.frequency in STEP_DAYS
    )
    if after < step - 1e-6:
        return ""
    later = f"{after * 24:g} h" if after <= 1 else f"{after:g} days"
    return (
        f"the run starts at {_day(since)} 00:00, its first snapshot is {later} later; "
        "one at the start may be in an earlier file"
    )


def cut_to_run(runfile: RunFile, need: Needs, data: xr.Dataset) -> xr.Dataset:
    """The time steps inside the run's span. With time bounds, a step whose interval lies inside
    it (so a mean stamped at the end of its interval stays); without, a step stamped in one of
    its months. A step reaching across either end is cut too."""
    if canonical.TIME not in data.dims:
        return data
    (first, last), (m1, m2) = runfile.years, runfile.months
    if canonical.TIME_BOUNDS in data:
        start, after = _span(runfile)
        bounds = data[canonical.TIME_BOUNDS].values
        keep = [start <= clock(lo) and clock(hi) <= after for lo, hi in bounds]
    else:
        keep = [(first, m1) <= clock(t)[:2] <= (last, m2) for t in data[canonical.TIME].values]
    if all(keep):
        return data
    if not any(keep):
        raise MipwrightError(
            "model", f"{need.branded}: no time step lies inside the run ({first}-{last})"
        )
    return data.isel({canonical.TIME: np.flatnonzero(keep)})


def _span(runfile: RunFile) -> tuple[Clock, Clock]:
    """The start of the run's first day and of the first day after it, as ``clock`` gives it."""
    (first, last), (m1, m2) = runfile.years, runfile.months
    after = (last + 1, 1) if m2 == 12 else (last, m2 + 1)
    return (first, m1, 1, 0, 0, 0), (*after, 1, 0, 0, 0)


def _day(t: Clock) -> str:
    """``1851-10-01``, with the hour (``T18``, ``T18:30``) unless it is midnight.

    >>> _day((1851, 10, 1, 0, 0, 0)), _day((1851, 10, 1, 18, 30, 0))
    ('1851-10-01', '1851-10-01T18:30')
    """
    date = "-".join(f"{x:02d}" for x in t[:3])
    if not any(t[3:]):
        return date
    return f"{date}T{t[3]:02d}" + (f":{t[4]:02d}" if any(t[4:]) else "")


@dataclass(frozen=True)
class Timing:
    """What the time stage found: each input's time method and, for a recipe with
    ``time_mean`` (or ``time_max``, ``time_min``), the output periods (None otherwise).
    ``warnings`` don't stop the output."""

    methods: dict[str, timemethod.Method]
    periods: Periods | None
    steps: dict[str, str] = field(default_factory=dict)
    warnings: tuple[str, ...] = ()


def check_time(found: Plugins, need: Needs, data: xr.Dataset, spec: VariableSpec) -> Timing:
    """Stage time: how each input with a time axis was sampled (the file's ``time_method``, else
    the model description's, else assumed ``mean``) fits the output's ``cell_methods``. Point
    data has no time bounds: bounds on it mean the reader read it as a mean (ADR 0015). A recipe
    with ``time_mean`` gets its periods from the time bounds here, so a gap or a partial month
    is refused before any value is computed (ADR 0017). First, each input's time steps are as
    long as its stream's frequency says (ADR 0020), and at the output's frequency, unless the
    recipe takes their mean, maximum or minimum, whichever the output is (``check_frequency``).
    Last, a warning where an operation that is not linear gets averages (``averaging_order``)."""
    steps = check_steps(need, data)
    methods = {
        v.name: timemethod.resolve(v.name, data[v.name].attrs.get(timemethod.ATTR), v.time_method)
        for v in need.variables
        if canonical.TIME in data[v.name].dims
    }
    if canonical.TIME_BOUNDS in data and any(m.method == "point" for m in methods.values()):
        raise MipwrightError(
            "model",
            f"{need.branded}: point (instantaneous) inputs with time bounds: the reader treats "
            "them as means",
            tuple(sorted(n for n, m in methods.items() if m.method == "point")),
        )
    timemethod.fits(need.branded, methods, spec.cell_methods)
    check_frequency(found, need, data, spec)
    periods = time_periods(need.recipe, data, found.operations, spec.frequency)
    return Timing(methods, periods, steps, averaging_order(found, need, data, methods))


LONGEST_SINGLE_STEP = 3600.0
"""Seconds. A mean over at most this long is taken for a single model step, which is as good as an
instantaneous value. Files don't say how long a model's step is: where it is shorter, an hourly mean
is an average of several steps, and passes without a warning (ADR 0030)."""


def averaging_order(
    found: Plugins, need: Needs, data: xr.Dataset, methods: Mapping[str, timemethod.Method]
) -> tuple[str, ...]:
    """Warnings where an operation that is not linear works on averages: the speed of the mean wind
    is not the mean speed (ADR 0030). Either the recipe averages inside the operation, or the
    model wrote the input as a mean, maximum, minimum or sum over more than a single step. Not
    refused: monthly means may be all there is."""
    longest = _longest_steps(data)
    warnings = []
    over_time = _over_time(found, need)
    for use in non_linear_uses(need.recipe, found.operations):
        op = use.operation
        last = f"average last: time_mean({op}(...))"
        if use.averaged:
            names = ", ".join(use.averaged)
            made = found.operations[over_time[0]].time_method
            warnings.append(
                f"{op}: the recipe averages {names} before {op}, which is not "
                f"linear, so the result is not the mean of {op}; {last}"
                if made == "mean"
                else f"{op}: the recipe takes the time {made} of {names} before {op}, which is not "
                f"linear, so the result is not the time {made} of {op}; take it last: "
                f"{over_time[0]}({op}(...))"
            )
        if longest is None:
            continue
        for method in sorted({m.method for m in methods.values()} - {"point"}):
            names = [n for n in use.inputs if n in methods and methods[n].method == method]
            if not names:
                continue
            instead = f"; if the model has means over an hour or less, {last}"
            warnings.append(
                f"{op}: in the files, each value of {', '.join(names)} is a time {method} over "
                f"{longest}; {op} is not linear, so the result is not the time {method} of {op}"
                + (instead if method == "mean" else "")
            )
    return tuple(warnings)


def _longest_steps(data: xr.Dataset) -> str | None:
    """How long the time steps are, by their bounds, when one is longer than a single model step
    (``LONGEST_SINGLE_STEP``); else None. Data without time bounds is instantaneous, or refused
    later."""
    if canonical.TIME_BOUNDS not in data or not data.sizes[canonical.TIME]:
        return None
    edges = as_seconds(np.asarray(data[canonical.TIME_BOUNDS].values))
    seconds = edges[:, 1] - edges[:, 0]
    low, high = float(seconds.min()), float(seconds.max())
    if high <= LONGEST_SINGLE_STEP + 0.1:
        return None
    size, unit = (86400.0, "day") if high >= 86400 else (3600.0, "hour")
    low, high = low / size, high / size
    span = f"{high:g}" if round(low, 4) == round(high, 4) else f"{low:g} to {high:g}"
    return f"{span} {unit}{'s' * (span != '1')}"


def check_steps(need: Needs, data: xr.Dataset) -> dict[str, str]:
    """Each input's time steps against its stream's declared frequency (ADR 0020): a step's
    length from the time bounds, else from the spacing of the times. A single time without
    bounds can't be measured and passes. Returns, per input, the frequency and its stream."""
    timed = [
        (v, v.frequency)
        for v in need.variables
        if v.frequency is not None and canonical.TIME in data[v.name].dims
    ]
    if not timed:
        return {}
    if canonical.TIME_BOUNDS in data:
        edges = as_seconds(np.asarray(data[canonical.TIME_BOUNDS].values))
        days = (edges[:, 1] - edges[:, 0]) / 86400.0
        measured = "time bounds"
    elif data.sizes[canonical.TIME] > 1:
        days = np.diff(as_seconds(np.asarray(data[canonical.TIME].values))) / 86400.0
        measured = "time spacing"
    else:
        return {v.name: f"{f} (stream {v.stream}; one time, not measured)" for v, f in timed}
    problems = []
    for v, frequency in timed:
        low, high = step_days(frequency, canonical.calendar(data))
        bad = days[(days < low - 1e-6) | (days > high + 1e-6)]
        if bad.size:
            allowed = f"{low:g} day" if low == high else f"{low:g}-{high:g} days"
            found = ", ".join(f"{d:g}" for d in np.unique(np.round(bad, 4))[:3])
            problems.append(
                f"{v.name}: stream {v.stream} is {frequency} ({allowed}), "
                f"{bad.size} of {days.size} steps are not ({found} days)"
            )
    if problems:
        raise MipwrightError(
            "model",
            f"{need.branded}: time steps ({measured}) don't fit the declared frequency",
            tuple(problems),
        )
    return {v.name: f"{f} (stream {v.stream}, {measured})" for v, f in timed}


def check_frequency(found: Plugins, need: Needs, data: xr.Dataset, spec: VariableSpec) -> None:
    """Each input with a time axis comes at the output's ``frequency``, or the recipe takes it there
    with the operation that makes the output's time method: ``time_mean`` for a mean, ``time_max``
    for a maximum, ``time_min`` for a minimum (ADR 0039). Finer inputs would otherwise reach the
    output step by step and fail only when finished; coarser ones can't make the output at all.
    Said here, before computing, with what to write instead. Outputs or streams without a known
    step length are left alone.

    The mean of daily maxima has the time axis, units and input method of a monthly maximum, so no
    later check would tell them apart. An output made of daily values also needs steps of one day
    (``check_daily``).
    """
    check_daily(need, data, spec)
    frequency = spec.frequency
    method = timemethod.last_method(spec.cell_methods)
    maker = {"maximum": "time_max", "minimum": "time_min", "mean": "time_mean", None: "time_mean"}
    right = maker.get(method)
    if over_time := _over_time(found, need):
        wrong = [op for op in over_time if found.operations[op].time_method != method]
        if method is not None and wrong:
            instead = (
                f"use {right}"
                if right
                else f"read a {frequency} stream of time method {method}, without {wrong[0]}"
            )
            raise MipwrightError(
                "recipe",
                f"{need.branded}: the output is a time {method} ({spec.cell_methods!r}); "
                f"{', '.join(wrong)} can't make it; {instead}",
            )
        return
    if frequency not in STEP_DAYS:
        return
    low, high = STEP_DAYS[frequency]
    finer, coarser = [], []
    for v in need.variables:
        if v.frequency not in STEP_DAYS or canonical.TIME not in data[v.name].dims:
            continue
        if v.frequency == frequency:
            continue
        if STEP_DAYS[v.frequency][1] < low:
            finer.append(f"{v.name}: stream {v.stream} is {v.frequency}")
        elif STEP_DAYS[v.frequency][0] > high:
            coarser.append(f"{v.name}: stream {v.stream} is {v.frequency}")
    if finer and right is None:
        raise MipwrightError(
            "recipe",
            f"{need.branded}: the output is {frequency}, its input comes more often, and no "
            f"operation makes a time {method} ({spec.cell_methods!r}) from it; read a "
            f"{frequency} stream of time method {method}",
            tuple(finer),
        )
    if finer:
        raise MipwrightError(
            "recipe",
            f"{need.branded}: the output is {frequency}, its input comes more often; "
            f"{'average it' if right == 'time_mean' else f'take the {method}'} in the recipe: "
            f"{right}({need.recipe.text})",
            tuple(finer),
        )
    if coarser:
        raise MipwrightError(
            "recipe",
            f"{need.branded}: the output is {frequency}, its input comes less often and can't "
            "make it; read a stream at the output's frequency or finer",
            tuple(coarser),
        )


def check_daily(need: Needs, data: xr.Dataset, spec: VariableSpec) -> None:
    """The mean of daily maxima (``time: maximum within days time: mean over days``) needs inputs
    whose steps are days. The mean of hourly maxima is lower, a monthly maximum is higher, and both
    have the right units, input method and time axis (ADR 0041)."""
    daily = timemethod.of_daily_values(spec.cell_methods)
    if daily is None or canonical.TIME_BOUNDS not in data:
        return
    edges = as_seconds(np.asarray(data[canonical.TIME_BOUNDS].values))
    days = (edges[:, 1] - edges[:, 0]) / 86400.0
    bad = days[np.abs(days - 1) > 1e-6]
    if bad.size:
        raise MipwrightError(
            "recipe",
            f"{need.branded}: the output is made of the {daily} of each day "
            f"({spec.cell_methods!r}), and the input's steps are not days, e.g. {bad[0]:.4g} days; "
            f"read a daily stream of time method {daily}",
        )


def _over_time(found: Plugins, need: Needs) -> list[str]:
    """The recipe's operations that make a new time axis (``time_mean``, ``time_max``), sorted."""
    return [op for op in need.recipe.operations if found.operations[op].resamples_time]


def over_time_summary(periods: Periods | None) -> dict[str, dict[str, Any]]:
    """The run record's (and diagnose's) account of a ``time_mean``, ``time_max`` or ``time_min``,
    under the operation's name; empty without one."""
    if periods is None:
        return {}
    first, last = clock(periods.bounds[0, 0]), clock(periods.bounds[-1, 1])
    return {
        periods.operation: {
            "to": periods.frequency,
            "periods": len(periods.steps),
            "input_steps": int(periods.weights.size),
            "from": _day(first),
            "until": _day(last),
        }
    }


def compile_spec(found: Plugins, need: Needs) -> VariableSpec:
    """Stage spec: what CMIP asks for the output, with the horizontal kind of the grid's layout
    (as the model description declares it, so no file is read)."""
    layout = need.grid.layout
    horizontal = [
        k
        for k, kind in sorted(found.kinds.items())
        if tuple(kind.canonical_dims) == canonical.LAYOUT_DIMS[layout]
    ]
    if len(horizontal) != 1:
        raise MipwrightError(
            "plugin", f"{need.branded}: {len(horizontal)} kinds for the {layout} layout"
        )
    claims = {name: kind.claims for name, kind in found.kinds.items()}
    return compile_variable(
        need.branded, horizontal=horizontal[0], kinds=claims, levels=need.grid.levels
    )


def check_units(
    found: Plugins, need: Needs, data: xr.Dataset, spec: VariableSpec
) -> tuple[Unit, Conversion, list[str]]:
    """Stage units: the recipe's units from its inputs', convertible to the spec's; no values
    computed. Also the inputs whose scale is only assumed (``units.scale_assumption``). A result
    that can't convert is the recipe's to fix (a missing ``deaccumulate``), so ``[recipe]``."""
    inputs = sorted(need.recipe.inputs)
    units = derive_units(need.recipe, {n: data[n].attrs["units"] for n in inputs}, found.operations)
    assumed = [
        note
        for n in inputs
        if (note := scale_assumption(n, data[n].attrs["units"], data[n].attrs.get("units_source")))
    ]
    convert = conversion(to_cf(units), spec.units, layer="recipe", what=spec.out_name)
    return units, convert, assumed


def finish_output(
    found: Plugins, need: Needs, data: xr.Dataset, spec: VariableSpec, timing: Timing
) -> Finished:
    """Stage finish: evaluate the recipe and finish the result; every check runs. ``timing`` is
    the time stage's result: its output periods are not worked out again."""
    result = evaluate(
        need.recipe, data, found.operations, spec.out_name, spec.frequency, timing.periods
    )
    return finish(result, spec, found.kinds)


def cmip_versions() -> dict[str, str | bool]:
    """The versions of what CMIP asks for, for the run record (ADR 0024): the tables' tag, the
    vocabulary and universe versions, and whether this mipwright was tested with them.

    >>> cmip_versions()["tables"]
    'DR-1.2.2.6-v1.0.1'
    """
    used = {"tables": tables.version(), **vocab.versions()}
    tested = {
        "tables": tables.TAG,
        "vocabulary": vocab.DB_VERSION,
        "universe": vocab.UNIVERSE_VERSION,
    }
    return {**used, "tested": used == tested}


def untested() -> str | None:
    """What to say when the versions in use aren't the ones this mipwright was tested with."""
    used = cmip_versions()
    notes = []
    if used["tables"] != tables.TAG:
        notes.append(
            f"tables {used['tables']} are not the ones this mipwright was tested with, {tables.TAG}"
        )
    if (used["vocabulary"], used["universe"]) != (vocab.DB_VERSION, vocab.UNIVERSE_VERSION):
        notes.append(
            f"vocabulary {used['vocabulary']} (universe {used['universe']}) is not the one this "
            f"mipwright was tested with, {vocab.DB_VERSION} (universe {vocab.UNIVERSE_VERSION})"
        )
    return "; ".join(notes) or None


def code_used(
    registered: str, model: ModelDescription, found: Plugins, need: Needs
) -> dict[str, dict[str, str]]:
    """For the run record: the packages whose code makes this output, each with its version, a
    hash of its source and its commit (ADR 0032). ``registered`` is the model's name in the run
    file."""
    used = {
        "mipwright.models": [registered],
        "mipwright.readers": [model.reader],
        "mipwright.grids": [need.grid.provider],
        "mipwright.kinds": found.kinds,
        "mipwright.operations": need.recipe.operations,
    }
    return _packages(used)


def _packages(used: Mapping[str, Iterable[str]]) -> dict[str, dict[str, str]]:
    """mipwright and the packages of the plugins ``used``, by group."""
    versions = {"mipwright": __version__}
    for group, names in used.items():
        versions |= plugins.packages(group, names)
    return {
        name: {"version": version, **fingerprint.of_package(name)}
        for name, version in sorted(versions.items())
    }


def model_facts(model: ModelDescription, need: Needs) -> str:
    """For the run record: a hash of what the model description says about this output's inputs.
    A change to another variable leaves it as it is. Where the grid's files are is no such fact."""
    grid = replace(need.grid, path=None)
    return fingerprint.of_text(repr((model.calendar, need.variables, need.fields, grid)))


def changed_since(old: Mapping[str, Any], new: Mapping[str, Any]) -> list[str]:
    """How the record this run would write differs from the one that is there, as far as it says
    how the file was made. The same source under another commit is no difference.

    >>> changed_since({"recipe": "-thb_t", "written": "1"}, {"recipe": "thb_t", "written": "2"})
    ["recipe: was '-thb_t', now 'thb_t'"]
    >>> changed_since({}, {"model_facts": "sha256:1"})
    ['model_facts: not in the old record']
    """
    then, now = (_how_made(json.loads(json.dumps(record))) for record in (old, new))
    problems = []
    for key in sorted(then.keys() | now.keys()):
        if key not in then:
            problems.append(f"{key}: not in the old record")
        elif key not in now:
            problems.append(f"{key}: was {then[key]!r}, now nothing")
        elif isinstance(then[key], list) and isinstance(now[key], list) and then[key] != now[key]:
            gone = [v for v in then[key] if v not in now[key]]
            new_ones = [v for v in now[key] if v not in then[key]]
            problems.append(
                f"{key}: another list, {len(gone)} no longer there and {len(new_ones)} new"
                + (f", such as {(new_ones or gone)[0]}" if gone or new_ones else "")
            )
        elif then[key] != now[key]:
            problems.append(f"{key}: was {then[key]!r}, now {now[key]!r}")
    if "input_files" in old and "input_files" in new:
        problems += _files_changed(old, new)
    return problems


def _how_made(record: Mapping[str, Any]) -> dict[str, Any]:
    """The record without what differs from run to run, its sections as ``inputs.2t.units``. The
    state of the input files is compared by ``_files_changed``."""
    flat: dict[str, Any] = {}

    def add(prefix: str, value: Any) -> None:
        if isinstance(value, dict):
            for key, inner in value.items():
                add(f"{prefix}.{key}" if prefix else key, inner)
        else:
            flat[prefix] = value

    own = ("run_file", "output", "tracking_id", "values", "started", "written", "input_files")
    add("", {k: v for k, v in record.items() if k not in own})
    return {k: v for k, v in flat.items() if not (k.startswith("code.") and k.endswith(".commit"))}


def input_state(paths: Iterable[Path]) -> dict[str, dict[str, Any]]:
    """The size and the modification time, to the second, of each file (ADR 0048); of a folder (a
    mesh), of the files in it. What isn't there is left out: whoever opens it says so."""
    state = {}
    for given in paths:
        for file in sorted(given.iterdir()) if given.is_dir() else [given]:
            if file.is_file():
                stat = file.stat()
                modified = datetime.fromtimestamp(int(stat.st_mtime), UTC)
                state[str(file)] = {
                    "size": stat.st_size,
                    "modified": modified.strftime("%Y-%m-%dT%H:%M:%SZ"),
                }
    return state


def _files_changed(then: Mapping[str, Any], now: Mapping[str, Any]) -> list[str]:
    """The input files of two records that aren't the same any more, by ``input_state``. A file
    that only one of them has counts if it is in the grid's folder: ``inputs`` lists the others.

    >>> old = {"input_files": {"a.nc": {"size": 5, "modified": "2026-12-20T10:15:00Z"}}}
    >>> new = {"input_files": {"a.nc": {"size": 5, "modified": "2026-12-01T08:00:00Z"}}}
    >>> _files_changed(old, new)
    ['a.nc: was 5 bytes of 2026-12-20T10:15:00Z, now 5 bytes of 2026-12-01T08:00:00Z']
    """
    old, new = then["input_files"], now["input_files"]
    folder = now.get("grid_path")
    same_grid = folder is not None and folder == then.get("grid_path")
    problems = []
    for file in sorted(old.keys() | new.keys()):
        if file in old and file in new:
            if old[file] != new[file]:
                was, is_now = (
                    f"{s['size']} bytes of {s['modified']}" for s in (old[file], new[file])
                )
                problems.append(f"{file}: was {was}, now {is_now}")
        elif same_grid and Path(folder) in (Path(file), Path(file).parent):
            how = "new in the grid's folder" if file in new else "no longer there"
            problems.append(f"{file}: {how}")
    return problems


def keep(
    target: Path,
    record_file: Path,
    record: Mapping[str, Any],
    changed: Callable[[], list[str]],
    own_files: Callable[[], Mapping[str, Sequence[Path]]],
    *,
    planned: bool = False,
) -> dict[str, Any]:
    """The record of ``target``, which is there, if it can stay: raises with everything that has
    changed since (ADR 0033). ``changed`` compares the file's own attributes. ``own_files`` finds
    the inputs of the target's years, for a target from a shorter run (ADR 0042). ``planned``: the
    ``record`` is ``planned_record``'s, so only what that says is compared."""
    try:
        old = json.loads(record_file.read_text(encoding="utf-8"))
        if not isinstance(old, dict) or "inputs" not in old:
            raise ValueError("not a record")
        then = _planned_part(old) if planned else old
        if later := _added_since(then, record):
            own = {str(f) for files in own_files().values() for f in files}
            if not own & later:
                record = _as_shorter_run(then, record)
        problems = changed_since(then, record)
        if "input_files" not in old:
            problems.append("input_files: not in the old record")
    except (OSError, ValueError, KeyError, TypeError) as err:
        raise MipwrightError(
            "edge",
            f"{target} is there without a record that can be read, so nobody can say how it was "
            f"made; remove it, or write a new version ({type(err).__name__}: {err})",
        ) from err
    try:
        problems += changed()
    except (OSError, ValueError) as err:
        problems.append(f"the file can't be read: {err}")
    if problems:
        raise MipwrightError(
            "edge",
            f"{target} is there, but this run would make it differently; write a new version, "
            "or remove the file",
            tuple(problems),
        )
    return old


def _added_since(then: Mapping[str, Any], now: Mapping[str, Any]) -> set[str]:
    """The input files a longer run has more than the record ``then``; empty if any input is
    another one or lost a file, since that is no longer run.

    >>> short, long = ({"inputs": {"x": {"files": f}}} for f in (["1850"], ["1850", "1851"]))
    >>> _added_since(short, long), _added_since(long, short)
    ({'1851'}, set())
    """
    old, new = (
        {n: set(dict(said).get("files", ())) for n, said in dict(record.get("inputs", {})).items()}
        for record in (then, now)
    )
    if old.keys() != new.keys() or any(not old[name] <= new[name] for name in old):
        return set()
    return {file for name in old for file in new[name] - old[name]}


def _as_shorter_run(then: Mapping[str, Any], now: Mapping[str, Any]) -> dict[str, Any]:
    """The record ``now`` with what only says how long the run is as in ``then``: the input files,
    the names of the output's files, and the span of a ``time_mean`` (``over_time_summary``)."""
    inputs = {
        name: {**said, **({"files": then["inputs"][name]["files"]} if "files" in said else {})}
        for name, said in now["inputs"].items()
    }
    same = {k: v for k, v in now.items() if k != "output_files"}
    if "output_files" in then:
        same["output_files"] = then["output_files"]
    for key, said in now.items():
        if isinstance(said, dict) and "input_steps" in said and isinstance(then.get(key), dict):
            span = ("periods", "input_steps", "from", "until")
            same[key] = {**said, **{k: v for k, v in then[key].items() if k in span}}
    return {**same, "inputs": inputs}


_PLANNED = (
    *("mipwright", "cmip", "code", "model_facts", "model", "branded", "recipe"),
    *("grid_path", "input_files"),
)
_PLANNED_INPUT = ("stream", "files", "grid", "path")


def _planned_part(record: Mapping[str, Any]) -> dict[str, Any]:
    """What ``planned_record`` says, of a whole ``record``.

    >>> _planned_part({"recipe": "x", "values": None, "inputs": {"x": {"files": [], "units": "K"}}})
    {'recipe': 'x', 'inputs': {'x': {'files': []}}}
    """
    inputs = {
        name: {k: v for k, v in dict(said).items() if k in _PLANNED_INPUT}
        for name, said in dict(record["inputs"]).items()
    }
    return {**{k: v for k, v in record.items() if k in _PLANNED}, "inputs": inputs}


def planned_record(
    runfile: RunFile,
    model: ModelDescription,
    found: Plugins,
    need: Needs,
    by_variable: Mapping[str, list[Path]],
) -> dict[str, Any]:
    """The part of an output's record that is known before a file is opened. What is left out
    follows from it and from what is in the files (ADR 0036)."""
    grid = need.grid
    return {
        "mipwright": __version__,
        "cmip": cmip_versions(),
        "code": code_used(runfile.model, model, found, need),
        "model_facts": model_facts(model, need),
        "run_file": str(runfile.path),
        "model": model.name,
        "output": "",  # once it is written
        "branded": need.branded,
        "recipe": need.recipe.text,
        "inputs": {
            **{
                v.name: {
                    "stream": need.streams[v.name],
                    "files": [str(f) for f in by_variable[v.name]],
                }
                for v in need.variables
            },
            **{f: {"grid": grid.name, "path": str(grid.path)} for f in need.fields},
        },
        **({"grid_path": str(grid.path)} if grid.path else {}),
        "input_files": input_state(files_read(need, by_variable)),
    }


def files_read(need: Needs, by_variable: Mapping[str, list[Path]]) -> list[Path]:
    """Every file an output is made from, and the folder of its grid's files."""
    return [*_distinct(by_variable), *([Path(need.grid.path)] if need.grid.path else [])]


def grid_identity(grid: Grid) -> GridIdentity:
    """What an output's file name and attributes say about its grid."""
    return GridIdentity(grid.label, grid.nominal_resolution, grid.description)


def records_folder(runfile: RunFile) -> Path:
    """By version, as the files are: another version of an output has the same file name."""
    return runfile.output_root / "records" / runfile.version


@dataclass(frozen=True)
class Prepared:
    """An output that is ready to be written: its files with their part of the time, those that can
    stay (``kept``), and the record they share. ``read``: the bytes of the inputs each file needs,
    as its share of the output."""

    spec: VariableSpec
    grid: GridIdentity
    pieces: Mapping[Path, xr.Dataset]
    kept: Mapping[Path, OutputFile]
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
        return math.prod(chunks(var.shape, var.dtype.itemsize)) * var.dtype.itemsize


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
    by_variable = find_files(runfile, model, found, need)
    planned = planned_record(runfile, model, found, need, by_variable)  # before a file is opened
    data = read_inputs(model, found, need, by_variable)
    data = check_years(runfile, need, data)
    timing = check_time(found, need, data, spec)
    methods = timing.methods
    units, convert, assumed = check_units(found, need, data, spec)
    finished = finish_output(found, need, data, spec, timing)
    assumed_start = start_assumption(runfile, need, data)
    assumed_time = [a for n, m in methods.items() if (a := timemethod.assumption(n, m))]
    record = {
        **planned,
        "inputs": {
            name: {**said, **{k: str(a) for k, a in data[name].attrs.items()}}
            for name, said in planned["inputs"].items()
        },
        "derived_units": to_cf(units),
        "output_units": spec.units,
        "conversion": {"scale": convert.scale, "offset": convert.offset},
        **({"assumed_scale": assumed} if assumed else {}),
        "time_method": {n: f"{m.method} ({m.source})" for n, m in methods.items()},
        **({"assumed_time_method": assumed_time} if assumed_time else {}),
        **({"assumed_start": [assumed_start]} if assumed_start else {}),
        **({"averaging_order": list(timing.warnings)} if timing.warnings else {}),
        **over_time_summary(timing.periods),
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
    grid_said = grid_identity(need.grid)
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
                partial(find_files, runfile, model, found, need, years_in_name(target)),
            )
            kept[target] = OutputFile(
                target, kept=True, summary=Summary.from_record(old.get("values"))
            )
        else:
            require_free(target)
    json.dumps(record)  # an output must not be there without its record: fail before writing it
    read = sum(data[v.name].nbytes for v in need.variables)
    sizes = {target: piece[spec.out_name].nbytes for target, piece in pieces.items()}
    whole = sum(sizes.values()) or 1
    return Prepared(
        spec=spec,
        grid=grid_said,
        pieces=pieces,
        kept=kept,
        record=record,
        read={target: read * size // whole for target, size in sizes.items()},
        warnings=timing.warnings,
        units=spec.units + (f", positive {spec.positive}" if spec.positive else ""),
    )


def output_files(
    runfile: RunFile, spec: VariableSpec, grid: GridIdentity, finished: xr.Dataset
) -> dict[Path, xr.Dataset]:
    """The files the ``finished`` output is written to, each with its part of the time."""
    return {
        runfile.output_root
        / path(
            spec,
            runfile.identity,
            grid,
            time_range=time_range(piece, spec.frequency),
            version=runfile.version,
        ): piece
        for piece in split(finished, spec.out_name, spec.frequency)
    }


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
        watch=watch,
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


def _distinct(by_variable: Mapping[str, list[Path]]) -> list[Path]:
    """Every file once, in order: one file may hold several variables (ICON) and is read once."""
    return list(dict.fromkeys(f for files in by_variable.values() for f in files))


def _grid_only(geometry: Geometry, fields: Sequence[str]) -> xr.Dataset:
    """The grid's ``fields`` with the coordinates they need (bounds and corners included), and
    ``level_bounds`` as a variable, the way readers give it."""
    used = {d for f in fields for d in geometry.fields[f].dims} | {
        canonical.BOUND,
        canonical.VERTEX,
    }
    coords = geometry.coords.drop_vars(
        [n for n, v in geometry.coords.variables.items() if not set(v.dims) <= used]
    )
    coords = coords.drop_dims([d for d in coords.dims if d not in used])
    if canonical.LEVEL_BOUNDS in coords.coords:
        coords = coords.reset_coords(canonical.LEVEL_BOUNDS)
    return coords.assign({f: geometry.fields[f].variable for f in fields})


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
        if o.warnings:
            lines += ["", f"{o.branded}:", *(f"warning: {w}" for w in o.warnings)]
        if o.error is not None:
            lines += ["", f"{o.branded}:", str(o.error)]
            if o.files:
                n = len(o.files)
                there = "1 of its files is" if n == 1 else f"{n} of its files are"
                lines.append(f"{there} there; run --missing writes the rest")
    return "\n".join(lines)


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
