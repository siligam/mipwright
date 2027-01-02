"""Running a parsed recipe: units first (no data read), then the values.

``derive_units`` follows the expression with the inputs' units only, so a recipe whose result
can't become the spec's units is refused before anything is computed. ``evaluate`` computes the
result as a canonical dataset with one data variable, its ``units`` set to the derived ones.

Arithmetic: ``+`` and ``-`` need compatible units (the right side is converted to the left's);
``*`` and ``/`` combine them; a number is dimensionless (``x - 1`` with ``x`` in ``%`` takes away
100 %). Temperatures in ``degC`` are not added or subtracted: the difference of two is not a
temperature in ``degC``, and would get 273.15 too much in ``K``.

A recipe with ``time_mean`` (an operation that ``resamples_time``) needs the output's
frequency: ``time_periods`` works out the periods from the input's time bounds alone (cheap,
every refusal before any value is computed), and the result carries their time bounds.

>>> from mipwright.recipe import parse
>>> from mipwright.recipe.operations import BUILTIN
>>> r = parse("deaccumulate(tisr - tsr)", {"tisr", "tsr"}, BUILTIN)
>>> to_cf(derive_units(r, {"tisr": "J m-2", "tsr": "J m-2"}, BUILTIN))
'J m-2 s-1'
>>> wrong = parse("tisr + `2t`", {"tisr", "2t"}, BUILTIN)
>>> derive_units(wrong, {"tisr": "J m-2", "2t": "K"}, BUILTIN)
Traceback (most recent call last):
...
mipwright.errors.MipwrightError: [recipe] 'tisr + `2t`': 1 problem
  - tisr + `2t`: can't add 'K' to 'J m-2'
"""

import ast
from collections.abc import Mapping

import numpy as np
import xarray as xr

from mipwright import canonical
from mipwright.errors import MipwrightError
from mipwright.recipe import Operation, Recipe, _source
from mipwright.recipe.timemean import Periods, instants, periods
from mipwright.units import Unit, conversion, is_offset_temperature, parse, to_cf

_ONE = parse("1", layer="recipe")
ACCUMULATED = canonical.ACCUMULATED


def derive_units(
    recipe: Recipe, inputs: Mapping[str, str], operations: Mapping[str, Operation]
) -> Unit:
    """The result's units from the inputs' CF units; every problem at once."""
    problems: list[str] = []
    result = _units(recipe.tree.body, recipe, inputs, operations, problems)
    if problems or result is None:
        unique = list(dict.fromkeys(problems))
        n = len(unique)
        raise MipwrightError(
            "recipe", f"{recipe.text!r}: {n} problem{'s' * (n != 1)}", tuple(unique)
        )
    return result


def time_periods(
    recipe: Recipe,
    data: xr.Dataset,
    operations: Mapping[str, Operation],
    frequency: str | None,
) -> Periods | None:
    """The output periods of a recipe with an operation over time (``time_mean``, ``time_max``),
    from the inputs' time bounds and the output's ``frequency``; None without one. Reads no data
    values."""
    over_time = [op for op in recipe.operations if operations[op].resamples_time]
    if not over_time:
        return None
    op, method = over_time[0], operations[over_time[0]].time_method
    what = ", ".join(recipe.inputs)
    if method == "point":
        if canonical.TIME_BOUNDS in data:
            raise MipwrightError(
                "recipe", f"{op}({what}): the input has time bounds, so it is no snapshots"
            )
        if not frequency:
            raise MipwrightError("recipe", f"{op}({what}): no output frequency to go to")
        return instants(data[canonical.TIME], frequency, what, op)
    if canonical.TIME_BOUNDS not in data:
        raise MipwrightError(
            "recipe",
            f"{op}({what}): the input has no time bounds, so which steps make each "
            f"period is unknown (instantaneous samples don't make a time {method}, ADR 0022)",
        )
    if not frequency:
        raise MipwrightError("recipe", f"{op}({what}): no output frequency to go to")
    return periods(data[canonical.TIME_BOUNDS], frequency, what, op)


def steps_follow(recipe: Recipe, data: xr.Dataset, operations: Mapping[str, Operation]) -> None:
    """For a recipe with an operation that needs the ``step_before`` (``time_change``): each time
    step starts where the one before it ends, by the time bounds. Reads no data values."""
    changes = [op for op in recipe.operations if operations[op].step_before]
    if not changes:
        return
    where = f"{changes[0]}({', '.join(recipe.inputs)})"
    if canonical.TIME_BOUNDS not in data:
        raise MipwrightError(
            "recipe",
            f"{where}: the input has no time bounds; it takes means, not instantaneous values",
        )
    bounds = data[canonical.TIME_BOUNDS].values
    gaps = [
        f"{canonical.timestamp(end)} to {canonical.timestamp(start)}"
        for end, start in zip(bounds[:-1, 1], bounds[1:, 0], strict=True)
        if end != start
    ]
    if gaps:
        raise MipwrightError(
            "recipe",
            f"{where}: the time steps don't follow each other, so the one before is another one",
            (*gaps[:3], *([f"and {len(gaps) - 3} more"] if len(gaps) > 3 else [])),
        )


