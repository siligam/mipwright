"""The ``fesom_triangles`` grid provider: the triangles of FESOM's mesh as cells.

FESOM has most of its fields at the nodes of its mesh (``fesom_mesh``), but velocities and stresses
on the triangles between them. ``fesom.mesh.diag.nc`` says which three nodes each triangle has
(``face_nodes``, counted from ``start_index``) and where they are (``lat``, ``lon``). The provider
gives the corners from there, and the middle of the triangle on the sphere as its centre.

FESOM lists the corners clockwise. CF asks for them anticlockwise, seen from above, so they are
turned.

Its one field, ``triangle_area``, is the file's ``elem_area``, the area that FESOM calculates with.
"""

from pathlib import Path

import numpy as np
import xarray as xr

from awiesm3.fesom_mesh import DIAG
from mipwright import canonical
from mipwright.errors import MipwrightError
from mipwright.model import Geometry, Grid


def on_sphere(lat: np.ndarray, lon: np.ndarray) -> np.ndarray:
    """Points in degrees as unit vectors, x, y and z on a last dimension."""
    lat, lon = np.deg2rad(lat.astype("float64")), np.deg2rad(lon.astype("float64"))
    return np.stack([np.cos(lat) * np.cos(lon), np.cos(lat) * np.sin(lon), np.sin(lat)], axis=-1)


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


def triangles(diag: xr.Dataset, where: str) -> xr.Dataset:
    """Canonical centres and corners of the triangles in a mesh's ``fesom.mesh.diag.nc``."""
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


class FesomTriangles:
    """Registered as ``fesom_triangles`` under ``mipwright.grids``."""

    name = "fesom_triangles"

    def geometry(self, grid: Grid, sample: xr.Dataset | None) -> Geometry:
        """The centres and corners of the mesh's triangles, and their areas if declared."""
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
            coords = triangles(diag, str(path))
            given = areas(diag, str(path)) if grid.fields else xr.Dataset()
        return Geometry(
            layout=grid.layout, coords=coords, fields=given.assign_coords(coords.coords)
        )


FESOM_TRIANGLES = FesomTriangles()
