"""The conformance kit: what every model plugin must do, checked on the plugin's own files.

A model plugin's tests call these on small files laid out like the model's output (or a run's
real output, on the machine where it lives); each returns one ``CheckResult`` per named check,
with every problem found:

- ``check_model``: the description's readers and grid providers are registered, every recipe
  parses against the model's inputs and compiles against the CMIP7 tables. No file is read.
- ``check_reader``: for each variable and year, what the reader finds and returns:

  ``files_found``  the files for the year exist (``FileFinder``, or ``files`` with ``{year}``);
  ``read``         the reader reads them without an error;
  ``canonical``    the dataset is canonical and its layout is the grid's, or it has no cells if
                   the variable is one number for a region (``one_number_for``); a global grid in
                   radians isn't (ICON writes radians; mipwright's canonical form is degrees);
  ``lazy``         no data variable is loaded into memory by ``read``;
  ``units``        every data variable's units parse, and units not from the file say why;
  ``model_facts``  ``accumulated`` and ``categories`` from the description reach the
                   data, and a calendar or ``time_method`` the file says agrees with the
                   description's;
  ``time_order``   time stamps strictly increase;
  ``time_bounds``  each step lies inside its bounds and the intervals join without gaps;
                   instantaneous values (``time_method: point``) have none, all others have
                   them;
  ``year_covered`` the year is covered from its first to its last day: a model that stamps a
                   mean at the end of its interval keeps December in next year's first file,
                   and its reader must find it there;
  ``coordinates``  latitudes and longitudes (and cell corners) are in range.

- ``sign_review``: the outputs whose sign CMIP fixes, with their recipes, for someone who knows
  the model's convention to check; files can't tell. The table fixes it (``positive``), or the
  standard name does (``water_flux_into_sea_water``).
- ``definition_review``: every output's recipe beside CMIP's description of it, for someone who
  knows the model to check that they mean the same; a part of a sum passes every other check.
- ``factor_review``: the outputs with an input whose file units name no scale (``1``), read as
  a plain fraction, for someone who knows the model to check; a dimensionless ``units`` in the
  model description says the scale and takes the output off the list.
- ``time_review``: the outputs with an input whose time method is assumed ``mean``: neither its
  file nor the model description says how it was sampled (ADR 0015). ``time_method`` in the
  description takes it off the list.

``failures`` flattens results into lines for an assertion message. Checks read attributes,
dimensions and coordinates only, never a data variable's values.

>>> from mipwright.findings import CheckResult
>>> failures([CheckResult.ok("read"), CheckResult.failed("lazy", "t 1990: loaded")])
['lazy: t 1990: loaded']
"""

import re
import textwrap
from collections.abc import Callable, Iterable, Mapping, Sequence
from itertools import pairwise
from pathlib import Path
from typing import Any

import numpy as np
import xarray as xr

from mipwright import canonical, mip, timemethod
from mipwright.canonical import Clock, clock, days_from
from mipwright.errors import MipwrightError, reported
from mipwright.findings import CheckResult
from mipwright.model import GridProvider, ModelDescription, ModelVariable, Reader, file_finder
from mipwright.stages import Plugins, compile_spec, longest_step, needs
from mipwright.units import parse, scale_assumption

READER_CHECKS = (
    "files_found",
    "read",
    "canonical",
    "lazy",
    "units",
    "model_facts",
    "time_order",
    "time_bounds",
    "year_covered",
    "coordinates",
)


def failures(results: Iterable[CheckResult]) -> list[str]:
    """Every failed check's messages as ``check: message`` lines; empty when all pass."""
    return [f"{r.name}: {m}" for r in results if r.status == "fail" for m in r.messages]


