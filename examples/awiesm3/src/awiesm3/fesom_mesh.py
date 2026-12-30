"""The ``fesom_mesh`` grid provider: what FESOM's output files lack or get wrong, from its mesh.

Cells: the XIOS files carry each node's corners, but only the centres of the elements around
it, so a coastal node's cell stays open on the coast side (5265 CORE3 nodes lie outside their
own corners, found on Levante 2026-12-20). ``mesh.nc`` (pyfesom2 ``writeCDO`` with
``coast=True``, the grid AWI's own CMOR campaign uses) has closed cells with up to 16 corners
and double-precision centres. The provider gives those as canonical ``lat``, ``lon`` and
``lat_vertices``/``lon_vertices``, and the reader uses them over the file's.

Levels: FESOM writes only the mid-points of its z-levels. The layer interfaces, which bound
those levels, are in the mesh's ``fesom.mesh.diag.nc`` (``nz``: interfaces, ``nz1``:
mid-points, positive down, units "meters"). The provider reads them from the grid's ``path``
and gives the canonical ``level`` (mid-points) and ``level_bounds`` (consecutive interfaces).
The reader checks the files' levels against these mid-points, which catches a wrong mesh. (The
REcoM notes first pointed at core3_nocav, with 211726 nodes. The run used core3, with 220509.)

Fields (for fixed fields like areacello, volcello and thkcello): ``cell_area`` is ``mesh.nc``'s
``cell_area`` (m2). ``level_area`` is the diag's ``nod_area`` for each layer (the area at its top
interface, which shrinks near the sea floor), missing where the layer is dry (below the sea
floor, or above it under an ice shelf, where ``nod_area`` is 0). ``edge_area`` is ``nod_area`` at
all the interfaces, the area that FESOM divides the flow through them by to get the vertical
velocity (``oce_ale.F90``); it is 0 at the sea floor and below. ``level_thickness`` is the
distance between a layer's interfaces. ``cell_thickness`` is that distance in each cell, missing
where ``level_area`` is: full layers, as FESOM has without partial cells. AWI's published
areacello, volcello and thkcello are ``cell_area``, ``level_area x level_thickness`` and
``cell_thickness`` (checked on Levante 2026-12-20 and 12-21, 3.8e-6).

What else the wet layers say: ``sea_floor_depth`` is the lower interface of the deepest wet layer,
``ice_shelf_share`` is 100 % where the uppermost layer is dry, which is under an ice shelf, and
``sea_area_share`` is 100 % in every node, as the mesh leaves out the land. ``basin`` is the ocean
each node is in, from ``basin_mask.nc`` if the mesh has one. That file has numbers of its own and
says what they mean, so they are turned into CMIP's by name. For the overturning in classes of
density, ``fesom_paths.places`` says from the same file where each node is (ADR 0090).
"""

from functools import partial
from pathlib import Path

import numpy as np
import xarray as xr

from awiesm3.fesom_paths import BASIN_NUMBERS, places
from mipwright import canonical
from mipwright.errors import MipwrightError
from mipwright.model import Geometry, Grid
from mipwright.units import conversion

DIAG = "fesom.mesh.diag.nc"
CELLS = "mesh.nc"
BASINS = "basin_mask.nc"


def cells(mesh: xr.Dataset, where: str) -> xr.Dataset:
    """Canonical centres and corners from a pyfesom2 CDO grid (``ncells``, ``vertices``)."""
    missing = [v for v in ("lat", "lon", "lat_bnds", "lon_bnds") if v not in mesh.variables]
    if missing:
        raise MipwrightError("model", f"{where}: no {', '.join(missing)}")
    corners = {
        canonical.VERTICES[0]: mesh["lat_bnds"],
        canonical.VERTICES[1]: mesh["lon_bnds"],
    }
    if any(np.isnan(c.values).any() for c in corners.values()):
        raise MipwrightError("model", f"{where}: corners with missing values")
    dims = (canonical.CELL, canonical.VERTEX)
    return xr.Dataset(
        coords={
            canonical.LAT: (canonical.CELL, mesh["lat"].values.astype("float64")),
            canonical.LON: (canonical.CELL, mesh["lon"].values.astype("float64")),
            **{k: (dims, v.values.astype("float64")) for k, v in corners.items()},
        }
    )


