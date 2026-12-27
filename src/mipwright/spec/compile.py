"""Compile a CMIP7 branded variable name into a ``VariableSpec`` from the vendored tables.

The spec doesn't know the axis kinds: each kind says which table axes it takes (``claims``),
and every axis must be taken by exactly one. Longitude and latitude together are the horizontal
plane, one axis whose kind the caller names, because the grid decides it. A generic level
(``olevel``) stands for several coordinate entries; the grid decides which, through ``levels``.

>>> claims = {
...     "time": lambda name, entry: entry["axis"] == "T",
...     "scalar": lambda name, entry: entry["value"] != "",
...     "pressure": lambda name, entry: entry["standard_name"] == "air_pressure",
... }
>>> ta = compile_variable(
...     "atmos.ta.tavg-p19-hxy-air.mon.glb", horizontal="regular_xy", kinds=claims
... )
>>> [(a.kind, a.out_name) for a in ta.axes]
[('regular_xy', 'lat lon'), ('pressure', 'plev'), ('time', 'time')]
>>> ta.realm
'atmos'
>>> ta.axis("pressure").values[:3]
(100000.0, 92500.0, 85000.0)
>>> compile_variable("atmos.ta.tavg-al-hxy-u.mon.glb", horizontal="regular_xy", kinds=claims)
Traceback (most recent call last):
...
mipwright.errors.MipwrightError: [spec] atmos.ta.tavg-al-hxy-u.mon.glb: 1 problem
  - axis 'alevel' is a generic level; the grid must say which (levels: {alevel: one of ...})
"""

from collections.abc import Callable, Mapping
from types import MappingProxyType
from typing import Any

from mipwright import region as regions
from mipwright.errors import MipwrightError
from mipwright.spec import AxisSpec, TermSpec, VariableSpec, vocab
from mipwright.spec.tables import (
    axis_entry,
    description,
    formula_term,
    generic_level,
    header,
    variable_entry,
)
from mipwright.units import parse

Claim = Callable[[str, Mapping[str, Any]], bool]
"""Does a kind take this table axis? Called with the axis name and its coordinate entry."""

EXTREMES_OF_MEANS = {
    # Its long name is "Maximum Hourly Precipitation Rate", and the data request describes the daily
    # one as "Daily Maximum Hourly Precipitation Rate".
    "pr_tmax-u-hxy-u": "1h",
}
"""The table entries that are a maximum of means, and how long each mean is. Their ``cell_methods``
say only ``time: maximum`` (ADR 0057)."""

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
    "formula",
    "z_factors",
    "z_bounds_factors",
)


