"""The canonical form: one in-memory layout for any model's output.

Readers bring model output to this form; recipes and finishing only ever see it. Model-specific
names and quirks stop at the reader. The form, by role:

- **time**: dimension and coordinate ``time``; optional ``time_bounds`` (``time``, ``bound``).
- **horizontal**, in degrees, one of two layouts:
  regular: dimensions ``lat`` and ``lon`` with 1-D coordinates of the same name;
  unstructured: dimension ``cell`` with coordinates ``lat(cell)`` and ``lon(cell)``, optional
  ``lat_vertices`` and ``lon_vertices`` (``cell``, ``vertex``).
  A result for each latitude, such as a transport, has ``lat`` alone and neither layout.
- **paths** (optional), along the sides of cells and across the grid at given latitudes (ADR 0086):
  ``path_latitude`` and ``path_basin`` are dimensions with coordinates, the latitudes in degrees
  and the basins' names. Each path is made of pieces (dimension ``path_piece``): ``path_cell``, the
  number of the cell the flow is taken from; ``path_row``, the number of the latitude;
  ``path_eastward`` and ``path_northward``, how many metres of the path count for each direction
  of the flow; and ``path_in`` (``path_piece``, ``path_basin``), whether it belongs to a basin.
  ``path_closed`` (``path_latitude``, ``path_basin``) says where a path runs from coast to coast.
- **moves** (optional), from each cell to the cells of a regular grid (ADR 0098): ``move_lat`` and
  ``move_lon`` are dimensions with coordinates, the centres of the other grid's cells in degrees.
  Each piece (dimension ``move_piece``) takes one cell to one of them: ``move_cell``, ``move_row``
  and ``move_column`` are their numbers, and ``move_weight`` is how much the value counts there.
- **vertical** (optional): dimension and coordinate ``level`` with ``units``, ``positive``
  (``up`` or ``down``) and ``level_kind`` (one of ``LEVEL_KINDS``); optional ``level_bounds``.
  Values between the layers instead of in them (an ocean's vertical velocity) say so with
  ``level_at: edges``: one level more than there are layers, and no ``level_bounds``.
  Levels with a formula (``p = ap + b*ps``) have its terms: ``level_term_<name>`` with ``units``,
  and ``level_term_bounds_<name>`` (``level``, ``bound``) for those with a value on each level;
  the edges of such levels have the terms too, and no bounds.
- **categories** (optional): dimension and coordinate ``category``, the names of what the values
  are for, such as land use types, as text and in CMIP's words. Their order doesn't matter.
- **data variables**: every one has a non-empty ``units`` attribute.
  One that is summed over each model step since the last output says over how long in
  ``accumulated`` (a duration: ``1h``, ``3600s``, ``1d``). One whose file says how it was
  sampled in time says it in ``time_method`` (``mipwright.timemethod``); a point (instantaneous)
  variable has no ``time_bounds``. One whose missing values the model description filled in
  says with what and why in ``missing_means`` and ``missing_note``. One without the model's value
  at the sea floor says why in ``missing_at_floor``. One that the run has set to
  missing outside a mask says which in ``mask``; if it has a value there instead, ``outside`` and
  ``outside_note`` say which and why.

``problems(ds)`` lists everything that doesn't fit, all at once. It reads attributes, dimensions,
dtypes and coordinates only, never a data variable's values, so it is cheap on lazy data.

>>> import numpy as np, xarray as xr
>>> ds = xr.Dataset(
...     {"2t": (("time", "lat", "lon"), np.zeros((1, 2, 3)), {"units": "K"})},
...     coords={"time": [0], "lat": [-45.0, 45.0], "lon": [0.0, 120.0, 240.0]},
... )
>>> problems(ds)
[]
>>> problems(ds.rename(lat="latitude"))
["dimension 'latitude' is not canonical (known: bound, category, cell, lat, level, lon, ...]
"""