def fields(diag: xr.Dataset, mesh: xr.Dataset, level: xr.Dataset, where: str) -> xr.Dataset:
    """The canonical fields that the mesh's two files give (see above); ``level`` is what
    ``levels`` gives for them."""
    missing = [n for n, ds in (("cell_area", mesh), ("nod_area", diag)) if n not in ds]
    if missing:
        raise MipwrightError("model", f"{where}: no {', '.join(missing)}")
    interfaces = level[canonical.LEVEL_BOUNDS].values
    nod_area = np.asarray(diag["nod_area"].values, dtype="float64")
    if nod_area.shape[0] != interfaces.shape[0] + 1:
        raise MipwrightError(
            "model",
            f"{where}: nod_area has {nod_area.shape[0]} levels, the mesh {interfaces.shape[0] + 1}"
            " interfaces",
        )
    nodes = mesh["cell_area"].size
    if nod_area.shape[1] != nodes:
        raise MipwrightError(
            "model",
            f"{where}: {DIAG} has {nod_area.shape[1]} nodes, {CELLS} {nodes} (two meshes?)",
        )
    area = {"units": "m2"}
    wet = nod_area[:-1] > 0
    thickness = interfaces[:, 1] - interfaces[:, 0]
    deepest = wet.shape[0] - 1 - np.argmax(wet[::-1], axis=0)
    some = wet.any(axis=0)
    floor = np.where(some, interfaces[deepest, 1], np.nan)
    percent = {"units": "%"}
    return xr.Dataset(
        {
            "cell_area": (canonical.CELL, mesh["cell_area"].values.astype("float64"), area),
            "level_area": (
                (canonical.LEVEL, canonical.CELL),
                np.where(wet, nod_area[:-1], np.nan),
                area,
            ),
            "edge_area": ((canonical.LEVEL_EDGE, canonical.CELL), nod_area, area),
            "level_thickness": (canonical.LEVEL, thickness, {"units": "m"}),
            "cell_thickness": (
                (canonical.LEVEL, canonical.CELL),
                np.where(wet, thickness[:, None], np.nan),
                {"units": "m"},
            ),
            "sea_floor_depth": (canonical.CELL, floor, {"units": "m"}),
            "ice_shelf_share": (canonical.CELL, np.where(some & ~wet[0], 100.0, 0.0), percent),
            "sea_area_share": (canonical.CELL, np.where(some, 100.0, 0.0), percent),
        },
        coords={
            canonical.LEVEL_EDGE: np.append(interfaces[:, 0], interfaces[-1, 1]),
        },
    )


def basins(mask: xr.Dataset, nodes: int, where: str) -> xr.DataArray:
    """The ocean each node is in, with CMIP's numbers, from a mask that names its own."""
    if "basin" not in mask or mask["basin"].shape != (nodes,):
        shape = mask["basin"].shape if "basin" in mask else "none"
        raise MipwrightError("model", f"{where}: expected basin for {nodes} nodes, found {shape}")
    given = mask["basin"]
    numbers = np.atleast_1d(given.attrs.get("flag_values", []))
    names = str(given.attrs.get("flag_meanings", "")).split()
    if len(numbers) != len(names) or not names:
        raise MipwrightError("model", f"{where}: basin doesn't say what each of its numbers means")
    out = np.full(nodes, -1, dtype="int32")
    problems = [f"no basin {name!r} in CMIP's table" for name in names if name not in BASIN_NUMBERS]
    for number, name in zip(numbers, names, strict=True):
        out[given.values == number] = BASIN_NUMBERS.get(name, 0)
    if unnamed := int(np.count_nonzero(out < 0)):
        problems.append(f"{unnamed} node(s) with a number that has no name")
    if problems:
        raise MipwrightError("model", f"{where}: basin can't be read", tuple(problems))
    return xr.DataArray(out, dims=canonical.CELL, attrs={"units": "1"})


