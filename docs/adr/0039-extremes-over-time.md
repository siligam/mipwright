# 39. Maxima and minima over time are made from maxima and minima

Status: accepted, 2026-12-23

Context: CMIP7 asks for monthly maxima and minima, such as the strongest wind gust of a month. A model that
writes the maximum of each hour or day has all that is needed, but no operation took an extreme over time, so
the output needed a monthly stream from the model.

Decision: `time_max(x)` and `time_min(x)` are recipe operations next to `time_mean` (ADR 17). They take the
highest or lowest value in each period of the output's frequency. Periods, time bounds and refusals are those of
`time_mean`: a gap or a partial month is refused, a missing value in a step makes its period missing, and
every input of the recipe is inside exactly one operation over time.

- The input has to hold maxima already for `time_max`, and minima for `time_min` (ADR 15, unchanged). The
  highest of the hourly means or of some snapshots is lower than the true maximum, and nothing in the file
  would show it.
- An operation over time says what it makes (`time_method`: `mean`, `maximum` or `minimum`), and that must be
  the last `time:` method of the output. So `time_mean` can't make a monthly maximum, and `time_max` can't make
  a mean. The refusal names the right operation.
- The input's time method is checked before its frequency. Otherwise hourly means for a daily maximum would first
  be told to use `time_max`, and then be refused.
- The run record has the periods under the operation's name.

Rejected: one operation `time_reduce(x, method="max")`: the method would be a text to get wrong, and the output
already says it. Letting `time_mean` do what the output's `cell_methods` says: the recipe would say "mean" where
a maximum is taken.

Consequences: `time_method` is a new field of `Operation`, `mean` by default, so a plugin's own operation over
time has to set it if it makes something else. The monthly mean of daily maxima (`tmaxavg`) is still not possible:
its input and `time_mean` fit, but no axis kind takes its time axis. An extreme of a sum is not the sum of the
extremes, and a minus sign turns maxima into minima; a recipe that does arithmetic on maxima isn't checked for
that, with these operations or without them.
