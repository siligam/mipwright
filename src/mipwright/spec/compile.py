"""Compile a table entry into a ``VariableSpec``, whichever MIP era the tables are from.

The spec doesn't know the axis kinds: each kind says which table axes it takes (``claims``),
and every axis must be taken by exactly one. Longitude and latitude together are the horizontal
plane, one axis whose kind the caller names, because the grid decides it. A latitude without a
longitude is an axis like any other. A generic level
(``olevel``) stands for several coordinate entries; the grid decides which, through ``levels``.
``mipwright.mip.compile_variable`` finds the entry by the output's name.
"""

from collections.abc import Callable, Mapping
from types import MappingProxyType
from typing import Any

from mipwright import region as regions
from mipwright.errors import MipwrightError
from mipwright.spec import AxisSpec, OutputName, TableSet, TermSpec, VariableSpec
from mipwright.units import parse

Claim = Callable[[str, Mapping[str, Any]], bool]
"""Does a kind take this table axis? Called with the axis name and its coordinate entry."""

# Coordinate entry fields that become axis attributes when they are set.
_AXIS_ATTRS = (
    "axis",
    "long_name",
    "positive",
    "stored_direction",
    "type",
    "tolerance",
    "valid_min",
    "valid_max",
    "climatology",
    "generic_level_name",
    "formula",
    "z_factors",
    "z_bounds_factors",
)


def compile_entry(
    name: OutputName,
    entry: Mapping[str, Any],
    tables: TableSet,
    *,
    horizontal: str,
    kinds: Mapping[str, Claim],
    levels: Mapping[str, str] | None = None,
) -> VariableSpec:
    """The spec for one output, all problems reported at once (arguments:
    ``mipwright.mip.compile_variable``)."""
    out_name = name.variable
    problems: list[str] = []
    if entry["out_name"] != out_name:
        problems.append(f"table out_name is {entry['out_name']!r}, not {out_name!r}")
    try:
        parse(entry["units"], layer="spec", what=out_name)
    except MipwrightError as err:
        problems.append(err.message)

    asked: list[tuple[str, Mapping[str, Any]]] = []
    for generic in entry["dimensions"]:
        axis_name, problem = _resolve(tables, generic, levels or {})
        if problem:
            problems.append(problem)
            continue
        try:
            asked.append((axis_name, tables.axis_entry(axis_name)))
        except MipwrightError as err:
            problems.append(err.message)

    axes: list[AxisSpec] = []
    plane: dict[str, AxisSpec] = {}
    has_plane = {"X", "Y"} <= {axis["axis"] for _, axis in asked}
    for axis_name, axis in asked:
        if has_plane and axis["axis"] in ("X", "Y"):
            plane[axis["axis"]] = _axis(tables, axis_name, axis, kind=horizontal)
            if len(plane) == 2:
                axes.append(_plane(horizontal, plane["Y"], plane["X"]))
            continue
        takers = sorted(kind for kind, claim in kinds.items() if claim(axis_name, axis))
        if len(takers) != 1:
            who = f"claimed by {', '.join(takers)}" if takers else "no kind takes it"
            problems.append(f"axis {axis_name!r}: {who}")
            continue
        try:
            axes.append(_axis(tables, axis_name, axis, kind=takers[0]))
        except MipwrightError as err:
            problems.append(err.message)
    region_problem = regions.problem(name.region, has_plane=has_plane, one_number=name.one_number)
    if region_problem:
        problems.append(region_problem)

    flags, flag_problem = _flags(entry)
    if flag_problem:
        problems.append(flag_problem)

    if problems:
        n = len(problems)
        raise MipwrightError("spec", f"{name.text}: {n} problem{'s' * (n != 1)}", tuple(problems))
    whole = entry.get("type") == "integer"
    missing = entry.get("int_missing_value" if whole else "missing_value")
    return VariableSpec(
        name=name.text,
        out_name=out_name,
        units=entry["units"],
        standard_name=entry["standard_name"] or None,
        cell_methods=entry["cell_methods"],
        frequency=name.frequency,
        axes=tuple(axes),
        cell_measures=entry["cell_measures"] or None,
        long_name=entry["long_name"] or None,
        comment=entry["comment"] or None,
        positive=entry["positive"] or None,
        missing_value=float(missing) if missing else None,
        region=name.region,
        realm=entry["modeling_realm"] or None,
        extreme_of_means=entry.get("extreme_of_means"),
        one_number=name.one_number,
        whole_numbers=whole,
        flags=flags,
    )


