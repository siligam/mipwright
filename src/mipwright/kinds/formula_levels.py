"""Kind ``formula_levels``: the atmosphere's model levels, whose pressure or height follows from a
formula, and the edges between them (``alevel`` and ``alevhalf``, both written as ``lev``).

The CMIP7 tables have several such coordinates, and the grid says which one a model has (``levels``,
ADR 0010). They differ in their formula (``p = ap + b*ps``, ``z = a + b*orog``) and so in its terms.
This kind has no list of them: names, units and descriptions are the tables' (ADR 0056).

The canonical data has the nominal value of each level in ``level`` and each term of the formula in
``level_term_<name>``, unless the term is the level itself. Finishing gives them the tables' names
and units and turns the levels to the direction the table asks for, with everything on them. A term
or bounds that nobody gave are never made up.

At the edges (``level_at: edges``) everything is the same, except that the tables ask for no bounds
(ADR 0082). Values in the levels are never written as values at the edges, nor the other way round.
"""

from collections.abc import Mapping, Sequence
from typing import Any

import numpy as np
import xarray as xr

from mipwright import canonical
from mipwright.errors import MipwrightError
from mipwright.findings import CheckResult
from mipwright.kinds import (
    BNDS,
    Check,
    as_float64,
    attrs_problems,
    bounded_attrs,
    bounds_name,
    bounds_problems,
)
from mipwright.spec import AxisSpec, TermSpec, VariableSpec
from mipwright.units import conversion

GENERIC = "alevel"
GENERIC_EDGES = "alevhalf"


def level_attrs(axis: AxisSpec) -> dict[str, str]:
    """The coordinate's attributes: a bounded axis's, its formula and where the terms are."""
    return bounded_attrs(axis) | {
        "formula": axis.attrs["formula"],
        "formula_terms": axis.attrs["z_factors"],
    }


def bounds_attrs(axis: AxisSpec) -> dict[str, str]:
    """The attributes of its bounds, which have a formula of their own (CF 7.1)."""
    return {"formula": axis.attrs["formula"], "formula_terms": axis.attrs["z_bounds_factors"]}


def term_attrs(term: TermSpec) -> dict[str, str]:
    """A term's attributes, the ones the table has."""
    found = {
        "standard_name": term.standard_name,
        "long_name": term.long_name,
        "units": term.units,
    }
    return {k: v for k, v in found.items() if v}


def edge_attrs(term: TermSpec) -> dict[str, str]:
    """The attributes of a term's values at the edges of the levels."""
    found = {"long_name": term.bounds_long_name, "units": term.units}
    return {k: v for k, v in found.items() if v}


