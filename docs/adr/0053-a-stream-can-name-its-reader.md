# 53. A stream can name its own reader

Status: accepted, 2026-12-27

Context: a model description names one reader, and it reads all of the model's files. A coupled model can have parts that
write in different ways. In AWI-ESM3, the atmosphere and the ocean write netCDF through XIOS, and the vegetation model
LPJ-GUESS writes text tables. One reader for both would have to find out from each file which kind it is, and would be
two readers in one.

Decision: a stream may say `reader`, the registered name of the reader for its files. Without it, the reader at the top of
the model description is used, as before. That one is still required.

- It belongs to the stream, because a stream is a set of files written in one way (ADR 20). It isn't allowed on a
  variable, which can be in several streams.
- What a reader has to provide stays the same. `ModelVariable` says which reader a variable has, and everything that finds
  or reads files looks there: a run, `diagnose`, `status`, `Workbench` (ADR 51) and the conformance kit.
- All inputs of one output have to be read by the same reader. The recipe stage refuses anything else, before a file is
  opened.
- The run record names the reader that was used for this output, no longer always the model's.

Rejected: one reader that passes the files on to others. The run record and the conformance kit would see only the outer one,
and each plugin would write that code again.

Rejected: joining the data of several readers in one output. Two parts of a model give the same cell's centre with
different digits, so somebody has to decide when two cells are the same. No output needs it yet. `Workbench.read` also takes
one list of files, and it couldn't tell which reader each file is for.

Rejected: a model description for each part of the model. An output's source and grids are those of the whole model, and a run
file names one model.

Consequences:

- Plugins with one reader don't change.
- `check_model` asks for all readers that the description names. A run stops only the outputs whose reader is missing.
- Files made before are out of date for `run --missing`, as after any update.
