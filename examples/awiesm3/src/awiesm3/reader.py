"""The XIOS reader: AWI-ESM3 output files (OpenIFS and FESOM) to mipwright's canonical form.

What XIOS writes and what this reader does with it:

- time is ``time_counter`` with ``time_counter_bounds(time_counter, axis_nbounds)``: renamed to
  ``time`` and ``time_bounds(time, bound)``. ``time_centered`` or ``time_instant`` (and their
  bounds) are dropped, also from the data variables' ``coordinates`` encoding.
- snapshots (``instant``) have ``time_counter_bounds`` too, both equal to the instant. A snapshot
  covers no interval, so they are dropped. Bounds with an interval contradict ``instant``: they
  stay, and the run refuses the input.
- a snapshot is stamped at the end of its step, so the one at January 1st, 00:00 is the last in
  the file of the year before: ``files`` finds that file too, and the run cuts the rest of it.
- the wave model's files (``wam_1mo.*``, ``*.wam_3h.*``) have ``time`` and ``time_bounds``, and the
  rest as the native grid files below.
- pressure levels are ``pressure_levels`` (``pressure_levels_7h``... in the sub-daily files) in Pa
  marked ``positive: up``, which is wrong for pressure: the level becomes ``level`` with
  ``positive: down`` and the ``level_kind`` the model description gives.
- model levels are ``model_levels``, numbered from 1 at the top of the atmosphere and marked
  ``positive: up``, which is wrong too. The files say no more about them: their values and the
  terms of their formula come from the grid's geometry (``openifs_levels``).
- the lowest model level on its own is ``model_levels_lowest``, one layer: it is dropped, so the
  field has no level.
- native grid files (``atmos_day_minmax_*``) have ``cell`` with ``lat(cell)``, ``lon(cell)`` and
  the corners ``bounds_lat``/``bounds_lon`` (``cell``, ``nvertex``): the corners become
  ``lat_vertices``/``lon_vertices`` (``cell``, ``vertex``).
- FESOM files (``<VAR>.fesom.<year>.nc``) have ``time`` with ``time_bounds``, nodes ``nod2``
  with 8 corners (padded by repeating one), and z-levels ``nz`` (mid-points, positive down):
  ``nod2`` becomes ``cell`` and ``nz`` becomes ``level``. The vertical velocity is on ``nz1``, the
  edges between the layers: also ``level``, with ``level_at: edges`` (ADR 0062), once its depths
  are the edges of the mesh's layers. The daily surface files
  (``<VAR>_sfc.fesom.<year>.nc``) have one layer ``nz_sfc``, the uppermost: it is dropped, so
  the field has no level (ADR 0018), once its depth is the mesh's top layer's. The files have
  no level bounds and open cells at the coast: bounds, centres and corners come from the
  grid's geometry (``fesom_mesh``), whose levels and centres must match the files'.
- FESOM's fields on the triangles of its mesh have ``elem`` in place of ``nod2``, with 3 corners.
  The centre in the files is up to 0.17 degrees off the middle of the triangle near the pole, so
  the middle of the file's corners takes its place, and that is what must match the mesh
  (``fesom_triangles``).
- FESOM's fields in classes of density have ``std_dens`` in place of ``nz``: the values of sigma-2
  that it sorts the water by. It becomes ``level`` (``level_kind: sigma2``). The bounds go from
  halfway to the lighter value to halfway to the denser one, which is how FESOM shares out a layer
  that lies across several values. The first begins and the last ends at its own value.
- FESOM's means and sums over the globe or a hemisphere (``volo``, ``siarean``) have only
  ``time``. The model description names their region (``one_number_for``), and they get no cells.
- XIOS's ``online_operation`` says how a variable was sampled in time: it becomes the canonical
  ``time_method`` (``average`` mean, ``instant`` point, ``maximum``, ``minimum``, ``accumulate``
  sum; ``once``, for fields without time, none). Other XIOS attributes (``interval_*``, its
  ``cell_methods``) and on-disk encodings (blosc compression, chunk sizes) are dropped: the
  output gets everything from the spec. Units come from the file, filled from the model
  description only where missing, or replaced by a reviewed correction (``units_correction``).
  Units that don't come from the file say where they came from (``units_source``,
  ``units_note``), and the run record keeps that.

Files are opened lazily and each variable becomes a dask array with one time step per chunk
(one chunk if it has no time), so joining years reads no data: the writer reads it chunk by
chunk. Only coordinates (centres, corners, levels, times) are read, for the checks.

Hourly files hold each time step apart, its time stamp too: 8760 small pieces a year, and on Lustre
each one is waited for. Such a file is read once from front to back when it is opened, and what it
holds is thrown away: the pieces then come from the system's file cache. On Levante that takes about
a second when the file system is quiet. Side by side on one node, an hourly year took 72 s with it
and 231 to 253 s without (2026-12-23).
"""