def check_model(
    model: ModelDescription, recipes: Mapping[str, str], found: Plugins | None = None
) -> list[CheckResult]:
    """The description's plugins are registered, every recipe parses and compiles, every note is
    for an output with a recipe, and some recipe uses each derived input."""
    found = found or Plugins.installed()
    reader_problems = [
        problem
        for name in model.readers
        for problem in _registered("reader", name, found.readers, Reader)
    ]
    grid_problems = [
        f"grid {g.name}: {problem}"
        for g in sorted(model.grids.values(), key=lambda g: g.name)
        for problem in _registered("grid provider", g.provider, found.grids, GridProvider)
    ]
    recipe_problems = []
    used: set[str] = set()
    for branded in sorted(recipes):
        try:
            need = needs(recipes, model, found, branded)
            used |= {name for part in need.parts for name in part.derived}
            compile_spec(found, need)
        except MipwrightError as err:
            recipe_problems.append(_line(branded, err))
    return [
        CheckResult.from_problems("reader_registered", reader_problems),
        CheckResult.from_problems("grid_providers_registered", grid_problems),
        CheckResult.from_problems("recipes", recipe_problems),
        CheckResult.from_problems(
            "notes", [f"{n}: no recipe for it" for n in sorted(model.notes) if n not in recipes]
        ),
        CheckResult.from_problems(
            "derived", [f"{n}: no recipe uses it" for n in sorted(model.derived.keys() - used)]
        ),
    ]


def _registered(what: str, name: str, plugins: Mapping[str, Any], kind: type) -> list[str]:
    """What is wrong with the plugin a description names: it isn't there, or is something else."""
    plugin = plugins.get(name)
    if plugin is None:
        known = ", ".join(sorted(plugins)) or "none"
        return [f"no {what} {name!r} registered (registered: {known})"]
    if not isinstance(plugin, kind) or getattr(plugin, "name", None) != name:
        return [
            f"{what.split()[-1]} {name!r} is a {type(plugin).__name__} named "
            f"{getattr(plugin, 'name', None)!r}; a {kind.__name__} named {name!r} is expected"
        ]
    return []


_SIGN_IN_NAME = re.compile(
    r"(^|_)(into|out_of|upward|downward|eastward|northward|x|y|from_direction|flux|transport"
    r"|tendency|productivity|streamfunction|(?<!optical_)thickness|depth_below_geoid)(_|$)"
    r"|^depth(_|$)|^(root|water_table)_depth$"
)
"""Standard names that say which way is positive: a direction, a flux named for what it brings
(precipitation), a change, or a thickness or depth, which a model may count as a negative height."""


def _fixes_sign(standard_name: str | None) -> bool:
    """Whether a CF standard name says which way is positive. A square has no sign.

    >>> [_fixes_sign(n) for n in ("water_flux_into_sea_water", "ocean_mixed_layer_thickness")]
    [True, True]
    >>> [_fixes_sign(n) for n in ("square_of_ocean_mixed_layer_thickness", "air_temperature")]
    [False, False]
    """
    name = standard_name or ""
    return bool(_SIGN_IN_NAME.search(name)) and not name.startswith("square_of_")


def sign_review(
    model: ModelDescription, recipes: Mapping[str, str], found: Plugins | None = None
) -> list[str]:
    """Each output whose sign CMIP fixes, with its recipe. Where the table does it:
    ``branded: positive up: -thb_t``. Where only the standard name does:
    ``branded: water_flux_into_sea_water: -fw``. Recipes that don't compile are left out
    (``check_model`` reports them)."""
    found = found or Plugins.installed()
    lines = []
    for branded in sorted(recipes):
        try:
            spec = compile_spec(found, needs(recipes, model, found, branded))
        except MipwrightError:
            continue
        if spec.positive:
            lines.append(f"{branded}: positive {spec.positive}: {recipes[branded]}")
        elif _fixes_sign(spec.standard_name):
            lines.append(f"{branded}: {spec.standard_name}: {recipes[branded]}")
    return lines


