# When mipwright says no

mipwright would rather stop than write a file that is quietly wrong. Each refusal says what it
found, names the part at fault in brackets, and lists every problem of its kind at once. This
page collects the ones you are most likely to meet, stage by stage, with what to do about each.
Where a refusal comes from a design decision, the decision record explains why.

The messages below are real. Long paths are shortened to `...`.

## recipe

The recipe is parsed against the model's variables and the known operations. No file is opened.

### A name the model doesn't have

A close match is suggested, otherwise all names are listed:

```text
[recipe] 'NPPn + NNPd': 1 problem
  - no input 'NNPd'; did you mean 'NPPd'?
```

### A depth that isn't the output's

```text
[recipe] ocnBgchem.expc.tavg-d100m-hxy-sea.mon.glb: the output is at 100 m, and the recipe takes the value at 1000 m
```

Change `depth` in `at_depth`, or the name of the output. For an output at a pressure, `at_pressure` is checked in the same way, in Pa.

### An operation or syntax a recipe doesn't have

```text
[recipe] 'max(`2t`)': 1 problem
  - no operation 'max'; operations: above_surface, across_latitudes, at_depth, at_least, at_pressure, deaccumulate, deepest_layer, depth_integral, depth_mean, direction, global_mean, layer_integrals, layer_mean, overturning, overturning_by_density, region_sum, regrid_direction, regrid_maximum, regrid_mean, relative_humidity, scale, specific_humidity, surface_layer, take_snapshots, through_openings, time_change, time_max, time_mean, time_min, weighted_depth_mean, weighted_time_mean, wind_speed, zonal_mean
[recipe] 'NPPn ** 2': 1 problem
  - not allowed in a recipe: 'NPPn ** 2'
```

A recipe is one expression of names, numbers, `+ - * /` and operations
([ADR 0004](../adr/0004-recipes-are-expressions.md)). An operation a model needs can be added
by a plugin.

### Units that can't be added

```text
[recipe] 'tisr + `2t`': 1 problem
  - tisr + `2t`: can't add 'K' to 'J m-2'
```

Usually a wrong variable. Units come from the inputs and each operation
([ADR 0008](../adr/0008-operation-units-and-accumulation.md)).

### Part of a recipe inside `time_mean`, part outside

```text
[recipe] 'time_mean(NPPn) + NPPd': 1 problem
  - NPPd: outside time_mean, on the input's time axis; put every input inside time_mean
```

Write `time_mean(NPPn + NPPd)` ([ADR 0017](../adr/0017-time-mean-in-recipes.md)). Only fields of the grid, which have no time axis,
may stand outside ([ADR 0083](../adr/0083-a-grids-fields-beside-a-mean.md)).

### No stream to read from

```text
[recipe] NPPn: in streams fesom_mon (mon), fesom_day (day), none at the output's frequency yr; name one in the recipe, in backticks: `NPPn@fesom_mon`
```

