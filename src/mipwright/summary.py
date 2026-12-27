"""The mean, minimum and maximum of an output, for someone who knows the model to look at.

A flux with the wrong sign passes every check, but not a look at its mean (ADR 0035). The values are
seen on their way into the file, chunk by chunk, so nothing is read or computed a second time.

Each value counts by the size of its cell, from the bounds the file has anyway: the area, and on
levels with bounds the thickness. Time steps count the same, and so do levels without bounds.

It also sees whether anything is missing. An output for land only, with a value in every cell of the
globe, has something else over the sea, usually 0 (ADR 0059).

>>> ds = xr.Dataset(
...     {
...         "x": (("time", "lat"), np.array([[1.0, 5.0]])),
...         "lat_bnds": (("lat", "bnds"), [[0, 30], [30, 90]]),
...     },
...     coords={"lat": ("lat", [15.0, 60.0], {"standard_name": "latitude", "bounds": "lat_bnds"})},
... )
>>> seen = Watch(ds, "x")
>>> _ = seen(ds["x"])
>>> seen.summary()  # each band is half of the hemisphere
Summary(mean=3.0, minimum=1.0, maximum=5.0, weights=('area',), unmasked=None)
"""

import math
import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

import numpy as np
import xarray as xr

# CF's area types that are never the whole globe. Without `air`, which is about levels below the
# ground, and without those where a cell that has none can still have a value, such as clouds.
PARTS = frozenset(
    {
        "floating_ice_shelf",
        "grounded_ice_sheet",
        "ice_free_sea",
        "ice_sheet",
        "land",
        "sea",
        "sea_ice",
    }
)
WHOLE = 0.99  # of the sphere. OpenIFS's native cells cover 0.9999 of it, FESOM's ocean 0.72


@dataclass(frozen=True)
class Summary:
    """``weights`` says what the mean is weighted by (``area``, ``thickness``); empty: every value
    counts the same. ``unmasked``: the part of the globe the output is for, such as ``land``, if
    there is a value everywhere else too; None if all is well.

    >>> Summary(1.0, 0.0, 2.0, ("area",)).as_dict()
    {'mean': 1.0, 'minimum': 0.0, 'maximum': 2.0, 'weights': ['area']}
    """

    mean: float
    minimum: float
    maximum: float
    weights: tuple[str, ...] = ()
    unmasked: str | None = None

    def as_dict(self) -> dict[str, Any]:
        """For the run record. JSON has no infinite numbers, so they are text there."""
        numbers = {k: getattr(self, k) for k in ("mean", "minimum", "maximum")}
        return {
            **{k: v if math.isfinite(v) else str(v) for k, v in numbers.items()},
            "weights": list(self.weights),
            **({"unmasked": self.unmasked} if self.unmasked else {}),
        }

    @classmethod
    def from_record(cls, given: object) -> Summary | None:
        """What ``as_dict`` gave; None for a record without it (an older one).

        >>> Summary.from_record({"mean": 1, "minimum": 0, "maximum": 2, "weights": []})
        Summary(mean=1.0, minimum=0.0, maximum=2.0, weights=(), unmasked=None)
        >>> Summary.from_record(None) is None
        True
        """
        if not isinstance(given, Mapping):
            return None
        try:
            numbers = (float(given[k]) for k in ("mean", "minimum", "maximum"))
            weights = tuple(map(str, given["weights"]))
            return cls(*numbers, weights=weights, unmasked=given.get("unmasked"))
        except KeyError, TypeError, ValueError:
            return None


class Watch:
    """Looks at the values of variable ``name`` of the finished ``ds``. Calling it with the
    variable gives it back unchanged; with dask, each chunk is looked at when it is computed."""

    def __init__(self, ds: xr.Dataset, name: str) -> None:
        self._weights, self._by = weights(ds, name)
        self._shape = ds[name].shape
        part = only_where(ds[name].attrs.get("cell_methods", ""))
        self._part = part if part and _whole_globe(ds, ds[name]) else None
        self._missing: set[tuple[int, ...]] = set()  # the chunks with a missing value
        # by the chunk's place, so one computed twice counts once
        self._parts: dict[tuple[int, ...], list[tuple[float, float, float, float]]] = {}

    def __call__(self, var: xr.DataArray) -> xr.DataArray:
        if var.chunks is None:
            self._look(np.asarray(var.values))
            return var
        looked = var.data.map_blocks(self._look, dtype=var.dtype, meta=var.data._meta)
        return var.copy(data=looked)

    def _look(self, values: np.ndarray, block_info: Any = None) -> np.ndarray:
        place = block_info[0]["array-location"] if block_info else [(0, n) for n in values.shape]
        size = np.broadcast_to(self._weights, self._shape)[tuple(slice(*p) for p in place)]
        # one step at a time: a chunk can have gigabytes, and float64 copies of it twice as many
        steps = zip(values, size, strict=True) if values.ndim > 1 else [(values, size)]
        at = tuple(start for start, _ in place)
        self._parts[at] = [part for step in steps if (part := _part(*step)) is not None]
        if self._part and np.isnan(values).any():
            self._missing.add(at)
        return values

    def summary(self) -> Summary | None:
        """What was seen; None if every value was missing."""
        parts = [part for place in sorted(self._parts) for part in self._parts[place]]
        if not parts or not (total := math.fsum(p[1] for p in parts)):
            return None
        with np.errstate(invalid="ignore"):
            mean = float(np.sum([p[0] for p in parts]) / total)
        low, high = min(p[2] for p in parts), max(p[3] for p in parts)
        return Summary(mean, low, high, self._by, None if self._missing else self._part)


