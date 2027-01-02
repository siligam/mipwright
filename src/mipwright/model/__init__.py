"""What a model writes: a catalogue of its variables and grids, plus the code that reads them.

A model plugin is mostly data (``ModelDescription``, usually loaded from YAML) and, only where a
model needs it, a ``Reader`` (its output files to canonical form) and a ``GridProvider`` (its mesh
files to geometry). Facts about the model live here once, not in every recipe (ADR 0020): a
stream (``Stream``) is a set of files the model writes, with its grid, frequency and how it was
sampled; a variable (``Quantity``) is what is in them, with its units, mask and levels, and the
streams it is in. For one output, the core joins the two into a ``ModelVariable``.

>>> awi = ModelDescription.from_mapping({
...     "name": "awiesm3-lr",
...     "calendar": "proleptic_gregorian",
...     "reader": "xios",
...     "grids": {"oifs": {"provider": "in_file", "layout": "regular", "label": "g271",
...                        "nominal_resolution": "100 km"}},
...     "streams": {
...         "1m": {"grid": "oifs", "files": "atm_1m_{variable}_{year}.nc", "frequency": "mon"},
...         "1m_acc": {
...             "grid": "oifs", "files": "atm_1m_{variable}_{year}.nc", "frequency": "mon",
...             "accumulated": "1h",
...         },
...     },
...     "variables": {"2t": {"streams": ["1m"], "units": "K"}, "ssrd": {"streams": ["1m_acc"]}},
... })
>>> awi.resolve("ssrd", "mon").accumulated, awi.resolve("ssrd", "mon").files
('1h', 'atm_1m_ssrd_{year}.nc')
>>> ModelDescription.from_mapping({"name": "x", "variables": {"chl": {"files": "chl.nc"}}})
Traceback (most recent call last):
...
mipwright.errors.MipwrightError: [model] model 'x': 4 problems
  - calendar: missing
  - reader: missing
  - variables.chl.files: a stream fact; it belongs on the variable's stream
  - variables.chl.streams: missing
"""

import math
from collections.abc import Callable, Collection, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from importlib.resources.abc import Traversable
from pathlib import Path
from types import MappingProxyType
from typing import Any, Protocol, runtime_checkable

import xarray as xr
import yaml

from mipwright import canonical, region, timemethod, yamltext
from mipwright.errors import MipwrightError
from mipwright.units import Correction, parse, same, seconds

LAYOUTS = ("regular", "unstructured")
FREQUENCIES = ("1hr", "3hr", "6hr", "day", "mon", "yr", "dec")
# Facts about a set of files, and facts about a quantity in every file it is in (ADR 0020).
STREAM_FACTS = (
    "grid",
    "files",
    "frequency",
    "time_method",
    "accumulated",
    "time_step",
    "reader",
    "categories",
    "level_terms",
)
VARIABLE_FACTS = (
    "streams",
    "variable",
    "units",
    "units_correction",
    "mask",
    "missing_means",
    "missing_at_floor",
    "at_end_of_step",
    "outside",
    "level_kind",
    "one_number_for",
)


GRID_FACTS = ("provider", "layout", "label", "nominal_resolution")
"""What every grid in a model description says; one that says ``moves_to`` can be without a
``label``."""


@dataclass(frozen=True)
class Mask:
    """Which cells of a grid a variable has values for, such as land (ADR 0060): those where the
    model's ``variable`` is ``above`` a limit, or ``below`` one. The limit itself is outside. It is
    the same at all time steps, unless it ``changes``, such as where there is snow (ADR 0073).

    >>> land = Mask("slt", above=0)
    >>> land.rule, land.inside(xr.DataArray([0.0, 2.0, float("nan")])).values.tolist()
    ('slt > 0', [False, True, False])
    """

    variable: str
    above: float | None = None
    below: float | None = None
    changes: bool = False

    def __post_init__(self) -> None:
        if (self.above is None) == (self.below is None):
            raise MipwrightError("model", f"mask from {self.variable}: one limit, above or below")

    @property
    def limit(self) -> float:
        """The limit, whichever side is inside."""
        [limit] = [x for x in (self.above, self.below) if x is not None]
        return limit

    @property
    def rule(self) -> str:
        """The mask in words."""
        return f"{self.variable} {'<' if self.above is None else '>'} {self.limit:g}"

    def inside(self, values: xr.DataArray) -> xr.DataArray:
        """True where ``values`` are inside, False also where they are missing."""
        return values < self.limit if self.above is None else values > self.limit


@dataclass(frozen=True)
class Grid:
    """A model grid. ``provider`` names the grid provider that builds its geometry (``in_file``:
    the coordinates are in the output files; ``fesom_mesh``: from FESOM mesh files at ``path``).
    ``label`` is the registered CMIP7 grid label, ``nominal_resolution`` CMIP's class for the size
    of its cells (ADR 0031); ``description`` goes into the files' ``grid`` attribute. ``levels``
    names the coordinate entry of each generic level on this grid (``{olevel: depth_coord}`` for
    z-levels). ``fields`` names what the provider gives besides coordinates (``cell_area``):
    recipes use them like variables, alone or together with some. ``masks``: the parts of the grid
    that a variable's ``mask`` can name (``land``), and what each is made from (ADR 0060).
    ``moves_to``: the regular grid that a recipe can move its values to (``regrid_mean``, ADR 0098).
    Such a grid may have no registered label, which is then empty: it can be read, not written."""

    name: str
    provider: str
    layout: str
    label: str
    nominal_resolution: str
    path: str | None = None
    description: str | None = None
    levels: Mapping[str, str] = field(default_factory=lambda: MappingProxyType({}))
    fields: tuple[str, ...] = ()
    masks: Mapping[str, Mask] = field(default_factory=lambda: MappingProxyType({}))
    moves_to: str | None = None


@dataclass(frozen=True)
class Fill:
    """A reviewed fact: where the file has no value (its fill), the value is ``value``, because
    ``reason`` (FESOM writes sea ice only where there is ice: missing is ice-free, 0). Or the same
    outside a mask that changes: the area of the snow is 0 where there is no snow (ADR 0075)."""

    value: float
    reason: str


