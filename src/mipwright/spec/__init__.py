"""What CMIP asks for one output variable: a frozen ``VariableSpec`` made of axes.

A spec is compiled from the data request, the CMOR tables and the grid the output is on
(Phase 1). Each axis has a *kind* (``time``, ``regular_xy``, ``unstructured_xy``,
``pressure``, ``depth``, ``scalar``...). The kind decides how the axis is finished and checked,
so supporting a new kind of axis is a new kind module, not a change to existing code.

The horizontal plane is one axis: the tables list ``longitude`` and ``latitude``, and the grid
decides whether they become two dimensions (``regular_xy``) or one cell index
(``unstructured_xy``).

>>> tas = VariableSpec(
...     name="atmos.tas.tavg-h2m-hxy-u.mon.glb",
...     out_name="tas",
...     units="K",
...     standard_name="air_temperature",
...     cell_methods="area: time: mean",
...     frequency="mon",
...     axes=(
...         AxisSpec(kind="regular_xy", out_name="lat lon"),
...         AxisSpec(kind="scalar", out_name="height", units="m", value=2.0),
...         AxisSpec(kind="time", out_name="time", bounds=True),
...     ),
... )
>>> [a.kind for a in tas.dimension_axes]
['regular_xy', 'time']
>>> tas.axis("scalar").value
2.0
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any, Protocol


@dataclass(frozen=True)
class OutputName:
    """An output's name taken apart, the same for every MIP era (``mipwright.mip``). ``text`` is the
    name as recipes write it; ``group`` the table or realm it is listed under. ``one_number``: one
    number for the whole region, without cells."""

    text: str
    variable: str
    frequency: str
    group: str
    region: str = "glb"
    one_number: bool = False


class TableSet(Protocol):
    """An era's coordinate tables, in CMOR's layout."""

    def axis_entry(self, name: str) -> dict[str, Any]: ...
    def generic_level(self, name: str) -> tuple[str, ...]: ...
    def formula_term(self, name: str, on: str = "") -> dict[str, Any]: ...


@dataclass(frozen=True)
class TermSpec:
    """A term of a vertical coordinate's formula (``ps`` in ``p = ap + b*ps``), from the tables
    (ADR 0056). ``name`` is the formula's, ``out_name`` the file's. ``is_field``: it has a value
    for each cell, and with ``on_time`` for each time step too; otherwise ``on_levels`` says whether
    it has one for each level or just one.
    ``bounds_name`` and ``bounds_long_name``: of its values at the edges of the levels.
    ``type``: the table's word for its data type (``double``)."""

    name: str
    out_name: str
    units: str | None = None
    standard_name: str | None = None
    long_name: str | None = None
    is_field: bool = False
    on_time: bool = False
    on_levels: bool = False
    bounds_name: str | None = None
    bounds_long_name: str | None = None
    type: str | None = None


@dataclass(frozen=True)
class AxisSpec:
    """One axis of the output. ``kind`` names the kind module that finishes and checks it.

    ``values``: the exact values the output must have (plev19), if the table requests them;
    text for a character axis (``basin``).
    ``value``: the value of a scalar axis (2 m for ``height2m``, or text for a character axis:
    ``"ocean_surface_layer"`` for ``osurf``); a scalar has no dimension. ``bounds_values``: the
    bounds of a scalar that stands for a layer (0 and 300 m for ``olayer300m``), as the table
    writes them (ADR 0028). ``layer_bounds``: where each of the ``values`` begins and ends, one
    after the other, if the table requests that too (``oplayer4``, ADR 0100).
    ``table_axis``: the coordinate table's name for it (``plev19``). ``parts``: for the
    horizontal plane, the latitude and longitude axes it is made of. ``terms``: for levels with a
    formula, its terms, without one that is the coordinate itself.
    """

    kind: str
    out_name: str
    units: str | None = None
    standard_name: str | None = None
    values: tuple[float, ...] | tuple[str, ...] | None = None
    value: float | str | None = None
    bounds: bool = False
    bounds_values: tuple[float, float] | None = None
    layer_bounds: tuple[float, ...] | None = None
    attrs: Mapping[str, str] = field(default_factory=lambda: MappingProxyType({}))
    table_axis: str | None = None
    parts: tuple[AxisSpec, ...] = ()
    terms: tuple[TermSpec, ...] = ()

    @property
    def is_scalar(self) -> bool:
        """Whether the table gives this axis one value (``height2m``), so it adds no dimension."""
        return self.value is not None


@dataclass(frozen=True)
class VariableSpec:
    """Everything the output file must say about one variable.

    ``name`` is the output's name as its MIP era writes it; ``mask`` is where the values are
    valid (``sea`` for "area: mean where sea"), or None. ``missing_value`` is the table's
    fill value. ``comment`` is the data request's description of the output, and ``note`` what the
    model's people add to it (ADR 0077). ``region`` is the
    branded name's last part (``glb``, ``30S-90S``; ``mipwright.region``). ``realm`` is every
    realm the variable belongs to, its table's first (``atmos land``), as the ``realm``
    global attribute lists them.
    ``flags``: for an output whose numbers stand for something (``basin``), what each number means,
    in the table's order; its values are whole numbers (ADR 0081).
    ``extreme_of_means``: for a maximum of means, how long each of them is (``1h``, ADR 0057).
    """

    name: str
    out_name: str
    units: str
    standard_name: str | None
    cell_methods: str
    frequency: str
    axes: tuple[AxisSpec, ...]
    mask: str | None = None
    cell_measures: str | None = None
    long_name: str | None = None
    comment: str | None = None
    positive: str | None = None
    missing_value: float | None = None
    region: str = "glb"
    realm: str | None = None
    extreme_of_means: str | None = None
    one_number: bool = False
    note: str | None = None
    whole_numbers: bool = False
    flags: tuple[tuple[int, str], ...] = ()

    @property
    def at_year_end(self) -> bool:
        """Whether each value is the state at the end of a year, stamped at 00:00 on January 1 of
        the next one (ADR 0096)."""
        return self.frequency == "yr" and "time: point" in self.cell_methods

    @property
    def dimension_axes(self) -> tuple[AxisSpec, ...]:
        """The axes that are dimensions of the variable (not scalars), in spec order."""
        return tuple(a for a in self.axes if not a.is_scalar)

    @property
    def term_fields(self) -> tuple[TermSpec, ...]:
        """The fields that the formula of its levels needs (``ps``), written with the variable."""
        return tuple(t for a in self.axes for t in a.terms if t.is_field)

    def axis(self, kind: str) -> AxisSpec:
        """The axis of this kind; KeyError if there is none or more than one."""
        found = [a for a in self.axes if a.kind == kind]
        if len(found) != 1:
            raise KeyError(f"{self.name}: {len(found)} axes of kind {kind!r}")
        return found[0]


@dataclass(frozen=True)
class TargetSpec:
    """A variable spec plus the identity of the run it is written for (activity, source,
    experiment, variant, grid label...), as the global attributes and file names need it."""

    variable: VariableSpec
    identity: Mapping[str, str]
