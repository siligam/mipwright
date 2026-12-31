"""Means, maxima, minima and snapshots at the output's frequency (ADRs 0017, 0039, 0074, 0094).

Two parts, so correctness is settled before any data is computed:

- ``periods(bounds, frequency)`` reads the input's time bounds only (a few numbers per step,
  already in memory) and says which input steps make each output period, with their weights. It
  refuses a step that reaches across a period's edge and a period the steps don't cover from
  start to end (a gap, a partial month), every one at once.
- ``mean(x, found)`` builds the weighted mean lazily: nothing is read until the result is
  written. A missing value in a step makes its period missing (no ``skipna``): values whose
  missing means something known were filled in by the read stage (ADR 0016).
- ``extreme(x, found, "max")`` takes the highest value of each period the same way, ``"min"`` the
  lowest. The steps' lengths don't matter to it.
- ``weighted_mean(x, weight, found)`` counts each step by its length times ``weight``. Where the
  weight is 0 the step doesn't count, whether ``x`` has a value there or not.
- ``instants(time, frequency)`` reads the times of snapshots and says which of them the output has:
  those at midnight and every so many hours after it. ``picked(x, found)`` takes them.

Output bounds are [period start, next period start), in the model's calendar; the time stamp
is in the middle. A decade starts in a year that ends in 0 (ADR 0084). Weights are the steps'
lengths, so steps of different lengths average right.

>>> import cftime, numpy as np, xarray as xr
>>> days = [cftime.DatetimeNoLeap(1850, 1, 1) + np.timedelta64(d, "D").item() for d in range(60)]
>>> edges = days + [cftime.DatetimeNoLeap(1850, 3, 2)]
>>> bounds = xr.DataArray(np.array([edges[:-1], edges[1:]]).T, dims=("time", "bound"))
>>> found = periods(bounds[:59], "mon", "a_ice")
>>> [str(t) for t in found.bounds[:, 0]], [str(t) for t in found.stamps]
(['1850-01-01 00:00:00', '1850-02-01 00:00:00'], ['1850-01-16 12:00:00', '1850-02-15 00:00:00'])
>>> periods(bounds, "mon", "a_ice")
Traceback (most recent call last):
...
mipwright.errors.MipwrightError: [recipe] time_mean(a_ice): the input doesn't cover each mon
  - ... (gap or partial mon): 1850-03: steps from 1850-03-01 00:00:00 to 1850-03-02 00:00:00
"""

import datetime
from dataclasses import dataclass
from itertools import pairwise
from typing import Any, Literal

import numpy as np
import pandas as pd
import xarray as xr

from mipwright import canonical
from mipwright.errors import MipwrightError

FREQUENCIES = ("3hr", "6hr", "day", "mon", "yr", "dec")
"""Output frequencies an operation over time can make."""
HOURS = {"3hr": 3, "6hr": 6}
"""The periods of these start at midnight and every so many hours after it."""
SNAPSHOTS = {"1hr": 1, **HOURS}
"""Output frequencies that snapshots can be picked for, and the hours between them."""

_MIDNIGHT = {"hour": 0, "minute": 0, "second": 0, "microsecond": 0}


@dataclass(frozen=True)
class Periods:
    """Which input steps make each output period. ``steps`` holds one slice of input steps per
    period, ``weights`` each input step's length in seconds, ``bounds`` (periods x 2) and
    ``stamps`` the output time axis, of the input's time type (cftime or datetime64).
    ``operation`` is the one in the recipe they were worked out for."""

    frequency: str
    steps: tuple[slice, ...]
    weights: np.ndarray
    bounds: np.ndarray
    stamps: np.ndarray
    operation: str = "time_mean"