@dataclass(frozen=True)
class Note:
    """What users of an output should know and CMIP's description doesn't say. ``text`` goes into
    the file, after the description; ``reason``, how one knows it, into the run record
    (ADR 0077)."""

    text: str
    reason: str


@dataclass(frozen=True)
class Stream:
    """A set of files the model writes (an XIOS ``file_def``, an ICON ``output_nml``): on
    ``grid``, named by ``files`` (``{variable}`` is a variable's name in the files, ``{year}``
    the year), at ``frequency`` (``mon``, ``day``, ...). ``time_method`` and ``accumulated`` are
    said here when they hold for every field in it. ``time_step`` is that of the model
    part that wrote it (``15min``, ADR 0058). ``reader`` names the reader of these files
    where it isn't the model's (ADR 0053). ``categories`` is for files with a value for each land
    use type or the like: the model's name for each, and CMIP's (``pst: pastures``, ADR 0055).
    ``level_terms`` is for files on levels with a formula: a recipe for each field in it
    (``ps: time_mean(sp)``, ADR 0056)."""

    name: str
    grid: str
    files: str
    frequency: str
    time_method: str | None = None
    accumulated: str | None = None
    time_step: str | None = None
    reader: str | None = None
    categories: Mapping[str, str] = field(default_factory=lambda: MappingProxyType({}))
    level_terms: Mapping[str, str] = field(default_factory=lambda: MappingProxyType({}))


@dataclass(frozen=True)
class Quantity:
    """A variable in the model description: what is true of it in every file it is in, and the
    streams it is in. ``variable`` is its name in the files where that differs from its key
    (ADR 0019). ``level_kind`` applies in a stream whose files give it levels."""

    name: str
    streams: tuple[str, ...]
    variable: str | None = None
    units: str | None = None
    units_correction: Correction | None = None
    mask: str | None = None
    missing_means: Fill | None = None
    missing_at_floor: str | None = None
    at_end_of_step: str | None = None
    outside: Fill | None = None
    level_kind: str | None = None
    one_number_for: str | None = None

    @property
    def in_file(self) -> str:
        """The variable's name in its files."""
        return self.variable or self.name


class _Names(Mapping[str, str]):
    """Names by name, which can't change. It can be hashed and pickled, unlike a
    ``MappingProxyType``.

    >>> _Names({"a": "x", "b": "y"}) == {"b": "y", "a": "x"}, hash(_Names({})) == hash(_Names({}))
    (True, True)
    """

    __slots__ = ("_pairs",)

    def __init__(self, names: Mapping[str, str]) -> None:
        self._pairs = dict(names)

    def __getitem__(self, name: str) -> str:
        return self._pairs[name]

    def __iter__(self) -> Iterator[str]:
        return iter(self._pairs)

    def __len__(self) -> int:
        return len(self._pairs)

    def __hash__(self) -> int:
        return hash(frozenset(self._pairs.items()))

    def __repr__(self) -> str:
        return repr(self._pairs)


@dataclass(frozen=True)
class ModelVariable:
    """One variable in one stream, as one output reads it (``ModelDescription.resolve``). Its
    ``name`` is the name the recipe uses (``NPPn``, or ``NPPn@fesom_day`` naming the stream);
    ``variable`` is its name in the files, where that differs. Readers look it up by ``in_file``
    and give it as ``name``. ``stream`` and ``frequency`` say which files it was read from.

    ``units``: used where a file has no units attribute, never over one it has; except that a
    dimensionless value refines a file's ``1``, which says dimensionless but not on what scale
    (``g kg-1``, ``%``, or ``1`` to confirm a plain fraction).
    ``units_correction``: a reviewed fix where the file's units attribute is wrong or not CF
    (``found``, the right ``units``, the ``reason``). It applies only while the file still says
    ``found``.
    ``accumulated``: the accumulation period (``1h``) for fields summed since the last output.
    ``time_step``: the model's time step (``1h``). A mean over a single one is the value of that
    step (ADR 0058).
    ``mask``: the mask of its grid that says where its values are valid (``land``). The run sets
    the others to missing (ADR 0060); a reader has nothing to do for it.
    ``level_kind``: what its levels are.
    ``time_method``: how it was sampled in time (``mean``, ``point``, ``maximum``, ``minimum``,
    ``sum``), for files that don't say (``mipwright.timemethod``, ADR 0015).
    ``missing_means``: what a missing value (the file's fill) stands for, with its reason
    (``Fill``); the run fills it in after reading, for this variable only (ADR 0016).
    ``missing_at_floor``: why the model's value at the sea floor is not one, for a variable at the
    edges of the layers; the run sets the deepest value of each column to missing (ADR 0079).
    ``at_end_of_step``: why each value over a step of some hours is given as one at the end of that
    step; the run puts it there, without time bounds (ADR 0099).
    ``outside``: its value outside a ``mask`` that changes, with its reason; without it, those cells
    are missing (ADR 0075).
    ``one_number_for``: the CMIP7 region (``glb``, ``nh``) this is the model's own mean or sum over:
    one number per time step, without cells (ADR 0052).
    ``reader``: the name of the reader of its files, the stream's or else the model's (ADR 0053).
    ``categories``: the model's name for each category in the files, and CMIP's (ADR 0055). The
    reader gives CMIP's in the canonical ``category``.
    ``level_terms``: the recipes of the fields in its levels' formula (ADR 0056). The run follows
    them; a reader has nothing to do for them.

    It can be a key of a cache and be sent to another process, both mappings included.
    """

    name: str
    grid: str
    files: str
    units: str | None = None
    accumulated: str | None = None
    mask: str | None = None
    level_kind: str | None = None
    units_correction: Correction | None = None
    time_method: str | None = None
    missing_means: Fill | None = None
    variable: str | None = None
    stream: str | None = None
    frequency: str | None = None
    one_number_for: str | None = None
    reader: str | None = None
    categories: Mapping[str, str] = field(default_factory=dict)
    level_terms: Mapping[str, str] = field(default_factory=dict)
    time_step: str | None = None
    outside: Fill | None = None
    missing_at_floor: str | None = None
    at_end_of_step: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "categories", _Names(self.categories))
        object.__setattr__(self, "level_terms", _Names(self.level_terms))

    @property
    def in_file(self) -> str:
        """The variable's name in its files.

        >>> ModelVariable("NPPn@fesom_day", "core3", "x", variable="NPPn").in_file
        'NPPn'
        """
        return self.variable or self.name

    def categories_problem(self, data: xr.Dataset) -> str | None:
        """What is wrong with the categories of this variable in ``data`` (canonical), if the
        description names any. Their order doesn't matter.

        >>> v = ModelVariable("gppLut", "g", "x", categories={"pst": "pastures", "crp": "crops"})
        >>> data = xr.Dataset({"gppLut": ("category", [1.0, 2.0])})
        >>> v.categories_problem(data.assign_coords(category=["crops", "pastures"]))
        >>> v.categories_problem(data.assign_coords(category=["crops", "pst"]))
        'gppLut: the description has the categories crops, pastures, the data crops, pst'
        """
        if not self.categories:
            return None
        over = canonical.CATEGORY in data[self.name].dims and canonical.CATEGORY in data.coords
        have = sorted(map(str, data[canonical.CATEGORY].values)) if over else []
        want = sorted(self.categories.values())
        if have == want:
            return None
        return (
            f"{self.name}: the description has the categories {', '.join(want)}, "
            f"the data {', '.join(have) or 'none'}"
        )


