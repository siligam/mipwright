"""The built-in recipe operations, registered under ``mipwright.operations`` like any plugin's.

- ``deaccumulate(x)``: a field summed over each model step, as a rate: divided by the
  accumulation period in seconds, which the model description gives (``accumulated: 1h``) and
  the reader puts on the data; ``period="6h"`` overrides it for one recipe. Units gain ``s-1``.
- ``scale(x, factor=12.011, units="g mol-1")``: multiply by a number that has units (a molar
  mass); a plain number needs no operation (``x * 1000``).
- ``time_mean(x)``: the mean over each period of the output's frequency (a month for ``mon``),
  weighted by step length, with new time bounds (``recipe.timemean``, ADR 0017). The period is
  the output's, not written in the recipe. Units unchanged.
- ``weighted_time_mean(x, weight)``: like ``time_mean``, with each step also weighted by
  ``weight``, such as the ice of each day. Steps of weight 0 don't count (ADR 0074).
- ``time_max(x)``, ``time_min(x)``: the highest or lowest value in each period, from input that
  holds maxima or minima already (ADR 0039). Otherwise like ``time_mean``.
- ``take_snapshots(x)``: the snapshots at the output's frequency, from more frequent ones
  (ADR 0094).
- ``time_change(x)``: each time step less the one before it (ADR 0072). The first step has none
  before it and is missing; a run reads one step more, so that it isn't its own first. Units
  unchanged.
- ``surface_layer(x)``: the model's uppermost ocean layer of depth-level data, as it is: no
  interpolation to a depth, no integral (ADR 0018). The level dimension goes. Units unchanged.
- ``layer_mean(x)``: values at the edges of the ocean's layers (``level_at: edges``) to one in each
  layer, the mean of its upper and lower edge; missing if one of them is (ADR 0062). The levels
  become the mid-points, with the edges as bounds. Units unchanged.
- ``at_depth(x, depth=100)``: the value at a depth in metres, linear in depth between the level
  above and the one below, in the layers or at their edges (ADR 0078). Missing if a level it needs
  is, refused outside the levels. The level dimension goes. Units unchanged.
- ``weighted_depth_mean(x, weight, thickness, depth=100)``: the mean from the surface down to a
  depth in metres, each layer weighted by ``weight`` times its thickness; a weight below 0 counts
  as 0 (ADR 0080). The depth is an edge between two layers. The level dimension goes. Units
  unchanged.
- ``layer_integrals(x, thickness, edges="300 700 2000")``: the sum over the layers, each times its
  thickness, in each of the thicker layers between these depths in metres (ADR 0100). The levels
  become the depths where those begin. Units gain those of the thickness.
- ``above_surface(x, surface_pressure)``: pressure-level data where there is air; missing where
  the level's pressure is higher than the surface pressure, so below the ground (ADR 0025).
  Units unchanged.
- ``global_mean(x, area)``: the mean over all cells, weighted by their area: one value per step
  (and level). ``x - global_mean(x, area)`` takes it out (ADR 0038). Units unchanged.
- ``zonal_mean(x)``: the mean around each circle of latitude of a regular grid, so the longitudes go
  (ADR 0093). Missing values are left out. Units unchanged.
- ``region_sum(x, area)``: the sum over the cells of the output's region, such as a hemisphere,
  each times its area (ADR 0091). The recipe doesn't say the region. Units gain those of ``area``.
- ``at_least(x, limit=15, units="%")``: 1 where ``x`` is the limit or more, 0 where it is less
  (ADR 0091). The result has no units.
- ``across_latitudes(eastward, northward)``: how much a flow carries northward across each latitude
  of the grid's paths, in each ocean basin (ADR 0086). It takes a flow summed over the depth, in
  geographic directions. The cells go, latitudes and basins come. Units gain ``m``.
- ``overturning(eastward, northward, thickness)``: minus what flows northward across each latitude
  between the sea floor and each level, in each ocean basin (ADR 0087). Units gain ``m`` twice.
- ``through_openings(eastward, northward, thickness)``: what flows into each basin through its
  openings to other basins north of each latitude, in classes of density (ADR 0090). The flow is
  summed over the depth, and split by the thickness of each class. Units gain ``m``.
- ``overturning_by_density(inflow, openings)``: like ``overturning``, in classes of density: from
  the flow into each cell, summed over all cells north of a latitude, less what came in through the
  openings (ADR 0090). Units unchanged.
- ``regrid_mean(x)``, ``regrid_maximum(x)``, ``regrid_direction(x)``: the values on the cells of
  another grid (ADR 0098): the mean of the cells that go to one, the highest of them, or for a
  direction in degrees the direction of their mean vector. Units unchanged.
- ``direction(sine, cosine)``: the direction in degrees, 0 to 360, from the means of its sine and
  its cosine (ADR 0098).
- ``wind_speed``, ``relative_humidity``, ``specific_humidity``: see ``recipe.air`` (ADR 0026).

>>> import xarray as xr
>>> ssrd = xr.DataArray([3600.0, 7200.0], attrs={"units": "J m-2", "accumulated": "1h"})
>>> deaccumulate(ssrd).values.tolist()
[1.0, 2.0]
>>> from mipwright.units import to_cf
>>> to_cf(DEACCUMULATE.units(parse("J m-2", layer="recipe")))
'J m-2 s-1'
>>> seconds("6h"), seconds("1d"), seconds("900s")
(21600.0, 86400.0, 900.0)
>>> depth = {"units": "m", "positive": "down", "level_kind": "depth"}
>>> level = xr.DataArray([5.0, 15.0], dims="level", attrs=depth)
>>> dfe = xr.DataArray([[0.4, 0.6]], dims=("cell", "level"), coords={"level": level})
>>> surface_layer(dfe).values.tolist()
[0.4]
>>> level = xr.DataArray([0.0, 10.0, 30.0], dims="level", attrs=depth | {"level_at": "edges"})
>>> w = xr.DataArray([[0.0, 2.0, 1.0]], dims=("cell", "level"), coords={"level": level})
>>> layer_mean(w).values.tolist(), layer_mean(w)["level"].values.tolist()
([[1.0, 1.5]], [5.0, 20.0])
>>> at_depth(w, depth=10).values.tolist(), at_depth(w, depth=25).values.tolist()
([2.0], [1.25])
>>> pressure = {"units": "hPa", "positive": "down", "level_kind": "pressure"}
>>> level = xr.DataArray([925.0, 500.0], dims="level", attrs=pressure)
>>> ta = xr.DataArray([[280.0, 250.0]], dims=("cell", "level"), coords={"level": level})
>>> sp = xr.DataArray([85000.0], dims="cell", attrs={"units": "Pa"})
>>> above_surface(ta, sp).values.tolist()
[[nan, 250.0]]
>>> ssh = xr.DataArray([[1.0, 2.0, float("nan")]], dims=("time", "cell"))
>>> wind = xr.DataArray([[4.0, 6.0], [1.0, np.nan]], {"lat": [-45.0, 45.0], "lon": [0.0, 180.0]})
>>> zonal_mean(wind).values.tolist()
[5.0, 1.0]
>>> area = xr.DataArray([3.0, 1.0, 5.0], dims="cell", attrs={"units": "m2"})
>>> global_mean(ssh, area).values.tolist()
[1.25]
>>> region_sum(ssh, area, xr.DataArray([False, True, True], dims="cell")).values.tolist()
[2.0]
>>> ice = xr.DataArray([0.1, 0.15, 0.9], dims="cell", attrs={"units": "1"})
>>> at_least(ice, limit=15, units="%").values.tolist()
[0.0, 1.0, 1.0]
"""

import ast
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from itertools import pairwise

import numpy as np
import xarray as xr

from mipwright import canonical
from mipwright.errors import MipwrightError
from mipwright.recipe import Operation, Recipe
from mipwright.recipe.air import RELATIVE_HUMIDITY, SPECIFIC_HUMIDITY, WIND_SPEED
from mipwright.recipe.timemean import Periods, extreme, mean, picked, weighted_mean
from mipwright.units import Unit, conversion, is_offset_temperature, parse, seconds, to_cf


def deaccumulate(x: xr.DataArray, period: str | None = None) -> xr.DataArray:
    """``x`` divided by its accumulation period; the result is no longer accumulated."""
    period = period or x.attrs.get(canonical.ACCUMULATED)
    if not period:
        raise MipwrightError(
            "recipe",
            f"deaccumulate({x.name or 'expression'}): not accumulated; the model description "
            "gives no accumulation period (accumulated: 1h) and the recipe no period=",
        )
    out = x / seconds(str(period))
    out.attrs = {k: v for k, v in x.attrs.items() if k != canonical.ACCUMULATED}
    return out


def _deaccumulate_units(x: Unit, period: str | None = None) -> Unit:
    if period is not None:
        seconds(period)  # refuse a bad period before reading data
    return x / parse("s", layer="recipe")


