"""The ``lpj_guess_soil`` grid provider: LPJ-GUESS's soil layers on OpenIFS's cells, for the fixed
output with their thickness.

The soil layers are only in the headers of the tables that have a value for each of them, and only
the cells with land are in the rows. So the grid's ``path``, given in the run file, is the run's
``outdata``. Two files there are read: LPJ-GUESS's first table of the soil temperature, for the
layers and the land, and OpenIFS's first file with the soil type, for the cells.

These are LPJ-GUESS's own layers, those of ``tsl`` and ``mrsll``. OpenIFS has another soil, with
four.
"""

from pathlib import Path

import numpy as np
import pandas as pd
import xarray as xr

from awiesm3.lpj_guess import cells_of, layers
from awiesm3.openifs_cells import native_cells
from mipwright import canonical
from mipwright.errors import MipwrightError
from mipwright.model import Geometry, Grid

TABLE = "lpj_guess/*/tsl_monthly.out"
CELLS = "oifs/atmos_mon_land_static_slt_*.nc"


class LpjGuessSoil:
    """Registered as ``lpj_guess_soil`` under ``mipwright.grids``."""

    name = "lpj_guess_soil"

    def grid_files(self, grid: Grid) -> list[Path]:
        """The two files, those of them that are there, for the run record."""
        found = (sorted(Path(str(grid.path)).glob(pattern))[:1] for pattern in (TABLE, CELLS))
        return [file for files in found for file in files]

    def geometry(self, grid: Grid, sample: xr.Dataset | None) -> Geometry:
        """The cells, the soil layers, and the thickness of each layer where there is land."""
        if not grid.path:
            raise MipwrightError(
                "edge",
                f"grid {grid.name!r}: the run file doesn't say where the soil layers are; add "
                f"input.grids: {{{grid.name}: <the run's outdata>}}",
            )
        table, cells = (first(Path(grid.path), pattern) for pattern in (TABLE, CELLS))
        try:
            with xr.open_dataset(cells, decode_times=False) as raw:
                coords, _ = native_cells(raw, grid)
            rows = pd.read_csv(table, sep=r"\s+", usecols=["Lon", "Lat"], dtype="float64")
        except (OSError, ValueError) as err:
            raise MipwrightError("model", f"grid {grid.name!r}: {err}") from err
        land = cells_of(np.unique(rows[["Lon", "Lat"]].to_numpy(), axis=0), coords, table)
        edges = np.array([0.0, *layers([table]).values()])
        bounds = np.stack([edges[:-1], edges[1:]], axis=1)
        about = {"units": "m", "positive": "down", "level_kind": "depth"}
        coords = coords.assign_coords(
            {
                canonical.LEVEL: (canonical.LEVEL, bounds.mean(axis=1).round(6), about),
                canonical.LEVEL_BOUNDS: ((canonical.LEVEL, canonical.BOUND), bounds),
            }
        )
        thickness = np.full((len(bounds), coords.sizes[canonical.CELL]), np.nan)
        thickness[:, land] = np.diff(edges).round(6)[:, None]
        [name] = grid.fields
        field = {name: ((canonical.LEVEL, canonical.CELL), thickness, {"units": "m"})}
        return Geometry(layout=grid.layout, coords=coords, fields=xr.Dataset(field, coords.coords))


def first(outdata: Path, pattern: str) -> Path:
    """The first of the files, by name; the layers and the cells are the same in all of them."""
    found = sorted(outdata.glob(pattern))
    if not found:
        raise MipwrightError("model", f"no file {outdata / pattern}")
    return found[0]


LPJ_GUESS_SOIL = LpjGuessSoil()
