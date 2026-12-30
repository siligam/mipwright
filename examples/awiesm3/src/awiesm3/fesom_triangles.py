"""The ``fesom_triangles`` grid provider: the triangles of FESOM's mesh as cells.

FESOM has most of its fields at the nodes of its mesh (``fesom_mesh``), but velocities and stresses
on the triangles between them. ``fesom.mesh.diag.nc`` says which three nodes each triangle has
(``face_nodes``, counted from ``start_index``) and where they are (``lat``, ``lon``). The provider
gives the corners from there, and the middle of the triangle on the sphere as its centre.

FESOM lists the corners clockwise. CF asks for them anticlockwise, seen from above, so they are
turned.

Its levels are those of the nodes. Its fields: ``triangle_area`` is the file's ``elem_area``, the
area that FESOM calculates with. ``triangle_thickness`` is the thickness of each layer, missing
where the triangle has no water: above the first of its layers (``ulevels``, under an ice shelf) and
below the last (``nlevels``, the edge at the sea floor).

It also makes the paths across the latitudes, for transports (``fesom_paths``). They need the ocean
that each node is in, from ``basin_mask.nc``.
"""

from functools import partial
from pathlib import Path

import numpy as np
import xarray as xr

from awiesm3.fesom_mesh import BASINS, DIAG, basins, levels, on_sphere
from awiesm3.fesom_paths import paths
from mipwright import canonical
from mipwright.errors import MipwrightError
from mipwright.model import Geometry, Grid


