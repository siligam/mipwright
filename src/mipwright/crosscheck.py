"""Whether the files of related outputs fit together (ADR 0047).

The monthly mean of a variable has to be the mean of its daily values, and the daily maximum can't
be below the daily mean. Any folder with CMIP7 files will do, whoever wrote them: which outputs are
related, and how, comes from their file names alone.

Values are read a few time steps at a time, so a long run needs no more memory than a short one.
"""

import re
from bisect import bisect_left
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict, dataclass, replace
from functools import partial
from math import isfinite, prod
from multiprocessing import get_context
from pathlib import Path
from typing import Any, Literal, get_args

import netCDF4
import numpy as np
import xarray as xr

from mipwright.compare import named_place, names_along
from mipwright.errors import MipwrightError, reported
from mipwright.schedule import Lanes, most_first
from mipwright.workers import PROCESS_MEMORY, how_many, killed_twice, tried_again

Rule = Literal["mean", "maximum", "minimum", "snapshot", "region", "not below", "not above"]
State = Literal["ok", "differs", "failed", "not compared"]
STATES: tuple[State, ...] = get_args(State)

LIMIT = 1e-5
"""The largest difference that counts as rounding, relative to the largest value of the two outputs:
enough for files stored with about five digits (ADR 0047)."""

FREQUENCIES = ("1hr", "3hr", "6hr", "day", "mon", "yr", "dec")
"""The frequencies that a coarser one can be made from, the finest first."""

_SAYS: dict[Rule, str] = {
    "mean": "the mean of",
    "maximum": "the maximum of",
    "minimum": "the minimum of",
    "snapshot": "the same snapshots as",
    "region": "a piece of",
    "not below": "not below",
    "not above": "not above",
}
_OVER_TIME: dict[str, Rule] = {
    "tavg": "mean",
    "tmaxavg": "mean",
    "tminavg": "mean",
    "tmax": "maximum",
    "tmin": "minimum",
    "tpt": "snapshot",
}
_FROM_DAILY = {"tmaxavg": "tmax", "tminavg": "tmin"}
_BESIDE_THE_MEAN: dict[str, Rule] = {
    "tmax": "not below",
    "tmaxavg": "not below",
    "tmin": "not above",
    "tminavg": "not above",
}

_BRANDING = re.compile(r"[a-z]+(-[a-zA-Z0-9]+){3}")
_RANGE = re.compile(r"\d+-\d+")
_VERSION = re.compile(r"v\d{8}")
_CALENDARS = {
    "standard": "proleptic_gregorian",
    "gregorian": "proleptic_gregorian",  # the same from 1582 on
    "365_day": "noleap",
    "366_day": "all_leap",
}
_READ_AT_LEAST = 4 * 2**20
_READ_AT_MOST = 512 * 2**20


@dataclass(frozen=True, order=True)
class Output:
    """An output as its file name gives it, which has no realm. ``run`` is the source, experiment
    and variant.

    >>> name = "tas_tavg-h2m-hxy-u_mon_glb_g271_AWI-ESM3_historical_r1i1p1f1_199001-199012.nc"
    >>> output = Output.from_name(name)
    >>> str(output), output.time, output.run
    ('tas_tavg-h2m-hxy-u_mon_glb_g271', 'tavg', 'AWI-ESM3_historical_r1i1p1f1')
    >>> Output.from_name("tas_Amon_AWI-ESM_historical_r1i1p1f1_gn_199001-199012.nc") is None
    True
    """

    variable: str
    branding: str
    frequency: str
    region: str
    grid: str
    run: str

    @classmethod
    def from_name(cls, name: str) -> Output | None:
        parts = name.removesuffix(".nc").split("_")
        if len(parts) == 9 and _RANGE.fullmatch(parts[8]):
            del parts[8]
        if len(parts) != 8 or not _BRANDING.fullmatch(parts[1]):
            return None
        return cls(*parts[:5], "_".join(parts[5:]))

    def __str__(self) -> str:
        return "_".join((self.variable, self.branding, self.frequency, self.region, self.grid))

    @property
    def time(self) -> str:
        """The first part of the branding: how it was sampled in time."""
        return self.branding.split("-")[0]

    def sampled(self, time: str) -> Output:
        """The same with another first part of the branding."""
        return replace(self, branding="-".join((time, *self.branding.split("-")[1:])))


