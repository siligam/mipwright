# Step by step in Python

`mipwright run` goes from the model's files to a CMIP7 file in one go. In a notebook you can take the same steps one
at a time. You can look at the values after each of them, try another recipe, or stop halfway.

!!! note "Experimental"

    This part is new, and names may still change. Tell us what you miss.

The example uses the data of the [quick start](../quickstart.md). Follow it up to step 1, then start Python in the
same folder with `uv run python`.

## One output, step by step

The output is `rsut`, the sunlight sent back to space. Its recipe is `deaccumulate(tisr - tsr)`: what came in minus what
stayed. This is one of the two files, as the model wrote it:

```python
from pathlib import Path

import xarray as xr
import yaml

from mipwright.interactive import Workbench

rsut = "atmos.rsut.tavg-u-hxy-u.mon.glb"
folder = "outdata/oifs/atm_remapped_1m"
files = [f"{folder}_tisr_1850-1850.nc", f"{folder}_tsr_1850-1850.nc"]

raw = xr.open_dataset(files[0])
print(raw)
```

```text
<xarray.Dataset> Size: 4MB
Dimensions:              (time_counter: 12, lat: 192, lon: 400, axis_nbounds: 2)
Coordinates:
  * time_counter         (time_counter) datetime64[ns] 96B 1850-01-16T12:00:0...
  * lat                  (lat) float32 768B -89.53 -88.59 -87.66 ... 88.59 89.53
  * lon                  (lon) float32 2kB 0.45 1.35 2.25 ... 357.8 358.6 359.5
Dimensions without coordinates: axis_nbounds
Data variables:
    tisr                 (time_counter, lat, lon) float32 4MB ...
    time_counter_bounds  (time_counter, axis_nbounds) datetime64[ns] 192B ...
Attributes:
    title:    Made-up data for mipwright's quick start, not output of any model
```

### 1. Read

`read` brings the variables of the recipe together in the [canonical form](../concepts/canonical-form.md):

```python
recipes = yaml.safe_load(Path("recipes.yaml").read_text())
bench = Workbench("awiesm3-lr", recipes)

data = bench.read(rsut, files)
print(data)
```

```text
<xarray.Dataset> Size: 7MB
Dimensions:      (time: 12, lat: 192, lon: 400, bound: 2)
Coordinates:
  * time         (time) datetime64[us] 96B 1850-01-16T12:00:00 ... 1850-12-16...
  * lat          (lat) float32 768B -89.53 -88.59 -87.66 ... 87.66 88.59 89.53
  * lon          (lon) float32 2kB 0.45 1.35 2.25 3.15 ... 357.8 358.6 359.5
Dimensions without coordinates: bound
Data variables:
    tisr         (time, lat, lon) float32 4MB dask.array<chunksize=(1, 192, 400), meta=np.ndarray>
    time_bounds  (time, bound) datetime64[us] 192B 1850-01-01 ... 1851-01-01
    tsr          (time, lat, lon) float32 4MB dask.array<chunksize=(1, 192, 400), meta=np.ndarray>
```

`time_counter` is now `time`, and its bounds are `time_bounds`. The variables still have the model's names. `dask.array`
means that no values were read yet. What the model description knows has been added to each variable:

```python
print(data["tisr"].attrs)
```

```text
{'units': 'J m-2', 'accumulated': '1h', 'time_method': 'mean'}
```

The file doesn't say that `tisr` is summed up over each hour (`accumulated`). The recipe needs to know it.

### 2. Make

`make` evaluates the recipe. Two variables become one:

```python
made = bench.make(rsut, data)
print(made)
print(made["rsut"].attrs)
```

```text
<xarray.Dataset> Size: 4MB
Dimensions:      (lat: 192, lon: 400, time: 12, bound: 2)
Coordinates:
  * lat          (lat) float32 768B -89.53 -88.59 -87.66 ... 87.66 88.59 89.53
  * lon          (lon) float32 2kB 0.45 1.35 2.25 3.15 ... 357.8 358.6 359.5
  * time         (time) datetime64[us] 96B 1850-01-16T12:00:00 ... 1850-12-16...
Dimensions without coordinates: bound
Data variables:
    rsut         (time, lat, lon) float32 4MB dask.array<chunksize=(1, 192, 400), meta=np.ndarray>
    time_bounds  (time, bound) datetime64[us] 192B 1850-01-01 ... 1851-01-01
{'units': 'J m-2 s-1'}
```

The units follow from the recipe: `J m-2` divided by the seconds of an hour.

### 3. View

`view` shows the result as CMIP asks for it:

```python
out = made.mip.view(rsut)
print(out)
```

