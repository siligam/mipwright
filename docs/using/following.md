# Following a run

A long run goes on for hours, often in a job somewhere else. Two commands say how far it is, from any
terminal that sees the output folder: `status` prints it once, and `watch` keeps it on the screen. Neither
changes anything.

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
up if there are several; it is left out if no [history](records.md#what-happened-in-each-run) has it.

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
([a long run becomes several files](running.md#a-long-run-becomes-several-files)). So are the files that are there while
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
uv pip install "mipwright[tui] @ git+https://github.com/siligam/mipwright@v0.16.0"
```

It needs a terminal. In a script, use `status`.
