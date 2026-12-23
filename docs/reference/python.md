# Python

What a plugin provides, what its tests call, and how a script runs a run file. Everything else in the
package is internal and may change.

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

`Geometry` has:

| Name | Meaning |
|---|---|
| `layout` | `regular` or `unstructured` |
| `coords` | a dataset of coordinates with canonical names |
| `fields` | a dataset with the grid's `fields`, each with units |

### `Operation`

From `mipwright.recipe`. A function recipes can call.

| Name | Meaning |
|---|---|
| `name` | the name in recipes |
| `function` | takes data arrays, then keywords. It keeps data lazy and reads no files. |
| `units` | takes the inputs' units and the same keywords, returns the result's units, or raises `MipwrightError` |
| `description` | one line |
| `resamples_time` | true only for an operation that makes a new time axis, like `time_mean`. Default false. |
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
| `grid_providers_registered` | every grid's provider is |
| `recipes` | every recipe parses and fits the CMIP7 tables |

`check_reader` checks:

| Check | Passes when |
|---|---|
| `files_found` | the year's files exist |
| `read` | the reader reads them without an error |
| `canonical` | the dataset is canonical, on the grid's layout |
| `lazy` | no data was loaded into memory |
| `units` | units are CF, and units not from the file say why |
| `model_facts` | `accumulated` and `mask` reached the data, and the file's calendar and time method are the description's |
| `time_order` | times increase |
| `time_bounds` | each time is inside its bounds, without gaps between them; instantaneous data has none |
| `year_covered` | the data covers the year from its first day to its last |
| `coordinates` | latitudes and longitudes are in range, and not in radians |

### Reviews

Some facts no file can tell. A review lists the outputs that depend on one, one line each, for
someone who knows the model to read.

| Function | Lists outputs | Off the list when |
|---|---|---|
| `sign_review(model, recipes)` | whose sign CMIP fixes (`positive`) | never: check the signs once, by hand |
| `factor_review(model, recipes, directory, year)` | with an input whose units say only `1` | the description gives `units` |
| `time_review(model, recipes, directory, year)` | with an input whose time method is assumed | the stream gives `time_method` |

## Running from a script

From `mipwright.run`. The [command line](cli.md) does the same; a script is for when you want to do something
with each output as soon as it is finished.

```python
from pathlib import Path

from mipwright.run import RunFile, run


def finished(one):
    print(one)  # the line `mipwright run` prints
    if one.outcome.error is None:
        for file in one.outcome.files:
            print("  ", file.path)


if __name__ == "__main__":
    outcomes = run(RunFile.load(Path("run.yaml")), finished=finished, jobs=2)
```

A script that uses `jobs` needs the `if __name__ == "__main__":`, because each new process imports the script.

`run(runfile, ...)` returns a list with one `Outcome` for each output, in the order of `select`. An output that
fails raises nothing: its outcome has the error. The other arguments:

| Name | Meaning |
|---|---|
| `found` | a set of plugins to use in place of the installed ones. Not possible with more than one of `jobs`. |
| `progress` | a function that gets the name of each output when it is started, and a message if the [history](../using/records.md#what-happened-in-each-run) can't be written |
| `finished` | a function that gets an `OutputDone` when an output is finished |
| `jobs`, `missing` | the same as [`--jobs` and `--missing`](cli.md#options) |

`progress` and `finished` are never called at the same time, also with `jobs`. The next output waits for them,
so keep them short.

`OutputDone` has:

| Name | Meaning |
|---|---|
| `outcome` | the `Outcome` |
| `seconds` | how long it took |
| `done`, `total` | how many outputs are finished now, and how many the run has |

`Outcome` has:

| Name | Meaning |
|---|---|
| `branded` | the output's name |
| `files` | its files, in the order of time. Each has a `path`, `kept` (it was there already) and a `summary` (mean, minimum and maximum). |
| `error` | the [`MipwrightError`](#mipwrighterror) that stopped it, or `None`. Files that were finished before it are in `files`. |
| `warnings` | what may be wrong with what was written |
| `units` | the units of the summaries |