def evaluate(
    recipe: Recipe,
    data: xr.Dataset,
    operations: Mapping[str, Operation],
    name: str,
    frequency: str | None = None,
    known: Periods | None = None,
    inside: xr.DataArray | None = None,
) -> xr.Dataset:
    """The recipe's result on canonical ``data``, as a canonical dataset whose one data
    variable is ``name``. Coordinates and support variables (bounds, cell corners) are
    kept, those of the levels only if the result has levels; a recipe with ``time_mean`` gets the
    time bounds of the output ``frequency``, one with ``layer_mean`` the edges as level bounds.
    ``known``: its ``time_periods``, when they are worked out already. ``inside``: the cells of the
    output's region, for an operation ``over_region``."""
    canonical.require(data, "the reader")
    units = derive_units(recipe, {n: data[n].attrs["units"] for n in recipe.inputs}, operations)
    steps_follow(recipe, data, operations)
    found = known or time_periods(recipe, data, operations, frequency)
    with xr.set_options(keep_attrs=True):
        value = _value(recipe.tree.body, recipe, data, operations, found, inside)
    if not isinstance(value, xr.DataArray):
        raise MipwrightError("recipe", f"{recipe.text!r}: the result is a number, not data")
    # a copy: a recipe that is one input's name returns that input, whose attributes the run
    # record still reads
    value = value.copy(deep=False).rename(name)
    value.attrs = {"units": to_cf(units)}
    keep = [
        v
        for v in canonical.support(data)
        if set(data[v].dims) - canonical.HELPER_DIMS <= set(value.dims)
        # with new time steps, what has the input's (its bounds, a surface pressure) doesn't fit
        and not (found and canonical.TIME in data[v].dims)
        # nor does what has the input's levels, if an operation made others (layer_integrals)
        and not (canonical.LEVEL in data[v].dims and _other_levels(value, data))
    ]
    support = {v: data[v] for v in keep}
    if found and canonical.TIME_BOUNDS in data:  # snapshots have none
        support[canonical.TIME_BOUNDS] = xr.DataArray(
            found.bounds,
            dims=(canonical.TIME, canonical.BOUND),
            coords={canonical.TIME: value[canonical.TIME]},
        )
    in_layers = canonical.LEVEL in value.dims and not canonical.on_edges(value)
    if canonical.on_edges(data) and in_layers and not _other_levels(value, data):
        edges = canonical.as_float64(data[canonical.LEVEL].values)
        support[canonical.LEVEL_BOUNDS] = xr.DataArray(
            np.stack([edges[:-1], edges[1:]], axis=1),
            dims=(canonical.LEVEL, canonical.BOUND),
            coords={canonical.LEVEL: value[canonical.LEVEL]},
        )
    out = xr.Dataset({name: value, **support})
    if canonical.LEVEL in out.dims:
        return out
    # a term of the levels' formula can be one number, whose dimensions fit any result; the result
    # itself can be a term too, such as the surface pressure
    of_levels = [v for v in canonical.support(out) if v.startswith("level_") and v != name]
    return out.drop_vars(of_levels)


def _name(node: ast.Name, recipe: Recipe) -> str:
    return recipe.names.get(node.id, node.id)


def _keywords(node: ast.Call) -> dict[str, object]:
    return {str(k.arg): k.value.value for k in node.keywords if isinstance(k.value, ast.Constant)}


