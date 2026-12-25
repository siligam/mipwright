"""Kind ``unstructured_xy``: the horizontal plane as one cell index ``i``.

The layout CMOR writes for native grids (reduced Gaussian, FESOM, ICON): the canonical ``cell``
dimension becomes ``i`` (an integer index), latitude and longitude become auxiliary coordinates
on it named ``latitude`` and ``longitude`` (their standard names, as esgvoc's grid variables
are), and the cell corners become their bounds ``vertices_latitude`` and ``vertices_longitude``
(``i``, ``vertices``). Centre longitudes go into [0, 360); each corner longitude goes within
180 degrees of its own centre, so a cell across 0 E keeps its shape (corners 9 and -9 for a centre
at 0, not 9 and 351). Nothing is sorted: the cell order is the model's.

Cell corners can't be inferred from the centres, so they must come with the canonical data
(``lat_vertices``, ``lon_vertices``); without them finishing stops and names the reader.

>>> ds = mesh()
>>> sorted(ds.dims), list(ds["lat"].dims)
(['cell', 'vertex'], ['cell'])
"""

from collections.abc import Mapping, Sequence
from typing import Any

import numpy as np
import xarray as xr

from mipwright import canonical
from mipwright.errors import MipwrightError
from mipwright.findings import CheckResult
from mipwright.kinds import Check, as_float64, attrs_problems, lat_lon_parts, wrapped
from mipwright.spec import AxisSpec, VariableSpec

CELL = "i"
"""The output's cell index dimension."""
VERTICES = "vertices"
"""The output's cell corner dimension."""
CELL_ATTRS = {"long_name": "cell index along first dimension", "units": "1"}


def out_name(part: AxisSpec) -> str:
    """The auxiliary coordinate's name: its standard name (``latitude``, ``longitude``)."""
    if not part.standard_name:
        raise MipwrightError("spec", f"horizontal axis {part.out_name!r} has no standard_name")
    return part.standard_name


def vertices_name(part: AxisSpec) -> str:
    """``vertices_latitude``, ``vertices_longitude``."""
    return f"vertices_{out_name(part)}"


def aux_attrs(part: AxisSpec) -> dict[str, str]:
    """An auxiliary coordinate's attributes: no ``axis`` (it is not a dimension)."""
    name = out_name(part)
    return {
        "standard_name": name,
        "long_name": name,
        "units": str(part.units),
        "bounds": vertices_name(part),
    }


def around(corners: np.ndarray, centres: np.ndarray) -> np.ndarray:
    """Corner longitudes (n, k) moved by whole turns to within 180 degrees of their centres (n).

    >>> around(np.array([[9.0, 351.0]]), np.array([0.0])).tolist()
    [[9.0, -9.0]]
    """
    turns = np.round((centres[:, None] - corners) / 360.0)
    return corners + 360.0 * turns  # unchanged corners stay bit for bit


