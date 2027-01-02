"""The stages of one output, from its recipe to the finished dataset; nothing is written here.

``run`` and ``diagnose`` call the same stages in the same order (ADR 0012): recipe parsed against
the model's variables (``needs``), spec compiled with the horizontal kind of the grid's layout
(``compile_spec``), files found (``find_files``), read by their stream's reader (``read_inputs``),
checked to cover the run's years and cut to them (``check_years``), time steps and time methods
checked (``check_time``), units checked against the spec before computing (``check_units``), recipe
evaluated and finished (``finish_output``). Each raises one ``MipwrightError`` with every problem
it found.
"""

import ast
from collections import Counter
from collections.abc import Generator, Iterable, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from math import prod
from pathlib import Path
from typing import Any

import numpy as np
import xarray as xr

from mipwright import canonical, mip, plugins, region, timemethod
from mipwright.canonical import Clock, clock, days_from
from mipwright.errors import MipwrightError
from mipwright.finish import Finished, finish
from mipwright.kinds import AxisKind, as_seconds
from mipwright.kinds.time import STEP_DAYS, step_days, unfit_steps
from mipwright.mip import GridIdentity
from mipwright.model import (
    IN_FILE,
    Geometry,
    Grid,
    GridFiles,
    GridProvider,
    ModelDescription,
    ModelVariable,
    Note,
    Reader,
    file_finder,
)
from mipwright.recipe import (
    Operation,
    Recipe,
    apart,
    non_linear_uses,
    outside_region_sums,
    parse,
)
from mipwright.recipe.evaluate import derive_units, evaluate, steps_follow, time_periods
from mipwright.recipe.operations import (
    DEPTH_MEAN,
    WEIGHTED_DEPTH_MEAN,
    can_apply_factor,
    depths_taken,
    pressures_taken,
)
from mipwright.recipe.timemean import SNAPSHOTS, Periods
from mipwright.runfile import RunFile
from mipwright.spec import AxisSpec, VariableSpec
from mipwright.units import (
    Conversion,
    Unit,
    conversion,
    fraction,
    scale_assumption,
    seconds,
    to_cf,
)
from mipwright.write import split, time_range


@dataclass(frozen=True)
class Plugins:
    """Everything a run looks up by name."""

    models: Mapping[str, object]
    readers: Mapping[str, Reader]
    grids: Mapping[str, GridProvider]
    kinds: Mapping[str, AxisKind]
    operations: Mapping[str, Operation]

    @classmethod
    def installed(cls) -> Plugins:
        """The plugins of every installed package; the problems of all groups are raised at once."""
        loaded: dict[str, dict[str, Any]] = {}
        errors: list[MipwrightError] = []
        for group in ("models", "readers", "grids", "kinds", "operations"):
            try:
                loaded[group] = plugins.load(f"mipwright.{group}")
            except MipwrightError as err:
                errors.append(err)
        if len(errors) == 1:
            raise errors[0]
        if errors:
            raise MipwrightError(
                "plugin",
                f"{len(errors)} plugin groups with problems",
                tuple(f"{e.message}: {p}" for e in errors for p in e.problems),
            )
        return cls(**loaded)


def model_description(found: object, name: str) -> ModelDescription:
    """A registered model is a description or a function returning one."""
    model = found() if callable(found) else found
    if not isinstance(model, ModelDescription):
        raise MipwrightError(
            "plugin", f"model {name!r} is a {type(model).__name__}, not a ModelDescription"
        )
    return model


def chosen_model(runfile: RunFile, found: Plugins) -> ModelDescription:
    """The model the run file names, with the grid paths it gives."""
    said = (f"{runfile.path}: problems in the run file", "input.grids")
    return model_with_grids(runfile.model, runfile.grid_paths, found, said)


def model_with_grids(
    name: str, grid_paths: Mapping[str, Path], found: Plugins, said: tuple[str, str]
) -> ModelDescription:
    """The registered model ``name``, its grids read from ``grid_paths``. ``said``: how an error
    about the paths starts, and what they are called where they were given."""
    if name not in found.models:
        raise MipwrightError(
            "plugin",
            f"no model {name!r}; registered: {', '.join(sorted(found.models)) or 'none'}",
        )
    model = model_description(found.models[name], name)
    from_files = sorted(
        n
        for n, g in model.grids.items()
        if getattr(found.grids.get(g.provider), "takes_path", True) and g.provider != IN_FILE.name
    )
    known = ", ".join(from_files) or "none"
    problems = tuple(
        f"{said[1]}.{grid}: {model.name} has no grid of that name built from files of its own "
        f"(such grids: {known})"
        for grid in grid_paths
        if grid not in from_files
    )
    if problems:
        raise MipwrightError("edge", said[0], problems)
    given = {n: replace(model.grids[n], path=str(p)) for n, p in grid_paths.items()}
    return replace(model, grids={**model.grids, **given})


@dataclass(frozen=True)
class Needs:
    """What one output needs from the model: its recipe, the model variables and grid fields it
    reads, and the one grid they are on. ``streams`` says, for each variable, which stream it is
    read from and why (ADR 0020). ``terms``: what each field in the formula of its levels needs, by
    the term's name (ADR 0056). ``masks``: what each mask of its inputs is made from needs, by the
    mask's name (ADR 0060); with ``averages``, each of them has its own. ``step_before``: the recipe
    takes each time step together with the one before it (``time_change``), so one from before the
    run is read as well (ADR 0072).
    ``derived``: what each input that is made by a recipe of its own needs, by the input's name
    (ADR 0089). ``note``: what the model description adds to CMIP's text (ADR 0077). ``averages``:
    for inputs with different time steps, what each of the recipe's operations over time needs, by
    its text, and ``rest`` the recipe that goes on with their results (ADR 0097). ``moved_to``: the
    grid that the recipe moves the values to (``regrid_mean``, ADR 0098)."""

    branded: str
    recipe: Recipe
    variables: tuple[ModelVariable, ...]
    fields: tuple[str, ...]
    grid: Grid
    streams: Mapping[str, str] = field(default_factory=dict)
    terms: Mapping[str, Needs] = field(default_factory=dict)
    masks: Mapping[str, Needs] = field(default_factory=dict)
    step_before: bool = False
    note: Note | None = None
    derived: Mapping[str, Needs] = field(default_factory=dict)
    averages: Mapping[str, Needs] = field(default_factory=dict)
    rest: Recipe | None = None
    moved_to: Grid | None = None

    @property
    def file_grid(self) -> Grid:
        """The grid that the output is written on: that of its inputs, or the one they are moved
        to."""
        return self.moved_to or self.grid

    @property
    def taken(self) -> tuple[Needs, ...]:
        """What is read at once, on one time axis: all of it, or what each average needs."""
        return tuple(self.averages.values()) or (self,)

    @property
    def with_derived(self) -> tuple[Needs, ...]:
        """These needs, then those of its derived inputs, each followed by its own."""
        return (self, *(n for d in self.derived.values() for n in d.with_derived))

    @property
    def written(self) -> tuple[Needs, ...]:
        """What the values in the file are made from: the output's own needs, then those of its
        levels' terms, each with its derived inputs."""
        return tuple(n for p in (self, *self.terms.values()) for n in p.with_derived)

    @property
    def parts(self) -> tuple[Needs, ...]:
        """All that is read: ``written``, the averages, then what the masks are made from, and their
        masks. A name is the same variable in the same stream in all of them."""
        read = (*self.written, *self.averages.values())
        return (*read, *(m for p in read for m in p.made_from))

    @property
    def made_from(self) -> tuple[Needs, ...]:
        """What the masks are made from, each followed by what its own mask is made from."""
        return tuple(n for m in self.masks.values() for n in (m, *m.made_from))

    @property
    def readers(self) -> tuple[str, ...]:
        """The reader of its variables' files, by name: one, or none for an output made from the
        grid alone (``needs`` refuses several, ADR 0053)."""
        return tuple(sorted({v.reader for v in self.variables if v.reader is not None}))


# The stages of one output, in order. ``run`` stops an output at the first stage that raises;
# each stage raises one MipwrightError with every problem it found.


def needs(
    recipes: Mapping[str, str], model: ModelDescription, found: Plugins, branded: str
) -> Needs:
    """Stage recipe: parse the output's recipe, choose the stream each variable is read from
    (by the output's frequency, the fourth part of its branded name; ADR 0020), find its grid, which
    has to be the one its name says if it says one (ADR 0063), and the plugins it needs. The same
    for the fields in the formula of its levels (ADR 0056)."""
    need = _own_needs(recipes, model, found, branded)
    _check_grid_name(recipes, model, found, need)
    need = _with_averages(need, model, found)
    return replace(need, terms=_term_needs(need, model, found), note=model.notes.get(branded))


def _with_averages(need: Needs, model: ModelDescription, found: Plugins) -> Needs:
    """``need``, with what each operation over time needs by itself, if its inputs have different
    time steps (ADR 0097). Unchanged for any other recipe, and for one with a single such
    operation: its inputs go together, which works if those of another frequency have no time axis.
    Only the files can tell (``_different_steps``)."""
    if not _goes_apart(need, found):
        return need
    rest, calls = apart(need.recipe, found.operations)
    averages = {
        text: _own_needs({need.branded: text}, model, found, need.branded, alone=False)
        for text in calls
    }
    return replace(need, averages=averages, rest=rest)


def _goes_apart(need: Needs, found: Plugins) -> bool:
    """Whether the recipe has several operations over time, and inputs with different steps."""
    if len(set(_frequencies(need).values())) < 2 or not _over_time(found, need):
        return False
    return len(apart(need.recipe, found.operations)[1]) > 1


def _different_steps(need: Needs, found: Plugins, err: MipwrightError) -> MipwrightError:
    """``err`` from reading the inputs, with what to write instead if they have different
    frequencies inside one operation over time."""
    said = {v.name: v.frequency for v in need.variables if v.frequency}
    if len(set(said.values())) < 2 or not _over_time(found, need):
        return err
    steps = ", ".join(f"{n} is {f}" for n, f in sorted(said.items()))
    return MipwrightError(
        err.layer,
        err.message,
        (
            *err.problems,
            f"{need.recipe.text}: {steps}; inputs with different time steps can't be in one "
            "operation: take each over time by itself, such as time_mean(a) - time_mean(b)",
        ),
    )


def _frequencies(need: Needs) -> dict[str, str]:
    """The frequency of each variable that is read, also for its derived inputs."""
    return {
        v.name: v.frequency for part in need.with_derived for v in part.variables if v.frequency
    }


def _check_grid_name(
    recipes: Mapping[str, str], model: ModelDescription, found: Plugins, need: Needs
) -> None:
    """The grid named behind the output's ``@`` is the one it is written on, and no other recipe
    writes the same output on a grid of the same label: the two files would have one name."""
    name, said = mip.split(need.branded)
    grid = need.file_grid
    if said is not None and said != grid.name:
        raise MipwrightError(
            "recipe",
            f"{need.branded}: {'moved to' if need.moved_to else 'its inputs are on'} grid "
            f"{grid.name!r}, but its name says {said!r}",
        )
    if not grid.label and not mip.active().output_label(name, ""):  # one number has its own
        raise MipwrightError(
            "recipe",
            f"{need.branded}: grid {grid.name!r} has no registered label, so nothing can be "
            f"written on it; move the values to {grid.moves_to!r}, with regrid_mean or one like it",
        )
    same = []
    for other in sorted(recipes):
        if other == need.branded or mip.split(other)[0] != name:
            continue
        try:
            on = _own_needs(recipes, model, found, other).file_grid
        except MipwrightError:  # its own needs say what is wrong with it
            continue
        label = mip.active().output_label
        if label(name, on.label) == label(name, grid.label):
            same.append(f"{other}: on grid {on.name}, label {on.label}")
    if same:
        raise MipwrightError(
            "recipe",
            f"{need.branded}: on grid {grid.name}, label {grid.label}, and another recipe would "
            "write the same file",
            tuple(same),
        )


