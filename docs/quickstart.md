# Quick start

You don't need a model, or its data, to try mipwright. A small script makes up a year of model
output. You turn it into two CMIP7 files, and the official CMIP7 checker has the last word.

<figure class="mw-figure">
--8<-- "i18-quickstart.svg"
<figcaption>Five steps, one command each. Everything stays in
<code>examples/quickstart/</code>.</figcaption>
</figure>

## Before you start

You need git and [uv](https://docs.astral.sh/uv/), which also installs the right Python.

```sh
git clone https://github.com/siligam/mipwright.git
cd mipwright
uv sync                             # mipwright, its example model and the checker
uv run mipwright versions install   # the names CMIP7 has registered, and its descriptions
uv run esgvoc use cmip7@2.5.13 universe@3.4.16   # the same names, for the official checker
cd examples/quickstart
```

All but the two `cd` need network. The rest of this page doesn't.

mipwright finds the names it installed by itself. The official checker uses the version that is
active for your account in [esgvoc](https://github.com/ESGF/esgf-vocab), the library both get them
from, and `esgvoc use` sets it. If you already use esgvoc, `uv run esgvoc status` shows what is
active now, so you can set it back afterwards.

## 1. Make some model output

```console
$ uv run python make_sample.py
wrote outdata/oifs/atm_remapped_1m_2t_1850-1850.nc
wrote outdata/oifs/atm_remapped_1m_tisr_1850-1850.nc
wrote outdata/oifs/atm_remapped_1m_tsr_1850-1850.nc
```

Three variables, twelve monthly means each, on a grid of 192 × 400 points: the temperature at 2 m
(`2t`), the sunlight that comes in at the top of the atmosphere (`tisr`), and the part of it that
stays (`tsr`). The files are laid out like the ones AWI-ESM3 writes, with the model's own names
and units. That is why mipwright can read them with the AWI-ESM3 plugin that is already here.

!!! warning "Made-up data under a real model's name"

    The values come from a few short formulas. CMIP7 only accepts registered models, so the
    files borrow the identity of AWI-ESM3. The sample files say in their `title` that they are
    made up, but the CMIP7 files made from them don't. Try things out with them, but don't
    share or publish them.

## 2. Ask what mipwright would do

Two small files are ready next to the script. `recipes.yaml` says how each CMIP7 output is made
from the model's variables:

```yaml title="recipes.yaml"
# CMIP7 output: how it is made from the model's variables
atmos.tas.tavg-h2m-hxy-u.mon.glb: "`2t`" # (1)!
atmos.rsut.tavg-u-hxy-u.mon.glb: deaccumulate(tisr - tsr) # (2)!
```

1.  A recipe is a formula, and in a formula `2t` would look like a number. The backticks say it is a
    name. The quotes are for YAML, where a value can't start with a backtick.
2.  On the left is CMIP7's name for the output: realm, variable, branding, frequency and region. On
    the right, `tisr` and `tsr` are plain words, so they need no backticks.

CMIP's `tas` is simply the model's `2t`. `rsut`, the sunlight sent back to space, is what came in
minus what stayed. The model adds up its sunlight over every hour, in J m-2, and
`deaccumulate` turns that into W m-2.

`run.yaml` says whose data this is, where it is and which years to write.
[The run file](using/run-file.md) explains it line by line. For now, leave it as it is, and ask:

```console
$ uv run mipwright diagnose run.yaml
diagnose .../run.yaml (model awiesm3-lr)
CMIP tables DR-1.2.2.6-v1.0.1, vocabulary 2.5.13, universe 3.4.16
ok   atmos.rsut.tavg-u-hxy-u.mon.glb
  recipe   ok
    note: tisr: stream oifs_1m_accumulated (its only stream)
    note: tsr: stream oifs_1m_accumulated (its only stream)
  spec     ok
  ...
  units    ok
    note: recipe gives J m-2 s-1
  finish   ok
    note: would write .../rsut_tavg-u-hxy-u_mon_glb_g271_AWI-ESM3-5-2-cc-LR_esm-hist_r1i1p1f1_185001-185012.nc
ok   atmos.tas.tavg-h2m-hxy-u.mon.glb
  recipe   ok
    note: 2t: stream oifs_1m (the output's frequency)
  ...
not checked: the written file (diagnose writes nothing)
```

`diagnose` goes through every stage with the real files and writes nothing. Two times `ok`: both
outputs can be written.

??? note "What each stage asks"

    | stage | the question |
    |---|---|
    | `recipe` | Does the model have these variables, and which files are they in? |
    | `spec` | What does CMIP7 ask for under this name? |
    | `identity` | Whose data is it, and what will the file be called? |
    | `files` | Is every file there, for every year? |
    | `read` | Can the files be read, and are their units clear? |
    | `years` | Does the data cover the run from its first day to its last? |
    | `time` | Was the input sampled the way the output needs, as a mean or a snapshot? |
    | `units` | Do the recipe's units convert to CMIP's? |
    | `finish` | With CMIP's names and axes on it, does the result pass every check? |

    [Reading a diagnose report](using/diagnose.md) has more.

### Now break it

This is the best way to get to know mipwright. In `recipes.yaml`, forget about the hourly sums
and write `rsut` as a plain difference:

```yaml title="recipes.yaml"
atmos.rsut.tavg-u-hxy-u.mon.glb: tisr - tsr
```

Ask again, this time about that output only:

```console
$ uv run mipwright diagnose run.yaml --only atmos.rsut.tavg-u-hxy-u.mon.glb
FAIL atmos.rsut.tavg-u-hxy-u.mon.glb
  recipe   ok
  ...
  units    failed
    [recipe] rsut: can't convert 'J m-2' to 'W m-2' (energy per area is not power per area: J m-2 is missing a time division)
  finish   skipped
    note: needs the units stage
```

The recipe is valid and all the files are there, but the result would have been 3600 times too
large. mipwright saw it from the units, before computing anything. `[recipe]` says which file to
open. Put `deaccumulate(tisr - tsr)` back.

## 3. Write the files

```console
$ uv run mipwright run run.yaml
ok   atmos.rsut.tavg-u-hxy-u.mon.glb -> .../rsut_tavg-u-hxy-u_mon_glb_g271_AWI-ESM3-5-2-cc-LR_esm-hist_r1i1p1f1_185001-185012.nc
ok   atmos.tas.tavg-h2m-hxy-u.mon.glb -> .../tas_tavg-h2m-hxy-u_mon_glb_g271_AWI-ESM3-5-2-cc-LR_esm-hist_r1i1p1f1_185001-185012.nc

                                        mean     minimum     maximum
atmos.rsut.tavg-u-hxy-u.mon.glb        112.6           0       296.6  W m-2, positive up
atmos.tas.tavg-h2m-hxy-u.mon.glb       287.7         247       302.2  K

note: 2 outputs name areacella on grid g271 for the area of the cells, and there is no such file yet (no recipe writes it)
```

The table is for you to look at: no check can tell whether a flux has the right sign
([more](using/running.md#look-at-the-values)). The note is no problem here. For files you publish, the area of the cells
belongs with them ([more](using/running.md#are-the-cell-areas-there)).

The files are below `cmorized/`, in the directories CMIP7 prescribes. `cmorized/records/` has, by version, a
record for each: what was read, how it was computed, and the result of every check.

Run it a second time and both outputs fail, because mipwright never overwrites a file. To start
over, delete `cmorized/`.

## 4. Look at them

```console
$ uv run python look.py
rsut: TOA Outgoing Shortwave Radiation
  size         {'time': 12, 'lat': 192, 'lon': 400}
  coordinates  lat, lon, time
  cell_methods area: time: mean
  global mean  112.6 W m-2
tas: Near-Surface Air Temperature
  size         {'time': 12, 'lat': 192, 'lon': 400}
  coordinates  height, lat, lon, time
  cell_methods area: time: mean
  global mean  287.7 K
```

`tas` now has a `height` of 2 m, and both have CMIP's names, descriptions and `cell_methods`. You
wrote none of that: it follows from the CMIP7 tables. The numbers make sense too. 287.7 K is about
15 °C, and without `deaccumulate` the 112.6 W m-2 would have been about 400&nbsp;000.

<figure class="mw-figure">
--8<-- "i19-quickstart-output.svg"
<figcaption>What is in the two files, from the South Pole to the North Pole. The summer hemisphere
is warmer, and sends more sunlight back. In the polar night there is no sunlight to
send.</figcaption>
</figure>

## 5. Ask the official checker

mipwright checked both files as it wrote them. But it shouldn't be the judge of its own work, so
ask the checker of the World Climate Research Programme, which `uv sync` installed as well:

```console
$ uv run compliance-checker -t wcrp_cmip7:1.0 $(find cmorized -name "*.nc")
...
All tests passed!
...
All tests passed!
```

Once for each file. You have written CMIP7 files.

## Where to go next

- [The journey of one output](journey.md) follows `tas` through every stage you just saw go by.
- [Explore an output](explore.md) shows what any other output of AWI-ESM3 is made from.
- [Using mipwright](using/index.md) is for when you have a real run.
- [Adding your model](plugin/index.md) is for when mipwright doesn't know your model yet.
