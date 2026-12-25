"""Kind ``pressure``: pressure levels the table requests (``plev19``...).

Finishing takes the canonical ``level`` (``level_kind: pressure``), converts it to the table's
units, picks the level nearest to each requested one (within the table's tolerance) in the
requested order, and writes exactly the requested values. Requested levels the data doesn't have,
or has two of that are equally close, are an error that lists them all.
"""

from collections.abc import Mapping, Sequence
from typing import Any

import numpy as np
import xarray as xr

from mipwright import canonical
from mipwright.errors import MipwrightError
from mipwright.findings import CheckResult
from mipwright.kinds import Check, attrs_problems, coordinate_attrs
from mipwright.spec import AxisSpec, VariableSpec
from mipwright.units import conversion

DEFAULT_TOLERANCE = 1e-3  # in the axis units, when the table gives none


def _tolerance(axis: AxisSpec) -> float:
    return float(axis.attrs.get("tolerance") or DEFAULT_TOLERANCE)


def _requested(spec: VariableSpec, axis: AxisSpec) -> np.ndarray:
    if not axis.values:
        raise MipwrightError(
            "spec", f"{spec.name}: pressure axis {axis.table_axis!r} lists no levels"
        )
    return np.asarray(axis.values, dtype="float64")


class Pressure:
    """The ``pressure`` kind: table axes on air pressure with requested values."""

    name = "pressure"
    canonical_dims = (canonical.LEVEL,)

    def claims(self, name: str, entry: Mapping[str, Any]) -> bool:
        return (
            entry.get("axis") == "Z"
            and entry.get("standard_name") == "air_pressure"
            and not entry.get("value")
        )

    def finish(self, ds: xr.Dataset, spec: VariableSpec, axis: AxisSpec) -> xr.Dataset:
        """Canonical pressure ``level`` to the requested levels, by value."""
        level = ds.get(canonical.LEVEL)
        if level is None or canonical.LEVEL not in ds.dims:
            raise MipwrightError("finish", f"{spec.name}: needs pressure levels; the data has none")
        if level.attrs.get("level_kind") != "pressure":
            raise MipwrightError(
                "finish",
                f"{spec.name}: needs pressure levels; the data's level_kind is "
                f"{level.attrs.get('level_kind')!r}",
            )
        convert = conversion(
            level.attrs["units"], axis.units or "Pa", layer="finish", what=f"{spec.name} level"
        )
        have = np.asarray(convert.apply(level).values, dtype="float64")
        want = _requested(spec, axis)
        tolerance = _tolerance(axis)
        picks, missing, unclear = [], [], []
        for value in want:
            off = np.abs(have - value)
            close = np.flatnonzero(off <= tolerance)
            if not close.size:
                missing.append(f"{value:g}")
                continue
            nearest = close[off[close] <= off[close].min() + 1e-9]
            if nearest.size > 1:
                unclear.append(f"{value:g}")
            picks.append(int(nearest[0]))
        problems = [
            f"{len(levels)} requested level(s) {what} ({axis.units}): {', '.join(levels)}"
            for what, levels in (
                ("not in the data", missing),
                ("with two equally close in the data", unclear),
            )
            if levels
        ]
        if problems:
            raise MipwrightError("finish", f"{spec.name}: {'; '.join(problems)}")
        out = ds.isel({canonical.LEVEL: picks})
        out = out.drop_vars([canonical.LEVEL_BOUNDS], errors="ignore")
        out = out.drop_vars(canonical.LEVEL).rename({canonical.LEVEL: axis.out_name})
        return out.assign_coords(
            {axis.out_name: xr.Variable(axis.out_name, want, coordinate_attrs(axis))}
        )

    def checks(self) -> Sequence[Check]:
        return CHECKS


def _attrs(ds: xr.Dataset, spec: VariableSpec, axis: AxisSpec) -> CheckResult:
    return CheckResult.from_problems(
        "pressure.attrs", attrs_problems(ds, axis.out_name, coordinate_attrs(axis))
    )


def _values(ds: xr.Dataset, spec: VariableSpec, axis: AxisSpec) -> CheckResult:
    name = "pressure.values"
    if axis.out_name not in ds.variables:
        return CheckResult.failed(name, f"no variable {axis.out_name!r}")
    have = np.asarray(ds[axis.out_name].values, dtype="float64")
    want = _requested(spec, axis)
    if have.shape != want.shape:
        return CheckResult.failed(name, f"{have.size} levels, the table asks for {want.size}")
    off = np.flatnonzero(np.abs(have - want) > _tolerance(axis))
    return CheckResult.from_problems(
        name, [f"level {i}: {have[i]:g}, expected {want[i]:g}" for i in off]
    )


CHECKS = (
    Check("pressure.attrs", _attrs, "pressure coordinate attributes"),
    Check("pressure.values", _values, "exactly the requested levels, in order"),
)

KIND = Pressure()
