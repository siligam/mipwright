# 2. Describing the model

`model.yaml` says what the model writes. It holds facts, not code, and each fact is written
once, in the place where it is true. Some facts are about a set of files: these files are
monthly, on this grid. Those belong to a **stream**. Others are about a quantity, wherever it is
written: this field's units are wrong in a known way. Those belong to a **variable**. Streams sit
on **grids**.

<figure class="mw-figure">
--8<-- "i5-model-anatomy.svg"
<figcaption>Part of AWI-ESM3's description. A variable is in one or more streams, and a stream
is on a grid. <code>NPPn</code> is written monthly and daily, so it is in two streams. Below
each part are the facts that belong there.</figcaption>
</figure>

Start from what the model was told to write, not from a directory listing. For AWI-ESM3 that is
XIOS's `file_def`. For other models it's the output namelist.

## The top

```yaml title="model.yaml"
name: awiesm3-lr
calendar: gregorian
reader: xios
```

The name is what run files refer to. The reader is the one registered under that name
([step 1](package.md)).

The calendar is the one the model ran with. mipwright compares it with the calendar in the files
and refuses the run when they differ, because then one of the two is wrong.

## Grids

```yaml title="model.yaml"
grids:
  oifs_remapped:
    provider: in_file          # the coordinates are in every file
    layout: regular            # lat, lon
    label: g271                # the grid's registered CMIP7 label
    nominal_resolution: 100 km # CMIP's class for the size of the cells
    description: OpenIFS TCO95 interpolated by XIOS to 400 longitude x 192 latitude points
  core3:
    provider: fesom_mesh       # built from FESOM's mesh files
    layout: unstructured       # cells
    label: g236
    nominal_resolution: 100 km
    levels: {olevel: depth_coord}
    fields: [cell_area, level_area, edge_area, level_thickness, cell_thickness, sea_floor_depth]
    description: FESOM2 CORE3 unstructured mesh (220509 nodes, 47 z-levels)
```

`label` must be a grid label CMIP7 knows. `mipwright grids` lists them, and finds one by its number of
cells:

```console
$ mipwright grids --cells 220509
g236     220509  glb        Horizontal grid cell with a unstructured triangular grid type.
```

If several fit, compare the description and the region. If none does, the grid has to be registered
with CMIP7 first. When the files are read, a grid with another number of cells than its label is refused. `description` goes into each written file's `grid` attribute.

`levels` says what CMIP7's generic ocean level (`olevel`) is on this grid: depth. For the atmosphere's model levels (`alevel`), it is the name
of the coordinate with the model's formula, such as `alternate_hybrid_sigma` for `p = ap + b*ps`. A model with output at the edges between these levels
(`alevhalf`) names the coordinate for them too, `alternate_hybrid_sigma_half`. `fields` lists what the grid provider can give besides coordinates. Recipes use those like
variables: alone for fixed fields such as `areacello`, or together with variables, for a mean weighted
by `cell_area` for example.

FESOM has some fields, such as the stress on the ocean, on the triangles between the nodes. Those are
other cells with another label (`g238`), so they are a grid of their own, `core3_triangles`, though the
mesh is the same.

Neither grid says where the mesh files are, because that differs by machine. The run file does, in
`input.grids`, for each of them.

Another grid, `oifs_native`, holds the daily extremes on OpenIFS's own grid. The vegetation model uses
the same cells, but its files don't have all of them, so it has an entry of its own, `lpj_guess`, with
another provider.

The wave model has cells that no label fits. Its grid has no `label` and says where its values can go:

```yaml title="model.yaml"
  waves:
    provider: wave_cells
    layout: unstructured
    nominal_resolution: 100 km
    moves_to: one_degree       # a regular grid, with the label g150
```

A recipe moves them, with `regrid_mean` or one like it, and the provider knows which cells go where
([ADR 0098](../adr/0098-values-on-the-cells-of-another-grid.md)).

### Nominal resolution

`nominal_resolution` isn't the distance between grid points. CMIP takes the longest distance between
two corners of each cell, averages it over all cells, weighted by their area, and puts the result into
a class:

| Mean, in km | Class |
|---|---|
| below 16 | `10 km` and finer |
| 16 to 36 | `25 km` |
| 36 to 72 | `50 km` |
| 72 to 160 | `100 km` |
| 160 to 360 | `250 km` |
| above 360 | `500 km` and coarser |

So a grid of 80 km triangles is `100 km`: its cells are 125 km from corner to corner. Each grid has its
own, because an atmosphere and an ocean seldom have the same
([ADR 0031](../adr/0031-nominal-resolution-belongs-to-the-grid.md)).

## Streams