def _frequency(branded: str) -> str | None:
    """The output's frequency; None for a name the spec stage will refuse."""
    try:
        return mip.parse(branded).frequency
    except MipwrightError:
        return None


def _own_needs(
    recipes: Mapping[str, str],
    model: ModelDescription,
    found: Plugins,
    branded: str,
    within: tuple[str, ...] = (),
    *,
    alone: bool = True,
) -> Needs:
    """What the output's own recipe needs, without the terms of its levels. ``within``: the
    derived inputs that this one is for, so that none is made from itself. ``alone``:
    False for a part of a recipe, whose region was checked with the whole one."""
    recipe = parse(recipes[branded], model.inputs(), found.operations, model.grid_fields())
    fields = tuple(n for n in recipe.inputs if model.field_grid(n))
    frequency = _frequency(branded)
    chosen: dict[str, tuple[str, str]] = {}
    unchosen: list[str] = []
    for n in recipe.inputs:
        if n not in fields and n not in model.derived:
            try:
                chosen[n] = model.choose_stream(n, frequency)
            except MipwrightError as err:
                unchosen.append(err.message)
    if unchosen:
        raise MipwrightError("recipe", f"{branded}: no stream for an input", tuple(unchosen))
    variables = tuple(model.resolve(n, frequency) for n in chosen)
    if alone:
        _check_region(branded, recipe, variables, found)
    derived = _derived_needs(branded, recipe, model, found, within)
    on = {v.grid for v in variables} | {g.name for f in fields if (g := model.field_grid(f))}
    if derived and not on:
        raise MipwrightError(
            "recipe",
            f"{branded}: made from derived inputs only ({', '.join(derived)}), so nothing says "
            "which grid it is on; write out the recipe of one of them",
        )
    if len(on) != 1:
        raise MipwrightError(
            "model", f"{branded}: inputs on {len(on)} grids ({', '.join(sorted(on))})"
        )
    grid = model.grids[on.pop()]
    need = Needs(
        branded,
        recipe,
        variables,
        fields,
        grid,
        {n: f"{s} ({why})" for n, (s, why) in chosen.items()},
        step_before=any(found.operations[op].step_before for op in recipe.operations),
        derived=derived,
        moved_to=_moved_to(branded, recipe, model, found, grid),
    )
    if not _goes_apart(need, found):  # else each average has its own
        need = replace(need, masks=_mask_needs(branded, model, found, variables, grid))
    if derived and need.step_before:
        raise MipwrightError(
            "recipe",
            f"{branded}: a recipe that takes the step before can't have a derived input "
            f"({', '.join(derived)}) yet",
        )
    _check_changing_masks(need, found)
    if len(need.readers) > 1:
        raise MipwrightError(
            "model",
            f"{branded}: its inputs need {len(need.readers)} readers; an output is read by one",
            tuple(f"{v.name}: stream {v.stream}, reader {v.reader}" for v in variables),
        )
    absent = [
        f"no reader {name!r} for model {model.name!r}"
        for name in need.readers
        if name not in found.readers
    ]
    if grid.provider not in found.grids:
        absent.append(f"no grid provider {grid.provider!r} for grid {grid.name!r}")
    if absent:
        raise MipwrightError("plugin", "; ".join(absent))
    return need


def _moved_to(
    branded: str, recipe: Recipe, model: ModelDescription, found: Plugins, grid: Grid
) -> Grid | None:
    """The grid that ``recipe`` moves the values of ``grid`` to, None if it doesn't (ADR 0098)."""
    movers = [op for op in recipe.operations if found.operations[op].moves_cells]
    if not movers:
        return None
    if grid.moves_to is None:
        raise MipwrightError(
            "model",
            f"{branded}: {movers[0]} moves the values to another grid, and grid {grid.name!r} "
            "names none (moves_to)",
        )
    to = model.grids[grid.moves_to]
    provider = found.grids.get(to.provider)
    if provider is not None and getattr(provider, "takes_path", True):  # its file is in no record
        raise MipwrightError(
            "plugin",
            f"{branded}: grid {to.name!r} can't be moved to: its provider {to.provider!r} may read "
            "its cells from a file, and has to know them without one (takes_path = False)",
        )
    return to


def _derived_needs(
    branded: str, recipe: Recipe, model: ModelDescription, found: Plugins, within: tuple[str, ...]
) -> dict[str, Needs]:
    """What the derived inputs of ``recipe`` need, each through the same stage as the output's own
    (ADR 0089). They keep the time steps of what they are made from."""
    made = {}
    for name in sorted(set(recipe.inputs) & model.derived.keys()):
        if name in within:
            circle = " -> ".join((*within[within.index(name) :], name))
            raise MipwrightError("model", f"derived input {name} is made from itself: {circle}")
        with _about(f"derived input {name}"):
            made[name] = part = _own_needs(
                {branded: model.derived[name]}, model, found, branded, within=(*within, name)
            )
            if any(found.operations[op].over_region for op in part.recipe.operations):
                raise MipwrightError(
                    "model",
                    f"{part.recipe.text}: a derived input is the same for every output, so it has "
                    "no region; add up the cells in the output's recipe",
                )
            if part.moved_to:
                raise MipwrightError(
                    "model",
                    f"{part.recipe.text}: a derived input stays on the cells it is made from; move "
                    "it to another grid in the output's recipe",
                )
            over_time = _over_time(found, part)
            if over_time or part.step_before:
                raise MipwrightError(
                    "model",
                    f"{part.recipe.text}: a derived input keeps its time steps; take the time "
                    "mean, the extreme or the change in the output's recipe",
                )
    return made


def _check_changing_masks(need: Needs, found: Plugins) -> None:
    """An input whose mask changes goes with an operation over a period only if it has a value
    outside the mask (``outside``, ADR 0075): a missing step would make the whole period missing.
    Or if its steps outside don't count, because their weight is 0 (``_outside_has_no_weight``).
    It doesn't go with one that takes the step before. What a derived input is made from counts
    too, also where it would have no weight: nothing says that its recipe keeps the mask."""
    changing = [v for v in need.variables if v.mask and need.grid.masks[v.mask].changes]
    no_weight = _outside_has_no_weight(need, found)
    missing = [v for v in changing if v.outside is None and v.name not in no_weight]
    within = [
        f"{v.name}: {v.mask}, in derived input {name}"
        for name, made in need.derived.items()
        for part in made.with_derived
        for v in part.variables
        if v.mask and part.grid.masks[v.mask].changes and v.outside is None
    ]
    for op in need.recipe.operations:
        before = found.operations[op].step_before
        if before and changing:
            bad, hint = changing, "not possible yet"
        elif found.operations[op].time_method == "point":
            continue  # picks single steps, so one outside is missing on its own
        elif found.operations[op].resamples_time and (missing or within):
            bad = missing
            hint = (
                "one step outside makes the whole period missing. If its value there is known, say "
                "so in the model description (outside); or read a stream at the output's frequency"
            )
            if found.operations[op].weighted and missing:
                hint = (
                    "a step outside may have a weight, which makes the whole period missing. The "
                    "weight has to be a variable with the same mask and the value 0 outside, said "
                    "in the model description (outside)"
                )
        else:
            continue
        names = ", ".join([f"{v.name}: {v.mask}" for v in bad] + within)
        raise MipwrightError(
            "recipe",
            f"{need.branded}: {op} with an input whose mask changes in time ({names}): {hint}",
        )


def _outside_has_no_weight(need: Needs, found: Plugins) -> set[str]:
    """The inputs that are missing outside a mask that changes, but only where they don't count:
    each time they are in the recipe, it is in the field of a ``weighted`` operation, whose weight
    is a variable with the same mask that is 0 outside (ADR 0076)."""
    recipe = need.recipe
    variables = {v.name: v for v in need.variables}

    def used(node: ast.AST) -> Counter[str]:
        ids = (n.id for n in ast.walk(node) if isinstance(n, ast.Name))
        return Counter(name for i in ids if (name := recipe.names.get(i, i)) in variables)

    without: Counter[str] = Counter()
    weighted = {op for op in recipe.operations if found.operations[op].weighted}
    for node in ast.walk(recipe.tree):
        match node:
            case ast.Call(func=ast.Name(id=op), args=[first, ast.Name(id=key)]) if op in weighted:
                weight = variables.get(recipe.names.get(key, key))
                if weight and weight.mask and weight.outside and weight.outside.value == 0:
                    same = {
                        n: c for n, c in used(first).items() if variables[n].mask == weight.mask
                    }
                    without += Counter(same)
    everywhere = used(recipe.tree)
    return {name for name, count in without.items() if count == everywhere[name]}


def _mask_needs(
    branded: str,
    model: ModelDescription,
    found: Plugins,
    variables: Sequence[ModelVariable],
    grid: Grid,
) -> dict[str, Needs]:
    """What the masks of the inputs are made from: a variable each, read through the same stage as
    the output's own (ADR 0060). That of a mask that changes may have a mask itself, which doesn't,
    so this ends (ADR 0073). It is read at the frequency of its inputs, whose time steps it needs:
    the day's snow for a monthly mean of days (ADR 0076). If its plain name is another stream in a
    recipe for this output, its name says which one, such as ``snow@days``: two averages can need
    the same mask at different steps (ADR 0097)."""
    made = {}
    for name in sorted({v.mask for v in variables if v.mask is not None}):
        mask = grid.masks[name]
        steps = {v.frequency for v in variables if v.mask == name}
        of_input = steps.pop() if mask.changes and len(steps) == 1 else None
        with _about(f"mask {name}"):
            if of_input in (None, _frequency(branded)):
                made[name] = _own_needs({branded: f"`{mask.variable}`"}, model, found, branded)
                continue
            stream, why = model.choose_stream(mask.variable, of_input, "the input")
            named = _named(model, mask.variable, stream, _frequency(branded))
            part = _own_needs({branded: f"`{named}`"}, model, found, branded)
            made[name] = replace(part, streams={named: f"{stream} ({why})"})
    return made


def _named(model: ModelDescription, name: str, stream: str, frequency: str | None) -> str:
    """``name`` as a recipe for an output at ``frequency`` has to write it to get it from
    ``stream``: as it is, or with the stream."""
    try:
        if model.choose_stream(name, frequency)[0] == stream:
            return name
    except MipwrightError:  # the plain name is none of its streams there, or several
        pass
    return f"{name}@{stream}"


