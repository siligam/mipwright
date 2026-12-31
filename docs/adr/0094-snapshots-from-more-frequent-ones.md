# 94. Snapshots from more frequent ones

Status: accepted, 2026-12-31

Context: CMIP7 asks for snapshots every 3 or 6 hours. A model that writes them every hour has all of these already, but a recipe couldn't take
them: input that comes more often than the output is refused, and the operations over time make means, maxima and minima. AWI-ESM3 writes the
wind at 10 m every hour and every 3 hours, and CMIP7 also wants it every 6 hours.

Decision: a new operation, `take_snapshots(x)`. It takes the snapshots that the output has and leaves out the others.

- **Which ones follows from the output's name.** For `6hr` it is those at 00, 06, 12 and 18 h, for `3hr` those at 00, 03, 06 h and so on, by the
  time in the file. The recipe doesn't say it.
- **No value and no time is changed.** Nothing is interpolated. Snapshots at half past, or every 6 hours from 03 h, are refused.
- **All have to be there.** If one of the output's snapshots is missing between two others, the recipe is refused. A missing one that the output
  doesn't have is no problem.
- **Snapshots only.** An hourly mean is refused, as for every output that asks for `time: point` (ADR 15).
- **It is written in the recipe.** The run doesn't take a finer stream by itself (ADR 20), and says what to write if the recipe names one.

It counts as an operation over time, like `time_mean`: every input has to be inside it, a derived input can't use it, and the run record says how
many snapshots were taken from how many. Two rules differ, because it only picks:

- It can stand inside or outside an operation that is not linear, without a warning (ADR 30).
- An input whose mask changes in time can go into it (ADR 75). A step outside the mask is missing, and no other step with it.

Rejected:

- Letting the run pick them whenever a finer stream is named. The record would show it, but the recipe wouldn't.
- An hour to start from, as in `take_snapshots(x, first="03h")`. All of CMIP7's 3- and 6-hourly outputs that we have seen start at midnight.
- Monthly snapshots. CMIP7 has seven outputs of that kind, and doesn't say at which moment of the month.

Consequences: 2 more outputs for AWI-ESM3, the 6-hourly wind at 10 m from the 3-hourly one.