def by_file_name(variables: Sequence[ModelVariable]) -> dict[str, ModelVariable]:
    """The variables read together, by their name in the files. Two that share a file name
    (``NPPn`` and ``NPPn@fesom_day``, both ``NPPn`` in the files) can't be told apart once their
    files are read together: a ``[model]`` error.

    >>> sorted(by_file_name([ModelVariable("NPPn@fesom_day", "g", "x", variable="NPPn")]))
    ['NPPn']
    """
    owners: dict[str, list[str]] = {}
    for v in variables:
        owners.setdefault(v.in_file, []).append(v.name)
    shared = [
        f"{', '.join(sorted(names))} are all {source!r} in the files"
        for source, names in sorted(owners.items())
        if len(names) > 1
    ]
    if shared:
        raise MipwrightError(
            "model", "variables read together share a name in the files", tuple(shared)
        )
    return {v.in_file: v for v in variables}


@dataclass(frozen=True)
class ModelDescription:
    """A model as mipwright sees it: its calendar, its reader's name (for every stream that names
    none of its own), its grids, the streams of files it writes and the variables in them.
    ``notes`` are for single outputs, by their names in the recipes. ``derived`` has the recipe of
    each input that is made from others before a recipe uses it, by its name (ADR 0089).
    ``from_yaml`` loads one from a plugin's file."""

    name: str
    calendar: str
    reader: str
    grids: Mapping[str, Grid] = field(default_factory=lambda: MappingProxyType({}))
    streams: Mapping[str, Stream] = field(default_factory=lambda: MappingProxyType({}))
    variables: Mapping[str, Quantity] = field(default_factory=lambda: MappingProxyType({}))
    notes: Mapping[str, Note] = field(default_factory=lambda: MappingProxyType({}))
    derived: Mapping[str, str] = field(default_factory=lambda: MappingProxyType({}))

    @property
    def readers(self) -> tuple[str, ...]:
        """The names of all its readers: its own and those of single streams (ADR 0053)."""
        named = (s.reader for s in self.streams.values() if s.reader is not None)
        return tuple(sorted({self.reader, *named}))

    def field_grid(self, name: str) -> Grid | None:
        """The grid that has field ``name``, if one has."""
        return next((g for g in self.grids.values() if name in g.fields), None)

    def grid_fields(self) -> list[str]:
        """The names of the fields that the grids have, sorted. They have no time axis."""
        return sorted({f for g in self.grids.values() for f in g.fields})

    def inputs(self) -> list[str]:
        """Every name a recipe may use: the variables, ``variable@stream`` for each stream a
        variable is in, the grids' fields and the derived inputs."""
        named = (f"{v.name}@{s}" for v in self.variables.values() for s in v.streams)
        return sorted({*self.variables, *named, *self.grid_fields(), *self.derived})

    def choose_stream(
        self, name: str, frequency: str | None, whose: str = "the output"
    ) -> tuple[str, str]:
        """The stream that serves recipe input ``name`` for an output at ``frequency``, and
        why (ADR 0020): the one named (``NPPn@fesom_day``), the variable's only stream, or the
        one at the output's frequency. The run never picks a finer stream to average: with
        none at the output's frequency, the recipe names one (in ``time_mean``). ``whose`` frequency
        it is goes into the reason: a mask that changes has that of its input (ADR 0076).

        >>> m = ModelDescription.from_mapping({
        ...     "name": "m", "calendar": "standard", "reader": "r",
        ...     "grids": {"g": {"provider": "in_file", "layout": "regular", "label": "g1",
        ...                     "nominal_resolution": "100 km"}},
        ...     "streams": {
        ...         "mon": {"grid": "g", "files": "{variable}.nc", "frequency": "mon"},
        ...         "day": {"grid": "g", "files": "{variable}_day.nc", "frequency": "day"},
        ...     },
        ...     "variables": {"NPPn": {"streams": ["mon", "day"]}},
        ... })
        >>> m.choose_stream("NPPn", "day"), m.choose_stream("NPPn@day", "mon")
        (('day', "the output's frequency"), ('day', 'named in the recipe'))
        >>> m.choose_stream("NPPn", "yr")
        Traceback (most recent call last):
        ...
        mipwright.errors.MipwrightError: [recipe] NPPn: in streams mon (mon), day (day), none at ...
        """
        key, _, named = name.partition("@")
        if key not in self.variables:
            raise MipwrightError("recipe", f"{name}: not a variable of model {self.name!r}")
        streams = self.variables[key].streams
        if named:
            if named not in streams:
                raise MipwrightError(
                    "recipe",
                    f"{name}: {key} is not in stream {named!r} (streams: {', '.join(streams)})",
                )
            return named, "named in the recipe"
        if len(streams) == 1:
            return streams[0], "its only stream"
        at = [s for s in streams if self.streams[s].frequency == frequency]
        if len(at) == 1:
            return at[0], f"{whose}'s frequency"
        listed = ", ".join(f"{s} ({self.streams[s].frequency})" for s in streams)
        why = (
            f"{len(at)} at {whose}'s frequency {frequency}"
            if at
            else f"none at {whose}'s frequency {frequency}"
        )
        raise MipwrightError(
            "recipe",
            f"{name}: in streams {listed}, {why}; name one in the recipe, in backticks: "
            f"`{key}@{(at or streams)[0]}`",
        )

    def resolve(self, name: str, frequency: str | None) -> ModelVariable:
        """Recipe input ``name`` for an output at ``frequency``: the variable in its chosen
        stream (``choose_stream``), with the facts of both."""
        stream = self.streams[self.choose_stream(name, frequency)[0]]
        return self._in_stream(name, stream)

    def readable(self) -> dict[str, ModelVariable]:
        """Every variable in every stream it is in, by the name a recipe would use for it:
        ``NPPn`` for a variable in one stream, ``NPPn@fesom_day`` for each of several."""
        out: dict[str, ModelVariable] = {}
        for v in self.variables.values():
            for s in v.streams:
                name = v.name if len(v.streams) == 1 else f"{v.name}@{s}"
                out[name] = self._in_stream(name, self.streams[s])
        return out

    def _in_stream(self, name: str, stream: Stream) -> ModelVariable:
        q = self.variables[name.partition("@")[0]]
        return ModelVariable(
            name=name,
            grid=stream.grid,
            files=stream.files.replace("{variable}", q.in_file),
            units=q.units,
            accumulated=stream.accumulated,
            mask=q.mask,
            level_kind=q.level_kind,
            units_correction=q.units_correction,
            time_method=stream.time_method,
            missing_means=q.missing_means,
            variable=q.in_file if q.in_file != name else None,
            stream=stream.name,
            frequency=stream.frequency,
            one_number_for=q.one_number_for,
            reader=stream.reader or self.reader,
            categories=stream.categories,
            level_terms=stream.level_terms,
            time_step=stream.time_step,
            outside=q.outside,
            missing_at_floor=q.missing_at_floor,
            at_end_of_step=q.at_end_of_step,
        )

    @classmethod
    def from_yaml(cls, path: Path | Traversable) -> ModelDescription:
        """Load from a YAML file (or a package resource); a YAML error is a ``[model]`` error
        naming the file."""
        try:
            data, repeated = yamltext.parse(path.read_text(encoding="utf-8"))
        except (OSError, yaml.YAMLError) as err:
            raise MipwrightError("model", f"{path}: {err}") from err
        if not isinstance(data, Mapping):
            raise MipwrightError("model", f"{path}: expected a mapping at the top")
        return cls._build(data, repeated)

    @classmethod
    def from_mapping(cls, data: Mapping[str, Any]) -> ModelDescription:
        """Build from plain data (parsed YAML). Raises one ``MipwrightError`` with every problem."""
        return cls._build(data, [])

    @classmethod
    def _build(cls, data: Mapping[str, Any], problems: list[str]) -> ModelDescription:
        """Build from plain data; ``problems`` are those already found in its file."""
        sections = ("grids", "streams", "variables", "derived", "notes")
        top = _fields(data, "", ("name", "calendar", "reader"), sections, problems)
        _text(top, "", ("name", "calendar", "reader"), problems)
        grids_declared = _section(data, "grids", problems)
        grids: dict[str, Grid] = {}
        for gname, g in sorted(grids_declared.items()):
            unlabelled = "moves_to" in g and "label" not in g
            got = _fields(
                {**g, "label": ""} if unlabelled else g,
                f"grids.{gname}.",
                GRID_FACTS,
                ("path", "description", "levels", "fields", "masks", "moves_to"),
                problems,
            )
            texts = (*GRID_FACTS, "path", "description", "moves_to")
            _text(got, f"grids.{gname}.", texts, problems)
            names = got.get("fields", [])
            if not isinstance(names, list) or not all(isinstance(n, str) for n in names):
                problems.append(f"grids.{gname}.fields: expected a list of names")
                got.pop("fields")
            elif "fields" in got:
                got["fields"] = tuple(names)
            levels = got.get("levels", {})
            if not isinstance(levels, Mapping) or not all(
                isinstance(k, str) and isinstance(v, str) for k, v in levels.items()
            ):
                problems.append(f"grids.{gname}.levels: expected a mapping of names to names")
                got.pop("levels")
            elif "levels" in got:
                got["levels"] = MappingProxyType(dict(levels))
            if "masks" in got:
                got["masks"] = _masks(got["masks"], f"grids.{gname}.masks", problems)
            if "layout" in got and got["layout"] not in LAYOUTS:
                problems.append(f"grids.{gname}.layout: {got['layout']!r}, one of {LAYOUTS}")
            elif set(GRID_FACTS) <= got.keys():
                grids[gname] = Grid(name=gname, **got)
        streams: dict[str, Stream] = {}
        for sname, st in sorted(_section(data, "streams", problems).items()):
            where = f"streams.{sname}."
            misplaced = sorted(k for k in st if k in VARIABLE_FACTS)
            problems += [
                f"{where}{k}: a variable fact; it belongs on each variable in the stream"
                for k in misplaced
            ]
            rest = {k: v for k, v in st.items() if k not in misplaced}
            got = _fields(
                rest,
                where,
                ("grid", "files", "frequency"),
                STREAM_FACTS[3:],
                problems,
            )
            mappings = ("categories", "level_terms")
            _text(got, where, [f for f in STREAM_FACTS if f not in mappings], problems)
            if "categories" in got:
                got["categories"] = _categories(got["categories"], f"{where}categories", problems)
            if "level_terms" in got:
                terms = got["level_terms"]
                if (
                    not isinstance(terms, Mapping)
                    or not terms
                    or not all(isinstance(x, str) and x for kv in terms.items() for x in kv)
                ):
                    problems.append(f"{where}level_terms: expected a recipe for each term")
                    terms = {}
                got["level_terms"] = MappingProxyType(dict(terms))
            for period in ("accumulated", "time_step"):
                if isinstance(got.get(period), str):
                    try:
                        seconds(got[period], layer="model")
                    except MipwrightError as err:
                        problems.append(f"{where}{period}: {err.message}")
            if "frequency" in got and got["frequency"] not in FREQUENCIES:
                problems.append(
                    f"{where}frequency: {got['frequency']!r}, one of {', '.join(FREQUENCIES)}"
                )
            if "time_method" in got:
                problems += timemethod.check(str(got["time_method"]), f"{where}time_method")
            if "grid" in got and got["grid"] not in grids_declared:
                known = ", ".join(sorted(grids_declared)) or "none"
                problems.append(f"{where}grid: {got['grid']!r} is not in grids (grids: {known})")
            elif {"grid", "files", "frequency"} <= got.keys():
                streams[sname] = Stream(name=sname, **got)
        streams_declared = _section(data, "streams", [])
        variables: dict[str, Quantity] = {}
        for vname, v in sorted(_section(data, "variables", problems).items()):
            where = f"variables.{vname}."
            misplaced = sorted(k for k in v if k in STREAM_FACTS)
            problems += [
                f"{where}{k}: a stream fact; it belongs on the variable's stream" for k in misplaced
            ]
            rest = {k: x for k, x in v.items() if k not in misplaced}
            got = _fields(rest, where, ("streams",), VARIABLE_FACTS[1:], problems)
            _text(got, where, ("units", "mask", "level_kind", "one_number_for"), problems)
            if "units" in got:
                problems += _units(got["units"], f"{where}units")
            kind = got.get("level_kind")
            if isinstance(kind, str) and kind not in canonical.LEVEL_KINDS:
                problems.append(
                    f"{where}level_kind: {kind!r}, one of {', '.join(canonical.LEVEL_KINDS)}"
                )
            covers = got.get("one_number_for")
            if isinstance(covers, str) and covers not in region.REGIONS:
                problems.append(
                    f"{where}one_number_for: {covers!r}, one of {', '.join(region.REGIONS)}"
                )
            if "units_correction" in got:
                got["units_correction"] = _correction(
                    got["units_correction"], f"{where}units_correction", problems
                )
            if "missing_means" in got:
                got["missing_means"] = _fill(
                    got["missing_means"], f"{where}missing_means", problems
                )
            if "missing_at_floor" in got:
                got["missing_at_floor"] = _reason(
                    got["missing_at_floor"], f"{where}missing_at_floor", problems
                )
                if kind != "depth":
                    problems.append(f"{where}missing_at_floor: needs level_kind: depth")
                if "missing_means" in got:
                    problems.append(
                        f"{where}missing_at_floor: missing_means would fill the floor in again"
                    )
            if "at_end_of_step" in got:
                got["at_end_of_step"] = _reason(
                    got["at_end_of_step"], f"{where}at_end_of_step", problems
                )
            if "outside" in got:
                got["outside"] = _fill(got["outside"], f"{where}outside", problems)
                if "mask" not in got:
                    problems.append(f"{where}outside: outside of what? It needs a mask")
            if "variable" in got and not (isinstance(got["variable"], str) and got["variable"]):
                problems.append(f"{where}variable: expected a non-empty string")
            names = got.get("streams")
            if "streams" not in got:
                continue
            if not (isinstance(names, list) and names and all(isinstance(n, str) for n in names)):
                problems.append(f"{where}streams: expected a list of stream names")
                continue
            unknown = [n for n in names if n not in streams_declared]
            if unknown:
                known = ", ".join(sorted(streams_declared)) or "none"
                problems.append(
                    f"{where}streams: {', '.join(map(repr, unknown))} not in streams"
                    f" (streams: {known})"
                )
            elif len(set(names)) != len(names):
                problems.append(f"{where}streams: a stream is listed twice")
            elif not misplaced:
                got["streams"] = tuple(names)
                variables[vname] = Quantity(name=vname, **got)
        problems += _mask_problems(grids, streams, variables)
        problems += _move_problems(grids, grids_declared)
        problems += [
            f"variables.{v.name}.at_end_of_step: only for steps of some hours, and stream {name} "
            f"is {streams[name].frequency or 'without a frequency'}"
            for v in variables.values()
            if v.at_end_of_step is not None
            for name in v.streams
            if name in streams and not str(streams[name].frequency).endswith("hr")
        ]
        in_stream: dict[tuple[str, str], list[str]] = {}
        for q in variables.values():
            if q.outside is not None:  # something made from the field, not the field again
                continue
            for sname in q.streams:
                in_stream.setdefault((sname, q.in_file), []).append(q.name)
        problems += [
            f"streams.{sname}: {', '.join(sorted(qs))} are all {f!r} in its files"
            for (sname, f), qs in sorted(in_stream.items())
            if len(qs) > 1
        ]
        owners: dict[str, list[str]] = {}
        for g in grids.values():
            for f in g.fields:
                owners.setdefault(f, []).append(g.name)
        problems += [
            f"grids.{', '.join(gs)}.fields: {f!r} is on {len(gs)} grids; recipes can't tell which"
            for f, gs in sorted(owners.items())
            if len(gs) > 1
        ]
        problems += [
            f"variables.{f}: also a field of grid {gs[0]!r}; recipes can't tell which"
            for f, gs in sorted(owners.items())
            if f in variables
        ]
        derived = {}
        for dname, said in sorted(_section(data, "derived", problems).items()):
            got = _fields(said, f"derived.{dname}.", ("recipe",), (), problems)
            _text(got, f"derived.{dname}.", ("recipe",), problems)
            if "recipe" in got:
                derived[dname] = got["recipe"]
            if "@" in dname:
                problems.append(f"derived.{dname}: an @ is for the stream of a variable")
            if dname in variables or dname in owners:
                problems.append(
                    f"derived.{dname}: also a variable or a field of a grid; recipes can't tell "
                    "which"
                )
        notes = {}
        for output, said in sorted(_section(data, "notes", problems).items()):
            if (note := _note(said, f"notes.{output}", problems)) is not None:
                notes[output] = note
        name = top.get("name", "?")
        if problems:
            n = len(problems)
            raise MipwrightError(
                "model", f"model {name!r}: {n} problem{'s' * (n != 1)}", tuple(problems)
            )
        return cls(
            name=name,
            calendar=top["calendar"],
            reader=top["reader"],
            grids=MappingProxyType(grids),
            streams=MappingProxyType(streams),
            variables=MappingProxyType(variables),
            notes=MappingProxyType(notes),
            derived=MappingProxyType(derived),
        )


