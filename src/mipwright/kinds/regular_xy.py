"""Kind ``regular_xy``: the horizontal plane as 1-D ``lat`` and ``lon``.

Finishing reads float32 coordinates by their decimals (``as_float64``), puts longitudes in
[0, 360), sorts both axes increasing, writes them as doubles and
adds bounds halfway between neighbours. A latitude row next to a pole reaches the pole, so the
rows of a Gaussian grid cover the sphere too. The grid chooses this kind, so it claims no table
axis.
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
    as_float64,
    attrs_problems,
    bounds_problems,
    coordinate_attrs,
    lat_lon_parts,
    wrapped,
)
from mipwright.spec import AxisSpec, VariableSpec

FULL_CIRCLE = 360.0
SPAN_TOLERANCE = 1e-3
"""Degrees over a full circle that rounded coordinates (float32, few decimals) may add up to."""
SPACING_TOLERANCE = 0.05
"""Part of a row spacing that rounded latitudes may be off (two decimals at 1/3 degree: 0.03). The
first row of a Gaussian grid is at most 0.78 of a spacing from the pole, so it stays next to it."""


def edges(centres: np.ndarray, low: float | None = None, high: float | None = None) -> np.ndarray:
    """Bounds (n, 2) halfway between centres, the outer ones extrapolated. With a ``low`` or
    ``high`` limit (a pole), an outer cell whose centre is less than one spacing from it ends
    there: no further row fits between them.

    >>> edges(np.array([-45.0, 45.0]), -90, 90).tolist()
    [[-90.0, 0.0], [0.0, 90.0]]
    >>> edges(np.array([40.0, 50.0, 60.0]), -90, 90).tolist()  # a region stays one
    [[35.0, 45.0], [45.0, 55.0], [55.0, 65.0]]
    """
    if centres.size == 1:
        raise MipwrightError("finish", "can't derive bounds for a single grid point")
    mid = (centres[1:] + centres[:-1]) / 2
    first = centres[0] - (mid[0] - centres[0])
    last = centres[-1] + (centres[-1] - mid[-1])
    # rounded centres: a row exactly one spacing from the pole is not next to it
    if low is not None and centres[0] - low < (centres[1] - centres[0]) * (1 - SPACING_TOLERANCE):
        first = low
    if high is not None and high - centres[-1] < (centres[-1] - centres[-2]) * (
        1 - SPACING_TOLERANCE
    ):
        last = high
    cuts = np.concatenate([[first], mid, [last]])
    return np.stack([cuts[:-1], cuts[1:]], axis=1)


def crosses_zero(lon: np.ndarray) -> bool:
    """Whether sorted longitudes in [0, 360) are a region across 0 E: such a region has one wide
    gap, and here it is between two neighbours and not around the end of the axis.

    >>> crosses_zero(np.array([0.0, 5.0, 350.0, 355.0])), crosses_zero(np.array([10.0, 15.0, 20.0]))
    (True, False)
    """
    if lon.size < 2:
        return False
    gaps = np.append(np.diff(lon), lon[0] + FULL_CIRCLE - lon[-1])
    second, widest = np.sort(gaps)[-2:]
    return bool(widest > 2 * second and gaps.argmax() < lon.size - 1)


class RegularXY:
    """The ``regular_xy`` kind."""

    name = "regular_xy"
    canonical_dims = (canonical.LAT, canonical.LON)

    def claims(self, name: str, entry: Mapping[str, Any]) -> bool:
        return False

    def finish(self, ds: xr.Dataset, spec: VariableSpec, axis: AxisSpec) -> xr.Dataset:
        """Canonical ``lat``/``lon`` to the output coordinates with bounds."""
        lat_spec, lon_spec = lat_lon_parts(spec, axis)
        missing = [d for d in self.canonical_dims if d not in ds.dims]
        if missing:
            raise MipwrightError(
                "finish", f"{spec.name}: regular_xy needs dimensions lat and lon; missing {missing}"
            )
        lat = as_float64(np.asarray(ds[canonical.LAT].values))
        lon = wrapped(as_float64(np.asarray(ds[canonical.LON].values)))
        out = ds.assign_coords({canonical.LAT: lat, canonical.LON: lon})
        out = out.sortby([canonical.LAT, canonical.LON])
        out = out.rename(
            {
                d: s.out_name
                for d, s in zip(self.canonical_dims, (lat_spec, lon_spec), strict=True)
                if d != s.out_name
            }
        )
        coords = {}
        for part, limits in ((lat_spec, (-90.0, 90.0)), (lon_spec, (None, None))):
            values = np.asarray(out[part.out_name].values, dtype="float64")
            bounds_name = f"{part.out_name}_bnds"
            attrs = coordinate_attrs(part)
            if part.bounds:
                attrs["bounds"] = bounds_name
                out = out.assign({bounds_name: ((part.out_name, BNDS), edges(values, *limits))})
            coords[part.out_name] = xr.Variable(part.out_name, values, attrs)
        return out.assign_coords(coords)

    def checks(self) -> Sequence[Check]:
        return CHECKS


def _attrs(ds: xr.Dataset, spec: VariableSpec, axis: AxisSpec) -> CheckResult:
    found = []
    for part in lat_lon_parts(spec, axis):
        expected = coordinate_attrs(part)
        if part.bounds:
            expected["bounds"] = f"{part.out_name}_bnds"
        found += attrs_problems(ds, part.out_name, expected)
    return CheckResult.from_problems("regular_xy.attrs", found)


def _values(ds: xr.Dataset, spec: VariableSpec, axis: AxisSpec) -> CheckResult:
    found = []
    for part in lat_lon_parts(spec, axis):
        if part.out_name not in ds.variables:
            found.append(f"no variable {part.out_name!r}")
            continue
        values = np.asarray(ds[part.out_name].values)
        if ds[part.out_name].dims != (part.out_name,):
            found.append(f"{part.out_name}: dimensions {ds[part.out_name].dims}, expected 1-D")
        if values.size > 1 and not np.all(np.diff(values) > 0):
            found.append(f"{part.out_name}: not strictly increasing")
        low, high = part.attrs.get("valid_min"), part.attrs.get("valid_max")
        if low is not None and values.min() < float(low):
            found.append(f"{part.out_name}: {values.min():g} below {low}")
        if high is not None and values.max() > float(high):
            found.append(f"{part.out_name}: {values.max():g} above {high}")
    return CheckResult.from_problems("regular_xy.values", found)


def _bounds(ds: xr.Dataset, spec: VariableSpec, axis: AxisSpec) -> CheckResult:
    found = []
    for part in lat_lon_parts(spec, axis):
        if part.bounds:
            found += bounds_problems(ds, part.out_name, f"{part.out_name}_bnds")
    lon = lat_lon_parts(spec, axis)[1]
    if lon.bounds and f"{lon.out_name}_bnds" in ds.variables:
        cells = np.asarray(ds[f"{lon.out_name}_bnds"].values)
        span = float(cells.max() - cells.min())
        if span > FULL_CIRCLE + SPAN_TOLERANCE:
            found.append(f"{lon.out_name}_bnds: cells span {span:g} degrees, more than a circle")
    if lon.bounds and lon.out_name in ds.variables:
        values = np.asarray(ds[lon.out_name].values)
        if crosses_zero(values):
            wide = np.diff(values).max()
            found.append(
                f"{lon.out_name}: a region across 0 E, whose {wide:g} degree gap the bounds of its "
                "neighbours would fill"
            )
    return CheckResult.from_problems("regular_xy.bounds", found)


CHECKS = (
    Check("regular_xy.attrs", _attrs, "lat and lon attributes"),
    Check("regular_xy.values", _values, "lat and lon 1-D, increasing, in their valid range"),
    Check(
        "regular_xy.bounds",
        _bounds,
        "lat and lon bounds present, contain, touch; lon within a circle and not across 0 E",
    ),
)

KIND = RegularXY()