def around_pole(lon: np.ndarray, lat: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Which cells contain the north and which the south pole: their corner longitudes (n, k),
    taken in order, turn a full circle. Repeated corners (padding) don't turn.

    >>> ring = np.array([[0.0, 90.0, 180.0, 270.0], [0.0, 1.0, 1.0, 0.0]])
    >>> [m.tolist() for m in around_pole(ring, np.array([[89.0] * 4, [89.0] * 4]))]
    [[True, False], [False, False]]
    """
    steps = np.diff(np.concatenate([lon, lon[:, :1]], axis=1), axis=1)
    turn = np.abs(((steps + 180.0) % 360.0 - 180.0).sum(axis=1)) > 180.0
    hemisphere = lat.mean(axis=1) > 0
    return turn & hemisphere, turn & ~hemisphere


def mesh(cells: int = 4, corners: int = 4) -> xr.Dataset:
    """A tiny canonical unstructured mesh (no data variable): ``cells`` quads along the equator,
    longitudes -180 .. 180. For examples and tests."""
    width = 360.0 / cells
    lon = -180.0 + width * (np.arange(cells) + 0.5)
    angles = np.linspace(0.0, 2 * np.pi, corners, endpoint=False)
    lon_v = lon[:, None] + width / 2 * np.cos(angles)[None, :]
    lat_v = np.repeat((5.0 * np.sin(angles))[None, :], cells, axis=0)
    return xr.Dataset(
        {
            "lat_vertices": ((canonical.CELL, canonical.VERTEX), lat_v),
            "lon_vertices": ((canonical.CELL, canonical.VERTEX), lon_v),
        },
        coords={
            canonical.LAT: (canonical.CELL, np.zeros(cells)),
            canonical.LON: (canonical.CELL, lon),
        },
    )


class UnstructuredXY:
    """The ``unstructured_xy`` kind."""

    name = "unstructured_xy"
    canonical_dims = (canonical.CELL,)

    def claims(self, name: str, entry: Mapping[str, Any]) -> bool:
        return False

    def finish(self, ds: xr.Dataset, spec: VariableSpec, axis: AxisSpec) -> xr.Dataset:
        """Canonical ``cell`` with ``lat``/``lon`` and their vertices to ``i`` with auxiliary
        ``latitude``/``longitude`` and ``vertices_*``."""
        parts = lat_lon_parts(spec, axis)
        found = []
        if canonical.CELL not in ds.dims:
            found.append(f"no dimension {canonical.CELL!r}")
        for name in (canonical.LAT, canonical.LON):
            if name not in ds.coords:
                found.append(f"no coordinate {name!r}")
            elif ds[name].dims != (canonical.CELL,):
                found.append(f"{name}: dimensions {ds[name].dims}, expected ('cell',)")
        for name in canonical.VERTICES:
            if name not in ds.variables:
                found.append(
                    f"no {name!r}: cell corners can't be inferred, the reader must provide them"
                )
            elif ds[name].dims != (canonical.CELL, canonical.VERTEX):
                found.append(f"{name}: dimensions {ds[name].dims}, expected ('cell', 'vertex')")
        if found:
            raise MipwrightError(
                "finish", f"{spec.name}: unstructured_xy can't finish", tuple(found)
            )

        sources = (
            (canonical.LAT, canonical.VERTICES[0], parts[0], False),
            (canonical.LON, canonical.VERTICES[1], parts[1], True),
        )
        coords: dict[str, xr.Variable] = {}
        corners: dict[str, xr.Variable] = {}
        for centre, vertex, part, wrap in sources:
            values = as_float64(np.asarray(ds[centre].values))
            edges = as_float64(np.asarray(ds[vertex].values))
            if wrap:
                values = wrapped(values)
                edges = around(edges, values)
            coords[out_name(part)] = xr.Variable(CELL, values, aux_attrs(part))
            corners[vertices_name(part)] = xr.Variable((CELL, VERTICES), edges)

        out = ds.drop_vars([canonical.LAT, canonical.LON, *canonical.VERTICES])
        out = out.rename_dims({canonical.CELL: CELL})
        size = out.sizes[CELL]
        coords[CELL] = xr.Variable(CELL, np.arange(size, dtype="int32"), dict(CELL_ATTRS))
        return out.assign(corners).assign_coords(coords)

    def checks(self) -> Sequence[Check]:
        return CHECKS


def _attrs(ds: xr.Dataset, spec: VariableSpec, axis: AxisSpec) -> CheckResult:
    found = attrs_problems(ds, CELL, CELL_ATTRS)
    for part in lat_lon_parts(spec, axis):
        found += attrs_problems(ds, out_name(part), aux_attrs(part))
        if out_name(part) in ds.variables and "axis" in ds[out_name(part)].attrs:
            found.append(f"{out_name(part)}: has an axis attribute, but it is auxiliary")
    return CheckResult.from_problems("unstructured_xy.attrs", found)


def _values(ds: xr.Dataset, spec: VariableSpec, axis: AxisSpec) -> CheckResult:
    found = []
    if CELL not in ds.dims:
        found.append(f"no dimension {CELL!r}")
    elif CELL not in ds.coords or not np.array_equal(ds[CELL].values, np.arange(ds.sizes[CELL])):
        found.append(f"{CELL}: not the index 0 .. n-1")
    for part in lat_lon_parts(spec, axis):
        name = out_name(part)
        if name not in ds.variables:
            found.append(f"no variable {name!r}")
            continue
        if ds[name].dims != (CELL,):
            found.append(f"{name}: dimensions {ds[name].dims}, expected ({CELL!r},)")
        values = np.asarray(ds[name].values)
        if missing := int(np.count_nonzero(~np.isfinite(values))):
            found.append(f"{name}: {missing} missing value(s)")
            continue
        low, high = part.attrs.get("valid_min"), part.attrs.get("valid_max")
        if low is not None and values.min() < float(low):
            found.append(f"{name}: {values.min():g} below {low}")
        if high is not None and values.max() > float(high):
            found.append(f"{name}: {values.max():g} above {high}")
    return CheckResult.from_problems("unstructured_xy.values", found)


def _vertices(ds: xr.Dataset, spec: VariableSpec, axis: AxisSpec) -> CheckResult:
    """Corners present, shaped (i, vertices) with at least 3, each latitude between its cell's
    corner latitudes (a cell around a pole reaches beyond its corners towards that pole), and
    each corner longitude within 180 degrees of its centre."""
    found = []
    lat_part, lon_part = lat_lon_parts(spec, axis)
    for part in (lat_part, lon_part):
        name = vertices_name(part)
        if name not in ds.variables:
            found.append(f"no variable {name!r}")
        elif ds[name].dims != (CELL, VERTICES) or ds[name].shape[1] < 3:
            found.append(f"{name}: dimensions {ds[name].dims} {ds[name].shape}, expected (i, >=3)")
        elif missing := int(np.count_nonzero(~np.isfinite(ds[name].values))):
            found.append(f"{name}: {missing} missing value(s)")
    if not found:
        lat = np.asarray(ds[out_name(lat_part)].values)
        corners = np.asarray(ds[vertices_name(lat_part)].values)
        lon_corners = np.asarray(ds[vertices_name(lon_part)].values)
        north, south = around_pole(lon_corners, corners)
        below, above = lat < corners.min(1), lat > corners.max(1)
        outside = int(np.count_nonzero((below & ~south) | (above & ~north)))
        if outside:
            found.append(f"{out_name(lat_part)}: {outside} centre(s) outside their cell's corners")
        if np.abs(corners).max() > 90:
            found.append(f"{vertices_name(lat_part)}: values beyond +-90")
        lon = lon_corners
        centre = np.asarray(ds[out_name(lon_part)].values)
        far = int(np.count_nonzero((np.abs(lon - centre[:, None]) > 180).any(axis=1)))
        if far:
            found.append(
                f"{vertices_name(lon_part)}: {far} cell(s) with a corner over 180 deg away"
            )
    return CheckResult.from_problems("unstructured_xy.vertices", found)


CHECKS = (
    Check("unstructured_xy.attrs", _attrs, "i, latitude and longitude attributes"),
    Check("unstructured_xy.values", _values, "i is 0 .. n-1; latitude, longitude on i, in range"),
    Check("unstructured_xy.vertices", _vertices, "cell corners present, shaped, around centres"),
)

KIND = UnstructuredXY()