@dataclass(frozen=True)
class Geometry:
    """A grid's geometry in canonical names: ``coords`` holds ``lat``, ``lon`` (and
    ``lat_vertices``, ``lon_vertices``, ``level``, ``level_bounds`` and the terms of the levels'
    formula, ``level_term_<name>``, when known) as coordinates only; ``fields`` holds the grid's
    fields (``Grid.fields``) as data variables with units, on the same dimensions, or on
    ``level_edge`` for one at the edges of the layers (``canonical.LEVEL_EDGE``, ADR 0088).
    ``paths``, if the provider can make them, gives the paths across the grid at given latitudes
    (``canonical.PATH_PARTS``, ADR 0086), the openings between the basins (``OPENING_PARTS``) and
    the place of its cells (``CELL_PARTS``, ADR 0090): as much of it as the provider can say. It is
    called only for an output that needs them. ``moves``, for a grid with ``moves_to``, gets the
    data as it was read, with the cells' centres and corners, and the other grid's ``coords``; it
    gives which cells go where (``canonical.MOVE_PARTS``, ADR 0098)."""

    layout: str
    coords: xr.Dataset
    fields: xr.Dataset = field(default_factory=xr.Dataset)
    paths: Callable[[], xr.Dataset] | None = None
    moves: Callable[[xr.Dataset, xr.Dataset], xr.Dataset] | None = None


