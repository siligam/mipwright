# Model description

A YAML file in the model's package, usually `model.yaml`. A small but complete one:

```yaml title="model.yaml"
name: mymodel
calendar: noleap
reader: mymodel
grids:
  ocean:
    provider: in_file
    layout: unstructured
    label: g236
    nominal_resolution: 100 km
streams:
  ocean_mon:
    grid: ocean
    files: ocean/{variable}_{year}.nc
    frequency: mon
variables:
  sst:
    streams: [ocean_mon]
```

Loading it lists every problem at once. An unknown key is an error, and so is a known one in the
wrong place, or a name that is there twice. Explained in [Describing the model](../plugin/model.md).

## Top level

| Key | Required | Value |
|---|---|---|
| `name` | yes | The model's name, used in messages. Run files use the name of the entry point, so keep the two the same. |
| `calendar` | yes | The model's calendar, by its CF name. A run is refused when the model's files say another one. Synonyms agree (`gregorian` and `standard`, `365_day` and `noleap`), and so do `standard` and `proleptic_gregorian` for dates from 1582-10-15 on. |
| `reader` | yes | The registered name of the reader, for every stream that names none of its own. |
| `grids` | no | Grids by name: [below](#grids). |
| `streams` | no | Streams by name: [below](#streams). |
| `variables` | no | Variables by name: [below](#variables). |
| `derived` | no | Inputs that a recipe of their own makes, by name: [below](#derived). |
| `notes` | no | Notes for users of the files, by output: [below](#notes). |

## `grids`

| Key | Required | Value |
|---|---|---|
| `provider` | yes | What builds the grid. `in_file` means the coordinates are in the model's files. Others are registered under `mipwright.grids`. |
| `layout` | yes | `regular` (latitude and longitude axes) or `unstructured` (a list of cells). |
| `label` | yes, unless `moves_to` is there | The grid's registered CMIP7 label, like `g236`. `mipwright grids --cells 220509` finds it. The data must have the number of cells it is registered with. A [global mean](recipes.md#global_meanx-area) and a [transport across latitudes](recipes.md#across_latitudeseastward-northward) get a label of their own. |
| `nominal_resolution` | yes | CMIP's class for the size of the cells, like `100 km` ([how to find it](../plugin/model.md#nominal-resolution)). |
| `path` | no | Where the provider finds its files, such as a mesh directory. Leave it out when that differs by machine: the run file's [`input.grids`](run-file.md#input) says it. |
| `description` | no | A sentence for the files' `grid` attribute. |
| `levels` | no | What a generic CMIP7 level is on this grid, like `{olevel: depth_coord}` in the ocean or `{alevel: alternate_hybrid_sigma}` for the atmosphere's model levels. The edges between those are `alevhalf`, like `{alevhalf: alternate_hybrid_sigma_half}`. The names are those of the CMIP7 coordinate table. |
| `fields` | no | A list of what the provider gives besides coordinates, like `cell_area`. Recipes use them like variables, alone or together with some. One at the edges between the layers, like `edge_area`, goes with data that is at the edges too. |
| `moves_to` | no | The name of another grid, which [`regrid_mean`](recipes.md#regrid_meanx) and the others like it put the values on. From `unstructured` to `regular` only, and the provider of the other grid has to know its cells without a file (`takes_path = False`), so not `in_file`. A grid with `moves_to` and no `label` can be read, but no output can stay on it. |
| `masks` | no | The parts of the grid that a variable's `mask` can name, like `land`: [below](#masks). |

A field's name must be unique: not on two grids, and not also a variable.

### `masks`

A name for each mask, with what it is made from, like `{land: {variable: slt, above: 0}}`:

| Key | Required | Value |
|---|---|---|
| `variable` | yes | One of `variables`, on this grid. It can have a mask of its own only if this one `changes`, and that one doesn't. `variable@stream` names the stream, which is needed if it is in several. |
| `above` | one of the two | Cells with a larger value are inside. The limit itself is outside. |
| `below` | one of the two | Cells with a smaller value are inside. The limit itself is outside. |
| `changes` | no | `true` if the cells inside differ from one time step to the next, as with snow. Default `false`. |

A cell where the variable is missing is outside. The mask has to be the same at all time steps
([ADR 0060](../adr/0060-a-mask-comes-from-a-variable.md)), unless it says `changes: true`. Then its variable needs the
same time steps as the data ([ADR 0073](../adr/0073-a-mask-that-changes-in-time.md)), so it is read at the frequency of the
variable that has the mask.

## `streams`

A stream is a set of files.

| Key | Required | Value |
|---|---|---|
| `grid` | yes | One of `grids`. |
| `files` | yes | The file pattern, relative to the run's `input.directory`. `{variable}` is the variable's name in the files, `{year}` the year. |
| `frequency` | yes | `1hr`, `3hr`, `6hr`, `day`, `mon`, `yr` or `dec`. Checked against the time steps read. |
| `time_method` | no | `mean`, `point`, `maximum`, `minimum` or `sum`, when the files don't say. If neither says, `mean` is assumed and noted. If the two differ, that is an error. |
| `accumulated` | no | The period a field is summed over: `1h`, `30min`, `3600s` or `1d`. |
| `time_step` | no | The time step of the part of the model that wrote these files, like `1h` or `15min`, from its namelist. Means over exactly one step can make a maximum or minimum, and don't count as averages for `wind_speed` and the like ([ADR 0058](../adr/0058-the-models-time-step.md)). |
| `reader` | no | The registered name of the reader for these files, if it isn't the one at the top. All inputs of an output need the same reader ([ADR 0053](../adr/0053-a-stream-can-name-its-reader.md)). |
| `categories` | no | For files with a value for each land use type or the like: the model's name for each, and CMIP's, like `{crp: crops, pst: pastures}`. The data read must have exactly these ([ADR 0055](../adr/0055-a-stream-says-what-its-categories-are.md)). |
| `level_terms` | for files on model levels | A recipe for each field in the formula of the levels, like ``{ps: time_mean(`sp@oifs_1h`)}``. An output on such levels needs exactly the fields of its formula ([ADR 0056](../adr/0056-levels-with-a-formula.md)); others from the same stream don't use them ([ADR 0095](../adr/0095-surface-fields-beside-model-levels.md)). |

## `variables`

The key is the name recipes use.

| Key | Required | Value |
|---|---|---|
| `streams` | yes | A list of the streams the variable is in, at least one. |
| `variable` | no | Its name in the files. Default: the key. |
| `units` | no | Its units, when a file has none, or the scale when a file says only `1`. If a file has other units, that is an error. |
| `units_correction` | no | Its units when the file is wrong: [below](#units_correction). |
| `mask` | no | Where its values are valid: the name of one of its grid's [`masks`](#masks), like `land`. The run sets all other cells to missing, or to `outside`. |
| `outside` | no | Its value outside a `mask` that `changes`: [below](#outside). Default: missing. |
| `missing_means` | no | What a missing value stands for: [below](#missing_means). |
| `missing_at_floor` | no | Why its value at the sea floor isn't one: [below](#missing_at_floor). |
| `at_end_of_step` | no | Why each value over a step is given as one at its end: [below](#at_end_of_step). |
| `level_kind` | if it has levels | `pressure`, `depth`, `height`, `model`, or `sigma2` for classes of potential density referenced to 2000 dbar. |
| `one_number_for` | if it has no cells | The region the model took a mean or sum over: `glb`, `nh`, `sh`, `30S-90S`, `ata` or `grl`. Only an output for the same region can use it ([ADR 0052](../adr/0052-numbers-the-model-has-made.md)). |

Two variables in one stream can't have the same name in the files, unless one of them has `outside`. A recipe can't use both.

### `units_correction`

| Key | Required | Value |
|---|---|---|
| `found` | yes | Exactly what the file says. If a file says something else, reading stops. |
| `units` | yes | The right units. |
| `reason` | yes | How you know. It goes into the run record. |

### `missing_means`

| Key | Required | Value |
|---|---|---|
| `value` | yes | The number to fill in. |
| `reason` | yes | How you know. It goes into the run record. |

### `missing_at_floor`

| Key | Required | Value |
|---|---|---|
| `reason` | yes | What the model writes there, and how you know. It goes into the run record. |

For a variable at the edges of the ocean's layers, with `level_kind: depth`. The run sets the deepest value of each column to missing:
the last one that isn't missing, whatever its number is. So everything below the sea floor has to be missing in the files already; check
that before you use it. It can't be combined with `missing_means`
([ADR 0079](../adr/0079-no-value-at-the-sea-floor.md)).

### `at_end_of_step`

| Key | Required | Value |
|---|---|---|
| `reason` | yes | Why the output takes it so. It goes into the run record. |

For an output that CMIP7 has as a value at a point in time, when the model writes a maximum over each step. The run puts every value at the
end of its step, without time bounds, and treats it as a snapshot. Only for streams of some hours, and for all inputs of a recipe or none. Give the output a
[note](#notes) that says what the values are ([ADR 0099](../adr/0099-a-value-over-a-step-given-at-its-end.md)).

### `outside`

| Key | Required | Value |
|---|---|---|
| `value` | yes | The number for the cells outside the mask, at each time step. |
| `reason` | yes | How you know. It goes into the run record. |

A cell inside the mask without a value stays missing ([ADR 0075](../adr/0075-a-value-outside-a-mask.md)).

## `derived`

An input that is made from others before an output's recipe uses it, by its name.

| Key | Required | Value |
|---|---|---|
| `recipe` | yes | What it is made from, in the [language of the recipes](recipes.md#the-language). |

```yaml
derived:
  mean_pressure: {recipe: "global_mean(psl, atmos_area)"}
```

A recipe for the ocean's grid can use `mean_pressure`, although `psl` is on the grid of the atmosphere: a mean over all cells has none
left. A derived input with cells has to be on the grid of the recipe that uses it. Its time steps have to be those of the
other inputs, and so do its levels if both have some. It can't take a mean, an extreme or a change over time; the output's recipe does that.
It can be made from another derived input. The run record has its recipe
([ADR 0089](../adr/0089-an-input-made-by-a-recipe.md)).

## `notes`

The key is an output's name as in the recipes, like `seaIce.snm.tavg-u-hxy-si.mon.glb`.

| Key | Required | Value |
|---|---|---|
| `text` | yes | What users of the file should know. It is added to the file's `comment`, after CMIP's description and `Note: `. |
| `reason` | yes | How you know. It goes into the run record, not into the file. |

A note can't change CMIP's description or any other attribute ([ADR 0077](../adr/0077-a-note-after-the-description.md)).