def _term_needs(need: Needs, model: ModelDescription, found: Plugins) -> dict[str, Needs]:
    """What the fields in the formula of the output's levels need: each has a recipe on the inputs'
    stream (``level_terms``), and goes through the same stage as the output's own. An output
    without such levels needs none, whatever its stream says (ADR 0095)."""
    said = {v.stream: dict(v.level_terms) for v in need.variables if v.level_terms}
    if not said or not _has_term_fields(need, found):
        return {}
    recipes, *others = said.values()
    if any(other != recipes for other in others):
        raise MipwrightError(
            "model",
            f"{need.branded}: its inputs' streams give different level_terms",
            tuple(f"{stream}: {terms}" for stream, terms in said.items()),
        )
    made = {}
    for name, text in sorted(recipes.items()):
        with _about(f"level term {name}"):
            made[name] = _own_needs({need.branded: text}, model, found, need.branded)
            if any(v.level_terms and v.level_kind for v in made[name].variables):
                raise MipwrightError("model", f"{text}: is on levels with a formula itself")
            if made[name].step_before:
                raise MipwrightError("model", f"{text}: a level term can't take the step before")
    return made


def _has_term_fields(need: Needs, found: Plugins) -> bool:
    """Whether CMIP asks for the output on levels whose formula has a field. True for an output that
    can't be described: the spec stage says why."""
    try:
        spec = spec_on(found, need.branded, need.file_grid.layout, need.grid.levels)
        return bool(spec.term_fields)
    except MipwrightError:
        return True


@contextmanager
def _about(what: str) -> Generator[None]:
    """Errors in here say that they are about ``what``: a term of the levels' formula, a mask."""
    try:
        yield
    except MipwrightError as err:
        said = f"{what}: {err.message}"
        raise MipwrightError(err.layer, said, err.problems) from err


def _check_region(
    branded: str, recipe: Recipe, variables: Sequence[ModelVariable], found: Plugins
) -> None:
    """A number the model made for a region (``one_number_for``) goes only into an output for that
    region: nothing in the files would show a mix-up. The other way round, an output that is one
    number for a region other than the globe is made from such inputs or with ``region_sum``, the
    only operation that keeps to the output's region (ADR 0052, 0091)."""
    try:
        name = mip.parse(branded)
    except MipwrightError:  # the spec stage says what is wrong with it
        return
    wanted = name.region
    problems = [
        f"{v.name}: the model's number for {v.one_number_for}, the output is for {wanted}"
        for v in variables
        if v.one_number_for not in (None, wanted)
    ]
    if name.one_number and wanted != region.GLOBAL and wanted in region.REGIONS:
        numbers = {v.name for v in variables if v.one_number_for is not None}
        if wanted in region.SUMMED:
            with_cells = set(outside_region_sums(recipe, found.operations)) - numbers
            said = f"outside region_sum, the only operation that keeps to the region ({wanted})"
        else:
            with_cells = set(recipe.inputs) - numbers
            said = f"a field; no operation makes one number for {wanted} from it yet"
        problems += [f"{n}: {said}" for n in sorted(with_cells)]
    if problems:
        raise MipwrightError(
            "recipe", f"{branded}: inputs that don't fit the output's region", tuple(problems)
        )


def find_files(
    runfile: RunFile,
    found: Plugins,
    need: Needs,
    years: tuple[int, int] | None = None,
) -> dict[str, list[Path]]:
    """Stage files: each model variable's files for the run's years, or for ``years`` of them;
    all must exist. The variables of the levels' terms and of the masks too. For a recipe that takes
    the step before (``time_change``), also those of the year before, if every input has them."""
    first, last = years or runfile.years
    by_variable = {}
    for part in need.parts:
        for name in part.readers:
            find = file_finder(found.readers[name])
            by_variable |= {
                v.name: list(  # each file once: a year's files may include one of the year before
                    dict.fromkeys(
                        f
                        for y in range(first, last + 1)
                        for f in find(v, runfile.input_directory, y)
                    )
                )
                for v in part.variables
            }
    before = files_before(runfile, found, need, first)
    if all(f.is_file() for f in _distinct(before)):
        by_variable |= {n: list(dict.fromkeys(before[n] + by_variable[n])) for n in before}
    missing = [f for f in _distinct(by_variable) if not f.is_file()]
    if missing:
        raise MipwrightError(
            "model",
            f"{need.branded}: {len(missing)} input file(s) missing",
            tuple(str(f) for f in missing),
        )
    return by_variable


def files_before(
    runfile: RunFile, found: Plugins, need: Needs, first: int
) -> dict[str, list[Path]]:
    """The files of the year before ``first`` for a recipe that takes the step before, whether they
    are there or not; empty for any other recipe."""
    if not need.step_before:
        return {}
    return {
        v.name: list(
            file_finder(found.readers[str(v.reader)])(v, runfile.input_directory, first - 1)
        )
        for v in need.variables
    }


def read_inputs(
    model: ModelDescription, found: Plugins, need: Needs, by_variable: Mapping[str, list[Path]]
) -> xr.Dataset:
    """Stage read: the reader's dataset with the grid's fields, required canonical. Where the
    model description says what a missing value means (``missing_means``), it is filled in,
    lazily, and the variable says so (``missing_means``, ``missing_note``; ADR 0016). Where it says
    that the value at the sea floor is not one, that is set to missing (``missing_at_floor``,
    ADR 0079). Values over a step that are given as those at its end get that time
    (``at_end_of_step``, ADR 0099). The files'
    calendar must be the description's (``canonical.calendar_problem``), the variables must be on
    the grid's cells or be one number (``check_layout``), have the categories that the description
    names (``check_categories``), and the grid must have as many cells as
    its label is registered with (``check_cells``). For a recipe
    that follows the grid's paths, they come along (ADR 0086), and for one that moves the values to
    another grid, which cells go where (ADR 0098). Last, a variable with a ``mask`` is
    set to missing outside it, or to its value there (``masked``), and the derived inputs are put
    beside them (``with_derived_inputs``)."""
    geometry = found.grids[need.grid.provider].geometry(need.grid, None)
    absent = [f for f in need.fields if f not in geometry.fields]
    if absent:
        raise MipwrightError(
            "plugin",
            f"{need.branded}: grid provider {need.grid.provider!r} gave no {', '.join(absent)}",
        )
    if need.variables:
        [reader] = need.readers
        names = {v.name for v in need.variables}  # not those of the levels' terms
        own = _distinct({n: files for n, files in by_variable.items() if n in names})
        try:
            data = found.readers[reader].read(own, need.variables, geometry)
        except MipwrightError as err:
            raise _different_steps(need, found, err) from err
        data = _with_fields(data, geometry, need)
    else:  # a fixed field: the grid is all there is
        data = _grid_only(geometry, need.fields)
    data = _with_paths(found, data, geometry, need)
    data = _with_moves(found, data, geometry, need)
    data = canonical.require(data, f"grid {need.grid.name!r} with fields")
    if problem := canonical.calendar_problem(data, model.calendar):
        raise MipwrightError("model", f"{need.branded}: {problem}")
    for v in need.variables:
        if v.missing_at_floor is not None:
            data[v.name] = _without_floor(data[v.name], v.missing_at_floor)
        if v.missing_means is not None:
            attrs = dict(data[v.name].attrs)
            attrs |= {
                "missing_means": v.missing_means.value,
                "missing_note": v.missing_means.reason,
            }
            data[v.name] = data[v.name].fillna(v.missing_means.value).assign_attrs(attrs)
    data = _at_end_of_step(need, data)
    check_layout(need, data)
    check_categories(need, data)
    if canonical.layout(data) is not None:
        check_cells(need, data)
    data = masked(model, found, need, by_variable, data)
    return with_derived_inputs(model, found, need, by_variable, data)


def _follows_paths(found: Plugins, need: Needs) -> bool:
    return any(found.operations[op].follows_paths for op in need.recipe.operations)


def _with_paths(found: Plugins, data: xr.Dataset, geometry: Geometry, need: Needs) -> xr.Dataset:
    """``data`` with the grid's paths, for a recipe that follows them (ADR 0086); as it is for any
    other."""
    if not _follows_paths(found, need):
        return data
    if geometry.paths is None:
        raise MipwrightError(
            "plugin",
            f"{need.branded}: grid provider {need.grid.provider!r} makes no paths across the "
            f"latitudes for grid {need.grid.name!r}",
        )
    paths = geometry.paths()
    # by name: assign leaves out a coordinate that no variable has as a dimension, and for the
    # place of the cells that is the latitudes, which a derived input is compared with
    both = (canonical.PATH_LATITUDE, canonical.PATH_BASIN)
    names = {n: paths[n].variable for n in both if n in paths.coords}
    return data.assign(paths).assign_coords(names)


def _at_end_of_step(need: Needs, data: xr.Dataset) -> xr.Dataset:
    """``data`` with each step at its end and without bounds, where the model description says so
    (``at_end_of_step``, ADR 0099); as it is without it. All variables share the time axis, so it
    has to be all or none of them."""
    timed = [v for v in need.variables if canonical.TIME in data[v.name].dims]
    moved = [v for v in timed if v.at_end_of_step is not None]
    if not moved:
        return data
    if others := sorted(v.name for v in timed if v.at_end_of_step is None):
        raise MipwrightError(
            "model",
            f"{need.branded}: {', '.join(sorted(v.name for v in moved))} is given at the end of "
            f"each step (at_end_of_step), and {', '.join(others)} is not",
        )
    if canonical.TIME_BOUNDS not in data:
        raise MipwrightError(
            "model",
            f"{need.branded}: at_end_of_step is for values over a step, and the files have no time "
            "bounds",
        )
    check_steps(need, data)  # by the bounds: later there is only the time between the stamps
    time = data[canonical.TIME]
    ends = time.copy(data=data[canonical.TIME_BOUNDS].values[:, 1])
    ends.encoding = dict(time.encoding)
    data = data.drop_vars(canonical.TIME_BOUNDS).assign_coords({canonical.TIME: ends})
    for v in moved:
        said = {timemethod.ATTR: "point", "at_end_of_step": v.at_end_of_step}
        data[v.name] = data[v.name].assign_attrs(said)
    return data


def _with_moves(found: Plugins, data: xr.Dataset, geometry: Geometry, need: Needs) -> xr.Dataset:
    """``data`` with the cells of the grid that its values are moved to, and which go where, for a
    recipe that does it itself (ADR 0098); as it is for any other."""
    if not any(found.operations[op].moves_cells for op in need.recipe.operations):
        return data
    to = need.moved_to
    if to is None or geometry.moves is None:
        raise MipwrightError(
            "plugin",
            f"{need.branded}: grid provider {need.grid.provider!r} doesn't say how the values of "
            f"grid {need.grid.name!r} go to another",
        )
    if to.provider not in found.grids:
        raise MipwrightError("plugin", f"no grid provider {to.provider!r} for grid {to.name!r}")
    target = found.grids[to.provider].geometry(to, None).coords
    sizes = [target.sizes.get(d, 0) for d in canonical.LAYOUT_DIMS[to.layout]]
    _registered_cells(need.branded, to, sizes)
    moves = geometry.moves(data, target)
    centres = {
        canonical.MOVE_LAT: (canonical.MOVE_LAT, target[canonical.LAT].values),
        canonical.MOVE_LON: (canonical.MOVE_LON, target[canonical.LON].values),
    }
    return data.assign({n: moves[n].variable for n in moves.data_vars}).assign_coords(centres)