def periods(
    bounds: xr.DataArray, frequency: str, what: str, operation: str = "time_mean"
) -> Periods:
    """The output periods of ``frequency`` the input steps with ``bounds`` make; ``operation`` and
    ``what``, its input, name the place in errors. Every problem is reported at once."""
    where = f"{operation}({what})"
    if frequency not in FREQUENCIES:
        raise MipwrightError(
            "recipe",
            f"{where}: can't make {frequency!r} values; one of {', '.join(FREQUENCIES)}",
        )
    values = np.asarray(bounds.values)
    lo, hi = _times(values[:, 0]), _times(values[:, 1])
    runs: list[tuple[Any, int, int]] = []  # (period start, first step, step after the last)
    for i, t in enumerate(lo):
        start = _floor(t, frequency)
        if runs and runs[-1][0] == start:
            runs[-1] = (start, runs[-1][1], i + 1)
        else:
            runs.append((start, i, i + 1))
    problems: list[str] = []
    starts = [r[0] for r in runs]
    if len(set(starts)) != len(starts) or starts != sorted(starts):
        problems.append("time steps out of order")
    crossing, uncovered = [], []
    for start, i0, i1 in runs:
        end = _next(start, frequency)
        crossing += [f"{lo[i]} to {hi[i]}" for i in range(i0, i1) if hi[i] > end]
        touching = all(hi[i] == lo[i + 1] for i in range(i0, i1 - 1))
        if not (lo[i0] == start and hi[i1 - 1] == end and touching):
            uncovered.append(f"{_label(start, frequency)}: steps from {lo[i0]} to {hi[i1 - 1]}")
    if crossing:
        problems.append(f"steps reaching into the next {frequency}: {', '.join(crossing[:3])}")
    if uncovered:
        problems.append(
            f"the input doesn't cover each {frequency} from start to end (gap or partial "
            f"{frequency}): {', '.join(uncovered[:3])}" + (" ..." if len(uncovered) > 3 else "")
        )
    if problems:
        detail = f"the input doesn't cover each {frequency}" if uncovered else problems[0]
        raise MipwrightError("recipe", f"{where}: {detail}", tuple(problems))
    out = [(s, _next(s, frequency)) for s in starts]
    weights = np.array([(b - a).total_seconds() for a, b in zip(lo, hi, strict=True)])
    return Periods(
        frequency,
        tuple(slice(i0, i1) for _, i0, i1 in runs),
        weights,
        _like(values, [t for pair in out for t in pair]).reshape(-1, 2),
        _like(values, [a + (b - a) / 2 for a, b in out]),
        operation,
    )


def instants(time: xr.DataArray, frequency: str, what: str, operation: str) -> Periods:
    """The snapshots among those at ``time`` that an output of ``frequency`` has: at midnight and
    every so many hours after it, each as it is. Their bounds are the instant itself. One that is
    missing in between is refused; the first and the last are up to the years stage.

    >>> time = xr.DataArray(np.arange("1850-01-01T01", "1850-01-01T19", dtype="datetime64[h]"))
    >>> found = instants(time.astype("datetime64[ns]"), "6hr", "u", "take_snapshots")
    >>> found.stamps.astype("datetime64[h]").astype(str).tolist()
    ['1850-01-01T06', '1850-01-01T12', '1850-01-01T18']
    """
    where = f"{operation}({what})"
    if frequency not in SNAPSHOTS:
        raise MipwrightError(
            "recipe",
            f"{where}: can't pick snapshots for {frequency!r}; one of {', '.join(SNAPSHOTS)}",
        )
    hours = SNAPSHOTS[frequency]
    values = np.asarray(time.values)
    times = _times(values)
    at = [i for i, t in enumerate(times) if t == _hour(t) and t.hour % hours == 0]
    if not at:
        raise MipwrightError(
            "recipe",
            f"{where}: no snapshot is at midnight or a multiple of {hours} h after it; the first "
            f"ones are at {', '.join(str(t) for t in times[:3])}",
        )
    apart = datetime.timedelta(hours=hours)
    if gaps := [
        f"{times[i]} to {times[k]}" for i, k in pairwise(at) if times[k] - times[i] != apart
    ]:
        raise MipwrightError(
            "recipe",
            f"{where}: the snapshots of the output are not all there, one every {hours} h",
            (*gaps[:3], *([f"and {len(gaps) - 3} more"] if len(gaps) > 3 else [])),
        )
    stamps = values[at]
    return Periods(
        frequency,
        tuple(slice(i, i + 1) for i in at),
        np.zeros(len(times)),
        np.stack([stamps, stamps], axis=1),
        stamps,
        operation,
    )


def picked(x: xr.DataArray, found: Periods) -> xr.DataArray:
    """The steps of ``x`` that ``instants`` found, unchanged and with their own times; lazy."""
    _check(x, found.operation)
    at = [s.start for s in found.steps]
    step = at[1] - at[0] if len(at) > 1 else 1
    if at == list(range(at[0], at[-1] + 1, step)):  # a slice reads less than a list of steps
        return x.isel({canonical.TIME: slice(at[0], at[-1] + 1, step)})
    return x.isel({canonical.TIME: at})