from typing import Any

import numpy as np
import pandas as pd
import xarray as xr

from mipwright.errors import MipwrightError

TIME = "time"
LAT = "lat"
LON = "lon"
CELL = "cell"
VERTEX = "vertex"
LEVEL = "level"
CATEGORY = "category"
BOUND = "bound"
PATH = "path_"
PATH_PIECE = "path_piece"
PATH_LATITUDE = "path_latitude"
PATH_BASIN = "path_basin"
PATH_PARTS = {
    "path_cell": (PATH_PIECE,),
    "path_row": (PATH_PIECE,),
    "path_eastward": (PATH_PIECE,),
    "path_northward": (PATH_PIECE,),
    "path_in": (PATH_PIECE, PATH_BASIN),
    "path_closed": (PATH_LATITUDE, PATH_BASIN),
}
"""The variables that paths are made of, with their dimensions (ADR 0086)."""
OPENING_PIECE = "opening_piece"
OPENING_PARTS = {
    "opening_cell": (OPENING_PIECE,),
    "opening_row": (OPENING_PIECE,),
    "opening_basin": (OPENING_PIECE,),
    "opening_eastward": (OPENING_PIECE,),
    "opening_northward": (OPENING_PIECE,),
}
"""The variables that the openings of the basins to each other are made of (ADR 0090)."""
CELL_PARTS = {"cell_row": (CELL,), "cell_in": (CELL, PATH_BASIN)}
"""Where each cell is: north of which latitudes, and in which basins (ADR 0090)."""
ACROSS = (PATH_PARTS, OPENING_PARTS, CELL_PARTS)
"""What a grid provider can say about latitudes and basins. Each is there as a whole or not."""
MOVE_PIECE = "move_piece"
MOVE_LAT = "move_lat"
MOVE_LON = "move_lon"
MOVE_PARTS = ("move_cell", "move_row", "move_column", "move_weight")
"""What takes the values of a grid's cells to another grid, one value for each ``move_piece``
(ADR 0098)."""
MOVE_DIMS = frozenset({MOVE_PIECE, MOVE_LAT, MOVE_LON})
PATH_DIMS = frozenset(d for parts in ACROSS for dims in parts.values() for d in dims) - {CELL}
DIMS = frozenset({TIME, LAT, LON, CELL, VERTEX, LEVEL, CATEGORY, BOUND})
"""The dimensions a reader can use. Those of paths come from a grid provider only."""
LAYOUT_DIMS = {"regular": (LAT, LON), "unstructured": (CELL,)}
"""The horizontal dimensions of each layout."""
HORIZONTAL = frozenset(d for dims in LAYOUT_DIMS.values() for d in dims)
"""The horizontal dimensions of any layout."""

TIME_BOUNDS = "time_bounds"
LEVEL_BOUNDS = "level_bounds"
VERTICES = ("lat_vertices", "lon_vertices")
WATER_COLUMN = "water_column"
"""The ``level_kind`` of layers cut out of the water of each column: each level is the depth where
one begins, counted from the top of the water, and the last one goes down to the sea floor. Only an
operation makes them (``layer_integrals``), so a model's data can't have it (``LEVEL_KINDS``)."""
LEVEL_KINDS = ("pressure", "depth", "height", "model", "sigma2")
LEVEL_AT = "level_at"
EDGES = "edges"
"""``level_at: edges`` on the level coordinate: the values are at the edges of the layers."""
LEVEL_EDGE = "level_edge"
"""The dimension of a grid's field at the edges of the layers, whose geometry has a ``level`` for
the layers. Beside data at the edges it becomes the data's ``level`` (ADR 0088)."""
LEVEL_TERM = "level_term_"
LEVEL_TERM_BOUNDS = "level_term_bounds_"
ACCUMULATED = "accumulated"