def _without_floor(x: xr.DataArray, reason: str) -> xr.DataArray:
    """``x``, at the edges of the layers, with the deepest value of each column missing, lazily:
    the last one that is there, whatever it is. Below it the file has to be missing already."""
    if canonical.LEVEL not in x.dims or not canonical.on_edges(x):
        raise MipwrightError(
            "model",
            f"{x.name}: missing_at_floor is for values at the edges of the layers, and the files "
            f"have {'them in the layers' if canonical.LEVEL in x.dims else 'no levels'}",
        )
    level = x[canonical.LEVEL]
    depth = level if level.attrs.get("positive") == "down" else -level
    deepest = depth.where(x.notnull(), -np.inf).max(canonical.LEVEL)
    return x.where(depth < deepest).assign_attrs(x.attrs, missing_at_floor=reason)


def masked(
    model: ModelDescription,
    found: Plugins,
    need: Needs,
    by_variable: Mapping[str, list[Path]],
    data: xr.Dataset,
) -> xr.Dataset:
    """``data`` with each variable that has a ``mask`` missing outside it, lazily; the variable says
    by which rule (ADR 0060). A mask that stays the same is worked out here. It has to be so at all
    time steps, on the data's cells, and with some of them inside and some outside. One that
    ``changes`` has a value for each time step of the data, and stays lazy (ADR 0073). There a
    variable can have a value outside, and says so (``outside``, ``outside_note``; ADR 0075)."""
    for name, part in need.masks.items():
        rule = need.grid.masks[name]
        with _about(f"mask {name}"):
            source = read_inputs(model, found, part, by_variable)
            [made_from] = part.recipe.inputs  # the variable, maybe with its stream
            inside = rule.inside(source[made_from])
            if not rule.changes:
                inside = _same_at_all_times(inside, rule.rule)
        problems = [
            f"{d}: a mask can only have the horizontal dimensions of its grid"
            for d in map(str, inside.dims)
            if d not in canonical.HORIZONTAL and not (rule.changes and d == canonical.TIME)
        ] or _elsewhere(inside, data)
        if rule.changes:
            problems = problems or _other_steps(source, data)
            said = f"{name}: {rule.rule}, at each time step"
        else:
            count = int(inside.sum())
            if count in (0, inside.size):
                which = "all" if count else "none"
                problems.append(f"{rule.rule} in {which} of {inside.size} cells")
            said = f"{name}: {rule.rule}, {count} of {inside.size} cells"
        if problems:
            raise MipwrightError(
                "model", f"{need.branded}: mask {name} doesn't fit the data", tuple(problems)
            )
        where = xr.DataArray(inside.data, dims=inside.dims)  # by position, not by coordinate
        for v in need.variables:
            if v.mask == name:
                attrs = {**data[v.name].attrs, "mask": said}
                value = np.nan
                if v.outside is not None:
                    value = v.outside.value
                    attrs |= {"outside": value, "outside_note": v.outside.reason}
                data[v.name] = data[v.name].where(where, value).assign_attrs(attrs)
    return data


DERIVED = "derived"
"""The attribute of a derived input that has its ``Derived``."""


@dataclass(frozen=True)
class Derived:
    """How a derived input was made, for the stages after reading and for the run record: its
    ``recipe``; what the time stage found in what it is made from (``methods``, ``steps``,
    ``warnings``); the scales that are only assumed (``assumed``); the attributes of its ``inputs``,
    by name; and their size in memory, in bytes (``nbytes``)."""

    recipe: str
    methods: Mapping[str, timemethod.Method]
    steps: Mapping[str, str]
    warnings: tuple[str, ...]
    assumed: tuple[str, ...]
    inputs: Mapping[str, Mapping[str, Any]]
    nbytes: int


def derived_in(data: xr.Dataset) -> dict[str, Derived]:
    """The derived inputs in ``data``, by name, sorted."""
    return {str(n): v.attrs[DERIVED] for n, v in sorted(data.items()) if DERIVED in v.attrs}


def with_derived_inputs(
    model: ModelDescription,
    found: Plugins,
    need: Needs,
    by_variable: Mapping[str, list[Path]],
    data: xr.Dataset,
) -> xr.Dataset:
    """``data`` with the derived inputs of the recipe, lazily: each is read and evaluated by itself.
    It has the recipe's grid or no cells at all, and the data's time steps and levels, if it has any
    (ADR 0089)."""
    made = {}
    for name, part in need.derived.items():
        with _about(f"derived input {name}"):
            source = read_inputs(model, found, part, by_variable)
            x = _derived_input(found, part, source, name)
            problems = _unfit(need, part, x, data)
            if problems:
                raise MipwrightError(
                    "model", f"{need.branded}: doesn't fit the other inputs", tuple(problems)
                )
        ours = [c for c in x.coords if c in data.coords]
        made[name] = x[name].drop_vars(ours, errors="ignore")
    return data.assign(made)


def _derived_input(found: Plugins, part: Needs, source: xr.Dataset, name: str) -> xr.Dataset:
    """The value of a derived input, with its units, its time method and how it was made."""
    steps = check_steps(part, source)
    methods = _methods(part, source)
    inner = derived_in(source)
    ways = sorted({m.method for m in methods.values()})
    if len(ways) > 1:
        raise MipwrightError(
            "model",
            f"{part.recipe.text}: inputs of different time methods ({', '.join(ways)})",
            tuple(f"{n}: {m.method} ({m.source})" for n, m in sorted(methods.items())),
        )
    units = {n: source[n].attrs["units"] for n in part.recipe.inputs}
    unsure = [
        said
        for n, u in sorted(units.items())
        if (said := scale_assumption(n, u, source[n].attrs.get("units_source")))
    ]
    of_steps = {v.name: v.time_step for v in part.variables if v.time_step and v.name in methods}
    warned = averaging_order(found, part, source, methods, of_steps)
    how = Derived(
        part.recipe.text,
        methods | {n: m for d in inner.values() for n, m in d.methods.items()},
        steps | {n: s for d in inner.values() for n, s in d.steps.items()},
        (*warned, *(w for d in inner.values() for w in d.warnings)),
        (*unsure, *(a for d in inner.values() for a in d.assumed)),
        {v.name: dict(source[v.name].attrs) for v in part.variables}
        | {n: a for d in inner.values() for n, a in d.inputs.items()},
        sum(source[v.name].nbytes for v in part.variables) + sum(d.nbytes for d in inner.values()),
    )
    value = evaluate(part.recipe, source, found.operations, name)
    value[name].attrs[DERIVED] = how
    if canonical.TIME in value[name].dims and ways:
        value[name].attrs[timemethod.ATTR] = ways[0]
    return value


def _unfit(need: Needs, part: Needs, x: xr.Dataset, data: xr.Dataset) -> list[str]:
    """Why ``x``, a derived input or the result of an operation over time, can't stand beside
    ``data`` in a recipe. They are put together by position, so the cells have to be the same ones
    in the same order."""
    over = [d for d in map(str, x.dims) if d in canonical.HORIZONTAL]
    if over and part.grid.name != need.grid.name:
        return [
            f"it has the cells of grid {part.grid.name}, the recipe is on {need.grid.name}; only "
            "an input without cells can come from another grid"
        ]
    if canonical.TIME in x.dims:
        if canonical.TIME not in data.dims:
            return ["it has time steps, the other inputs have none"]
        if problems := _other_steps(x, data, "derived input"):
            return problems
    problems = []
    for dim in map(str, x.dims):
        if dim in (canonical.TIME, canonical.BOUND) or dim not in data.dims:
            continue
        if x.sizes[dim] != data.sizes[dim]:
            problems.append(f"{x.sizes[dim]} on {dim}, the other inputs {data.sizes[dim]}")
        elif dim in x.coords and dim in data.coords:
            have, want = (np.asarray(d[dim].values) for d in (x, data))
            numbers = have.dtype.kind in "fiu" and want.dtype.kind in "fiu"
            same = np.allclose(have, want, rtol=1e-6, atol=1e-6) if numbers else (have == want)
            if not np.all(same):
                problems.append(f"its {dim} values are not those of the other inputs")
    if canonical.CELL in x.dims and canonical.CELL in data.dims and not problems:
        problems += _other_places(x, data, "the other inputs'")
    if canonical.LEVEL in x.dims and canonical.LEVEL in data.dims and not problems:
        for key in ("level_kind", canonical.LEVEL_AT, "units", "positive"):
            its, own = (d[canonical.LEVEL].attrs.get(key) for d in (x, data))
            if its != own:
                problems.append(f"its levels have {key} {its!r}, those of the other inputs {own!r}")
    return problems


def _other_steps(source: xr.Dataset, data: xr.Dataset, what: str = "mask") -> list[str]:
    """How the time steps of a mask that changes, or of a derived input (``what``), differ from
    those of the data: their stamps, and their bounds."""
    if canonical.TIME not in source.dims:
        return ["it has no time steps, so it can't change"]
    its, own = source.sizes[canonical.TIME], data.sizes.get(canonical.TIME, 0)
    if its != own:
        return [f"{its} time steps, where the data has {own}"]
    for name in (canonical.TIME, canonical.TIME_BOUNDS):
        if (name in source) != (name in data):
            has, not_ = (what, "data") if name in source else ("data", what)
            return [f"the {has} has {name}, the {not_} hasn't: means against snapshots?"]
        if name in source and (off := source[name].values != data[name].values).any():
            first = int(np.argwhere(off)[0][0])
            its, own = (
                canonical.timestamp(d[canonical.TIME].values[first]) for d in (source, data)
            )
            return [f"other time steps; the first is {its}, where the data has {own}"]
    return []


def _same_at_all_times(inside: xr.DataArray, rule: str) -> xr.DataArray:
    """The mask, computed, without its time steps."""
    if canonical.TIME not in inside.dims:
        return inside.compute()
    first = inside.isel({canonical.TIME: 0}, drop=True).compute()
    changed = int((inside != first).any(canonical.TIME).sum())
    if changed:
        raise MipwrightError(
            "model",
            f"{rule} changes in time in {changed} cells; a mask has to stay the same, unless the "
            "model description says that it changes",
        )
    return first


def check_layout(need: Needs, data: xr.Dataset) -> None:
    """Each variable has the horizontal dimensions of its grid, or none where the description says
    that it is the model's one number for a region (``one_number_for``, ADR 0052)."""
    has = canonical.layout(data)
    numbers = [v.name for v in need.variables if v.one_number_for is not None]
    if has != need.grid.layout and (has or need.fields or len(numbers) < len(need.variables)):
        raise MipwrightError(
            "model",
            f"{need.branded}: grid {need.grid.name!r} is {need.grid.layout}, "
            f"the data read is {has or 'without a horizontal dimension'}",
        )
    problems = []
    for v in need.variables:
        over = [str(d) for d in data[v.name].dims if d in canonical.HORIZONTAL]
        if v.name in numbers and over:
            problems.append(
                f"{v.name}: one_number_for says {v.one_number_for}, the data has {', '.join(over)}"
            )
        elif v.name not in numbers and not over:
            problems.append(
                f"{v.name}: no horizontal dimension; if it is the model's mean or sum over a "
                "region, say which: one_number_for"
            )
    if problems:
        raise MipwrightError(
            "model",
            f"{need.branded}: variables that don't fit the model description",
            tuple(problems),
        )


