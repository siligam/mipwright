# A new operation

A recipe needs something arithmetic can't say. This page follows `surface_layer`, which takes the
uppermost layer of an ocean field, from the idea to the test.

## First: is it an operation?

| It is | Then |
|---|---|
| a fact about the model's files (wrong units, a missing value that means zero) | no: it belongs in the [model description](../reference/model-description.md) |
| something every output of a kind needs (bounds, names, a region) | no: it is finishing, and follows from the output's name |
| a choice someone made about the science | yes |

`surface_layer` is a choice: the first layer as it is, not a value interpolated to the surface.
It should be visible in the recipe.

## The function

It takes and returns data arrays in the [canonical form](../reference/canonical-form.md), so it
works for every model:

```python
def surface_layer(x: xr.DataArray) -> xr.DataArray:
    level = x.coords.get(canonical.LEVEL)
    if level is None or canonical.LEVEL not in x.dims:
        raise MipwrightError("recipe", f"surface_layer({x.name}): the input has no levels")
    kind = level.attrs.get("level_kind")
    if kind != "depth":
        raise MipwrightError(
            "recipe",
            f"surface_layer({x.name}): needs depth levels; the input's level_kind is {kind!r}",
        )
    depth = level.values if level.attrs.get("positive") == "down" else -level.values
    return x.isel({canonical.LEVEL: int(depth.argmin())}, drop=True)
```

- It reads the level coordinate, never the data. The result stays lazy.
- It doesn't trust the order of the levels. It looks for the shallowest one.
- It refuses what it can't do, and says what it got.

## What it does to units

The second function gets the inputs' units and returns the result's. It runs before any data is
read, so a recipe with the wrong units stops early:

```python
def _surface_layer_units(x: Unit) -> Unit:
    return x
```

For `deaccumulate` it is `x / parse("s", layer="recipe")`. If the operation has keywords, both
functions get them.

## Is it linear?

Would the operation on monthly means give the monthly mean of its results? For a sum, a scale or
picking a layer it does. For a square root, an exponential or a product of two inputs it doesn't:
then set `linear=False`, and a run warns when the inputs were averaged first
([ADR 0030](../adr/0030-averages-before-a-non-linear-operation.md)). `wind_speed` in
`recipe/air.py` does. Without it the operation is taken for linear and nobody is warned.
`surface_layer` picks a layer, so it leaves the default.

## Register it

```python
SURFACE_LAYER = Operation(
    "surface_layer",
    surface_layer,
    _surface_layer_units,
    "the uppermost ocean layer of depth-level data, as it is",
)
```

```toml title="pyproject.toml"
[project.entry-points."mipwright.operations"]
surface_layer = "mipwright.recipe.operations:SURFACE_LAYER"
```

Built-in operations are registered in mipwright's own `pyproject.toml` and listed in `BUILTIN`. An
operation only your model needs goes into your plugin's `pyproject.toml` in the same way, and
mipwright doesn't change. Run `uv sync` afterwards, then `mipwright plugins` shows it.

## Test it

The tests of `surface_layer` are in `tests/test_evaluate.py`. They ask:

- Is it the right layer, unchanged?
- Is it still right when the levels are stored upside down?
- Is `surface_layer(a + b)` the same as the sum of the two surface layers?
- Does it refuse data without levels, and pressure levels?
- Does a whole output finish, with the surface coordinate CMIP asks for?

## Write it down

A built-in operation needs a section on the [recipes reference page](../reference/recipes.md) with
its arguments, its units and what it refuses. `tests/test_docs_reference.py` fails until it is
there. If the choice behind it could be questioned, write a [decision record](index.md#when-to-write-a-decision-record).
[ADR 0018](../adr/0018-ocean-surface-layer.md) is the one for `surface_layer`.