def definition_review(
    model: ModelDescription, recipes: Mapping[str, str], found: Plugins | None = None
) -> list[str]:
    """Every output's recipe beside CMIP's long name and description, one block of lines per
    variable, sorted. Outputs of a variable with the same words and the same recipe share an
    entry. The model description's note is there too, and the recipes of its derived inputs. One
    without a description stays in and says so; recipes that don't compile are left out
    (``check_model`` reports them)."""
    found = found or Plugins.installed()
    # variable -> (CMIP's words, the note, recipe, derived inputs) -> the outputs they hold for
    variables: dict[str, dict[tuple[str, str, str, tuple[str, ...]], list[str]]] = {}
    for branded in sorted(recipes):
        try:
            need = needs(recipes, model, found, branded)
            spec = compile_spec(found, need)
        except MipwrightError:
            continue
        made = {n: d.recipe.text for p in need.written for n, d in p.derived.items()}
        derived = tuple(f"{n}: {text}" for n, text in sorted(made.items()))
        parsed = mip.parse(branded)
        realm, name = parsed.group, parsed.variable
        output = branded.removeprefix(f"{realm}.{name}.")
        words = f"{spec.long_name or name}: {spec.comment or '(CMIP has no description)'}"
        words = " ".join(words.split())  # the same text is spaced differently here and there
        entries = variables.setdefault(f"{realm}.{name}", {})
        entries.setdefault((words, spec.note or "", recipes[branded], derived), []).append(output)
    return [
        "\n".join(
            [variable]
            + [
                line
                for (words, note, recipe, derived), outputs in entries.items()
                for line in (
                    *_wrapped("  ", ", ".join(outputs)),
                    *_wrapped("    CMIP    ", words),
                    *_wrapped("    note    ", note),
                    *_wrapped("    recipe  ", recipe),
                    *(line for text in derived for line in _wrapped("    made    ", text)),
                )
            ]
        )
        for variable, entries in variables.items()
    ]


def _wrapped(label: str, text: str) -> list[str]:
    """``text`` after its label, wrapped below itself.

    >>> _wrapped("  recipe  ", "NPPn + NPPd")
    ['  recipe  NPPn + NPPd']
    """
    return textwrap.wrap(
        text,
        88,
        initial_indent=label,
        subsequent_indent=" " * len(label),
        break_long_words=False,
        break_on_hyphens=False,
    )


def factor_review(
    model: ModelDescription,
    recipes: Mapping[str, str],
    directory: Path,
    year: int,
    found: Plugins | None = None,
) -> list[str]:
    """Each output with an input whose scale is assumed, read from ``year``'s files (attributes
    only): ``branded: so: '1' names no scale; read as a plain fraction: so``. Recipes that don't
    compile, and inputs that can't be read, are left out (``check_model`` and ``check_reader``
    report them)."""

    def note(name: str, variable: ModelVariable, da: xr.DataArray) -> str:
        return scale_assumption(name, str(da.attrs.get("units", "")), da.attrs.get("units_source"))

    return _review(model, recipes, directory, year, found, note)


def time_review(
    model: ModelDescription,
    recipes: Mapping[str, str],
    directory: Path,
    year: int,
    found: Plugins | None = None,
) -> list[str]:
    """Each output with an input whose time method is assumed (neither its file nor the model
    description says how it was sampled), read from ``year``'s files (attributes only):
    ``branded: t_2m: neither the file nor ...; read as 'mean': t_2m``. Left out as in
    ``factor_review``; a method file and description disagree on is ``check_reader``'s."""

    def note(name: str, variable: ModelVariable, da: xr.DataArray) -> str:
        if canonical.TIME not in da.dims:
            return ""
        try:
            method = timemethod.resolve(name, da.attrs.get(timemethod.ATTR), variable.time_method)
        except MipwrightError:
            return ""
        return timemethod.assumption(name, method)

    return _review(model, recipes, directory, year, found, note)


def _readers(model: ModelDescription, found: Plugins) -> dict[str | None, Reader]:
    """The model's readers by name; ``check_model`` reports a missing one as a result."""
    absent = [name for name in model.readers if name not in found.readers]
    if absent:
        known = ", ".join(sorted(found.readers)) or "none"
        raise MipwrightError(
            "plugin",
            f"no reader {', '.join(map(repr, absent))} registered (registered: {known})",
        )
    return {name: found.readers[name] for name in model.readers}