@runtime_checkable
class GridProvider(Protocol):
    """Builds a grid's geometry, e.g. from mesh files. Registered under ``mipwright.grids``. One
    that reads no files of its own can say ``takes_path = False``: a run file that gives such a grid
    a path is refused, as it would change nothing. One that takes a folder can say which files in it
    it reads (``GridFiles``)."""

    name: str

    def geometry(self, grid: Grid, sample: xr.Dataset | None) -> Geometry: ...


@runtime_checkable
class GridFiles(Protocol):
    """A grid provider that says which files it reads, for the run record (ADR 0101): those at the
    grid's ``path``, without opening one. Without it, they are the file there, or every file
    directly in the folder."""

    def grid_files(self, grid: Grid) -> Sequence[Path]: ...


class InFile:
    """The ``in_file`` grid provider: the coordinates are in the output files, so the reader
    finds them there; the geometry it returns is empty."""

    name = "in_file"
    takes_path = False

    def geometry(self, grid: Grid, sample: xr.Dataset | None) -> Geometry:
        return Geometry(layout=grid.layout, coords=xr.Dataset())


IN_FILE = InFile()


@runtime_checkable
class Reader(Protocol):
    """Opens a model's output files and returns them in canonical form (``canonical.py``), lazily.
    Registered under ``mipwright.readers``. Model names and quirks end here. ``geometry`` is
    what the grid's provider gives; its ``coords`` are empty for a grid whose coordinates are in
    the files (``in_file``)."""

    name: str

    def read(
        self, files: Sequence[Path], variables: Sequence[ModelVariable], geometry: Geometry
    ) -> xr.Dataset: ...


