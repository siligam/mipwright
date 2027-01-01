"""Kind ``time``: the time axis, with bounds when the table asks for them.

Finishing keeps the model's calendar (from the reader's encoding), writes times as
``days since 1850-01-01`` in double precision, and renames the canonical ``time_bounds`` to
``time_bnds``. It never makes bounds up: a mean without bounds is a reader or recipe problem.

The monthly mean of daily maxima has the tables' axis ``time4``, a climatology in CF's sense: its
bounds are the variable ``climatology_bnds``, named in the attribute ``climatology`` instead of
``bounds``. Everything else, the values too, is as for any monthly mean (ADR 0041).
"""

from collections.abc import Mapping, Sequence
from typing import Any

import numpy as np
import xarray as xr

from mipwright import canonical
from mipwright.errors import MipwrightError
from mipwright.findings import CheckResult
from mipwright.kinds import (
    BNDS,
    Check,
    as_seconds,
    attrs_problems,
    bounds_problems,
    coordinate_attrs,
)
from mipwright.spec import AxisSpec, VariableSpec

UNITS = "days since 1850-01-01"
CALENDARS = (
    "standard",
    "proleptic_gregorian",
    "noleap",
    "365_day",
    "julian",
    "360_day",
)
"""The calendars CMOR takes for CMIP data: CF's, without ``all_leap``, ``366_day``, ``utc`` and
``tai``. CF deprecated ``gregorian``, a synonym of ``standard``, which finishing writes."""
DAILY_STATISTICS = "time4"
"""The one climatology among the tables' time axes whose steps are ordinary months, one after the
other. ``time2`` (a mean January of many years) and ``time3`` (a mean day) are not."""
MIDDLE_TOLERANCE = 1.0
"""How far, in seconds, a time may be from the middle of its bounds (rounding only)."""
TOUCH_TOLERANCE = 1.0
"""How far apart, in seconds, one step's end and the next one's start may be (rounding only)."""


def output_calendar(calendar: str, times: np.ndarray) -> str:
    """The calendar to write: CF's spelling, and ``proleptic_gregorian`` (as CMIP7 recommends)
    for ``standard`` or ``gregorian`` when every date is on or after 1582-10-15, which leaves
    every number the same.

    >>> output_calendar("gregorian", np.array(["1850-01-16"], dtype="datetime64[s]"))
    'proleptic_gregorian'
    >>> output_calendar("noleap", np.array(["1850-01-16"], dtype="datetime64[s]"))
    'noleap'
    """
    name = str(calendar).lower()
    if name not in ("standard", "gregorian"):
        return name
    return "proleptic_gregorian" if canonical.since_gregorian_start(times) else "standard"


# Allowed length of one time step (bounds interval, else spacing), in days, per frequency.
STEP_DAYS = {
    "mon": (28.0, 31.0),
    "day": (1.0, 1.0),
    "6hr": (0.25, 0.25),
    "3hr": (0.125, 0.125),
    "1hr": (1 / 24, 1 / 24),
    "yr": (365.0, 366.0),
    "dec": (3650.0, 3653.0),
}

_DAYS_OF_360 = {"mon": 30.0, "yr": 360.0, "dec": 3600.0}
_DAYS_OF_365 = {"yr": 365.0, "dec": 3650.0}
_NO_LEAP = ("noleap", "365_day")


def step_days(frequency: str, calendar: str | None) -> tuple[float, float]:
    """``STEP_DAYS`` in ``calendar``: a ``360_day`` calendar has 30-day months and 360-day years,
    and one without leap years only years of 365 days.

    >>> step_days("yr", "360_day"), step_days("yr", "noleap"), step_days("yr", "standard")
    ((360.0, 360.0), (365.0, 365.0), (365.0, 366.0))
    """
    name = str(calendar).lower()
    fixed = _DAYS_OF_360 if name == "360_day" else _DAYS_OF_365 if name in _NO_LEAP else {}
    if frequency in fixed:
        return (fixed[frequency], fixed[frequency])
    return STEP_DAYS[frequency]