import math
from collections.abc import Sequence
from pathlib import Path

import netCDF4
import numpy as np
import xarray as xr

from awiesm3.fesom_triangles import middle, on_sphere
from mipwright import canonical
from mipwright.errors import MipwrightError
from mipwright.model import (
    Geometry,
    ModelVariable,
    by_file_name,
    same_in_every_file,
    year_files,
)
from mipwright.units import resolve

TIME = "time_counter"
TIME_BOUNDS = "time_counter_bounds"
NBOUNDS = "axis_nbounds"
LEVELS = ("pressure_levels", "pressure_levels_3", "pressure_levels_6", "pressure_levels_7h", "nz")
AROUND_200 = "nz_200"  # FESOM: the two mid-points around 200 m
EDGES = "nz1"  # FESOM: the edges between its layers. In the mesh's own file nz1 are the mid-points
MODEL_LEVELS = "model_levels"
CLASSES = "std_dens"  # FESOM: classes of potential density referenced to 2000 dbar
SURFACE = "nz_sfc"  # FESOM's daily surface files: the uppermost layer only
LOWEST = "model_levels_lowest"  # OpenIFS: the lowest model level only
NODES = "nod2"
TRIANGLES = "elem"
VERTEX = "nvertex"
CORNERS = {"bounds_lat": canonical.VERTICES[0], "bounds_lon": canonical.VERTICES[1]}
# Numpy's usual nanoseconds end in the year 2262, and xarray gives later files another type of date.
DATES = xr.coders.CFDatetimeCoder(time_unit="us")
DROP = ("time_centered", "time_centered_bounds", "time_instant", "time_instant_bounds")
# Level kinds whose direction XIOS gets wrong, and the right one.
POSITIVE = {"pressure": "down", "model": "down", "sigma2": "down"}


def to_canonical(raw: xr.Dataset, variable: ModelVariable) -> xr.Dataset:
    """One variable of one XIOS dataset (as ``xr.open_dataset`` decodes it) in canonical form."""
    name, source = variable.name, variable.in_file
    if source not in raw.data_vars:
        found = ", ".join(sorted(map(str, raw.data_vars)))
        what = name if source == name else f"{name} ({source} in the files)"
        raise MipwrightError("model", f"{what}: not in the file (it has {found})")
    raw = raw.rename({source: name}) if source != name else raw
    keep = [name, *(v for v in (TIME_BOUNDS, canonical.TIME_BOUNDS, *CORNERS) if v in raw)]
    ds = raw[keep].drop_vars([v for v in DROP if v in raw[keep].coords])
    for single in {SURFACE, LOWEST} & set(ds[name].dims):
        if ds.sizes[single] != 1:
            raise MipwrightError(
                "model", f"{name}: {ds.sizes[single]} layers on {single}, expected one"
            )
        ds = ds.squeeze(single, drop=True)
    ds = ds.rename(
        {
            k: v
            for k, v in {
                TIME: canonical.TIME,
                TIME_BOUNDS: canonical.TIME_BOUNDS,
                NBOUNDS: canonical.BOUND,
                **dict.fromkeys(
                    (*LEVELS, EDGES, AROUND_200, MODEL_LEVELS, CLASSES), canonical.LEVEL
                ),
                NODES: canonical.CELL,
                TRIANGLES: canonical.CELL,
                VERTEX: canonical.VERTEX,
                **CORNERS,
            }.items()
            if k in ds.variables or k in ds.dims
        }
    )
    if TRIANGLES in raw[name].dims and all(v in ds for v in canonical.VERTICES):
        lat, lon = middle(*(ds[v].values for v in canonical.VERTICES))
        ds = ds.assign_coords(lat=(canonical.CELL, lat), lon=(canonical.CELL, lon))
    ds = ds.copy()  # own attrs and encodings: never change the opened file's dataset
    method = time_method(name, raw[name].attrs.get("online_operation"))
    if (method or variable.time_method) == "point" and no_interval(ds):
        ds = ds.drop_vars(canonical.TIME_BOUNDS)
    for var in ds.variables.values():
        calendar = var.encoding.get("calendar")
        var.encoding = {"calendar": calendar} if calendar else {}

    if canonical.LEVEL in ds.dims:
        if variable.level_kind is None:
            raise MipwrightError(
                "model", f"{name}: has levels; the model description gives no level_kind"
            )
        level = ds[canonical.LEVEL]
        ds = ds.assign_coords(
            {canonical.LEVEL: level.copy(data=canonical.as_float64(level.values))}
        )
        ds[canonical.LEVEL].attrs = {
            "units": level.attrs.get("units", ""),
            "positive": POSITIVE.get(variable.level_kind, level.attrs.get("positive", "")),
            "level_kind": variable.level_kind,
        }

    units = resolve(name, raw[name].attrs.get("units"), variable.units, variable.units_correction)
    attrs = {"units": units.units}
    if units.source != "file":
        attrs |= {"units_source": units.source, "units_note": units.note}
    if variable.accumulated:
        attrs[canonical.ACCUMULATED] = variable.accumulated
    if method:
        attrs["time_method"] = method
    ds[name].attrs = attrs
    for coord in (canonical.LAT, canonical.LON, canonical.TIME, *canonical.VERTICES):
        if coord in ds.variables:
            ds[coord].attrs = {}
    return ds


