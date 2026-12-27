"""The ``openifs_cells`` grid provider: the cells of OpenIFS's native grid, for data on that grid
whose own files don't have them.

LPJ-GUESS runs on OpenIFS's cells and writes only the centres of those with land. XIOS writes every
native grid file with the centres and the 4 corners of all cells, so any one of them has what is
missing. The grid's ``path``, given in the run file, says which one to take.
"""

from pathlib import Path

import xarray as xr

from mipwright import canonical
from mipwright.errors import MipwrightError
from mipwright.model import Geometry, Grid

NAMES = {
    canonical.LAT: "lat",
    canonical.LON: "lon",
    canonical.VERTICES[0]: "bounds_lat",
    canonical.VERTICES[1]: "bounds_lon",
}
DIMS = {canonical.LAT: ("cell",), canonical.LON: ("cell",)}


class OpenifsCells:
    """Registered as ``openifs_cells`` under ``mipwright.grids``."""

    name = "openifs_cells"

    def geometry(self, grid: Grid, sample: xr.Dataset | None) -> Geometry:
        """The centres and corners in the file at the grid's ``path``."""
        if not grid.path:
            raise MipwrightError(
                "edge",
                f"grid {grid.name!r}: the run file doesn't say where its cells are; add "
                f"input.grids: {{{grid.name}: <an OpenIFS file on the native grid>}}",
            )
        try:
            with xr.open_dataset(Path(grid.path), decode_times=False) as raw:
                wrong = [
                    f"{theirs}{raw[theirs].dims}" if theirs in raw.variables else f"no {theirs}"
                    for ours, theirs in NAMES.items()
                    if theirs not in raw.variables
                    or raw[theirs].dims != DIMS.get(ours, ("cell", "nvertex"))
                ]
                if wrong:
                    raise MipwrightError(
                        "model",
                        f"grid {grid.name!r}: {grid.path} is not on OpenIFS's native grid "
                        f"({', '.join(wrong)})",
                    )
                coords = {
                    ours: (
                        DIMS.get(ours, (canonical.CELL, canonical.VERTEX)),
                        raw[theirs].values.astype("float64"),
                    )
                    for ours, theirs in NAMES.items()
                }
        except (OSError, ValueError) as err:
            raise MipwrightError(
                "model", f"grid {grid.name!r}: can't read {grid.path}: {err}"
            ) from err
        return Geometry(layout=grid.layout, coords=xr.Dataset(coords=coords))


OPENIFS_CELLS = OpenifsCells()
