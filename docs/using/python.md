# Step by step in Python

`mipwright run` goes from the model's files to a CMIP7 file in one go. In a notebook you can take the same steps one
at a time. You can look at the values after each of them, try another recipe, or stop halfway.

!!! note "Experimental"

    This part is new, and names may still change. Tell us what you miss.

The example uses the data of the [quick start](../quickstart.md). Follow it up to step 1, then start Python in the
same folder with `uv run python`.

## Four steps

```python
from pathlib import Path

import xarray as xr
import yaml

from mipwright.interactive import Workbench

rsut = "atmos.rsut.tavg-u-hxy-u.mon.glb"
recipes = yaml.safe_load(Path("recipes.yaml").read_text())
folder = "outdata/oifs/atm_remapped_1m"
files = [f"{folder}_tisr_1850-1850.nc", f"{folder}_tsr_1850-1850.nc"]

bench = Workbench("awiesm3-lr", recipes)
data = bench.read(rsut, files)
made = bench.make(rsut, data)
out = made.mip.view(rsut)
```

| Step | What you get |
|---|---|
| `bench.read` | the model's variables, still with their own names, in the [canonical form](../concepts/canonical-form.md) |
| `bench.make` | the recipe's result, one variable |
| `made.mip.view` | the same data as CMIP asks for it: names, units, axes and attributes |

Each result is a normal `xarray.Dataset`, and nothing is computed before you ask for values:

```python
out["rsut"].mean("time").plot()
```

`Workbench` knows the model. The part behind `.mip` knows only CMIP, and importing `mipwright.interactive` gives it to
every dataset.

## What is missing?

`check` works on any dataset, at any step. It reads no values. For a file as the model wrote it:

```python
raw = xr.open_dataset(files[0])
print(raw.mip.check(rsut))
```

```text
atmos.rsut.tavg-u-hxy-u.mon.glb: native form, 5 problems
  dimension 'axis_nbounds' is not canonical (known: bound, cell, lat, level, lon, time, vertex)
  dimension 'time_counter' is not canonical (known: bound, cell, lat, level, lon, time, vertex)
  time_counter_bounds: no units
  time_counter_bounds: dimensions axis_nbounds, time_counter are not canonical
  tisr: dimensions time_counter are not canonical
  next: Workbench.read brings a model's files to the canonical form
  not checked: the values, years or levels missing at an end, global attributes
```

The last line is the same in every report, and left out below.

You can also calculate something yourself in between, and ask again. Here the division by an hour was forgotten:

```python
mine = data[["time_bounds"]].assign(rsut=data["tisr"] - data["tsr"])
print(mine.mip.check(rsut))
```

```text
atmos.rsut.tavg-u-hxy-u.mon.glb: canonical form, 1 problem
  rsut: can't convert 'J m-2' to 'W m-2' (energy per area is not power per area: J m-2 is missing a time division)
```

For `out`, it finds nothing:

```python
print(out.mip.check(rsut))
```

```text
atmos.rsut.tavg-u-hxy-u.mon.glb: cmip form, no problems
  next: for a file with a record, mipwright run
```

It also works on a CMIP file that is already there, whoever made it.

!!! warning "It can't say that the values are right"

    With `tsr - tisr` in place of `tisr - tsr`, and the right units, `check` finds nothing, and every value has the wrong
    sign. A dataset doesn't say how it was calculated. Look at the values, and put the formula into a recipe, where
    someone else can review it.

    xarray keeps the attributes when you calculate: after `x / 3600` the units are the old ones. Set
    them yourself, or leave the calculation to a recipe, which works the units out.

## Try another recipe

Recipes can be changed at any time:

```python
bench.recipes[rsut] = "deaccumulate(tisr) - deaccumulate(tsr)"
again = bench.make(rsut, bench.read(rsut, files))
```

`make` refuses what a run refuses, such as snapshots for a mean. What a run only warns about is a Python warning.
[Writing recipes](recipes.md) says what a recipe can contain.

## An ocean grid

Some grids are built from files of their own. Say where they are, as under `input.grids` in the
[run file](run-file.md):

```python
bench = Workbench("awiesm3-lr", recipes, grids={"core3": "/path/to/mesh"})
```

## Then write the files

Only `mipwright run` writes files. Each file gets [a record](records.md) that says what it was made from, and nobody can
know that for a dataset you may have changed on the way. So when the recipe is good, put it into `recipes.yaml` and
[run it](running.md).

A run also checks what the steps here leave out: that the files cover all your years, and the global attributes. For one
or two years, choose them yourself: `data.sel(time="1850")`.

[Python](../reference/python.md#step-by-step) lists everything there is.