@dataclass(frozen=True)
class Related:
    """What ``output`` has to be, seen from ``source``: its mean, a piece of it, ..."""

    rule: Rule
    source: Output
    output: Output


def related(outputs: Iterable[Output]) -> list[Related]:
    """Every pair of ``outputs`` where one has to fit the other. Over time, an output is compared
    with the next finer one there is.

    >>> run = "M_historical_r1i1p1f1"
    >>> day = Output("tas", "tavg-h2m-hxy-u", "day", "glb", "g1", run)
    >>> there = [replace(day, frequency=f) for f in ("3hr", "day", "mon")]
    >>> there += [day.sampled("tmax"), replace(day.sampled("tmaxavg"), frequency="mon")]
    >>> for pair in related([*there, replace(day, region="30S-90S")]):
    ...     print(pair.output, "is", pair.rule, pair.source)
    tas_tavg-h2m-hxy-u_day_30S-90S_g1 is region tas_tavg-h2m-hxy-u_day_glb_g1
    tas_tavg-h2m-hxy-u_day_glb_g1 is mean tas_tavg-h2m-hxy-u_3hr_glb_g1
    tas_tavg-h2m-hxy-u_mon_glb_g1 is mean tas_tavg-h2m-hxy-u_day_glb_g1
    tas_tmax-h2m-hxy-u_day_glb_g1 is not below tas_tavg-h2m-hxy-u_day_glb_g1
    tas_tmaxavg-h2m-hxy-u_mon_glb_g1 is mean tas_tmax-h2m-hxy-u_day_glb_g1
    tas_tmaxavg-h2m-hxy-u_mon_glb_g1 is not below tas_tavg-h2m-hxy-u_mon_glb_g1
    """
    there = set(outputs)
    found = []
    for output in sorted(there):
        if output.time in _OVER_TIME and output.frequency in FREQUENCIES:
            finer = FREQUENCIES[: FREQUENCIES.index(output.frequency)]
            sources = [replace(output, frequency=f) for f in reversed(finer)]
            if output.time in _FROM_DAILY and "day" in finer:
                sources.append(replace(output, frequency="day").sampled(_FROM_DAILY[output.time]))
            if source := next((s for s in sources if s in there), None):
                found.append(Related(_OVER_TIME[output.time], source, output))
        if output.time in _BESIDE_THE_MEAN and (mean := output.sampled("tavg")) in there:
            found.append(Related(_BESIDE_THE_MEAN[output.time], mean, output))
        # a hemisphere's sum (hm) is not a piece of the global one
        globe = replace(output, region="glb")
        if output.region != "glb" and "-hxy-" in output.branding and globe in there:
            found.append(Related("region", globe, output))
    return found


