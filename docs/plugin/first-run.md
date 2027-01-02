# 6. The first real run

The kit is green. Now the plugin meets the real output, on the machine where it lives.

## A run file

A run file says what changes with every run: who made the data, where the files are and which
years to write. AWI-ESM3's example, `examples/awiesm3/run.yaml`:

```yaml title="examples/awiesm3/run.yaml"
model: awiesm3-lr
recipes: src/awiesm3/recipes.yaml
identity:
  activity_id: CMIP
  institution_id: AWI
  source_id: AWI-ESM3-5-2-cc-LR
  experiment_id: esm-hist
  variant_label: r1i1p1f1
  license_id: CC-BY-4.0
  parent:   # esm-hist branches from esm-piControl (the vocabulary names it)
    variant_label: r1i1p1f1
    time_units: days since 1850-01-01
    branch_time_in_parent: 1826
    branch_time_in_child: 0
input:
  directory: outdata   # relative to this file: the run's outdata (oifs/, fesom/, lpj_guess/ below it)
  years: [1850, 1851]
  grids:
    core3: /path/to/fesom2/core3   # the FESOM mesh: the run's meshpath (namelist.config)
    core3_triangles: /path/to/fesom2/core3   # the same mesh, for what FESOM has on its triangles
    lpj_guess: outdata/oifs/atmos_day_minmax_tasmax_1850-1850.nc   # any OpenIFS file on the native grid
    lpj_guess_soil: outdata   # the run's outdata, for LPJ-GUESS's soil layers
    oifs_regular_cells: outdata/oifs/atm_remapped_1m_2t_1850-1850.nc   # any OpenIFS file on the regular grid
    oifs_co2: /path/to/co2_input4MIPs_..._gm_1750-2022.nc   # CMIP's CO2 of each year, only for a run that follows it
    oifs_ch4: /path/to/ch4_input4MIPs_..._gm_1750-2022.nc   # the same for CH4
    oifs_n2o: /path/to/n2o_input4MIPs_..._gm_1750-2022.nc   # the same for N2O
    oifs_cfc12: /path/to/cfc12_input4MIPs_..._gm_1750-2022.nc   # the same for CFC-12
    oifs_gas_climatology: /path/to/oifs-48r1/ifsdata/greenhouse_gas_climatology_48r1.nc   # how much less of them there is higher up
    oifs_gas_levels: /path/to/oifs-48r1   # the folder with that and the table of the model levels, for CH4 and N2O on them
    oifs_height: outdata/oifs/atmos_mon_land_orog_1850-1850.nc   # the height of the surface, of any year
    oifs_land_share: outdata/oifs/atm_remapped_1m_lsm_1850-1850.nc   # the share of land, of any year
    oifs_levels: /path/to/oifs-48r1/vtables/vtable_L91   # OpenIFS's table of model levels, in the run's input
    oifs_edges: /path/to/oifs-48r1/vtables/vtable_L91   # the same table, for the edges between the levels
output:
  root: cmorized
```

The years must be covered from their first day to their last. A file missing at either end
leaves no gap the reader could see, so the run checks that. For a short test,
`input.months: [4, 5]` narrows the span. Data beyond the span is cut away, and `diagnose`
says so.

## diagnose: everything, all at once

```console
$ mipwright diagnose run.yaml
```

`diagnose` runs every stage `mipwright run` runs, on the real files, and writes nothing. It
doesn't stop at the first problem. It goes through every output and reports everything in one
pass. With many outputs, add `--jobs auto` to look at several at a time. On the small
sample of [the journey](../journey.md), `tas` looks like this:

```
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
```

Read the notes, not only the `ok`s. They show what the plugin decided: which stream, how many
files, which units and where they came from, and how the time was sampled. A wrong stream or a
time method that says "assumed" is easier to spot here than in the written file.
[The journey of one output](../journey.md) walks through every stage.

## A round of the loop

Take the units correction off `DIC` again and diagnose its output:

```
FAIL ocnBgchem.dissic.tavg-ol-hxy-sea.mon.glb
  recipe   ok
    note: DIC: stream fesom_mon (its only stream)
  spec     ok
  identity ok
  files    ok
    note: DIC: 2 file(s)
  read     failed
    [model] DIC: units '[mmol/m3]' are not CF (brackets); write a units_correction in the model description
  years    skipped
    note: needs the read stage
  ...
```

It's the same message the kit gave, and `[model]` again points at `model.yaml`. Put the
correction back and the read note says what happened to the units:

```
  read     ok
    note: DIC: time=24, cell=6, level=4; units mmol m-3 (corrected: REcoM writes units in brackets, which is not CF)
  ...
  units    ok
    note: recipe gives mmol m-3; converted by scale 0.001, offset 0.0
```

Some problems can only show up where the output lives. Run on a laptop, the same file stops
at the mesh:

```
  read     failed
    [model] grid 'core3': no fesom.mesh.diag.nc in /path/to/fesom2/core3
```

That is why diagnose runs on the real machine.

## Where to look

The bracket at the start of each problem names the part at fault
([Reading a diagnose report](../using/diagnose.md) has the picture and more examples):

| bracket | where to look |
|---------|---------------|
| `[model]` | `model.yaml`, or the reader or grid provider |
| `[canonical]` | what the reader returns |
| `[recipe]` | `recipes.yaml` |
| `[spec]` | the CMIP7 tables and vocabularies: a name or axis they don't have |
| `[finish]` | a check on the finished output: an axis, its bounds, a region |
| `[edge]` | the run file or the command line: identity, global attributes, `--only` |
| `[plugin]` | packaging: entry points that clash or don't load |

## Then run

When `diagnose` is clean:

```console
$ mipwright run run.yaml
```

Both commands take `--only <branded name>` (repeatable) to work on one output at a time.
`diagnose --json` gives the same report as data, for scripts and agents.

`run` ends with a table of each output's mean, minimum and maximum. For a new plugin, read it line by
line. A flux with the wrong sign or a factor that is off passes every check, and shows here
([Look at the values](../using/running.md#look-at-the-values)).

You will change the plugin after that, and write again. Five commands help with it:

- `mipwright status run.yaml` says which outputs are done, and which were made before your last change.
- `mipwright watch run.yaml` shows the same on a full screen while a run goes on.
- `mipwright run run.yaml --missing` writes only what isn't there yet, after a failure for example.
- `mipwright compare` takes two versions of the outputs and says what your change did to the values.
- `mipwright crosscheck` checks related outputs against each other: is the monthly mean the mean of the daily values?

[Following a run](../using/following.md) explains the first two, [Running](../using/running.md#after-a-failure) the
third, and [Comparing outputs](../using/comparing.md) the last two.

## Checklist

- [ ] [Looked at the output](output.md): snapshots, missing values, definitions and signs.
- [ ] Entry points for the model and reader (and grid provider). `mipwright plugins` lists them.
- [ ] `model.yaml`: grids with registered labels, their nominal resolution and a description, one stream per set of files
  (grid, pattern, frequency), every variable in its streams.
- [ ] Units: missing ones declared, wrong ones corrected, with a reason.
- [ ] Reader: lazy, canonical, degrees, units through `resolve`, model facts carried.
- [ ] Time: is a mean stamped in the middle or at the end? Bounds from the file or from the stamps.
- [ ] Sampling: mean or snapshot, for each stream. `time_review` is empty.
- [ ] Files: does `{year}` name a year's files, edge months included? If not, `FileFinder`.
- [ ] Definitions: someone who knows the model has read `definition_review`, and each recipe means what
  CMIP says.
- [ ] Signs: someone who knows the model has read `sign_review`, and the fluxes in the test
  files have the model's signs.
- [ ] Scales: `factor_review` is empty.
- [ ] Conformance test over two years passes, plus one test per fact found the hard way.
- [ ] `mipwright diagnose` is clean on real output, then `mipwright run`.
- [ ] `mipwright crosscheck` finds no difference, or none that you can't explain.
- [ ] Someone who knows the model has looked at the table of values.
