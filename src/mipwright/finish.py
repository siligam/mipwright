"""Finishing: the fixed sequence from a canonical recipe result to the CMOR output (ADR 0003).

The same for every variable, driven only by the spec and its axes' kinds:

1. the result must be canonical, with exactly one data variable;
2. every dimension of the data belongs to an axis of the spec (no leftover ``level``);
   the canonical support variables (bounds, cell corners) come along for the kinds;
3. the variable gets the spec's name, and its values the spec's units (``units.conversion``);
4. each axis's kind finishes its axis, in spec order; a support variable none used is an error;
   then only the cells in the spec's region are kept (``mipwright.region``, ADR 0021);
5. dimensions in CF order: T, Z, Y, X by their ``axis`` attribute; a list of names (land use
   types) comes after the time;
6. the variable's attributes and encoding come from the spec, nothing from the model; its
   ``coordinates`` lists every non-dimension coordinate (CF);
7. every check runs (each kind's and the variable's own); failures are reported together.

``check`` runs step 7 alone, for a file read back after writing.
"""

from collections.abc import Iterator, Mapping
from dataclasses import dataclass

import numpy as np
import xarray as xr

from mipwright import canonical, region
from mipwright.errors import MipwrightError
from mipwright.findings import CheckResult
from mipwright.kinds import BNDS, AxisKind
from mipwright.spec import VariableSpec
from mipwright.units import conversion

DTYPE = "float32"
WHOLE = "int32"
"""The type of an output that the table wants in whole numbers, such as ``basin`` (ADR 0081)."""
_AXIS_ORDER = {"T": 0, "Z": 2, "Y": 3, "X": 4}
_NAMES, _LAST = 1, 5
_TABLE_TYPES = {"double": "float64", "real": "float32", "integer": "int32", "character": "text"}


@dataclass(frozen=True)
class Finished:
    """The output dataset and the result of every check on it."""

    dataset: xr.Dataset
    results: tuple[CheckResult, ...]


def finish(result: xr.Dataset, spec: VariableSpec, kinds: Mapping[str, AxisKind]) -> Finished:
    """Finish a canonical recipe result for ``spec``; ``kinds`` are the registered kinds."""
    _require_kinds(spec, kinds)
    found = canonical.problems(result)
    names = canonical.data_variables(result)
    if len(names) != 1:
        found.append(f"one data variable expected, found {len(names)}: {', '.join(names)}")
    if found:
        raise MipwrightError(
            "recipe", f"{spec.name}: the recipe result isn't canonical", tuple(found)
        )
    (name,) = names
    _require_axes_for_dims(result[name], spec, kinds)

    if spec.whole_numbers and result[name].dtype.kind not in "iu":
        raise MipwrightError(
            "finish",
            f"{spec.name}: the table wants whole numbers, and the recipe gives "
            f"{result[name].dtype}; they are not rounded",
        )
    source_units = result[name].attrs["units"]
    convert = conversion(source_units, spec.units, layer="finish", what=spec.out_name)
    keep = [name, *canonical.support(result)]
    ds = result[keep].rename({name: spec.out_name})
    ds[spec.out_name] = convert.apply(ds[spec.out_name])

    for axis in spec.axes:
        ds = kinds[axis.kind].finish(ds, spec, axis)
    # each support variable must be used (renamed or dropped) by a kind, never written under
    # its canonical name (ADR 0009)
    left = canonical.support(ds)
    if left:
        used_by = ", ".join(sorted({a.kind for a in spec.axes}))
        raise MipwrightError(
            "finish",
            f"{spec.name}: no axis kind ({used_by}) used {', '.join(left)}",
        )
    if not spec.one_number:
        ds = region.cut(ds, spec.region, what=spec.name)

    var = ds[spec.out_name]
    order = sorted(var.dims, key=lambda d: _rank(ds, str(d)))
    var = var.transpose(*order).astype(_dtype(spec))
    var.attrs = variable_attrs(spec)
    var.encoding = _encoding(ds, var, spec)
    fields = {}
    for term in spec.term_fields:  # as the variable, but without its levels
        given = ds[term.out_name]
        field = given.transpose(*(d for d in order if d in given.dims)).astype(DTYPE)
        field.attrs = dict(given.attrs)
        field.encoding = _encoding(ds, field, spec)
        fields[term.out_name] = field
    ds = ds.copy()  # new attrs and encoding dicts: never change the caller's variables
    ds[spec.out_name] = var
    ds = ds.assign(fields)
    for other in ds.variables:
        if other != spec.out_name and other not in fields:
            ds[other].encoding.update({"_FillValue": None, "coordinates": None})
    ds.attrs = {}

    results = check(ds, spec, kinds)
    failed = [f"{r.name}: {m}" for r in results if r.status == "fail" for m in r.messages]
    if failed:
        raise MipwrightError("finish", f"{spec.name}: {len(failed)} check(s) failed", tuple(failed))
    return Finished(ds, results)