def no_interval(ds: xr.Dataset) -> bool:
    """Whether every time bound is the time stamp itself, as XIOS writes them for snapshots."""
    if canonical.TIME_BOUNDS not in ds:
        return False
    return bool((ds[canonical.TIME_BOUNDS] == ds[canonical.TIME]).all())


def ends_with_snapshot_of(path: Path, variable: ModelVariable, year: int) -> bool:
    """Whether ``path`` holds snapshots of ``variable``, or values that are given at the end of
    their step (``at_end_of_step``), the last one stamped in ``year``. Only
    the header and the last time stamp are read, not a year of hours."""
    try:
        with netCDF4.Dataset(path) as raw:
            var = raw.variables.get(variable.in_file)
            axis = next((n for n in (TIME, canonical.TIME) if n in raw.variables), TIME)
            time = raw.variables.get(axis)
            if var is None or time is None or axis not in var.dimensions or not time.size:
                return False
            operation = getattr(var, "online_operation", None)
            method = time_method(variable.name, operation) or variable.time_method
            stamp = time[-1:]
            if variable.at_end_of_step is not None:  # the run puts each value there
                stamp = raw.variables[time.bounds][-1:, 1]
            elif method != "point":
                return False
            calendar = getattr(time, "calendar", "standard")
            [last] = np.asarray(netCDF4.num2date(stamp, time.units, calendar))
            return last.year == year
    except (OSError, ValueError, AttributeError) as err:
        raise MipwrightError("model", f"can't read {path}: {err}") from err


OPERATIONS = {
    "average": "mean",
    "instant": "point",
    "maximum": "maximum",
    "minimum": "minimum",
    "accumulate": "sum",
    "once": None,
}
"""XIOS ``online_operation`` to the CF time method (``once``: a field without time)."""


def time_method(name: str, operation: str | None) -> str | None:
    """The time method XIOS's ``online_operation`` says, None when it says none.

    >>> time_method("tasmax", "maximum"), time_method("2t", "average"), time_method("x", None)
    ('maximum', 'mean', None)
    """
    if operation is None:
        return None
    if operation not in OPERATIONS:
        raise MipwrightError(
            "model",
            f"{name}: XIOS online_operation {operation!r} is not one this reader knows "
            f"({', '.join(OPERATIONS)})",
        )
    return OPERATIONS[operation]


def lazy(ds: xr.Dataset, name: str) -> xr.Dataset:
    """``ds`` with its data variable as a dask array, one time step per chunk."""
    chunks = {canonical.TIME: 1} if canonical.TIME in ds[name].dims else {}
    return ds.assign({name: ds[name].chunk(chunks or -1)})