def _units(
    node: ast.expr,
    recipe: Recipe,
    inputs: Mapping[str, str],
    operations: Mapping[str, Operation],
    problems: list[str],
) -> Unit | None:
    def walk(child: ast.expr) -> Unit | None:
        return _units(child, recipe, inputs, operations, problems)

    text = _text(node, recipe)
    match node:
        case ast.Name():
            name = _name(node, recipe)
            try:
                return parse(inputs[name], layer="recipe", what=name)
            except MipwrightError as err:
                problems.append(err.message)
                return None
        case ast.Constant():
            return _ONE
        case ast.UnaryOp(operand=operand):
            return walk(operand)
        case ast.BinOp(op=op, left=left, right=right):
            a, b = walk(left), walk(right)
            if a is None or b is None:
                return None
            if isinstance(op, ast.Mult):
                return a * b
            if isinstance(op, ast.Div):
                return a / b
            if a.dimensionality != b.dimensionality:
                verb = "add" if isinstance(op, ast.Add) else "subtract"
                problems.append(f"{text}: can't {verb} {to_cf(b)!r} to {to_cf(a)!r}")
                return None
            if is_offset_temperature(a) or is_offset_temperature(b):
                verb = "add" if isinstance(op, ast.Add) else "subtract"
                problems.append(
                    f"{text}: can't {verb} temperatures in {to_cf(a)!r} and {to_cf(b)!r}: the "
                    "result would not be a temperature on that scale; it takes both in K"
                )
                return None
            try:
                conversion(to_cf(b), to_cf(a), layer="recipe")
            except MipwrightError as err:
                problems.append(f"{text}: {err.message}")
                return None
            return a
        case ast.Call(func=ast.Name(id=func), args=args):
            found = [walk(arg) for arg in args]
            if any(u is None for u in found):
                return None
            try:
                return operations[func].units(*found, **_keywords(node))
            except MipwrightError as err:
                problems.append(f"{text}: {err.message}")
                return None
    problems.append(f"not allowed in a recipe: {text!r}")
    return None


def _value(
    node: ast.expr,
    recipe: Recipe,
    data: xr.Dataset,
    operations: Mapping[str, Operation],
    found: Periods | None = None,
    inside: xr.DataArray | None = None,
) -> xr.DataArray | float:
    def walk(child: ast.expr) -> xr.DataArray | float:
        return _value(child, recipe, data, operations, found, inside)

    match node:
        case ast.Name():
            return data[_name(node, recipe)]
        case ast.Constant(value=int() | float() as number):
            return float(number)
        case ast.UnaryOp(operand=operand):
            return -walk(operand)
        case ast.BinOp(op=op, left=left, right=right):
            a, b = walk(left), walk(right)
            _same_levels(a, b, _text(node, recipe))
            if isinstance(op, ast.Mult | ast.Div):
                period = _accumulation(a, b, op, _text(node, recipe))
                out = a * b if isinstance(op, ast.Mult) else _divide(a, b)
                if isinstance(out, xr.DataArray):
                    out.attrs.pop(ACCUMULATED, None)
                    if period:
                        out.attrs[ACCUMULATED] = period
                return out
            _same_accumulation(a, b, _text(node, recipe))
            ua = to_cf(_units(left, recipe, _input_units(data), operations, []) or _ONE)
            ub = to_cf(_units(right, recipe, _input_units(data), operations, []) or _ONE)
            if ua != ub:
                convert = conversion(ub, ua, layer="recipe")
                if isinstance(b, xr.DataArray):
                    b = convert.apply(b)
                else:  # a number: 1 is 100 %
                    b = b * convert.scale + convert.offset
            return a + b if isinstance(op, ast.Add) else a - b
        case ast.Call(func=ast.Name(id=func), args=args):
            op = operations[func]
            values: list[object] = []
            for arg in args:
                value = walk(arg)
                if isinstance(value, xr.DataArray):  # arithmetic keeps the left side's units
                    units = _units(arg, recipe, _input_units(data), operations, []) or _ONE
                    value = value.assign_attrs(units=to_cf(units))
                values.append(value)
            if op.resamples_time:
                values.append(found)
            if op.layer_bounds:
                values.append(_layer_bounds(data, _text(node, recipe)))
            if op.follows_paths:
                values.append(_paths(data, _text(node, recipe)))
            if op.moves_cells:
                values.append(_moves(data, _text(node, recipe)))
            if op.over_region:
                if inside is None:
                    raise MipwrightError(
                        "recipe", f"{_text(node, recipe)}: there is no output region here to go by"
                    )
                values.append(inside)
            return op.function(*values, **_keywords(node))
    raise MipwrightError("recipe", f"not allowed in a recipe: {_text(node, recipe)!r}")


def _layer_bounds(data: xr.Dataset, text: str) -> xr.DataArray:
    """Where the layers of ``data`` begin and end, for an operation that needs it."""
    if canonical.on_edges(data):
        raise MipwrightError(
            "recipe",
            f"{text}: the input is at the edges of the layers, not in them; layer_mean gives a "
            "value for each layer",
        )
    if canonical.LEVEL_BOUNDS not in data:
        raise MipwrightError(
            "recipe",
            f"{text}: the input has no {canonical.LEVEL_BOUNDS}, so where its layers begin and end "
            "is unknown",
        )
    return data[canonical.LEVEL_BOUNDS]