def variable_attrs(spec: VariableSpec) -> dict[str, str | np.ndarray]:
    """The output variable's attributes, all from the spec, in a fixed order.

    ``positive`` is not one of them: in CMIP's table it says which sign the values need, and CF
    has the attribute for vertical coordinates only (ADR 0066). A note of the model's people comes
    after CMIP's description, which stays as it is (ADR 0077). What the numbers of a variable with
    flags mean is in CF's two attributes for it (ADR 0081).
    """
    note = f"Note: {spec.note}" if spec.note else None
    attrs = {
        "standard_name": spec.standard_name,
        "long_name": spec.long_name,
        "comment": " ".join(text for text in (spec.comment, note) if text),
        "units": spec.units,
        "cell_methods": spec.cell_methods,
        "cell_measures": spec.cell_measures,
    }
    found: dict[str, str | np.ndarray] = {k: v for k, v in attrs.items() if v}
    if spec.flags:
        found["flag_values"] = np.array([value for value, _ in spec.flags], dtype=_dtype(spec))
        found["flag_meanings"] = " ".join(meaning for _, meaning in spec.flags)
    return found


def check(
    ds: xr.Dataset, spec: VariableSpec, kinds: Mapping[str, AxisKind]
) -> tuple[CheckResult, ...]:
    """Every check for ``spec`` on ``ds``: the variable's own, then each axis's kind's."""
    _require_kinds(spec, kinds)
    covered = region.GLOBAL if spec.one_number else spec.region  # no cells to check
    results = [_variable(ds, spec), _dimensions(ds, spec, kinds), _types(ds, spec)]
    results.append(region.check(ds, covered))
    for axis in spec.axes:
        results += [c(ds, spec, axis) for c in kinds[axis.kind].checks()]
    return tuple(results)


def _require_kinds(spec: VariableSpec, kinds: Mapping[str, AxisKind]) -> None:
    unknown = sorted({a.kind for a in spec.axes} - kinds.keys())
    if unknown:
        raise MipwrightError(
            "spec",
            f"{spec.name}: no registered kind {', '.join(map(repr, unknown))}; "
            f"registered: {', '.join(sorted(kinds))}",
        )


def _require_axes_for_dims(
    var: xr.DataArray, spec: VariableSpec, kinds: Mapping[str, AxisKind]
) -> None:
    covered = {d for a in spec.axes for d in kinds[a.kind].canonical_dims}
    extra = sorted(str(d) for d in var.dims if d not in covered)
    missing = sorted(
        {d for a in spec.axes for d in kinds[a.kind].canonical_dims} - {str(d) for d in var.dims}
    )
    problems = [f"the data has dimension {d!r} and the spec no axis for it" for d in extra]
    problems += [f"the spec needs dimension {d!r} and the data has none" for d in missing]
    if problems:
        raise MipwrightError("finish", f"{spec.name}: data and spec don't match", tuple(problems))


def _has_names(ds: xr.Dataset, dim: str) -> bool:
    """Whether ``dim`` is a list of names: no variable of its own, but a text coordinate."""
    return dim not in ds.coords and any(
        c.dims == (dim,) and c.dtype.kind == "S" for c in ds.coords.values()
    )


def _rank(ds: xr.Dataset, dim: str) -> int:
    """The place of ``dim`` among the dimensions. Cells have no ``axis`` and are last."""
    if _has_names(ds, dim):
        return _NAMES
    return _AXIS_ORDER.get(ds[dim].attrs.get("axis", "") if dim in ds.coords else "", _LAST)


def _encoding(ds: xr.Dataset, var: xr.DataArray, spec: VariableSpec) -> dict[str, object]:
    fill = _fill(spec)
    encoding = {"dtype": _dtype(spec), "_FillValue": fill, "coordinates": _coordinates(ds, var)}
    return encoding if fill is None else encoding | {"missing_value": fill}  # CMIP7 wants both


def _dtype(spec: VariableSpec) -> str:
    return WHOLE if spec.whole_numbers else DTYPE