def coordinates(ds: xr.Dataset) -> str:
    """Sizes and, with a time axis, its first and last stamp, for an error."""
    said = ", ".join(f"{d}={n}" for d, n in ds.sizes.items() if d != canonical.BOUND)
    if not ds.sizes.get(canonical.TIME):
        return said
    first, last = (str(ds[canonical.TIME].values[i])[:16] for i in (0, -1))
    return f"{said}; {first} to {last}"


def surface_is_top_layer(raw: xr.Dataset, geometry: xr.Dataset, path: Path) -> None:
    """A surface file's one layer (``nz_sfc``) must be the mesh's uppermost."""
    if SURFACE not in raw.variables or canonical.LEVEL not in geometry:
        return
    have = float(np.abs(raw[SURFACE].values).ravel()[0])
    top = float(np.abs(geometry[canonical.LEVEL].values).min())
    if abs(have - top) > 1e-3:
        raise MipwrightError(
            "model",
            f"{path.name}: its surface layer is at {have} m, the mesh's top mid-point at {top} m "
            "(wrong mesh?)",
        )


def with_level_bounds(ds: xr.Dataset, geometry: xr.Dataset) -> xr.Dataset:
    """``ds`` with the geometry's levels and ``level_bounds``, if it has bounds. The geometry's
    levels must be the files' levels; the files have them as float32, so the mesh's replace them.
    Files with the depths of the layers' edges get those of the mesh, and no bounds."""
    if canonical.LEVEL_BOUNDS not in geometry:
        return ds
    have = np.asarray(ds[canonical.LEVEL].values)
    want = np.asarray(geometry[canonical.LEVEL].values)
    layers = np.asarray(geometry[canonical.LEVEL_BOUNDS].values)
    edges = np.append(layers[:, 0], layers[-1, 1])
    if have.shape == edges.shape and np.allclose(np.abs(have), edges, rtol=0, atol=1e-3):
        level = ds[canonical.LEVEL].copy(data=edges.astype("float64"))
        level.attrs[canonical.LEVEL_AT] = canonical.EDGES
        return ds.assign_coords({canonical.LEVEL: level})
    if have.shape != want.shape or not np.allclose(have, want, rtol=0, atol=1e-3):
        raise MipwrightError(
            "model",
            f"the files' {have.size} levels are not the mesh's {want.size} mid-points "
            f"or their {edges.size} edges (wrong mesh?)",
            (f"files: {have.tolist()}", f"mesh: {want.tolist()}"),
        )
    bounds = geometry[canonical.LEVEL_BOUNDS].variable.copy(deep=False)
    level = ds[canonical.LEVEL].copy(data=want.astype("float64"))
    return ds.assign_coords({canonical.LEVEL: level}).assign({canonical.LEVEL_BOUNDS: bounds})


def with_class_bounds(ds: xr.Dataset) -> xr.Dataset:
    """``ds`` with the bounds of its classes of density: halfway to the next value on either side,
    and the value itself at the two ends (``diag_densMOC`` in FESOM)."""
    value = np.asarray(ds[canonical.LEVEL].values, dtype="float64")
    if not np.all(np.diff(value) > 0):
        raise MipwrightError("model", f"{CLASSES}: the values of the classes don't increase")
    halfway = (value[:-1] + value[1:]) / 2
    edge = np.concatenate([value[:1], halfway, value[-1:]])
    bounds = np.stack([edge[:-1], edge[1:]], axis=1)
    return ds.assign({canonical.LEVEL_BOUNDS: ((canonical.LEVEL, canonical.BOUND), bounds)})


def with_neighbours(ds: xr.Dataset, geometry: xr.Dataset) -> xr.Dataset:
    """``ds``, whose files have a few of the mesh's mid-points only (``nz_200``), with the mesh's
    depths and bounds of these. They must be next to each other in the mesh, so that a value between
    them is between the right two."""
    if canonical.LEVEL_BOUNDS not in geometry:
        return ds
    have = np.asarray(ds[canonical.LEVEL].values)
    want = np.asarray(geometry[canonical.LEVEL].values)
    start = int(np.abs(want - have[0]).argmin())
    part = slice(start, start + have.size)
    if have.shape != want[part].shape or not np.allclose(have, want[part], rtol=0, atol=1e-3):
        raise MipwrightError(
            "model",
            f"the files' {have.size} levels are not neighbours among the mesh's {want.size} "
            "mid-points (wrong mesh?)",
            (f"files: {have.tolist()}", f"mesh: {want.tolist()}"),
        )
    return with_level_bounds(ds, geometry.isel({canonical.LEVEL: part}))


