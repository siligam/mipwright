# Reading a diagnose report

`mipwright diagnose` is the question you ask before every run: *what would happen?* It runs the
same stages as `mipwright run`, on the real files, and writes nothing. It doesn't stop at the
first problem: it goes through every selected output and every stage that can still run, so
one report shows everything there is to fix.

```console
$ mipwright diagnose run.yaml
$ mipwright diagnose run.yaml --only atmos.tas.tavg-h2m-hxy-u.mon.glb
```

## The shape of a report

One block per output. The first line says `ok` or `FAIL` and the branded name. Below it, one
line per stage, in the order a run takes them, each `ok`, `failed` or `skipped`. Two lines at the
top say which run file was read and which tables and vocabulary it uses:

```text
diagnose .../run.yaml (model awiesm3-lr)
CMIP tables DR-1.2.2.6-v1.0.1, vocabulary 2.5.13, universe 3.4.16
FAIL atmos.tas.tavg-h2m-hxy-u.mon.glb
  recipe   ok
    note: 2t: stream oifs_1m (the output's frequency)
  spec     ok
  identity ok
  files    ok
    note: 2t: 2 file(s)
  read     ok
    note: 2t: time=24, lat=4, lon=8; units K
    note: time: 24 steps, 1850-01-16 12:00:00 to 1851-12-16 12:00:00, without bounds
  years    ok
  time     failed
    [model] atmos.tas.tavg-h2m-hxy-u.mon.glb: the output is a time mean ('area: time: mean'); inputs sampled otherwise can't make it (a mean is not made from instantaneous samples (ADR 0022): have the model write means, or use the output's point (tpt) version if the data request has one)
    2t: point (file)
  units    ok
    note: recipe gives K
  finish   skipped
    note: needs the time stage
not checked: the written file (diagnose writes nothing)
```

If the run file names other tables or another vocabulary than the tested ones, a note follows the
versions.
`run` prints the same note before it starts:

```text
CMIP tables DR-1.2.2.5-v1.0.2, vocabulary 2.5.13, universe 3.4.16
note: tables DR-1.2.2.5-v1.0.2 are not the ones this mipwright was tested with, DR-1.2.2.6-v1.0.1
```

Three kinds of lines sit under a stage:

- **A problem** starts with a bracket, `[model]` here. The lines after it are its details, one
  per item: here, the one input that was sampled the wrong way.
- **A note** (`note:`) says what the stage found or decided. Notes are there when the stage
  passes, too.
- **`skipped`** means the stage needs something an earlier one couldn't give. Its note says
  which stage it waits for. Fix that one first.

Not every stage waits for the one before it. `files` and `read` don't need the spec, and
`time` and `units` don't wait for `years`. So a report often shows several independent
problems of one output at once. The exit code is 0 when every output is `ok`, 1 otherwise.

## Many outputs

With many outputs, let `diagnose` look at several at a time:

```sh
mipwright diagnose run.yaml --jobs auto
```

