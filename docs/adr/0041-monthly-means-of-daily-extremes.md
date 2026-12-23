# 41. Monthly means of daily extremes have climatology bounds and need daily input

Status: proposed, 2026-12-23

Context: CMIP7 asks for the monthly mean of the daily maxima and minima of `tas`, and of the daily maxima of
`sfcWind`. `time_mean` of daily maxima makes the values (ADR 17, ADR 39), but the tables give these outputs the
time axis `time4`, marked as a climatology, and no kind took it.

CF (section 7.4) counts a statistic `within days ... over days` as climatological. The time coordinate then has the
attribute `climatology` and no `bounds`. The values of the bounds are the start of the first day and the end of
the last one, so for whole days they are the edges of the month. CMOR names the variable `climatology_bnds`. The
official checker expects that name, and months that follow each other as in any monthly file.

Decision:

- The kind `time` takes `time4` too. It writes `climatology_bnds` and the attribute `climatology`. Everything else,
  its checks included, is as for other monthly means.
- `time2` (a mean January of many years) and `time3` (a mean day) stay without a kind. Their steps are not
  ordinary months.
- An output made of daily values needs input steps of one day. The mean of hourly maxima is lower than the mean of
  daily maxima, a monthly maximum is higher. Units, input method and time axis fit in both cases, so this is
  checked before anything is computed.

Rejected: a kind of its own for `time4`. It would be a copy of `time` with two other names.

Consequences: `time` claims `time4` by its name. The table's entry differs from those of `time2` and `time3` only in
its name and its `long_name`. Daily maxima can't be made from hourly ones on the way to the monthly mean, because
a recipe has one operation over time: the model has to write them. A model that writes the monthly mean of daily
maxima itself can't be read for these outputs yet. Its steps are months, and nothing in the file would say
that they were made from daily maxima.