@dataclass(frozen=True)
class PairCheck:
    """How far an output is from what ``source`` says it has to be. ``largest`` is the largest
    difference, the output minus what was expected, at ``where``, and ``relative`` is its size
    as a part of the largest value.

    >>> print(PairCheck("mean", "tas_day", "tas_mon", "differs", 40, largest=3.2, mean=1.5,
    ...     relative=0.011, where="time 1990-01-16 12:00", units="K", steps=1))
    differs       tas_mon: the mean of tas_day
      largest difference 3.2 K (time 1990-01-16 12:00), 1.1% of the largest value; on average 1.5 K
    """

    rule: Rule
    source: str
    output: str
    state: State
    values: int = 0
    left_out: int = 0
    steps: int = 0
    steps_not_covered: int = 0
    largest: float = 0.0
    where: str = ""
    mean: float = 0.0
    relative: float = 0.0
    units: str = ""
    problems: tuple[str, ...] = ()

    def as_dict(self) -> dict[str, Any]:
        """As plain data. JSON has no infinite numbers, so they are text there."""
        numbers = {"largest": self.largest, "mean": self.mean, "relative": self.relative}
        infinite = {name: str(n) for name, n in numbers.items() if not isfinite(n)}
        return asdict(self) | {"problems": list(self.problems)} | infinite

    def __str__(self) -> str:
        lines = [f"{self.state:<12}  {self.output}: {_SAYS[self.rule]} {self.source}"]
        lines += self.problems
        if self.state == "differs":
            place = f" ({self.where})" if self.where else ""
            lines.append(
                f"largest difference {self._size(self.largest)}{place}, {100 * self.relative:.3g}% "
                f"of the largest value; on average {self._size(self.mean)}"
            )
        if self.steps_not_covered and self.steps:
            steps = self.steps + self.steps_not_covered
            lines.append(f"{self.steps_not_covered} of {steps} time steps not compared")
        if self.left_out:
            lines.append(f"{self.left_out} values left out, missing in one of the two")
        return "\n  ".join(lines)

    def _size(self, number: float) -> str:
        return f"{number:.3g} {self.units}".rstrip()


@dataclass(frozen=True)
class CrossCheck:
    """Every pair of related outputs in a folder. ``alone``: outputs without a partner, about which
    nothing is known. ``other_versions`` and ``other_files``: files that were not looked at."""

    folder: str
    outputs: int
    pairs: tuple[PairCheck, ...]
    alone: tuple[str, ...] = ()
    other_versions: tuple[str, ...] = ()
    other_files: tuple[str, ...] = ()

    @property
    def ok(self) -> bool:
        """Whether no pair differs or failed. Says nothing about the outputs in ``alone``."""
        return all(p.state in ("ok", "not compared") for p in self.pairs)

    def as_dict(self) -> dict[str, Any]:
        """The same report as plain data, JSON-ready."""
        return {
            "folder": self.folder,
            "ok": self.ok,
            "outputs": self.outputs,
            "pairs": [p.as_dict() for p in self.pairs],
            "alone": list(self.alone),
            "other_versions": list(self.other_versions),
            "other_files": list(self.other_files),
        }

    def __str__(self) -> str:
        count = Counter(p.state for p in self.pairs)
        states = ", ".join(f"{count[s]} {s}" for s in STATES if count[s]) or "nothing to compare"
        lines = [
            f"folder: {self.folder}",
            f"{_number(self.outputs, 'output')}, {_number(len(self.pairs), 'pair')}: {states}",
        ]
        if self.alone:
            has = "has" if len(self.alone) == 1 else "have"
            lines.append(
                f"{_number(len(self.alone), 'output')} {has} no partner here and "
                f"{'was' if len(self.alone) == 1 else 'were'} not checked"
            )
        if self.other_versions:
            lines.append(f"{_number(len(self.other_versions), 'file')} of older versions left out")
        if self.other_files:
            lines.append(f"{_number(len(self.other_files), 'file')} without a CMIP7 name left out")
        order = {"differs": 0, "failed": 1, "not compared": 2, "ok": 3}
        return "\n".join([*lines, *map(str, sorted(self.pairs, key=lambda p: order[p.state]))])


def _number(count: int, what: str) -> str:
    return f"{count} {what}{'s' * (count != 1)}"


