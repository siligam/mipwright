"""The grids of the waves: the cells of OpenIFS's wave model, and the regular grid of one degree
that its output is published on (ADR 0098).

The wave model (ecWAM) has a row of cells at each whole degree of latitude, with fewer cells towards
the poles, and only the cells at sea. CMIP has no label for that grid. AWI publishes the waves on
the regular grid of 1 x 1 degree, ``g150``, whose rows are centred on the half degrees in between.
So a cell of it lies half in one row of the wave model and half in the next, and gets the value of
both: in each row, of the cell that its middle longitude is in.

``wave_cells`` is the grid provider for the first. The files have the centres and the corners of the
cells, so it adds only which cell goes where. ``one_degree`` is that for the second, whose one field
is the area of its cells.
"""

import numpy as np
import xarray as xr

from awiesm3.openifs_cells import boxes, regular_areas
from mipwright import canonical
from mipwright.errors import MipwrightError
from mipwright.model import Geometry, Grid

LAT = np.arange(-89.5, 90.0)
LON = np.arange(0.0, 360.0)
HALF = 0.5  # degrees: from the centre of a row to its side
ROUNDED = 1e-6  # degrees: a longitude this close to the side of a cell is on it


def to_degrees(data: xr.Dataset, target: xr.Dataset) -> xr.Dataset:
    """Which cells of the wave model in ``data`` go to which of ``target``
    (``canonical.MOVE_PARTS``). The weight is how many degrees of latitude they share."""
    if absent := [n for n in canonical.VERTICES if n not in data.variables]:
        raise MipwrightError(
            "model", f"the wave model's files have no corners ({', '.join(absent)})"
        )
    corners = {n: data[n].values.astype("float64") for n in (canonical.LON, *canonical.VERTICES)}
    dims = {canonical.LON: canonical.CELL}
    both = (canonical.CELL, canonical.VERTEX)
    south, north, _, _ = boxes(xr.Dataset({n: (dims.get(n, both), v) for n, v in corners.items()}))
    # The sides as they are in the file: two cells share the same number, whatever its rounding
    west, east = (getattr(corners[canonical.VERTICES[1]], m)(axis=1) for m in ("min", "max"))
    lat, lon = target[canonical.LAT].values, target[canonical.LON].values
    shared = np.minimum(north[:, None], lat + HALF) - np.maximum(south[:, None], lat - HALF)
    inside = (lon - west[:, None] + ROUNDED) % 360.0 < (east - west)[:, None]
    pieces = [
        (cell, row, column)
        for cell, row in np.argwhere(shared > ROUNDED)
        for column in np.flatnonzero(inside[cell])
    ]
    cell, row, column = np.array(pieces, dtype="int64").reshape(-1, 3).T
    centre = np.asarray(data[canonical.LAT].values)[cell]
    places = np.stack([row * lon.size + column, centre])
    if twice := cell.size - np.unique(places, axis=1).shape[1]:
        raise MipwrightError("model", f"cells of the wave model overlap in {twice} place(s)")
    parts = (cell, row, column, shared[cell, row])
    return xr.Dataset(
        {n: (canonical.MOVE_PIECE, v) for n, v in zip(canonical.MOVE_PARTS, parts, strict=True)}
    )


class WaveCells:
    """Registered as ``wave_cells`` under ``mipwright.grids``."""

    name = "wave_cells"
    takes_path = False

    def geometry(self, grid: Grid, sample: xr.Dataset | None) -> Geometry:
        """Nothing but the way to the other grid: the cells are in the files."""
        return Geometry(layout=grid.layout, coords=xr.Dataset(), moves=to_degrees)


class OneDegree:
    """Registered as ``one_degree`` under ``mipwright.grids``."""

    name = "one_degree"
    takes_path = False

    def geometry(self, grid: Grid, sample: xr.Dataset | None) -> Geometry:
        """The centres of the cells, and their areas if the grid has a field."""
        coords = xr.Dataset(coords={canonical.LAT: LAT, canonical.LON: LON})
        dims = (canonical.LAT, canonical.LON)
        areas = {n: (dims, regular_areas(LAT, LON), {"units": "m2"}) for n in grid.fields}
        return Geometry(grid.layout, coords, xr.Dataset(areas, coords.coords))


WAVE_CELLS = WaveCells()
ONE_DEGREE = OneDegree()
