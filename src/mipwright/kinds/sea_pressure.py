"""Kind ``sea_pressure``: the layers of water between two pressures that the table requests
(``oplayer4``, written as ``pdepth``).

CMIP7 names the layers by their pressure in bar and means the depths that go with it: 30.3 bar is
300 m. Finishing takes the canonical ``level`` (``level_kind: water_column``), which is the depth
where each layer begins, as ``layer_integrals`` gives it. Each layer ends where the next one begins,
and the lowest goes down to the sea floor. These depths have to be the requested ones; then the
requested pressures and their bounds are written, exactly (ADR 0100).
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
    attrs_problems,
    bounded_attrs,
    bounds_name,
    bounds_problems,
)
from mipwright.spec import AxisSpec, VariableSpec
from mipwright.units import conversion

BAR_PER_METRE = 1030.0 * 9.81 / 1e5  # sea water at rest; CMIP7's 30.3 bar is 300 m
TOLERANCE = 0.005  # of the pressure: 1.5 m at 300 m, and 202.5 bar for 2000 m fits


def _requested(spec: VariableSpec, axis: AxisSpec) -> tuple[np.ndarray, np.ndarray]:
    """The layers' values and their bounds in the table's units, one row for each."""
    values = np.asarray(axis.values or (), dtype="float64")
    bounds = np.asarray(axis.layer_bounds or (), dtype="float64")
    if not values.size or bounds.size != 2 * values.size:
        raise MipwrightError(
            "spec", f"{spec.name}: axis {axis.table_axis!r} lists no layers with their bounds"
        )
    return values, bounds.reshape(-1, 2)


class SeaPressure:
    """The ``sea_pressure`` kind: table axes on the pressure of the sea water, in layers."""

    name = "sea_pressure"
    canonical_dims = (canonical.LEVEL,)

    def claims(self, name: str, entry: Mapping[str, Any]) -> bool:
        return (
            entry.get("axis") == "Z"
            and entry.get("standard_name") == "sea_water_pressure_due_to_sea_water"
            and not entry.get("value")
            and bool(entry.get("requested"))
            and bool(entry.get("requested_bounds"))
        )

    def finish(self, ds: xr.Dataset, spec: VariableSpec, axis: AxisSpec) -> xr.Dataset:
        """The depths where the layers begin to the requested pressures."""
        level = ds.get(canonical.LEVEL)
        kind = None if level is None else level.attrs.get("level_kind")
        if level is None or canonical.LEVEL not in ds.dims or kind != canonical.WATER_COLUMN:
            raise MipwrightError(
                "finish",
                f"{spec.name}: needs one value for each layer of water between two pressures; use "
                "layer_integrals in the recipe",
            )
        values, bounds = _requested(spec, axis)
        to_metres = conversion(level.attrs["units"], "m", layer="finish", what=f"{spec.name} level")
        to_axis = conversion("bar", axis.units or "bar", layer="finish", what=spec.name)
        metres = np.asarray(to_metres.apply(level).values, dtype="float64")
        wanted = bounds[:, 0] / (to_axis.scale * BAR_PER_METRE)
        if metres.shape != wanted.shape or np.any(np.abs(metres - wanted) > TOLERANCE * wanted):
            raise MipwrightError(
                "finish",
                f"{spec.name}: the layers begin at {_listed(metres)} m, and CMIP asks for layers "
                f"that begin at {_listed(bounds[:, 0])} {axis.units}, about {_listed(wanted)} m",
            )
        out = ds.drop_vars(canonical.LEVEL).rename({canonical.LEVEL: axis.out_name})
        out = out.assign_coords(
            {axis.out_name: xr.Variable(axis.out_name, values, bounded_attrs(axis))}
        )
        if axis.bounds:
            out = out.assign({bounds_name(axis): ((axis.out_name, BNDS), bounds)})
        return out

    def checks(self) -> Sequence[Check]:
        return CHECKS


def _listed(numbers: np.ndarray) -> str:
    return ", ".join(f"{n:.4g}" for n in numbers)


def _attrs(ds: xr.Dataset, spec: VariableSpec, axis: AxisSpec) -> CheckResult:
    return CheckResult.from_problems(
        "sea_pressure.attrs", attrs_problems(ds, axis.out_name, bounded_attrs(axis))
    )


def _values(ds: xr.Dataset, spec: VariableSpec, axis: AxisSpec) -> CheckResult:
    name = "sea_pressure.values"
    values, bounds = _requested(spec, axis)
    wanted = {axis.out_name: values} | ({bounds_name(axis): bounds} if axis.bounds else {})
    found = []
    for what, want in wanted.items():
        if what not in ds.variables:
            found.append(f"no variable {what!r}")
        elif not np.array_equal(np.asarray(ds[what].values, dtype="float64"), want):
            found.append(f"{what}: not what the table asks for")
    return CheckResult.from_problems(name, found)


def _bounds(ds: xr.Dataset, spec: VariableSpec, axis: AxisSpec) -> CheckResult:
    found = bounds_problems(ds, axis.out_name, bounds_name(axis)) if axis.bounds else []
    return CheckResult.from_problems("sea_pressure.bounds", found)


CHECKS = (
    Check("sea_pressure.attrs", _attrs, "sea water pressure coordinate attributes"),
    Check("sea_pressure.values", _values, "exactly the requested layers, in order"),
    Check("sea_pressure.bounds", _bounds, "layer bounds present, contain, and touch"),
)

KIND = SeaPressure()