The report is the same, in the same order. `--jobs` and `--memory` work as for
[`mipwright run`](running.md#several-at-a-time), and an output whose process is killed is tried once more at the
end too. If it is killed again, its block has only one stage, `process`, which failed: mipwright can't know
which stage it was in. The other outputs are reported as always.

## Read the notes

An `ok` only says nothing went wrong. The notes say what mipwright decided, and a wrong decision
can still pass. Things worth a look in every new setup:

| stage | note | look for |
|---|---|---|
| recipe | `NPPn: stream fesom_mon (the output's frequency)` | the stream you expected |
| spec | `note in the file's comment: ...` | what the model description [tells users of the file](../plugin/model.md#a-note-for-users-of-the-file): is it still true? |
| files | `2t: 2 file(s)` | one file per year, or however the model splits them |
| read | `units mmol m-3 (corrected: ...)` | units the model description had to fix, and why |
| read | `missing means 0 (...)` | missing values filled in, and the reason |
| read | `time: 24 steps, ... with bounds` | the time span; with or without bounds |
| years | `cut to the run: 21 of 24 time steps` | data left out on purpose |
| time | `2t: mean (file)` | where the time method came from: `file`, `declared` or `assumed` |
| time | `warning: wind_speed: the recipe averages u, v before wind_speed, ...` | an average taken [too early](recipes.md#average-last): the output is written, but its values are off |
| units | `converted by scale 0.001, offset 0.0` | a conversion you can check by hand |
| finish | `would write .../tas_..._185001-185112.nc` | the path, and whether that file exists already; for a long run how many files, the first and the last |

An `assumed` anywhere is mipwright telling you it had to guess. Each such guess is also written
into the run record, so it can be reviewed later ([Assumptions, in the open](records.md#assumptions-in-the-open)).

## The bracket says where to look

Every problem starts with the part of the system at fault. That decides which file to open, and
often who should open it:

<figure class="mw-figure">
--8<-- "i13-where-to-look.svg"
<figcaption>The seven brackets. Colours are the owners from the
<a href="../why/">Why</a> page: the scientist's recipes, the model expert's description and
reader, what CMIP7 asks for, the run file, and mipwright's core.</figcaption>
</figure>

Some examples from real reports, with what fixed them:

| problem | fix |
|---|---|
| `` [recipe] '`2m`': 1 problem `` / `no input '2m'; inputs: 2t, ...` | a typo in `recipes.yaml` |
| `[spec] ...mon.gbl: 1 problem` / `region 'gbl' is not a CMIP7 region (glb, 30S-90S, nh, sh, ata, grl)` | a typo in the branded name |
| `[model] ...: 1 input file(s) missing` / `.../atm_remapped_1m_tsr_1851-1851.nc` | the data: a file not copied |
| `[model] ...: the data doesn't cover the run (1850-1851; time bounds): missing files?` / `ends 1851-10-01, before 1852-01-01` | the data: a year cut short, or `input.months` for a test |
| `[model] DIC: units '[mmol/m3]' are not CF (brackets); write a units_correction in the model description` | `model.yaml`: the model expert |
| `[recipe] rsut: can't convert 'J m-2' to 'W m-2' (...)` | the recipe: `deaccumulate` was missing |
| `[recipe] ...: the output is mon, its input comes more often; average it in the recipe: time_mean(a_ice)` | the recipe: `time_mean` was missing |
| `[edge] --only: no recipe for atmos.tas.tavg-h2m-hxy-u.mon.gbl` | the command line |

`[finish]` is the one bracket that doesn't name a file. It means a check on the finished output
failed, and the check's name says which axis; the cause is usually upstream, in what the model
description or the reader say about it.

[When mipwright says no](refusals.md) goes through the refusals by stage.

## For scripts and agents: `--json`

`--json` gives the same report as data. Each output has its stages, and each stage its `status`,
`problems` and `notes`. `would_write` has every file of the output, also of a long run, where the note gives
only the first and the last:

```console
$ mipwright diagnose run.yaml --only atmos.tas.tavg-h2m-hxy-u.mon.glb --json
```

```json
{
  "run_file": ".../run.yaml",
  "model": "awiesm3-lr",
  "cmip": {
    "era": "cmip7",
    "tables": "DR-1.2.2.6-v1.0.1",
    "vocabulary": "2.5.13",
    "universe": "3.4.16",
    "tested": true
  },
  "warnings": [],
  "ok": true,
  "outputs": [
    {
      "branded": "atmos.tas.tavg-h2m-hxy-u.mon.glb",
      "ok": true,
      "would_write": [
        ".../tas_tavg-h2m-hxy-u_mon_glb_g271_AWI-ESM3-5-2-cc-LR_esm-hist_r1i1p1f1_185001-185112.nc"
      ],
      "stages": [
        {
          "name": "recipe",
          "status": "ok",
          "problems": [],
          "notes": ["2t: stream oifs_1m (the output's frequency)"]
        },
        "...",
        {
          "name": "finish",
          "status": "ok",
          "problems": [],
          "notes": [
            "would write .../tas_tavg-h2m-hxy-u_mon_glb_g271_AWI-ESM3-5-2-cc-LR_esm-hist_r1i1p1f1_185001-185112.nc",
            "that file exists: run refuses to overwrite it"
          ]
        }
      ]
    }
  ],
  "not_checked": ["the written file (diagnose writes nothing)"]
}
```

A problem's first entry is the bracketed message, the details follow. An agent fixing a plugin
or a recipe can loop on this: change one file, diagnose again, until `ok` is `true`.

## What diagnose can't see

It writes nothing, so it can't check the written file. `mipwright run` does that: it reads each
file back and runs every check again on what is on disk, before the file gets its name.