def unfit_steps(
    days: np.ndarray, frequency: str, calendar: str | None, *, bounded: bool
) -> tuple[np.ndarray, str]:
    """Those of ``days``, the lengths of time steps, that ``frequency`` doesn't have in
    ``calendar``, and the lengths it has, in words. Without leap years no month has 29 days; two
    time stamps can still be that far apart, so this counts only for ``bounded`` steps.

    >>> unfit_steps(np.array([31.0, 29.0]), "mon", "noleap", bounded=True)
    (array([29.]), '28, 30 or 31 days')
    >>> unfit_steps(np.array([31.0, 29.0]), "mon", "standard", bounded=True)
    (array([], dtype=float64), '28-31 days')
    """
    low, high = step_days(frequency, calendar)
    unfit = (days < low - 1e-6) | (days > high + 1e-6)
    allowed = f"{low:g} day{'s' * (low > 1)}" if low == high else f"{low:g}-{high:g} days"
    if bounded and frequency == "mon" and str(calendar).lower() in _NO_LEAP:
        unfit |= (days > 28.0 + 1e-6) & (days < 30.0 - 1e-6)
        allowed = "28, 30 or 31 days"
    return days[unfit], allowed


def _expected_attrs(axis: AxisSpec) -> dict[str, str]:
    attrs = coordinate_attrs(axis)
    attrs["units"] = UNITS
    return attrs


def _bounds_names(axis: AxisSpec) -> tuple[str, str]:
    """The attribute that names the bounds, and the bounds variable: CF's and CMOR's names."""
    if axis.attrs.get("climatology"):
        return "climatology", "climatology_bnds"
    return "bounds", f"{axis.out_name}_bnds"


class TimeKind:
    """The ``time`` kind (table axes with ``axis: T`` that aren't climatologies, and ``time4``)."""

    name = "time"
    canonical_dims = (canonical.TIME,)

    def claims(self, name: str, entry: Mapping[str, Any]) -> bool:
        return entry.get("axis") == "T" and (
            not entry.get("climatology") or name == DAILY_STATISTICS
        )

    def finish(self, ds: xr.Dataset, spec: VariableSpec, axis: AxisSpec) -> xr.Dataset:
        """Canonical ``time`` (and ``time_bounds``) to the output time axis."""
        if canonical.TIME not in ds.dims:
            raise MipwrightError("finish", f"{spec.name}: the data has no time dimension")
        calendar = canonical.calendar(ds)
        if not calendar:
            raise MipwrightError(
                "finish",
                f"{spec.name}: time has no calendar; the reader must keep the file's encoding",
            )
        out = ds.rename({canonical.TIME: axis.out_name}) if axis.out_name != canonical.TIME else ds
        time = out[axis.out_name]
        attrs = {k: v for k, v in coordinate_attrs(axis).items() if k != "units"}
        dates = [np.asarray(out[axis.out_name].values).ravel()]
        if canonical.TIME_BOUNDS in out:
            dates.append(np.asarray(out[canonical.TIME_BOUNDS].values).ravel())
        calendar = output_calendar(calendar, np.concatenate(dates))
        encoding = {"units": UNITS, "calendar": calendar, "dtype": "float64"}
        bounds_attr, bounds_name = _bounds_names(axis)
        if axis.bounds:
            if canonical.TIME_BOUNDS not in out:
                raise MipwrightError(
                    "finish",
                    f"{spec.name}: the table asks for time bounds and the data has none; "
                    "the reader (or a time_mean in the recipe) must provide time_bounds",
                )
            bounds = out[canonical.TIME_BOUNDS].rename({canonical.BOUND: BNDS})
            bounds = bounds.variable.copy(deep=False)
            bounds.attrs = {}
            bounds.encoding = dict(encoding)
            out = out.drop_vars(canonical.TIME_BOUNDS).assign({bounds_name: bounds})
            attrs[bounds_attr] = bounds_name
        elif canonical.TIME_BOUNDS in out:
            out = out.drop_vars(canonical.TIME_BOUNDS)
        time = time.variable.copy(deep=False)
        time.attrs = attrs
        time.encoding = encoding
        return out.assign_coords({axis.out_name: time})

    def checks(self) -> Sequence[Check]:
        return CHECKS


def _attrs(ds: xr.Dataset, spec: VariableSpec, axis: AxisSpec) -> CheckResult:
    found = attrs_problems(ds, axis.out_name, _expected_attrs(axis))
    if axis.out_name in ds.variables:
        var = ds[axis.out_name]
        calendar = var.encoding.get("calendar", var.attrs.get("calendar"))
        if calendar not in CALENDARS:
            found.append(
                f"{axis.out_name}: calendar {calendar!r} is not one CMIP takes "
                f"({', '.join(CALENDARS)})"
            )
    return CheckResult.from_problems("time.attrs", found)


def _increasing(ds: xr.Dataset, spec: VariableSpec, axis: AxisSpec) -> CheckResult:
    if axis.out_name not in ds.variables:
        return CheckResult.failed("time.increasing", f"no variable {axis.out_name!r}")
    seconds = as_seconds(np.asarray(ds[axis.out_name].values))
    steps = np.diff(seconds)
    bad = int(np.count_nonzero(steps <= 0))
    return CheckResult.from_problems(
        "time.increasing", [f"{axis.out_name}: {bad} step(s) not increasing"] if bad else []
    )