def crosscheck(
    folder: Path,
    progress: Callable[[str], None] = lambda _: None,
    *,
    jobs: int | Literal["auto"] = 1,
    memory: int | None = None,
) -> CrossCheck:
    """Compare every pair of related outputs whose files are in ``folder`` or below it; writes
    nothing. ``progress`` gets a line for each pair when it is started. ``jobs`` and ``memory`` are
    those of ``run``, for pairs instead of files."""
    jobs, memory, chosen = how_many(jobs, memory, None)
    files, older, others = _find(folder)
    if not files:
        raise MipwrightError("edge", f"{folder} has no files with CMIP7 names")
    pairs = related(files)
    several = len({output.run for output in files}) > 1

    def name(output: Output) -> str:
        return f"{output}_{output.run}" if several else str(output)

    def start(pair: Related) -> Callable[[], PairCheck]:
        if pair not in begun:  # the second try has a line of its own
            begun.add(pair)
            progress(f"{name(pair.output)}: {_SAYS[pair.rule]} {name(pair.source)}")
        names = name(pair.source), name(pair.output)
        return partial(_one, pair, files[pair.source], files[pair.output], names)

    def died(pair: Related, again: bool) -> None:
        if again:
            progress(tried_again(f"{name(pair.output)}: {_SAYS[pair.rule]} {name(pair.source)}"))
        else:
            lines = tuple(str(killed_twice()).splitlines())
            names = name(pair.source), name(pair.output)
            done[pair] = PairCheck(pair.rule, *names, "failed", problems=lines)

    begun: set[Related] = set()
    done: dict[Related, PairCheck] = {}
    if chosen:
        progress(chosen)
    if jobs == 1:
        done = {pair: start(pair)() for pair in pairs}
    else:
        work = {p: sum(f.stat().st_size for f in files[p.source] + files[p.output]) for p in pairs}
        with Lanes(jobs, _new_worker, memory) as lanes:
            lanes.each(
                most_first(work), start, done.__setitem__, died, lambda _: PROCESS_MEMORY, last=True
            )
    partners = {output for pair in pairs for output in (pair.source, pair.output)}
    return CrossCheck(
        str(folder),
        len(files),
        tuple(done[pair] for pair in pairs),
        tuple(name(output) for output in sorted(files.keys() - partners)),
        older,
        others,
    )


def _new_worker() -> ProcessPoolExecutor:
    """One new process. Not the one in ``workers.py``, which needs a vocabulary to be installed."""
    return ProcessPoolExecutor(1, mp_context=get_context("spawn"))


def _find(folder: Path) -> tuple[dict[Output, list[Path]], tuple[str, ...], tuple[str, ...]]:
    """The files of each output in its newest version, those of older versions, and those with
    another kind of name. A file that is there twice in a version is taken once."""
    if not folder.is_dir():
        raise MipwrightError("edge", f"{folder} is not a folder")
    versions: dict[Output, dict[str, dict[str, Path]]] = defaultdict(lambda: defaultdict(dict))
    others = []
    for file in sorted(folder.rglob("*.nc")):
        if file.name.startswith("."):
            continue
        if output := Output.from_name(file.name):
            version = next((p for p in reversed(file.parts[:-1]) if _VERSION.fullmatch(p)), "")
            versions[output][version].setdefault(file.name, file)
        else:
            others.append(str(file))
    files, older = {}, []
    for output, by_version in versions.items():
        newest = max(by_version)
        files[output] = [file for _, file in sorted(by_version[newest].items())]
        older += [str(f) for v, named in by_version.items() if v != newest for f in named.values()]
    return files, tuple(sorted(older)), tuple(others)


def _one(
    pair: Related, source: Sequence[Path], output: Sequence[Path], names: tuple[str, str]
) -> PairCheck:
    """One pair. What can't be compared is said, so that the other pairs still are."""
    blank = PairCheck(pair.rule, *names, "failed")
    try:
        with _Series(source, pair.source) as a, _Series(output, pair.output) as b:
            return _compared(pair, a, b, blank)
    except Exception as err:
        if isinstance(err, OSError | RuntimeError):  # netCDF4 raises both for a damaged file
            return replace(blank, problems=(f"can't be read: {err}",))
        return replace(blank, problems=tuple(str(reported(err)).splitlines()))