def compile_variable(
    branded: str,
    *,
    horizontal: str,
    kinds: Mapping[str, Claim],
    levels: Mapping[str, str] | None = None,
) -> VariableSpec:
    """The spec for ``realm.variable.branding.frequency.region``, all problems reported at once.

    ``horizontal``: the kind of the horizontal plane on the output grid (``regular_xy``...).
    ``kinds``: each kind's claim on table axes, from the registered kinds.
    ``levels``: the coordinate entry for each generic level on the output grid
    (``{"olevel": "depth_coord"}``), from the model description's grid.
    """
    parts = branded.split(".")
    if len(parts) != 5:
        raise MipwrightError(
            "spec", f"{branded!r}: a branded name is realm.variable.branding.frequency.region"
        )
    realm, out_name, branding, frequency, region = parts
    entry = variable_entry(realm, f"{out_name}_{branding}")
    problems: list[str] = []
    if entry["out_name"] != out_name:
        problems.append(f"table out_name is {entry['out_name']!r}, not {out_name!r}")
    try:
        parse(entry["units"], layer="spec", what=out_name)
    except MipwrightError as err:
        problems.append(err.message)

    axes: list[AxisSpec] = []
    plane: dict[str, AxisSpec] = {}
    for generic in entry["dimensions"]:
        name, problem = _resolve(generic, levels or {})
        if problem:
            problems.append(problem)
            continue
        try:
            axis = axis_entry(name)
        except MipwrightError as err:
            problems.append(err.message)
            continue
        if axis["axis"] in ("X", "Y"):
            plane[axis["axis"]] = _axis(name, axis, kind=horizontal)
            if len(plane) == 2:
                axes.append(_plane(horizontal, plane["Y"], plane["X"]))
            continue
        takers = sorted(kind for kind, claim in kinds.items() if claim(name, axis))
        if len(takers) != 1:
            who = f"claimed by {', '.join(takers)}" if takers else "no kind takes it"
            problems.append(f"axis {name!r}: {who}")
            continue
        try:
            axes.append(_axis(name, axis, kind=takers[0]))
        except MipwrightError as err:
            problems.append(err.message)
    if len(plane) == 1:
        (only,) = plane.values()
        problems.append(f"axis {only.table_axis!r} without its pair: no kind for a lone X or Y yet")
    region_problem = regions.problem(
        region, has_plane=len(plane) == 2, one_number=regions.is_one_number(branded)
    )
    if region_problem:
        problems.append(region_problem)

    if problems:
        n = len(problems)
        raise MipwrightError("spec", f"{branded}: {n} problem{'s' * (n != 1)}", tuple(problems))
    missing = header(realm).get("missing_value")
    return VariableSpec(
        name=branded,
        out_name=out_name,
        units=entry["units"],
        standard_name=entry["standard_name"] or None,
        cell_methods=entry["cell_methods"],
        frequency=frequency,
        axes=tuple(axes),
        cell_measures=entry["cell_measures"] or vocab.cell_measures(f"{out_name}_{branding}"),
        long_name=entry["long_name"] or None,
        comment=entry["comment"] or description(branded),
        positive=entry["positive"] or None,
        missing_value=float(missing) if missing else None,
        region=region,
        realm=entry["modeling_realm"] or realm,
        extreme_of_means=EXTREMES_OF_MEANS.get(f"{out_name}_{branding}"),
    )


def _resolve(name: str, levels: Mapping[str, str]) -> tuple[str, str | None]:
    """The coordinate entry for a table dimension, and a problem if a generic level can't be
    resolved."""
    choices = generic_level(name)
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


def _axis(name: str, entry: Mapping[str, Any], *, kind: str) -> AxisSpec:
    return AxisSpec(
        kind=kind,
        out_name=entry["out_name"],
        units=entry["units"] or None,
        standard_name=entry["standard_name"] or None,
        values=_requested(entry),
        value=_value(entry),
        bounds=entry["must_have_bounds"] == "yes",
        bounds_values=_bounds_values(entry),
        attrs=MappingProxyType({k: entry[k] for k in _AXIS_ATTRS if entry.get(k)}),
        table_axis=name,
        terms=_terms(entry),
    )


def _terms(entry: Mapping[str, Any]) -> tuple[TermSpec, ...]:
    """The terms of a vertical coordinate's formula. One that is the coordinate itself
    (``a: lev``) is left out.

    >>> [t.name for t in _terms(axis_entry("hybrid_height"))]
    ['b', 'orog']
    """
    bounds = _pairs(entry.get("z_bounds_factors"))
    found = []
    for name, variable in _pairs(entry.get("z_factors")).items():
        if variable == entry["out_name"]:
            continue
        term = formula_term(variable)
        dims = term["dimensions"].split()
        edges = bounds.get(name) if any(generic_level(d) for d in dims) else None
        found.append(
            TermSpec(
                name=name,
                out_name=term["out_name"],
                units=term["units"] or None,
                standard_name=term["standard_name"] or None,
                long_name=term["long_name"] or None,
                is_field="latitude" in dims,
                on_levels=any(generic_level(d) for d in dims),
                bounds_name=edges,
                bounds_long_name=formula_term(edges)["long_name"] if edges else None,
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