def _flags(entry: Mapping[str, Any]) -> tuple[tuple[tuple[int, str], ...], str | None]:
    """What each number of the variable means, and a problem if the table's two lists don't fit.

    >>> _flags({"flag_values": "0 1", "flag_meanings": "land sea"})
    (((0, 'land'), (1, 'sea')), None)
    >>> _flags({"flag_values": "0 1", "flag_meanings": "land"})
    ((), 'the table has 2 flag_values and 1 flag_meanings')
    """
    values = (entry.get("flag_values") or "").split()
    meanings = (entry.get("flag_meanings") or "").split()
    if len(values) != len(meanings):
        n, m = len(values), len(meanings)
        return (), f"the table has {n} flag_values and {m} flag_meanings"
    return tuple((int(v), m) for v, m in zip(values, meanings, strict=True)), None


def _resolve(tables: TableSet, name: str, levels: Mapping[str, str]) -> tuple[str, str | None]:
    """The coordinate entry for a table dimension, and a problem if a generic level can't be
    resolved."""
    choices = tables.generic_level(name)
    if not choices:
        return name, None
    chosen = levels.get(name)
    if chosen is None:
        return name, (
            f"axis {name!r} is a generic level; the grid must say which "
            f"(levels: {{{name}: one of {', '.join(choices)}}})"
        )
    if chosen not in choices:
        return name, f"levels.{name}: {chosen!r} is not one of {', '.join(choices)}"
    return chosen, None


def _axis(tables: TableSet, name: str, entry: Mapping[str, Any], *, kind: str) -> AxisSpec:
    return AxisSpec(
        kind=kind,
        out_name=entry["out_name"],
        units=entry["units"] or None,
        standard_name=entry["standard_name"] or None,
        values=_requested(entry),
        value=_value(entry),
        bounds=entry["must_have_bounds"] == "yes",
        bounds_values=_bounds_values(entry),
        layer_bounds=_layer_bounds(entry),
        attrs=MappingProxyType({k: entry[k] for k in _AXIS_ATTRS if entry.get(k)}),
        table_axis=name,
        terms=_terms(tables, entry),
    )


def _terms(tables: TableSet, entry: Mapping[str, Any]) -> tuple[TermSpec, ...]:
    """The terms of a vertical coordinate's formula. One that is the coordinate itself
    (``a: lev``) is left out."""
    bounds = _pairs(entry.get("z_bounds_factors"))
    found = []
    for name, variable in _pairs(entry.get("z_factors")).items():
        if variable == entry["out_name"]:
            continue
        term = tables.formula_term(variable, entry.get("generic_level_name") or "")
        dims = term["dimensions"].split()
        edges = bounds.get(name) if any(tables.generic_level(d) for d in dims) else None
        found.append(
            TermSpec(
                name=name,
                out_name=term["out_name"],
                units=term["units"] or None,
                standard_name=term["standard_name"] or None,
                long_name=term["long_name"] or None,
                is_field="latitude" in dims,
                on_time=any(d.startswith("time") for d in dims),  # time, time1 or time2
                on_levels=any(tables.generic_level(d) for d in dims),
                bounds_name=edges,
                bounds_long_name=tables.formula_term(edges)["long_name"] if edges else None,
                type=term.get("type") or None,
            )
        )
    return tuple(found)


def _pairs(factors: str | None) -> dict[str, str]:
    """``ap: ap b: b ps: ps`` as a mapping.

    >>> _pairs("a: lev b: b")
    {'a': 'lev', 'b': 'b'}
    """
    words = (factors or "").split()
    return {k.removesuffix(":"): v for k, v in zip(words[::2], words[1::2], strict=True)}


def _requested(entry: Mapping[str, Any]) -> tuple[float, ...] | tuple[str, ...] | None:
    """The values the table requests: text for a ``character`` axis, else numbers."""
    requested = entry["requested"]
    if not isinstance(requested, list):
        return None
    if entry.get("type") == "character":
        return tuple(str(v) for v in requested)
    return tuple(float(v) for v in requested)


def _layer_bounds(entry: Mapping[str, Any]) -> tuple[float, ...] | None:
    """Where each requested value of a numeric axis begins and ends, if the table says so."""
    bounds = entry.get("requested_bounds")
    if not isinstance(bounds, list) or entry.get("type") == "character":
        return None
    return tuple(float(v) for v in bounds)


def _value(entry: Mapping[str, Any]) -> float | str | None:
    """A scalar axis's value: text for a ``character`` axis, else a number; None if unset."""
    if not entry["value"]:
        return None
    return str(entry["value"]) if entry.get("type") == "character" else float(entry["value"])


def _bounds_values(entry: Mapping[str, Any]) -> tuple[float, float] | None:
    """The bounds the table gives a scalar axis (``"0 300"``); None without them."""
    if not entry["value"] or not entry.get("bounds_values"):
        return None
    first, second = str(entry["bounds_values"]).split()
    return float(first), float(second)


def _plane(kind: str, lat: AxisSpec, lon: AxisSpec) -> AxisSpec:
    return AxisSpec(
        kind=kind,
        out_name=f"{lat.out_name} {lon.out_name}",
        bounds=lat.bounds or lon.bounds,
        parts=(lat, lon),
    )