class FormulaLevels:
    """The ``formula_levels`` kind."""

    name = "formula_levels"
    canonical_dims = (canonical.LEVEL,)

    def claims(self, name: str, entry: Mapping[str, Any]) -> bool:
        generic = entry.get("generic_level_name")
        return generic in (GENERIC, GENERIC_EDGES) and bool(entry.get("formula"))

    def finish(self, ds: xr.Dataset, spec: VariableSpec, axis: AxisSpec) -> xr.Dataset:
        """Canonical ``level`` with its terms to the output's levels with theirs."""
        found = _problems(ds, axis)
        if found:
            raise MipwrightError(
                "finish", f"{spec.name}: needs levels with {axis.attrs['formula']}", tuple(found)
            )
        falling = axis.attrs.get("stored_direction") == "decreasing"
        values = np.asarray(ds[canonical.LEVEL].values, dtype="float64")
        if values.size > 1 and (values[1] < values[0]) != falling:
            ds = ds.isel({canonical.LEVEL: slice(None, None, -1)})
        level = ds[canonical.LEVEL]
        fields_of = {canonical.LEVEL_TERM + t.name for t in axis.terms if t.is_field}

        def converted(name: str, units: str, to: str | None, what: str) -> xr.DataArray:
            convert = conversion(units, to or "1", layer="finish", what=f"{spec.name} {what}")
            given = ds[name]
            if name not in fields_of:  # numbers of the levels, not a field such as ps
                given = given.copy(data=as_float64(given.values))
            return convert.apply(given)

        def edges(name: str, units: str, to: str | None, what: str) -> np.ndarray:
            pairs = converted(name, units, to, what).values
            nominal = np.asarray(ds[canonical.LEVEL_BOUNDS].values, dtype="float64")
            # the first edge of each level is the one towards the level before
            turned = nominal[:, 0] < nominal[:, 1] if falling else nominal[:, 0] > nominal[:, 1]
            return np.where(turned[:, None], pairs[:, ::-1], pairs)

        dim, units = axis.out_name, level.attrs["units"]
        new: dict[str, xr.Variable] = {}
        if axis.bounds:
            pairs = edges(canonical.LEVEL_BOUNDS, units, axis.units, "level")
            new[bounds_name(axis)] = xr.Variable((dim, BNDS), pairs, bounds_attrs(axis))
        fields: dict[str, xr.Variable] = {}
        for term in axis.terms:
            name = canonical.LEVEL_TERM + term.name
            its = ds[name].attrs["units"]
            value = converted(name, its, term.units, term.name)
            if term.is_field:
                fields[term.out_name] = xr.Variable(value.dims, value.data, term_attrs(term))
                continue
            dims = (dim,) if term.on_levels else ()
            new[term.out_name] = xr.Variable(dims, value.values, term_attrs(term))
            if axis.bounds and term.bounds_name:
                pairs = edges(canonical.LEVEL_TERM_BOUNDS + term.name, its, term.units, term.name)
                new[term.bounds_name] = xr.Variable((dim, BNDS), pairs, edge_attrs(term))
        nominal = converted(canonical.LEVEL, units, axis.units, "level").values
        used = [n for n in canonical.support(ds) if n.startswith("level_")]
        out = ds.drop_vars([*used, canonical.LEVEL]).rename({canonical.LEVEL: dim})
        out = out.assign(fields | new)
        coordinate = xr.Variable(dim, nominal, level_attrs(axis))
        return out.assign_coords({dim: coordinate})

    def checks(self) -> Sequence[Check]:
        return CHECKS


def _problems(ds: xr.Dataset, axis: AxisSpec) -> list[str]:
    """What canonical data lacks for the levels ``axis`` asks for, all at once."""
    level = ds.get(canonical.LEVEL)
    if level is None or canonical.LEVEL not in ds.dims:
        return ["the data has no levels"]
    found = []
    if (kind := level.attrs.get("level_kind")) != "model":
        found.append(f"the data's level_kind is {kind!r}, not 'model'")
    wants_edges = axis.attrs["generic_level_name"] == GENERIC_EDGES
    if canonical.on_edges(ds) != wants_edges:
        places = ("in the levels", "at the edges between the levels")
        want_at, have_at = places[wants_edges], places[not wants_edges]
        # the rest would only say what follows from it: bounds that edges don't have
        return [*found, f"the data is {have_at}; {axis.table_axis} is for values {want_at}"]
    if (up := level.attrs.get("positive")) != (want := axis.attrs.get("positive")):
        found.append(f"level: positive is {up!r}; {axis.table_axis} is positive {want!r}")
    steps = np.diff(np.asarray(level.values, dtype="float64"))
    if not (np.all(steps > 0) or np.all(steps < 0)):
        found.append("level: the values neither increase nor decrease all the way")
    given = set(canonical.level_terms(ds))
    known = {t.name for t in axis.terms}
    found += [f"no {canonical.LEVEL_TERM}{n}" for n in sorted(known - given)]
    found += [
        f"{canonical.LEVEL_TERM}{n}: {axis.table_axis} has no such term"
        for n in sorted(given - known)
    ]
    for term in axis.terms:
        if term.name not in given:
            continue
        dims = set(ds[canonical.LEVEL_TERM + term.name].dims)
        right = (
            canonical.LEVEL not in dims and dims and (canonical.TIME in dims) == term.on_time
            if term.is_field
            else dims == ({canonical.LEVEL} if term.on_levels else set())
        )
        if not right:
            each = "each cell and time step" if term.on_time else "each cell, the same at all times"
            wants = each if term.is_field else "each level" if term.on_levels else "all"
            found.append(
                f"{canonical.LEVEL_TERM}{term.name}: dimensions {sorted(map(str, dims))}; "
                f"it needs one value for {wants}"
            )
    if axis.bounds:
        needed = [canonical.LEVEL_BOUNDS]
        needed += [canonical.LEVEL_TERM_BOUNDS + t.name for t in axis.terms if t.bounds_name]
        found += [f"no {n}; the grid provider must give it" for n in needed if n not in ds]
    return found