SUPPORT = (
    TIME_BOUNDS,
    LEVEL_BOUNDS,
    *VERTICES,
    *(n for parts in ACROSS for n in parts),
    *MOVE_PARTS,
)
"""Variables that describe a coordinate or the grid (bounds, corners, paths, moves), not model data.
Recipes and finishing carry them along for the kinds (ADR 0009). The terms of a level's formula are
support variables too; their names depend on the formula (``support``)."""

Clock = tuple[int, int, int, int, int, int]
"""Year, month, day, hour, minute, second."""


def as_float64(values: np.ndarray) -> np.ndarray:
    """float64 values; float32 ones by their shortest decimal, which is what was meant
    (XIOS writes coordinates as float32: 0.45, not 0.44999998807907104).

    >>> as_float64(np.array([0.45], dtype="float32")).tolist()
    [0.45]
    """
    if values.dtype == np.float32:
        return values.astype(str).astype("float64")
    return values.astype("float64")


def timestamp(t: Any) -> Any:
    """A time value with ``year``: cftime as it is, numpy datetimes as pandas timestamps."""
    return t if hasattr(t, "year") else pd.Timestamp(t)


def clock(t: Any) -> Clock:
    """A time value, cftime or numpy, to the second.

    >>> clock(np.datetime64("1850-01-16T12:00"))
    (1850, 1, 16, 12, 0, 0)
    """
    t = timestamp(t)
    return (int(t.year), int(t.month), int(t.day), int(t.hour), int(t.minute), int(t.second))


def days_from(day: Clock, t: Any) -> float:
    """Days from ``day`` to ``t``, in ``t``'s calendar.

    >>> days_from((1850, 1, 1, 0, 0, 0), np.datetime64("1850-01-02T12:00"))
    1.5
    """
    t = timestamp(t)
    year, month, dom, hour, minute, second = day
    start = t.replace(
        year=year, month=month, day=dom, hour=hour, minute=minute, second=second, microsecond=0
    )
    return (t - start).total_seconds() / 86400.0


HELPER_DIMS = frozenset({BOUND, VERTEX})
"""Dimensions only support variables have."""

CALENDAR_SYNONYMS = {"gregorian": "standard", "365_day": "noleap", "366_day": "all_leap"}
"""CF's other names for a calendar."""
GREGORIAN_START = (1582, 10, 15)
"""``standard`` and ``proleptic_gregorian`` give the same dates from here on."""


def layout(ds: xr.Dataset) -> str | None:
    """``regular``, ``unstructured``, or None when the dataset has no horizontal plane: no
    horizontal dimension, or latitudes alone."""
    if CELL in ds.dims:
        return "unstructured"
    if LON in ds.dims:
        return "regular"
    return None


def calendar(ds: xr.Dataset) -> str | None:
    """The calendar the reader kept from the files (``time``'s encoding, else its attributes);
    None without one."""
    if TIME not in ds.variables:
        return None
    return ds[TIME].encoding.get("calendar") or ds[TIME].attrs.get("calendar")


def since_gregorian_start(times: np.ndarray) -> bool:
    """Whether every date is on or after 1582-10-15, where ``standard`` and
    ``proleptic_gregorian`` are the same.

    >>> since_gregorian_start(np.array(["1582-10-14", "1850-01-01"], dtype="datetime64[s]"))
    False
    """
    if np.issubdtype(times.dtype, np.datetime64):
        earliest = times.min().astype("datetime64[D]").item()
        first = (earliest.year, earliest.month, earliest.day)
    else:
        first = min((t.year, t.month, t.day) for t in times.ravel())
    return first >= GREGORIAN_START


