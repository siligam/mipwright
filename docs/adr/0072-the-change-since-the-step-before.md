# 72. The change since the step before

Status: accepted, 2026-12-29

Context: CMIP7 asks for the daily change of the water in the soil, in the snow and on leaves (`dslw`, `dsn`, `dcw`), in
`kg m-2`. Models usually write the water itself, as daily means. No operation can subtract one time step from the next.
The first step of a run needs the last one before it, which is in the file of the year before, and a run reads only its own
years. In a simulation's first year there is no such file.

Decision: `time_change(x)` is a recipe operation. It gives `x` less `x` one time step earlier.

- **What it means.** For daily means it is today's mean less yesterday's: the change over 24 hours, averaged over the day.
  That fits `time: mean`. It isn't the change from midnight to midnight, so it doesn't add up exactly with the day's rain,
  evaporation and runoff. The recipe in the run record shows which one it is.
- **Time.** The result has the time steps and bounds of `x`, at the output's frequency. The steps have to follow each other
  without a gap, or the recipe is refused.
- **The step before the run.** The run also looks for the file before its first year, and keeps one step of it. This file is
  one of the inputs in the record, so an output is out of date when it changes. If only some of a recipe's
  inputs have such a file, none is used.
- **No file before.** The first step is missing, in every cell. `run` and `diagnose` warn and name the file they looked for, since
  it may only have been forgotten. The output is written, with all its days.
- **Refused:** snapshots, data summed over each step, an `x` without time, a temperature in `degC`, `time_change` in the
  formula of a level, and together with `time_mean`, `time_max` or `time_min` in one recipe.

An operation says that it needs the step before (a new field of `Operation`, like `resamples_time`). The run does the rest,
so readers have nothing to do.

Rejected:

- The change from midnight to midnight. It is the better one for a water balance, but needs snapshots at midnight, and
  models often don't write them. With snapshots it can be added later, under a name of its own.
- Leaving out the first day. The file would say it has the whole year and have 364 days.
- 0 for the first day. It would say that nothing changed.
- Refusing a run without the file before. A simulation's first year could never be written.
- Letting the reader add the step before, as for the snapshot at New Year. It doesn't know the recipe, so it would add a
  file to every output, and each reader would need it.

Consequences: `dslw`, `dsn` and `dcw` for AWI-ESM3, as `time_change(mrso)`, `time_change(snw)` and
`time_change(scale(src, factor=1000, units="kg m-3"))`. An output's first day depends on where the simulation starts, not
where the run does, if the files are there. `run --missing` (ADR 42) counts the file before as one of a file's years: if it
appears later, the first output file is refused as out of date.