```yaml title="model.yaml"
streams:
  oifs_1m:
    grid: oifs_remapped
    files: oifs/atm_remapped_1m_{variable}_{year}-{year}.nc
    frequency: mon
  oifs_1m_accumulated:         # the same files, for fields summed over each model step
    grid: oifs_remapped
    files: oifs/atm_remapped_1m_{variable}_{year}-{year}.nc
    frequency: mon
    accumulated: 1h
  fesom_mon:
    grid: core3
    files: fesom/{variable}.fesom.{year}.nc
    frequency: mon
```

- `files`: the pattern, relative to the run's input directory. `{year}` is the year and
  `{variable}` the variable's name in the files. For a pattern this can't express, see
  [finding a year's files](reader.md#finding-a-years-files).
- `frequency`: `1hr`, `3hr`, `6hr`, `day`, `mon`, `yr` or `dec`. The run checks it against the time
  steps it actually reads.
- `accumulated`: the period over which a field is summed. OpenIFS's radiation fields are summed
  over each one-hour model step. That is a fact about how these files were written, so it sits
  on the stream, and `oifs_1m_accumulated` exists just to say it.
- `time_method`: how the fields were sampled in time (`mean`, `point`, `maximum`, `minimum`,
  `sum`). XIOS writes it into every file (`online_operation`) and the reader passes it on, so
  AWI-ESM3 sets it only for LPJ-GUESS's text files. Set it where your files don't say. If
  nobody says, a field is read as a mean, and the run tells you it assumed that.
- `time_step`: how long a time step of the model is, for the part that wrote these files. Look it up in the
  namelist. A mean over a single step is as good as that step's maximum or minimum, so with
  `time_step: 1h` AWI-ESM3's daily extremes of humidity can be made from hourly means. Leave it out if you aren't sure:
  no check can find a wrong one.
- `reader`: the reader for these files, when one part of the model writes in another way than the
  rest. AWI-ESM3's vegetation model writes text tables, so its streams say `reader: lpj_guess`. Without it, the reader at the top is used.
- `categories`: what the model calls each land use type, soil pool or the like, and CMIP's name for it:

    ```yaml title="model.yaml"
      lpj_mon_landuse:
        # ...
        categories:  # the columns, and CMIP's names. In the files, crops are before pastures
          psl: primary_and_secondary_land
          crp: crops
          pst: pastures
          urb: urban
    ```

    Take the names from the model's source or documentation, not from their order: CMIP's order is another one.
    The run checks that the reader gave exactly these. For soil pools, CMIP has no names, so an output gets the model's
    own: `{Fast: Fast, Medium: Medium, Slow: Slow}`.
- `level_terms`: only for files on the atmosphere's model levels. A pressure such as `ap + b*ps` needs the surface pressure
  that belongs to the same time steps. This is the recipe for it:

    ```yaml title="model.yaml"
      oifs_mon_ml:
        # ...
        level_terms: {ps: time_mean(`sp@oifs_1h`)}
    ```

    The files on model levels are monthly, and the surface pressure is there every hour, so it is averaged. mipwright reads
    it by itself and checks that it ends up on the same months and cells. If the surface pressure is in the same files, it can be in the same
    stream: `{ps: sp}`. Outputs without model levels can come from that stream too, and don't use `level_terms`. A pressure without time steps is refused. `ap` and `b` don't belong here: they are
    numbers, and come from the [grid provider](reader.md#grids-from-mesh-files).

A field sampled differently from the rest of its stream doesn't belong in that stream. Give it
a stream of its own. AWI-ESM3's `lpj_mon_landuse_area` is one: the areas of the land use types are states
(`time_method: point`), the carbon fluxes in files of the same pattern are means.

## Variables

Most variables need only their streams:

```yaml title="model.yaml"
variables:
  2t:
    streams: [oifs_1m, oifs_1h, oifs_3h_pt]  # monthly, hourly, every 3 hours
  tisr:
    streams: [oifs_1m_accumulated]
  t:
    streams: [oifs_1m_pl, oifs_6h_pl3]
    level_kind: pressure
  NPPn:                        # written monthly and daily
    streams: [fesom_mon, fesom_day]
```

A name like `2t` needs no backticks here. It does in a recipe, because a recipe is a formula, and
there `2t` would look like a number.

The other facts are for what the files get wrong or leave out:

- `units`: only where a file has no units. It never replaces units a file has, with one
  exception. A file that says `1` says the value has no dimension, but not on what scale, so
  `units` may name the scale (`%`, `g kg-1`, or `1` for a plain fraction).
- `units_correction`: units that are wrong or not CF. It names what the file says (`found`),
  the right units, and why.
- `level_kind`: what the levels are (`pressure`, `depth`, `height`, `model`, or `sigma2` for classes of density).
- `mask`: where the values are valid, if the files have numbers elsewhere too ([below](#a-mask-for-land-or-sea)).
- `missing_means`: what a missing value stands for, and why.
- `missing_at_floor`: why the value at the sea floor isn't one ([below](#facts-found-the-hard-way)).
- `at_end_of_step`: why a maximum over some hours is given as a value at their end
  ([how](../reference/model-description.md#at_end_of_step)).
- `variable`: the name in the files, where it isn't the key.
- `one_number_for`: the region, where the model has already taken the mean or the sum. FESOM writes the sea-ice
  area of each hemisphere, one number for each month: `siarean` has `one_number_for: nh`, `siareas` has `sh`. A
  recipe that takes the wrong one is refused. If the model writes only the field, a recipe can add it up with
  [`region_sum`](../reference/recipes.md#region_sumx-area). Without this key, a variable without cells is refused as well.

### A mask for land or sea

OpenIFS writes 0 over the sea for quantities that only land has, such as runoff. CMIP wants the sea missing. A 0 can't
be taken for missing, because runoff in a desert is 0 too. So the description says where land is:

```yaml title="model.yaml"
grids:
  oifs_native:
    # ...
    masks:
      land: {variable: slt, above: 0}  # the soil type is 0 over the sea
variables:
  slt:
    streams: [oifs_mon_static]
  mrro:
    streams: [oifs_mon_land]
    mask: land
```

The run reads `slt`, sets `mrro` to missing in every cell where it isn't above 0, and writes the rule into the run
record. The reader has nothing to do, and neither has the run file.

- Take a variable that the model itself decides by. For a land fraction, look up from which value on the model treats a
  cell as land: `{variable: lsm, above: 0.5}`.
- Check that the model has only zeros outside. If not, the mask cuts away something real.
- The mask has to be on the same grid as the variable and must not change in time. A run refuses it otherwise, and also if
  no cell or every cell is inside.

### A mask that changes in time

Snow comes and goes. CMIP wants the temperature of the snow only where there is some, and models often write a filler, such
as the melting point, elsewhere. Say `changes: true`, and the mask is made anew for each time step:

```yaml title="model.yaml"
grids:
  oifs_native:
    masks:
      land: {variable: slt, above: 0}
      snow: {variable: snw, above: 0.001, changes: true}  # kg m-2
variables:
  snw:
    streams: [oifs_mon_land, oifs_day]
    mask: land
  tsns:
    streams: [oifs_day_snow]
    mask: snow
```

- The run reads `snw` at the frequency of the variable that has the mask: the daily one for the daily `tsns`, also if the output
  is monthly. Its time steps have to be those of the data. The run record calls it `snw@oifs_day` then, because in a recipe
  for a monthly output, `snw` is the monthly one.
- A cell is inside for a whole step or not at all, by the mean of the step.
- Look at small values before you choose the limit. A model may keep tiny rests of snow where there is none to speak of, and
  0 as the limit would let the filler through. The limit is in the units of the mask's variable, here `kg m-2`.
- `snw` has a mask itself, so `snow` is snow on land.
- It doesn't go with `time_change` yet. With `time_mean`, `weighted_time_mean`, `time_max` and `time_min` it goes only if the
  variable has a value outside, because one missing day makes the whole month missing. The exception is a field whose weight
  is 0 outside, below.

**A value outside.** Without snow the temperature of the snow is missing, but its area is known: it is 0. Then say so, with
the reason:

```yaml title="model.yaml"
  a_snow:  # area of the snow on the sea ice
    streams: [fesom_ice_day]
    variable: a_ice
    mask: snow_on_ice  # {variable: m_snow, above: 0, changes: true}
    outside:
      value: 0
      reason: FESOM spreads the snow over all the ice of a cell, so its area is that of the ice, and 0 where there is no snow
```

The monthly thickness of the snow is then its volume by its area, `time_mean(m_snow) / time_mean(a_snow)`, and days with bare
ice don't count ([ADR 0075](../adr/0075-a-value-outside-a-mask.md)).

**A field and its weight.** A temperature has no right value outside. But it can go into `weighted_time_mean` if the weight has
the same mask and is 0 outside. Then a day without snow doesn't count:

```yaml title="model.yaml"
  snw_weight:  # the water in the snow, as a weight
    streams: [oifs_day]
    variable: snw
    mask: snow
    outside:
      value: 0
      reason: up to the limit of the mask it counts as no snow, and there is none on the sea
```

The monthly mean is then `weighted_time_mean(tsns, snw_weight)`. The weight has to be the variable itself, not an expression
([ADR 0076](../adr/0076-a-masked-field-with-its-weight.md)).

Check in the model's source what a field is before you give it a name. CMIP's `tsn` is the mean over the whole depth of the
snow. OpenIFS has five layers of snow and writes the temperature of the uppermost, so AWI-ESM3 has no recipe for `tsn`.

Every key: [`masks`](../reference/model-description.md#masks).

### An input from another grid

All inputs of a recipe are on one grid. Now and then an output needs one number for each time step from another grid. The description
can have a recipe for it, and other recipes use it by its name:

```yaml title="model.yaml"
derived:
  mean_pressure: {recipe: "global_mean(psl, atmos_area)"}
```

That works because the mean has no cells any more. Every key and what has to fit: [`derived`](../reference/model-description.md#derived).

### In the wrong place

Put a fact in the wrong place and loading stops, saying where it belongs:

```
[model] model 'x': 4 problems
  - calendar: missing
  - reader: missing
  - variables.chl.files: a stream fact; it belongs on the variable's stream
  - variables.chl.streams: missing
```

## Facts found the hard way

The facts below took longest to get right, and each one is written down with its reason.

**Units that aren't CF.** REcoM writes units in brackets, and puts the element into the unit:

```yaml title="model.yaml"
  DIC:
    streams: [fesom_mon]
    level_kind: depth
    units_correction:
      found: "[mmol/m3]"
      units: mmol m-3
      reason: REcoM writes units in brackets, which is not CF
```

**Units that are wrong.** Dissolved iron is the same mistake, only worse. The file says mmol,
but the values are µmol:

```yaml title="model.yaml"
  DFe:
    units_correction:
      found: "[mmol/m3]"
      units: umol m-3
      reason: >-
        REcoM keeps iron in umol/m3 but writes [mmol/m3] (AWI's rules/recom.yaml; their published
        dfe is DFe x 1e-6 mol m-3, checked 2026-12-20)
```

A correction applies only while the file still says `found`. Once the model is fixed and a file
says something else, reading stops with "check the correction is still needed". So a correction
can't outlive the bug it was written for.

**Missing isn't always missing.** FESOM writes sea-ice fraction only where there is ice:

```yaml title="model.yaml"
  a_ice:
    streams: [fesom_ice_day]
    units: "1"
    missing_means:
      value: 0
      reason: FESOM writes a_ice only where there is ice, so a missing value is ice-free water
```

The run fills in the value after reading, and the reason goes into the run record.

**A value isn't always a value.** REcoM has the carbon that sinks at the edges between the layers. At the sea floor it writes 0, although
carbon arrives there, because that is in another variable:

```yaml title="model.yaml"
  expC:
    streams: [fesom_mon]
    level_kind: depth
    missing_at_floor:
      reason: REcoM writes 0 there; what reaches the floor is in bflxC (recom_sinking.F90)
```

The run sets the deepest value of each column to missing. An operation that would need it, such as `layer_mean` in the deepest layer,
then gives missing too, and not half of the flux from above.

!!! tip "Model facts go here, not in recipes"
    A units fix written in a recipe would have to be repeated in every recipe that uses the
    variable, and forgotten in one of them. Written here, it holds for every output.

## A note for users of the file

The `comment` in each file is CMIP's description of the output. Sometimes that isn't enough. The melting of the snow on sea ice
has the standard name of a melt flux, but its description says "always negative or zero". Someone who opens the file may take the
negative values for a mistake. A note tells them:

```yaml title="model.yaml"
notes:
  seaIce.snm.tavg-u-hxy-si.mon.glb:
    text: Melting is negative here, as the description says, although the standard name is that of a melt flux.
    reason: The description comes from Notz et al. (2016), appendix E
```

The text comes after CMIP's description, which stays as it is. The reason goes into the run record.

A note also says what a file lacks. CMIP wants falling snow in the cloud ice if the model's radiation sees it. OpenIFS's radiation
does, but AWI-ESM3's output doesn't have the snow, so the notes of `cli`, `clivi` and `clwvi` say that it is missing. A recipe can't
bring it back. Once a run writes the snow (`tcsw` in the column), the recipe of `clivi` becomes `tciw + tcsw` and its note goes.

A note doesn't make a value right that isn't what CMIP asks for. If you think the description is wrong, find out first where it
comes from, and ask someone who knows the model. If it is still open, follow CMIP, because users compare models by it, and write a note
([ADR 0077](../adr/0077-a-note-after-the-description.md)).

!!! success "The kit checks"
    Loading the description checks its shape: every key known and in its place, and every grid a
    stream names and every stream a variable names declared. `check_model` then compiles every recipe against
    it ([step 4](recipes.md)), and `check_reader` checks that the facts reach the data
    ([step 3](reader.md)).