Name the stream, and average it if it is finer than the output: `` time_mean(`NPPn@fesom_mon`) ``.
A stream the variable isn't in is refused too
([ADR 0020](../adr/0020-streams.md); see [Writing recipes](recipes.md#which-stream-an-input-is-read-from)).

### A number for another region

Some models write their own mean or sum over a region. The model description says which region it is, with
`one_number_for`, and the output has to be for the same one:

```text
  recipe   failed
    [recipe] seaIce.siarea.tavg-u-hm-u.mon.sh: inputs that don't fit the output's region
    siarean: the model's number for nh, the output is for sh
```

Take the variable for the right region. If the message says `outside region_sum, the only operation that keeps to the region
(nh)`, the recipe would mix in cells of the other hemisphere: put the field inside
[`region_sum`](../reference/recipes.md#region_sumx-area). For Antarctica (`ata`) and Greenland (`grl`) it says `a field; no
operation makes one number for ata from it yet`. Then the model has to write that number itself
([ADR 0052](../adr/0052-numbers-the-model-has-made.md)).

### A derived input that doesn't fit

A [derived input](../reference/model-description.md#derived) is made by a recipe of its own, maybe from files on another grid. It has to fit the
other inputs:

```text
[model] derived input offset: ocean.tos.tavg-u-hxy-sea.mon.glb: doesn't fit the other inputs
  - it has the cells of grid other, the recipe is on g; only an input without cells can come from another grid
```

Take the mean or the sum over the cells in its recipe, or use inputs from one grid. The same message comes for other time steps or levels.

### An output's name that says another grid

The name after the `@` of an [output on several grids](../reference/recipes.md#one-output-on-several-grids) has to be the
grid that the recipe's inputs are on:

```text
  recipe   failed
    [recipe] ocean.areacello.ti-u-hxy-u.fx.glb@nodes: its inputs are on grid 'faces', but its name says 'nodes'
```

Correct the name or the recipe. If two recipes would write the same file, because their grids have the same label, the
message is `another recipe would write the same file`, and it names the other one.

### Inputs that need two readers

A stream can have a reader of its own, but one output is read by one reader:

```text
  recipe   failed
    [model] atmos.tas.tavg-h2m-hxy-u.mon.glb: its inputs need 2 readers; an output is read by one
    air: stream a, reader netcdf
    land: stream l, reader text
```

Look for an input from the same part of the model ([ADR 0053](../adr/0053-a-stream-can-name-its-reader.md)).

## spec

What CMIP7 asks for the output, from its branded name.

```text
  spec     failed
    [spec] atmos.tas.tavg-h2m-hxy-u.mon.gbl: 1 problem
    region 'gbl' is not a CMIP7 region (glb, 30S-90S, nh, sh, ata, grl)
```

A branded name has five parts, `realm.variable.branding.frequency.region`, and each must be one
CMIP7 knows. Check the name against the data request. A wrong name in the recipes file is a
wrong name everywhere: fix it there.

## identity and the run file

The run file is checked when it is loaded, before any output, with every problem listed:

```text
[edge] .../bad.yaml: problems in the run file
  - selct: unknown key (known: model, recipes, identity, input, output, select, cmip)
  - input.years: [1851, 1850], expected [first, last]
  - identity.parent: esm-hist has a parent (esm-piControl); describe the branch
```

Names are checked against the CMIP7 vocabularies:

```text
  - identity.institution_id: 'AWl' is not a CMIP7 institution
```

The `identity` stage of each output then builds its path and global attributes and checks those
too. See [The run file](run-file.md).

### An activity that isn't the experiment's

Each experiment belongs to one activity
([ADR 0023](../adr/0023-rules-taken-from-cmor.md)):

```text
  - identity.activity_id: esm-hist belongs to CMIP, not ScenarioMIP
```

Write the activity the message names, or check that `experiment_id` is the one you ran.

### A parent for an experiment that has none

```text
  - identity.parent: piControl-spinup has no parent in CMIP7; remove it
```

Delete the `parent` section, often left over from a copied run file.

### A name that is there twice

```text
[edge] .../run.yaml: problems in the run file
  - recipes: .../recipes.yaml: atmos.tas.tavg-h2m-hxy-u.mon.glb: there 2 times, on lines 1 and 3
```

Delete one of the two. YAML readers usually take the last one without a word, so a recipe further down would replace
the one you are looking at. The same goes for the run file itself, and for the model description, where the message
starts with `[model]` ([ADR 0065](../adr/0065-a-name-that-is-there-twice.md)).

### A run file from before version 0.1.0

```text
  - identity.nominal_resolution: belongs to each grid; say it in the model description (grids.<name>.nominal_resolution) and remove it here
```

Delete the line. If the model description doesn't have the grid's resolution yet, add it there
([ADR 0031](../adr/0031-nominal-resolution-belongs-to-the-grid.md)).

### Vocabulary and tables

The run file's `cmip` section, or its absence, decides which CMOR tables and which CMIP7
vocabulary the run uses ([ADR 0024](../adr/0024-choosing-table-and-vocabulary-versions.md)). That
is settled while the file is loaded, before the identity, which can only be checked against a
vocabulary. If one of the two can't be used, neither is chosen and the run stops.

#### The vocabulary and the descriptions aren't installed

This is what a new setup sees when
`versions install` was skipped:

```text
[edge] .../run.yaml: problems in the run file
  - cmip.tables: the descriptions for tables DR-1.2.2.6-v1.0.1 can't be used (dreq_descriptions.json is missing); run: mipwright versions install
  - cmip.vocabulary: cmip7 vocabulary 2.5.13 is not installed; run: mipwright versions install
```

Run the command in the messages, where there is network. The descriptions are the texts the data
request has for each output. They aren't part of mipwright, because the data request states no
licence. A version the run file names is never
replaced by another one:

```text
  - cmip.vocabulary: cmip7 vocabulary 2.5.99 is not installed; run: mipwright versions install 2.5.99
```

#### The tables aren't installed

Only one release comes with mipwright. Any other has to be
installed once:

```text
  - cmip.tables: tables DR-1.2.2.5-v1.0.1 are not installed; run: mipwright versions install DR-1.2.2.5-v1.0.1
```

#### The installed tables were changed

mipwright compares them with their checksums whenever a run
uses them, so an edited or incomplete copy can't slip into your files:

```text
  - cmip.tables: the installed tables DR-1.2.2.5-v1.0.2 are damaged (CMIP7_atmos.json is not as it was installed); run: mipwright versions install DR-1.2.2.5-v1.0.2
```

The command puts the release back as it was published. If the message says that a table
is missing, a newer mipwright reads more tables than the one that installed the release. The same
command adds them.

#### The vocabulary is installed without its universe

The universe is the second database each vocabulary is built with:

```text
  - cmip.vocabulary: cmip7 vocabulary 2.5.12 is installed without its universe (3.4.15); run: mipwright versions install 2.5.12
```

The same command fetches the part that is missing.

#### Something `cmip` can't say

An unknown key, or `latest` or anything else that isn't a full version:

```text
  - cmip.universe: unknown key (known: tables, vocabulary)
  - cmip.tables: 'DR-1.3' is not a fixed version like DR-1.2.2.6-v1.0.1; mipwright versions update writes the newest versions' numbers into the run file
  - cmip.vocabulary: 'latest' is not a fixed version like 2.5.13; mipwright versions update writes the newest versions' numbers into the run file
```

The universe follows from the vocabulary, so there is nothing to set for it. For the newest
tables and vocabulary, run [`mipwright versions update`](run-file.md#tables-and-vocabulary-versions).

#### Tables this mipwright can't read

This one comes from `versions install`, not from a run:

```console
$ mipwright versions install DR-1.2.2.3-v1.0.5
... downloading tables DR-1.2.2.3-v1.0.5
[spec] tables DR-1.2.2.3-v1.0.5 have a layout this mipwright can't read
  - CMIP7_coordinate.json: 'climatology' is a bool, not a str (time2 and 2 more)
```

Releases before `DR-1.2.2.3-v1.0.6` are laid out differently, and mipwright would misread them.
Nothing is installed. Use that release or a later one. If a later one is refused, it needs a
newer mipwright.

#### A second version in one process

The command line loads one run file, so you only meet
this when you drive mipwright from Python and load run files that name different versions:

```text
  - cmip.tables: already using tables DR-1.2.2.6-v1.0.1, one process can't use DR-1.2.2.5-v1.0.2 as well; run them separately
  - cmip.vocabulary: already using cmip7 2.5.13, one process can't use cmip7 2.5.12 as well; run them separately
```

Give each combination of versions its own process.

## files

Every file the output needs, for every year of the run. All missing files are listed, not only
the first:

```text
  files    failed
    [model] atmos.rsut.tavg-u-hxy-u.mon.glb: 1 input file(s) missing
    .../outdata/oifs/atm_remapped_1m_tsr_1851-1851.nc
```

Copy the file, or check `input.directory` and `input.years`. If the files are there under
another name, the model description's file pattern is wrong: that is for the plugin's author.

## read

The model's reader opens the files. The common refusals here are about units:

```text
  read     failed
    [model] DIC: units '[mmol/m3]' are not CF (brackets); write a units_correction in the model description
```

A model that writes units mipwright can't read, or writes none, needs a correction or a
declaration in its description, with a reason. A correction names the units it expects to find.
When a new model version writes something else, the correction no longer matches and is
refused, so it can be checked ([ADR 0006](../adr/0006-units.md)).

### A calendar the model description doesn't expect

```text
  read     failed
    [model] atmos.tas.tavg-h2m-hxy-u.mon.glb: the model description says calendar 'noleap', the files 'gregorian'
```

One of the two is wrong. Find out which calendar the model ran with. If it's the one in the
files, correct `calendar` in the model description. If the files name it wrongly, the reader has
to set the right one.

### Files of different years that don't agree

```text
  read     failed
    [model] 2t: its files don't agree
    units: K in atm_remapped_1m_2t_1850-1850.nc; degC in atm_remapped_1m_2t_1851-1851.nc
```

The files of one variable are joined over the years, so they must have the same units, time method, cells and
levels. mipwright doesn't convert or reorder a part of them: find out what changed in the model run between these
years. If only the attribute is wrong, correct it in a copy of the file
([ADR 0068](../adr/0068-files-that-are-joined-agree.md)).

### Coordinates in radians

```text
  read     failed
    [canonical] the xios reader returned a dataset that isn't canonical
    lat spans -1.56 to 1.56 and lon 0.00785 to 6.28: radians? (a global grid in degrees spans more)
```

The reader has to convert the centres and corners of the cells to degrees. mipwright can only tell for a
grid that goes around the globe.

### A grid with another number of cells than its label

```text
  read     failed
    [model] atmos.tas.tavg-h2m-hxy-u.mon.glb: grid 'oifs_remapped' has 64800 cells (180 x 360) in the data, but its label g271 is registered with 76800; to find the right label: mipwright grids --cells 64800
```

CMIP7 registers each grid label with its number of cells, and the data has another one. Either `label` in the
model description is wrong, or the files are on another grid than you think. If no registered grid has your number
of cells, the grid has to be registered first ([ADR 0049](../adr/0049-as-many-cells-as-the-label-says.md)).

### A variable without cells

```text
  - volo: no horizontal dimension; if it is the model's mean or sum over a region, say which: one_number_for
```

If the model wrote one number for a region, give the variable its region in the model description. If it should be a
field, the reader has lost its cells. When no input has cells, the message is `the data read is without a horizontal
dimension`.

### A mask with other time steps

A [mask that changes](../plugin/model.md#a-mask-that-changes-in-time) needs a value for each time step of the data:

```text
[model] atmos.ts.tavg-u-hxy-lnd.day.glb: mask snow doesn't fit the data
  - other time steps; the first is 1850-01-16T12:00:00, where the data has 1850-01-01T12:00:00
```

The mask's variable is read at the frequency of the data, if the model writes it so. Look at its streams, and whether both files
cover the same time.

### The run file doesn't say where a grid's files are

```text
  read     failed
    [edge] grid 'core3': the run file doesn't say where the mesh is; add input.grids: {core3: <folder with fesom.mesh.diag.nc>}
```

Add it to the run file. For FESOM it is the `meshpath` of the run's `namelist.config`.

## years

The data must cover the run from its first day to its last:

```text
  years    failed
    [model] atmos.tas.tavg-h2m-hxy-u.mon.glb: the data doesn't cover the run (1850-1851; time bounds): missing files?
    ends 1851-10-01, before 1852-01-01
```

A year cut short, or a file missing at the start or end of the span: either the data isn't
complete yet, or the span is wrong. For a test on part of a year, set `input.months`.

Snapshots have no time bounds, so their stamps are compared. A model may stamp a snapshot at either
end of a time step. That is why the first and the last one may be up to one step away from the ends
of the run, and no more. A snapshot at the very end, 1851-01-01 00:00 for a run over 1850, belongs to
the next run and doesn't count. When one may be missing at the start, `diagnose` and the run record
say so ([`assumed_start`](records.md#assumptions-in-the-open)):

```text
  years    failed
    [model] atmos.tas.tpt-h2m-hxy-u.3hr.glb: the data doesn't cover the run (1850-1850; time stamps, no bounds): missing files?
    ends 1850-02-01, more than one step (3 h) before 1851-01-01
```

### No time step before the run

`time_change` takes each step less the one before it. For the first step of the run that one is in the
file of the year before. If the file isn't there, the output is written, but its first step has no value:

```text
warning: time_change: no time step before 1850-01-01, so the first one has no value; not there: outdata/oifs/atmos_day_snw_1849-1849.nc
```

In a simulation's first year that is right. In a later one, the file is missing: add it, and write the output again.

## time

How each input was sampled in time must fit what the output asks for
([ADR 0015](../adr/0015-time-methods.md)).

### A mean from snapshots

A `tavg` output can't be made from instantaneous samples
([ADR 0022](../adr/0022-no-means-from-point-samples.md)):

```text
  time     failed
    [model] atmos.tas.tavg-h2m-hxy-u.mon.glb: the output is a time mean ('area: time: mean'); inputs sampled otherwise can't make it (a mean is not made from instantaneous samples (ADR 0022): have the model write means, or use the output's point (tpt) version if the data request has one)
    2t: point (file)
```

### Snapshots with time bounds

Bounds mean each value stands for an interval, which a snapshot
doesn't:

```text
  time     failed
    [model] atmos.tas.tavg-h2m-hxy-u.mon.glb: point (instantaneous) inputs with time bounds: the reader treats them as means
    2t
```

Either the method or the reader is wrong. Both are for the plugin's author.

### A maximum from means

```text
  time     failed
    [model] atmos.hurs.tmax-h2m-hxy-u.day.glb: the output is a time maximum ('area: mean time: maximum'); inputs sampled otherwise can't make it (the maximum of some means is not the true one, unless each mean is a single time step of the model: then say so with time_step on the stream (ADR 0058))
    2d@oifs_1h: mean (file)
    2t@oifs_1h: mean (file)
```

Read a stream of maxima. If the model's time step is as long as each mean, say so in the model description:
[`time_step`](../reference/model-description.md#streams). The maximum of `pr` is made from hourly means for every
model, and refuses means of another length.

### The file and the model description disagree

They name different time methods (`the file says time method 'maximum', the model description
'mean'`). One of them is wrong, and only a person can say which.

### An input at another frequency than the output

Daily input for a monthly output needs
`time_mean`, and the refusal writes the recipe for you:

```text
  time     failed
    [recipe] seaIce.siconc.tavg-u-hxy-u.mon.glb: the output is mon, its input comes more often; average it in the recipe: time_mean(a_ice)
    a_ice: stream fesom_ice_day is day
```

Monthly input can't make a daily output at all; read a stream at the output's frequency.

### The wrong operation over time

`time_mean` makes means, `time_max` maxima and `time_min` minima. A
monthly maximum from daily maxima needs `time_max`:

```text
  time     failed
    [recipe] atmos.tas.tmax-h2m-hxy-u.mon.glb: the output is a time maximum ('area: mean time: maximum'); time_mean can't make it; use time_max
```

The mean of daily maxima (`tmaxavg`) needs daily steps. Hourly maxima, or a monthly one, give
other numbers:

```text
  time     failed
    [recipe] atmos.sfcWind.tmaxavg-h10m-hxy-u.mon.glb: the output is made of the maximum of each day ('area: mean time: maximum within days time: mean over days'), and the input's steps are not days, e.g. 0.04167 days; read a daily stream of time method maximum
```

For snapshots it is `take_snapshots`, which picks them from more frequent ones. It can't make them from means
([Time methods](../concepts/time-methods.md)):

```text
  time     failed
    [recipe] atmos.uas.tpt-h10m-hxy-u.6hr.glb: the output is 6hr, its input comes more often; pick the snapshots in the recipe: take_snapshots(`10u@oifs_3h_pt`)
      - 10u@oifs_3h_pt: stream oifs_3h_pt is 3hr
```

If one of the output's snapshots isn't in the files, it names the two it lies between:

```text
[recipe] take_snapshots(u): the snapshots of the output are not all there, one every 6 h
  - 1850-01-01 06:00:00 to 1850-01-01 18:00:00
```

### Time steps that don't fit the stream

A stream declared monthly whose steps aren't a month
long is refused, with how many steps are off and by how much. Usually a stream pointing at the
wrong files.

### A time mean over a gap

`time_mean`, `time_max` and `time_min` refuse a period their input doesn't
cover from start to end, and list the first ones:

```text
[recipe] time_mean(a_ice): the input doesn't cover each mon
  - the input doesn't cover each mon from start to end (gap or partial mon): 1850-03: steps from 1850-03-01 00:00:00 to 1850-03-02 00:00:00
```

### A time mean with a mask that changes

A day outside the mask is missing, and one missing day makes the whole month missing:

```text
[recipe] seaIce.snd.tavg-u-hxy-sn.mon.glb: time_mean with an input whose mask changes in time (h_snow: snow_on_ice): one step outside makes the whole period missing. If its value there is known, say so in the model description (outside); or read a stream at the output's frequency
```

An area or an amount is 0 where there is none, and [`outside`](../plugin/model.md#a-mask-that-changes-in-time) says so. A
thickness or a temperature has no value there: don't give it one.

`weighted_time_mean` takes such a field if the days outside have no weight. If they may have one, it says so:

```text
[recipe] landIce.tsn.tavg-u-hxy-lnd.mon.glb: weighted_time_mean with an input whose mask changes in time (tsns: snow): a step outside may have a weight, which makes the whole period missing. The weight has to be a variable with the same mask and the value 0 outside, said in the model description (outside)
```

[A field and its weight](../plugin/model.md#a-mask-that-changes-in-time) shows how to describe the weight.

### A weight that changes nothing

`weighted_time_mean` needs several input steps in each period. With monthly input for a monthly output the weight
would cancel out, and the result would be the plain mean:

```text
[recipe] weighted_time_mean(uice, a_ice): a mon with a single input step, where a weight changes nothing; read a finer stream
```

If the model has a finer stream too, name it: `` weighted_time_mean(`uice@fesom_day`, `a_ice@fesom_day`) ``.

### A change over a gap

`time_change` refuses time steps that don't follow each other, since the step before would be another one:

```text
[recipe] time_change(snw): the time steps don't follow each other, so the one before is another one
  - 1850-03-01 00:00:00 to 1850-03-02 00:00:00
```

## units

The recipe's units must convert to the table's. This runs before any value is computed:

```text
  units    failed
    [recipe] rsut: can't convert 'J m-2' to 'W m-2' (energy per area is not power per area: J m-2 is missing a time division)
```

Here `deaccumulate` is missing. If the inputs' units are wrong instead, the read stage's notes
show where they came from.

### A mass fraction where CMIP wants moles

```text
[recipe] co2: CMIP asks for a mole fraction (mol mol-1)
  - co2 is a mass fraction (kg*kg-1): multiply by the molar masses, air / gas
```

Both are plain numbers, so no conversion can see the difference. Put the molar masses into the recipe, for CO2
`co2 * 28.9644 / 44.0095` ([ADR 0071](../adr/0071-mass-and-mole-fractions.md)).

## finish

The result is evaluated, every axis is finished by its kind, and every check runs. By now the
recipe, the units and the time steps have been checked, so a failed check here is rarer. It
names itself: `[finish] <output>: 1 check(s) failed`, then the check and what it found. A check
names an axis (`regular_xy.bounds`, `time.bounds`) or the variable (`variable.attrs`), and the
fix is usually in what the model description or the reader say about that axis. For a region, a band
with no cell in it is refused here too ([ADR 0021](../adr/0021-regions.md)).

The first three below are for things CMOR would refuse or quietly correct
([ADR 0023](../adr/0023-rules-taken-from-cmor.md)). The values come from the model's files as the
reader passes them on, so the fix is in the files or the reader.

### A calendar CMIP doesn't take

```text
  finish   failed
    [finish] atmos.tas.tavg-h2m-hxy-u.mon.glb: 1 check(s) failed
    time.attrs: time: calendar 'all_leap' is not one CMIP takes (standard, proleptic_gregorian, noleap, 365_day, julian, 360_day)
```

The calendar is a fact about the model run. If the files name it wrongly, the reader has to set
the right one.

### Longitude cells that cover more than a circle

```text
  finish   failed
    [finish] atmos.tas.tavg-h2m-hxy-u.mon.glb: 1 check(s) failed
    regular_xy.bounds: lon_bnds: cells span 420 degrees, more than a circle
```

The cells are made from the longitudes of the data, so look at those: unevenly spaced longitudes
can do this.

### A time that isn't in the middle of its bounds

```text
  finish   failed
    [finish] atmos.tas.tavg-h2m-hxy-u.mon.glb: 1 check(s) failed
    time.middle: time: 24 time(s) not in the middle of their bounds, e.g. 1850-01-21T12:00:00.000000000 is 5 days off; the reader must give the middle
```

mipwright doesn't move the time there itself, because this often means wrong bounds or a stamp
at the end of the interval, and only the reader knows which.

### A region across 0° E

```text
  finish   failed
    [finish] atmos.tas.tavg-h2m-hxy-u.mon.glb: 1 check(s) failed
    regular_xy.bounds: lon: a region across 0 E, whose 301.5 degree gap the bounds of its neighbours would fill
```

Longitudes are written from 0 to 360, so such a region falls into two pieces, one at each end of
the axis. The cells at the gap would get bounds that reach across it. mipwright can't write this
region on a regular grid yet.

### A year too large for one file

A long run is written as
[several files](running.md#a-long-run-becomes-several-files), but a year is never split. The official
checker wants the index of a file's chunks before the data, which holds for up to 64 chunks, so a
large year gets large ones. netCDF stores chunks of at most 4.3 GB. Hourly output on all of CORE3's
levels is too much:

```text
[edge] 8760 time steps are too many for one file: in at most 64 chunks, each would be 5.7 GB, and netCDF stores at most 4.3 GB; at most 6592 steps fit. A year is not split over files: write it in parts, with input.months in several run files
```

A single time step can be too large as well, such as 90 levels of a grid with 5 km cells. No choice of
years or months helps then:

```text
[edge] one time step has 7.5 GB, and netCDF stores at most 4.3 GB in one piece; mipwright keeps a time step in one piece, so it can't write this output
```

## write (run only)

### The file is already there

```text
[edge] .../tas_tavg-h2m-hxy-u_mon_glb_g271_AWI-ESM3-5-2-cc-LR_esm-hist_r1i1p1f1_185001-185112.nc exists; refusing to overwrite it
```

Remove the file, or write a new version ([Nothing is overwritten](running.md#nothing-is-overwritten)).

### Other files cover the same time

```text
[edge] .../tas_tavg-h2m-hxy-u_mon_glb_g271_AWI-ESM3-5-2-cc-LR_esm-hist_r1i1p1f1_185001-186012.nc covers time that other files of this output already have; remove them, or write a new version
  - tas_tavg-h2m-hxy-u_mon_glb_g271_AWI-ESM3-5-2-cc-LR_esm-hist_r1i1p1f1_185001-185112.nc
```

Often this is a short test run in the same version. Give test runs an `output.root` of their own.

### The file can't be written, or fails its checks

A written file that fails its checks on disk is removed, and the error lists every failed check.

```text
[edge] can't write .../tas_tavg-h2m-hxy-u_mon_glb_g271_AWI-ESM3-5-2-cc-LR_esm-hist_r1i1p1f1_185001-185112.nc: NetCDF: HDF error; either the output can't be stored (disk full, quota?) or an input file is damaged
```

The model's values are read while the output is written, and netCDF gives the same error for a
full disk and for a damaged input file. Look at the free space and your quota first.

### A file without any value

```text
[edge] tas_tavg-h2m-hxy-u_mon_glb_g271_AWI-ESM3-5-2-cc-LR_esm-hist_r1i1p1f1_185001-185112.nc: the written file fails its checks
  - values: every value is missing
```

Look at the input first: does the model's file have values for these years? If it does, the recipe or a mask removes all of
them. In an output of several files each of them needs a value. `diagnose` reads no values, so it can't find this
([ADR 0069](../adr/0069-an-output-has-values.md)).
