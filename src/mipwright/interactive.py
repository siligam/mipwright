"""Work on one output step by step, on datasets that are open in memory (ADR 0051). Experimental.

Two halves, split by what they know:

- ``Workbench`` knows the model. ``read`` brings its files to the canonical form, ``make`` evaluates
  a recipe. Both are the stages of ``run``, with all their checks.
- ``ds.mip`` knows only CMIP. ``check`` says how far any dataset is from an output, and ``view``
  shows a canonical one as CMIP wants it. It is there once this module is imported.

You can stop after any step, look at the values, or do something of your own in between. Nothing
here writes a file: a file has a record of how it was made, and only ``run`` knows that.
"""

import warnings
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

import xarray as xr

from mipwright import canonical, mip
from mipwright.errors import MipwrightError
from mipwright.finish import check, finish
from mipwright.recipe.evaluate import evaluate
from mipwright.spec import VariableSpec
from mipwright.stages import (
    Needs,
    Plugins,
    check_time,
    check_units,
    compile_spec,
    model_with_grids,
    needs,
    read_inputs,
    region_cells,
    spec_on,
)

Form = Literal["native", "canonical", "cmip"]
NOT_CHECKED = "the values, years or levels missing at an end, global attributes"
_READ = "Workbench.read brings a model's files to the canonical form"
_MAKE = "Workbench.make makes one variable of them, by a recipe"
_VIEW = "ds.mip.view shows it as CMIP wants it"
_RUN = "for a file with a record, mipwright run"


@dataclass(frozen=True)
class Report:
    """How far a dataset is from an output, and what is missing.

    ``form``: ``native`` (as a model writes it), ``canonical`` (ready for recipes and ``view``) or
    ``cmip`` (it has the output's variable, under CMIP's name).

    >>> print(Report("atmos.tas.tavg-h2m-hxy-u.mon.glb", "cmip", ("units is 'degC'",)))
    atmos.tas.tavg-h2m-hxy-u.mon.glb: cmip form, 1 problem
      units is 'degC'
      not checked: the values, years or levels missing at an end, global attributes
    """

    branded: str
    form: Form
    problems: tuple[str, ...] = ()
    next: str | None = None

    @property
    def ok(self) -> bool:
        """Whether it looks the way CMIP asks for. That doesn't make the values right."""
        return self.form == "cmip" and not self.problems

    def __str__(self) -> str:
        n = len(self.problems)
        found = f"{n} problem{'s' * (n != 1)}" if n else "no problems"
        lines = [f"{self.branded}: {self.form} form, {found}", *(f"  {p}" for p in self.problems)]
        if self.next:
            lines.append(f"  next: {self.next}")
        return "\n".join([*lines, f"  not checked: {NOT_CHECKED}"])

    __repr__ = __str__  # so that a notebook shows it


@xr.register_dataset_accessor("mip")
class Mip:
    """``ds.mip``: a dataset next to what CMIP asks for. It remembers nothing, because xarray makes
    a new one for each new dataset."""

    def __init__(self, ds: xr.Dataset) -> None:
        self._ds = ds

    def check(self, branded: str) -> Report:
        """How far the dataset is from ``branded``. Reads no values and changes nothing."""
        ds, found = self._ds, Plugins.installed()
        if undecided := _levels(found, branded, ds)[1]:
            return _without_spec(ds, branded, undecided)
        specs = [_spec(found, branded, layout, ds) for layout in sorted(canonical.LAYOUT_DIMS)]
        named = specs[0].out_name in ds
        # the layout isn't known here: the one that fits best
        failed = min((_failed(ds, spec, found) for spec in specs), key=len) if named else ()
        if named and not failed:
            return Report(branded, "cmip", next=_RUN)
        problems = canonical.problems(ds)
        if problems:  # in neither form: the one it is closer to
            if named and len(failed) <= len(problems):
                return Report(branded, "cmip", failed)
            if {str(d) for d in ds.dims} <= canonical.DIMS:
                return Report(branded, "canonical", tuple(problems))
            return Report(branded, "native", tuple(problems), _READ)
        if len(canonical.data_variables(ds)) > 1:
            names = ", ".join(canonical.data_variables(ds))
            return Report(branded, "canonical", (f"several variables: {names}",), _MAKE)
        try:
            self.view(branded)
        except MipwrightError as err:
            said = err.problems or (err.message.removeprefix(f"{branded}: "),)
            return Report(branded, "canonical", said)
        return Report(branded, "canonical", next=_VIEW)

    def view(self, branded: str) -> xr.Dataset:
        """The dataset as CMIP asks for ``branded``: names, units, axes and attributes, lazily.

        It has to be canonical, with one variable. Anything else is refused: a model's own output
        under a new name would look right, whatever its values mean."""
        if problems := canonical.problems(self._ds):
            raise MipwrightError(
                "canonical", f"{branded}: not in the canonical form; {_READ}", tuple(problems)
            )
        found = Plugins.installed()
        layout = canonical.layout(self._ds) or min(canonical.LAYOUT_DIMS)  # none: no plane either
        lazy = self._ds.assign({n: self._ds[n].chunk() for n in canonical.data_variables(self._ds)})
        return finish(lazy, _spec(found, branded, layout, self._ds), found.kinds).dataset