def where_the_nodes_are(lat: np.ndarray, mask: Path) -> xr.Dataset:
    """North of which latitudes and in which of CMIP's basins each node is (``places``)."""
    return places(lat, ocean_of_nodes(mask, lat.size))


def ocean_of_nodes(mask: Path, nodes: int) -> np.ndarray:
    """The ocean each node is in (``BASIN_NUMBERS``), from the mesh's ``basin_mask.nc``."""
    if not mask.is_file():
        raise MipwrightError(
            "model",
            f"no {BASINS} in {mask.parent}; transports need the ocean that each node is in",
        )
    with xr.open_dataset(mask, decode_times=False, mask_and_scale=False) as raw:
        return basins(raw, nodes, str(mask)).values


def levels(diag: xr.Dataset, where: str) -> xr.Dataset:
    """Canonical ``level`` and ``level_bounds`` from a mesh diag's interfaces ``nz``."""
    if "nz" not in diag:
        raise MipwrightError("model", f"{where}: no interfaces 'nz'")
    nz = diag["nz"]
    convert = conversion(nz.attrs.get("units", "m"), "m", layer="model", what=f"{where} nz")
    interfaces = np.abs(np.asarray(convert.apply(nz).values, dtype="float64"))  # top is -0.0
    if interfaces.size < 2 or not np.all(np.diff(interfaces) > 0):
        raise MipwrightError("model", f"{where}: interfaces 'nz' are not increasing with depth")
    mid = (interfaces[:-1] + interfaces[1:]) / 2
    if "nz1" in diag and not np.allclose(np.abs(diag["nz1"].values), mid):
        raise MipwrightError("model", f"{where}: mid-points 'nz1' are not halfway between 'nz'")
    attrs = {"units": "m", "positive": "down", "level_kind": "depth"}
    return xr.Dataset(
        coords={
            canonical.LEVEL: (canonical.LEVEL, mid, attrs),
            canonical.LEVEL_BOUNDS: (
                (canonical.LEVEL, canonical.BOUND),
                np.stack([interfaces[:-1], interfaces[1:]], axis=1),
            ),
        }
    )


class FesomMesh:
    """Registered as ``fesom_mesh`` under ``mipwright.grids``."""

    name = "fesom_mesh"

    def geometry(self, grid: Grid, sample: xr.Dataset | None) -> Geometry:
        """The mesh's centres, corners and levels, and the fields the grid declares."""
        if not grid.path:
            raise MipwrightError(
                "edge",
                f"grid {grid.name!r}: the run file doesn't say where the mesh is; add "
                f"input.grids: {{{grid.name}: <folder with {DIAG}>}}",
            )
        paths = {name: Path(grid.path) / name for name in (DIAG, CELLS)}
        for name, path in paths.items():
            if not path.is_file():
                raise MipwrightError("model", f"grid {grid.name!r}: no {name} in {grid.path}")
        with (
            xr.open_dataset(paths[DIAG], decode_times=False) as diag,
            xr.open_dataset(paths[CELLS], decode_times=False) as mesh,
        ):
            level = levels(diag, str(paths[DIAG]))
            coords = xr.merge([level, cells(mesh, str(paths[CELLS]))])
            where = str(Path(grid.path))
            given = fields(diag, mesh, level, where) if grid.fields else xr.Dataset()
        mask = Path(grid.path) / BASINS
        if "basin" in grid.fields and mask.is_file():  # without it, only basin is refused
            with xr.open_dataset(mask, decode_times=False, mask_and_scale=False) as raw:
                given["basin"] = basins(raw, coords.sizes[canonical.CELL], str(mask))
        return Geometry(
            layout=grid.layout,
            coords=coords,
            fields=given.assign_coords(coords.coords),
            paths=partial(where_the_nodes_are, coords[canonical.LAT].values, mask),
        )


FESOM_MESH = FesomMesh()