def calendar_problem(ds: xr.Dataset, declared: str) -> str | None:
    """What is wrong when the files' calendar isn't the one the model description declares;
    None when they agree, or when the data has no time or no calendar. CF's synonyms agree, and
    so do ``standard`` and ``proleptic_gregorian`` for dates from 1582-10-15 on.

    >>> ds = xr.Dataset(coords={"time": np.array(["1850-01-16"], dtype="datetime64[s]")})
    >>> ds["time"].encoding["calendar"] = "gregorian"
    >>> calendar_problem(ds, "standard"), calendar_problem(ds, "proleptic_gregorian")
    (None, None)
    >>> calendar_problem(ds, "noleap")
    "the model description says calendar 'noleap', the files 'gregorian'"
    """
    said = calendar(ds)
    if said is None:
        return None
    names = {CALENDAR_SYNONYMS.get(n, n) for n in (str(said).lower(), str(declared).lower())}
    if len(names) == 1:
        return None
    if names == {"standard", "proleptic_gregorian"}:
        dates = [np.asarray(ds[n].values).ravel() for n in (TIME, TIME_BOUNDS) if n in ds.variables]
        if all(since_gregorian_start(d) for d in dates if d.size):
            return None
    return f"the model description says calendar {declared!r}, the files {said!r}"


def support(ds: xr.Dataset) -> list[str]:
    """The support variables ``ds`` has: ``SUPPORT``, then the terms of its levels' formula.

    >>> support(xr.Dataset({"level_term_b": 0, "x": 0, "time_bounds": 0}))
    ['time_bounds', 'level_term_b']
    """
    terms = sorted(str(n) for n in ds.variables if str(n).startswith(LEVEL_TERM))
    return [*(n for n in SUPPORT if n in ds.variables), *terms]


def on_edges(x: xr.DataArray | xr.Dataset) -> bool:
    """Whether ``x`` has its values at the edges of the layers, not in them.

    >>> level = xr.DataArray([0.0, 5.0], dims="level", attrs={"level_at": "edges"})
    >>> on_edges(xr.DataArray([1.0, 2.0], dims="level", coords={"level": level}))
    True
    """
    return LEVEL in x.dims and LEVEL in x.coords and x[LEVEL].attrs.get(LEVEL_AT) == EDGES


def level_terms(ds: xr.Dataset) -> list[str]:
    """The names, as in the formula, of the terms ``ds`` has for its levels.

    >>> level_terms(xr.Dataset({"level_term_b": 0, "level_term_bounds_b": 0}))
    ['b']
    """
    return [
        n.removeprefix(LEVEL_TERM)
        for n in support(ds)
        if n.startswith(LEVEL_TERM) and not n.startswith(LEVEL_TERM_BOUNDS)
    ]


def data_variables(ds: xr.Dataset) -> list[str]:
    """The variables that hold model data: not coordinates or bounds. Sorted."""
    known = support(ds)
    return sorted(str(n) for n in ds.data_vars if n not in known)


def problems(ds: xr.Dataset) -> list[str]:
    """Everything about ``ds`` that isn't canonical, in a stable order. Empty when it is."""
    found: list[str] = []
    for dim in sorted(str(d) for d in ds.dims):
        if dim not in DIMS | PATH_DIMS | MOVE_DIMS:
            found.append(f"dimension {dim!r} is not canonical (known: {', '.join(sorted(DIMS))})")
    found += _time(ds) + _horizontal(ds) + _degrees(ds) + _vertical(ds) + _categories(ds)
    found += _paths(ds) + _moves(ds) + _variables(ds)
    return found


def require(ds: xr.Dataset, source: str) -> xr.Dataset:
    """``ds`` if canonical; otherwise an error naming ``source`` (a reader) and every problem."""
    found = problems(ds)
    if found:
        raise MipwrightError(
            "canonical", f"{source} returned a dataset that isn't canonical", tuple(found)
        )
    return ds


def _time(ds: xr.Dataset) -> list[str]:
    if TIME not in ds.dims:
        return [f"{TIME_BOUNDS} without a {TIME} dimension"] if TIME_BOUNDS in ds else []
    found = [] if TIME in ds.coords else [f"dimension {TIME!r} has no coordinate"]
    if TIME_BOUNDS in ds and ds[TIME_BOUNDS].dims != (TIME, BOUND):
        found.append(f"{TIME_BOUNDS} has dimensions {ds[TIME_BOUNDS].dims}, expected (time, bound)")
    return found