@runtime_checkable
class FileFinder(Protocol):
    """Optional, for a reader whose files can't be named by ``{year}`` alone (ICON names each file
    after the stamp at the end of its interval, so December is in next year's first file): the
    files that hold ``year`` of ``variable`` under ``directory``. A file it expects but can't
    find is returned anyway, so the run reports it missing. Without it, ``year_files`` applies."""

    def files(self, variable: ModelVariable, directory: Path, year: int) -> list[Path]: ...


def file_finder(reader: object) -> Callable[[ModelVariable, Path, int], list[Path]]:
    """How ``reader`` finds a year's files: its own ``files`` (``FileFinder``), else
    ``year_files``."""
    return reader.files if isinstance(reader, FileFinder) else year_files


def year_files(variable: ModelVariable, directory: Path, year: int) -> list[Path]:
    """The default: ``variable.files`` with ``{year}`` filled in, under ``directory``.

    >>> v = ModelVariable(name="2t", grid="oifs", files="atm_1m_2t_{year}-{year}.nc")
    >>> year_files(v, Path("out"), 1850)
    [PosixPath('out/atm_1m_2t_1850-1850.nc')]
    >>> year_files(ModelVariable(name="t", grid="g", files="t_{stamp}.nc"), Path("out"), 1850)
    Traceback (most recent call last):
    ...
    mipwright.errors.MipwrightError: [model] t: files 't_{stamp}.nc' has {stamp}; ...
    """
    try:
        return [directory / variable.files.format(year=year)]
    except (KeyError, IndexError, ValueError) as err:
        raise MipwrightError(
            "model",
            f"{variable.name}: files {variable.files!r} has {{{err.args[0] if err.args else ''}}}"
            "; only {year} is filled in, unless the reader finds its own files (FileFinder)",
        ) from err