def _paths(data: xr.Dataset, text: str) -> xr.Dataset:
    """What the grid of ``data`` says about latitudes and basins: its paths, the openings between
    the basins, the place of its cells. The operation refuses what it needs and doesn't get."""
    given = [n for parts in canonical.ACROSS for n in parts if n in data]
    if not given:
        raise MipwrightError(
            "recipe",
            f"{text}: the data comes without paths across the latitudes; a grid provider makes "
            "them (Geometry.paths)",
        )
    # by name: a selection has only its own dimensions' coordinates, and cells have no latitudes
    both = (canonical.PATH_LATITUDE, canonical.PATH_BASIN)
    names = {n: data[n].variable for n in both if n in data.coords}
    return data[given].reset_coords(drop=True).assign_coords(names)


def _moves(data: xr.Dataset, text: str) -> xr.Dataset:
    """Which cells of ``data`` go where on the grid that its values are moved to."""
    if any(n not in data for n in canonical.MOVE_PARTS):
        raise MipwrightError(
            "recipe",
            f"{text}: the data comes without the cells of another grid; a grid provider says which "
            "go where (Geometry.moves)",
        )
    both = {n: data[n].variable for n in (canonical.MOVE_LAT, canonical.MOVE_LON)}
    parts = {n: data[n].variable for n in canonical.MOVE_PARTS}
    return xr.Dataset(parts, coords=both)


def _divide(a: xr.DataArray | float, b: xr.DataArray | float) -> xr.DataArray | float:
    """``a / b``; 0/0 is missing without numpy's warning, such as a mean over the ice where there
    is none. Any other number divided by 0 stays infinite, so that it is found in the file."""
    if isinstance(b, xr.DataArray):
        b = b.where((a != 0) | (b != 0))
    return a / b


def _input_units(data: xr.Dataset) -> dict[str, str]:
    return {str(n): str(data[n].attrs.get("units", "")) for n in data.data_vars}


def _accumulation(
    a: xr.DataArray | float, b: xr.DataArray | float, op: ast.operator, text: str
) -> str | None:
    """The period a product or quotient is still summed over: the one field's that is. The
    quotient of two sums over the same period is a ratio, no longer a sum."""
    pa, pb = (x.attrs.get(ACCUMULATED) if isinstance(x, xr.DataArray) else None for x in (a, b))
    if isinstance(op, ast.Div) and pa == pb:
        return None
    if pb and (pa or isinstance(op, ast.Div)):
        raise MipwrightError(
            "recipe",
            f"{text}: a sum over {pb} can't be combined like this; deaccumulate it first",
        )
    return pa or pb


def _same_accumulation(a: xr.DataArray | float, b: xr.DataArray | float, text: str) -> None:
    """Fields summed over different periods can't be added: say so instead of mixing them."""
    if isinstance(a, xr.DataArray) and isinstance(b, xr.DataArray):
        pa, pb = a.attrs.get(ACCUMULATED), b.attrs.get(ACCUMULATED)
        if pa != pb:
            raise MipwrightError(
                "recipe", f"{text}: accumulated over {pa or 'nothing'} and {pb or 'nothing'}"
            )


def _other_levels(value: xr.DataArray, data: xr.Dataset) -> bool:
    """Whether the levels of ``value`` are of another kind than those of ``data``."""
    if canonical.LEVEL not in value.coords or canonical.LEVEL not in data.coords:
        return False
    return value[canonical.LEVEL].attrs.get("level_kind") != data[canonical.LEVEL].attrs.get(
        "level_kind"
    )


def _same_levels(a: xr.DataArray | float, b: xr.DataArray | float, text: str) -> None:
    """Values at the edges of the layers don't go with values in them, nor the sums in thick layers
    (``layer_integrals``) with the model's own. xarray would keep the depths that both have, which
    are none, and the result would be empty."""
    both = [x for x in (a, b) if isinstance(x, xr.DataArray) and canonical.LEVEL in x.dims]
    if len({canonical.on_edges(x) for x in both}) == 2:
        raise MipwrightError(
            "recipe",
            f"{text}: one side is at the edges of the layers, the other in them; layer_mean brings "
            "the first into the layers",
        )
    kinds = {str(k) for x in both if (k := x[canonical.LEVEL].attrs.get("level_kind"))}
    if len(kinds) == 2:
        raise MipwrightError(
            "recipe", f"{text}: the two sides have different levels: {' and '.join(sorted(kinds))}"
        )


def _text(node: ast.expr, recipe: Recipe) -> str:
    return _source(node, recipe.names)