class Workbench:
    """A model and its recipes, to take an output through the stages by hand.

    ``grids``: where the files of a grid are, as ``input.grids`` in a run file. ``recipes`` can be
    changed at any time: ``bench.recipes[branded] = "..."``.
    """

    def __init__(
        self,
        model: str,
        recipes: Mapping[str, str],
        grids: Mapping[str, str | Path] | None = None,
    ) -> None:
        self._found = Plugins.installed()
        paths = {name: Path(path) for name, path in (grids or {}).items()}
        self.model = model_with_grids(
            model, paths, self._found, (f"{model}: problems in the grids", "grids")
        )
        self.recipes = dict(recipes)

    def read(self, branded: str, files: Iterable[str | Path] = ()) -> xr.Dataset:
        """What the recipe of ``branded`` needs, from ``files``, in the canonical form and lazily.
        An output made from the grid alone needs no files."""
        need = self._needs(branded)
        if need.terms:
            raise MipwrightError(
                "recipe",
                f"{branded}: its levels need {', '.join(need.terms)} as well, which has time steps "
                "of its own; Workbench can't do that yet, mipwright run can",
            )
        _refuse_parts(need)
        paths = [Path(f) for f in files]
        if need.variables and not paths:
            raise MipwrightError("model", f"{branded}: no files given")
        if absent := tuple(str(p) for p in paths if not p.is_file()):
            raise MipwrightError("model", f"{branded}: {len(absent)} input file(s) missing", absent)
        return read_inputs(self.model, self._found, need, {v.name: paths for v in need.variables})

    def make(self, branded: str, data: xr.Dataset) -> xr.Dataset:
        """The recipe's result on ``data``, one variable, still canonical and lazy. Before that, the
        time and units stages; what ``run`` would warn about is a Python warning."""
        need = self._needs(branded)
        _refuse_parts(need)
        absent = sorted(set(need.recipe.inputs) - {str(n) for n in data.variables})
        if absent:
            raise MipwrightError(
                "recipe", f"{branded}: the data has no {', '.join(absent)}; read it again"
            )
        spec = compile_spec(self._found, need)
        timing = check_time(self._found, need, data, spec)
        for said in timing.warnings:
            warnings.warn(f"{branded}: {said}", stacklevel=2)
        check_units(self._found, need, data, spec)
        operations = self._found.operations
        return evaluate(
            need.recipe,
            data,
            operations,
            spec.out_name,
            spec.frequency,
            timing.periods,
            region_cells(self._found, need, data, spec.region),
        )

    def _needs(self, branded: str) -> Needs:
        if branded not in self.recipes:
            raise MipwrightError("recipe", f"no recipe for {branded}")
        return needs(self.recipes, self.model, self._found, branded)