def same_in_every_file(
    name: str, found: Sequence[tuple[Path, xr.Dataset]], *, corners: bool = True
) -> None:
    """Refuse the pieces of one variable, a canonical dataset from each file, if they can't be
    joined over time: xarray takes attributes, cells and corners from the first piece and doesn't
    look at the others. All must have

    - the same units (however spelled) and the same ``time_method``;
    - time bounds, or none of them;
    - the same cells and levels, number for number, and the same corners. ``corners=False``
      leaves the corners out, for a reader that puts those of a mesh in their place.

    The values aren't read. Every difference is listed, with the files.

    >>> def file(name, units):
    ...     return Path(name), xr.Dataset({"2t": ("time", [280.0], {"units": units})})
    >>> same_in_every_file("2t", [file("1850.nc", "K"), file("1851.nc", "kelvin")])
    >>> same_in_every_file("2t", [file("1850.nc", "K"), file("1851.nc", "degC")])
    Traceback (most recent call last):
    ...
    mipwright.errors.MipwrightError: [model] 2t: its files don't agree
      - units: K in 1850.nc; degC in 1851.nc
    """
    paths = [path for path, _ in found]
    pieces = [ds for _, ds in found]

    def differ(what: str, said: Sequence[str]) -> list[str]:
        groups: dict[str, list[Path]] = {}
        for path, text in zip(paths, said, strict=True):
            groups.setdefault(text, []).append(path)
        if len(groups) < 2:
            return []
        return [f"{what}: " + "; ".join(f"{t} in {_files(p)}" for t, p in groups.items())]

    problems = differ("units", _one_spelling(name, [ds[name].attrs.get("units") for ds in pieces]))
    methods = [ds[name].attrs.get(timemethod.ATTR) or "none" for ds in pieces]
    problems += differ(timemethod.ATTR, methods)
    coordinates = [canonical.LAT, canonical.LON, canonical.LEVEL]
    for n in (canonical.TIME_BOUNDS, *coordinates, *(canonical.VERTICES if corners else ())):
        there = [n in ds.variables for ds in pieces]
        if not all(there):
            problems += differ(n, ["there" if t else "missing" for t in there])
        elif n == canonical.TIME_BOUNDS:
            continue  # each file has its own times
        elif sizes := differ(n, [" x ".join(map(str, ds[n].shape)) for ds in pieces]):
            problems += sizes
        else:
            first = pieces[0][n].variable
            others = [
                path
                for path, ds in zip(paths[1:], pieces[1:], strict=True)
                if not first.equals(ds[n].variable)
            ]
            if others:
                problems.append(f"{n}: other values in {_files(others)} than in {paths[0].name}")
    if problems:
        raise MipwrightError("model", f"{name}: its files don't agree", tuple(problems))


def _one_spelling(name: str, units: Sequence[str | None]) -> list[str]:
    """Each of ``units`` as the first one that means the same is spelled."""
    seen: dict[str, Any] = {}
    out = []
    for text in units:
        if text is None:
            out.append("none")
            continue
        if text not in seen:
            unit = parse(text, layer="model", what=name)
            text = next((t for t, u in seen.items() if same(u, unit)), text)
            seen.setdefault(text, unit)
        out.append(text)
    return out


def _files(paths: Sequence[Path]) -> str:
    """The first file's name, and how many more there are."""
    more = len(paths) - 1
    return paths[0].name + (f" and {more} more" if more else "")


def _correction(data: Any, where: str, problems: list[str]) -> Correction | None:
    if not isinstance(data, Mapping):
        problems.append(f"{where}: expected a mapping with found, units and reason")
        return None
    got = _fields(data, f"{where}.", ("found", "units", "reason"), (), problems)
    bad = sorted(k for k, v in got.items() if not isinstance(v, str) or not v.strip())
    problems += [f"{where}.{k}: expected a non-empty string" for k in bad]
    if "units" in got and "units" not in bad:
        problems += _units(got["units"], f"{where}.units")
    return Correction(**got) if len(got) == 3 and not bad else None


def _units(text: str, where: str) -> list[str]:
    """The problem with units nobody can read; none if they are fine."""
    try:
        parse(text, layer="model")
    except MipwrightError as err:
        return [f"{where}: {err.message}"]
    return []


def _fill(data: Any, where: str, problems: list[str]) -> Fill | None:
    if not isinstance(data, Mapping):
        problems.append(f"{where}: expected a mapping with value and reason")
        return None
    got = _fields(data, f"{where}.", ("value", "reason"), (), problems)
    value, reason = got.get("value"), got.get("reason")
    ok = True
    if "value" in got and (isinstance(value, bool) or not isinstance(value, int | float)):
        problems.append(f"{where}.value: expected a number, got {value!r}")
        ok = False
    if "reason" in got and (not isinstance(reason, str) or not reason.strip()):
        problems.append(f"{where}.reason: expected a non-empty string")
        ok = False
    if not ok or not isinstance(value, int | float) or not isinstance(reason, str):
        return None
    return Fill(float(value), reason)


def _reason(data: Any, where: str, problems: list[str]) -> str | None:
    """The ``reason`` of a fact that has nothing else to say, on one line."""
    if not isinstance(data, Mapping):
        problems.append(f"{where}: expected a mapping with reason")
        return None
    got = _fields(data, f"{where}.", ("reason",), (), problems)
    if "reason" not in got:
        return None
    if not isinstance(got["reason"], str) or not got["reason"].strip():
        problems.append(f"{where}.reason: expected a non-empty string")
        return None
    return " ".join(got["reason"].split())


def _note(data: Mapping[str, Any], where: str, problems: list[str]) -> Note | None:
    """A note for an output, its text on one line, however the YAML file breaks it."""
    got = _fields(data, f"{where}.", ("text", "reason"), (), problems)
    bad = [k for k, v in got.items() if not isinstance(v, str) or not v.strip()]
    problems += [f"{where}.{k}: expected a non-empty string" for k in bad]
    if len(got) < 2 or bad:
        return None
    return Note(" ".join(got["text"].split()), " ".join(got["reason"].split()))


def _masks(data: Any, where: str, problems: list[str]) -> Mapping[str, Mask]:
    """Each mask of a grid, by name: a variable and one limit."""
    if not (isinstance(data, Mapping) and data and all(isinstance(k, str) for k in data)):
        problems.append(f"{where}: expected a mapping of names to a variable and its limit")
        return MappingProxyType({})
    masks = {}
    for name, said in sorted(data.items()):
        at = f"{where}.{name}"
        if not isinstance(said, Mapping):
            problems.append(f"{at}: expected a mapping with variable, and above or below")
            continue
        got = _fields(said, f"{at}.", ("variable",), ("above", "below", "changes"), problems)
        _text(got, f"{at}.", ("variable",), problems)
        limits = {k: got[k] for k in ("above", "below") if k in got}
        wrong = [k for k, v in limits.items() if isinstance(v, bool) or not _finite(v)]
        problems += [f"{at}.{k}: expected a number, got {limits[k]!r}" for k in wrong]
        changes = got.get("changes", False)
        if not isinstance(changes, bool):
            problems.append(f"{at}.changes: expected true or false, got {changes!r}")
        if len(limits) != 1:
            problems.append(f"{at}: expected one limit, above or below, got {len(limits)}")
        elif "variable" in got and not wrong:
            numbers = {k: float(v) for k, v in limits.items()}
            masks[name] = Mask(got["variable"], **numbers, changes=changes is True)
    return MappingProxyType(masks)


