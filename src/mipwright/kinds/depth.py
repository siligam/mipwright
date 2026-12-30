"""Kind ``depth``: depth on the model's own levels, in the ocean (``olevel`` -> ``depth_coord``,
written as ``lev``) and in the soil (``sdepth``, written as ``depth``).

Finishing takes the canonical ``level`` (``level_kind: depth``), converts it to the table's
units, writes it positive down and increasing, and keeps every level the data has: the table
requests no values. Bounds come from the canonical ``level_bounds`` (a grid provider or reader
gives them, e.g. from FESOM's layer interfaces). They are never made up, because mid-points
alone don't fix where a layer ends. Values at the edges of the layers (``level_at: edges``) are
refused: the recipe brings them into the layers (``layer_mean``).
"""

from collections.abc import Mapping, Sequence
from functools import partial
from typing import Any

import numpy as np
import xarray as xr

from mipwright import canonical
from mipwright.errors import MipwrightError
from mipwright.findings import CheckResult
from mipwright.kinds import (
    BNDS,
    Check,
    as_float64,
    attrs_problems,
    bounded_attrs,
    bounds_name,
    bounds_problems,
)
from mipwright.spec import AxisSpec, VariableSpec
from mipwright.units import conversion


class Layers:
    """Table axes on the layers that the data has, with no requested values: what ``depth`` and
    ``density`` have in common. ``offset`` is added to the data's levels, in the table's units."""

    name: str
    standard_name: str
    out_names: tuple[str, ...]
    level_kind: str
    offset = 0.0
    canonical_dims = (canonical.LEVEL,)

    def claims(self, name: str, entry: Mapping[str, Any]) -> bool:
        return (
            entry.get("axis") == "Z"
            and entry.get("standard_name") == self.standard_name
            and entry.get("out_name") in self.out_names
            and not entry.get("value")
            and not entry.get("requested")
        )

    def finish(self, ds: xr.Dataset, spec: VariableSpec, axis: AxisSpec) -> xr.Dataset:
        """Canonical ``level`` (and ``level_bounds``) to the output axis."""
        level = ds.get(canonical.LEVEL)
        if level is None or canonical.LEVEL not in ds.dims:
            raise MipwrightError(
                "finish", f"{spec.name}: needs {self.name} levels; the data has none"
            )
        kind = level.attrs.get("level_kind")
        if kind != self.level_kind:
            raise MipwrightError(
                "finish",
                f"{spec.name}: needs {self.name} levels; the data's level_kind is {kind!r}",
            )
        if canonical.on_edges(ds):
            raise MipwrightError(
                "finish",
                f"{spec.name}: the data is at the edges of the layers, and CMIP asks for a value "
                "in each layer; use layer_mean in the recipe",
            )
        convert = conversion(
            level.attrs["units"],
            axis.units or level.attrs["units"],
            layer="finish",
            what=f"{spec.name} level",
        )
        sign = self.sign(level)

        def converted(levels: xr.DataArray) -> np.ndarray:
            values = convert.apply(levels.copy(data=as_float64(levels.values))).values
            return sign * values + self.offset

        out = ds.assign_coords({canonical.LEVEL: converted(level)}).sortby(canonical.LEVEL)
        has_bounds = canonical.LEVEL_BOUNDS in out
        if axis.bounds and not has_bounds:
            raise MipwrightError(
                "finish",
                f"{spec.name}: the table asks for {self.name} bounds and the data has no "
                "level_bounds; the grid provider (or reader) must provide them",
            )
        values = np.asarray(out[canonical.LEVEL].values)
        out = out.drop_vars(canonical.LEVEL).rename({canonical.LEVEL: axis.out_name})
        if has_bounds:
            edges = np.sort(converted(out[canonical.LEVEL_BOUNDS]), axis=1)
            out = out.drop_vars(canonical.LEVEL_BOUNDS)
            if axis.bounds:
                out = out.assign({bounds_name(axis): ((axis.out_name, BNDS), edges)})
        return out.assign_coords(
            {axis.out_name: xr.Variable(axis.out_name, values, bounded_attrs(axis))}
        )

    def sign(self, level: xr.DataArray) -> float:
        """What turns the data's levels into ones that increase downward."""
        return -1.0 if level.attrs.get("positive") == "up" else 1.0

    def checks(self) -> Sequence[Check]:
        name = self.name
        return (
            Check(f"{name}.attrs", partial(_attrs, name), f"{name} coordinate attributes"),
            Check(
                f"{name}.values",
                partial(_values, name),
                f"{name} 1-D, increasing, bounds in the valid range",
            ),
            Check(
                f"{name}.bounds",
                partial(_bounds, name),
                f"{name} bounds present, contain, and touch",
            ),
        )


class Depth(Layers):
    """The ``depth`` kind: table axes on depth with no requested values."""

    name = "depth"
    standard_name = "depth"
    out_names = ("lev", "depth")
    level_kind = "depth"


def _attrs(kind: str, ds: xr.Dataset, spec: VariableSpec, axis: AxisSpec) -> CheckResult:
    return CheckResult.from_problems(
        f"{kind}.attrs", attrs_problems(ds, axis.out_name, bounded_attrs(axis))
    )


def _values(kind: str, ds: xr.Dataset, spec: VariableSpec, axis: AxisSpec) -> CheckResult:
    name = f"{kind}.values"
    if axis.out_name not in ds.variables:
        return CheckResult.failed(name, f"no variable {axis.out_name!r}")
    found = []
    values = np.asarray(ds[axis.out_name].values, dtype="float64")
    if ds[axis.out_name].dims != (axis.out_name,):
        found.append(f"{axis.out_name}: dimensions {ds[axis.out_name].dims}, expected 1-D")
    if values.size > 1 and not np.all(np.diff(values) > 0):
        found.append(f"{axis.out_name}: not strictly increasing")
    checked = [(axis.out_name, values)]
    if axis.bounds and bounds_name(axis) in ds.variables:
        checked.append((bounds_name(axis), np.asarray(ds[bounds_name(axis)].values)))
    low, high = axis.attrs.get("valid_min"), axis.attrs.get("valid_max")
    for what, v in checked:
        if low is not None and v.min() < float(low):
            found.append(f"{what}: {v.min():g} below {low}")
        if high is not None and v.max() > float(high):
            found.append(f"{what}: {v.max():g} above {high}")
    return CheckResult.from_problems(name, found)


def _bounds(kind: str, ds: xr.Dataset, spec: VariableSpec, axis: AxisSpec) -> CheckResult:
    found = bounds_problems(ds, axis.out_name, bounds_name(axis)) if axis.bounds else []
    return CheckResult.from_problems(f"{kind}.bounds", found)


KIND = Depth()