def check_categories(need: Needs, data: xr.Dataset) -> None:
    """Each variable has the categories that the model description gives its stream (ADR 0055)."""
    problems = [p for v in need.variables if (p := v.categories_problem(data))]
    if problems:
        raise MipwrightError(
            "model",
            f"{need.branded}: categories that don't fit the model description",
            tuple(problems),
        )


def check_cells(need: Needs, data: xr.Dataset) -> None:
    """The data has as many cells as CMIP7 has registered for the grid's label (ADR 0049), before
    a region is cut out. A label registered without a number passes, and so does one that isn't
    registered: the identity stage refuses that."""
    if not need.grid.label:  # only read: ``needs`` refuses an output on it
        return
    dims = canonical.LAYOUT_DIMS[need.grid.layout]
    _registered_cells(need.branded, need.grid, [data.sizes[d] for d in dims])


def _registered_cells(branded: str, grid: Grid, sizes: Sequence[int]) -> None:
    """``grid`` has as many cells, the product of ``sizes``, as its label is registered with."""
    registered = mip.active().cells(grid.label)
    if registered is None or registered == prod(sizes):
        return
    shape = f" ({' x '.join(map(str, sizes))})" if len(sizes) > 1 else ""
    raise MipwrightError(
        "model",
        f"{branded}: grid {grid.name!r} has {prod(sizes)} cells{shape} in the data, but "
        f"its label {grid.label} is registered with {registered}; to find the right label: "
        f"mipwright grids --cells {prod(sizes)}",
    )


def _with_fields(data: xr.Dataset, geometry: Geometry, need: Needs) -> xr.Dataset:
    """``data`` with the grid's fields, cell by cell and level by level. xarray would line them up
    by exact coordinate value and leave a level out where the file's (float32) and the grid's
    differ in the last digit; here the sizes must be the same and the coordinates agree. A field at
    the edges of the layers goes with data at the edges only (ADR 0088)."""
    problems = []
    fields = {}
    for name in need.fields:
        given = geometry.fields[name]
        if canonical.TIME in given.dims:  # a recipe may have it beside a mean over time (ADR 0083)
            problems.append(f"{name}: has a time axis; a field of the grid has none")
            continue
        if canonical.LEVEL_EDGE in given.dims:
            if not canonical.on_edges(data):
                where = "in the layers" if canonical.LEVEL in data.dims else "without levels"
                problems.append(f"{name}: is at the edges of the layers, and the data is {where}")
                continue
            given = given.rename({canonical.LEVEL_EDGE: canonical.LEVEL})
        for dim in map(str, given.dims):
            if dim not in data.dims:
                continue
            if data.sizes[dim] != given.sizes[dim]:
                problems.append(f"{name}: {given.sizes[dim]} on {dim}, the data {data.sizes[dim]}")
            elif dim in data.coords and dim in given.coords:
                have, want = (np.asarray(x[dim].values, "float64") for x in (data, given))
                if not np.allclose(have, want, rtol=1e-6, atol=1e-6):
                    problems.append(f"{name}: its {dim} values are not the data's")
        ours = [c for c in given.coords if c in data.coords]
        fields[name] = given.drop_vars(ours)
    if problems:
        raise MipwrightError(
            "model",
            f"{need.branded}: the fields of grid {need.grid.name!r} don't fit the data",
            tuple(problems),
        )
    return data.assign(fields)


def longest_step(frequencies: Iterable[str], calendar: str | None) -> float:
    """The longest time step of any of ``frequencies``, in days.

    >>> longest_step(["mon", "day"], "standard"), longest_step(["mon"], "360_day")
    (31.0, 30.0)
    """
    return max(step_days(f, calendar)[1] for f in frequencies)


def check_years(runfile: RunFile, need: Needs, data: xr.Dataset) -> xr.Dataset:
    """Stage years: the data covers the run's span, ``input.years`` (and ``input.months``) from
    start to end, and is cut to it. With time bounds, from the first day of the span to the first
    day after it; without (snapshots), the first and the last stamp are at most one time step
    away from them, since a model may stamp at either end of a step. The state at the end of a year
    has one place only, so there the last stamp is less than a step away. Stamps outside the span
    don't count: one from a file read for its last snapshot, or one at the very end, which is cut. A
    file missing at either end leaves no gap in the time series, so the reader can't see it. Data
    beyond the span is no error: it is cut (``cut_to_run``). No time axis: nothing to cover."""
    if canonical.TIME not in data.dims:
        return data
    (first, last), (m1, m2) = runfile.years, runfile.months
    bounded = canonical.TIME_BOUNDS in data
    values = (data[canonical.TIME_BOUNDS] if bounded else data[canonical.TIME]).values.ravel()
    since, until = _span(runfile)
    if not bounded:
        at_year_end = yearly_states(need, data)
        values = [t for t in values if _inside(t, since, until, at_year_end)] or values
    start, end = min(values), max(values)
    if bounded:
        late, early = clock(start) > since, clock(end) < until
        far = ""
    else:
        frequencies = [v.frequency for v in need.variables if v.frequency in STEP_DAYS]
        calendar = canonical.calendar(data)
        step = longest_step(frequencies, calendar)
        late, early = (
            days_from(since, start) > step,
            days_from(until, end) < -step,
        )
        far = f"more than one step ({step * 24:g} h) " if step < 1 else "more than one step "
        if at_year_end and not early and days_from(until, end) <= -step_days("yr", calendar)[0]:
            early, far = True, "a whole year "
    problems = []
    if late:
        problems.append(f"starts {_day(clock(start))}, {far}after {_day(since)}")
    if early:
        problems.append(f"ends {_day(clock(end))}, {far}before {_day(until)}")
    if problems:
        span = f"{first}-{last}" + ("" if (m1, m2) == (1, 12) else f", months {m1}-{m2}")
        raise MipwrightError(
            "model",
            f"{need.branded}: the data doesn't cover the run ({span}; "
            f"{'time bounds' if bounded else 'time stamps, no bounds'}): missing files?",
            tuple(problems),
        )
    return cut_to_run(runfile, need, data, step_before=need.step_before)


def no_step_before(runfile: RunFile, found: Plugins, need: Needs, data: xr.Dataset) -> str:
    """Why the first step of ``data``, cut to the run, has no value, or ``""``: the recipe takes the
    step before (``time_change``) and there is none. In a simulation's first year that is right; a
    file may also have been forgotten, so its name is given."""
    if not need.step_before or canonical.TIME_BOUNDS not in data:
        return ""
    since, _until = _span(runfile)
    if clock(data[canonical.TIME_BOUNDS].values[0, 0]) < since:
        return ""
    op = next(o for o in need.recipe.operations if found.operations[o].step_before)
    said = f"{op}: no time step before {_day(since)}, so the first one has no value"
    away = [
        f
        for f in _distinct(files_before(runfile, found, need, runfile.years[0]))
        if not f.is_file()
    ]
    return said + (f"; not there: {', '.join(map(str, away))}" if away else "")


def start_assumption(runfile: RunFile, need: Needs, data: xr.Dataset) -> str:
    """Why the run is only assumed to have its first snapshot, or ``""``: the first one read (of
    the data cut to the run) comes a whole time step or more after the start, so one at the start
    itself may be missing. A model that stamps at the end of each step writes that one into the
    file before; one that starts there never wrote it. The files read can't tell."""
    if canonical.TIME not in data.dims or canonical.TIME_BOUNDS in data:
        return ""
    if yearly_states(need, data):  # one at the start is the end of the year before (ADR 0096)
        return ""
    since, _until = _span(runfile)
    after = days_from(since, min(data[canonical.TIME].values))
    calendar = canonical.calendar(data)
    step = min(
        step_days(v.frequency, calendar)[0] for v in need.variables if v.frequency in STEP_DAYS
    )
    if after < step - 1e-6:
        return ""
    later = f"{after * 24:g} h" if after <= 1 else f"{after:g} days"
    return (
        f"the run starts at {_day(since)} 00:00, its first snapshot is {later} later; "
        "one at the start may be in an earlier file"
    )


def cut_to_run(
    runfile: RunFile, need: Needs, data: xr.Dataset, *, step_before: bool = False
) -> xr.Dataset:
    """The time steps inside the run's span. With time bounds, a step whose interval lies inside
    it (so a mean stamped at the end of its interval stays); without, a step stamped in one of
    its months (``_inside``). A step reaching across either end is cut too. ``step_before``: the
    step that ends where the span starts stays as well, for a recipe that takes it
    (``time_change``)."""
    if canonical.TIME not in data.dims:
        return data
    first, last = runfile.years
    if canonical.TIME_BOUNDS in data:
        start, after = _span(runfile)
        bounds = data[canonical.TIME_BOUNDS].values
        inside = [start <= clock(lo) and clock(hi) <= after for lo, hi in bounds]
        before = [step_before and clock(hi) == start for _lo, hi in bounds]
        keep = [a or b for a, b in zip(inside, before, strict=True)] if any(inside) else inside
    else:
        at_year_end = yearly_states(need, data)
        keep = [_inside(t, *_span(runfile), at_year_end) for t in data[canonical.TIME].values]
    if all(keep):
        return data
    if not any(keep):
        raise MipwrightError(
            "model", f"{need.branded}: no time step lies inside the run ({first}-{last})"
        )
    return data.isel({canonical.TIME: np.flatnonzero(keep)})


def yearly_states(need: Needs, data: xr.Dataset) -> bool:
    """Whether ``data`` are states at the end of a year: for a yearly output, and without time
    bounds (ADR 0096)."""
    timed = canonical.TIME in data.dims and canonical.TIME_BOUNDS not in data
    return timed and _frequency(need.branded) == "yr"


def _inside(stamp: Any, since: Clock, until: Clock, at_year_end: bool) -> bool:
    """Whether a stamp without bounds is in the run's span. January 1, 00:00, is the start of a
    year, but for the state at the end of a year (``yearly_states``) it is the end of the one
    before (ADR 0096)."""
    if at_year_end:
        return since < clock(stamp) <= until
    return since <= clock(stamp) < until


def _span(runfile: RunFile) -> tuple[Clock, Clock]:
    """The start of the run's first day and of the first day after it, as ``clock`` gives it."""
    (first, last), (m1, m2) = runfile.years, runfile.months
    after = (last + 1, 1) if m2 == 12 else (last, m2 + 1)
    return (first, m1, 1, 0, 0, 0), (*after, 1, 0, 0, 0)


def _day(t: Clock) -> str:
    """``1851-10-01``, with the hour (``T18``, ``T18:30``) unless it is midnight.

    >>> _day((1851, 10, 1, 0, 0, 0)), _day((1851, 10, 1, 18, 30, 0))
    ('1851-10-01', '1851-10-01T18:30')
    """
    date = "-".join(f"{x:02d}" for x in t[:3])
    if not any(t[3:]):
        return date
    return f"{date}T{t[3]:02d}" + (f":{t[4]:02d}" if any(t[4:]) else "")