def _finite(value: Any) -> bool:
    return isinstance(value, int | float) and math.isfinite(value)


def _mask_problems(
    grids: Mapping[str, Grid], streams: Mapping[str, Stream], variables: Mapping[str, Quantity]
) -> list[str]:
    """Masks that can't work: made from a variable that isn't on their grid or has a mask itself,
    or named by a variable whose grid has no such mask. The variable of a mask that changes may have
    one that doesn't."""
    problems = []
    for grid in grids.values():
        for name, mask in grid.masks.items():
            where = f"grids.{grid.name}.masks.{name}.variable: {mask.variable!r}"
            key, _, named = mask.variable.partition("@")
            source = variables.get(key)
            if source is None or (named and named not in source.streams):
                problems.append(f"{where} is not a variable of the model")
                continue
            on = {streams[s].grid for s in ([named] if named else source.streams) if s in streams}
            if on - {grid.name}:
                problems.append(f"{where} is on grid {', '.join(sorted(on - {grid.name}))}")
            if source.mask is None:
                continue
            if not mask.changes:
                problems.append(f"{where} has a mask itself")
            elif (its := grid.masks.get(source.mask)) is not None and its.changes:
                problems.append(f"{where} has a mask itself that changes, {source.mask}")
    for v in variables.values():
        if v.mask is None:
            continue
        if v.one_number_for is not None:
            problems.append(f"variables.{v.name}.mask: one number for a region has no cells")
        for g in sorted({streams[s].grid for s in v.streams if s in streams}):
            if g in grids and v.mask not in grids[g].masks:
                known = ", ".join(sorted(grids[g].masks)) or "none"
                problems.append(
                    f"variables.{v.name}.mask: grid {g!r} has no mask {v.mask!r} (masks: {known})"
                )
            elif g in grids and v.outside is not None and not grids[g].masks[v.mask].changes:
                problems.append(
                    f"variables.{v.name}.outside: only for a mask that changes, "
                    f"and {v.mask} doesn't"
                )
    return problems


def _move_problems(grids: Mapping[str, Grid], declared: Collection[str]) -> list[str]:
    """Grids whose values can't be moved to the one they name."""
    problems = []
    for grid in grids.values():
        if grid.moves_to is None:
            continue
        where = f"grids.{grid.name}.moves_to: {grid.moves_to!r}"
        if grid.moves_to not in declared:
            problems.append(f"{where} is not in grids (grids: {', '.join(sorted(declared))})")
        elif (to := grids.get(grid.moves_to)) is None:
            continue  # its own problems are there already
        elif grid.layout != "unstructured" or to.layout != "regular":
            problems.append(f"{where}: from an unstructured grid to a regular one only")
        elif not to.label:
            problems.append(f"{where} has no label, so nothing on it can be written")
        elif to.provider == InFile.name:
            problems.append(
                f"{where} has its cells in the files ({InFile.name}), and no file is read on it; "
                "it needs a provider that knows them"
            )
    return problems


def _categories(data: Any, where: str, problems: list[str]) -> Mapping[str, str]:
    """The model's name for each category, and CMIP's."""
    if not (isinstance(data, Mapping) and data):
        problems.append(f"{where}: expected a mapping of the model's names to CMIP's")
        return {}
    bad = [k for k, v in data.items() if not all(isinstance(n, str) and n for n in (k, v))]
    problems += [
        f"{where}.{k}: expected two names, got {k!r} and {data[k]!r}; put them in quotes"
        for k in bad
    ]
    names = [v for k, v in data.items() if k not in bad]
    problems += [f"{where}: {n!r} is there twice" for n in sorted(set(names)) if names.count(n) > 1]
    return MappingProxyType(dict(data))


def _section(data: Mapping[str, Any], key: str, problems: list[str]) -> Mapping[str, Any]:
    section = data.get(key, {})
    if not isinstance(section, Mapping):
        problems.append(f"{key}: expected a mapping, got {type(section).__name__}")
        return {}
    named = {k: v for k, v in section.items() if isinstance(k, str)}
    problems += [
        f"{key}: the name {k!r} is not text; put it in quotes (YAML reads NO and ON as false and "
        "true)"
        for k in section
        if not isinstance(k, str)
    ]
    bad = sorted(k for k, v in named.items() if not isinstance(v, Mapping))
    problems += [f"{key}.{k}: expected a mapping" for k in bad]
    return {k: v for k, v in named.items() if k not in bad}


def _text(got: dict[str, Any], where: str, keys: Sequence[str], problems: list[str]) -> None:
    """Take out of ``got`` the ``keys`` that must be text and aren't (``units: 1``), each a
    problem."""
    for key in keys:
        if key in got and not isinstance(got[key], str):
            value = got.pop(key)
            said = "nothing" if value is None else f"{value!r}, which YAML reads as no text"
            problems.append(f"{where}{key}: expected text, got {said}; put it in quotes")


def _fields(
    data: Mapping[str, Any],
    where: str,
    required: tuple[str, ...],
    optional: tuple[str, ...],
    problems: list[str],
) -> dict[str, Any]:
    got: dict[str, Any] = {}
    for key in required:
        if key not in data:
            problems.append(f"{where}{key}: missing")
        else:
            got[key] = data[key]
    known = (*required, *optional)
    for key in sorted(data, key=str):
        if key in optional:
            got[key] = data[key]
        elif key not in known:
            problems.append(f"{where}{key}: unknown key (known: {', '.join(sorted(known))})")
    return got
