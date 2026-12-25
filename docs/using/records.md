# Files and records

When `diagnose` is clean, `mipwright run` writes the files:

```console
$ mipwright run run.yaml
... atmos.tas.tavg-h2m-hxy-u.mon.glb
[1/2] ok   atmos.tas.tavg-h2m-hxy-u.mon.glb  3 s
... atmos.rsut.tavg-u-hxy-u.mon.glb
[2/2] ok   atmos.rsut.tavg-u-hxy-u.mon.glb  4 s
ok   atmos.tas.tavg-h2m-hxy-u.mon.glb -> .../cmorized/MIP-DRS7/CMIP7/CMIP/AWI/AWI-ESM3-5-2-cc-LR/esm-hist/r1i1p1f1/glb/mon/tas/tavg-h2m-hxy-u/g271/v20261220/tas_tavg-h2m-hxy-u_mon_glb_g271_AWI-ESM3-5-2-cc-LR_esm-hist_r1i1p1f1_185001-185112.nc
ok   atmos.rsut.tavg-u-hxy-u.mon.glb -> .../cmorized/MIP-DRS7/CMIP7/CMIP/AWI/AWI-ESM3-5-2-cc-LR/esm-hist/r1i1p1f1/glb/mon/rsut/tavg-u-hxy-u/g271/v20261220/rsut_tavg-u-hxy-u_mon_glb_g271_AWI-ESM3-5-2-cc-LR_esm-hist_r1i1p1f1_185001-185112.nc
```

A line starting with `...` says which output it has started. When that one is finished, a line with
a count says how many are, whether it worked, and how long it took. A failure is there at once, with its first line:

```text
[  2/121] FAIL atmos.rsut.tavg-u-hxy-u.mon.glb  3 s  [model] 1 input file(s) missing
```