class _Series:
    """The files of one output as one series of time steps, without those that are there twice.
    ``steps`` has the file and the place in it for each, ``stamps`` and ``bounds`` their times."""

    def __init__(self, files: Sequence[Path], output: Output) -> None:
        self.name = output.variable
        self.files: list[xr.Dataset] = []
        self.block: tuple[int, int, np.ndarray] | None = None
        try:
            for file in files:
                self.files.append(
                    xr.open_dataset(file, engine="netcdf4", decode_times=False, cache=False)
                )
                if self.name not in self.files[-1].data_vars:
                    raise MipwrightError("edge", f"{file.name} has no variable {self.name!r}")
            first = self.files[0]
            self.units = str(first[self.name].attrs.get("units", ""))
            self.dims = tuple(str(d) for d in first[self.name].dims if d != "time")
            self.shape = tuple(first.sizes[d] for d in self.dims)
            self._read_times(output)
        except BaseException:
            self.__exit__()
            raise

    def __enter__(self) -> _Series:
        return self

    def __exit__(self, *_: object) -> None:
        for ds in self.files:
            ds.close()

    def _read_times(self, output: Output) -> None:
        self.calendar: str | None = None
        self.steps: list[tuple[int, int]] = []
        self.stamps: list[int] = []
        self.bounds: list[tuple[int, int]] | None = [] if output.time != "tpt" else None
        if output.frequency == "fx":
            self.steps, self.stamps, self.bounds = [(0, 0)], [0], None
            return
        found = {}
        for number, ds in enumerate(self.files):
            if "time" not in ds.variables or "time" not in ds[self.name].dims:
                raise MipwrightError("edge", f"{output} has no time")
            time = ds["time"]
            seconds, calendar = _clock(time)
            if self.calendar not in (None, calendar):
                raise MipwrightError("edge", f"the files of {output} have different calendars")
            self.calendar = calendar
            stamps = seconds(time.values).tolist()
            keys: list[Any] = stamps
            if self.bounds is not None:
                named = time.attrs.get("bounds") or time.attrs.get("climatology")
                if named not in ds.variables:
                    raise MipwrightError("edge", f"{output} has no time bounds")
                keys = [(lo, hi) for lo, hi in seconds(ds[named].values).tolist()]
            for i, (key, stamp) in enumerate(zip(keys, stamps, strict=True)):
                found.setdefault(key, (stamp, (number, i)))
        ordered = sorted(found.items())
        self.stamps = [stamp for _, (stamp, _) in ordered]
        self.steps = [step for _, (_, step) in ordered]
        if self.bounds is not None:
            self.bounds = [key for key, _ in ordered]

    def __getitem__(self, step: int) -> np.ndarray:
        """The values of one step, NaN where missing. Whole chunks of the file are read and kept,
        so that none is unpacked for every step in it."""
        number, i = self.steps[step]
        var = self.files[number][self.name]
        if "time" not in var.dims:
            return np.asarray(var.values, dtype="float64")
        if (
            self.block is None
            or self.block[0] != number
            or not (self.block[1] <= i < self.block[1] + len(self.block[2]))
        ):
            self.block = None  # before the next one is read
            count = _steps_to_read(var)
            start = i - i % count
            values = var.isel(time=slice(start, start + count)).transpose("time", *self.dims).values
            self.block = number, start, values
        _, start, values = self.block
        return values[i - start].astype("float64")


