# Running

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
[`mipwright status`](following.md#how-far-is-it).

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
the ocean, layers count by their thickness; on pressure levels, and where the values are sums over a layer (`phcint`), each level counts the same. Missing
values are left out. A cell that is partly land counts in full and every month counts the same, so take
the mean as a number to look at, not for a budget. If the output has no cell areas to weight by, its line
says so.

The numbers are in the [record](records.md) too, as `values`. An output where every value is missing
[fails](refusals.md#a-file-without-any-value).

`run` also warns if single time steps have no value, or an infinite one:

```text
atmos.tas.tavg-h2m-hxy-u.mon.glb:
warning: 1 of 12 time steps has no value, the first is 1850-02-15 00:00. That can be right, such as for sea ice in a month without any; else look at the model's output
```

An infinite value is nearly always a mistake: a division by zero in the recipe or the model, or a number too large for
the file.

There is one more mistake `run` can see by itself. Some outputs are for a part of the globe only: `cell_methods` says
`area: mean where land`. If the grid covers the whole globe and no value is missing, there is something else over the
sea, usually 0:

```text
land.mrro.tavg-u-hxy-lnd.mon.glb:
warning: CMIP wants values only where there is land, but every cell of the globe has one. If the model writes 0 elsewhere, set those cells to missing
```

The file is there all the same, but don't publish it like this. The model description can say where land is, with a
[mask](../plugin/model.md#a-mask-for-land-or-sea). `diagnose` reads no values, so it can't warn you.

## Are the cell areas there?

Whoever takes a mean over the globe needs the area of each cell. A file doesn't have it. It only names the variable
that does, `areacella` or `areacello`, and that is an output of its own, one for each grid. If you haven't
written it, `run` says so at the end:

```text
note: 2 outputs name areacella on grid g271 for the area of the cells, and there is no such file yet (written by atmos.areacella.ti-u-hxy-u.fx.glb@oifs_regular_cells)
```

The same goes for the volume of the ocean's cells, `volcello`. You need each of them once, so any `output.version` in the
same folder counts. It is only a note, because the area may also come from somewhere else. If no recipe writes it, the
note says that instead.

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

All files of an output have chunks of the same size, and for monthly data every file but the last ends with a
whole chunk. So tools such as VirtualiZarr can join them into one Zarr array without copying the data. Daily data in the
standard calendar can't be joined that way yet, because no useful chunk size divides both 365 and 366 days
([ADR 0102](../adr/0102-chunks-that-can-be-joined.md)).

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
[history of the run](records.md#what-happened-in-each-run). Hourly input depends more on how busy the file system is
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
removed, so a file with a CMIP7 name in the output tree has passed. If its [record](records.md)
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
[record](records.md) with the one it would write now: recipe, input files, code, model description,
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
[compare the two](comparing.md#what-changed-between-two-versions).
