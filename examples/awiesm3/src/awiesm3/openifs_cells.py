"""The ``openifs_cells`` grid provider: the cells of OpenIFS's grids and their areas, for data whose
own files don't have them.

LPJ-GUESS runs on OpenIFS's cells and writes only the centres of those with land. XIOS writes every
native grid file with the centres and the 4 corners of all cells, so any one of them has what is
missing. The grid's ``path``, given in the run file, says which one to take. For a grid with the
layout ``regular``, it is a file on the grid that XIOS remaps to, which has only the centres: the
cells end halfway between them, and at the poles.

The grid's one field, whatever its name, is the area of the cells. Every cell of both grids lies
between two latitudes and two longitudes, so its area on a sphere is exact.
The radius is the one FESOM's mesh and OASIS have, so that the areas of the ocean and the atmosphere
fit together.
"""

from pathlib import Path

import numpy as np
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
RADIUS = 6371000.0  # m
ROUNDED = 1e-3  # degrees: how far the file's float32 corners may be off a box
COVERED = 1e-5  # how much of the sphere may be missing or there twice


def box_areas(
    south: np.ndarray, north: np.ndarray, width: np.ndarray, radius: float = RADIUS
) -> np.ndarray:
    """The areas, in m2, between two latitudes and over a ``width`` of longitude, in degrees.

    >>> float(box_areas(np.array(-90.0), np.array(90.0), np.array(360.0), 1.0) / np.pi)
    4.0
    """
    height = np.sin(np.deg2rad(north)) - np.sin(np.deg2rad(south))
    return radius**2 * np.deg2rad(width) * height


def boxes(coords: xr.Dataset) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """The south, north, west and east side of each cell in degrees, from its corners, which have to
    be those of a box. West and east are counted from the cell's centre."""
    lat, lon = (coords[name].values for name in canonical.VERTICES)
    centre = coords[canonical.LON].values[:, None]
    lon = (lon - centre + 180.0) % 360.0 - 180.0  # a cell across 0 E
    sides = [(x.min(axis=1), x.max(axis=1)) for x in (lat, lon)]
    off = [
        np.minimum(np.abs(x - low[:, None]), np.abs(x - high[:, None])).max(axis=1)
        for x, (low, high) in zip((lat, lon), sides, strict=True)
    ]
    if crooked := int(np.count_nonzero(np.maximum(*off) > ROUNDED)):
        raise MipwrightError(
            "model", f"{crooked} cell(s) are not between two latitudes and two longitudes"
        )
    (south, north), (west, east) = sides
    return south, north, west, east


def native_areas(coords: xr.Dataset) -> np.ndarray:
    """The areas of the cells with these corners, which have to be boxes."""
    south, north, west, east = boxes(coords)
    return box_areas(south, north, east - west)


def regular_areas(lat: np.ndarray, lon: np.ndarray) -> np.ndarray:
    """The areas (lat, lon) of the cells around these centres, over the whole globe."""
    rows, columns = (np.sort(canonical.as_float64(x)) for x in (lat, lon))
    between = (rows[1:] + rows[:-1]) / 2
    cuts = np.concatenate([[-90.0], between, [90.0]])
    around = np.concatenate([columns, columns[:1] + 360.0])
    steps = np.diff(around)
    width = (steps + np.roll(steps, 1)) / 2
    areas = box_areas(cuts[:-1, None], cuts[1:, None], width[None, :])
    return areas[np.argsort(np.argsort(lat))][:, np.argsort(np.argsort(lon))]


class OpenifsCells:
    """Registered as ``openifs_cells`` under ``mipwright.grids``."""

    name = "openifs_cells"

    def geometry(self, grid: Grid, sample: xr.Dataset | None) -> Geometry:
        """The centres and corners in the file at the grid's ``path``, and the areas."""
        if not grid.path:
            where = "native" if grid.layout == "unstructured" else "regular"
            raise MipwrightError(
                "edge",
                f"grid {grid.name!r}: the run file doesn't say where its cells are; add "
                f"input.grids: {{{grid.name}: <an OpenIFS file on the {where} grid>}}",
            )
        try:
            with xr.open_dataset(Path(grid.path), decode_times=False) as raw:
                read = native_cells if grid.layout == "unstructured" else regular_cells
                coords, areas = read(raw, grid)
        except (OSError, ValueError) as err:
            raise MipwrightError(
                "model", f"grid {grid.name!r}: can't read {grid.path}: {err}"
            ) from err
        if areas is None:
            return Geometry(layout=grid.layout, coords=coords)
        part = float(areas.sum()) / (4 * np.pi * RADIUS**2)
        if abs(part - 1) > COVERED:
            raise MipwrightError(
                "model",
                f"grid {grid.name!r}: the cells in {grid.path} cover {part:.5f} of the globe",
            )
        [name] = grid.fields
        fields = xr.Dataset({name: (areas.dims, areas.values, {"units": "m2"})}, coords.coords)
        return Geometry(layout=grid.layout, coords=coords, fields=fields)


def native_cells(raw: xr.Dataset, grid: Grid) -> tuple[xr.Dataset, xr.Variable | None]:
    """The centres and corners of all cells, and the areas if the grid has a field."""
    wrong = [
        f"{theirs}{raw[theirs].dims}" if theirs in raw.variables else f"no {theirs}"
        for ours, theirs in NAMES.items()
        if theirs not in raw.variables or raw[theirs].dims != DIMS.get(ours, ("cell", "nvertex"))
    ]
    if wrong:
        raise MipwrightError(
            "model",
            f"grid {grid.name!r}: {grid.path} is not on OpenIFS's native grid ({', '.join(wrong)})",
        )
    coords = xr.Dataset(
        coords={
            ours: (
                DIMS.get(ours, (canonical.CELL, canonical.VERTEX)),
                canonical.as_float64(raw[theirs].values),
            )
            for ours, theirs in NAMES.items()
        }
    )
    if not grid.fields:
        return coords, None
    return coords, xr.Variable(canonical.CELL, native_areas(coords))


def regular_cells(raw: xr.Dataset, grid: Grid) -> tuple[xr.Dataset, xr.Variable | None]:
    """The centres, as they are in the file, and the areas if the grid has a field."""
    names = (canonical.LAT, canonical.LON)
    if any(n not in raw.variables or raw[n].dims != (n,) or raw[n].size < 2 for n in names):
        raise MipwrightError(
            "model", f"grid {grid.name!r}: {grid.path} has no regular grid (lat, lon)"
        )
    lat, lon = (raw[n].values for n in names)
    coords = xr.Dataset(coords={canonical.LAT: lat, canonical.LON: lon})
    if not grid.fields:
        return coords, None
    return coords, xr.Variable(names, regular_areas(lat, lon))


OPENIFS_CELLS = OpenifsCells()