def _horizontal(ds: xr.Dataset) -> list[str]:
    kind = layout(ds)
    if kind == "unstructured":
        found = [f"both {CELL!r} and {d!r}: pick one layout" for d in (LAT, LON) if d in ds.dims]
        for name in (LAT, LON):
            if name not in ds.coords or ds[name].dims != (CELL,):
                found.append(f"unstructured layout needs coordinate {name}({CELL})")
        for name in VERTICES:
            if name in ds and ds[name].dims != (CELL, VERTEX):
                found.append(f"{name} has dimensions {ds[name].dims}, expected (cell, vertex)")
        return found
    if kind == "regular":
        found = []
        for name in (LAT, LON):
            if name not in ds.dims:
                found.append(f"regular layout needs dimension {name!r}")
            elif name not in ds.coords or ds[name].dims != (name,):
                found.append(f"dimension {name!r} needs a 1-D coordinate {name}({name})")
        return found
    if LAT in ds.dims and (LAT not in ds.coords or ds[LAT].dims != (LAT,)):
        return [f"dimension {LAT!r} needs a 1-D coordinate {LAT}({LAT})"]
    return []


def _degrees(ds: xr.Dataset) -> list[str]:
    """Coordinates that look like radians (ICON writes them). Finishing calls every number degrees,
    and turns negative longitudes to just below 360, so it has to be noticed before."""
    if LAT not in ds.variables or LON not in ds.variables:
        return []
    lat, lon = (np.asarray(ds[name].values) for name in (LAT, LON))
    lat, lon = lat[np.isfinite(lat)], lon[np.isfinite(lon)]
    if not lat.size or not lon.size:
        return []
    south, north, west, east = lat.min(), lat.max(), lon.min(), lon.max()
    slack = 1e-6  # float32 rounds pi up
    if max(-south, north) > np.pi / 2 + slack or not np.pi < east - west <= 2 * np.pi + slack:
        return []
    return [
        f"{LAT} spans {south:.3g} to {north:.3g} and {LON} {west:.3g} to {east:.3g}: "
        "radians? (a global grid in degrees spans more)"
    ]


def _vertical(ds: xr.Dataset) -> list[str]:
    if LEVEL not in ds.dims:
        named = [n for n in support(ds) if n == LEVEL_BOUNDS or n.startswith(LEVEL_TERM)]
        return [f"{n} without a {LEVEL} dimension" for n in named]
    if LEVEL not in ds.coords:
        return [f"dimension {LEVEL!r} has no coordinate"]
    attrs = ds[LEVEL].attrs
    found = []
    if not attrs.get("units"):
        found.append(f"{LEVEL} has no units")
    if attrs.get("positive") not in ("up", "down"):
        found.append(f"{LEVEL} needs positive 'up' or 'down', has {attrs.get('positive')!r}")
    if attrs.get("level_kind") not in (*LEVEL_KINDS, WATER_COLUMN):
        found.append(
            f"{LEVEL} needs level_kind, one of {', '.join(LEVEL_KINDS)}; "
            f"has {attrs.get('level_kind')!r}"
        )
    at = attrs.get(LEVEL_AT, EDGES)
    if at != EDGES:
        found.append(f"{LEVEL} has {LEVEL_AT} {at!r}; it is {EDGES!r}, or not there for layers")
    if on_edges(ds) and LEVEL_BOUNDS in ds:
        found.append(f"{LEVEL} is at the edges of the layers, and edges have no {LEVEL_BOUNDS}")
    if LEVEL_BOUNDS in ds and ds[LEVEL_BOUNDS].dims != (LEVEL, BOUND):
        found.append(
            f"{LEVEL_BOUNDS} has dimensions {ds[LEVEL_BOUNDS].dims}, expected (level, bound)"
        )
    terms = level_terms(ds)
    for name in terms:
        if not ds[LEVEL_TERM + name].attrs.get("units"):
            found.append(f"{LEVEL_TERM}{name} has no units")
    for bounds in (n for n in support(ds) if n.startswith(LEVEL_TERM_BOUNDS)):
        if bounds.removeprefix(LEVEL_TERM_BOUNDS) not in terms:
            found.append(f"{bounds} without {LEVEL_TERM}{bounds.removeprefix(LEVEL_TERM_BOUNDS)}")
        if on_edges(ds):
            found.append(f"{LEVEL} is at the edges of the layers, and edges have no {bounds}")
        if ds[bounds].dims != (LEVEL, BOUND):
            found.append(f"{bounds} has dimensions {ds[bounds].dims}, expected (level, bound)")
    return found