@dataclass(frozen=True)
class Timing:
    """What the time stage found: each input's time method and, for a recipe with
    ``time_mean`` (or ``time_max``, ``time_min``), the output periods (None otherwise).
    ``from_means``: why each input that holds means could make a maximum or minimum, and what the
    file doesn't say about it. ``warnings`` don't stop the output."""

    methods: dict[str, timemethod.Method]
    periods: Periods | None
    steps: dict[str, str] = field(default_factory=dict)
    warnings: tuple[str, ...] = ()
    from_means: tuple[str, ...] = ()
    averages: Mapping[str, Periods] = field(default_factory=dict)


@dataclass(frozen=True)
class Taken:
    """What the time stage hands on. ``data`` and ``need``, whose recipe is for it: as they were
    read, or the results of the operations over time and the rest of the recipe. ``inputs``: what
    was read for the recipe as it is written, for its units."""

    need: Needs
    data: xr.Dataset
    timing: Timing
    inputs: xr.Dataset


def take_time(found: Plugins, need: Needs, read: Sequence[xr.Dataset], spec: VariableSpec) -> Taken:
    """Stage time, for each of the data ``read`` (one for each of ``need.taken``). If they have
    different time steps, the operations over time are applied here, lazily, and their results put
    beside each other: these have the steps of the output (ADR 0097)."""
    timings = [
        check_time(found, part, data, spec) for part, data in zip(need.taken, read, strict=True)
    ]
    if need.rest is None:
        [data], [timing] = read, timings
        return Taken(need, data, timing, data)
    fields = tuple(f for f in need.fields if f in need.rest.inputs)
    rest = replace(
        need,
        recipe=need.rest,
        variables=(),
        fields=fields,
        masks={},
        derived={},
        averages={},
        rest=None,
    )
    joined: xr.Dataset | None = None
    for (text, part), data, timing in zip(need.averages.items(), read, timings, strict=True):
        cells = region_cells(found, part, data, spec.region)
        x = evaluate(
            part.recipe, data, found.operations, text, spec.frequency, timing.periods, cells
        )
        if joined is None:
            joined = x
            continue
        if problems := _unfit(need, part, x, joined):
            raise MipwrightError(
                "model", f"{need.branded}: {text} doesn't fit the others", tuple(problems)
            )
        new = [text, *(n for n in canonical.support(x) if n not in joined.variables)]
        joined = joined.assign_coords({n: c for n, c in x.coords.items() if n not in joined.coords})
        joined = joined.assign({n: x[n].variable for n in new})
    assert joined is not None
    moves = any(found.operations[op].moves_cells for op in rest.recipe.operations)
    if fields or moves or _follows_paths(found, rest):  # a mesh is not read again for nothing
        geometry = found.grids[need.grid.provider].geometry(need.grid, None)
        joined = _with_paths(found, _with_fields(joined, geometry, rest), geometry, rest)
        joined = _with_moves(found, joined, geometry, rest)
    inputs = {n: data[n].attrs for data in (joined, *read) for n in need.recipe.inputs if n in data}
    timing = Timing(
        {n: m for t in timings for n, m in t.methods.items()},
        None,
        {n: s for t in timings for n, s in t.steps.items()},
        # those of an operation that gets the averages, then those of each average
        tuple(
            dict.fromkeys(
                [
                    *averaging_order(found, need, xr.Dataset(), {}),
                    *(w for t in timings for w in t.warnings),
                ]
            )
        ),
        tuple(dict.fromkeys(said for t in timings for said in t.from_means)),
        {n: t.periods for n, t in zip(need.averages, timings, strict=True) if t.periods},
    )
    return Taken(
        rest,
        canonical.require(joined, f"{need.branded}: joining {', '.join(need.averages)}"),
        timing,
        xr.Dataset({n: ((), 0.0, attrs) for n, attrs in inputs.items()}),
    )


def check_time(found: Plugins, need: Needs, data: xr.Dataset, spec: VariableSpec) -> Timing:
    """Stage time: how each input with a time axis was sampled (the file's ``time_method``, else
    the model description's, else assumed ``mean``) fits the output's ``cell_methods``. Point
    data has no time bounds: bounds on it mean the reader read it as a mean (ADR 0015). Some means
    can make a maximum or minimum (``means_for_extremes``). A recipe
    with ``time_mean`` gets its periods from the time bounds here, so a gap or a partial month
    is refused before any value is computed (ADR 0017). First, each input's time steps are as
    long as its stream's frequency says (ADR 0020), and at the output's frequency, unless the
    recipe takes their mean, maximum or minimum, whichever the output is (``check_frequency``).
    For one with ``time_change``, the steps follow each other without a gap (``steps_follow``).
    Last, a warning where an operation that is not linear gets averages (``averaging_order``)."""
    steps = check_steps(need, data)
    methods = _methods(need, data)
    derived = derived_in(data).values()
    if canonical.TIME_BOUNDS in data and any(m.method == "point" for m in methods.values()):
        raise MipwrightError(
            "model",
            f"{need.branded}: point (instantaneous) inputs with time bounds: the reader treats "
            "them as means",
            tuple(sorted(n for n, m in methods.items() if m.method == "point")),
        )
    single = single_steps(need, data)
    as_good, from_means = means_for_extremes(need, data, spec, methods, single)
    timemethod.fits(need.branded, methods, spec.cell_methods, as_good)
    check_frequency(found, need, data, spec)
    steps_follow(need.recipe, data, found.operations)
    periods = time_periods(need.recipe, data, found.operations, spec.frequency)
    step = {v.name: v.time_step for v in need.variables if v.time_step and v.name in methods}
    warnings = averaging_order(found, need, data, methods, step)
    for d in derived:  # what it is made from is told as well
        methods |= d.methods
        steps |= d.steps
        warnings += d.warnings
    return Timing(methods, periods, steps, warnings, from_means)


def _methods(need: Needs, data: xr.Dataset) -> dict[str, timemethod.Method]:
    """How each input with a time axis was sampled. A derived one is like what it is made from."""
    methods = {
        v.name: timemethod.resolve(v.name, data[v.name].attrs.get(timemethod.ATTR), v.time_method)
        for v in need.variables
        if canonical.TIME in data[v.name].dims
    }
    return methods | {
        n: timemethod.Method(data[n].attrs[timemethod.ATTR], DERIVED)
        for n in need.derived
        if timemethod.ATTR in data[n].attrs
    }


LONGEST_SINGLE_STEP = 3600.0
"""Seconds. A mean over at most this long is taken for a single model step, which is as good as an
instantaneous value, unless the stream says how long the model's step is (``time_step``, ADR 0058).
Files don't: where it is shorter, an hourly mean is an average of several steps, and passes without
a warning (ADR 0030)."""


def _step_seconds(data: xr.Dataset) -> np.ndarray | None:
    """How long each time step is, by the time bounds; None without bounds or steps."""
    if canonical.TIME_BOUNDS not in data or not data.sizes[canonical.TIME]:
        return None
    edges = as_seconds(np.asarray(data[canonical.TIME_BOUNDS].values))
    return edges[:, 1] - edges[:, 0]


def single_steps(need: Needs, data: xr.Dataset) -> dict[str, str]:
    """The inputs whose every value covers exactly one time step of the model, with that step, where
    the stream says how long it is (ADR 0058). A value can't cover less than a step: then one of the
    two is wrong."""
    found = _step_seconds(data)
    if found is None:
        return {}
    single, problems = {}, []
    for v in need.variables:
        if v.time_step is None or canonical.TIME not in data[v.name].dims:
            continue
        step = seconds(v.time_step, layer="model")
        if found.min() < step - 0.1:
            problems.append(
                f"{v.name}: stream {v.stream} has time_step {v.time_step}, and values over "
                f"{_duration(found.min(), found.min())}"
            )
        elif found.max() <= step + 0.1:
            single[v.name] = v.time_step
    if problems:
        raise MipwrightError(
            "model",
            f"{need.branded}: values over less than one time step of the model; time_step or the "
            "time bounds are wrong",
            tuple(problems),
        )
    return single


def means_for_extremes(
    need: Needs,
    data: xr.Dataset,
    spec: VariableSpec,
    methods: Mapping[str, timemethod.Method],
    single: Mapping[str, str],
) -> tuple[frozenset[str], tuple[str, ...]]:
    """The inputs that hold means and can still make this maximum or minimum, and what to note about
    it. The highest of some means is lower than the true maximum, with two exceptions. CMIP asks for
    the highest mean itself, over a length the spec gives (ADR 0057). Or each mean is a single time
    step of the model, so it is that step's maximum as well (ADR 0058)."""
    want = timemethod.output_method(spec.cell_methods)
    if want not in ("maximum", "minimum"):
        return frozenset(), ()
    means = sorted(n for n, m in methods.items() if m.method == "mean")
    if spec.extreme_of_means is None:
        good = [n for n in means if n in single]
        return frozenset(good), tuple(
            f"{n}: each mean is a single time step of the model (time_step {single[n]}), so it is "
            "the value of that step"
            for n in good
        )
    asked = f"this output is the {want} of means over {spec.extreme_of_means}"
    length = seconds(spec.extreme_of_means, layer="spec")
    found = _step_seconds(data)
    if means and (found is None or np.abs(found - length).max() > 0.1):
        has = "no time bounds" if found is None else _duration(found.min(), found.max())
        raise MipwrightError(
            "model",
            f"{need.branded}: {asked} (ADR 0057), and other means give another number; read a "
            "stream with means that long",
            tuple(f"{n}: {has}" for n in means),
        )
    return frozenset(means), (
        *(f"{n}: means over {spec.extreme_of_means}; {asked}" for n in means),
        *(
            f"{n}: the file doesn't say what each {want} is of; {asked}"
            for n, m in sorted(methods.items())
            if m.method == want
        ),
    )


def _duration(low: float, high: float) -> str:
    """``28 to 31 days``, for lengths in seconds.

    >>> _duration(3600.0, 3600.0), _duration(900.0, 900.0), _duration(28 * 86400.0, 31 * 86400.0)
    ('1 hour', '15 minutes', '28 to 31 days')
    """
    units = ((86400.0, "day"), (3600.0, "hour"), (60.0, "minute"))
    size, unit = next((u for u in units if high >= u[0]), (1.0, "second"))
    low, high = low / size, high / size
    span = f"{high:g}" if round(low, 4) == round(high, 4) else f"{low:g} to {high:g}"
    return f"{span} {unit}{'s' * (span != '1')}"


