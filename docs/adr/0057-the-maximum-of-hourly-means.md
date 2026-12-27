# 57. The maximum hourly precipitation is made from hourly means

Status: accepted, 2026-12-27. Extends ADR 39.

Context: ADR 39 makes maxima from maxima only, because the highest of some means is lower than the true
maximum. For `pr_tmax-u-hxy-u` the highest mean is what CMIP asks for. Its long name is "Maximum Hourly
Precipitation Rate", and the data request describes the daily one as "Daily Maximum Hourly Precipitation
Rate". Its `cell_methods` say only `time: maximum`. The highest rate of a single 10-minute step would be the
wrong number here, and usually a higher one.

Decision: the spec says which outputs are an extreme of means, and how long each mean is
(`VariableSpec.extreme_of_means`). There is one: `pr_tmax-u-hxy-u`, means over 1 hour. For it, the time stage takes
means whose time bounds are exactly that long, whatever the model's time step. Longer and shorter means are
refused. Input that holds maxima passes as before, with a note in `diagnose` and in the run record
(`extreme_from_means`) that the file doesn't say what they are maxima of.

Rejected: a flag in the model description, since this is true for every model. Looking for the word "hourly" in the
long name during a run: the next release of the tables may word it differently. A test compares the
list with the long names instead.

Consequences: any model that writes hourly mean precipitation can make this output. One that writes only shorter means
can't yet, because a recipe has one operation over time.