def _categories(ds: xr.Dataset) -> list[str]:
    if CATEGORY not in ds.dims:
        return []
    if CATEGORY not in ds.coords:
        return [f"dimension {CATEGORY!r} has no coordinate (the names of the categories)"]
    names = ds[CATEGORY].values.tolist()
    if other := [n for n in names if not isinstance(n, str) or not n]:
        return [f"{CATEGORY} needs a name for each category, has {', '.join(map(repr, other))}"]
    if twice := sorted({n for n in names if names.count(n) > 1}):
        return [f"{CATEGORY} has {', '.join(map(repr, twice))} more than once"]
    return []


def _paths(ds: xr.Dataset) -> list[str]:
    given = {
        what: parts
        for what, parts in zip(("paths", "openings", "cells"), ACROSS, strict=True)
        if any(n in ds.variables for n in parts)
    }
    if not given:
        return []
    found = []
    for what, parts in given.items():
        found += [f"{what} without {n}" for n in parts if n not in ds.variables]
        found += [
            f"{n} has dimensions {ds[n].dims}, expected ({', '.join(dims)})"
            for n, dims in parts.items()
            if n in ds.variables and ds[n].dims != dims
        ]
    found += [
        f"dimension {d!r} has no coordinate"
        for d in (PATH_LATITUDE, PATH_BASIN)
        if d in ds.dims and d not in ds.coords
    ]
    if "cells" in given and PATH_LATITUDE not in ds.dims:
        found.append(f"cells without the coordinate {PATH_LATITUDE}")
    for name in ("path_eastward", "path_northward", "opening_eastward", "opening_northward"):
        if name in ds.variables and ds[name].attrs.get("units") != "m":
            found.append(f"{name} needs units m, has {ds[name].attrs.get('units')!r}")
    return found


def _moves(ds: xr.Dataset) -> list[str]:
    if not any(n in ds.variables for n in MOVE_PARTS):
        return []
    found = [f"moves without {n}" for n in MOVE_PARTS if n not in ds.variables]
    found += [
        f"{n} has dimensions {ds[n].dims}, expected ({MOVE_PIECE})"
        for n in MOVE_PARTS
        if n in ds.variables and ds[n].dims != (MOVE_PIECE,)
    ]
    found += [
        f"moves without the coordinate {d}" for d in (MOVE_LAT, MOVE_LON) if d not in ds.coords
    ]
    return found


def _variables(ds: xr.Dataset) -> list[str]:
    names = data_variables(ds)
    found = [] if names else ["no data variable"]
    for name in names:
        da = ds[name]
        if not da.attrs.get("units"):
            found.append(f"{name}: no units")
        # a derived input can be on latitudes and basins, beside data with a ``lat`` for each cell
        extra = sorted(str(d) for d in da.dims if d not in DIMS | {PATH_LATITUDE, PATH_BASIN})
        if extra:
            found.append(f"{name}: dimensions {', '.join(extra)} are not canonical")
    return found
