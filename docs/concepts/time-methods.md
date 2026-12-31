# Time methods

Two monthly files can look exactly alike: the same name, the same units, 12 time steps a year.
In one, each value is the mean over the month. In the other, it is a snapshot taken at one moment
of the month. Only the first is what CMIP means by a monthly mean.

So mipwright keeps track of *how* each input was sampled in time. There are five methods, named
as in CF's `cell_methods`: `mean`, `point` (a snapshot), `maximum`, `minimum` and `sum`. In the
CMIP7 tables that come with mipwright, 660 of 892 entries ask for a plain mean and 182 for point
values.

<figure class="mw-figure">
--8<-- "i10-time-methods.svg"
<figcaption>An input can only make an output of its own kind. All but sums can also come from a finer
input: the highest of the daily maxima is the monthly maximum, and every sixth hourly snapshot is a 6-hourly one.</figcaption>
</figure>

## Why so strict

**A mean of snapshots** can be close to the true mean if there are many of them. With one a
month, it isn't a mean at all. The files don't say which of the two is good enough, so
mipwright refuses both. Have the model write means, or use the point version of the output
(`tpt`) if the data request has one.

**A mean of maxima** is not a maximum. Averaging the daily maxima of a month gives a typical hot
day, and a monthly `time: maximum` asks for the hottest moment. The units and the time axis would
be right in both cases, and nobody would notice from the file. So each output has its own operation:
`time_mean` for means, `time_max` for maxima, `time_min` for minima, `take_snapshots` for snapshots. The wrong one is refused:

```text
[recipe] atmos.tas.tmax-h2m-hxy-u.mon.glb: the output is a time maximum ('area: mean time: maximum'); time_mean can't make it; use time_max
```

**A maximum of means** is too low. The hottest hourly mean of a day isn't its hottest moment, so
`time_max` takes only input that the model wrote as maxima, and `time_min` only minima
([ADR 0039](../adr/0039-extremes-over-time.md)). There are two exceptions:

- **Each mean is a single time step of the model.** Then it is that step's value, and nothing is lost. The files
  don't show it, so the model description says how long a step is: `time_step: 1h` on the stream. With a step of
  10 minutes, hourly means are still refused ([ADR 0058](../adr/0058-the-models-time-step.md)).
- **CMIP asks for the highest mean.** The daily maximum of `pr` is the "Maximum Hourly Precipitation Rate", so it is
  made from hourly means, for every model ([ADR 0057](../adr/0057-the-maximum-of-hourly-means.md)).

**The mean of daily maxima** is an output of its own (`tmaxavg`, `time: maximum within days time: mean
over days`): the typical hot day. It is `time_mean` of daily maxima, and the input's steps must be days.
The mean of hourly maxima would be too low, and nothing in the file would show it, so it is refused
([ADR 0041](../adr/0041-monthly-means-of-daily-extremes.md)):

```text
[recipe] atmos.sfcWind.tmaxavg-h10m-hxy-u.mon.glb: the output is made of the maximum of each day ('area: mean time: maximum within days time: mean over days'), and the input's steps are not days, e.g. 0.04167 days; read a daily stream of time method maximum
```

## Who says how it was sampled

The file, if it can: XIOS writes `online_operation`, and AWI-ESM3's reader passes it on. If the
file doesn't say, the model description does (`time_method: point` on the stream). If they
disagree, one of them is wrong, and mipwright stops.

If neither says, mipwright assumes a mean, as most output is. The run record then has an entry
`assumed_time_method`, for someone who knows the model to look at
([Assumptions, in the open](../using/records.md#assumptions-in-the-open)).

More: [ADR 0015](../adr/0015-time-methods.md), [ADR 0017](../adr/0017-time-mean-in-recipes.md),
[ADR 0022](../adr/0022-no-means-from-point-samples.md).