def middle(lat: np.ndarray, lon: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Latitude and longitude of the middle of each cell with the corners (n, k). A mean of the
    longitudes would be wrong at the date line and near a pole.

    >>> at, across = middle(np.array([[0.0, 0.0, 0.0]]), np.array([[178.0, -178.0, 180.0]]))
    >>> at.round(6).tolist(), np.abs(across).round(6).tolist()
    ([0.0], [180.0])
    """
    x, y, z = np.moveaxis(on_sphere(lat, lon).sum(axis=1), -1, 0)
    return np.rad2deg(np.arctan2(z, np.hypot(x, y))), np.rad2deg(np.arctan2(y, x))


def anticlockwise(lat: np.ndarray, lon: np.ndarray) -> np.ndarray:
    """Which triangles (n, 3) have their corners anticlockwise, seen from above.

    >>> lat = np.array([[0.0, 0.0, 1.0], [0.0, 1.0, 0.0]])
    >>> anticlockwise(lat, np.array([[0.0, 1.0, 0.0], [0.0, 0.0, 1.0]])).tolist()
    [True, False]
    """
    corner = on_sphere(lat, lon)
    normal = np.cross(corner[:, 1] - corner[:, 0], corner[:, 2] - corner[:, 0])
    return np.einsum("ij,ij->i", normal, corner.sum(axis=1)) > 0


def corner_nodes(diag: xr.Dataset, where: str) -> np.ndarray:
    """The three nodes of each triangle (n, 3), counted from 0."""
    missing = [v for v in ("face_nodes", "lat", "lon") if v not in diag.variables]
    if missing:
        raise MipwrightError("model", f"{where}: no {', '.join(missing)}")
    faces = diag["face_nodes"]
    nodes = np.asarray(faces.values)
    if nodes.ndim != 2 or nodes.shape[0] != 3:
        raise MipwrightError(
            "model", f"{where}: face_nodes is {dict(faces.sizes)}, expected 3 nodes by triangle"
        )
    nodes = nodes.T - int(faces.attrs.get("start_index", 0))
    count = diag["lat"].size
    if outside := int(np.count_nonzero(((nodes < 0) | (nodes >= count)).any(axis=1))):
        raise MipwrightError(
            "model", f"{where}: {outside} triangle(s) with a node the mesh doesn't have"
        )
    return nodes


def triangles(diag: xr.Dataset, where: str) -> xr.Dataset:
    """Canonical centres and corners of the triangles in a mesh's ``fesom.mesh.diag.nc``."""
    nodes = corner_nodes(diag, where)
    lat, lon = (np.asarray(diag[v].values, dtype="float64")[nodes] for v in ("lat", "lon"))
    turn = ~anticlockwise(lat, lon)
    lat[turn], lon[turn] = lat[turn, ::-1], lon[turn, ::-1]
    centre_lat, centre_lon = middle(lat, lon)
    return xr.Dataset(
        coords={
            canonical.LAT: (canonical.CELL, centre_lat),
            canonical.LON: (canonical.CELL, centre_lon),
            canonical.VERTICES[0]: ((canonical.CELL, canonical.VERTEX), lat),
            canonical.VERTICES[1]: ((canonical.CELL, canonical.VERTEX), lon),
        }
    )


def areas(diag: xr.Dataset, where: str) -> xr.Dataset:
    """Canonical ``triangle_area``. The file gives no units; it is in m2, as ``nod_area``."""
    if "elem_area" not in diag:
        raise MipwrightError("model", f"{where}: no elem_area")
    area = diag["elem_area"].values.astype("float64")
    return xr.Dataset({"triangle_area": (canonical.CELL, area, {"units": "m2"})})


def thickness(diag: xr.Dataset, level: xr.Dataset, where: str) -> xr.Dataset:
    """Canonical ``triangle_thickness`` on the levels that ``fesom_mesh.levels`` gives."""
    if missing := [n for n in ("ulevels", "nlevels") if n not in diag]:
        raise MipwrightError("model", f"{where}: no {', '.join(missing)}")
    edges = level[canonical.LEVEL_BOUNDS].values
    number = np.arange(1, edges.shape[0] + 1)[:, None]
    wet = (number >= diag["ulevels"].values) & (number < diag["nlevels"].values)
    size = np.where(wet, (edges[:, 1] - edges[:, 0])[:, None], np.nan)
    dims = (canonical.LEVEL, canonical.CELL)
    return xr.Dataset({"triangle_thickness": (dims, size, {"units": "m"})})


def across(path: Path) -> xr.Dataset:
    """The paths across the latitudes in the mesh whose ``fesom.mesh.diag.nc`` is ``path``."""
    mask = path.with_name(BASINS)
    if not mask.is_file():
        raise MipwrightError(
            "model", f"no {BASINS} in {path.parent}; transports need the ocean that each node is in"
        )
    with (
        xr.open_dataset(path, decode_times=False) as diag,
        xr.open_dataset(mask, decode_times=False, mask_and_scale=False) as raw,
    ):
        lat, lon = (np.asarray(diag[v].values, dtype="float64") for v in ("lat", "lon"))
        ocean = basins(raw, lat.size, str(mask)).values
        return paths(lat, lon, corner_nodes(diag, str(path)), ocean)


class FesomTriangles:
    """Registered as ``fesom_triangles`` under ``mipwright.grids``."""

    name = "fesom_triangles"

    def geometry(self, grid: Grid, sample: xr.Dataset | None) -> Geometry:
        """The mesh's triangles and levels, the fields the grid declares, and the paths."""
        if not grid.path:
            raise MipwrightError(
                "edge",
                f"grid {grid.name!r}: the run file doesn't say where the mesh is; add "
                f"input.grids: {{{grid.name}: <folder with {DIAG}>}}",
            )
        path = Path(grid.path) / DIAG
        if not path.is_file():
            raise MipwrightError("model", f"grid {grid.name!r}: no {DIAG} in {grid.path}")
        with xr.open_dataset(path, decode_times=False) as diag:
            level = levels(diag, str(path))
            coords = xr.merge([level, triangles(diag, str(path))])
            given = xr.Dataset()
            if "triangle_area" in grid.fields:
                given = given.merge(areas(diag, str(path)))
            if "triangle_thickness" in grid.fields:
                given = given.merge(thickness(diag, level, str(path)))
        return Geometry(
            layout=grid.layout,
            coords=coords,
            fields=given.assign_coords(coords.coords),
            paths=partial(across, path),
        )


FESOM_TRIANGLES = FesomTriangles()