```text
<xarray.Dataset> Size: 4MB
Dimensions:    (time: 12, lat: 192, lon: 400, bnds: 2)
Coordinates:
  * time       (time) datetime64[us] 96B 1850-01-16T12:00:00 ... 1850-12-16T1...
  * lat        (lat) float64 2kB -89.53 -88.59 -87.66 ... 87.66 88.59 89.53
  * lon        (lon) float64 3kB 0.45 1.35 2.25 3.15 ... 356.9 357.8 358.6 359.6
Dimensions without coordinates: bnds
Data variables:
    rsut       (time, lat, lon) float32 4MB dask.array<chunksize=(1, 192, 400), meta=np.ndarray>
    lat_bnds   (lat, bnds) float64 3kB -90.0 -89.06 -89.06 ... 89.06 89.06 90.0
    lon_bnds   (lon, bnds) float64 6kB 0.0 0.9 0.9 1.8 ... 359.1 359.1 360.0
    time_bnds  (time, bnds) datetime64[us] 192B 1850-01-01 ... 1851-01-01
```

The bounds have CMIP's names, and latitude and longitude have got theirs. The variable has everything the CMIP7 table says
about it, and its values are in `W m-2`:

```python
print(out["rsut"])
```

```text
<xarray.DataArray 'rsut' (time: 12, lat: 192, lon: 400)> Size: 4MB
dask.array<getitem, shape=(12, 192, 400), dtype=float32, chunksize=(1, 192, 400), chunktype=numpy.ndarray>
Coordinates:
  * time     (time) datetime64[us] 96B 1850-01-16T12:00:00 ... 1850-12-16T12:...
  * lat      (lat) float64 2kB -89.53 -88.59 -87.66 -86.72 ... 87.66 88.59 89.53
  * lon      (lon) float64 3kB 0.45 1.35 2.25 3.15 ... 356.9 357.8 358.6 359.6
Attributes:
    standard_name:  toa_outgoing_shortwave_flux
    long_name:      TOA Outgoing Shortwave Radiation
    comment:        at the top of the atmosphere
    units:          W m-2
    cell_methods:   area: time: mean
    cell_measures:  area: areacella
```

Each step gives a normal `xarray.Dataset`, so you can select, calculate and plot as always. Values are computed when you
ask for them:

```python
out["rsut"].mean("time").plot()
```

`Workbench` knows the model. The part behind `.mip` knows only CMIP, and importing `mipwright.interactive` gives it to
every dataset.

## What is missing?

`check` works on any dataset, at any step. It reads no values. For the file as the model wrote it:

```python
print(raw.mip.check(rsut))
```

```text
atmos.rsut.tavg-u-hxy-u.mon.glb: native form, 5 problems
  dimension 'axis_nbounds' is not canonical (known: bound, category, cell, lat, level, lon, time, vertex)
  dimension 'time_counter' is not canonical (known: bound, category, cell, lat, level, lon, time, vertex)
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

For an output on the atmosphere's model levels, the terms of the formula say which of CMIP's coordinates it is. If they fit none,
because the surface pressure is missing for example, the report says that, and nothing else about CMIP's side.

!!! warning "It can't say that the values are right"

    With `tsr - tisr` in place of `tisr - tsr`, and the right units, `check` finds nothing, and every value has the wrong
    sign. A dataset doesn't say how it was calculated. Look at the values, and put the formula into a recipe, where
    someone else can review it.

    Look at the units as well: xarray doesn't work them out ([below](#calculate-with-units)).

## Calculate with units

A recipe works out the units by itself. When you calculate by hand, xarray doesn't. It keeps the old ones, so the
values change and the units don't:

```python
gone = data["tisr"] - data["tsr"]  # J m-2, summed up over an hour
print((gone / 3600).attrs["units"])
```

```text
J m-2
```

Here `check` would notice, because `J m-2` can't become `W m-2`. After `x * 2`, nobody would.

[pint-xarray](https://pint-xarray.readthedocs.io/) can work them out, if the number has units too. Import
`cf_xarray.units` first: it teaches pint to read units as CF writes them, such as `J m-2`.

```python
import cf_xarray.units
import pint_xarray

hour = cf_xarray.units.units.Quantity(3600, "s")
flux = (gone.pint.quantify() / hour).pint.dequantify("cf")
print(flux.attrs["units"])

mine = data[["time_bounds"]].assign(rsut=flux)
print(mine.mip.check(rsut))
```

```text
J m-2 s-1
atmos.rsut.tavg-u-hxy-u.mon.glb: canonical form, no problems
  next: ds.mip.view shows it as CMIP wants it
```

`quantify` moves the units from the attributes into the data, and `dequantify("cf")` moves them back. Do that before you go
on with `check` or `view`, which read the attributes. A plot made before `dequantify` has the units on its axis.

These packages and matplotlib, for the plots, don't come with mipwright. The quick start's `uv sync` installs them. In an
environment of your own, add `pint-xarray cf-xarray matplotlib`.

!!! warning "Salinity"

    For `cf_xarray`, `psu` is the same as `1`. For CMIP, salinity is in `1E-03`, grams per kilogram. So 35 psu turned into `1`
    becomes 35000 in the output. Don't convert salinity with pint. The number is right already, only its units need another
    name: `so.assign_attrs(units="1E-03")`.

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