def _fill(spec: VariableSpec) -> np.generic | None:
    if spec.missing_value is None:
        return None
    return np.dtype(_dtype(spec)).type(spec.missing_value)


def _coordinates(ds: xr.Dataset, var: xr.DataArray) -> str | None:
    """The variable's ``coordinates`` (CF): every coordinate of it that is not a dimension
    coordinate, sorted. Scalars (``height``) and auxiliary ones (``latitude`` on ``i``)."""
    names = sorted(
        str(n) for n, c in ds.coords.items() if n not in ds.dims and set(c.dims) <= set(var.dims)
    )
    return " ".join(names) or None


def _variable(ds: xr.Dataset, spec: VariableSpec) -> CheckResult:
    name = "variable.attrs"
    if spec.out_name not in ds:
        return CheckResult.failed(name, f"no variable {spec.out_name!r}")
    var = ds[spec.out_name]
    found = []
    for key, want in variable_attrs(spec).items():
        if not _same(var.attrs.get(key), want):
            found.append(f"{key} is {var.attrs.get(key)!r}, expected {want!r}")
    # whole numbers read back with a fill value are float64 in memory; the file's type counts
    if (have := _stored_type(var)) != _dtype(spec):
        found.append(f"dtype {have}, expected {_dtype(spec)}")
    for key in ("_FillValue", "missing_value"):
        fill = var.encoding.get(key, var.attrs.get(key))
        if spec.missing_value is not None and (fill is None or float(fill) != _fill(spec)):
            found.append(f"{key} {fill!r}, expected {spec.missing_value:g}")
    return CheckResult.from_problems(name, found)


def _same(have: object, want: str | np.ndarray) -> bool:
    """Whether an attribute is as it should be; numbers in their type too."""
    if isinstance(want, str):
        return isinstance(have, str) and have == want
    given = np.atleast_1d(np.asarray(have))
    return given.dtype == want.dtype and np.array_equal(given, want)


def _dimensions(ds: xr.Dataset, spec: VariableSpec, kinds: Mapping[str, AxisKind]) -> CheckResult:
    name = "variable.dimensions"
    if spec.out_name not in ds:
        return CheckResult.failed(name, f"no variable {spec.out_name!r}")
    dims = [str(d) for d in ds[spec.out_name].dims]
    found = []
    for d in dims:
        if d not in ds.coords and d != BNDS and not _has_names(ds, d):
            found.append(f"dimension {d!r} has no coordinate")
    ranks = [_rank(ds, d) for d in dims]
    if ranks != sorted(ranks):
        found.append(f"dimensions {dims} are not in the order T, names, Z, Y, X")
    return CheckResult.from_problems(name, found)


def _types(ds: xr.Dataset, spec: VariableSpec) -> CheckResult:
    """Coordinates, their bounds and formula terms are stored in the table's data type, whichever
    kind made them (ADR 0067). One that isn't there is for its kind's own checks to report."""
    found = []
    for name, given in _typed(ds, spec):
        if name not in ds.variables or name == spec.out_name:  # hur has an axis called hur
            continue
        want, have = _TABLE_TYPES.get(given or "double"), _stored_type(ds[name])
        if want is None:
            found.append(f"{name}: the table's type {given!r} is not one mipwright knows")
        elif have != want:
            why = f"{given!r} in the table" if given else "the table gives no type"
            found.append(f"{name}: stored as {have}, expected {want} ({why})")
    return CheckResult.from_problems("coordinates.type", found)


def _typed(ds: xr.Dataset, spec: VariableSpec) -> Iterator[tuple[str, str | None]]:
    """The names of the coordinates, bounds and terms, each with the type the table gives it.

    A coordinate has the table's ``out_name`` (``lat``) or, on cells, its axis name
    (``latitude``)."""
    for axis in (part for a in spec.axes for part in (a.parts or (a,))):
        given = axis.attrs.get("type")
        for name in sorted({axis.out_name, axis.table_axis or axis.out_name}):
            yield name, given
            if name in ds.variables and name != spec.out_name:
                var = ds[name]
                for key in ("bounds", "climatology"):
                    if bounds := var.attrs.get(key, var.encoding.get(key)):
                        yield bounds, given
        for term in axis.terms:
            yield term.out_name, term.type
            if term.bounds_name:
                yield term.bounds_name, term.type


def _stored_type(var: xr.DataArray) -> str:
    """The type ``var`` has in the file: its encoding's, as for a time, or else its own."""
    dtype = np.dtype(var.encoding.get("dtype") or var.dtype)
    return "text" if dtype.kind == "S" else dtype.name