def _steps_to_read(var: xr.DataArray) -> int:
    """Whole chunks, a few megabytes at least; less than a chunk if that is very large."""
    chunk = (var.encoding.get("chunksizes") or (1,) * var.ndim)[var.dims.index("time")]
    step = max(1, prod(n for d, n in var.sizes.items() if d != "time") * var.dtype.itemsize)
    count = chunk * -(-_READ_AT_LEAST // (chunk * step))
    return count if count * step <= _READ_AT_MOST else max(1, _READ_AT_MOST // step)


def _clock(time: xr.DataArray) -> tuple[Callable[[np.ndarray], np.ndarray], str]:
    """What turns this file's times into whole seconds since 1850, and the calendar's name.
    Only two dates are converted; between them time runs evenly."""
    units, calendar = str(time.attrs.get("units", "")), str(time.attrs.get("calendar", "standard"))
    common = _CALENDARS.get(calendar.lower(), calendar.lower())
    if not time.size:
        raise MipwrightError("edge", "a file has no time steps")
    first = float(time.values.flat[0])

    def second(value: float) -> float:
        date = np.asarray(netCDF4.num2date([value], units, calendar)).item()
        return float(netCDF4.date2num(date, "seconds since 1850-01-01", calendar))

    start = second(first)
    scale = second(first + 1) - start

    def seconds(values: np.ndarray) -> np.ndarray:
        numbers = np.rint((np.asarray(values, dtype="float64") - first) * scale + start)
        return numbers.astype("int64")

    return seconds, common


def _compared(pair: Related, source: _Series, output: _Series, blank: PairCheck) -> PairCheck:
    if source.units != output.units:
        raise MipwrightError("edge", f"the units are {source.units!r} and {output.units!r}")
    if source.calendar != output.calendar:
        raise MipwrightError("edge", f"calendars {source.calendar} and {output.calendar}")
    cells = _cells(source, output, piece=pair.rule == "region")
    values = left_out = steps = 0
    largest = biggest = total = 0.0
    place: tuple[int, int] | None = None
    for step, parts in _matched(pair.rule, source, output):
        steps += 1
        expected = _expected(pair.rule, source, parts)[cells].ravel()
        there = output[step].ravel()
        missing = np.isnan(expected), np.isnan(there)
        left_out += int((missing[0] != missing[1]).sum())
        both = np.flatnonzero(~missing[0] & ~missing[1])
        if not both.size:
            continue
        x, y = expected[both], there[both]
        with np.errstate(invalid="ignore"):  # infinite in both
            off = np.where(x == y, 0.0, y - x)
        if pair.rule == "not below":
            off = np.minimum(off, 0.0)
        elif pair.rule == "not above":
            off = np.maximum(off, 0.0)
        values += both.size
        total += float(off.sum())
        for numbers in (x, y):
            biggest = max(biggest, float(np.abs(numbers[np.isfinite(numbers)]).max(initial=0.0)))
        most = int(np.argmax(np.abs(off)))
        if abs(off[most]) > abs(largest):
            largest, place = float(off[most]), (step, int(both[most]))
    checked = replace(
        blank,
        values=values,
        left_out=left_out,
        steps=steps,
        steps_not_covered=len(output.steps) - steps,
        units="" if output.units == "1" else output.units,
    )
    if not values:
        why = "no value is there in both" if steps else "they have no time in common"
        return replace(checked, state="not compared", problems=(why,))
    return replace(
        checked,
        state="differs" if abs(largest) > LIMIT * biggest else "ok",
        largest=largest,
        where=_where(output, *place) if place else "",
        mean=total / values,
        relative=abs(largest) / biggest if biggest else 0.0,
    )


def _matched(rule: Rule, source: _Series, output: _Series) -> Iterator[tuple[int, dict[int, int]]]:
    """The steps of ``output`` that can be compared, each with the steps of ``source`` that belong
    to it and their lengths. An interval counts only if the source covers it from start to end."""
    if (
        source.bounds is None
        or output.bounds is None
        or rule in ("region", "not below", "not above")
    ):
        ours: Sequence[Any] = output.bounds if output.bounds is not None else output.stamps
        theirs: Sequence[Any] = source.bounds if source.bounds is not None else source.stamps
        at = {key: i for i, key in enumerate(theirs)}
        yield from ((step, {at[key]: 1}) for step, key in enumerate(ours) if key in at)
        return
    for step, (start, end) in enumerate(output.bounds):
        parts = {}
        for i in range(bisect_left(source.bounds, (start, start)), len(source.bounds)):
            lo, hi = source.bounds[i]
            if lo >= end:
                break
            if hi <= end:
                parts[i] = hi - lo
        if parts and sum(parts.values()) == end - start:
            yield step, parts


def _expected(rule: Rule, source: _Series, parts: Mapping[int, int]) -> np.ndarray:
    """What the source's steps say. A cell that is missing in one of them is missing here."""
    if len(parts) == 1:
        return source[next(iter(parts))]
    if rule in ("maximum", "minimum"):
        extreme = np.maximum if rule == "maximum" else np.minimum
        found = None
        for i in parts:
            found = source[i] if found is None else extreme(found, source[i])
        assert found is not None
        return found
    total = np.zeros(source.shape)
    for i, length in parts.items():  # months differ in length
        total += source[i] * length
    return total / sum(parts.values())


def _cells(source: _Series, output: _Series, *, piece: bool) -> tuple[Any, ...]:
    """Where the output's cells are in the source: everywhere, or for a ``piece`` of the globe by
    their coordinates, since the cells of a piece are numbered anew. A dimension can have another
    name in the other file."""
    if len(source.dims) != len(output.dims):
        raise MipwrightError(
            "edge", f"dimensions ({', '.join(source.dims)}) and ({', '.join(output.dims)})"
        )
    index = []
    for other, dim in zip(source.dims, output.dims, strict=True):
        theirs, ours = _positions(source.files[0], other), _positions(output.files[0], dim)
        same = theirs.shape == ours.shape and np.allclose(theirs, ours, rtol=1e-6, atol=1e-5)
        if names_along(source.files[0], other) != names_along(output.files[0], dim):
            raise MipwrightError("edge", f"{dim} is not the same in both: other names")
        if same:
            index.append(np.arange(len(ours)))
        elif piece:
            index.append(_found_in(theirs, ours, dim))
        else:
            sizes = f"{len(theirs)} and {len(ours)} places"
            raise MipwrightError(
                "edge",
                f"{dim} is not the same in both: "
                + (sizes if len(theirs) != len(ours) else "other coordinates"),
            )
    whole = all(len(i) == size for i, size in zip(index, source.shape, strict=True))
    return () if whole else np.ix_(*index)


def _positions(ds: xr.Dataset, dim: str) -> np.ndarray:
    """The coordinates along a dimension, one row per place. For a list of cells these are its
    latitudes and longitudes, not the cells' numbers."""
    along = [
        ds[n]
        for n in sorted(map(str, ds.variables))
        if ds[n].dims == (dim,) and ds[n].dtype.kind in "fiu"
    ]
    degrees = [c for c in along if c.attrs.get("standard_name") in ("latitude", "longitude")]
    chosen = degrees or [c for c in along if c.name == dim]
    if not chosen:
        return np.arange(ds.sizes[dim], dtype="float64")[:, None]
    return np.stack([np.asarray(c.values, dtype="float64") for c in chosen], axis=1)


def _found_in(theirs: np.ndarray, ours: np.ndarray, dim: str) -> np.ndarray:
    if theirs.shape[1] != ours.shape[1]:
        raise MipwrightError("edge", f"{dim} has other coordinates in the two files")
    at: dict[tuple[float, ...], int] = {}
    for i, key in enumerate(map(tuple, np.round(theirs, 5).tolist())):
        at[key] = -1 if key in at else i  # two cells in one place can't be told apart
    found = np.array([at.get(key, -1) for key in map(tuple, np.round(ours, 5).tolist())])
    if lost := int((found < 0).sum()):
        raise MipwrightError(
            "edge", f"{lost} of {len(ours)} places along {dim} can't be found in the global file"
        )
    return found


def _where(series: _Series, step: int, cell: int) -> str:
    number, i = series.steps[step]
    ds = series.files[number]
    inner = np.unravel_index(cell, series.shape) if series.shape else ()
    at = dict(zip(series.dims, map(int, inner), strict=True)) | {"time": i}
    place = named_place(ds, series.name, tuple(at[str(d)] for d in ds[series.name].dims))
    for dim in series.dims:  # the number of a cell says little
        if len(row := _positions(ds, dim)[at[dim]]) == 2:
            place += f", at latitude {row[0]:.4g}, longitude {row[1]:.4g}"
    return place
