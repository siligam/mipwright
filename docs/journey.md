# The journey of one output

This page follows one output from the model's files to a checked CMIP7 file, stage by stage:
the monthly mean near-surface air temperature of AWI-ESM3,
`atmos.tas.tavg-h2m-hxy-u.mon.glb`. At the end we look at three more outputs and what changes
for them.

The name is CMIP7's *branded name*, in five parts: the realm (`atmos`), the variable (`tas`), its
branding (`tavg-h2m-hxy-u`: a time average, at 2 m height, on a horizontal grid), the frequency
(`mon`) and the region (`glb`, the whole globe). mipwright looks everything else up from it.

The output shown here comes from a small sample laid out like AWI-ESM3's files, with 4 × 8 grid
points in place of the real 192 × 400. It is made for mipwright's tests, which turn one check off for it: that
the grid has [as many cells as its label says](using/refusals.md#a-grid-with-another-number-of-cells-than-its-label).
To try something yourself, take the [quick start](quickstart.md).

## What you write

Three files say everything about this output, and each comes from a different person.

The **model description** (`model.yaml`, in the model's plugin) says that OpenIFS writes `2t` in
a stream of monthly files, on a grid that XIOS remapped to a regular latitude-longitude grid:

```yaml title="model.yaml"
grids:
  oifs_remapped:
    provider: in_file      # the grid is in the files themselves
    layout: regular
    label: g271            # the grid's CMIP7 label
    nominal_resolution: 100 km
streams:
  oifs_1m:
    grid: oifs_remapped
    files: oifs/atm_remapped_1m_{variable}_{year}-{year}.nc
    frequency: mon
variables:
  2t:
    streams: [oifs_1m, oifs_1h, oifs_3h_pt]  # monthly, hourly and 3-hourly (left out above)
```

The **recipe** (`recipes.yaml`) says that CMIP's `tas` is the model's `2t`. The backticks are
there because `2t` doesn't start with a letter:

```yaml title="recipes.yaml"
atmos.tas.tavg-h2m-hxy-u.mon.glb: "`2t`"
```

The **run file** (`run.yaml`) says who made the data, where it is and which years to write:

```yaml title="run.yaml"
model: awiesm3-lr
recipes: recipes.yaml
identity:
  activity_id: CMIP
  institution_id: AWI
  source_id: AWI-ESM3-5-2-cc-LR
  experiment_id: esm-hist
  variant_label: r1i1p1f1
  license_id: CC-BY-4.0
  parent:
    variant_label: r1i1p1f1
    time_units: days since 1850-01-01
    branch_time_in_parent: 1826
    branch_time_in_child: 0
input:
  directory: outdata
  years: [1850, 1851]
output:
  root: cmorized
```

Nothing else is needed. In particular, nobody writes `air_temperature`, `days since 1850-01-01`,
`height = 2 m` or any of the file's global attributes: they follow from the CMIP tables, the
CMIP7 vocabularies and the run file.

## Ask first: `mipwright diagnose`

Before writing anything, ask mipwright what it would do:

```console
$ mipwright diagnose run.yaml --only atmos.tas.tavg-h2m-hxy-u.mon.glb
diagnose run.yaml (model awiesm3-lr)
CMIP tables DR-1.2.2.6-v1.0.1, vocabulary 2.5.11, universe 3.4.12
ok   atmos.tas.tavg-h2m-hxy-u.mon.glb
  recipe   ok
    note: 2t: stream oifs_1m (the output's frequency)
  spec     ok
  identity ok
  files    ok
    note: 2t: 2 file(s)
  read     ok
    note: 2t: time=24, lat=4, lon=8; units K
    note: time: 24 steps, 1850-01-16 12:00:00 to 1851-12-16 12:00:00, with bounds
  years    ok
  time     ok
    note: 2t: steps mon (stream oifs_1m, time bounds)
    note: 2t: mean (file)
  units    ok
    note: recipe gives K
  finish   ok
    note: would write cmorized/MIP-DRS7/CMIP7/CMIP/AWI/AWI-ESM3-5-2-cc-LR/esm-hist/r1i1p1f1/glb/mon/tas/tavg-h2m-hxy-u/g271/v20261221/tas_tavg-h2m-hxy-u_mon_glb_g271_AWI-ESM3-5-2-cc-LR_esm-hist_r1i1p1f1_185001-185112.nc
not checked: the written file (diagnose writes nothing)
```

Each line is a stage, and the notes say what it found. The rest of this page goes through them
in order.

<figure class="mw-figure">
--8<-- "i3-stages.svg"
<figcaption>The stages, as on the <a href="why.md">Why</a> page. <code>diagnose</code> runs the
first nine on the real input and writes nothing; <code>run</code> runs the same nine, then writes
the file and its record.</figcaption>
</figure>

## Before any data is read

**1. recipe.** The recipe is parsed against the model's variables. `2t` is one. It is in three
streams, and the output is monthly, so it is read from the monthly one, `oifs_1m`. A name the model
doesn't have, or an operation mipwright doesn't know, stops here, and the message lists the names
the model does have.

**2. spec.** mipwright compiles what CMIP asks for `tas_tavg-h2m-hxy-u`, from the CMOR tables
and the data request. The answer is a *spec*: units `K`, `standard_name: air_temperature`,
`cell_methods: area: time: mean`, and three axes:

| axis | from the table | finished by the kind |
|---|---|---|
| `lat lon` | longitude, latitude | `regular_xy`, because the grid's layout is `regular` |
| `time` | time, with bounds | `time` |
| `height` | `height2m`, a single value of 2 m | `scalar` |

The model description says which layout the grid has, so no file is opened for this. The same
table entry on a model's native mesh would get the `unstructured_xy` kind in place of
`regular_xy`, and nothing else would change.

**3. identity.** The run file's identity is checked against the CMIP7 vocabularies: the
institution, the source, the experiment and its parent, the variant label, the grid label `g271`.
From them and the spec, mipwright builds the output's path and its global attributes, as
`write` will, and checks them.

**4. files.** The stream's file pattern, with the run's years, names the files:
`oifs/atm_remapped_1m_2t_1850-1850.nc` and `..._1851-1851.nc`. Every missing file is listed, not
only the first.

## Reading

**5. read.** The model's *reader* (the `xios` reader, part of the AWI-ESM3 plugin) opens the
files and returns the data in the *canonical form*: the one layout the rest of mipwright reads,
whichever model it came from. Here, that means renaming XIOS's `time_counter` to `time`, dropping
`time_centered`, and turning XIOS's `online_operation: average` into `time_method: mean`. Nothing
else from the model's attributes is kept. mipwright then checks that the data is in this form, and that the grid
has the number of cells `g271` is registered with.

The two years are joined lazily, one month per chunk. No values are read yet: only times,
coordinates and attributes, for the checks. The values are read once, chunk by chunk, when the
file is written.

<figure class="mw-figure">
--8<-- "i4-tas-journey.svg"
<figcaption><code>tas</code> at three points of its journey. The reader changes only what is
the model's own way of writing things. Everything in the right-hand column that is new comes
from the CMIP tables, the vocabularies or the run file, never from the model's
attributes.</figcaption>
</figure>

**6. years.** The data must cover the run from its first day to its last. The time bounds say it
starts on 1 January 1850 and ends on 1 January 1852, so it does. This stage exists because a
missing file at either end leaves no gap in the time series, and the reader couldn't see it. A
file holding more than the run asks for is fine: the extra time steps are cut.

## Before computing

**7. time.** Two checks on time. First, each time step is as long as the stream's frequency
says: the bounds give a month for each of the 24 steps, and `oifs_1m` is monthly. Second, the
way the input was sampled in time fits what the output asks for: `2t` is a mean (the file says
so), and `cell_methods` asks for a time mean. Had the file not said, and the model description
neither, mipwright would assume a mean, and say so in the record.

**8. units.** The recipe's units follow from its inputs: `2t` is in `K`, and so is `tas`. A
recipe whose units can't become the spec's units stops here, before any value is computed.

## Computing

**9. finish.** The recipe is evaluated (here, simply `2t`) and the result is *finished*: renamed
to `tas`, converted to the spec's units, and each axis handed to its kind. The `time` kind writes
`days since 1850-01-01` and turns `time_bounds` into `time_bnds`. The `regular_xy` kind writes
the latitudes and longitudes as doubles and adds their bounds. The `scalar` kind adds `height`.
Then the variable's attributes come from the spec, and every check runs:

```text
variable.attrs       pass        time.attrs        pass
variable.dimensions  pass        time.increasing   pass
coordinates.type     pass        time.bounds       pass
region               na          time.frequency    pass
regular_xy.attrs     pass        time.middle       pass
regular_xy.values    pass        scalar.value      pass
regular_xy.bounds    pass
```

A failing check stops the output and names the check.

## Run only

**10. write.** `mipwright run` writes the file under a temporary name, reads it back, runs every
check again on what is on disk, plus the CMIP7 vocabularies' check of the global attributes, and
only then gives the file its name. A file that fails is removed. The path and the file name come
from the CMIP7 vocabularies:

```text
cmorized/MIP-DRS7/CMIP7/CMIP/AWI/AWI-ESM3-5-2-cc-LR/esm-hist/r1i1p1f1/glb/mon/tas/
  tavg-h2m-hxy-u/g271/v20261221/
  tas_tavg-h2m-hxy-u_mon_glb_g271_AWI-ESM3-5-2-cc-LR_esm-hist_r1i1p1f1_185001-185112.nc
```

This run is short. One of more than 8 GB is written as
[several files](using/running.md#a-long-run-becomes-several-files), cut between years.

**11. record.** Next to the outputs, under `cmorized/records/v20261221/`, each file gets a run
record. It has the file's `tracking_id`, so [`mipwright record`](using/records.md#the-record-of-a-file)
finds it even after the file was renamed. It says which code and which CMIP7 tables made the file, which files were read and from which
stream, their size and date, what the recipe was, how the units were converted, how each input was sampled in time and
where that came from, the result of every check, and the mean, minimum and maximum of the values.
Shortened, for a run at the model's real grid size:

```json
{
  "mipwright": "0.12.0",
  "cmip": {"era": "cmip7", "tables": "DR-1.2.2.6-v1.0.1", "vocabulary": "2.5.11", "universe": "3.4.12", "tested": true},
  "code": {
    "awiesm3": {"version": "0.12.0", "source": "sha256:0e21d8737cdccf70"},
    "mipwright": {"version": "0.12.0", "source": "sha256:41f28475dde5b8ff"}
  },
  "tracking_id": "hdl:21.14107/f6635404-8a1a-4aa9-918d-3792e8321f04",
  "branded": "atmos.tas.tavg-h2m-hxy-u.mon.glb",
  "recipe": "`2t`",
  "inputs": {
    "2t": {
      "stream": "oifs_1m (the output's frequency)",
      "files": [".../atm_remapped_1m_2t_1850-1850.nc", ".../atm_remapped_1m_2t_1851-1851.nc"],
      "units": "K",
      "time_method": "mean"
    }
  },
  "input_files": {
    ".../atm_remapped_1m_2t_1850-1850.nc": {"size": 7372800, "modified": "2026-12-20T10:15:00Z"},
    "...": "..."
  },
  "derived_units": "K",
  "output_units": "K",
  "conversion": {"scale": 1.0, "offset": 0.0},
  "time_method": {"2t": "mean (file)"},
  "checks": {"variable.attrs": "pass", "...": "...", "scalar.value": "pass"},
  "values": {"mean": 287.7, "minimum": 247.0, "maximum": 302.2, "weights": ["area"]}
}
```

`run` ends with a table of these values, for someone who knows the model to look at: no check can tell
that a flux has the wrong sign. [The run record](using/records.md) explains every entry.

When mipwright had to assume something, the record says so in its own entry
(`assumed_time_method`, `assumed_scale`), so that it can be reviewed later.

## When something is wrong

Here is the same run with two mistakes: a typo in the recipe (`` `2m` `` for `` `2t` ``), and the
`tsr` file of 1851 missing, which the solar radiation output `rsut` needs. `diagnose` reports
both outputs in one pass, and every stage that can still run, runs:

```console
$ mipwright diagnose run.yaml
FAIL atmos.tas.tavg-h2m-hxy-u.mon.glb
  recipe   failed
    [recipe] '`2m`': 1 problem
    no input '2m'; inputs: 2t, CO2f, CO3, DFe, DIC, ...
  spec     skipped
    note: needs the recipe stage
  ...
FAIL atmos.rsut.tavg-u-hxy-u.mon.glb
  recipe   ok
  spec     ok
  identity ok
  files    failed
    [model] atmos.rsut.tavg-u-hxy-u.mon.glb: 1 input file(s) missing
    .../outdata/oifs/atm_remapped_1m_tsr_1851-1851.nc
  read     skipped
    note: needs the files stage
  ...
```

The part in brackets says which layer the problem is in, so which file to open: `[recipe]` is
`recipes.yaml`, `[model]` is the model's files or its description.

A recipe that gets the science wrong in a way the units can see stops before any value is
computed. `rsut` can be made from `tisr` and `tsr`, but it needs `deaccumulate(tisr - tsr)`, because
the model sums both fields over each hour. Without `deaccumulate`:

```console
  units    failed
    [recipe] rsut: can't convert 'J m-2' to 'W m-2' (energy per area is not power per area: J m-2 is missing a time division)
```

## Three more outputs: what changes

The stages are the same for every output. What changes is what each stage finds.

**`atmos.rsut.tavg-u-hxy-u.mon.glb`, a computed output.** The recipe
`deaccumulate(tisr - tsr)` reads two variables. Both are in the stream `oifs_1m_accumulated`,
whose description says `accumulated: 1h`, and the reader puts that on the data. So
`deaccumulate` knows to divide by 3600 seconds, and the units stage finds `J m-2 s-1`, which is
`W m-2`. The record keeps both inputs' files and the accumulation period. (The recipes that come
with AWI-ESM3 read `rsut` from a file on the native grid, which needs no calculation.)

**`ocnBgchem.phyc.tavg-ol-hxy-sea.mon.glb`, on the ocean mesh.** `PhyC + DiaC`, carbon in two
kinds of phytoplankton, from FESOM2 and REcoM. Four things are different, and none of them is in
the recipe:

- The grid is the CORE3 mesh, with `layout: unstructured`, so the spec gets the
  `unstructured_xy` kind. It writes a cell index `i` with `latitude`, `longitude` and the cells'
  corners, in place of `lat` and `lon`.
- The table asks for `olevel`, a generic ocean level. The grid says which kind it is
  (`levels: {olevel: depth_coord}`), so the `depth` kind finishes it. The level bounds come from
  the mesh, because the files don't have them.
- REcoM writes the units as `[mmol/m3]`, which is not CF. The model description corrects it to
  `mmol m-3`, with the reason, and the record says the units were corrected and why. If a
  later model version writes different units, the correction no longer matches and the read
  stage says so. The finish stage converts to the table's `mol m-3`.
- `PhyC` is in a monthly and in a daily stream. The output is monthly, so the monthly stream is
  read.

**`ocnBgchem.intpbn.tavg-u-hxy-sea.mon.30S-90S`, a region.** `NNAn + NNAd`, nitrogen taken up by
phytoplankton, south of 30°S only. The region is the last part of the name, and nothing in the
recipe. After the kinds have finished the plane, mipwright keeps the cells between 90°S and 30°S
and numbers them again from 0. The `region` check, `na` for `tas`, now has something to check.

None of these outputs needed a change to mipwright's core. The ocean mesh, the generic level and
the units correction are facts in AWI-ESM3's model description; the region and the accumulation
follow from the name and from those facts.