def mean(x: xr.DataArray, found: Periods) -> xr.DataArray:
    """The mean of ``x`` over each period, weighted by step length; lazy. Refuses accumulated
    data: a sum over steps must be a rate first (``deaccumulate``)."""
    _check(x, "time_mean")
    k = _equal_steps(found)
    return _on_periods(_mean_reshaped(x, found, k) if k else _mean_per_period(x, found), x, found)


def weighted_mean(x: xr.DataArray, weight: xr.DataArray, found: Periods) -> xr.DataArray:
    """The mean of ``x`` over each period, each step weighted by ``weight`` and its length; lazy.

    A step of weight 0 doesn't count, so ``x`` can be missing there. A period without any weight is
    missing. So is one where ``x`` is missing in a step that counts, or where a weight is missing or
    below zero. Refuses periods of one step: the weight would cancel out and change nothing."""
    operation = "weighted_time_mean"
    where = f"{operation}({x.name or 'expression'}, {weight.name or 'expression'})"
    for part, role in ((x, "field"), (weight, "weight")):
        if canonical.TIME not in part.dims:
            raise MipwrightError("recipe", f"{where}: the {role} has no time axis")
        _check(part, operation)
    if extra := [str(d) for d in weight.dims if d not in x.dims]:
        raise MipwrightError(
            "recipe", f"{where}: the weight has a dimension the field doesn't: {', '.join(extra)}"
        )
    if canonical.LEVEL in weight.dims and canonical.on_edges(x) != canonical.on_edges(weight):
        raise MipwrightError(
            "recipe", f"{where}: one is at the edges of the layers, the other in them"
        )
    if any(steps.stop - steps.start == 1 for steps in found.steps):
        raise MipwrightError(
            "recipe",
            f"{where}: a {found.frequency} with a single input step, where a weight changes "
            "nothing; read a finer stream",
        )
    size = weight.astype("float64")
    size = size.where(~(size < 0))
    # a missing weight is not 0, so it stays and makes the period missing
    total = mean(x.where(size != 0, 0.0) * size, found)
    covered = mean(size, found)
    out = total / covered.where(covered != 0)
    out.attrs = dict(x.attrs)
    return out.rename(x.name)


def extreme(x: xr.DataArray, found: Periods, which: Literal["max", "min"]) -> xr.DataArray:
    """The highest (``max``) or lowest (``min``) value of ``x`` in each period; lazy. Refuses
    accumulated data, like ``mean``."""
    _check(x, f"time_{which}")
    k = _equal_steps(found)
    if k:
        out = getattr(_reshaped(x, k), which)("_step", skipna=False)
    else:
        parts = [getattr(part, which)(canonical.TIME, skipna=False) for part in _slices(x, found)]
        out = _joined(parts)
    return _on_periods(out, x, found)


def _check(x: xr.DataArray, operation: str) -> None:
    """``x`` has a time axis and is no sum over steps, or an error in ``operation``'s name."""
    if x.attrs.get(canonical.ACCUMULATED):
        raise MipwrightError(
            "recipe",
            f"{operation}({x.name or 'expression'}): accumulated over "
            f"{x.attrs[canonical.ACCUMULATED]}; deaccumulate it first",
        )
    if canonical.TIME not in x.dims:
        name = x.name or "expression"
        raise MipwrightError(
            "recipe",
            f"{operation}({name}): has no time axis; put it in the {operation} of a field that has "
            f"one, like {operation}(x * {name})",
        )


def _on_periods(out: xr.DataArray, x: xr.DataArray, found: Periods) -> xr.DataArray:
    """``out``, one value per period, with the periods' time stamps and ``x``'s name and
    attributes."""
    time = x[canonical.TIME]
    stamps = xr.Variable(canonical.TIME, found.stamps, attrs=dict(time.attrs))
    stamps.encoding = {k: v for k, v in time.encoding.items() if k in ("calendar", "units")}
    out = out.assign_coords({canonical.TIME: stamps})
    out.attrs = dict(x.attrs)
    return out.rename(x.name)


def _equal_steps(found: Periods) -> int | None:
    """The number of steps in every period, when it is the same for all (hourly to daily);
    ``None`` when it differs (daily to monthly)."""
    lengths = {s.stop - s.start for s in found.steps}
    return lengths.pop() if len(lengths) == 1 else None