def with_model_levels(ds: xr.Dataset, geometry: xr.Dataset) -> xr.Dataset:
    """``ds`` with the geometry's levels, their bounds and the terms of their formula in place of
    the files' numbers, which must count the same levels from 1 at the top."""
    names = [n for n in canonical.support(geometry) if n.startswith("level_")]
    if not canonical.level_terms(geometry):
        raise MipwrightError("model", "the files are on model levels, and their grid has none")
    have = np.asarray(ds[canonical.LEVEL].values)
    count = geometry.sizes[canonical.LEVEL]
    if not np.array_equal(have, np.arange(1, count + 1)):
        raise MipwrightError(
            "model",
            f"the files' levels are {have.size}, numbered {have[0]:g} to {have[-1]:g}; the grid "
            f"has {count}, numbered from 1 at the top (the table of another resolution?)",
        )
    return ds.assign_coords({canonical.LEVEL: geometry[canonical.LEVEL].variable}).assign(
        {n: geometry[n].variable for n in names}
    )


CENTRE_TOLERANCE = 0.01  # degrees: XIOS's float32 centres vs the mesh's doubles (CORE3: 0.006)


def with_cells(ds: xr.Dataset, geometry: xr.Dataset) -> xr.Dataset:
    """``ds`` with the geometry's centres and corners in place of the file's. The centres must be
    within ``CENTRE_TOLERANCE`` of each other on the sphere: near a pole, a small distance is
    many degrees of longitude."""
    if canonical.CELL not in ds.dims or ds.sizes[canonical.CELL] != geometry.sizes[canonical.CELL]:
        raise MipwrightError(
            "model",
            f"the files have {ds.sizes.get(canonical.CELL)} cells, the mesh "
            f"{geometry.sizes[canonical.CELL]} (wrong mesh?)",
        )
    have, want = (
        on_sphere(d[canonical.LAT].values, d[canonical.LON].values) for d in (ds, geometry)
    )
    apart = np.rad2deg(2 * np.arcsin(np.clip(np.linalg.norm(have - want, axis=-1) / 2, 0, 1)))
    off = int(np.count_nonzero(~(apart <= CENTRE_TOLERANCE)))  # a missing centre is off too
    if off:
        raise MipwrightError(
            "model",
            f"{off} cell centre(s) in the files differ from the mesh's by more than "
            f"{CENTRE_TOLERANCE} degrees (wrong mesh?)",
        )
    names = [canonical.LAT, canonical.LON, *canonical.VERTICES]
    out = ds.drop_vars([n for n in names if n in ds.variables])
    return out.assign_coords({n: geometry[n].variable for n in names})


MANY_STEPS = 1000  # a year of 6-hourly data has 1460; a year of days is read as it is
SMALL_PIECE = 4 * 1024 * 1024  # bytes; larger ones are read fast enough one by one
READ_AT_ONCE = 16 * 1024 * 1024


def in_small_pieces(path: Path) -> bool:
    """Whether a variable of the file is in many small chunks of one time step each. Only the
    header is read: xarray reads the whole time axis when it opens a file, piece by piece."""
    with netCDF4.Dataset(path) as file:
        for variable in file.variables.values():
            chunk = variable.chunking()
            if not isinstance(chunk, list) or chunk[:1] != [1] or variable.shape[0] < MANY_STEPS:
                continue
            if math.prod(chunk) * np.dtype(variable.dtype).itemsize < SMALL_PIECE:
                return True
    return False


def read_ahead(path: Path) -> None:
    """Read the file once in order, so that the system has it in its cache."""
    buffer = bytearray(READ_AT_ONCE)
    with path.open("rb", buffering=0) as file:
        while file.readinto(buffer):
            pass


def opened(path: Path) -> xr.Dataset:
    """The file's dataset, lazy; a file that can't be read is named."""
    try:
        if in_small_pieces(path):
            read_ahead(path)
        return xr.open_dataset(path, decode_times=DATES, decode_timedelta=False)
    except (OSError, ValueError) as err:  # xarray says ValueError when no backend knows the file
        raise MipwrightError("model", f"can't read {path}: {err}") from err