def _bounds(ds: xr.Dataset, spec: VariableSpec, axis: AxisSpec) -> CheckResult:
    if not axis.bounds:
        return CheckResult.not_applicable("time.bounds", "the table asks for no time bounds")
    attribute, bounds = _bounds_names(axis)
    found = bounds_problems(ds, axis.out_name, bounds, attribute, TOUCH_TOLERANCE)
    if attribute != "bounds" and axis.out_name in ds.variables:
        time = ds[axis.out_name]
        if "bounds" in time.attrs or "bounds" in time.encoding:
            found.append(f"{axis.out_name}: has both {attribute} and bounds; CF allows only one")
    return CheckResult.from_problems("time.bounds", found)


def _middle(ds: xr.Dataset, spec: VariableSpec, axis: AxisSpec) -> CheckResult:
    """Each time is the middle of its bounds, where CMOR puts it (ADR 0023)."""
    name = "time.middle"
    _attribute, bounds = _bounds_names(axis)
    if not axis.bounds:
        return CheckResult.not_applicable(name, "the table asks for no time bounds")
    if axis.out_name not in ds.variables or bounds not in ds.variables:
        return CheckResult.not_applicable(name, "no time or no bounds (time.bounds says so)")
    values = np.asarray(ds[axis.out_name].values)
    edges = np.asarray(ds[bounds].values)
    if edges.shape != (*values.shape, 2):
        return CheckResult.not_applicable(name, "bounds of another shape (time.bounds says so)")
    origin = edges.flat[0]
    off = np.abs(as_seconds(values, origin) - as_seconds(edges, origin).mean(axis=1))
    bad = np.flatnonzero(off > MIDDLE_TOLERANCE)
    if not bad.size:
        return CheckResult.ok(name)
    return CheckResult.failed(
        name,
        f"{axis.out_name}: {bad.size} time(s) not in the middle of their bounds, e.g. "
        f"{values[bad[0]]} is {off[bad[0]] / 86400.0:g} days off; the reader must give the middle",
    )


def _frequency(ds: xr.Dataset, spec: VariableSpec, axis: AxisSpec) -> CheckResult:
    name = "time.frequency"
    if spec.frequency not in STEP_DAYS:
        return CheckResult.not_applicable(name, f"no step length known for {spec.frequency!r}")
    if spec.at_year_end and axis.out_name in ds.variables:
        stamps = [canonical.clock(t) for t in np.asarray(ds[axis.out_name].values).ravel()]
        if off := [t for t in stamps if t[1:] != (1, 1, 0, 0, 0)]:
            said = "{:04d}-{:02d}-{:02d} {:02d}:{:02d}:{:02d}".format(*off[0])
            return CheckResult.failed(
                name,
                f"{axis.out_name}: {len(off)} state(s) at the end of a year not stamped at 00:00 "
                f"on January 1 of the next year, e.g. {said}; the reader must stamp them there",
            )
    _attribute, bounds = _bounds_names(axis)
    bounded = axis.bounds and bounds in ds.variables
    if bounded:
        edges = as_seconds(np.asarray(ds[bounds].values))
        days = (edges[:, 1] - edges[:, 0]) / 86400.0
    elif axis.out_name in ds.variables and ds.sizes.get(axis.out_name, 0) > 1:
        days = np.diff(as_seconds(np.asarray(ds[axis.out_name].values))) / 86400.0
    else:
        return CheckResult.not_applicable(name, "a single time without bounds")
    var = ds[axis.out_name]
    calendar = var.encoding.get("calendar", var.attrs.get("calendar"))
    bad, allowed = unfit_steps(days, spec.frequency, calendar, bounded=bounded)
    problems = []
    if bad.size:
        problems.append(
            f"{bad.size} step(s) not {spec.frequency} ({allowed}), e.g. {bad[0]:g} days"
        )
    return CheckResult.from_problems(name, problems)


CHECKS = (
    Check("time.attrs", _attrs, "time coordinate attributes, units and calendar"),
    Check("time.increasing", _increasing, "times strictly increase"),
    Check("time.bounds", _bounds, "time bounds present, contain their time, and touch"),
    Check("time.middle", _middle, "each time is the middle of its bounds"),
    Check("time.frequency", _frequency, "each step is as long as the frequency says"),
)

KIND = TimeKind()
