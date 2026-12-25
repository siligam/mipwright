# Comparing outputs

Each file has passed its checks by the time it has its name. Those checks look at one file at a time, and at
its names, attributes and coordinates, not at its values. Two commands compare the values:
`compare` with an older version of the same outputs, and `crosscheck` with related outputs next to them.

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
the files are counted too. The lines with `made with` come from the two [records](records.md): what was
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
The usual harmless reason is the [order of averaging](records.md#averages-in-the-wrong-order): the speed of the monthly
mean wind is not the monthly mean of the daily wind speed. A small difference on average with larger ones in a few
places looks like that. One in the same direction everywhere is worth a closer look first.

**No difference is no proof.** If the model's own values are wrong, they are wrong in both files. An output without
a partner wasn't checked at all; `--json` lists these. And because the limit follows the largest value, an error only
where values are small can pass.

Values that one of the files doesn't have are left out and counted, as for sea ice that was there for only some days of
the month. So are months that the daily file doesn't cover. If the folder has several versions of an output, the newest
one is used.

It reads the finer files in full, so give it `--jobs` for a large folder ([how many](running.md#several-at-a-time)).

## What no file can tell

Some mistakes pass every check, because they are in no file: a flux with the wrong sign, a
field that is a sum where everyone thought it was a mean. The plugin's conformance kit lists the
outputs where that can happen, for someone who knows the model to read once
([Recipes and reviews](../plugin/recipes.md#what-the-files-cant-tell)). If you write recipes of
your own, ask the plugin's author to run the sign review on them, or read it yourself.
