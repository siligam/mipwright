# Command line

`mipwright` alone lists the commands, and `mipwright COMMAND --help` says how to use one.

| Command | What it does | Writes | Network |
|---|---|---|---|
| `mipwright explain BRANDED [RUNFILE]` | shows what CMIP asks for in one output; with a run file, also its recipe and every variable of the model | nothing | no |
| `mipwright diagnose RUNFILE` | runs every stage of every selected output against the input | nothing | no |
| `mipwright run RUNFILE` | writes the selected outputs, each with a run record | below `output.root` | no |
| `mipwright status RUNFILE... [NAME]` | says how many selected outputs are done, running, out of date, failed or missing, and why; with a part of a name, lists the outputs that have it. Several run files have a line each | nothing | no |
| `mipwright watch RUNFILE...` | shows the status on a full screen and keeps it up to date ([more](../using/following.md#watch-a-run)). Needs a terminal and the extra `tui` | nothing | no |
| `mipwright compare OLD NEW` | says which outputs differ between two versions, and by how much; each is given by its records folder, `<root>/records/<version>` | nothing | no |
| `mipwright crosscheck FOLDER` | checks related outputs against each other, such as a monthly mean and its daily values, in any folder with CMIP7 files | nothing | no |
| `mipwright record FILE --records FOLDER` | shows the run record of a file, or of a `tracking_id` given in its place | nothing | no |
| `mipwright plugins` | lists the installed plugins, by group | nothing | no |
| `mipwright grids` | lists the grid labels CMIP7 has registered | nothing | no |
| `mipwright versions` | lists the CMIP7 tables and vocabularies you have | nothing | no |
| `mipwright versions install [VERSION]` | installs a vocabulary or tables | mipwright's and esgvoc's data | yes |
| `mipwright versions update RUNFILE` | installs the newest of both and writes their numbers into the run file | the same, and the run file | yes |

## Options

| Option | On | Meaning |
|---|---|---|
| `--only BRANDED` | `run`, `diagnose`, `status`, `watch`, `compare` | Only this output. Repeat it for several. It replaces the run file's `select`, and the output must have a recipe. For `compare`, it must be in one of the two versions. |
| `--jobs N` | `run`, `diagnose`, `crosscheck` | Write `N` files at a time, each in a process of its own, the largest first ([how many](../using/running.md#several-at-a-time)). For `diagnose`: `N` outputs at a time, for `crosscheck`: `N` pairs. `auto`: as many as there are cores and memory for. Default 1. |
| `--memory SIZE` | `run`, `diagnose`, `crosscheck` | With `--jobs`: the memory for all of them together, such as `40G` (`M`, `G` or `T`). When the next one needs more, it waits. Default: with `auto`, nine tenths of what is free; with a number, no limit. |
| `--missing` | `run` | Keep outputs that are there already, if this run would make them the same way, and write the others: after a failure, or when the run is longer now ([more](../using/running.md#after-a-failure)). |
| `--state STATES` | `status` | List only the outputs in these states, separated by commas: `--state failed,missing`. `out of date` can be written `out-of-date`. |
| `--all` | `status` | List every output, with the size of its files and the time they took. |
| `--every SECONDS` | `watch` | How long to wait before looking again, 0.5 or more. Default 5. |
| `--records FOLDER` | `record` | Where to look for the record: `<root>/records` for all versions, or `<root>/records/<version>` for one. Always needed. |
| `--cells N` | `grids` | Only grids with `N` cells. For a regular grid that is latitudes times longitudes. |
| `--json` | `explain`, `diagnose`, `status`, `compare`, `crosscheck` | The report as JSON, without progress lines. |
| `--version` | `mipwright` | The version of mipwright. |
| `--help`, `-h` | every command | How to use it. |

Options have to be written in full: `--miss` isn't taken for `--missing`.

`VERSION` is a vocabulary (`2.5.12`) or a release of the tables (`DR-1.2.2.5-v1.0.2`). Without
it, `install` takes the vocabulary your mipwright was tested with, and the descriptions for the
tables in the package.

## Exit codes

| Code | Meaning |
|---|---|
| `0` | Everything asked for worked. For `diagnose`: every stage of every output is ok. For `status`: every output is done. For `compare`: every output is the same. For `crosscheck`: no pair differs, and every pair could be read. For `record`: the record was found. For `watch`: you closed it, whatever the outputs are. |
| `1` | At least one output failed, or mipwright refused the input: a mistake in the run file, for example. |
| `2` | The command itself is wrong: an unknown option, or no run file given, for example. For a mistyped name, the message suggests the right one. |

One failing output doesn't stop the others. `run` writes what it can, then reports every
failure.

The report goes to standard output. Progress (`... atmos.tas.tavg-h2m-hxy-u.mon.glb`, and for `run` a line
when each output is finished) and errors that stop the whole command go to standard error, so
`mipwright diagnose run.yaml > report.txt` keeps only the report.

## The JSON reports

`mipwright explain --json` prints one object:

| Key | Value |
|---|---|
| `branded`, `tables` | the output's name, and the version of the tables |
| `long_name`, `standard_name`, `units`, `cell_methods`, `positive`, `dimensions` | the table's entry; `null` where the table says nothing |
| `description` | the data request's description, or `null` |
| `described_as` | without a description: the names under which the data request has one for the same variable, at another frequency or region |
| `model` | `null` without a run file; else `run_file`, `model`, `recipe` (`null` if there is none yet), `others` (the recipes for the same output [on other grids](recipes.md#one-output-on-several-grids), by name), `streams` and `fields` |

`streams` lists every stream of the model: `stream`, `grid`, `frequency`, `time_method`, `accumulated`,
`time_step` and `variables`, each variable with the units the model description gives it, or `null`. `fields` has the fields
of each grid.

`mipwright diagnose --json` prints one object
([an example](../using/diagnose.md#for-scripts-and-agents-json)):

| Key | Value |
|---|---|
| `run_file`, `model` | the run file's path, the model's name |
| `cmip` | `tables`, `vocabulary` and `universe`: the versions used; `tested`: whether they are the ones this mipwright was tested with |
| `warnings` | what is unusual about the run but can be right, such as [years beyond the experiment](../using/run-file.md#the-span); mostly empty |
| `ok` | true when every output is |
| `outputs` | a list: `branded`, `ok`, `would_write` and `stages` of each output |
| `not_checked` | what diagnose can't check |

`would_write` lists the files `run` would write, in the order of time. Those that are there already are in it
too. It is empty if a stage failed, because `run` would write nothing then.

Each stage has:

| Key | Value |
|---|---|
| `name` | `recipe`, `spec`, `identity`, `files`, `read`, `years`, `time`, `units` or `finish`, in this order. If the output's process was killed, there is only one, `process` ([more](../using/diagnose.md#many-outputs)) |
| `status` | `ok`, `failed`, or `skipped` when it needs an earlier stage that failed |
| `problems` | first the message with its [bracket](../using/diagnose.md#the-bracket-says-where-to-look), then the details |
| `notes` | what is worth knowing though nothing is wrong: the stream chosen, units assumed |

`mipwright status --json` prints one object too:

| Key | Value |
|---|---|
| `run_file`, `version` | the run file's path, the version that was looked at |
| `ok` | true when every output is done |
| `note` | says so if nothing was written in this version, but in others; else `null` |
| `counts` | how many outputs are in each state |
| `last_run` | of the last run: `started`, `ended` (`null` while it is going, or if it was killed), `killed` (`null` if that can't be said from this computer), `look_for` (its Slurm job and process) and the number of `outputs`; `null` if there was none |
| `outputs` | a list: `branded`, `state`, `files` (a list, empty if none is there), `why` (a list of lines), `size` (of the files on disk, in bytes) and `seconds` (the time they took, added up; `null` if no history has it) of each output |

For several run files it prints one object with `ok` and `counts` over all of them, and `run_files`, a list of
the objects above.

With a part of a name or `--state`, only `outputs` is shorter; the rest is still about all of them. `state` is `done`, `running`, `out of date`, `failed` or `missing` ([what they mean](../using/following.md#how-far-is-it)).

`mipwright record` always prints JSON, the [run record](../using/records.md) itself. Which file it is in
goes to standard error.

`mipwright compare --json`:

| Key | Value |
|---|---|
| `old`, `new` | the two records folders |
| `ok` | true when every output is the same |
| `outputs` | a list, one entry per file name in either version |

Each output has:

| Key | Value |
|---|---|
| `branded`, `time` | its name, and the time range in the file name (`null` for a fixed field) |
| `state` | `same`, `attributes`, `different`, `only in old`, `only in new` or `failed` ([what they mean](../using/comparing.md#what-changed-between-two-versions)) |
| `numbers` | a list, one entry per variable with other values: `name`, `differ` (how many), `values` (out of how many), `units`, `largest` (new minus old, or `null`), `where`, `now_missing`, `no_longer_missing` |
| `structure` | variables, dimensions and types that differ, as lines |
| `attributes` | attributes that differ, as lines |
| `values` | `old` and `new`: mean, minimum and maximum from the records, for an output that isn't the same |
| `made` | what the records say was done differently, for an output that isn't the same |
| `problems` | why it `failed` |

`mipwright crosscheck --json`:

| Key | Value |
|---|---|
| `folder` | the folder |
| `ok` | true when no pair differs and every pair could be read. It says nothing about the outputs in `alone` |
| `outputs` | how many outputs there are |
| `pairs` | a list, one entry per pair of related outputs |
| `alone` | the outputs without a partner, which were not checked |
| `other_versions`, `other_files` | files that were left out: of older versions, and without a CMIP7 name |

Each pair has:

| Key | Value |
|---|---|
| `rule` | what `output` has to be: the `mean`, `maximum` or `minimum` of `source`, the same `snapshot`, a `region` of it, `not below` or `not above` it |
| `source`, `output` | the two outputs, by the first five parts of their file names; with the source, experiment and variant if the folder has several |
| `state` | `ok`, `differs`, `failed` or `not compared` ([what they mean](../using/comparing.md#do-the-outputs-fit-together)) |
| `values`, `left_out` | how many values were compared, and how many were not because one of the two files has none there |
| `steps`, `steps_not_covered` | how many time steps of `output` were compared, and how many `source` doesn't cover |
| `largest`, `where` | the largest difference, `output` minus what `source` says, and its place |
| `mean` | the mean difference over all values |
| `relative` | the size of `largest`, as a part of the largest value |
| `units` | of `largest` and `mean`; empty for numbers without a unit |
| `problems` | why it `failed` or was `not compared` |
