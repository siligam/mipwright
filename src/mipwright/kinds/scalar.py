"""Kind ``scalar``: a table axis with one value (``height2m``, ``p850``), written as a scalar
coordinate. It adds no dimension; the variable lists it in ``coordinates`` when written.

A value that stands for a layer (``olayer300m``: 150 m, for 0 to 300 m) has bounds in the table.
They are written as ``<name>_bnds``, in the table's order (ADR 0028).

A character axis (``osurf``: ``seasurface = "ocean_surface_layer"``) holds text. It stays a
scalar in the dataset and is written as a character array on one ``strlen`` dimension, the
form CMOR writes and the CMIP7 checker expects. It is held as ASCII bytes: text held as
unicode would be written with ``_Encoding``, which netCDF4 reads back as one string, not a
character array, and the checker can't read that.
"""

from collections.abc import Mapping, Sequence
from typing import Any

import numpy as np
import xarray as xr

from mipwright.errors import MipwrightError
from mipwright.findings import CheckResult
from mipwright.kinds import BNDS, STRLEN, Check, attrs_problems, bounded_attrs, bounds_name
from mipwright.spec import AxisSpec, VariableSpec


class Scalar:
    """The ``scalar`` kind: every table axis that has a ``value``."""

    name = "scalar"
    canonical_dims = ()

    def claims(self, name: str, entry: Mapping[str, Any]) -> bool:
        return bool(entry.get("value"))

    def finish(self, ds: xr.Dataset, spec: VariableSpec, axis: AxisSpec) -> xr.Dataset:
        """Add the scalar coordinate with the table's value, and its bounds if it has them."""
        if axis.value is None:
            raise MipwrightError(
                "spec", f"{spec.name}: scalar axis {axis.table_axis!r} has no value"
            )
        if axis.out_name in ds.dims:
            raise MipwrightError(
                "finish", f"{spec.name}: {axis.out_name!r} is a dimension, the table wants a scalar"
            )
        if axis.bounds:
            if axis.bounds_values is None:
                raise MipwrightError(
                    "spec",
                    f"{spec.name}: scalar axis {axis.table_axis!r} must have bounds, and the "
                    "table gives no values for them",
                )
            ds = ds.assign({bounds_name(axis): (BNDS, np.array(axis.bounds_values, "float64"))})
        if isinstance(axis.value, str):
            value = xr.Variable((), np.bytes_(axis.value.encode("ascii")), bounded_attrs(axis))
            value.encoding = {"dtype": "S1", "char_dim_name": STRLEN}
        else:
            value = xr.Variable((), np.float64(axis.value), bounded_attrs(axis))
        return ds.assign_coords({axis.out_name: value})

    def checks(self) -> Sequence[Check]:
        return CHECKS


def _scalar(ds: xr.Dataset, spec: VariableSpec, axis: AxisSpec) -> CheckResult:
    name = "scalar.value"
    if axis.out_name not in ds.variables:
        return CheckResult.failed(name, f"no variable {axis.out_name!r}")
    var = ds[axis.out_name]
    if var.ndim != 0:
        return CheckResult.failed(name, f"{axis.out_name}: has dimensions {var.dims}")
    found = []
    if isinstance(axis.value, str):
        text = _text(var.values.item())
        if text != axis.value:
            found.append(f"{axis.out_name}: {text!r}, expected {axis.value!r}")
    elif axis.value is not None and float(var.values) != axis.value:
        found.append(f"{axis.out_name}: {float(var.values):g}, expected {axis.value:g}")
    if axis.bounds:
        bounds = bounds_name(axis)
        have = np.asarray(ds[bounds].values).tolist() if bounds in ds.variables else None
        if have != list(axis.bounds_values or ()):
            found.append(f"{bounds}: {have}, expected {list(axis.bounds_values or ())}")
    return CheckResult.from_problems(
        name, found + attrs_problems(ds, axis.out_name, bounded_attrs(axis))
    )


def _text(value: object) -> str:
    return value.decode("ascii", errors="replace") if isinstance(value, bytes) else str(value)


CHECKS = (
    Check(
        "scalar.value", _scalar, "scalar coordinate with the table's value, bounds and attributes"
    ),
)

KIND = Scalar()
