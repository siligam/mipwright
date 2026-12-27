"""Axis kinds: each kind of axis knows how to finish canonical data and how to check the result.

A kind is the unit of structural extension. Time, a regular lat/lon plane, a cell index with
vertices, pressure levels, ocean depth: each is one module that implements ``AxisKind``. The core
loops over the spec's axes and asks each axis's kind; it never branches on layouts itself.

Kinds are registered under the entry point group ``mipwright.kinds`` (``plugins.py``); the
built-in ones go through the same group, so a plugin kind is no different from a built-in one.
Each kind says which CMOR table axes it takes (``claims``, ADR 0007).

The helpers below are for kind modules, built-in or plugin: the attributes an axis gets from
its spec, attribute checks, bounds checks, and coordinates read as doubles.

>>> axis = AxisSpec(kind="scalar", out_name="height", units="m", standard_name="height",
...                 value=2.0, attrs={"axis": "Z", "positive": "up", "long_name": "height"})
>>> coordinate_attrs(axis)
{'standard_name': 'height', 'long_name': 'height', 'units': 'm', 'axis': 'Z', 'positive': 'up'}
"""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Protocol, runtime_checkable

import numpy as np
import xarray as xr

from mipwright.errors import MipwrightError
from mipwright.findings import CheckResult
from mipwright.spec import AxisSpec, VariableSpec

CheckFunction = Callable[[xr.Dataset, VariableSpec, AxisSpec], CheckResult]


@dataclass(frozen=True)
class Check:
    """A named, cheap check of finished output: it reads attributes, dimensions and coordinate
    or bounds arrays, never a data variable's values."""

    name: str
    function: CheckFunction
    description: str

    def __call__(self, ds: xr.Dataset, spec: VariableSpec, axis: AxisSpec) -> CheckResult:
        return self.function(ds, spec, axis)


@runtime_checkable
class AxisKind(Protocol):
    """What a kind module provides.

    ``canonical_dims``: the canonical dimensions this kind turns into output (``("lat", "lon")``
    for ``regular_xy``, ``("cell",)`` for ``unstructured_xy``, ``()`` for a scalar).
    ``finish``: canonical data in, the same data with this axis as the spec wants it out
    (names, values, bounds, attributes). Metadata only, lazy data stays lazy, no I/O.
    ``checks``: what must hold for this axis in the finished output.
    ``claims``: whether this kind takes a CMOR table axis (name, coordinate table entry). A
    horizontal kind claims nothing: the grid chooses it.
    """

    name: str
    canonical_dims: tuple[str, ...]

    def claims(self, name: str, entry: Mapping[str, Any]) -> bool: ...

    def finish(self, ds: xr.Dataset, spec: VariableSpec, axis: AxisSpec) -> xr.Dataset: ...

    def checks(self) -> Sequence[Check]: ...


BNDS = "bnds"
"""The bounds dimension of the output files."""
STRLEN = "strlen"
"""The string-length dimension of text in the output files."""

# Spec attributes an output coordinate carries, in the order they are written.
_COORDINATE_ATTRS = ("standard_name", "long_name", "units", "axis", "positive")


def coordinate_attrs(axis: AxisSpec) -> dict[str, str]:
    """The attributes of an output coordinate, from its spec (only the ones that are set)."""
    found = {"standard_name": axis.standard_name, "units": axis.units, **axis.attrs}
    return {k: str(found[k]) for k in _COORDINATE_ATTRS if found.get(k)}


def bounds_name(axis: AxisSpec) -> str:
    """The name of an axis's bounds variable in the file: ``<name>_bnds``."""
    return f"{axis.out_name}_{BNDS}"


def bounded_attrs(axis: AxisSpec) -> dict[str, str]:
    """``coordinate_attrs``, with ``bounds`` when the table asks for bounds."""
    named = {"bounds": bounds_name(axis)} if axis.bounds else {}
    return coordinate_attrs(axis) | named