def scale(x: xr.DataArray, factor: float = 1.0, units: str = "1") -> xr.DataArray:
    """``x`` times ``factor``; its units gain ``units``."""
    return x * float(factor)


def _scale_units(x: Unit, factor: float = 1.0, units: str = "1") -> Unit:
    if isinstance(factor, bool) or not isinstance(factor, int | float):
        raise MipwrightError("recipe", f"scale factor must be a number, got {factor!r}")
    return x * parse(str(units), layer="recipe")


def time_mean(x: xr.DataArray, periods: Periods) -> xr.DataArray:
    """``x`` averaged over each of ``periods`` (evaluate passes them)."""
    return mean(x, periods)


def weighted_time_mean(x: xr.DataArray, weight: xr.DataArray, periods: Periods) -> xr.DataArray:
    """``x`` averaged over each of ``periods``, each step weighted by ``weight`` as well as its
    length (evaluate passes the periods)."""
    return weighted_mean(x, weight, periods)


def _weighted_time_mean_units(x: Unit, weight: Unit) -> Unit:
    return x


def time_max(x: xr.DataArray, periods: Periods) -> xr.DataArray:
    """The highest value of ``x`` in each of ``periods`` (evaluate passes them)."""
    return extreme(x, periods, "max")


def time_min(x: xr.DataArray, periods: Periods) -> xr.DataArray:
    """The lowest value of ``x`` in each of ``periods`` (evaluate passes them)."""
    return extreme(x, periods, "min")


def _over_time_units(x: Unit) -> Unit:
    return x


def take_snapshots(x: xr.DataArray, periods: Periods) -> xr.DataArray:
    """The snapshots of ``x`` that the output has, from more frequent ones (ADR 0094)."""
    return picked(x, periods)


def time_change(x: xr.DataArray) -> xr.DataArray:
    """``x`` less ``x`` one time step earlier; the first step is missing. That the steps follow each
    other without a gap is looked at before (``evaluate.steps_follow``)."""
    what = f"time_change({x.name or 'expression'})"
    if period := x.attrs.get(canonical.ACCUMULATED):
        raise MipwrightError("recipe", f"{what}: accumulated over {period}; deaccumulate it first")
    if canonical.TIME not in x.dims:
        raise MipwrightError("recipe", f"{what}: the input has no time steps")
    out = x - x.shift({canonical.TIME: 1})
    out.attrs = dict(x.attrs)
    return out


def _time_change_units(x: Unit) -> Unit:
    if is_offset_temperature(x):
        raise MipwrightError(
            "recipe",
            f"the change of a temperature in {to_cf(x)!r} would not be one on that scale; it takes "
            "it in K",
        )
    return x


def surface_layer(x: xr.DataArray) -> xr.DataArray:
    """``x`` on its uppermost depth level, without the level dimension. Reads the level
    coordinate only: the shallowest depth, whichever way the levels are stored."""
    level = x.coords.get(canonical.LEVEL)
    if level is None or canonical.LEVEL not in x.dims:
        raise MipwrightError("recipe", f"surface_layer({x.name}): the input has no levels")
    kind = level.attrs.get("level_kind")
    if kind != "depth":
        raise MipwrightError(
            "recipe",
            f"surface_layer({x.name}): needs depth levels; the input's level_kind is {kind!r}",
        )
    if canonical.on_edges(x):
        raise MipwrightError(
            "recipe",
            f"surface_layer({x.name}): the input is at the edges of the layers, not in them; "
            "layer_mean gives a value for each layer",
        )
    depth = level.values if level.attrs.get("positive") == "down" else -level.values
    return x.isel({canonical.LEVEL: int(depth.argmin())}, drop=True)


def _surface_layer_units(x: Unit) -> Unit:
    return x


def deepest_layer(x: xr.DataArray) -> xr.DataArray:
    """``x`` in the deepest layer that has a value, for each cell and step, without the level
    dimension: the water next to the sea floor (ADR 0085). A column without values is missing.
    Whichever way the levels are stored."""
    what = f"deepest_layer({x.name or 'expression'})"
    _needs_layers(x, what)
    level = x[canonical.LEVEL]
    down = 1.0 if level.attrs.get("positive") == "down" else -1.0
    depth = xr.DataArray(down * canonical.as_float64(level.values), dims=canonical.LEVEL)
    values = x.drop_vars(canonical.LEVEL)
    there = values.notnull()
    # -inf, not missing: a column without values then has no layer at that depth
    deepest = depth.where(there, -np.inf).max(canonical.LEVEL)
    out = values.where(there & (depth == deepest)).sum(canonical.LEVEL, min_count=1)
    out.attrs = dict(x.attrs)
    return out.transpose(*(d for d in x.dims if d != canonical.LEVEL)).rename(x.name)


def _deepest_layer_units(x: Unit) -> Unit:
    return x


def _needs_layers(x: xr.DataArray, what: str) -> None:
    """Refuse a field that isn't in layers of depth."""
    if canonical.LEVEL not in x.dims or canonical.LEVEL not in x.coords:
        raise MipwrightError("recipe", f"{what}: the input has no levels")
    if (kind := x[canonical.LEVEL].attrs.get("level_kind")) != "depth":
        raise MipwrightError(
            "recipe", f"{what}: needs depth levels; the input's level_kind is {kind!r}"
        )
    if canonical.on_edges(x):
        raise MipwrightError(
            "recipe",
            f"{what}: the input is at the edges of the layers, not in them; layer_mean gives a "
            "value for each layer",
        )


def layer_mean(x: xr.DataArray) -> xr.DataArray:
    """``x`` in each layer: the mean of its values at the layer's two edges, missing where either
    is. ``evaluate`` adds the layers' bounds, which are the edges."""
    what = f"layer_mean({x.name or 'expression'})"
    if canonical.LEVEL not in x.dims:
        raise MipwrightError("recipe", f"{what}: the input has no levels")
    if not canonical.on_edges(x):
        raise MipwrightError(
            "recipe",
            f"{what}: the input is in the layers already, not at their edges (the reader says "
            f"{canonical.LEVEL_AT}: {canonical.EDGES} for those)",
        )
    level = x[canonical.LEVEL]
    kind = level.attrs.get("level_kind")
    if kind != "depth":
        raise MipwrightError(
            "recipe", f"{what}: needs depth levels; the input's level_kind is {kind!r}"
        )
    if level.size < 2:
        raise MipwrightError("recipe", f"{what}: one edge doesn't make a layer")
    edges = canonical.as_float64(level.values)
    attrs = {k: v for k, v in level.attrs.items() if k != canonical.LEVEL_AT}
    middle = xr.Variable(canonical.LEVEL, (edges[:-1] + edges[1:]) / 2, attrs)
    # without the coordinate: xarray would line the two up by their depths, which all differ
    values = x.drop_vars(canonical.LEVEL)
    first = values.isel({canonical.LEVEL: slice(None, -1)})
    second = values.isel({canonical.LEVEL: slice(1, None)})
    out = (first + second) / 2
    out.attrs = dict(x.attrs)
    return out.assign_coords({canonical.LEVEL: middle}).rename(x.name)


def _layer_mean_units(x: Unit) -> Unit:
    return x


def at_depth(x: xr.DataArray, *, depth: float) -> xr.DataArray:
    """``x`` at ``depth`` metres, without the level dimension, from values in the layers or at their
    edges. A level at that depth is taken as it is. Otherwise the value is linear in depth between
    the level above and the one below, and missing where either is. Nothing is made up outside the
    levels (ADR 0078)."""
    what = f"at_depth({x.name or 'expression'}, depth={depth:g})"
    level = x.coords.get(canonical.LEVEL)
    if level is None or canonical.LEVEL not in x.dims:
        raise MipwrightError("recipe", f"{what}: the input has no levels")
    kind = level.attrs.get("level_kind")
    if kind != "depth":
        raise MipwrightError(
            "recipe", f"{what}: needs depth levels; the input's level_kind is {kind!r}"
        )
    to_metres = conversion(str(level.attrs["units"]), "m", layer="recipe", what=f"{what}: level")
    down = 1.0 if level.attrs.get("positive") == "down" else -1.0
    depths = down * to_metres.apply(level.copy(data=canonical.as_float64(level.values))).values
    if not depths.min() <= depth <= depths.max():
        raise MipwrightError(
            "recipe",
            f"{what}: the input's levels go from {depths.min():g} to {depths.max():g} m, and "
            "nothing is made up outside them",
        )

    def on(index: int) -> xr.DataArray:
        return x.isel({canonical.LEVEL: index}, drop=True)

    above = int(np.where(depths <= depth, depths, -np.inf).argmax())
    if depths[above] == depth:
        return on(above)
    below = int(np.where(depths > depth, depths, np.inf).argmin())
    share = float((depth - depths[above]) / (depths[below] - depths[above]))
    out = on(above) * (1 - share) + on(below) * share
    out.attrs = dict(x.attrs)
    return out.rename(x.name)


def _at_depth_units(x: Unit, *, depth: object) -> Unit:
    if isinstance(depth, str):
        raise MipwrightError("recipe", f"depth is a number of metres, not {depth!r}")
    return x


