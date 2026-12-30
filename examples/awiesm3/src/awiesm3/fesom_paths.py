"""Paths across the latitudes in FESOM's mesh, for the transports of the ocean (ADR 0086).

FESOM keeps heat and salt at the nodes, and water crosses from one node's cell to the next along the
sides of these cells: in each triangle, from the middle of a side to the middle of the triangle and
on to the middle of another side. The velocities are the triangles'. So for a latitude, the nodes
north of it are one side, and the path goes between the two through every triangle that has nodes on
both. What crosses it is what FESOM itself moves from one side to the other, and it adds up.

One piece of a path is the way from the middle of a triangle to the middle of a side whose two nodes
are on different sides of the latitude. It is a straight line, in metres to the east and to the
north of the triangle's middle, worked out on the sphere so that it holds at the pole too. Turned by
a right angle towards the northern node, it says how much the eastward and the northward velocity
carry across.

A piece belongs to a basin if both nodes are in it. If only one of them is, the path leaves the
basin there through open water, and the basin has no path from coast to coast at that latitude.
"""

import numpy as np
import xarray as xr

from awiesm3.fesom_mesh import BASIN_NUMBERS, on_sphere
from mipwright import canonical

RADIUS = 6367500.0
"""The radius of FESOM's earth in metres (``r_earth``)."""
LATITUDES = np.arange(-89.5, 90.0)
"""The middles of bands of one degree."""
OCEANS = {
    "atlantic_arctic_ocean": ("atlantic_ocean", "arctic_ocean"),
    "indian_pacific_ocean": ("indian_ocean", "pacific_ocean"),
    "global_ocean": tuple(BASIN_NUMBERS),
}
"""CMIP's basins for transports, and the oceans of the mask in each."""


def corners(lat: np.ndarray, lon: np.ndarray, nodes: np.ndarray) -> np.ndarray:
    """The corners of each triangle in metres to the east and to the north of its middle, as
    (triangle, corner, 2)."""
    corner = on_sphere(lat, lon)[nodes]
    middle = corner.mean(axis=1)
    middle /= np.linalg.norm(middle, axis=-1, keepdims=True)
    east = np.stack([-middle[:, 1], middle[:, 0], np.zeros(len(middle))], axis=-1)
    east /= np.linalg.norm(east, axis=-1, keepdims=True)
    north = np.cross(middle, east)
    flat = np.stack([np.einsum("tcx,tx->tc", corner, way) for way in (east, north)], axis=-1)
    return RADIUS * (flat - flat.mean(axis=1, keepdims=True))


def paths(
    lat: np.ndarray,
    lon: np.ndarray,
    nodes: np.ndarray,
    ocean: np.ndarray,
    latitudes: np.ndarray = LATITUDES,
) -> xr.Dataset:
    """The paths (``canonical.PATH_PARTS``) across ``latitudes``, in increasing order. ``nodes`` are
    the three of each triangle, ``lat``, ``lon`` and ``ocean`` (a number in ``BASIN_NUMBERS``) are
    given for each node."""
    at = corners(lat, lon, nodes)
    inside = np.stack(
        [np.isin(ocean, [BASIN_NUMBERS[name] for name in names]) for names in OCEANS.values()],
        axis=-1,
    )
    pieces = []
    for one, two in ((0, 1), (1, 2), (2, 0)):
        first, second = nodes[:, one], nodes[:, two]
        # the latitudes from the southern node's to just below the northern one's
        start, end = (
            np.searchsorted(latitudes, pick(lat[first], lat[second]))
            for pick in (np.minimum, np.maximum)
        )
        count = end - start
        triangle = np.repeat(np.arange(len(nodes)), count)
        row = np.arange(count.sum()) - np.repeat(np.cumsum(count) - count, count) + start[triangle]
        way = (at[:, one] + at[:, two]) / 2
        across = np.stack([way[:, 1], -way[:, 0]], axis=-1)
        north = np.where((lat[first] > lat[second])[:, None], 1, -1) * (at[:, one] - at[:, two])
        across *= np.sign((across * north).sum(axis=1, keepdims=True))
        ends = np.stack([inside[first], inside[second]])[:, triangle]
        pieces.append((triangle, row, across[triangle], ends.all(axis=0), ends.any(axis=0)))
    cell, row, across, both, either = (np.concatenate(part) for part in zip(*pieces, strict=True))
    shape = (len(latitudes), len(OCEANS))
    some, open_end = np.zeros(shape, bool), np.zeros(shape, bool)
    for basin in range(len(OCEANS)):
        some[row[both[:, basin]], basin] = True
        open_end[row[either[:, basin] & ~both[:, basin]], basin] = True
    metres = {"units": "m"}
    values = {
        "path_cell": cell,
        "path_row": row,
        "path_eastward": across[:, 0],
        "path_northward": across[:, 1],
        "path_in": both,
        "path_closed": some & ~open_end,
    }
    return xr.Dataset(
        {
            name: (canonical.PATH_PARTS[name], given, metres if name.endswith("ward") else {})
            for name, given in values.items()
        },
        coords={
            canonical.PATH_LATITUDE: np.asarray(latitudes, dtype="float64"),
            canonical.PATH_BASIN: np.array(list(OCEANS), dtype=object),
        },
    )