def _attrs(ds: xr.Dataset, spec: VariableSpec, axis: AxisSpec) -> CheckResult:
    found = attrs_problems(ds, axis.out_name, level_attrs(axis))
    if axis.bounds:
        found += attrs_problems(ds, bounds_name(axis), bounds_attrs(axis))
    return CheckResult.from_problems("formula_levels.attrs", found)


def _values(ds: xr.Dataset, spec: VariableSpec, axis: AxisSpec) -> CheckResult:
    name = "formula_levels.values"
    if axis.out_name not in ds.variables:
        return CheckResult.failed(name, f"no variable {axis.out_name!r}")
    values = np.asarray(ds[axis.out_name].values, dtype="float64")
    found = []
    direction = axis.attrs.get("stored_direction", "increasing")
    steps = np.diff(values)
    if not np.all(steps < 0 if direction == "decreasing" else steps > 0):
        found.append(f"{axis.out_name}: not strictly {direction}")
    low, high = axis.attrs.get("valid_min"), axis.attrs.get("valid_max")
    if low is not None and values.min() < float(low):
        found.append(f"{axis.out_name}: {values.min():g} below {low}")
    if high is not None and values.max() > float(high):
        found.append(f"{axis.out_name}: {values.max():g} above {high}")
    return CheckResult.from_problems(name, found)


def _bounds(ds: xr.Dataset, spec: VariableSpec, axis: AxisSpec) -> CheckResult:
    found = bounds_problems(ds, axis.out_name, bounds_name(axis)) if axis.bounds else []
    return CheckResult.from_problems("formula_levels.bounds", found)


def _terms(ds: xr.Dataset, spec: VariableSpec, axis: AxisSpec) -> CheckResult:
    """Every term is there with its attributes and without missing values, and lies between its
    values at the edges, whose pairs touch from one level to the next: else the terms aren't in the
    order of the levels. A field, such as the surface pressure, is data: its values aren't read."""
    found = []
    for term in axis.terms:
        wrong = attrs_problems(ds, term.out_name, term_attrs(term))
        found += wrong
        if wrong or term.is_field:
            continue
        values = np.asarray(ds[term.out_name].values, dtype="float64")
        if gaps := int(np.count_nonzero(~np.isfinite(values))):
            found.append(f"{term.out_name}: {gaps} missing value(s)")
        if not (axis.bounds and term.bounds_name):
            continue
        if missing := attrs_problems(ds, term.bounds_name, edge_attrs(term)):
            found += missing
            continue
        edges = np.asarray(ds[term.bounds_name].values, dtype="float64")
        if edges.shape != (values.size, 2):
            found.append(f"{term.bounds_name}: {edges.shape}, expected ({values.size}, 2)")
            continue
        if lost := int(np.count_nonzero(~np.isfinite(edges))):
            found.append(f"{term.bounds_name}: {lost} missing value(s)")
        if gaps or lost:
            continue
        slack = 1e-9 * max(1.0, float(np.abs(edges).max()))
        outside = (values < edges.min(axis=1) - slack) | (values > edges.max(axis=1) + slack)
        if outside.any():
            found.append(f"{term.out_name}: {int(outside.sum())} value(s) outside their bounds")
        if np.any(np.abs(edges[1:, 0] - edges[:-1, 1]) > slack):
            found.append(f"{term.bounds_name}: levels don't touch")
    return CheckResult.from_problems("formula_levels.terms", found)


CHECKS = (
    Check("formula_levels.attrs", _attrs, "level attributes, its formula and terms"),
    Check("formula_levels.values", _values, "levels in the table's direction, in the valid range"),
    Check("formula_levels.bounds", _bounds, "level bounds present, contain, and touch"),
    Check("formula_levels.terms", _terms, "every term of the formula, in the order of the levels"),
)

KIND = FormulaLevels()