def lat_lon_parts(spec: VariableSpec, axis: AxisSpec) -> tuple[AxisSpec, AxisSpec]:
    """The latitude and longitude parts of a horizontal axis."""
    if len(axis.parts) != 2:
        raise MipwrightError("spec", f"{spec.name}: horizontal axis needs lat and lon parts")
    lat, lon = axis.parts
    return lat, lon


def attrs_problems(ds: xr.Dataset, name: str, expected: Mapping[str, str]) -> list[str]:
    """Where ``ds[name]``'s attributes differ from ``expected``; units in encoding count too."""
    if name not in ds.variables:
        return [f"no variable {name!r}"]
    var = ds[name]
    found = []
    for key, want in expected.items():
        have = var.attrs.get(key, var.encoding.get(key))
        if have != want:
            found.append(f"{name}: {key} is {have!r}, expected {want!r}")
    return found


def bounds_problems(ds: xr.Dataset, name: str, bounds: str, attribute: str = "bounds") -> list[str]:
    """Bounds of a 1-D coordinate: present, named in its ``attribute``, shaped (n, 2), each value
    inside its cell, and cells that touch. Reads only the coordinate and its bounds."""
    if name not in ds.variables:
        return [f"no variable {name!r}"]
    named = ds[name].attrs.get(attribute, ds[name].encoding.get(attribute))
    if named != bounds:
        return [f"{name}: {attribute} attribute is {named!r}, expected {bounds!r}"]
    if bounds not in ds.variables:
        return [f"{name}: no bounds variable {bounds!r}"]
    if ds[bounds].dims != (*ds[name].dims, BNDS) or ds[bounds].shape[-1] != 2:
        return [f"{bounds}: dimensions {ds[bounds].dims}, expected ({name}, {BNDS}) with 2 values"]
    values = np.asarray(ds[name].values)
    edges = np.asarray(ds[bounds].values)
    if np.issubdtype(values.dtype, np.datetime64) or values.dtype == object:
        origin = edges.flat[0]
        values, edges = as_seconds(values, origin), as_seconds(edges, origin)
    low, high = np.minimum(edges[:, 0], edges[:, 1]), np.maximum(edges[:, 0], edges[:, 1])
    missing = int(np.count_nonzero(~np.isfinite(values)) + np.count_nonzero(~np.isfinite(edges)))
    if missing:
        return [f"{name}: {missing} missing value(s) in it or its bounds"]
    found = []
    outside = int(np.count_nonzero((values < low) | (values > high)))
    if outside:
        found.append(f"{name}: {outside} value(s) outside their bounds")
    # measured against the cells, not the values: a long time axis has large values, and a
    # tolerance relative to those would hide a missing step
    width = np.minimum(high[1:] - low[1:], high[:-1] - low[:-1])
    if np.any(np.abs(edges[1:, 0] - edges[:-1, 1]) > 0.01 * width):
        found.append(f"{bounds}: cells don't touch (upper bound != next lower bound)")
    return found


def as_float64(values: np.ndarray) -> np.ndarray:
    """float64 values; float32 ones by their shortest decimal, which is what was meant
    (XIOS writes coordinates as float32: 0.45, not 0.44999998807907104).

    >>> as_float64(np.array([0.45], dtype="float32")).tolist()
    [0.45]
    """
    if values.dtype == np.float32:
        return values.astype(str).astype("float64")
    return values.astype("float64")


def wrapped(lon: np.ndarray) -> np.ndarray:
    """Longitudes in [0, 360). ``%`` alone gives 360.0 for one just below zero.

    >>> wrapped(np.array([-120.0, -1e-14, 360.0])).tolist()
    [240.0, 0.0, 0.0]
    """
    turned = lon % 360.0
    return np.where(turned == 360.0, 0.0, turned)


def as_seconds(times: np.ndarray, origin: Any = None) -> np.ndarray:
    """Dates (numpy or cftime) as seconds from ``origin`` (default: the first date)."""
    origin = times.flat[0] if origin is None else origin
    if np.issubdtype(times.dtype, np.datetime64):
        return (times - origin) / np.timedelta64(1, "s")
    return np.vectorize(lambda t: (t - origin).total_seconds(), otypes=[float])(times)