def averaging_order(
    found: Plugins,
    need: Needs,
    data: xr.Dataset,
    methods: Mapping[str, timemethod.Method],
    time_step: Mapping[str, str] | None = None,
) -> tuple[str, ...]:
    """Warnings where an operation that is not linear works on averages: the speed of the mean wind
    is not the mean speed (ADR 0030). Either the recipe averages inside the operation, or the
    model wrote the input as a mean, maximum, minimum or sum over more than a single step: the
    model's own where the stream says it (``time_step``), else an hour. Not refused: monthly means
    may be all there is."""
    lengths = _step_seconds(data)
    declared = time_step or {}
    limit = {
        n: seconds(declared[n], layer="model") if n in declared else LONGEST_SINGLE_STEP
        for n in methods
    }
    warnings = []
    over_time = _over_time(found, need)
    for use in non_linear_uses(need.recipe, found.operations):
        op = use.operation
        last = f"average last: time_mean({op}(...))"
        if use.averaged:
            names = ", ".join(use.averaged)
            made = found.operations[over_time[0]].time_method
            warnings.append(
                f"{op}: the recipe averages {names} before {op}, which is not "
                f"linear, so the result is not the mean of {op}; {last}"
                if made == "mean"
                else f"{op}: the recipe takes the time {made} of {names} before {op}, which is not "
                f"linear, so the result is not the time {made} of {op}; take it last: "
                f"{over_time[0]}({op}(...))"
            )
        if lengths is None:
            continue
        for method in sorted({m.method for m in methods.values()} - {"point"}):
            names = [
                n
                for n in use.inputs
                if n in methods and methods[n].method == method and lengths.max() > limit[n] + 0.1
            ]
            if not names:
                continue
            steps = sorted({declared[n] for n in names if n in declared})
            short = f"a single time step ({', '.join(steps)})" if steps else "an hour or less"
            instead = f"; if the model has means over {short}, {last}"
            warnings.append(
                f"{op}: in the files, each value of {', '.join(names)} is a time {method} over "
                f"{_duration(lengths.min(), lengths.max())}; {op} is not linear, so the "
                f"result is not the time {method} of {op}" + (instead if method == "mean" else "")
            )
    return tuple(warnings)


def check_steps(need: Needs, data: xr.Dataset) -> dict[str, str]:
    """Each input's time steps against its stream's declared frequency (ADR 0020): a step's
    length from the time bounds, else from the spacing of the times. A single time without
    bounds can't be measured and passes. Returns, per input, the frequency and its stream."""
    timed = [
        (v, v.frequency)
        for v in need.variables
        if v.frequency is not None and canonical.TIME in data[v.name].dims
    ]
    if not timed:
        return {}
    if canonical.TIME_BOUNDS in data:
        edges = as_seconds(np.asarray(data[canonical.TIME_BOUNDS].values))
        days = (edges[:, 1] - edges[:, 0]) / 86400.0
        measured = "time bounds"
    elif data.sizes[canonical.TIME] > 1:
        days = np.diff(as_seconds(np.asarray(data[canonical.TIME].values))) / 86400.0
        measured = "time spacing"
    else:
        return {v.name: f"{f} (stream {v.stream}; one time, not measured)" for v, f in timed}
    problems = []
    for v, frequency in timed:
        bad, allowed = unfit_steps(
            days, frequency, canonical.calendar(data), bounded=canonical.TIME_BOUNDS in data
        )
        if bad.size:
            found = ", ".join(f"{d:g}" for d in np.unique(np.round(bad, 4))[:3])
            problems.append(
                f"{v.name}: stream {v.stream} is {frequency} ({allowed}), "
                f"{bad.size} of {days.size} steps are not ({found} days)"
            )
    if problems:
        raise MipwrightError(
            "model",
            f"{need.branded}: time steps ({measured}) don't fit the declared frequency",
            tuple(problems),
        )
    return {v.name: f"{f} (stream {v.stream}, {measured})" for v, f in timed}


def check_frequency(found: Plugins, need: Needs, data: xr.Dataset, spec: VariableSpec) -> None:
    """Each input with a time axis comes at the output's ``frequency``, or the recipe takes it there
    with the operation that makes the output's time method: ``time_mean`` for a mean, ``time_max``
    for a maximum, ``time_min`` for a minimum (ADR 0039), ``take_snapshots`` for snapshots
    (ADR 0094). Finer inputs would otherwise reach the output step by step and fail only when
    finished; coarser ones can't make the output at all.
    Said here, before computing, with what to write instead. Outputs or streams without a known
    step length are left alone.

    The mean of daily maxima has the time axis, units and input method of a monthly maximum, so no
    later check would tell them apart. An output made of daily values also needs steps of one day
    (``check_daily``).
    """
    check_daily(need, data, spec)
    frequency = spec.frequency
    method = timemethod.last_method(spec.cell_methods)
    maker = {"maximum": "time_max", "minimum": "time_min", "mean": "time_mean", None: "time_mean"}
    if frequency in SNAPSHOTS:
        maker["point"] = "take_snapshots"
    right = maker.get(method)
    if over_time := _over_time(found, need):
        wrong = [op for op in over_time if found.operations[op].time_method != method]
        if method is not None and wrong:
            instead = (
                f"use {right}"
                if right
                else f"read a {frequency} stream of time method {method}, without {wrong[0]}"
            )
            raise MipwrightError(
                "recipe",
                f"{need.branded}: the output is a time {method} ({spec.cell_methods!r}); "
                f"{', '.join(wrong)} can't make it; {instead}",
            )
        return
    if frequency not in STEP_DAYS:
        return
    low, high = STEP_DAYS[frequency]
    finer, coarser = [], []
    for v in need.variables:
        if v.frequency not in STEP_DAYS or canonical.TIME not in data[v.name].dims:
            continue
        if v.frequency == frequency:
            continue
        if STEP_DAYS[v.frequency][1] < low:
            finer.append(f"{v.name}: stream {v.stream} is {v.frequency}")
        elif STEP_DAYS[v.frequency][0] > high:
            coarser.append(f"{v.name}: stream {v.stream} is {v.frequency}")
    if finer and need.step_before:
        raise MipwrightError(
            "recipe",
            f"{need.branded}: the output is {frequency}, its input comes more often; the "
            f"change is from one step to the next, so read a {frequency} stream",
            tuple(finer),
        )
    if finer and right is None:
        raise MipwrightError(
            "recipe",
            f"{need.branded}: the output is {frequency}, its input comes more often, and no "
            f"operation makes a time {method} ({spec.cell_methods!r}) from it; read a "
            f"{frequency} stream of time method {method}",
            tuple(finer),
        )
    if finer:
        said = {"time_mean": "average it", "take_snapshots": "pick the snapshots"}.get(
            str(right), f"take the {method}"
        )
        raise MipwrightError(
            "recipe",
            f"{need.branded}: the output is {frequency}, its input comes more often; "
            f"{said} in the recipe: "
            f"{right}({need.recipe.text})",
            tuple(finer),
        )
    if coarser:
        raise MipwrightError(
            "recipe",
            f"{need.branded}: the output is {frequency}, its input comes less often and can't "
            "make it; read a stream at the output's frequency or finer",
            tuple(coarser),
        )


def check_daily(need: Needs, data: xr.Dataset, spec: VariableSpec) -> None:
    """The mean of daily maxima (``time: maximum within days time: mean over days``) needs inputs
    whose steps are days. The mean of hourly maxima is lower, a monthly maximum is higher, and both
    have the right units, input method and time axis (ADR 0041)."""
    daily = timemethod.of_daily_values(spec.cell_methods)
    if daily is None or canonical.TIME_BOUNDS not in data:
        return
    edges = as_seconds(np.asarray(data[canonical.TIME_BOUNDS].values))
    days = (edges[:, 1] - edges[:, 0]) / 86400.0
    bad = days[np.abs(days - 1) > 1e-6]
    if bad.size:
        raise MipwrightError(
            "recipe",
            f"{need.branded}: the output is made of the {daily} of each day "
            f"({spec.cell_methods!r}), and the input's steps are not days, e.g. {bad[0]:.4g} days; "
            f"read a daily stream of time method {daily}",
        )


def _over_time(found: Plugins, need: Needs) -> list[str]:
    """The recipe's operations that make a new time axis (``time_mean``, ``time_max``), sorted."""
    return [op for op in need.recipe.operations if found.operations[op].resamples_time]


def over_time_summary(timing: Timing) -> dict[str, dict[str, Any]]:
    """The run record's (and diagnose's) account of a ``time_mean``, ``time_max`` or ``time_min``,
    under the operation's name, or under its text where each has time steps of its own
    (``averages``); empty without one."""
    made = {timing.periods.operation: timing.periods} if timing.periods else timing.averages
    return {
        name: {
            "to": periods.frequency,
            "periods": len(periods.steps),
            "input_steps": int(periods.weights.size),
            "from": _day(clock(periods.bounds[0, 0])),
            "until": _day(clock(periods.bounds[-1, 1])),
        }
        for name, periods in made.items()
    }


def compile_spec(found: Plugins, need: Needs) -> VariableSpec:
    """Stage spec: what CMIP asks for the output, with the horizontal kind of the grid's layout
    (as the model description declares it, so no file is read), and the model description's note.
    If its levels have a formula with fields, the streams give these, and no others."""
    spec = spec_on(found, need.branded, need.file_grid.layout, need.grid.levels)
    asked = {t.name for t in spec.term_fields}
    problems = [
        f"no recipe for {name}; it belongs on the stream: level_terms: {{{name}: ...}}"
        for name in sorted(asked - need.terms.keys())
    ]
    problems += [
        f"{name}: the output's levels have no such field"
        for name in sorted(need.terms.keys() - asked)
    ]
    if problems:
        raise MipwrightError(
            "model",
            f"{need.branded}: level_terms don't fit the formula of its levels",
            tuple(problems),
        )
    _check_depth(need, spec)
    _check_pressure(need, spec)
    return replace(spec, note=need.note.text) if need.note else spec


def _check_depth(need: Needs, spec: VariableSpec) -> None:
    """A recipe takes values at the depth the output is at (``at_depth``, ADR 0078), and its means
    go down to the depth the output's do (``depth_mean``, ADR 0085). An output at a pressure
    (``op20bar``) has no depth to compare with. The recipes of derived inputs count too."""
    taken = sorted({d for part in need.with_derived for d in depths_taken(part.recipe)})
    for axis in spec.axes:
        if axis.standard_name != "depth" or not isinstance(axis.value, float | int):
            continue
        if axis.bounds_values:
            _check_layer(need, axis)
        to_metres = conversion(axis.units or "m", "m", layer="recipe", what=f"{spec.name} depth")
        at = to_metres.scale * axis.value + to_metres.offset
        if wrong := [d for d in taken if not np.isclose(d, at, rtol=1e-6, atol=0)]:
            raise MipwrightError(
                "recipe",
                f"{need.branded}: the output is at {at:g} m, and the recipe takes the value at "
                f"{', '.join(f'{d:g} m' for d in wrong)}",
            )


def _check_pressure(need: Needs, spec: VariableSpec) -> None:
    """A recipe takes values at the pressure the output is at (``at_pressure``, ADR 0092). The
    recipes of derived inputs count too."""
    taken = sorted({p for part in need.with_derived for p in pressures_taken(part.recipe)})
    for axis in spec.axes:
        if axis.standard_name != "air_pressure" or not isinstance(axis.value, float | int):
            continue
        to_pascal = conversion(axis.units or "Pa", "Pa", layer="recipe", what=f"{spec.name} plev")
        at = to_pascal.scale * axis.value + to_pascal.offset
        if wrong := [p for p in taken if not np.isclose(p, at, rtol=1e-6, atol=0)]:
            raise MipwrightError(
                "recipe",
                f"{need.branded}: the output is at {at:g} Pa, and the recipe takes the value at "
                f"{', '.join(f'{p:g} Pa' for p in wrong)}",
            )


