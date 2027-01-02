# Python

What a plugin provides, what its tests call, and how to work [step by step](#step-by-step). Everything else in
the package is internal and may change.

## Entry points

mipwright finds plugins through entry points, declared in the plugin's `pyproject.toml`. The
name on the left is the name used in YAML files and recipes.

| Group | An entry point loads | Named by |
|---|---|---|
| `mipwright.models` | a `ModelDescription`, or a function that returns one | `model` in the run file |
| `mipwright.readers` | a [`Reader`](#reader) | `reader` in the model description |
| `mipwright.grids` | a [`GridProvider`](#gridprovider) | a grid's `provider` |
| `mipwright.operations` | an [`Operation`](#operation) | recipes |
| `mipwright.kinds` | an [`AxisKind`](#axiskind) | nobody: a kind claims its axes |
| `mipwright.mips` | what one MIP era decides, such as names, tables and paths ([ADR 0061](../adr/0061-the-mip-profile.md)) | `cmip.era` in the run file |

`mipwright.mips` is for mipwright itself for now: only CMIP7 is there, and its interface can change in any version.

One name registered twice in a group is an error that names both packages.

## Interfaces

A class needs no base class. It is enough to have these attributes and methods.

### `Reader`

From `mipwright.model`. Turns the model's files into the [canonical form](canonical-form.md).

```python
class MyReader:
    name = "mymodel"

    def read(self, files, variables, geometry): ...
```

| Name | Meaning |
|---|---|
| `name` | the name it is registered under |
| `files` | the paths to read |
| `variables` | a list of `ModelVariable`. `in_file` is a variable's name in the files, `name` the one to return it under. |
| `geometry` | the grid provider's [`Geometry`](#gridprovider). For `in_file` grids it is empty. |
| returns | a canonical, lazy `xarray.Dataset` |

### `FileFinder`

From `mipwright.model`. One more method a reader can have, when `{year}` in the file pattern
can't name a year's files.

| Name | Meaning |
|---|---|
| `files(variable, directory, year)` | returns the paths that hold `year`. A file that should exist but doesn't is returned too, so it is reported missing. |

### `GridProvider`

From `mipwright.model`. Builds a grid from its own files.

| Name | Meaning |
|---|---|
| `name` | the name it is registered under |
| `geometry(grid, sample)` | returns a `Geometry`. `grid` is the [grid's entry](model-description.md#grids), with `path` and `fields`. `sample` is `None` today. |
| `grid_files(grid)` | optional: the paths of the files it reads, without opening them, for the [run record](../using/records.md). A file that isn't there can be in the list. Needed if `path` is a folder and the files are in folders in it. Without it, they are the file at `path`, or every file directly in the folder. |
| `takes_path` | optional: false if the provider reads no files of its own. A path for its grid in the run file is then refused, and other grids can [move their values](model-description.md#grids) to it. Default true. |

`Geometry` has:

| Name | Meaning |
|---|---|
| `layout` | `regular` or `unstructured` |
| `coords` | a dataset of coordinates with canonical names |
| `fields` | a dataset with the grid's `fields`, each with units. One at the edges between the layers is on the dimension `level_edge`, with their depths as its coordinate ([ADR 0088](../adr/0088-a-grid-field-between-the-layers.md)) |
| `paths` | optional: a function without arguments that returns the [paths across the latitudes](canonical-form.md#paths), the openings between the basins and the place of the cells, or what it can say of them. It is called only for an output that needs them. |
| `moves` | optional, for a grid with [`moves_to`](model-description.md#grids): a function that returns [which cells go where](canonical-form.md#moves). It gets the data as it was read, with the centres and corners of the cells, and the `coords` of the other grid. |

### `Operation`

From `mipwright.recipe`. A function recipes can call.

| Name | Meaning |
|---|---|
| `name` | the name in recipes |
| `function` | takes data arrays, then keywords. It keeps data lazy and reads no files. |
| `units` | takes the inputs' units and the same keywords, returns the result's units, or raises `MipwrightError` |
| `description` | one line |
| `resamples_time` | true only for an operation that makes a new time axis, like `time_mean`. Default false. |
| `step_before` | true only for an operation that takes each time step together with the one before it, like `time_change`. The run then reads one step more at its start and leaves it out of the result. Default false. |
| `weighted` | true only for an operation whose second argument is a weight for each time step, like `weighted_time_mean`. A step of weight 0 must not count, also if the first argument is missing there. Default false. |
| `layer_bounds` | true only for an operation that has to know where each layer begins and ends, like `weighted_depth_mean`. It then gets the bounds of the levels as its last positional argument. Default false. |
| `over_region` | true only for an operation that needs the cells of the output's region, like `region_sum`. It then gets them as its last positional argument, true or false for each. Default false. |
| `follows_paths` | true only for an operation that needs the grid's [paths](canonical-form.md#paths), like `across_latitudes` and `overturning`, or the openings and the place of the cells beside them. It then gets them as its last positional argument. Default false. |
| `moves_cells` | true only for an operation that puts the values on another grid, like `regrid_mean`. It then gets the [moves](canonical-form.md#moves) as its last positional argument. Default false. |
| `time_method` | what such an operation makes of each period: `mean`, `maximum` or `minimum`. The output has to be the same. Default `mean`. |
| `linear` | false if the operation on means isn't the mean of its results, like `wind_speed`. A run then [warns about averages](recipes.md#operations-that-are-not-linear). Default true. |

### `AxisKind`

From `mipwright.kinds`. Knows one kind of axis.

| Name | Meaning |
|---|---|
| `name` | the name it is registered under |
| `canonical_dims` | the canonical dimensions it turns into output, like `("level",)` |
| `claims(name, entry)` | whether it takes this axis of the CMIP7 tables |
| `finish(ds, spec, axis)` | returns the dataset with this axis as the spec wants it |
| `checks()` | the `Check`s that must hold afterwards |

### `MipwrightError`

From `mipwright.errors`. Raise it for anything a user can fix.

| Name | Meaning |
|---|---|
| `layer` | who can fix it: `model`, `canonical`, `recipe`, `spec`, `finish`, `edge` or `plugin`. It becomes the bracket in front of the message. |
| `message` | one line |
| `problems` | every problem found, not only the first |

## Helpers

For readers and grid providers. You don't have to use them, but they save work and give the same messages
as the rest of mipwright.

From `mipwright.model`:

| Name | What it is for |
|---|---|
| `ModelDescription.from_yaml(path)` | reads the model description, for the function an entry point names |
| `ModelDescription.readable()` | the variables a reader can be asked for, by name, for a test that calls the reader |
| `Grid`, `ModelVariable` | what a grid provider and a reader are given. Their attributes are the keys of the [model description](model-description.md). |
| `by_file_name(variables)` | the variables by their name in the files; refuses two that have the same |
| `year_files(variable, directory, year)` | the files mipwright looks for by itself, for a `files` method that adds to them |
| `same_in_every_file(name, found)` | refuses the files of one variable if they can't be joined over time: other units, time method, cells or levels in one of them. `corners=False` leaves out the corners. |

From `mipwright.yamltext`:

| Name | What it is for |
|---|---|
| `parse(text)` | the data in a YAML text, and a problem for each name that is there twice, with its lines |

From `mipwright.units`:

| Name | What it is for |
|---|---|
| `resolve(name, found, declared, correction)` | the units of a variable, from what the file says, the description's `units` and its `units_correction`. The result has `units`, `source` (`file`, or what goes into `units_source`) and `note`. |
| `conversion(source, target, layer=..., what=...)` | how to get from one unit to another. `apply(data)` does it. `layer` and `what` are for the error message. |

From `mipwright.recipe.timemean`, for a reader that has to work with means over longer periods than the files have:

| Name | What it is for |
|---|---|
| `periods(bounds, frequency, what)` | which time steps make each day, month or year, from their bounds; refuses gaps. The result has the new `bounds` and `stamps`. |
| `mean(x, periods)` | the mean of `x` over each of them, lazily |

From `mipwright.canonical`:

| Name | What it is for |
|---|---|
| `require(ds, source)` | returns `ds` if it is canonical, otherwise raises every problem |
| `as_float64(values)` | an array in float64, a float32 one by its decimals: 0.45, not 0.44999998807907104. For coordinates that you calculate with |
| `problems(ds)` | the same problems as a list |
| `TIME`, `LAT`, `LON`, `CELL`, `LEVEL`, `CATEGORY`, `BOUND`, `VERTEX` | the names of the [dimensions](canonical-form.md#dimensions) |
| `TIME_BOUNDS`, `LEVEL_BOUNDS`, `VERTICES` | the names of the [bounds](canonical-form.md#coordinates-and-bounds). `VERTICES` has two, for latitude and longitude. |
| `LEVEL_AT`, `EDGES` | the attribute of `level` that says its values are [at the edges of the layers](canonical-form.md#coordinates-and-bounds), and its value |
| `LEVEL_EDGE` | the dimension of a grid's field at these edges |
| `LEVEL_TERM`, `LEVEL_TERM_BOUNDS` | what the names of the [terms of a level's formula](canonical-form.md#levels-with-a-formula) and of their bounds start with |
| `PATH_PARTS`, `PATH_LATITUDE`, `PATH_BASIN` | the variables that [paths](canonical-form.md#paths) are made of, with their dimensions, and the names of the two dimensions that have coordinates |
| `OPENING_PARTS`, `CELL_PARTS` | the same for the [openings between the basins and the place of the cells](canonical-form.md#paths) |
| `MOVE_PARTS`, `MOVE_PIECE`, `MOVE_LAT`, `MOVE_LON` | the variables that [moves](canonical-form.md#moves) are made of, and the names of their dimensions |
| `support(ds)`, `level_terms(ds)` | the names of the bounds and terms in `ds`, and those of the terms alone, as in the formula |
| `ACCUMULATED` | the name of the attribute `accumulated` |

## The conformance kit

From `mipwright.conformance`. [Test files and the conformance kit](../plugin/testing.md) has a
complete test. Every function also takes `found`, a set of plugins to use in place of the
installed ones.

### Checks

| Function | Returns |
|---|---|
| `check_model(model, recipes)` | the checks of the description and its recipes; reads no files |
| `check_reader(model, directory, years, variables=None)` | the checks of what the reader finds and returns, for each variable (default: all) and year |
| `failures(results)` | one line per problem, and an empty list when there is none |

`check_model` and `check_reader` return a list of `CheckResult`: `name`, `status` (`pass`,
`fail`, or `na`) and `messages`. `na` means that the check doesn't apply, or that it found nothing but
couldn't run on everything, because a read failed for example. Its message says which.

`check_model` checks:

| Check | Passes when |
|---|---|
| `reader_registered` | the reader is registered, under its own name |
| `grid_providers_registered` | every grid's provider is, under its own name |
| `recipes` | every recipe parses and fits the CMIP7 tables |
| `notes` | every note in the model description is for an output with a recipe |
| `derived` | some recipe uses each derived input of the model description |

`check_reader` checks:

| Check | Passes when |
|---|---|
| `files_found` | the year's files exist |
| `read` | the reader reads them without an error |
| `canonical` | the dataset is canonical, on the grid's layout, and not in radians |
| `lazy` | no data was loaded into memory |
| `units` | units are CF, and units not from the file say why |
| `model_facts` | `accumulated` and `categories` reached the data, and the file's calendar and time method are the description's |
| `time_order` | times increase |
| `time_bounds` | each time is inside its bounds, without gaps between them; instantaneous data has none |
| `year_covered` | the data covers the year from its first day to its last |
| `coordinates` | latitudes and longitudes are in range |

### Reviews

Some facts no file can tell. A review lists the outputs that depend on one, for someone who
knows the model to read: one line each, or one block for each variable in `definition_review`.

| Function | Lists outputs | Off the list when |
|---|---|---|
| `definition_review(model, recipes)` | all of them, each recipe beside CMIP's description | never: read it once, and again when recipes change |
| `sign_review(model, recipes)` | whose sign CMIP fixes, in the table (`positive`) or in the standard name | never: check the signs once, by hand |
| `factor_review(model, recipes, directory, year)` | with an input whose units say only `1` | the description gives `units` |
| `time_review(model, recipes, directory, year)` | with an input whose time method is assumed | the stream gives `time_method` |

## Step by step

From `mipwright.interactive`. [Step by step in Python](../using/python.md) shows how to use it. It is experimental: names
may still change.

### `Workbench`

`Workbench(model, recipes, grids=None)`: a model by its registered name, a mapping of branded names to recipes, and the
folders of grids that are built from files of their own, like `input.grids` in a [run file](run-file.md).

| Name | Meaning |
|---|---|
| `read(branded, files=())` | the inputs of the output's recipe from these files, in the [canonical form](canonical-form.md). An output made from the grid alone needs no files. Not yet possible for [derived inputs](model-description.md#derived), inputs with a [mask](model-description.md#masks) or on the atmosphere's model levels. |
| `make(branded, data)` | the recipe's result: a dataset with one variable, still canonical. Not yet possible for derived inputs or inputs with a mask either. |
| `recipes` | the recipes. Add or change one at any time. |
| `model` | the `ModelDescription` |

### `ds.mip`

Every `xarray.Dataset` has it, once `mipwright.interactive` is imported.

| Name | Meaning |
|---|---|
| `check(branded)` | returns a `Report`; reads no values |
| `view(branded)` | the dataset as CMIP asks for it. It has to be canonical, with one variable. |

A `Report` has `form` (`native`, `canonical` or `cmip`), `problems`, `next` (the step that follows, or `None`) and `ok`: true
for the `cmip` form without problems.
