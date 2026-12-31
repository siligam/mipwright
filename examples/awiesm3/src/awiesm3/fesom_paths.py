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

North of its path a basin can still be open to another one, as at the Bering Strait. The pieces
between a node in the basin and one outside are its openings (ADR 0090), turned towards the basin.
Together with the path they close the basin's part north of the latitude: what flows into its nodes
came through one or the other.
"""

import numpy as np
import xarray as xr

from mipwright import canonical

RADIUS = 6367500.0
"""The radius of FESOM's earth in metres (``r_earth``)."""
LATITUDES = np.arange(-89.5, 90.0)
"""The middles of bands of one degree."""
BASIN_NUMBERS = {
    "global_land": 0,
    "southern_ocean": 1,
    "atlantic_ocean": 2,
    "pacific_ocean": 3,
    "arctic_ocean": 4,
    "indian_ocean": 5,
    "mediterranean_sea": 6,
    "black_sea": 7,
    "hudson_bay": 8,
    "baltic_sea": 9,
    "red_sea": 10,
}
"""The flags of ``basin`` in CMIP7's table (a test compares them)."""
OCEANS = {
    "atlantic_arctic_ocean": (
        "atlantic_ocean",
        "arctic_ocean",
        "mediterranean_sea",
        "black_sea",
        "hudson_bay",
        "baltic_sea",
    ),
    "indian_pacific_ocean": ("indian_ocean", "pacific_ocean", "red_sea"),
    "global_ocean": tuple(BASIN_NUMBERS),
}
"""CMIP's basins for transports, and the oceans of the mask in each. A sea with its own number
counts to the ocean it opens to: else that ocean has no value at the latitudes where they meet."""


def on_sphere(lat: np.ndarray, lon: np.ndarray) -> np.ndarray:
    """Points in degrees as unit vectors, x, y and z on a last dimension."""
    lat, lon = np.deg2rad(lat.astype("float64")), np.deg2rad(lon.astype("float64"))
    return np.stack([np.cos(lat) * np.cos(lon), np.cos(lat) * np.sin(lon), np.sin(lat)], axis=-1)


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


def inside(ocean: np.ndarray) -> np.ndarray:
    """Which of CMIP's basins each node is in, as (node, basin)."""
    return np.stack(
        [np.isin(ocean, [BASIN_NUMBERS[name] for name in oceans]) for oceans in OCEANS.values()],
        axis=-1,
    )


def northernmost(lat: np.ndarray, latitudes: np.ndarray = LATITUDES) -> np.ndarray:
    """The northernmost of the ``latitudes`` that each node is north of; -1 if there is none."""
    return np.searchsorted(latitudes, lat) - 1


def names(latitudes: np.ndarray) -> dict[str, np.ndarray]:
    """The coordinates of what is said about ``latitudes`` and basins."""
    return {
        canonical.PATH_LATITUDE: np.asarray(latitudes, dtype="float64"),
        canonical.PATH_BASIN: np.array(list(OCEANS), dtype=object),
    }


def places(lat: np.ndarray, ocean: np.ndarray, latitudes: np.ndarray = LATITUDES) -> xr.Dataset:
    """Where the nodes are (``canonical.CELL_PARTS``): north of which latitudes, in which basins."""
    values = {"cell_row": northernmost(lat, latitudes), "cell_in": inside(ocean)}
    return xr.Dataset(
        {name: (canonical.CELL_PARTS[name], given) for name, given in values.items()},
        coords=names(latitudes),
    )


def towards(at: np.ndarray, one: int, two: int, first: np.ndarray) -> np.ndarray:
    """The way in each triangle from its middle to the middle of the side between the corners
    ``one`` and ``two``, turned by a right angle to where the flow through it goes: to corner
    ``one`` where ``first``, else to corner ``two``. As metres for the eastward and for the
    northward flow."""
    way = (at[:, one] + at[:, two]) / 2
    across = np.stack([way[:, 1], -way[:, 0]], axis=-1)
    to = np.where(first[:, None], 1, -1) * (at[:, one] - at[:, two])
    return across * np.sign((across * to).sum(axis=1, keepdims=True))


def paths(
    lat: np.ndarray,
    lon: np.ndarray,
    nodes: np.ndarray,
    ocean: np.ndarray,
    latitudes: np.ndarray = LATITUDES,
) -> xr.Dataset:
    """The paths (``canonical.PATH_PARTS``) across ``latitudes``, in increasing order, and the
    openings of the basins north of them (``canonical.OPENING_PARTS``). ``nodes`` are
    the three of each triangle, ``lat``, ``lon`` and ``ocean`` (a number in ``BASIN_NUMBERS``) are
    given for each node."""
    at = corners(lat, lon, nodes)
    within, last = inside(ocean), northernmost(lat, latitudes)
    pieces, openings = [], []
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
        across = towards(at, one, two, lat[first] > lat[second])
        ends = np.stack([within[first], within[second]])[:, triangle]
        pieces.append((triangle, row, across[triangle], ends.all(axis=0), ends.any(axis=0)))
        inward = towards(at, one, two, np.ones(len(nodes), bool))
        for node, other, sign in ((first, second, 1), (second, first, -1)):
            here, basin = np.nonzero(within[node] & ~within[other] & (last[node] >= 0)[:, None])
            openings.append((here, last[node][here], basin, sign * inward[here]))
    cell, row, across, both, either = (np.concatenate(part) for part in zip(*pieces, strict=True))
    shape = (len(latitudes), len(OCEANS))
    some, open_end = np.zeros(shape, bool), np.zeros(shape, bool)
    for basin in range(len(OCEANS)):
        some[row[both[:, basin]], basin] = True
        open_end[row[either[:, basin] & ~both[:, basin]], basin] = True
    opening, north_of, basin, into = (np.concatenate(p) for p in zip(*openings, strict=True))
    metres = {"units": "m"}
    values = {
        "path_cell": cell,
        "path_row": row,
        "path_eastward": across[:, 0],
        "path_northward": across[:, 1],
        "path_in": both,
        "path_closed": some & ~open_end,
        "opening_cell": opening,
        "opening_row": north_of,
        "opening_basin": basin,
        "opening_eastward": into[:, 0],
        "opening_northward": into[:, 1],
    }
    dims = canonical.PATH_PARTS | canonical.OPENING_PARTS
    return xr.Dataset(
        {
            name: (dims[name], given, metres if name.endswith("ward") else {})
            for name, given in values.items()
        },
        coords=names(latitudes),
    )