def _check_layer(need: Needs, axis: AxisSpec) -> None:
    """The output stands for the water down to a depth (``olayer300m``), and so do the means in its
    recipe and in those of its derived inputs."""
    to_metres = conversion(axis.units or "m", "m", layer="recipe", what=f"{axis.out_name} bounds")
    end = to_metres.scale * max(axis.bounds_values or ()) + to_metres.offset
    wrong = []
    for part in need.with_derived:
        for op in (DEPTH_MEAN.name, WEIGHTED_DEPTH_MEAN.name):
            if op in part.recipe.operations:
                means = depths_taken(part.recipe, op)
                wrong += [f"{d:g} m" for d in means if not np.isclose(d, end, rtol=1e-6, atol=0)]
                wrong += [] if means else ["the sea floor"]
    if wrong:
        raise MipwrightError(
            "recipe",
            f"{need.branded}: the output is a mean down to {end:g} m, and the recipe's goes to "
            f"{', '.join(dict.fromkeys(wrong))}",
        )


def spec_on(found: Plugins, branded: str, layout: str, levels: Mapping[str, str]) -> VariableSpec:
    """What CMIP asks for ``branded`` on a grid of this ``layout`` and these ``levels``."""
    horizontal = [
        k
        for k, kind in sorted(found.kinds.items())
        if tuple(kind.canonical_dims) == canonical.LAYOUT_DIMS[layout]
    ]
    if len(horizontal) != 1:
        raise MipwrightError(
            "plugin", f"{branded}: {len(horizontal)} kinds for the {layout} layout"
        )
    claims = {name: kind.claims for name, kind in found.kinds.items()}
    return mip.compile_variable(branded, horizontal=horizontal[0], kinds=claims, levels=levels)


def check_units(
    found: Plugins, need: Needs, data: xr.Dataset, spec: VariableSpec
) -> tuple[Unit, Conversion, list[str]]:
    """Stage units: the recipe's units from its inputs', convertible to the spec's; no values
    computed. Also the inputs whose scale is only assumed (``units.scale_assumption``). A result
    that can't convert is the recipe's to fix (a missing ``deaccumulate``), so ``[recipe]``."""
    inputs = sorted(need.recipe.inputs)
    units = derive_units(need.recipe, {n: data[n].attrs["units"] for n in inputs}, found.operations)
    assumed = [
        note
        for n in inputs
        if (note := scale_assumption(n, data[n].attrs["units"], data[n].attrs.get("units_source")))
    ] + [note for d in derived_in(data).values() for note in d.assumed]
    convert = conversion(to_cf(units), spec.units, layer="recipe", what=spec.out_name)
    _same_fraction(need.recipe, {n: data[n].attrs["units"] for n in inputs}, spec)
    return units, convert, assumed


def _same_fraction(recipe: Recipe, units: Mapping[str, str], spec: VariableSpec) -> None:
    """Refuse a mass fraction where CMIP asks for a mole fraction, or the other way round, if the
    recipe has no factor that could be the molar masses (ADR 0071)."""
    wanted = fraction(spec.units, spec.standard_name)
    other = {n: u for n, u in units.items() if fraction(u) not in ("", wanted)}
    if not wanted or not other or can_apply_factor(recipe):
        return
    ratio = "air / gas" if wanted == "mole" else "gas / air"
    raise MipwrightError(
        "recipe",
        f"{spec.out_name}: CMIP asks for a {wanted} fraction ({spec.units})",
        tuple(
            f"{n} is a {fraction(u)} fraction ({u}): multiply by the molar masses, {ratio}"
            for n, u in other.items()
        ),
    )


@dataclass(frozen=True)
class LevelTerm:
    """A field in the formula of an output's levels (``ps``), taken through the stages: ``data`` as
    it was read, ``value`` as its recipe makes it (ADR 0056)."""

    data: xr.Dataset
    timing: Timing
    value: xr.Dataset


def level_terms(
    runfile: RunFile,
    model: ModelDescription,
    found: Plugins,
    need: Needs,
    by_variable: Mapping[str, list[Path]],
    spec: VariableSpec,
) -> dict[str, LevelTerm]:
    """The fields in the formula of the output's levels, each by itself through the stages from read
    to evaluate, at the output's frequency and with its time method. Empty for other outputs."""
    made = {}
    for name, part in need.terms.items():
        with _about(f"level term {name}"):
            data = check_years(runfile, part, read_inputs(model, found, part, by_variable))
            timing = check_time(found, part, data, spec)
            value = evaluate(
                part.recipe,
                data,
                found.operations,
                canonical.LEVEL_TERM + name,
                spec.frequency,
                timing.periods,
            )
            if canonical.LEVEL in value[canonical.LEVEL_TERM + name].dims:
                raise MipwrightError("model", f"{part.recipe.text}: has levels itself")
            made[name] = LevelTerm(data, timing, value)
    return made


def finish_output(
    runfile: RunFile,
    found: Plugins,
    need: Needs,
    data: xr.Dataset,
    spec: VariableSpec,
    timing: Timing,
    terms: Mapping[str, LevelTerm] | None = None,
) -> Finished:
    """Stage finish: evaluate the recipe and finish the result; every check runs. ``timing`` is
    the time stage's result: its output periods are not worked out again. ``terms``: the fields in
    the formula of its levels (``level_terms``). A step from before the run, read for
    ``time_change``, is left out of the result."""
    result = evaluate(
        need.recipe,
        data,
        found.operations,
        spec.out_name,
        spec.frequency,
        timing.periods,
        region_cells(found, need, data, spec.region),
    )
    if need.step_before:
        result = cut_to_run(runfile, need, result)
    for name, term in (terms or {}).items():
        with _about(f"level term {name}"):
            result = _with_term(result, canonical.LEVEL_TERM + name, term.value, need.branded)
    return finish(result, spec, found.kinds)


def region_cells(found: Plugins, need: Needs, data: xr.Dataset, wanted: str) -> xr.DataArray | None:
    """Which cells of ``data`` are in the output's region ``wanted``, for a recipe with an operation
    ``over_region``; None for any other. A region without a cell is an error, not a sum of 0."""
    if not any(found.operations[op].over_region for op in need.recipe.operations):
        return None
    lat = data[canonical.LAT]
    inside = region.cells(wanted, np.asarray(lat.values, dtype="float64"))
    if not inside.any():
        raise MipwrightError(
            "recipe", f"{need.branded}: no cell has its centre in region {wanted!r}"
        )
    return xr.DataArray(inside, dims=lat.dims)


SAME_PLACE = 1e-3
"""Degrees: the most that the cells of a mask or of a field in the levels' formula may be off the
output's."""


def _elsewhere(field: xr.DataArray, result: xr.Dataset) -> list[str]:
    """How the dimensions and the cells of ``field`` differ from those of ``result``."""
    problems = []
    for dim in map(str, field.dims):
        if result.sizes.get(dim) != field.sizes[dim]:
            problems.append(f"{dim}: {field.sizes[dim]}, the output has {result.sizes.get(dim, 0)}")
    return problems or _other_places(field, result, "the output's")


def _other_places(
    field: xr.DataArray | xr.Dataset, result: xr.DataArray | xr.Dataset, whose: str
) -> list[str]:
    """How far the centres of the cells of ``field`` are from those of ``result`` (``whose``), one
    by one, if both say where they are."""
    problems = []
    for coord in (canonical.LAT, canonical.LON):
        if coord not in field.coords or coord not in result.coords:
            continue
        off = np.abs(field[coord].values.astype("f8") - result[coord].values.astype("f8"))
        if coord == canonical.LON:
            off = np.minimum(off % 360, 360 - off % 360)
        if off.max() > SAME_PLACE:
            problems.append(f"{coord}: up to {off.max():.3g} degrees off {whose} cells")
    return problems


def _with_term(result: xr.Dataset, name: str, term: xr.Dataset, branded: str) -> xr.Dataset:
    """``result`` with the field ``name`` of ``term``, put on it by position once both have the
    same times and cells. By value, xarray would leave out a cell whose centre differs in the
    last digit."""
    problems = _elsewhere(term[name], result)
    if not problems and canonical.TIME in term[name].dims:
        both = canonical.TIME_BOUNDS in term and canonical.TIME_BOUNDS in result
        time = canonical.TIME_BOUNDS if both else canonical.TIME
        differ = term[time].values != result[time].values
        if differ.any():
            first = int(np.argwhere(differ)[0][0])
            problems.append(
                f"time: step {first + 1} is {term[time].values[first]}, "
                f"the output's {result[time].values[first]}"
            )
    if problems:
        raise MipwrightError(
            "model", f"{branded}: not on the output's times and cells", tuple(problems)
        )
    return result.assign({name: term[name].variable})


def grid_files(found: Plugins, need: Needs) -> dict[str, list[Path]]:
    """The files that the providers of the output's grids say they read, for those that say it
    (``GridFiles``, ADR 0101)."""
    grids = {p.grid.name: p.grid for p in need.parts if p.grid.path}
    return {
        name: list(provider.files(grid))
        for name, grid in sorted(grids.items())
        if isinstance(provider := found.grids[grid.provider], GridFiles)
    }


def files_read(found: Plugins, need: Needs, by_variable: Mapping[str, list[Path]]) -> list[Path]:
    """Every file an output is made from. Of a grid whose provider doesn't say which it reads, the
    file or the folder at its path."""
    said = grid_files(found, need)
    grids = [
        path
        for p in need.parts
        if p.grid.path
        for path in said.get(p.grid.name, [Path(p.grid.path)])
    ]
    return list(dict.fromkeys([*_distinct(by_variable), *grids]))


def grid_identity(grid: Grid, spec: VariableSpec) -> GridIdentity:
    """What an output's file name and attributes say about its grid. For a global mean the label is
    that of a single cell, for a transport across latitudes that of its latitudes. Resolution and
    description stay those of the grid it is made from."""
    label = mip.active().output_label(spec.name, grid.label)
    return GridIdentity(label, grid.nominal_resolution, grid.description)


def output_files(
    runfile: RunFile, spec: VariableSpec, grid: GridIdentity, finished: xr.Dataset
) -> dict[Path, xr.Dataset]:
    """The files the ``finished`` output is written to, each with its part of the time."""
    return {
        runfile.output_root
        / mip.active().path(
            spec,
            runfile.identity,
            grid,
            time_range=time_range(piece, spec.frequency),
            version=runfile.version,
        ): piece
        for piece in split(finished, spec.out_name, spec.frequency)
    }


def _distinct(by_variable: Mapping[str, list[Path]]) -> list[Path]:
    """Every file once, in order: one file may hold several variables (ICON) and is read once."""
    return list(dict.fromkeys(f for files in by_variable.values() for f in files))


def _grid_only(geometry: Geometry, fields: Sequence[str]) -> xr.Dataset:
    """The grid's ``fields`` with the coordinates they need (bounds and corners included), and
    ``level_bounds`` as a variable, the way readers give it."""
    used = {d for f in fields for d in geometry.fields[f].dims} | {
        canonical.BOUND,
        canonical.VERTEX,
    }
    coords = geometry.coords.drop_vars(
        [n for n, v in geometry.coords.variables.items() if not set(v.dims) <= used]
    )
    coords = coords.drop_dims([d for d in coords.dims if d not in used])
    of_levels = [n for n in canonical.support(coords) if n.startswith("level_")]
    if canonical.LEVEL in used:
        coords = coords.reset_coords(of_levels)
    else:  # a term of the levels' formula that is one number
        coords = coords.drop_vars(of_levels)
    return coords.assign({f: geometry.fields[f].variable for f in fields})