def _refuse_parts(need: Needs) -> None:
    """Refuse an output whose inputs have a mask: nothing here applies it, so what the model wrote
    outside it would pass as data. And one with a derived input, which has files of its own."""
    if need.averages:
        raise MipwrightError(
            "recipe",
            f"{need.branded}: its inputs have different time steps ({', '.join(need.averages)}); "
            "Workbench can't do that yet, mipwright run can",
        )
    if need.derived:
        raise MipwrightError(
            "recipe",
            f"{need.branded}: {', '.join(need.derived)} is made by a recipe of its own, from files "
            "of its own; Workbench can't do that yet, mipwright run can",
        )
    if need.masks:
        raise MipwrightError(
            "recipe",
            f"{need.branded}: its inputs have a mask ({', '.join(need.masks)}), which is made from "
            "files of its own; Workbench can't do that yet, mipwright run can",
        )


def _failed(ds: xr.Dataset, spec: VariableSpec, found: Plugins) -> tuple[str, ...]:
    results = check(ds, spec, found.kinds)
    return tuple(f"{r.name}: {m}" for r in results if r.status == "fail" for m in r.messages)


def _has_formula(ds: xr.Dataset, entry: Mapping[str, Any]) -> bool:
    """Whether the levels of ``ds``, canonical or finished, are those of the table's ``entry``."""
    if given := canonical.level_terms(ds):
        factors = str(entry.get("z_factors", "")).split()
        pairs = zip(factors[::2], factors[1::2], strict=True)
        return set(given) == {k.removesuffix(":") for k, v in pairs if v != entry["out_name"]}
    level = ds.variables.get(entry["out_name"])
    return level is not None and level.attrs.get("formula") == entry.get("formula")


def _levels(
    found: Plugins, branded: str, ds: xr.Dataset
) -> tuple[dict[str, str], dict[str, list[str]]]:
    """Which axis each generic level (``olevel``) of the output is. A model's grid would say it.
    Here it is the only one that a kind can write, and the kind refuses levels of another sort. Of
    several, it is the one whose formula ``ds`` has. Second, those that stay open, with the axes
    they can be."""
    profile = mip.active()
    asked = profile.entry(mip.parse(branded))
    tables = profile.tables
    levels, undecided = {}, {}
    for generic in asked.get("dimensions", ()):
        able = [
            name
            for name in tables.generic_level(generic)
            if any(kind.claims(name, tables.axis_entry(name)) for kind in found.kinds.values())
        ]
        fit = able
        if len(able) > 1:  # levels with a formula say which one: the terms, or the formula itself
            fit = [name for name in able if _has_formula(ds, tables.axis_entry(name))]
        if len(fit) == 1:
            levels[generic] = fit[0]
        elif able:
            undecided[generic] = able
    return levels, undecided


def _without_spec(ds: xr.Dataset, branded: str, undecided: Mapping[str, list[str]]) -> Report:
    """The report when the levels don't say which axis they are: then what CMIP asks for isn't
    known, and only the canonical form can be looked at."""
    terms = ", ".join(sorted(canonical.level_terms(ds)))
    has = f"the terms {terms}" if terms else "no formula that the table has"
    left = tuple(
        f"axis {generic!r}: can't tell which of {', '.join(able)} it is; the levels have {has}"
        for generic, able in undecided.items()
    )
    profile = mip.active()
    named = profile.entry(mip.parse(branded))["out_name"] in ds
    axes = {
        profile.tables.axis_entry(name)["out_name"] for able in undecided.values() for name in able
    }
    if named and axes & {str(d) for d in ds.dims}:
        return Report(branded, "cmip", left)
    problems = (*canonical.problems(ds), *left)
    if {str(d) for d in ds.dims} <= canonical.DIMS:
        return Report(branded, "canonical", problems)
    return Report(branded, "native", problems, _READ)


def _spec(found: Plugins, branded: str, layout: str, ds: xr.Dataset) -> VariableSpec:
    """What CMIP asks for, without a model. A generic level that stays open (``_levels``) is an
    error, and the spec says so."""
    return spec_on(found, branded, layout, _levels(found, branded, ds)[0])