def _review(
    model: ModelDescription,
    recipes: Mapping[str, str],
    directory: Path,
    year: int,
    found: Plugins | None,
    note: Callable[[str, ModelVariable, xr.DataArray], str],
) -> list[str]:
    """``branded: note: recipe`` for each output and input ``note`` has something to say about, also
    an input of a derived input or of a term of the levels (``Needs.written``). Each input is read
    once from ``year``'s files."""
    found = found or Plugins.installed()
    # One input may be read from different streams by different outputs (ADR 0020).
    inputs: dict[str, list[tuple[str, str | None]]] = {}
    read: dict[tuple[str, str | None], ModelVariable] = {}
    for branded in sorted(recipes):
        try:
            need = needs(recipes, model, found, branded)
        except MipwrightError:
            continue
        used = {(v.name, v.stream): v for p in need.written for v in p.variables}
        inputs[branded] = sorted(used, key=lambda key: (key[0], key[1] or ""))
        read |= used
    readers = _readers(model, found)
    notes: dict[tuple[str, str | None], str] = {}
    for key, variable in sorted(read.items(), key=lambda kv: (kv[0][0], kv[0][1] or "")):
        name = variable.name
        grid = model.grids[variable.grid]
        reader = readers[variable.reader]
        try:
            files = file_finder(reader)(variable, directory, year)
            geometry = found.grids[grid.provider].geometry(grid, None)
            da = reader.read(files, [variable], geometry)[name]
        except Exception:  # whatever a reader's mistake raises, check_reader reports it
            continue
        if said := note(name, variable, da):
            notes[key] = said
    return [
        f"{branded}: {notes[key]}: {recipes[branded]}"
        for branded, keys in inputs.items()
        for key in keys
        if key in notes
    ]


def check_reader(
    model: ModelDescription,
    directory: Path,
    years: Sequence[int],
    variables: Sequence[str] | None = None,
    found: Plugins | None = None,
) -> list[CheckResult]:
    """What the model's readers find and return for each variable (default: all) and year, one
    variable at a time, in each stream it is in (``ModelDescription.readable``: ``NPPn@fesom_day``
    names one of several). One result per check in ``READER_CHECKS``; a check that found nothing
    but didn't run on everything (a read failed, the data can't be checked) is ``na``."""
    found = found or Plugins.installed()
    readers = _readers(model, found)
    problems: dict[str, list[str]] = {name: [] for name in READER_CHECKS}
    skipped: dict[str, list[str]] = {name: [] for name in READER_CHECKS}
    ran = False
    readable = model.readable()
    unknown = sorted(set(variables or ()) - set(readable))
    if unknown:
        raise MipwrightError(
            "model",
            f"not variables of {model.name!r}: {', '.join(unknown)}",
            tuple(sorted(readable)),
        )
    for name in sorted(variables if variables is not None else readable):
        variable = readable[name]
        grid = model.grids[variable.grid]
        reader = readers[variable.reader]
        find = file_finder(reader)
        for year in sorted(years):
            where = f"{name} {year}"
            try:
                files = find(variable, directory, year)
            except Exception as err:  # a mistake in the reader is what this looks for
                problems["files_found"].append(_line(where, reported(err)))
                continue
            missing = [str(f) for f in files if not f.is_file()]
            if missing or not files:
                problems["files_found"].append(f"{where}: missing {', '.join(missing) or 'all'}")
                continue
            try:
                geometry = found.grids[grid.provider].geometry(grid, None)
                data = reader.read(files, [variable], geometry)
            except Exception as err:
                problems["read"].append(_line(where, reported(err)))
                continue
            ran = True
            try:
                layout = None if variable.one_number_for else grid.layout
                checked, not_run = _checks(data, variable, model.calendar, layout, year)
            except Exception as err:  # data so far from canonical that a check can't read it
                checked = {"canonical": [_line("the checks stopped", reported(err))]}
                not_run = dict.fromkeys(READER_CHECKS[3:], "the checks stopped, see canonical")
            for check, found_problems in checked.items():
                problems[check] += [f"{where}: {p}" for p in found_problems]
            for check, why in not_run.items():
                skipped[check].append(f"{where}: {why}")
    after_read = READER_CHECKS[2:]
    if not ran:
        skipped |= {check: ["no variable was read"] for check in after_read}
    return [
        CheckResult.not_applicable(check, "; ".join(skipped[check]))
        if skipped[check] and not problems[check]
        else CheckResult.from_problems(check, problems[check])
        for check in READER_CHECKS
    ]


