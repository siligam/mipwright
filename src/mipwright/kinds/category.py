"""Kind ``category``: a list of names instead of numbers (``landuse``, ``soilpools``, ``basin``).

The names come with the data, in the canonical coordinate ``category``. Where the table lists the
names it wants, they are matched by name and written in the table's order, and both a missing one
and one the table doesn't know are errors. Where it lists none (``modelvegtype``), the data's own
names are written, in their order.

In the file, the dimension has the table's name and no variable of its own. The names are in the
character variable ``sector``, on the dimension and ``strlen``, and the data variable lists it in
``coordinates``. That is how CMOR writes it, and the tables' cell methods refer to it (``area:
time: mean where sector``). They are held as ASCII bytes, for the reason ``scalar`` gives.
"""

from collections.abc import Mapping, Sequence
from typing import Any

import numpy as np
import xarray as xr

from mipwright import canonical
from mipwright.errors import MipwrightError
from mipwright.findings import CheckResult
from mipwright.kinds import STRLEN, Check, attrs_problems, coordinate_attrs
from mipwright.spec import AxisSpec, VariableSpec

SECTOR = "sector"
"""The variable that holds the names in the file, whatever the axis is called."""


class Category:
    """The ``category`` kind: every table axis of text, except single values and lines across a
    strait. Basins are taken (ADR 0086)."""

    name = "category"
    canonical_dims = (canonical.CATEGORY,)

    def claims(self, name: str, entry: Mapping[str, Any]) -> bool:
        return (
            entry.get("type") == "character"
            and not entry.get("value")
            and (name == "basin" or entry.get("standard_name") != "region")
        )

    def finish(self, ds: xr.Dataset, spec: VariableSpec, axis: AxisSpec) -> xr.Dataset:
        """The canonical ``category`` to the output axis, in the table's order if it has one."""
        if canonical.CATEGORY not in ds.dims:
            raise MipwrightError(
                "finish", f"{spec.name}: needs categories ({axis.table_axis}); the data has none"
            )
        have = [str(n) for n in ds[canonical.CATEGORY].values]
        names = [str(v) for v in axis.values] if axis.values else have
        problems = [f"the data has no {n!r}" for n in names if n not in have]
        problems += [f"the table has no {n!r}" for n in have if n not in names]
        problems += [f"{n!r} is not plain ASCII" for n in have if not n.isascii()]
        if problems:
            raise MipwrightError(
                "finish",
                f"{spec.name}: the categories don't fit {axis.table_axis!r}",
                tuple(problems),
            )
        if names != have:
            ds = ds.isel({canonical.CATEGORY: [have.index(n) for n in names]})
        ds = ds.drop_vars(canonical.CATEGORY).rename({canonical.CATEGORY: axis.out_name})
        text = np.array([n.encode("ascii") for n in names])
        coordinate = xr.Variable(axis.out_name, text, coordinate_attrs(axis))
        coordinate.encoding = {"dtype": "S1", "char_dim_name": STRLEN}
        return ds.assign_coords({SECTOR: coordinate})

    def checks(self) -> Sequence[Check]:
        return CHECKS


def _names(ds: xr.Dataset, spec: VariableSpec, axis: AxisSpec) -> CheckResult:
    name = "category.names"
    if SECTOR not in ds.variables:
        return CheckResult.failed(name, f"no variable {SECTOR!r}")
    var = ds[SECTOR]
    if var.dims != (axis.out_name,) or var.dtype.kind != "S":
        return CheckResult.failed(
            name, f"{SECTOR}: {var.dtype} on {var.dims}, expected text on ({axis.out_name},)"
        )
    have = [n.decode("ascii", errors="replace") for n in var.values.tolist()]
    found = []
    if axis.values and have != list(axis.values):
        found.append(f"{SECTOR}: {', '.join(have)}; expected {', '.join(map(str, axis.values))}")
    if not all(have) or len(set(have)) != len(have):
        found.append(f"{SECTOR}: a name is empty or there twice: {', '.join(map(repr, have))}")
    if axis.out_name in ds.variables:
        found.append(f"{axis.out_name}: a variable of its own; the names belong in {SECTOR}")
    return CheckResult.from_problems(
        name, found + attrs_problems(ds, SECTOR, coordinate_attrs(axis))
    )


CHECKS = (
    Check("category.names", _names, "exactly the table's names, in its order, with attributes"),
)

KIND = Category()
