# The run record

Next to the outputs, in `<root>/records/<version>/`, each file gets a record with the same name
and `.json` at the end. It says how the file was made, so that someone can check it later without
running anything. Here is `tas`'s, from model files that didn't say how `2t` was sampled in
time:

```json
{
  "mipwright": "0.16.0",
  "cmip": {
    "era": "cmip7",
    "tables": "DR-1.2.2.6-v1.0.1",
    "vocabulary": "2.5.13",
    "universe": "3.4.16",
    "tested": true
  },
  "code": {
    "awiesm3": {"version": "0.16.0", "source": "sha256:0e21d8737cdccf70"},
    "mipwright": {"version": "0.16.0", "source": "sha256:41f28475dde5b8ff"}
  },
  "model_facts": "sha256:4ca5d274304bd622",
  "run_file": ".../run.yaml",
  "model": "awiesm3-lr",
  "output": ".../tas_tavg-h2m-hxy-u_mon_glb_g271_AWI-ESM3-5-2-cc-LR_esm-hist_r1i1p1f1_185001-185112.nc",
  "tracking_id": "hdl:21.14107/f6635404-8a1a-4aa9-918d-3792e8321f04",
  "branded": "atmos.tas.tavg-h2m-hxy-u.mon.glb",
  "grid": "oifs_remapped",
  "recipe": "`2t`",
  "inputs": {
    "2t": {
      "stream": "oifs_1m (the output's frequency)",
      "files": [
        ".../outdata/oifs/atm_remapped_1m_2t_1850-1850.nc",
        ".../outdata/oifs/atm_remapped_1m_2t_1851-1851.nc"
      ],
      "units": "K"
    }
  },
  "input_files": {
    ".../outdata/oifs/atm_remapped_1m_2t_1850-1850.nc": {"size": 7372800, "modified": "2026-12-20T10:15:00Z"},
    ".../outdata/oifs/atm_remapped_1m_2t_1851-1851.nc": {"size": 7372800, "modified": "2026-12-20T10:21:00Z"}
  },
  "derived_units": "K",
  "output_units": "K",
  "conversion": {"scale": 1.0, "offset": 0.0},
  "time_method": {"2t": "mean (assumed)"},
  "assumed_time_method": [
    "2t: neither the file nor the model description says how it was sampled; read as 'mean'"
  ],
  "checks": {
    "variable.attrs": "pass",
    "variable.dimensions": "pass",
    "coordinates.type": "pass",
    "region": "na",
    "regular_xy.attrs": "pass",
    "regular_xy.values": "pass",
    "regular_xy.bounds": "pass",
    "time.attrs": "pass",
    "time.increasing": "pass",
    "time.bounds": "pass",
    "time.middle": "pass",
    "time.frequency": "pass",
    "scalar.value": "pass"
  },
  "values": {"mean": 287.7, "minimum": 247.0, "maximum": 302.2, "weights": ["area"]},
  "started": "2026-12-23T08:46:07Z",
  "written": "2026-12-23T08:46:07Z"
}
```

What each part answers:

| entry | answers |
|---|---|
| `mipwright`, `started`, `written` | which version of mipwright, when it began with this output, and when the file was there |
| `run_file`, `model`, `branded`, `grid`, `output` | which run file and model, which output, on which grid of the model description, and the path the file was written to |
| `run_file_warnings` | only when there is something to say: what is unusual about the run, such as [years beyond the experiment](run-file.md#the-span) |
| `tracking_id` | which file: the same ID is in the file's global attributes, and no other file has it. A file that was copied or renamed still has it, and [`mipwright record`](#the-record-of-a-file) finds its record |
| `output_files` | only for an output of [several files](running.md#a-long-run-becomes-several-files): the names of all of them, as they were in the run that wrote this file |
| `cmip` | which MIP era, CMOR tables, vocabulary and universe the file was written by, and whether that is the tested combination |
| `code` | which code made it: for mipwright and the model's package, the version, a hash of the Python files, and the git commit where there is one (`+changes`: the files differ from it) |
| `model_facts` | a hash of what the model description says about this output's inputs: units, streams, grid |
| `recipe`, `inputs` | what was read: each input's stream and why, its files, and what the reader said about it (units and where they came from, time method, accumulation period, what a missing value means, its mask and its value outside). What only a mask is made from has just its stream and files |
| `moved_to` | only for a recipe with `regrid_mean` or one like it: the grid of the model description that the values were put on. `grid` is the one they come from |
| `level_terms` | only for an output on the atmosphere's model levels: the recipe of each field in the formula of the levels, such as the surface pressure. What it was read from is among the `inputs` |
| `derived_inputs` | only for a recipe with a [derived input](../reference/model-description.md#derived): the recipe of each. What it was read from is among the `inputs` |
| `note` | only if the model description has a [note](../plugin/model.md#a-note-for-users-of-the-file) for the output: its text, which is also in the file's `comment`, and the reason |
| `input_files` | the size and the date of each input file and each file of the grid, before the first was opened. `status` and `run --missing` see by it that a file was replaced. mipwright fills it in; there is nothing to set |
| `grid_path` | where the grid's files were, for a grid built from files of its own |
| `grid_files` | for each grid with a path: the files its provider says it reads, or else the file or the folder at the path |
| `derived_units`, `output_units`, `conversion` | what the recipe gave, what the table asks for, and the factor between them |
| `time_method` | how each input was sampled, and who said so: `file`, `declared` (the model description), `assumed`, or `derived` from what the input is made from |
| `time_mean`, `weighted_time_mean`, `time_max`, `time_min`, `take_snapshots` | for a recipe with one of these operations, under its name: how many periods (or snapshots), from how many input steps, from when until when. If the inputs have different time steps, there is one entry for each call, under its text, such as `time_mean(pr)` |
| `no_step_before` | only for a recipe with `time_change`, if there is no time step before the run: its first step has no value ([more](refusals.md#no-time-step-before-the-run)) |
| `extreme_from_means` | only for a maximum or minimum made from means: why that is right for each input. For `pr`, whose maximum is that of hourly means, also a note if the file has maxima and doesn't say of what ([Time methods](../concepts/time-methods.md#why-so-strict)) |
| `averaging_order` | only when there is something to say: an operation that is not linear got averages ([below](#averages-in-the-wrong-order)) |
| `checks` | every check on the written file: `pass`, or `na` where it doesn't apply (no region to cut for `glb`) |
| `values` | the output's mean, minimum and maximum in `output_units`, and what the mean is weighted by ([more](running.md#look-at-the-values)). `unmasked`, such as `land`, is there only if the output is for land but no value is missing. `empty_steps` and `infinite_steps` are there only if a time step has no value or an infinite one: how many, `of` how many, and the date of the first |

A run whose [run file](run-file.md#tables-and-vocabulary-versions) names other tables or another
vocabulary than the tested ones is marked `tested: false`:

```json
  "cmip": {
    "era": "cmip7",
    "tables": "DR-1.2.2.5-v1.0.2",
    "vocabulary": "2.5.13",
    "universe": "3.4.16",
    "tested": false
  },
```

## The record of a file

Someone sends you a file and asks how it was made. The file may have been copied or renamed since, but it still
has its `tracking_id`, and `mipwright record` finds the record with the same one:

```console
$ mipwright record from_a_colleague.nc --records cmorized/records
record: cmorized/records/v20261220/tas_tavg-h2m-hxy-u_mon_glb_g271_AWI-ESM3-5-2-cc-LR_esm-hist_r1i1p1f1_185001-185112.json
{
  "mipwright": "0.16.0",
  ...
}
```

It looks through the records of all versions in that folder. If you don't have the file, give its ID instead,
`hdl:21.14107/...`. The first line goes to standard error, so what you send to another program is only the record.

An older mipwright wrote records without an ID. They can only be found by the file's name, and then a
note says so. Two versions of an output have the same file name. If both have such a record, `mipwright record` lists
them, and you choose with `--records cmorized/records/<version>`.

If there is no record with the file's ID, it says so and the exit code is 1. A record for a file of the same name but
with another ID is named, not shown: it belongs to another file.

## What happened in each run

A record only exists for a file that was written. What failed is in `<root>/records/runs/`, with one small
file per run, named after its start:

```json
{
  "mipwright": "0.16.0",
  "code": {...},
  "cmip": {...},
  "run_file": ".../run.yaml",
  "model": "awiesm3-lr",
  "version": "v20261220",
  "years": [1850, 1851],
  "jobs": 1,
  "memory": null,
  "missing": false,
  "host": "l40012",
  "pid": 4711,
  "pid_started": "0b6f... pid:[4026531836] 81234567",
  "slurm_job": "30218564",
  "started": "2026-12-23T08:46:07Z",
  "ended": "2026-12-23T08:46:07Z",
  "outputs": {
    "atmos.rsut.tavg-u-hxy-u.mon.glb": {"status": "failed", "at": "2026-12-23T08:46:07Z", "error": "...", "files": []},
    "atmos.tas.tavg-h2m-hxy-u.mon.glb": {"status": "written", "at": "2026-12-23T08:46:07Z", "files": ["..."], "effort": {"tas_....nc": {"read": 7372800, "size": 7372800, "seconds": 0.4, "peak_memory": 312000000}}}
  }
}
```

`status` is `written`, `kept` (with [`--missing`](running.md#after-a-failure)), `failed` with the whole message,
`running`, or `not reached`. `at` is when the output was finished, or for `running` when it was started. `files`
are those that are there; an output of several can have some although it failed.
`effort` says what each file took that this run wrote: the bytes of its inputs (`read`) and of the file (`size`), both
not compressed, the `seconds` of writing it, and the most memory its process used, in bytes (`peak_memory`; `null`
where the system doesn't say, as on macOS). With one job, that process is the whole run. `jobs` and `memory` are
what the run went by: with `--jobs auto`, what it chose. `memory` is in bytes, and `null` without a limit.
The file is brought up to date when an output is started and when it is finished. With `--jobs`, all outputs are
prepared first, and are `not reached` until then. If `ended` is `null`, the
run is still going, or it was killed: `host`, `pid` (the process) and `slurm_job` (`null` without Slurm) say where to
look. `pid_started` tells the process from a later one with the same number; it is `null` where the system doesn't
say. If `ended` has a time and an output is still `running`, the run was
interrupted while it was writing that one.

`code` has mipwright and the packages of the model and its reader, as in the record, so you can see which
change made an output work. Packages that only bring a grid, an operation or an axis kind are in the
record of each output.

Only `mipwright status` reads these files, to say why an output isn't there, how long the files
took and when the last run was. Delete them when you don't need them.

## Assumptions, in the open

Where mipwright had to assume something, it goes on, and says so in its own entry. There are
three kinds, and none of them is the goal.

**`assumed_time_method`**: neither the file nor the model description says whether a field is
a mean or a snapshot. mipwright reads it as a mean. If the model really wrote means, say so in
the model description (`time_method: mean` on the stream) and the line goes away. If it wrote
snapshots, a mean output can't be made from it, and the time stage will say so once the
description is right.

**`assumed_scale`**: a file says its units are `1`, which says the value has no dimension but
not whether it is a fraction, a percentage or grams per kilogram. mipwright reads a plain
fraction:

```text
a_ice: '1' names no scale; read as a plain fraction
```

If that is right, the model description declares `units: "1"`; if it is percent, `units: "%"`.

These two are fixed in the model's description, not in recipes or the run file. They are facts
about the model, and settling them once settles them for every output and every run.

**`assumed_start`**: the first snapshot comes a whole time step after the start of the run.

```text
the run starts at 1850-01-01 00:00, its first snapshot is 3 h later; one at the start may be in an earlier file
```

At the very start of a simulation that is usually right: the model wrote nothing before its first
step. In a later run it means a lost snapshot. A model that stamps at the end of each step writes
midnight of January 1st into the file of the year before, so a run over that year cuts it and a
run over this one never sees it. The reader has to find that file too
([Finding a year's files](../plugin/reader.md#finding-a-years-files)), or both years go into one
run. AWI-ESM3's reader does find it, so there this note means that the file isn't in the input
directory.

## Averages in the wrong order

**`averaging_order`** is a warning, not an assumption. The recipe uses an operation that is not
linear, such as `wind_speed`, on values that are averages already, so the file holds the speed of the
mean wind and not the mean speed:

```text
wind_speed: the recipe averages u, v before wind_speed, which is not linear, so the result is not the mean of wind_speed; average last: time_mean(wind_speed(...))
```

`run` also shows it after the list of outputs. If the recipe averages too early, change the recipe
([Average last](recipes.md#average-last)). If the model wrote nothing finer than monthly means, decide
whether the approximate output is worth publishing.
