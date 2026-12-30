"""Kind ``latitude``: a latitude without a longitude, for a value on each circle of latitude.

The canonical ``lat`` is the only horizontal dimension of such a result: a transport across each
latitude (ADR 0086), a mean around the globe. It is finished as the latitude of a regular grid is:
increasing, in double precision, with bounds halfway between neighbours and at the poles.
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
    bounded_attrs,
    bounds_name,
    bounds_problems,
)
from mipwright.kinds.regular_xy import edges
from mipwright.spec import AxisSpec, VariableSpec


class Latitude:
    """The ``latitude`` kind. The compiler asks for it only where there is no longitude."""

    name = "latitude"
    canonical_dims = (canonical.LAT,)

    def claims(self, name: str, entry: Mapping[str, Any]) -> bool:
        return entry.get("axis") == "Y" and entry.get("standard_name") == "latitude"

    def finish(self, ds: xr.Dataset, spec: VariableSpec, axis: AxisSpec) -> xr.Dataset:
        """Canonical ``lat`` to the output coordinate with bounds."""
        if canonical.LAT not in ds.dims:
            raise MipwrightError("finish", f"{spec.name}: needs latitudes; the data has none")
        lat = as_float64(np.asarray(ds[canonical.LAT].values))
        out = ds.assign_coords({canonical.LAT: lat}).sortby(canonical.LAT)
        if axis.out_name != canonical.LAT:
            out = out.rename({canonical.LAT: axis.out_name})
        values = np.asarray(out[axis.out_name].values)
        if axis.bounds:
            cells = edges(values, -90.0, 90.0)
            out = out.assign({bounds_name(axis): ((axis.out_name, BNDS), cells)})
        return out.assign_coords(
            {axis.out_name: xr.Variable(axis.out_name, values, bounded_attrs(axis))}
        )

    def checks(self) -> Sequence[Check]:
        return CHECKS


def _attrs(ds: xr.Dataset, spec: VariableSpec, axis: AxisSpec) -> CheckResult:
    return CheckResult.from_problems(
        "latitude.attrs", attrs_problems(ds, axis.out_name, bounded_attrs(axis))
    )


def _values(ds: xr.Dataset, spec: VariableSpec, axis: AxisSpec) -> CheckResult:
    name = "latitude.values"
    if axis.out_name not in ds.variables:
        return CheckResult.failed(name, f"no variable {axis.out_name!r}")
    var = ds[axis.out_name]
    if var.dims != (axis.out_name,):
        return CheckResult.failed(name, f"{axis.out_name}: dimensions {var.dims}, expected 1-D")
    values, found = np.asarray(var.values), []
    if not np.all(np.diff(values) > 0):
        found.append(f"{axis.out_name}: not strictly increasing")
    if not np.all(np.abs(values) <= 90):
        found.append(
            f"{axis.out_name}: {values.min():g} to {values.max():g}, not within 90 degrees"
        )
    if axis.bounds:
        found += bounds_problems(ds, axis.out_name, bounds_name(axis))
    return CheckResult.from_problems(name, found)


CHECKS = (
    Check("latitude.attrs", _attrs, "the latitude's attributes"),
    Check("latitude.values", _values, "1-D, increasing, within 90 degrees; bounds that touch"),
)

KIND = Latitude()
