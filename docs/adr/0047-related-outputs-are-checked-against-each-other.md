# 47. Related outputs are checked against each other

Status: accepted, 2026-12-25

Context: every check so far looks at one file. A file can have the right units, axes and attributes and still
hold wrong numbers: the month's highest daily maximum, for example, where the mean of the daily maxima belongs. The
daily file next to it has the answer, and many outputs have such a partner.

Decision: `mipwright crosscheck FOLDER` compares related files value by value.

| Rule | Example |
|---|---|
| the mean over the finer steps is the coarser mean | `siconc` day and mon |
| the mean of the daily extremes is the monthly `tmaxavg` or `tminavg` | `tas` |
| the highest of the finer maxima is the coarser maximum, and the lowest of the minima the minimum | `wsg` 1hr and mon |
| the same snapshot is in both files | `ps` 1hr and 3hr |
| a region is a piece of the globe | `hurs` 30S-90S and glb |
| minimum <= mean <= maximum | `sfcWind` tavg and tmax |

- FOLDER is any folder with CMIP7 files, also from other tools. No run file, model, record or vocabulary is
  needed.
- What is related comes from the file names: variable, branding, frequency, region, grid, and the run. There is
  no list to look after. Over time, an output is compared with the next finer one there is.
- Steps are matched by their time bounds, snapshots by their time. A coarser interval is compared only if the
  finer file covers all of it. Means are weighted with the length of the steps.
- A cell that is missing in some of the finer steps is left out and counted. What the coarser mean should be
  there depends on the model.
- Differences up to 0.00001 of the largest value in the pair are rounding. It is one number for all variables.
- The newest version of each output is used, and the report says how many files that leaves out.
- The report says `differs`, never `wrong`, with the largest difference, its place, and the mean difference.
  Outputs without a partner are counted, so that a clean report isn't read as "everything is right". The exit
  code is 1 if a pair differs or can't be read. Files are never changed.

Rejected:

- Comparing the means in the run records: a record has one mean per file, and other tools' files have none.
- Doing it at the end of `run`: the partner may come from another run, and the finer files are read again.
- Failing the output in `run`: a difference says that one of two files is off, not which.
- Only minimum <= mean <= maximum: it is cheap, but the example above passes it.
- A limit per variable: someone has to choose and maintain it (ADR 37). `compare` has no limit at all, because
  it looks for any change; here two files are rounded separately and are never quite equal.

Consequences:

- If both files are made from the same input by the same code, an error in the input is in both, and this finds
  nothing.
- Differences can be right. A model may average something that isn't linear in another order (ADR 30), or write
  its streams differently. A person decides.
- The limit is relative to the largest value, so an error only where values are small can pass.
- The limit is a judgement: well above the rounding of files stored with about five digits. Files stored with
  fewer digits can differ by more.
- Finer files are read in full, so it takes minutes, like `compare`.