def depths_taken(recipe: Recipe, operation: str = "at_depth") -> tuple[float, ...]:
    """The depths in metres that ``recipe`` gives to ``operation``, each once: where it takes values
    (``at_depth``), or how far down its means go (``depth_mean``).

    >>> from mipwright.recipe import parse
    >>> depths_taken(parse("at_depth(a, depth=100) + at_depth(b, depth=100)", {"a", "b"}, BUILTIN))
    (100.0,)
    """
    return _numbers_given(recipe, operation, "depth")


def pressures_taken(recipe: Recipe) -> tuple[float, ...]:
    """The pressures in Pa at which ``recipe`` takes values (``at_pressure``), each once.

    >>> from mipwright.recipe import parse
    >>> pressures_taken(parse("at_pressure(t, pressure=70000)", {"t"}, BUILTIN))
    (70000.0,)
    """
    return _numbers_given(recipe, "at_pressure", "pressure")


def _numbers_given(recipe: Recipe, operation: str, keyword: str) -> tuple[float, ...]:
    """The numbers that ``recipe`` gives to ``operation`` as ``keyword``, each once, in order."""
    found = {
        float(k.value.value)
        for node in ast.walk(recipe.tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == operation
        for k in node.keywords
        if k.arg == keyword
        and isinstance(k.value, ast.Constant)
        and isinstance(k.value.value, int | float)
    }
    return tuple(sorted(found))


def weighted_depth_mean(
    x: xr.DataArray,
    weight: xr.DataArray,
    thickness: xr.DataArray,
    bounds: xr.DataArray,
    *,
    depth: float,
) -> xr.DataArray:
    """The mean of ``x`` from the surface down to ``depth`` metres, without the level dimension.
    Each layer counts by ``weight`` times ``thickness``; ``bounds`` (evaluate passes them) say which
    layers are above ``depth``, which has to be an edge between two (ADR 0080).

    A weight below 0 counts as 0, and a column without any above 0 is missing. A layer where all
    three are missing, or of thickness 0, has no water and is left out. One where only some are
    missing makes the column missing, so it is noticed."""
    names = ", ".join(str(part.name or "expression") for part in (x, weight, thickness))
    what = f"weighted_depth_mean({names}, depth={depth:g})"
    for part, role in ((x, "field"), (weight, "weight"), (thickness, "thickness")):
        if canonical.LEVEL not in part.dims:
            raise MipwrightError("recipe", f"{what}: the {role} has no levels")
        if extra := [str(d) for d in part.dims if d not in x.dims]:
            raise MipwrightError(
                "recipe",
                f"{what}: the {role} has a dimension the field doesn't: {', '.join(extra)}",
            )
    above = _layers_above(x[canonical.LEVEL], bounds, depth, what)
    x, weight, thickness = (part.isel({canonical.LEVEL: above}) for part in (x, weight, thickness))
    water = (x.notnull() | weight.notnull() | thickness.notnull()) & (thickness != 0)
    # float32 products of small concentrations lose digits; a missing weight stays missing
    size = weight.astype("float64").clip(min=0) * thickness.astype("float64").where(thickness >= 0)
    total = (x * size).where(water, 0.0).sum(canonical.LEVEL, skipna=False)
    covered = size.where(water, 0.0).sum(canonical.LEVEL, skipna=False)
    out = total / covered.where(covered != 0)
    out.attrs = dict(x.attrs)
    return out.rename(x.name)


def depth_mean(
    x: xr.DataArray, thickness: xr.DataArray, bounds: xr.DataArray, *, depth: float | None = None
) -> xr.DataArray:
    """The mean of ``x`` over the water of each column, or over the water above ``depth`` metres,
    without the level dimension. Each layer counts by its ``thickness`` (ADR 0085).

    ``bounds`` (evaluate passes them) say where the layers are. One that ``depth`` cuts in two
    counts by the share of it that is above. Missing values as in ``depth_integral``."""
    names = ", ".join(str(part.name or "expression") for part in (x, thickness))
    what = f"depth_mean({names}{'' if depth is None else f', depth={depth:g}'})"
    size, water = _water(x, thickness, what)
    if depth is not None:
        share = _share_above(x[canonical.LEVEL], bounds, depth, what)
        size, water = size * share, water & (share > 0)
    total = (x * size).where(water, 0.0).sum(canonical.LEVEL, skipna=False)
    covered = size.where(water, 0.0).sum(canonical.LEVEL, skipna=False)
    out = total / covered.where(covered != 0)
    out.attrs = dict(x.attrs)
    return out.rename(x.name)


def _depth_mean_units(x: Unit, thickness: Unit, *, depth: object = None) -> Unit:
    if isinstance(depth, str):
        raise MipwrightError("recipe", f"depth is a number of metres, not {depth!r}")
    _length(thickness)
    return x


def depth_integral(x: xr.DataArray, thickness: xr.DataArray) -> xr.DataArray:
    """The sum of ``x`` times ``thickness`` over the layers of each column, without the level
    dimension (ADR 0085).

    A layer where both are missing, or of thickness 0, has no water and is left out. One where only
    one of them is missing makes the column missing, so it is noticed. So is a column without any
    water."""
    what = f"depth_integral({x.name or 'expression'}, {thickness.name or 'expression'})"
    size, water = _water(x, thickness, what)
    out = (x * size).where(water, 0.0).sum(canonical.LEVEL, skipna=False)
    out = out.where(water.any(canonical.LEVEL))
    out.attrs = dict(x.attrs)
    return out.rename(x.name)


def _depth_integral_units(x: Unit, thickness: Unit) -> Unit:
    _length(thickness)
    return x * thickness


_SLIVER = 1e-4  # metres: less of a layer comes from rounding the thicknesses, and is no water


def layer_integrals(x: xr.DataArray, thickness: xr.DataArray, *, edges: str) -> xr.DataArray:
    """The sum of ``x`` times ``thickness`` in each of the layers that ``edges`` cut the water of a
    column into: ``"300 700 2000"`` are the depths in metres between them. The first layer begins at
    the top of the water, and the last ends at the sea floor (ADR 0100).

    Depths are counted from the top of the water, by the thicknesses. One of the input's layers that
    an edge cuts counts in both by its parts, so together the sums are ``depth_integral``. A
    missing value makes the layers missing that it is in, and a missing thickness the column. A
    layer without any water is missing."""
    what = f"layer_integrals({x.name or 'expression'}, {thickness.name or 'expression'})"
    begins = (0.0, *_cuts(edges))
    size, water = _water(x, thickness, what)
    level = x[canonical.LEVEL]
    down = level.values if level.attrs.get("positive") == "down" else -level.values
    order = {canonical.LEVEL: np.argsort(down)}
    x, size, water = (part.isel(order) for part in (x, size, water))
    size = size.where(water, 0.0)
    to_metres = conversion(str(thickness.attrs["units"]), "m", layer="recipe", what=what).scale
    size = size * to_metres
    below = size.cumsum(canonical.LEVEL, skipna=False)
    above = below - size
    sums = []
    for begin, end in zip(begins, (*begins[1:], np.inf), strict=True):
        part = below.clip(max=end) - above.clip(min=begin)
        part = part.where(~(part < _SLIVER), 0.0)  # a missing one stays missing
        inside = part != 0
        total = (x * (part / to_metres)).where(inside, 0.0).sum(canonical.LEVEL, skipna=False)
        sums.append(total.where(inside.any(canonical.LEVEL)))
    attrs = {"units": "m", "positive": "down", "level_kind": canonical.WATER_COLUMN}
    levels = xr.Variable(canonical.LEVEL, np.array(begins), attrs)
    out = xr.concat(sums, dim=canonical.LEVEL, coords="minimal", compat="override")
    out = out.assign_coords({canonical.LEVEL: levels}).transpose(*x.dims)
    out.attrs = dict(x.attrs)
    return out.rename(x.name)


def _cuts(edges: object) -> tuple[float, ...]:
    """The depths in ``edges``, which is text: a recipe's keywords have no lists.

    >>> _cuts("300 700 2000")
    (300.0, 700.0, 2000.0)
    """
    try:
        found = tuple(float(word) for word in edges.split()) if isinstance(edges, str) else ()
    except ValueError:
        found = ()
    if not found or not all(0 < a < b for a, b in pairwise((*found, np.inf))):
        raise MipwrightError(
            "recipe",
            "edges are the depths in metres between the layers, from the top down, such as "
            f'"300 700 2000", not {edges!r}',
        )
    return found


def _layer_integrals_units(x: Unit, thickness: Unit, *, edges: object) -> Unit:
    _cuts(edges)
    return _depth_integral_units(x, thickness)


def _water(x: xr.DataArray, thickness: xr.DataArray, what: str) -> tuple[xr.DataArray, ...]:
    """The thickness of each layer in float64, and whether it has water: ``x`` or a thickness."""
    _needs_layers(x, what)
    if canonical.LEVEL not in thickness.dims:
        raise MipwrightError("recipe", f"{what}: the thickness has no levels")
    if extra := [str(d) for d in thickness.dims if d not in x.dims]:
        raise MipwrightError(
            "recipe",
            f"{what}: the thickness has a dimension the field doesn't: {', '.join(extra)}",
        )
    size = thickness.astype("float64").where(thickness >= 0)  # below 0: missing, so it is noticed
    return size, (x.notnull() | thickness.notnull()) & (thickness != 0)


def _length(thickness: Unit) -> None:
    if thickness.dimensionality != parse("m", layer="recipe").dimensionality:
        raise MipwrightError(
            "recipe", f"the thickness of the layers is in {to_cf(thickness)!r}, not a length"
        )


def _share_above(
    level: xr.DataArray, bounds: xr.DataArray, depth: float, what: str
) -> xr.DataArray:
    """How much of each layer is above ``depth`` metres, from 0 to 1."""
    upper, lower = _edges(level, bounds, what)
    if not 0 < depth <= lower.max() * (1 + 1e-6):
        raise MipwrightError(
            "recipe", f"{what}: the input's layers go from 0 to {lower.max():g} m, not to {depth:g}"
        )
    share = np.clip((depth - upper) / (lower - upper), 0.0, 1.0)
    share[share < 1e-6] = 0.0  # an edge at 300.00001 m is one at 300 m
    share[share > 1 - 1e-6] = 1.0
    return xr.DataArray(share, dims=canonical.LEVEL, coords={canonical.LEVEL: level})


def _edges(level: xr.DataArray, bounds: xr.DataArray, what: str) -> tuple[np.ndarray, np.ndarray]:
    """The depths in metres where each layer begins and ends, whichever way they are stored. The
    first has to begin at the surface."""
    to_metres = conversion(str(level.attrs["units"]), "m", layer="recipe", what=f"{what}: level")
    down = 1.0 if level.attrs.get("positive") == "down" else -1.0
    edges = down * to_metres.apply(bounds.copy(data=canonical.as_float64(bounds.values))).values
    upper, lower = edges.min(axis=1), edges.max(axis=1)
    if not np.isclose(upper.min(), 0.0, atol=1e-6):
        raise MipwrightError(
            "recipe", f"{what}: the input's layers begin at {upper.min():g} m, not at the surface"
        )
    return upper, lower


def _layers_above(level: xr.DataArray, bounds: xr.DataArray, depth: float, what: str) -> np.ndarray:
    """The places of the layers between the surface and ``depth`` metres. Reads the levels' bounds
    only, whichever way they are stored."""
    kind = level.attrs.get("level_kind")
    if kind != "depth":
        raise MipwrightError(
            "recipe", f"{what}: needs depth levels; the input's level_kind is {kind!r}"
        )
    _, lower = _edges(level, bounds, what)
    if not np.isclose(lower, depth, rtol=1e-6, atol=0).any():
        near = sorted(lower, key=lambda edge: abs(edge - depth))[:2]
        raise MipwrightError(
            "recipe",
            f"{what}: {depth:g} m is not an edge between two layers, and no layer is cut in two; "
            f"the nearest edges are at {' and '.join(f'{e:g}' for e in sorted(near))} m",
        )
    return np.flatnonzero(lower <= depth * (1 + 1e-6))


def _weighted_depth_mean_units(x: Unit, weight: Unit, thickness: Unit, *, depth: object) -> Unit:
    if isinstance(depth, str):
        raise MipwrightError("recipe", f"depth is a number of metres, not {depth!r}")
    _length(thickness)
    return x


def at_pressure(x: xr.DataArray, *, pressure: float) -> xr.DataArray:
    """``x`` at ``pressure`` Pa, without the level dimension. The input needs a level at that
    pressure, which is taken as it is; nothing is interpolated (ADR 0092)."""
    what = f"at_pressure({x.name or 'expression'}, pressure={pressure:g})"
    level = x.coords.get(canonical.LEVEL)
    if level is None or canonical.LEVEL not in x.dims:
        raise MipwrightError("recipe", f"{what}: the input has no levels")
    kind = level.attrs.get("level_kind")
    if kind != "pressure":
        raise MipwrightError(
            "recipe", f"{what}: needs pressure levels; the input's level_kind is {kind!r}"
        )
    to_pascal = conversion(str(level.attrs["units"]), "Pa", layer="recipe", what=f"{what}: level")
    have = to_pascal.apply(level.copy(data=canonical.as_float64(level.values))).values
    there = np.flatnonzero(np.isclose(have, pressure, rtol=1e-6, atol=0))
    if there.size != 1:
        raise MipwrightError(
            "recipe",
            f"{what}: the input has {there.size or 'no'} level{'s' if there.size else ''} at that "
            f"pressure, and nothing is interpolated; its levels in Pa: "
            f"{', '.join(f'{p:g}' for p in have)}",
        )
    return x.isel({canonical.LEVEL: int(there[0])}, drop=True)


def _at_pressure_units(x: Unit, *, pressure: object) -> Unit:
    if isinstance(pressure, str):
        raise MipwrightError("recipe", f"pressure is a number of Pa, not {pressure!r}")
    return x


def above_surface(x: xr.DataArray, surface_pressure: xr.DataArray) -> xr.DataArray:
    """``x`` where its level is at or above the surface, missing below it and where the surface
    pressure itself is missing. Compares cell by cell and step by step: both need the same
    cells and times, and ``surface_pressure`` its units."""
    what = f"above_surface({x.name or 'expression'})"
    level = x.coords.get(canonical.LEVEL)
    if level is None or canonical.LEVEL not in x.dims:
        raise MipwrightError("recipe", f"{what}: the input has no levels")
    kind = level.attrs.get("level_kind")
    if kind != "pressure":
        raise MipwrightError(
            "recipe", f"{what}: needs pressure levels; the input's level_kind is {kind!r}"
        )
    want = [str(d) for d in x.dims if d != canonical.LEVEL]
    have = [str(d) for d in surface_pressure.dims]
    if sorted(have) != sorted(want):
        raise MipwrightError(
            "recipe",
            f"{what}: the surface pressure needs dimensions {', '.join(want)}, "
            f"has {', '.join(have) or 'none'}",
        )
    units = str(surface_pressure.attrs.get("units", ""))
    to_surface_units = conversion(str(level.attrs["units"]), units, layer="recipe", what=what)
    return x.where(to_surface_units.apply(level) <= surface_pressure)


def _above_surface_units(x: Unit, surface_pressure: Unit) -> Unit:
    if surface_pressure.dimensionality != parse("Pa", layer="recipe").dimensionality:
        raise MipwrightError(
            "recipe", f"the surface pressure is in {to_cf(surface_pressure)!r}, not a pressure"
        )
    return x


def global_mean(x: xr.DataArray, area: xr.DataArray) -> xr.DataArray:
    """The mean of ``x`` over all its cells, weighted by ``area``, for each step and level.

    A missing value is left out together with its area. A cell that has a value but no area makes
    the mean missing, so it is noticed. Without any value the mean is missing too."""
    over = _over_cells(x, area, f"global_mean({x.name or 'expression'})")
    there = x.notnull()
    size = area.astype("float64")  # float32 sums over many cells lose digits
    total = (x * size).where(there, 0.0).sum(over, skipna=False)
    covered = size.where(there, 0.0).sum(over, skipna=False)
    out = total / covered.where(covered != 0)
    out.attrs = dict(x.attrs)
    return out.rename(x.name)


LON_TOLERANCE = 0.05
"""Part of a step in longitude that rounded coordinates (float32, few decimals) may be off."""


def zonal_mean(x: xr.DataArray) -> xr.DataArray:
    """The mean of ``x`` around each circle of latitude, for each step and level (ADR 0093).

    It needs a regular grid whose longitudes go once around the globe in equal steps, so that all
    cells of a row have the same area. A missing value is left out. A row without any value is
    missing."""
    what = f"zonal_mean({x.name or 'expression'})"
    if canonical.CELL in x.dims:
        raise MipwrightError(
            "recipe",
            f"{what}: the input is on a list of cells, which have no rows; it takes a regular grid",
        )
    if not {canonical.LAT, canonical.LON} <= set(x.dims):
        raise MipwrightError("recipe", f"{what}: the input has no latitudes and longitudes")
    lon = np.sort(canonical.as_float64(x[canonical.LON].values) % 360.0)
    steps = np.diff(lon, append=lon[0] + 360.0)
    even = 360.0 / lon.size
    if not np.allclose(steps, even, rtol=0, atol=LON_TOLERANCE * even):
        raise MipwrightError(
            "recipe",
            f"{what}: the longitudes don't go once around the globe in equal steps: {lon.size} of "
            f"them, {steps.min():g} to {steps.max():g} degrees apart, and {even:g} is expected",
        )
    out = x.mean(canonical.LON, skipna=True, dtype="float64")  # float32 sums lose digits
    out.attrs = dict(x.attrs)
    return out.rename(x.name)


def _zonal_mean_units(x: Unit) -> Unit:
    return x


def _over_cells(x: xr.DataArray, area: xr.DataArray, what: str) -> list[str]:
    """The horizontal dimensions of ``x``, which ``area`` has to have too."""
    over = [str(d) for d in x.dims if d in canonical.HORIZONTAL]
    if not over:
        raise MipwrightError("recipe", f"{what}: the input has no horizontal dimension")
    if not set(over) <= set(area.dims) <= set(x.dims):
        have = ", ".join(str(d) for d in area.dims) or "none"
        raise MipwrightError(
            "recipe", f"{what}: the area needs dimensions {', '.join(over)}, has {have}"
        )
    return over


def region_sum(x: xr.DataArray, area: xr.DataArray, inside: xr.DataArray) -> xr.DataArray:
    """The sum of ``x`` times ``area`` over the cells of the output's region, for each step and
    level (evaluate passes ``inside``, which cells these are; ADR 0091).

    A missing value counts as nothing. A cell of the region that has a value but no area makes the
    sum missing, so it is noticed; a value of 0 adds nothing, whatever the area. Without any value
    in the region the sum is missing too."""
    over = _over_cells(x, area, f"region_sum({x.name or 'expression'})")
    there = x.notnull() & inside
    size = area.astype("float64")  # float32 sums over many cells lose digits
    total = (x * size).where(there & (x != 0), 0.0).sum(over, skipna=False)
    out = total.where(there.any(over))
    out.attrs = dict(x.attrs)
    return out.rename(x.name)


def _region_sum_units(x: Unit, area: Unit) -> Unit:
    return _global_mean_units(x, area) * area


def at_least(x: xr.DataArray, *, limit: float, units: str = "1") -> xr.DataArray:
    """1 where ``x`` is ``limit`` or more, 0 where it is less, missing where ``x`` is."""
    convert = conversion(units, x.attrs["units"], layer="recipe")
    there = x.notnull()
    out = (x >= float(limit * convert.scale + convert.offset)).astype("float64").where(there)
    return out.rename(x.name)


def _at_least_units(x: Unit, *, limit: object, units: object = "1") -> Unit:
    if isinstance(limit, str) or not isinstance(units, str):
        raise MipwrightError("recipe", "at_least: limit is a number, units is text")
    conversion(units, to_cf(x), layer="recipe")
    return parse("1", layer="recipe")


def _global_mean_units(x: Unit, area: Unit) -> Unit:
    if area.dimensionality != parse("m2", layer="recipe").dimensionality:
        raise MipwrightError("recipe", f"the area is in {to_cf(area)!r}, not an area")
    return x


def across_latitudes(
    eastward: xr.DataArray, northward: xr.DataArray, paths: xr.Dataset
) -> xr.DataArray:
    """The flow (``eastward``, ``northward``), summed over the depth, that crosses each path from
    south to north, for each latitude and basin (evaluate passes the ``paths``; ADR 0086).

    A path without an end at a coast has no value. A cell without a value on a path makes the path
    missing, so it is noticed."""
    names = ", ".join(str(part.name or "expression") for part in (eastward, northward))
    what = f"across_latitudes({names})"
    for part, role in ((eastward, "eastward"), (northward, "northward")):
        if canonical.LEVEL in part.dims:
            raise MipwrightError(
                "recipe",
                f"{what}: the {role} flow has levels; depth_integral sums them up first, and "
                "overturning keeps the depth",
            )
    _same_cells(eastward, northward, what)
    along = _along(paths, eastward.sizes[canonical.CELL], what)

    def crossing(u: np.ndarray, v: np.ndarray) -> np.ndarray:
        out = np.empty((*u.shape[:-1], *along.shape))
        for step in np.ndindex(u.shape[:-1]):  # one at a time: the pieces are many
            out[step] = along.crossing(u[step], v[step])
        return out

    out = xr.apply_ufunc(
        crossing,
        *_whole((eastward, northward), (canonical.CELL,)),
        input_core_dims=[[canonical.CELL]] * 2,
        output_core_dims=[[canonical.CATEGORY, canonical.LAT]],
        dask="parallelized",
        output_dtypes=["float64"],
        dask_gufunc_kwargs={"output_sizes": along.sizes},
    )
    return along.placed(out).rename(eastward.name)


@dataclass(frozen=True)
class _Along:
    """A grid's paths as arrays: what each piece takes from its cell, and where it is summed."""

    paths: xr.Dataset
    cell: np.ndarray
    row: np.ndarray
    east: np.ndarray
    north: np.ndarray
    basins: tuple[np.ndarray, ...]
    """The pieces in each basin."""
    rows: int

    @property
    def shape(self) -> tuple[int, int]:
        return len(self.basins), self.rows

    @property
    def sizes(self) -> dict[str, int]:
        return dict(zip((canonical.CATEGORY, canonical.LAT), self.shape, strict=True))

    def total(self, pieces: np.ndarray) -> np.ndarray:
        """The sum of a value for each piece, by basin and latitude."""
        return np.stack(
            [np.bincount(self.row[i], pieces[i], minlength=self.rows) for i in self.basins]
        )

    def crossing(self, u: np.ndarray, v: np.ndarray) -> np.ndarray:
        """What crosses each path of a flow with one value for each cell."""
        return self.total(u[self.cell] * self.east + v[self.cell] * self.north)

    def placed(self, out: xr.DataArray) -> xr.DataArray:
        """``out`` with the names of the basins and the latitudes, missing on an open path."""
        out = out.assign_coords(
            {
                canonical.CATEGORY: self.paths[canonical.PATH_BASIN].values.astype(object),
                canonical.LAT: self.paths[canonical.PATH_LATITUDE].values,
            }
        )
        closed = self.paths["path_closed"].values.T
        return out.where(xr.DataArray(closed, dims=(canonical.CATEGORY, canonical.LAT)))


def _along(paths: xr.Dataset, cells: int, what: str) -> _Along:
    """The ``paths``, refused if they don't fit a flow in so many ``cells``."""
    _need(paths, canonical.PATH_PARTS, "paths across the latitudes", what)
    cell, row = (paths[n].values.astype("int64") for n in ("path_cell", "path_row"))
    rows = paths.sizes[canonical.PATH_LATITUDE]
    for number, count, of in ((cell, cells, "cells"), (row, rows, "latitudes")):
        if number.size and not 0 <= number.min() <= number.max() < count:
            raise MipwrightError(
                "recipe",
                f"{what}: the paths go through {of} {number.min()} to {number.max()}, and there "
                f"are {count}",
            )
    east, north = (paths[n].values.astype("float64") for n in ("path_eastward", "path_northward"))
    basins = tuple(np.flatnonzero(inside) for inside in paths["path_in"].values.T)
    return _Along(paths, cell, row, east, north, basins, rows)


def _same_cells(eastward: xr.DataArray, northward: xr.DataArray, what: str) -> None:
    """Refuse a flow without cells, or with two parts that don't belong together."""
    for part, role in ((eastward, "eastward"), (northward, "northward")):
        if canonical.CELL not in part.dims:
            raise MipwrightError("recipe", f"{what}: the {role} flow has no cells")
    if set(eastward.dims) != set(northward.dims) or eastward.sizes != northward.sizes:
        have = " and ".join(str(dict(part.sizes)) for part in (eastward, northward))
        raise MipwrightError("recipe", f"{what}: the two flows differ in shape: {have}")
    _same_period(eastward, northward, f"{what}: the two flows")


def _same_period(a: xr.DataArray, b: xr.DataArray, what: str) -> None:
    """Refuse to put two parts together that are summed over different periods."""
    periods = [x.attrs.get(canonical.ACCUMULATED) for x in (a, b)]
    if periods[0] != periods[1]:
        have = " and ".join(p or "nothing" for p in periods)
        raise MipwrightError(
            "recipe", f"{what} are accumulated over {have}; deaccumulate them first"
        )


def _whole(parts: Sequence[xr.DataArray], dims: Sequence[str]) -> list[xr.DataArray]:
    """Each of ``parts`` in one chunk along ``dims``, without the coordinates of its cells."""
    out = []
    for part in parts:
        if part.chunks:
            part = part.chunk({d: -1 for d in dims if d in part.dims})
        out.append(part.drop_vars([n for n, c in part.coords.items() if canonical.CELL in c.dims]))
    return out


def overturning(
    eastward: xr.DataArray, northward: xr.DataArray, thickness: xr.DataArray, paths: xr.Dataset
) -> xr.DataArray:
    """Minus the flow that crosses each path from south to north between the sea floor and the
    middle of each layer, for each latitude and basin (evaluate passes the ``paths``; ADR 0087).

    Below the sea floor nothing flows. Missing are a depth where the path has no water, a path
    without an end at a coast, and the layers from a cell upward that has water but no value."""
    names = ", ".join(str(p.name or "expression") for p in (eastward, northward, thickness))
    what = f"overturning({names})"
    _same_cells(eastward, northward, what)
    along = _along(paths, eastward.sizes[canonical.CELL], what)
    size, wet_east = _water(eastward, thickness, what)
    _, wet_north = _water(northward, thickness, what)
    level = eastward[canonical.LEVEL]
    down = 1.0 if level.attrs.get("positive") == "down" else -1.0
    upward = np.argsort(-down * canonical.as_float64(level.values))  # the deepest layer first
    column = [canonical.LEVEL, canonical.CELL]

    def streamfunction(
        u: np.ndarray, v: np.ndarray, size: np.ndarray, water: np.ndarray
    ) -> np.ndarray:
        out = np.empty((*u.shape[:-2], u.shape[-2], *along.shape))
        for step in np.ndindex(u.shape[:-2]):
            below = np.zeros(along.shape)
            for k in upward:  # a layer at a time, so that no column is in memory twice
                there = water[step][k]
                part = np.where(there, size[step][k], 0.0)
                flow = (np.where(there, x[step][k], 0.0) * part for x in (u, v))
                layer = along.crossing(*flow)
                some = along.total(there[along.cell].astype("float64")) > 0
                out[(*step, k)] = np.where(some, -(below + layer / 2), np.nan)
                below = below + layer
        return out

    size, water = (x.broadcast_like(eastward) for x in (size, wet_east | wet_north))
    out = xr.apply_ufunc(
        streamfunction,
        *_whole((eastward, northward, size, water), column),
        input_core_dims=[column] * 4,
        output_core_dims=[[canonical.LEVEL, canonical.CATEGORY, canonical.LAT]],
        dask="parallelized",
        output_dtypes=["float64"],
        dask_gufunc_kwargs={"output_sizes": along.sizes},
    )
    out = out.assign_coords({canonical.LEVEL: level.variable})
    return along.placed(out).rename(eastward.name)


def _need(paths: xr.Dataset, parts: Mapping[str, object], said: str, what: str) -> None:
    """Refuse a grid whose provider doesn't give these ``parts``."""
    if absent := [n for n in parts if n not in paths]:
        raise MipwrightError(
            "recipe",
            f"{what}: the grid provider gives no {said} (Geometry.paths: {', '.join(absent)})",
        )


def _numbers(values: xr.DataArray, count: int, of: str, what: str) -> np.ndarray:
    """Positions among ``count`` cells, latitudes or basins, refused if one is outside."""
    number = values.values.astype("int64")
    if number.size and not 0 <= number.min() <= number.max() < count:
        raise MipwrightError(
            "recipe",
            f"{what}: the grid's {values.name} goes from {number.min()} to {number.max()}, and "
            f"there are {count} {of}",
        )
    return number


def _north_of(row: np.ndarray, values: np.ndarray, rows: int) -> np.ndarray:
    """For each latitude the sum of the ``values`` north of it. ``row`` is the northernmost latitude
    that each is north of.

    >>> _north_of(np.array([0, 2, 2]), np.array([1.0, 10.0, 5.0]), 4).tolist()
    [16.0, 15.0, 15.0, 0.0]
    """
    return np.bincount(row, values, minlength=rows)[::-1].cumsum()[::-1]


def _classes(x: xr.DataArray, what: str) -> None:
    """Refuse levels that aren't classes of density."""
    kind = x[canonical.LEVEL].attrs.get("level_kind") if canonical.LEVEL in x.dims else None
    if kind != "sigma2":
        have = f"its level_kind is {kind!r}" if kind else "it has no levels"
        raise MipwrightError(
            "recipe", f"{what}: {x.name or 'the input'} needs classes of density (sigma2); {have}"
        )


def through_openings(
    eastward: xr.DataArray, northward: xr.DataArray, thickness: xr.DataArray, paths: xr.Dataset
) -> xr.DataArray:
    """What flows into each basin through its openings to the others north of each latitude, in
    classes of density (evaluate passes the ``paths``; ADR 0090).

    The flow is summed over the depth. The ``thickness`` of each class says which part of it is in
    the class, as if the whole column moved at one speed. A basin that is open at a latitude itself
    has no value there."""
    names = ", ".join(str(p.name or "expression") for p in (eastward, northward, thickness))
    what = f"through_openings({names})"
    for part, role in ((eastward, "eastward"), (northward, "northward")):
        if canonical.LEVEL in part.dims:
            raise MipwrightError(
                "recipe", f"{what}: the {role} flow has levels; depth_integral sums them up first"
            )
    _same_cells(eastward, northward, what)
    _classes(thickness, what)
    if set(thickness.dims) != {*eastward.dims, canonical.LEVEL} or any(
        thickness.sizes[d] != n for d, n in eastward.sizes.items()
    ):
        have = f"{dict(thickness.sizes)}, the flow {dict(eastward.sizes)}"
        raise MipwrightError("recipe", f"{what}: the thickness has another shape: {have}")
    _need(paths, canonical.PATH_PARTS, "paths across the latitudes", what)
    _need(paths, canonical.OPENING_PARTS, "openings between the basins", what)
    rows, count = paths.sizes[canonical.PATH_LATITUDE], paths.sizes[canonical.PATH_BASIN]
    cell = _numbers(paths["opening_cell"], eastward.sizes[canonical.CELL], "cells", what)
    row = _numbers(paths["opening_row"], rows, "latitudes", what)
    basin = _numbers(paths["opening_basin"], count, "basins", what)
    east, north = (paths[f"opening_{w}ward"].values.astype("float64") for w in ("east", "north"))
    pieces = [np.flatnonzero(basin == b) for b in range(count)]

    def inflow(u: np.ndarray, v: np.ndarray, size: np.ndarray) -> np.ndarray:
        flow = u * east + v * north  # step by piece
        with np.errstate(invalid="ignore", divide="ignore"):  # 0/0: a flow without any water
            part = flow[..., None, :] * (size / size.sum(axis=-2, keepdims=True))
        out = np.empty((*part.shape[:-1], count, rows))
        for at in np.ndindex(part.shape[:-1]):
            for b, i in enumerate(pieces):
                out[(*at, b)] = _north_of(row[i], part[at][i], rows)
        return out

    level = thickness[canonical.LEVEL]
    chosen = [
        x.drop_vars([n for n, c in x.coords.items() if canonical.CELL in c.dims])
        .isel({canonical.CELL: cell})
        .astype("float64")
        for x in (eastward, northward, thickness)
    ]
    names_and_rows = {n: paths[n].variable for n in (canonical.PATH_BASIN, canonical.PATH_LATITUDE)}
    if not cell.size:  # basins that are closed everywhere
        nothing = xr.zeros_like(chosen[2].isel({canonical.CELL: slice(0, 0)}).sum(canonical.CELL))
        out = nothing.expand_dims(names_and_rows)
        return out.where(paths["path_closed"]).rename(eastward.name)
    out = xr.apply_ufunc(
        inflow,
        *_whole(chosen, (canonical.LEVEL, canonical.CELL)),
        input_core_dims=[[canonical.CELL], [canonical.CELL], [canonical.LEVEL, canonical.CELL]],
        output_core_dims=[[canonical.LEVEL, canonical.PATH_BASIN, canonical.PATH_LATITUDE]],
        dask="parallelized",
        output_dtypes=["float64"],
        dask_gufunc_kwargs={
            "output_sizes": {canonical.PATH_BASIN: count, canonical.PATH_LATITUDE: rows}
        },
    )
    out = out.assign_coords({canonical.LEVEL: level.variable, **names_and_rows})
    return out.where(paths["path_closed"]).rename(eastward.name)


def overturning_by_density(
    inflow: xr.DataArray, openings: xr.DataArray, paths: xr.Dataset
) -> xr.DataArray:
    """Minus the flow that crosses each latitude northward in the water of each class and all denser
    ones, in each basin (evaluate passes the ``paths``; ADR 0090).

    ``inflow`` is what flows into each cell in each class. Its sum over the cells of a basin north
    of a latitude came across the latitude, or through the ``openings`` (``through_openings``). A
    class begins at its value, so all of it counts there. The value of the lightest class is minus
    the net flow."""
    what = f"overturning_by_density({inflow.name or 'expression'}, {openings.name or 'expression'})"
    if canonical.CELL not in inflow.dims:
        raise MipwrightError("recipe", f"{what}: the inflow has no cells")
    _classes(inflow, what)
    _same_period(inflow, openings, f"{what}: the inflow and the openings")
    _need(paths, canonical.CELL_PARTS, "place of its cells", what)
    over = [canonical.LEVEL, canonical.PATH_BASIN, canonical.PATH_LATITUDE]
    if absent := [d for d in over if d not in openings.dims]:
        raise MipwrightError(
            "recipe",
            f"{what}: the openings have no {', '.join(absent)}; through_openings gives them",
        )
    for d in over[1:]:
        if not np.array_equal(openings[d].values, paths[d].values):
            raise MipwrightError(
                "recipe", f"{what}: the openings have another {d} than the grid of the inflow"
            )
    cells, rows = inflow.sizes[canonical.CELL], paths.sizes[canonical.PATH_LATITUDE]
    row = paths["cell_row"].values.astype("int64")
    if row.size != cells or not -1 <= row.min() <= row.max() < rows:
        raise MipwrightError(
            "recipe",
            f"{what}: the grid places {row.size} cells north of latitudes {row.min()} to "
            f"{row.max()}; there are {cells} cells and {rows} latitudes",
        )
    basins = [np.flatnonzero(inside & (row >= 0)) for inside in paths["cell_in"].values.T]
    level = inflow[canonical.LEVEL]
    densest_first = np.argsort(-canonical.as_float64(level.values))

    def streamfunction(into: np.ndarray, opened: np.ndarray) -> np.ndarray:
        steps = into.shape[:-2]
        opened = np.broadcast_to(opened, (*steps, *opened.shape[-3:]))
        out = np.empty(opened.shape)
        for step in np.ndindex(steps):
            across = np.empty(opened.shape[-3:])
            for k in range(len(densest_first)):
                x = into[step][k].astype("float64")
                across[k] = [_north_of(row[i], x[i], rows) for i in basins]
            across -= opened[step]
            out[step][densest_first] = -np.cumsum(across[densest_first], axis=0)
        return out

    column = [canonical.LEVEL, canonical.CELL]
    out = xr.apply_ufunc(
        streamfunction,
        *_whole((inflow, openings.transpose(..., *over)), (*column, *over)),
        input_core_dims=[column, over],
        output_core_dims=[[canonical.LEVEL, canonical.CATEGORY, canonical.LAT]],
        dask="parallelized",
        output_dtypes=["float64"],
        dask_gufunc_kwargs={"output_sizes": {canonical.CATEGORY: len(basins), canonical.LAT: rows}},
    )
    out = out.assign_coords(
        {
            canonical.LEVEL: level.variable,
            canonical.CATEGORY: paths[canonical.PATH_BASIN].values.astype(object),
            canonical.LAT: paths[canonical.PATH_LATITUDE].values,
        }
    )
    return out.rename(inflow.name)


def _through_openings_units(eastward: Unit, northward: Unit, thickness: Unit) -> Unit:
    _length(thickness)
    return _across_latitudes_units(eastward, northward)


def _overturning_by_density_units(inflow: Unit, openings: Unit) -> Unit:
    if to_cf(inflow) != to_cf(openings):
        raise MipwrightError(
            "recipe",
            f"the inflow is in {to_cf(inflow)!r}, the openings in {to_cf(openings)!r}",
        )
    return inflow


def _across_latitudes_units(eastward: Unit, northward: Unit) -> Unit:
    if to_cf(eastward) != to_cf(northward):
        raise MipwrightError(
            "recipe",
            f"the eastward flow is in {to_cf(eastward)!r}, the northward in {to_cf(northward)!r}",
        )
    return eastward * parse("m", layer="recipe")


def _overturning_units(eastward: Unit, northward: Unit, thickness: Unit) -> Unit:
    _length(thickness)
    return _across_latitudes_units(eastward, northward) * thickness


def regrid_mean(x: xr.DataArray, moves: xr.Dataset) -> xr.DataArray:
    """``x`` on the cells of another grid: the mean of the cells that go to each, by their weights
    (evaluate passes the ``moves``; ADR 0098).

    A cell without a value doesn't count, so the coast and the edge of the ice keep the value of
    the other one. Without any value the result is missing."""

    def mean(values: np.ndarray, to: _Moves) -> np.ndarray:
        there = ~np.isnan(values)
        weight = to.sums(np.where(there, to.weight, 0.0))
        return _share(to.sums(np.where(there, values, 0.0) * to.weight), weight)

    return _moved(x, moves, "regrid_mean", mean)


def regrid_maximum(x: xr.DataArray, moves: xr.Dataset) -> xr.DataArray:
    """``x`` on the cells of another grid: the highest value of the cells that go to each, whatever
    their weights. Cells without a value are left out, as in ``regrid_mean``."""

    def highest(values: np.ndarray, to: _Moves) -> np.ndarray:
        return np.fmax.reduceat(values, to.starts, axis=-1)

    return _moved(x, moves, "regrid_maximum", highest)


def regrid_direction(x: xr.DataArray, moves: xr.Dataset) -> xr.DataArray:
    """A direction in degrees on the cells of another grid: the direction of the mean of the unit
    vectors, by their weights. The mean of 350 and 10 degrees is 0, not 180. Cells without a value
    are left out, and opposite directions that cancel out give none."""

    def direction(values: np.ndarray, to: _Moves) -> np.ndarray:
        there = ~np.isnan(values)
        angle = np.deg2rad(np.where(there, values, 0.0))
        weight = np.where(there, to.weight, 0.0)
        east, north = (to.sums(part(angle) * weight) for part in (np.sin, np.cos))
        return _degrees(east, north, to.sums(weight))

    return _moved(x, moves, "regrid_direction", direction)


def direction(sine: xr.DataArray, cosine: xr.DataArray) -> xr.DataArray:
    """The direction in degrees, from 0 to below 360, whose mean sine and mean cosine are given.
    A direction can't be averaged itself: the mean of 350 and 10 degrees would be 180. Missing
    where one of the two is, and where both are 0."""
    what = f"direction({sine.name or 'expression'}, {cosine.name or 'expression'})"
    if set(sine.dims) != set(cosine.dims) or dict(sine.sizes) != dict(cosine.sizes):
        raise MipwrightError("recipe", f"{what}: the two differ in shape")
    out = xr.apply_ufunc(
        lambda s, c: _degrees(s, c, np.ones_like(s)),
        sine.astype("float64"),
        cosine.astype("float64"),
        dask="parallelized",
        output_dtypes=["float64"],
        join="exact",
    )
    out.attrs = {"units": "degree"}
    return out


CANCELLED = 1e-9
"""The length of a mean unit vector up to which it has no direction: rounding leaves a rest."""


def _degrees(east: np.ndarray, north: np.ndarray, weight: np.ndarray) -> np.ndarray:
    """The direction of the vector, in degrees clockwise from north, 0 to below 360 also as
    float32. Missing where its length is next to nothing beside ``weight``."""
    found = np.rad2deg(np.arctan2(east, north)) % 360.0
    found = np.where(found.astype("float32") >= 360.0, 0.0, found)
    return np.where(np.hypot(east, north) > CANCELLED * weight, found, np.nan)


def _share(total: np.ndarray, weight: np.ndarray) -> np.ndarray:
    """``total / weight``, missing where nothing has a weight."""
    return np.divide(total, weight, out=np.full(total.shape, np.nan), where=weight > 0)


@dataclass(frozen=True)
class _Moves:
    """A grid's moves as arrays, in the order of the cells they go to. ``starts`` is where the
    pieces of each begin, ``to`` its number among all ``shape`` cells of the other grid."""

    cell: np.ndarray
    weight: np.ndarray
    starts: np.ndarray
    to: np.ndarray
    shape: tuple[int, int]

    def sums(self, values: np.ndarray) -> np.ndarray:
        """The sum of ``values``, one for each piece, for each cell they go to."""
        return np.add.reduceat(values, self.starts, axis=-1)


def _moves(moves: xr.Dataset, cells: int, what: str) -> _Moves:
    """``moves`` as arrays; refused if a number in it is none of a cell, or a weight is none."""
    shape = (moves.sizes[canonical.MOVE_LAT], moves.sizes[canonical.MOVE_LON])
    cell, row, column = (
        _numbers(moves[name], count, of, what)
        for name, count, of in (
            ("move_cell", cells, "cells"),
            ("move_row", shape[0], "latitudes"),
            ("move_column", shape[1], "longitudes"),
        )
    )
    weight = np.asarray(moves["move_weight"].values, dtype="float64")
    if not cell.size or not np.all(np.isfinite(weight) & (weight > 0)):
        raise MipwrightError("recipe", f"{what}: the grid's moves need weights above 0")
    to = row * shape[1] + column
    order = np.argsort(to, kind="stable")
    found, starts = np.unique(to[order], return_index=True)
    return _Moves(cell[order], weight[order], starts, found, shape)


def _moved(
    x: xr.DataArray,
    moves: xr.Dataset,
    operation: str,
    reduce: Callable[[np.ndarray, _Moves], np.ndarray],
) -> xr.DataArray:
    """``x`` on the other grid, where ``reduce`` makes one value of those that go to a cell."""
    what = f"{operation}({x.name or 'expression'})"
    if canonical.CELL not in x.dims:
        raise MipwrightError("recipe", f"{what}: the input has no cells to move")
    to = _moves(moves, x.sizes[canonical.CELL], what)

    def each(values: np.ndarray) -> np.ndarray:
        out = np.full((*values.shape[:-1], to.shape[0] * to.shape[1]), np.nan)
        out[..., to.to] = reduce(values[..., to.cell].astype("float64"), to)
        return out.reshape(*values.shape[:-1], *to.shape)

    [whole] = _whole((x,), (canonical.CELL,))
    out = xr.apply_ufunc(
        each,
        whole,
        input_core_dims=[[canonical.CELL]],
        output_core_dims=[[canonical.LAT, canonical.LON]],
        dask="parallelized",
        output_dtypes=["float64"],
        dask_gufunc_kwargs={
            "output_sizes": dict(zip((canonical.LAT, canonical.LON), to.shape, strict=True))
        },
    )
    centres = {canonical.LAT: canonical.MOVE_LAT, canonical.LON: canonical.MOVE_LON}
    out = out.assign_coords({ours: moves[theirs].values for ours, theirs in centres.items()})
    out.attrs = dict(x.attrs)
    return out.rename(x.name)


def _regrid_units(x: Unit) -> Unit:
    return x


def _regrid_direction_units(x: Unit) -> Unit:
    if to_cf(x) != to_cf(parse("degree", layer="recipe")):
        raise MipwrightError("recipe", f"regrid_direction takes degrees, not {to_cf(x)!r}")
    return x


def _direction_units(sine: Unit, cosine: Unit) -> Unit:
    one = parse("1", layer="recipe")
    if wrong := [to_cf(u) for u in (sine, cosine) if to_cf(u) != to_cf(one)]:
        raise MipwrightError("recipe", f"direction takes a sine and a cosine, not {wrong[0]!r}")
    return parse("degree", layer="recipe")


DEACCUMULATE = Operation(
    "deaccumulate", deaccumulate, _deaccumulate_units, "accumulated field to a rate per second"
)
SCALE = Operation("scale", scale, _scale_units, "multiply by a number with units")
TIME_MEAN = Operation(
    "time_mean",
    time_mean,
    _over_time_units,
    "mean over each period of the output's frequency",
    resamples_time=True,
)

WEIGHTED_TIME_MEAN = Operation(
    "weighted_time_mean",
    weighted_time_mean,
    _weighted_time_mean_units,
    "mean over each period of the output's frequency, weighted by a second field",
    resamples_time=True,
    weighted=True,
)

TIME_MAX = Operation(
    "time_max",
    time_max,
    _over_time_units,
    "highest value in each period of the output's frequency, from maxima",
    resamples_time=True,
    time_method="maximum",
)

TAKE_SNAPSHOTS = Operation(
    "take_snapshots",
    take_snapshots,
    _over_time_units,
    "the snapshots at the output's frequency, from more frequent ones",
    resamples_time=True,
    time_method="point",
)

TIME_MIN = Operation(
    "time_min",
    time_min,
    _over_time_units,
    "lowest value in each period of the output's frequency, from minima",
    resamples_time=True,
    time_method="minimum",
)

TIME_CHANGE = Operation(
    "time_change",
    time_change,
    _time_change_units,
    "each time step less the one before it",
    step_before=True,
)

SURFACE_LAYER = Operation(
    "surface_layer",
    surface_layer,
    _surface_layer_units,
    "the uppermost ocean layer of depth-level data, as it is",
)

DEEPEST_LAYER = Operation(
    "deepest_layer",
    deepest_layer,
    _deepest_layer_units,
    "the deepest ocean layer with water of depth-level data, as it is",
)

LAYER_MEAN = Operation(
    "layer_mean",
    layer_mean,
    _layer_mean_units,
    "values at the edges of the ocean's layers to one in each layer, the mean of its two edges",
)

AT_DEPTH = Operation(
    "at_depth",
    at_depth,
    _at_depth_units,
    "the value at a depth in metres, linear between the levels above and below",
)

DEPTH_MEAN = Operation(
    "depth_mean",
    depth_mean,
    _depth_mean_units,
    "mean over the ocean's layers by their thickness, of all of them or down to a depth in metres",
    layer_bounds=True,
)

DEPTH_INTEGRAL = Operation(
    "depth_integral",
    depth_integral,
    _depth_integral_units,
    "sum over the ocean's layers, each times its thickness",
)

LAYER_INTEGRALS = Operation(
    "layer_integrals",
    layer_integrals,
    _layer_integrals_units,
    "sum over the ocean's layers in each of the thicker ones between depths in metres",
)

WEIGHTED_DEPTH_MEAN = Operation(
    "weighted_depth_mean",
    weighted_depth_mean,
    _weighted_depth_mean_units,
    "mean from the surface to a depth in metres, by a weight times the thickness of each layer",
    linear=False,
    layer_bounds=True,
)

AT_PRESSURE = Operation(
    "at_pressure",
    at_pressure,
    _at_pressure_units,
    "the level at a pressure in Pa, as it is",
)

ABOVE_SURFACE = Operation(
    "above_surface",
    above_surface,
    _above_surface_units,
    "pressure-level data where there is air, missing below the ground",
)

GLOBAL_MEAN = Operation(
    "global_mean",
    global_mean,
    _global_mean_units,
    "mean over all cells, weighted by their area",
)

ZONAL_MEAN = Operation(
    "zonal_mean",
    zonal_mean,
    _zonal_mean_units,
    "mean around each circle of latitude",
)

REGION_SUM = Operation(
    "region_sum",
    region_sum,
    _region_sum_units,
    "sum over the cells of the output's region, each times its area",
    over_region=True,
)

AT_LEAST = Operation(
    "at_least",
    at_least,
    _at_least_units,
    "1 where a field reaches a limit, 0 where it doesn't",
    linear=False,
)

ACROSS_LATITUDES = Operation(
    "across_latitudes",
    across_latitudes,
    _across_latitudes_units,
    "what a flow carries northward across each latitude, in each ocean basin",
    follows_paths=True,
)

OVERTURNING = Operation(
    "overturning",
    overturning,
    _overturning_units,
    "minus what a flow carries northward across each latitude, from the sea floor to each level",
    follows_paths=True,
)

THROUGH_OPENINGS = Operation(
    "through_openings",
    through_openings,
    _through_openings_units,
    "what flows into each ocean basin through its openings to others, in classes of density",
    linear=False,
    follows_paths=True,
)

OVERTURNING_BY_DENSITY = Operation(
    "overturning_by_density",
    overturning_by_density,
    _overturning_by_density_units,
    "minus the flow northward across each latitude, from the densest water to each density",
    follows_paths=True,
)

# All four count as linear, so that the right recipes give no warning about averages (ADR 0030): the
# highest of two maxima over time is the maximum of both, and a direction is averaged as its sine
# and cosine.
REGRID_MEAN = Operation(
    "regrid_mean",
    regrid_mean,
    _regrid_units,
    "the values on the cells of another grid, the mean of those that go to each",
    moves_cells=True,
)

REGRID_MAXIMUM = Operation(
    "regrid_maximum",
    regrid_maximum,
    _regrid_units,
    "the values on the cells of another grid, the highest of those that go to each",
    moves_cells=True,
)

REGRID_DIRECTION = Operation(
    "regrid_direction",
    regrid_direction,
    _regrid_direction_units,
    "a direction on the cells of another grid, that of the mean vector",
    moves_cells=True,
)

DIRECTION = Operation(
    "direction",
    direction,
    _direction_units,
    "a direction in degrees, from the means of its sine and its cosine",
)

BUILTIN = {
    op.name: op
    for op in (
        DEACCUMULATE,
        SCALE,
        TIME_MEAN,
        WEIGHTED_TIME_MEAN,
        TIME_MAX,
        TIME_MIN,
        TAKE_SNAPSHOTS,
        TIME_CHANGE,
        SURFACE_LAYER,
        DEEPEST_LAYER,
        LAYER_MEAN,
        AT_DEPTH,
        DEPTH_MEAN,
        DEPTH_INTEGRAL,
        LAYER_INTEGRALS,
        WEIGHTED_DEPTH_MEAN,
        AT_PRESSURE,
        ABOVE_SURFACE,
        GLOBAL_MEAN,
        ZONAL_MEAN,
        REGION_SUM,
        AT_LEAST,
        ACROSS_LATITUDES,
        OVERTURNING,
        THROUGH_OPENINGS,
        OVERTURNING_BY_DENSITY,
        REGRID_MEAN,
        REGRID_MAXIMUM,
        REGRID_DIRECTION,
        DIRECTION,
        WIND_SPEED,
        RELATIVE_HUMIDITY,
        SPECIFIC_HUMIDITY,
    )
}


def can_apply_factor(recipe: Recipe) -> bool:
    """Whether ``recipe`` multiplies or divides anywhere: with ``*`` or ``/``, with ``scale``, or
    maybe in an operation of a plugin, which can do anything.

    >>> from mipwright.recipe import parse
    >>> [can_apply_factor(parse(r, {"x"}, BUILTIN)) for r in ("time_mean(-x)", "x * 0.66")]
    [False, True]
    """
    return any(isinstance(node, ast.Mult | ast.Div) for node in ast.walk(recipe.tree)) or any(
        op == SCALE.name or op not in BUILTIN for op in recipe.operations
    )