def _checks(
    data: xr.Dataset, variable: ModelVariable, calendar: str, layout: str | None, year: int
) -> tuple[dict[str, list[str]], dict[str, str]]:
    """The problems each check found, and why a check didn't run."""
    not_run = {}
    out = {
        "canonical": canonical.problems(data),
        "lazy": [],
        "units": [],
        "model_facts": [],
        "time_order": [],
        "time_bounds": [],
        "year_covered": [],
        "coordinates": _coordinates(data),
    }
    if canonical.LAT in data.dims and canonical.LON not in data.dims:
        out["canonical"].append(
            f"dimension {canonical.LAT} without {canonical.LON}; only a recipe can make values for "
            "latitudes"
        )
    elif (have := canonical.layout(data)) != layout:
        out["canonical"].append(
            f"layout {have}, but one_number_for says {variable.one_number_for}"
            if not layout
            else f"layout {have}, the grid's is {layout}"
            if have
            else f"no horizontal dimension, the grid's layout is {layout}"
        )
    for name in canonical.data_variables(data):
        da = data[name]
        if da.chunks is None:
            out["lazy"].append(f"{name} is loaded into memory; open the files lazily (dask)")
        units = da.attrs.get("units")
        if units:
            try:
                parse(str(units), layer="model", what=name)
            except MipwrightError as err:
                out["units"].append(_line(name, err))
        source = da.attrs.get("units_source")
        if source not in (None, "file") and not da.attrs.get("units_note"):
            out["units"].append(f"{name}: units from the {source} without a units_note saying why")
    if variable.name not in data:
        out["model_facts"].append(f"{variable.name} is not in the dataset read")
    else:
        attrs = data[variable.name].attrs
        summed = attrs.get(canonical.ACCUMULATED)
        if variable.accumulated is not None and summed != variable.accumulated:
            out["model_facts"].append(
                f"{variable.name}: the description says accumulated {variable.accumulated!r}, "
                f"the data has {summed!r}"
            )
        if problem := variable.categories_problem(data):
            out["model_facts"].append(problem)
        said = attrs.get(timemethod.ATTR)
        if said is not None and variable.time_method is not None and said != variable.time_method:
            out["model_facts"].append(
                f"{variable.name}: the description says time_method {variable.time_method!r}, "
                f"the file {said!r}"
            )
    if problem := canonical.calendar_problem(data, calendar):
        out["model_facts"].append(problem)
    pairs = (canonical.TIME, canonical.BOUND)
    if canonical.TIME_BOUNDS in data and data[canonical.TIME_BOUNDS].dims != pairs:
        out["time_bounds"].append(
            f"dimensions {data[canonical.TIME_BOUNDS].dims}, expected {pairs}"
        )
        not_run["year_covered"] = "needs time bounds with the right dimensions"
        if canonical.TIME in data.coords:
            out["time_order"] = _order(data)
        else:
            not_run["time_order"] = "no time coordinate"
    elif canonical.TIME in data.dims:
        out["time_order"] = _order(data)
        out["time_bounds"], out["year_covered"] = _time(
            data, year, variable.frequency or "mon", calendar
        )
        point = variable.time_method == "point" or (
            variable.name in data and data[variable.name].attrs.get(timemethod.ATTR) == "point"
        )
        bounded = canonical.TIME_BOUNDS in data
        if point and bounded:
            out["time_bounds"].append("instantaneous (time_method point) but has time bounds")
        elif not point and not bounded:
            out["time_bounds"].append(
                "sampled over intervals but has no time bounds; the reader must give them (or "
                "the description say time_method point)"
            )
    return out, not_run