def joined_in_time(
    name: str, found: Sequence[tuple[Path, xr.Dataset]], *, corners: bool = True
) -> xr.Dataset:
    """One variable's pieces from its files, in time order, once they agree
    (``same_in_every_file``; ``corners=False`` if the mesh's replace the files'). A field without
    time (XIOS ``once``) is the same in every file: the first is taken."""
    same_in_every_file(name, found, corners=corners)
    timed = [canonical.TIME in ds[name].dims for _, ds in found]
    if not any(timed):
        return found[0][1]
    try:
        if not all(timed):
            raise ValueError("some have no time")
        return xr.concat(
            [ds for _, ds in found],
            dim=canonical.TIME,
            data_vars="minimal",
            coords="minimal",
            compat="override",
            join="exact",
        ).sortby(canonical.TIME)
    except ValueError as err:  # xarray's AlignmentError is one
        raise MipwrightError(
            "model",
            f"{name}: its files don't fit together ({str(err).splitlines()[0]})",
            tuple(f"{path.name}: {coordinates(ds)}" for path, ds in found),
        ) from err


class XiosReader:
    """Registered as ``xios`` under ``mipwright.readers``."""

    name = "xios"

    def files(self, variable: ModelVariable, directory: Path, year: int) -> list[Path]:
        """The year's file and, for snapshots, the file before it if that one ends with the
        snapshot of January 1st, 00:00 (``FileFinder``). A simulation's first year has none
        before it; the run says that its first snapshot may be missing (``assumed_start``)."""
        before = [
            f
            for f in year_files(variable, directory, year - 1)
            if f.is_file() and ends_with_snapshot_of(f, variable, year)
        ]
        return [*before, *year_files(variable, directory, year)]

    def read(
        self, files: Sequence[Path], variables: Sequence[ModelVariable], geometry: Geometry | None
    ) -> xr.Dataset:
        """The variables from their files (in file name order), merged, in canonical form."""
        pieces: dict[str, list[tuple[Path, xr.Dataset]]] = {v.name: [] for v in variables}
        by_source = by_file_name(variables)
        few = False
        for path in sorted(files):
            raw = opened(path)
            if geometry is not None:
                surface_is_top_layer(raw, geometry.coords, path)
            few = few or AROUND_200 in raw.dims
            for source in sorted(set(map(str, raw.data_vars)) & by_source.keys()):
                name = by_source[source].name
                pieces[name].append((path, lazy(to_canonical(raw, by_source[source]), name)))
        empty = sorted(name for name, found in pieces.items() if not found)
        if empty:
            raise MipwrightError("model", f"no file has {', '.join(empty)}")
        from_mesh = geometry is not None and canonical.VERTICES[0] in geometry.coords
        joined = [
            joined_in_time(name, found, corners=not from_mesh)
            for name, found in sorted(pieces.items())
        ]
        attrs = {name: dict(ds[name].attrs) for ds in joined for name in ds.variables}
        try:
            merged = xr.merge(joined, join="exact", compat="no_conflicts", combine_attrs="drop")
        except xr.AlignmentError as err:
            raise MipwrightError(
                "model",
                "the variables' files don't have the same coordinates",
                tuple(
                    f"{name}: {coordinates(ds)}"
                    for name, ds in zip(sorted(pieces), joined, strict=True)
                ),
            ) from err
        for name, a in attrs.items():  # merge drops every variable's attributes
            merged[name].attrs = a
        in_classes = (
            canonical.LEVEL in merged.dims
            and merged[canonical.LEVEL].attrs["level_kind"] == "sigma2"
        )
        if in_classes:
            merged = with_class_bounds(merged)
        elif geometry is not None and canonical.LEVEL in merged.dims:
            on_model_levels = merged[canonical.LEVEL].attrs["level_kind"] == "model"
            whole = with_neighbours if few else with_level_bounds
            put = with_model_levels if on_model_levels else whole
            merged = put(merged, geometry.coords)
        on_cells = any(v.one_number_for is None for v in variables)
        if on_cells and geometry is not None and from_mesh:
            merged = with_cells(merged, geometry.coords)
        return canonical.require(merged, "the xios reader")


READER = XiosReader()