def only_where(cell_methods: str) -> str | None:
    """The part of the globe an output is for, if its ``cell_methods`` name one.

    >>> only_where("area: mean where land time: mean")
    'land'
    >>> only_where("area: mean where sea_ice over sea time: mean")  # a value in all of the sea
    'sea'
    >>> only_where("area: time: mean") is None
    True
    """
    found = re.search(r"\bwhere (\w+)(?: over (\w+))?", cell_methods)
    part = found and (found[2] or found[1])
    return part if part in PARTS else None


def _whole_globe(ds: xr.Dataset, var: xr.DataArray) -> bool:
    """Whether the cells cover the globe. An ocean model's mesh leaves out the land, so there a
    value in every cell is right."""
    area = _area(ds, var)
    return area is not None and float(area.sum()) > WHOLE * 4 * np.pi


def _part(values: np.ndarray, size: np.ndarray) -> tuple[float, float, float, float] | None:
    """Weighted sum, sum of the weights, minimum and maximum of the values that aren't missing."""
    there = ~np.isnan(values)
    if not there.any():
        return None
    found, by = values[there].astype("float64"), size[there]
    with np.errstate(invalid="ignore"):  # infinite values: the mean shows them
        return float((found * by).sum()), float(by.sum()), float(found.min()), float(found.max())


def weights(ds: xr.Dataset, name: str) -> tuple[np.ndarray, tuple[str, ...]]:
    """The size of each cell of ``name`` as far as its bounds say, in an array that broadcasts to
    it, and what it is made of. The unit doesn't matter for a mean."""
    var = ds[name]
    size = xr.DataArray(1.0)
    by = []
    if (area := _area(ds, var)) is not None:
        size, by = size * area, [*by, "area"]
    for dim in var.dims:
        if dim in ds.coords and ds[dim].attrs.get("axis") == "Z":
            edges = _bounds(ds, ds[dim])
            if edges is not None and edges.shape == (ds.sizes[dim], 2):
                size = size * xr.DataArray(np.abs(edges[:, 1] - edges[:, 0]), dims=dim)
                by.append("thickness")
    missing = [d for d in var.dims if d not in size.dims]
    return size.expand_dims(missing).transpose(*var.dims).values, tuple(by)


def _area(ds: xr.Dataset, var: xr.DataArray) -> xr.DataArray | None:
    """Cell areas on the unit sphere, or None without a latitude that has bounds."""
    found = {}
    for coord in ds.coords.values():
        kind = coord.attrs.get("standard_name")
        if kind in ("latitude", "longitude") and coord.ndim == 1 and coord.dims[0] in var.dims:
            found[kind] = (coord.dims[0], _bounds(ds, coord))
    dim, lat = found.get("latitude", (None, None))
    if lat is None:
        return None
    lon_dim, lon = found.get("longitude", (None, None))
    if lon_dim == dim:  # one cell index, corners all around
        return None if lon is None else xr.DataArray(polygon_area(lat, lon), dims=dim)
    rows = xr.DataArray(np.abs(np.diff(np.sin(np.deg2rad(lat)), axis=1))[:, 0], dims=dim)
    if lon_dim is None:  # a zonal mean
        return rows
    if lon is None:
        return None
    return rows * xr.DataArray(np.abs(np.deg2rad(lon[:, 1] - lon[:, 0])), dims=lon_dim)


def _bounds(ds: xr.Dataset, coord: xr.DataArray) -> np.ndarray | None:
    name = coord.attrs.get("bounds")
    return np.asarray(ds[name].values, dtype="float64") if name in ds.variables else None


def polygon_area(lat: np.ndarray, lon: np.ndarray) -> np.ndarray:
    """The areas on the unit sphere of cells with corners (n, k) in degrees, in order around each
    cell, with great circles between them. Repeated corners (padding) add nothing.

    >>> octant = polygon_area(np.array([[0.0, 0.0, 90.0]]), np.array([[0.0, 90.0, 0.0]]))
    >>> round(float(octant[0] / (4 * np.pi)), 6)
    0.125
    """
    # each edge: the area between it and the equator, then around the cell
    half = np.tan(np.deg2rad(lat) / 2)
    after = np.roll(half, -1, axis=1)
    step = np.deg2rad((np.roll(lon, -1, axis=1) - lon + 180.0) % 360.0 - 180.0)
    under = 2 * np.arctan2(np.tan(step / 2) * (half + after), 1 + half * after)
    area = np.abs(under.sum(axis=1))
    # around a pole that is the belt from the equator to the cell, not the cell
    return np.where(np.abs(step.sum(axis=1)) > np.pi, 2 * np.pi - area, area)