At the end comes one line per output: `ok` and the file, or `FAIL`. One output failing doesn't stop the
others; the failures are listed in full below. To look from another terminal, or without the job's log, use
[`mipwright status`](#how-far-is-it).

## Look at the values

After the list comes a table (here from the [quick start](../quickstart.md)):

```text
                                        mean     minimum     maximum
atmos.rsut.tavg-u-hxy-u.mon.glb        112.6           0       296.6  W m-2, positive up
atmos.tas.tavg-h2m-hxy-u.mon.glb       287.7         247       302.2  K
```

This is the one check mipwright can't do for you. A flux with the wrong sign has the right units, the
right axes and the right attributes. But if `rsut` were -112.6, you would see it here.

The mean is over all time steps and cells, each cell weighted by its area. On levels with bounds, as in
the ocean, layers count by their thickness; on pressure levels, each level counts the same. Missing
values are left out. A cell that is partly land counts in full and every month counts the same, so take
the mean as a number to look at, not for a budget. If the output has no cell areas to weight by, its line
says so.

The numbers are in the [record](#the-run-record) too, as `values`. An output where every value is missing
has no line in the table, and `null` in its record.

## A long run becomes several files

An output of more than 8 GB, uncompressed, is written as several files. They are cut between years, in
blocks of 1, 2, 5, 10, 20, 50 or 100: the longest that stays below 8 GB. The blocks are the calendar's, so
the first and the last file can be shorter:

```text
..._185501-185912.nc
..._186001-186912.nc
..._187001-187412.nc
```

A smaller output is one file, and a single year always is. The limit is for whoever reads the files: to get
one month they unpack a whole chunk, and chunks grow with the file. On AWI-ESM3's CORE3 mesh, 165 years of
monthly surface data are still one file. Daily surface data are cut into blocks of 20 years, monthly data on
all levels into blocks of 10, and daily data on all levels into single years.

The list then says how many files there are, with the first and the last, and the table has a line for
each file. There is nothing to set.

## Several at a time

Writing a file uses one core. `--jobs` writes several files side by side:

```sh
mipwright run run.yaml --jobs auto
```

The files are the same as without it. First every output is prepared, without writing anything, so an output
that can't work fails before the long ones start. Then the files are written, those with the most work first.
The files of one output are written side by side too, so an output of many years doesn't keep the run waiting
([ADR 0044](../adr/0044-files-side-by-side.md)).

`auto` takes one file per core, but no more than fit into nine tenths of the free memory. It respects what a
Slurm job or a container gives it, and says at the start what it found:

```text
... 128 jobs: 128 cores and 211.4 GB of memory to use
```

If it says 1 core in a Slurm job, the run was started with `srun` without `-c`, which gives a process one core
only. Start it in the batch script without `srun`, or say `srun -c 128`.

Each file has a process of its own. mipwright expects it to need 1.7 GB, and more if the file is large. Before
the next file is started, it must fit beside those being written; else it waits. A smaller one doesn't overtake
it, or the largest could come last ([ADR 0045](../adr/0045-as-many-as-fit.md)).

You can choose the number yourself, with `--jobs 16`. Then 16 files are written at a time, whatever they need.
Add `--memory 40G` for a limit on all of them together. It works with `auto` too, for a computer you share with
others.

If a process is killed, most likely because the memory ran out, its file is tried once more after all others,
alone. If it is killed again, its output fails. Each killed try can leave a
[hidden `.tmp` file](#each-file-is-checked-twice) behind. Slurm calls a job or step `OUT_OF_MEMORY` once any of its
processes was killed, even if the second try worked, so a job that waits for it with `afterok` may not start.
What counts is mipwright's report, or `mipwright status`. What each file really needed is in the
[history of the run](#what-happened-in-each-run). Hourly input depends more on how busy the file system is
than on the number of cores.

More jobs don't always make a run faster, since no file is written by more than one process. On a node of
Levante, 121 outputs of two years took 10 minutes with 48 jobs and with 128: the longest file alone took 9.

`--jobs` stays on one computer. To use several nodes of a cluster, start a run on each with other outputs,
chosen with `--only`. They can share a run file and an output folder. Set `output.version` in the run file, so
that a run that starts after midnight doesn't open a new version.

There is no option for a Dask cluster, and starting one doesn't make a run faster. mipwright uses Dask to read
a long run piece by piece, but a netCDF file is written one piece at a time, so more workers would wait for
each other ([ADR 0029](../adr/0029-outputs-side-by-side.md)).

## Each file is checked twice

Each output is checked in memory before it is written: every axis and every attribute the
CMIP7 table and the axis kinds define. Then `run` writes the file under a temporary name, reads
it back, and runs every check again on what is on disk, together with the CMIP7 vocabularies'
check of the global attributes. Only then does the file get its name. A file that fails is
removed, so a file with a CMIP7 name in the output tree has passed. If its [record](#the-run-record)
can't be written, the file is removed too.

If the run is killed while it writes, by a job's time limit for example, the temporary file can stay
behind. Its name starts with a dot and ends in `.tmp`. Later runs ignore it, and you can delete it
once no run is writing there.

## Nothing is overwritten

Run the same run file again and every output refuses:

```text
FAIL atmos.tas.tavg-h2m-hxy-u.mon.glb
FAIL atmos.rsut.tavg-u-hxy-u.mon.glb

atmos.tas.tavg-h2m-hxy-u.mon.glb:
[edge] .../tas_tavg-h2m-hxy-u_mon_glb_g271_AWI-ESM3-5-2-cc-LR_esm-hist_r1i1p1f1_185001-185112.nc exists; refusing to overwrite it
...
```

This also holds for two runs of the same output at the same time: the first to finish keeps its
file, and the other fails with this message.

Nor are two files with some of the same years put into one version. If a run over 1850-1851 is there,
one over 1850-1860 is refused, because whoever reads the folder would get two years twice. The next
years, from 1852 on, are fine.

`diagnose` warns about both before you run (`that file exists: run refuses to overwrite it`).
To write again, remove the old file, or write a new version: the version directory
(`v20261220`) is `output.version` in the run file, and defaults to the day of the run.

## After a failure

A run can stop halfway: the time limit, a full disk, one input file that wasn't there. Every file that
got its name is complete. Once the cause is gone, write the rest:

```console
$ mipwright run run.yaml --missing
kept atmos.tas.tavg-h2m-hxy-u.mon.glb -> .../tas_tavg-h2m-hxy-u_mon_glb_g271_AWI-ESM3-5-2-cc-LR_esm-hist_r1i1p1f1_185001-185112.nc
ok   atmos.rsut.tavg-u-hxy-u.mon.glb -> .../rsut_tavg-u-hxy-u_mon_glb_g271_AWI-ESM3-5-2-cc-LR_esm-hist_r1i1p1f1_185001-185112.nc
```

Set `output.version` in the run file for this. Its default is today's date, so tomorrow's run would start
again in a new folder.

An output of several files goes on after the last one that was finished.

It is the same when the model has run on and you change `input.years` from 1850-1899 to 1850-1949: of an
output of [several files](#a-long-run-becomes-several-files), those that cover the same years as before are
kept, and the new years are written ([ADR 0042](../adr/0042-a-longer-run-keeps-its-files.md)). Until then
`status` calls them out of date, because they are over another time than the run. A file whose years have
changed is in the way: the last one, if its block wasn't full, or all if the blocks are shorter now. An output
that is one file always is. `--missing` then names a file to remove.

A file is only kept if this run would make it the same way. `--missing` compares its
[record](#the-run-record) with the one it would write now: recipe, input files, code, model description,
tables and vocabulary. It also compares the file's global attributes, and the size and date of each input file
and each file of the grid. If anything differs, the output fails and
says what:

```text
[edge] .../tas_tavg-h2m-hxy-u_mon_glb_g271_AWI-ESM3-5-2-cc-LR_esm-hist_r1i1p1f1_185001-185112.nc is there, but this run would make it differently; write a new version, or remove the file
  - recipe: was '`2t`', now '`2t` * 1.0'
```

The date is when a file was last modified. Reading a file doesn't change it, but `touch` does, and so does
copying without keeping the date. Such a file counts as changed although its content is the same, because
mipwright doesn't read all the input again to find out. Copy with `cp -p` or `rsync -a`
([ADR 0048](../adr/0048-the-record-has-size-and-date-of-each-input.md)).

After a change to the code, write a new version. The old one stays next to it, so you can
[compare the two](#what-changed-between-two-versions).

## How far is it?

`mipwright status` looks at what is there and counts it, by realm and frequency. Below that it says why
outputs aren't done, and the last line has the totals:

```console
$ mipwright status run.yaml
            done  out of date  failed  missing
atmos  mon     1            1       1        .
atmos  day     .            .       .        1

out of date (1)
  atmos.ta.tavg-p19-hxy-air.mon.glb
    .../outdata/oifs/atm_remapped_1m_pl_t_1851-1851.nc: was 140083200 bytes of 2026-12-20T10:15:00Z, now 140083200 bytes of 2026-12-22T08:30:00Z

failed (1)
  atmos.rsut.tavg-u-hxy-u.mon.glb
    at 2026-12-23T01:40:05Z:
    [model] 1 input file(s) missing
      - .../outdata/oifs/atm_remapped_1m_tsr_1851-1851.nc

missing (1)
  atmos.tas.tmax-h2m-hxy-u.day.glb
    no run of this file was asked for it

last run: 3 outputs, 2026-12-23T01:40:03Z, took 2 s
.../run.yaml, v20261220: 1 of 4 done, 1 out of date, 1 failed, 1 missing
```

A reason that several outputs share is there once, below their names; of more than five, the first four are
named. If only the time in it differs, it has the first and the last (`at ... to ...`). To see single outputs, give a part of their names, the states you want, or both:

```console
$ mipwright status run.yaml atmos.tas
done         atmos.tas.tavg-h2m-hxy-u.mon.glb  82.4 MB  12 s
missing      atmos.tas.tmax-h2m-hxy-u.day.glb
  no run of this file was asked for it

2 of 4 outputs shown
last run: 3 outputs, 2026-12-23T01:40:03Z, took 2 s
.../run.yaml, v20261220: 1 of 4 done, 1 out of date, 1 failed, 1 missing
$ mipwright status run.yaml --state failed,missing
```

If you write a long run in batches, with a run file each, give all of them. Each has a line, followed by why
its outputs aren't done, and the last line has the totals:

```console
$ mipwright status b*/run.yaml
                    done  failed
.../b1991/run.yaml   121       .
.../b1993/run.yaml   120       1

.../b1993/run.yaml: failed (1)
  atmos.rsut.tavg-u-hxy-u.mon.glb
    at 2026-12-23T01:40:05Z:
    [model] 1 input file(s) missing
      - .../outdata/oifs/atm_remapped_1m_tsr_1994-1994.nc

2 run files: 241 of 242 done, 1 failed
```

The last argument is taken as a part of a name if it isn't a file and doesn't end in `.yaml` or `.yml`.

`--all` lists every output. The size is that of the files on disk. The time is what it took to write them, added
up if there are several; it is left out if no [history](#what-happened-in-each-run) has it.

| State | Meaning | What to do |
|---|---|---|
| `done` | the file is there (of a long run, every file), and `run --missing` would keep it | nothing |
| `out of date` | a file is there, but this run would make it differently; every difference is listed | write a new version, or remove the file |
| `running` | no file, or not every one; a run started on it, and isn't known to have ended | wait, or see below |
| `failed` | no file, or not every one; the last run that tried says why, or was killed | fix the cause, then `run --missing` |
| `missing` | no file, or not every one; no run got to it, or a file was removed since | `run --missing` |

While a run is going, `status` shows what it is working on:

```text
running (1)
  atmos.rsut.tavg-u-hxy-u.mon.glb
    started 40 s ago, at 2026-12-23T01:40:05Z
```

A run that is killed, by a job's time limit for example, can't say so. On the computer it ran on, `status` sees
that its process is gone: what it was writing is `failed`, and `run --missing` writes it. On another computer,
such as a login node, it can't see that. The output stays `running`, and `status` says where to look:

```text
running (1)
  atmos.rsut.tavg-u-hxy-u.mon.glb
    started 2 h 10 min ago, at 2026-12-23T01:40:05Z, unless the run was killed since; look for Slurm job 30218564, process 4711 on l40012
```

A run that ended or was killed before it got to an output doesn't hide what an earlier one said about it. `status`
still shows that error, or that the file was there and is gone, and then the later run:

```text
failed (1)
  atmos.rsut.tavg-u-hxy-u.mon.glb
    at 2026-12-22T17:12:44Z:
    [model] atmos.rsut.tavg-u-hxy-u.mon.glb: 2 file(s) not found
    the run started at 2026-12-23T01:40:05Z was killed before it
```

`squeue --job 30218564` shows whether that job is still there. mipwright doesn't ask Slurm itself.

It writes nothing and reads no values of the model output, so it takes seconds where `diagnose` takes
minutes. The price: `failed` is what happened then, not what would happen now. That is what
[`diagnose`](diagnose.md) is for.

You can write an output in separate runs, a year each for example, and ask for all the years with one run
file. The output is `done` if the files are the ones a single run would write. Years that such a run would put
into one file are `out of date`, because the shorter files are in its way
([a long run becomes several files](#a-long-run-becomes-several-files)). So are the files that are there while
some of the years are still missing.

It looks at one version, `output.version` in the run file. Without one that is today's, and if there are
only others, a note names them. The exit code is 0 only when everything is done, so a script can wait for
that.

## Watch a run

`mipwright watch` shows the same on a full screen and looks again every few seconds, so you can follow a run
that goes on somewhere else, in a Slurm job for example:

```sh
mipwright watch run.yaml
mipwright watch b*/run.yaml --every 30   # several run files, every 30 seconds
```

![The screen of mipwright watch: the totals, a table of the outputs, and why the chosen one failed](../assets/watch-screen.svg)

Go through the outputs with the arrow keys. Below the table it says why the chosen one isn't done, and which
files it has. `f` shows only the failed ones, and `f` again all of them; the last line of the screen has the keys
for the other states. `/` looks for a part of a name, `Esc` shows everything again, `r` looks at once, and `q`
closes it. The run goes on without it: like `status`, `watch` only reads.

With a few hundred outputs, one look can take ten seconds or more, and the first one longer. The top line says when
the last one was. `--every` counts from its end. On a shared login node, choose a longer time, such as `--every 60`.

The screen is made with [Textual](https://textual.textualize.io/), which isn't installed with mipwright by
itself. Write `mipwright[tui]` in place of `mipwright` when you [install it](index.md#install-it):

```sh
uv pip install "mipwright[tui] @ git+https://github.com/siligam/mipwright"
```

It needs a terminal. In a script, use `status`.

## What changed between two versions

You changed a recipe, or updated mipwright, and wrote a new version. `mipwright compare` says which
outputs are not the same any more, and by how much. It takes the records folders of the two versions, the
old one first. Here someone turned the sign of `rsut` around in the [quick start](../quickstart.md):

```console
$ mipwright compare cmorized/records/v20261220 cmorized/records/v20261223
old: .../cmorized/records/v20261220
new: .../cmorized/records/v20261223
1 of 2 the same, 1 different
different    atmos.rsut.tavg-u-hxy-u.mon.glb  185001-185012
  rsut: 845200 of 921600 values differ (91.7%), at most by -593 W m-2 (time 1850-12-16 12:00, lat -89.5312, lon 0.45)
  mean: was 112.622, now -112.622
  made with recipe: was 'deaccumulate(tisr - tsr)', now 'deaccumulate(tsr - tisr)'
same         atmos.tas.tavg-h2m-hxy-u.mon.glb  185001-185012
```

| State | Meaning |
|---|---|
| `same` | every value, coordinate, bound and attribute is equal |
| `attributes` | the numbers are equal, but some attributes are not |
| `different` | some values differ, or a variable's shape or type, or a variable is only in one of the files |
| `only in old`, `only in new` | the other version has no file with this name; the same output over other years has another name |
| `failed` | a file or its record is gone or can't be read |

The difference is new minus old, and the place is where it is largest. Values that are missing in only one of
the files are counted too. The lines with `made with` come from the two [records](#the-run-record): what was
done differently. That is where to look for the reason, but not every line there is one.

There is no tolerance: a difference in the last digit counts, and you see how small it is. Left out are only
`tracking_id` and `creation_date`, which every file has its own of, and how a file is compressed.

The two versions can be in different output roots. Files are looked for in the root that the records folder
is in, so a copy of a whole output root works as well. The exit code is 0 only when everything is the same.

It reads both files of every output, so it takes longer than `status`. `--only` picks single outputs.

## Do the outputs fit together?

A file can have the right name, units and axes and still hold wrong numbers. Often the file next to it knows
better: the monthly mean has to be the mean of the daily values, and no daily maximum can be below the daily mean.
`mipwright crosscheck` compares all files in a folder that are related like this:

```console
$ mipwright crosscheck cmorized --jobs auto
folder: cmorized
4 outputs, 2 pairs: 1 ok, 1 differs
1 output has no partner here and was not checked
differs       tas_tmaxavg-h2m-hxy-u_mon_glb_g1: the mean of tas_tmax-h2m-hxy-u_day_glb_g1
  largest difference 12.5 K (time 1850-02-15 00:00, lat 50, lon 120), 4.16% of the largest value; on average 10.2 K
ok            tas_tmax-h2m-hxy-u_day_glb_g1: not below tas_tavg-h2m-hxy-u_day_glb_g1
```

The month's highest daily maximum was written here, where the mean of the daily maxima belongs. No check of a single
file can see that.

It works on any folder with CMIP7 files, whoever wrote them. It needs no run file and no records, because the
names of the files say what is related:

| Compared | With |
|---|---|
| a mean over a month, a day, ... | the mean of the next finer output there is |
| the monthly `tmaxavg` or `tminavg` | the mean of the daily maxima or minima |
| a maximum or minimum | the highest or lowest value of the finer output |
| a snapshot | the snapshot of the same time in the finer output |
| a region such as `30S-90S` | the same cells of the global output |
| a maximum or minimum | the mean over the same time: not below it, or not above it |

| State | Meaning |
|---|---|
| `ok` | no difference, except for rounding: up to 0.00001 of the largest value of the two outputs |
| `differs` | there is a larger one. The report has the largest and its place, and the difference on average |
| `not compared` | the two have no time in common, or no value |
| `failed` | a file can't be read, or the two don't have the same units, calendar or grid; the reason is below |

The difference is the output minus what the other file says it should be. The exit code is 0 if no pair
`differs` or `failed`.

**A difference is a question, not a verdict.** It doesn't say which of the two files is off, and both can be right.
The usual harmless reason is the [order of averaging](#averages-in-the-wrong-order): the speed of the monthly
mean wind is not the monthly mean of the daily wind speed. A small difference on average with larger ones in a few
places looks like that. One in the same direction everywhere is worth a closer look first.

**No difference is no proof.** If the model's own values are wrong, they are wrong in both files. An output without
a partner wasn't checked at all; `--json` lists these. And because the limit follows the largest value, an error only
where values are small can pass.

Values that one of the files doesn't have are left out and counted, as for sea ice that was there for only some days of
the month. So are months that the daily file doesn't cover. If the folder has several versions of an output, the newest
one is used.

It reads the finer files in full, so give it `--jobs` for a large folder ([how many](#several-at-a-time)).

## The run record

Next to the outputs, in `<root>/records/<version>/`, each file gets a record with the same name
and `.json` at the end. It says how the file was made, so that someone can check it later without
running anything. Here is `tas`'s, from model files that didn't say how `2t` was sampled in
time:

```json
{
  "mipwright": "0.3.0",
  "cmip": {
    "tables": "DR-1.2.2.6-v1.0.1",
    "vocabulary": "2.5.11",
    "universe": "3.4.12",
    "tested": true
  },
  "code": {
    "awiesm3": {"version": "0.3.0", "source": "sha256:444545893cdcf73e"},
    "mipwright": {"version": "0.3.0", "source": "sha256:c256bb992d2aa223"}
  },
  "model_facts": "sha256:4ca5d274304bd622",
  "run_file": ".../run.yaml",
  "model": "awiesm3-lr",
  "output": ".../tas_tavg-h2m-hxy-u_mon_glb_g271_AWI-ESM3-5-2-cc-LR_esm-hist_r1i1p1f1_185001-185112.nc",
  "tracking_id": "hdl:21.14107/f6635404-8a1a-4aa9-918d-3792e8321f04",
  "branded": "atmos.tas.tavg-h2m-hxy-u.mon.glb",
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
| `run_file`, `model`, `branded`, `output` | which run file and model, which output, and the path the file was written to |
| `tracking_id` | which file: the same ID is in the file's global attributes, and no other file has it. A file that was copied or renamed still has it, and [`mipwright record`](#the-record-of-a-file) finds its record |
| `output_files` | only for an output of [several files](#a-long-run-becomes-several-files): the names of all of them, as they were in the run that wrote this file |
| `cmip` | which CMOR tables, vocabulary and universe the file was written by, and whether that is the tested combination |
| `code` | which code made it: for mipwright and the model's package, the version, a hash of the Python files, and the git commit where there is one (`+changes`: the files differ from it) |
| `model_facts` | a hash of what the model description says about this output's inputs: units, streams, grid |
| `recipe`, `inputs` | what was read: each input's stream and why, its files, and what the reader said about it (units and where they came from, time method, accumulation period, what a missing value means) |
| `input_files` | the size and the date of each input file and each file of the grid, before the first was opened. `status` and `run --missing` see by it that a file was replaced. mipwright fills it in; there is nothing to set |
| `grid_path` | where the grid's files were, for a grid built from files of its own |
| `derived_units`, `output_units`, `conversion` | what the recipe gave, what the table asks for, and the factor between them |
| `time_method` | how each input was sampled, and who said so: `file`, `declared` (the model description) or `assumed` |
| `time_mean`, `time_max`, `time_min` | for a recipe with one of these operations, under its name: how many periods, from how many input steps, from when until when |
| `averaging_order` | only when there is something to say: an operation that is not linear got averages ([below](#averages-in-the-wrong-order)) |
| `checks` | every check on the written file: `pass`, or `na` where it doesn't apply (no region to cut for `glb`) |
| `values` | the output's mean, minimum and maximum in `output_units`, and what the mean is weighted by ([more](#look-at-the-values)) |

A run whose [run file](run-file.md#tables-and-vocabulary-versions) names other tables or another
vocabulary than the tested ones is marked `tested: false`:

```json
  "cmip": {
    "tables": "DR-1.2.2.5-v1.0.2",
    "vocabulary": "2.5.11",
    "universe": "3.4.12",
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
  "mipwright": "0.3.0",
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
  "mipwright": "0.3.0",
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

`status` is `written`, `kept` (with [`--missing`](#after-a-failure)), `failed` with the whole message,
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

## What no file can tell

Some mistakes pass every check, because they are in no file: a flux with the wrong sign, a
field that is a sum where everyone thought it was a mean. The plugin's conformance kit lists the
outputs where that can happen, for someone who knows the model to read once
([Recipes and reviews](../plugin/recipes.md#what-the-files-cant-tell)). If you write recipes of
your own, ask the plugin's author to run the sign review on them, or read it yourself.