def _reshaped(x: xr.DataArray, k: int) -> xr.DataArray:
    """Periods of ``k`` steps each: time reshaped to (period, step), so one reduction does them
    all. The task graph grows with the chunks, not with the periods (a century of hourly data to
    daily values is 36 524 periods)."""
    x = x.drop_vars(canonical.TIME, errors="ignore")
    if x.chunks is not None:  # whole periods in each chunk, so the reshape moves no data
        size = max(x.chunksizes[canonical.TIME])
        x = x.chunk({canonical.TIME: max(k, size // k * k)})
    return x.coarsen({canonical.TIME: k}).construct({canonical.TIME: (canonical.TIME, "_step")})


def _mean_reshaped(x: xr.DataArray, found: Periods, k: int) -> xr.DataArray:
    """Periods of ``k`` steps each: one weighted sum."""
    w = found.weights.reshape(-1, k)
    weights = xr.DataArray(w / w.sum(axis=1, keepdims=True), dims=(canonical.TIME, "_step"))
    return (_reshaped(x, k) * weights).sum("_step", skipna=False)


def _mean_per_period(x: xr.DataArray, found: Periods) -> xr.DataArray:
    """Periods of different lengths: one slice and weighted sum each."""
    parts = []
    for steps, part in zip(found.steps, _slices(x, found), strict=True):
        w = found.weights[steps]
        weights = xr.DataArray(w / w.sum(), dims=canonical.TIME)
        parts.append((part * weights).sum(canonical.TIME, skipna=False))
    return _joined(parts)


def _slices(x: xr.DataArray, found: Periods) -> list[xr.DataArray]:
    """The input steps of each period."""
    x = x.drop_vars(canonical.TIME, errors="ignore")
    return [x.isel({canonical.TIME: steps}) for steps in found.steps]


def _joined(parts: list[xr.DataArray]) -> xr.DataArray:
    return xr.concat(parts, dim=canonical.TIME, coords="minimal", compat="override")


def _times(values: np.ndarray) -> list[Any]:
    """cftime values as they are; datetime64 as pandas timestamps (both have ``replace``)."""
    if np.issubdtype(values.dtype, np.datetime64):
        return [pd.Timestamp(t) for t in values]
    return list(values)


def _like(values: np.ndarray, times: list[Any]) -> np.ndarray:
    """``times`` as an array of the type ``values`` has."""
    if np.issubdtype(values.dtype, np.datetime64):
        return np.array([pd.Timestamp(t).to_datetime64() for t in times]).astype(values.dtype)
    out = np.empty(len(times), dtype=object)
    out[:] = times
    return out


def _hour(t: Any) -> Any:
    """The full hour at or before ``t``."""
    return t.replace(**{**_MIDNIGHT, "hour": t.hour})


def _floor(t: Any, frequency: str) -> Any:
    """The start of the period of ``frequency`` that holds ``t``."""
    if frequency in HOURS:
        return t.replace(**{**_MIDNIGHT, "hour": t.hour - t.hour % HOURS[frequency]})
    if frequency == "day":
        return t.replace(**_MIDNIGHT)
    if frequency == "mon":
        return t.replace(day=1, **_MIDNIGHT)
    year = t.year - t.year % 10 if frequency == "dec" else t.year
    return t.replace(year=year, month=1, day=1, **_MIDNIGHT)


def _next(start: Any, frequency: str) -> Any:
    """The start of the period after the one starting at ``start``."""
    if frequency in HOURS:
        return start + datetime.timedelta(hours=HOURS[frequency])
    if frequency == "day":
        return start + datetime.timedelta(days=1)
    if frequency == "mon":
        if start.month == 12:
            return start.replace(year=start.year + 1, month=1)
        return start.replace(month=start.month + 1)
    return start.replace(year=start.year + (10 if frequency == "dec" else 1))


def _label(start: Any, frequency: str) -> str:
    if frequency == "yr":
        return f"{start.year:04d}"
    if frequency == "dec":
        return f"{start.year:04d}-{start.year + 9:04d}"
    if frequency == "mon":
        return f"{start.year:04d}-{start.month:02d}"
    day = f"{start.year:04d}-{start.month:02d}-{start.day:02d}"
    return f"{day}T{start.hour:02d}" if frequency in HOURS else day
