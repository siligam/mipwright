"""The ``openifs_fixed`` grid provider: a field that OpenIFS writes every month although it never
changes, such as the height of the surface, for CMIP's fixed outputs.

The grid's ``path``, given in the run file, is one of the files with the field, of any year. The
grid's one field has the name of the variable in the file. Its values have to be the same at every
time in the file; one that changes is refused, because a fixed output can't say so.

The land-sea mask on the regular grid is interpolated by XIOS, which makes it a little more than 1
in some cells. A share can't be, so up to ``ROUNDED`` more is set to 1, and anything else is
refused.
"""

from pathlib import Path

import numpy as np
import xarray as xr

from awiesm3.openifs_cells import native_cells, regular_cells
from mipwright import canonical
from mipwright.errors import MipwrightError
from mipwright.model import Geometry, Grid

TIME = "time_counter"
SHARES = ("lsm",)
ROUNDED = 1e-3


class OpenifsFixed:
    """Registered as ``openifs_fixed`` under ``mipwright.grids``."""

    name = "openifs_fixed"

    def geometry(self, grid: Grid, sample: xr.Dataset | None) -> Geometry:
        """The cells in the file at the grid's ``path``, and its field."""
        [name] = grid.fields
        native = grid.layout == "unstructured"
        if not grid.path:
            raise MipwrightError(
                "edge",
                f"grid {grid.name!r}: the run file doesn't say where {name} is; add "
                f"input.grids: {{{grid.name}: <an OpenIFS file with {name}>}}",
            )
        try:
            with xr.open_dataset(Path(grid.path), decode_times=False) as raw:
                read = native_cells if native else regular_cells
                coords, _ = read(raw, grid)
                dims = (canonical.CELL,) if native else (canonical.LAT, canonical.LON)
                field = xr.Variable(dims, *constant(raw, name, str(grid.path)))
        except (OSError, ValueError) as err:
            raise MipwrightError(
                "model", f"grid {grid.name!r}: can't read {grid.path}: {err}"
            ) from err
        fields = xr.Dataset({name: field}, coords.coords)
        return Geometry(layout=grid.layout, coords=coords, fields=fields)


def constant(raw: xr.Dataset, name: str, where: str) -> tuple[np.ndarray, dict[str, str]]:
    """The values of ``name`` at any time, as they are the same at all of them, and its units."""
    if name not in raw or raw[name].dims[:1] != (TIME,) or not raw[name].attrs.get("units"):
        raise MipwrightError("model", f"{where}: no {name} with a time and units")
    values = raw[name].values
    if changed := int(np.count_nonzero((values != values[:1]).any(axis=0))):
        raise MipwrightError(
            "model",
            f"{where}: {name} changes in time in {changed} cell(s) or has none there, so it is "
            "not a fixed field",
        )
    first = canonical.as_float64(values[0])
    if name in SHARES:
        low, high = float(first.min()), float(first.max())
        if low < 0 or high > 1 + ROUNDED:
            raise MipwrightError("model", f"{where}: {name} is a share, from {low:g} to {high:g}")
        first = first.clip(max=1.0)
    return first, {"units": str(raw[name].attrs["units"])}


OPENIFS_FIXED = OpenifsFixed()