def _order(data: xr.Dataset) -> list[str]:
    stamps = [clock(t) for t in np.atleast_1d(data[canonical.TIME].values)]
    if all(a < b for a, b in pairwise(stamps)):
        return []
    return ["time stamps don't strictly increase (repeated or unsorted files?)"]


def _time(
    data: xr.Dataset, year: int, frequency: str, calendar: str
) -> tuple[list[str], list[str]]:
    times = data[canonical.TIME].values
    stamps = [clock(t) for t in times]
    if not stamps:
        return [], ["no time steps"]
    first, after = (year, 1, 1, 0, 0, 0), (year + 1, 1, 1, 0, 0, 0)
    if canonical.TIME_BOUNDS not in data:
        return [], _covered_by_stamps(times, stamps, first, after, frequency, calendar)
    bounds = [(clock(lo), clock(hi)) for lo, hi in data[canonical.TIME_BOUNDS].values]
    inside = [
        f"step {i} ({_show(t)}) is outside its bounds {_show(lo)} to {_show(hi)}"
        for i, (t, (lo, hi)) in enumerate(zip(stamps, bounds, strict=True))
        if not lo <= t <= hi or not lo < hi
    ]
    gaps = [
        f"gap or overlap between step {i} (ends {_show(a[1])}) and {i + 1} (starts {_show(b[0])})"
        for i, (a, b) in enumerate(pairwise(bounds))
        if a[1] != b[0]
    ]
    covered = []
    if bounds[0][0] > first:
        covered.append(f"starts {_show(bounds[0][0])}, after {_show(first)}")
    if bounds[-1][1] < after:
        covered.append(f"ends {_show(bounds[-1][1])}, before {_show(after)}")
    return inside[:5] + gaps[:5], covered


def _covered_by_stamps(
    times: np.ndarray, stamps: list[Clock], first: Clock, after: Clock, frequency: str, cal: str
) -> list[str]:
    """Without bounds, a model may stamp at either end of a step: no two stamps, and no stamp and
    the year's start or end, are more than one step apart."""
    inside = sorted(
        (days_from(first, t), s) for t, s in zip(times, stamps, strict=True) if first <= s <= after
    )
    if not inside:
        return [f"no stamp from {_show(first)} to {_show(after)}"]
    step = longest_step([frequency], cal) + 1e-6
    found = []
    if inside[0][0] > step:
        found.append(f"starts {_show(inside[0][1])}, more than one step after {_show(first)}")
    found += [
        f"no stamp between {_show(a)} and {_show(b)}, more than one step apart"
        for (at, a), (bt, b) in pairwise(inside)
        if bt - at > step
    ][:5]
    last = next(t for t, s in zip(times, stamps, strict=True) if s == inside[-1][1])
    if -days_from(after, last) > step:
        found.append(f"ends {_show(inside[-1][1])}, more than one step before {_show(after)}")
    return found


def _coordinates(data: xr.Dataset) -> list[str]:
    found = []
    for names, low, high in (
        ((canonical.LAT, canonical.VERTICES[0]), -90.0, 90.0),
        ((canonical.LON, canonical.VERTICES[1]), -360.0, 360.0),
    ):
        for name in names:
            if name not in data.variables:
                continue
            values = np.asarray(data[name].values, dtype="float64")
            if not values.size:
                continue
            lo, hi = float(np.nanmin(values)), float(np.nanmax(values))
            if not (lo >= low and hi <= high):
                found.append(f"{name} spans {lo:g} to {hi:g}, outside [{low:g}, {high:g}]")
    return found


def _show(t: tuple[int, ...]) -> str:
    return f"{t[0]:04d}-{t[1]:02d}-{t[2]:02d}" + (f"T{t[3]:02d}:{t[4]:02d}" if any(t[3:]) else "")


def _line(where: str, err: MipwrightError) -> str:
    return "; ".join([f"{where}: [{err.layer}] {err.message}", *err.problems])
