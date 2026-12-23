# 33. A run continues only with files it would make the same way

Status: accepted, 2026-12-23

Context: a run that stopped halfway could simply be started again, but every output that was there already
failed with "refusing to overwrite it", and the command ended with 1. In a job's log that looks the same as
a real failure. Leaving out whatever exists would be worse: after a correction, old files would stay
among the new ones.

Decision: `run --missing` prepares every output as usual, up to the point where it would be computed. If
its file is there, it is kept when nothing differs in

- the record: recipe, inputs, units, code (ADR 32), model description, tables and vocabulary. The run
  file's name and the commit may differ: the same source is the same code;
- the global attributes, apart from the file's own id and date;
- the input files and the grid's files: none was changed after the output was started. The record has
  that time, because a file can change between being read and the output being written.

Otherwise the output fails and lists every difference. Without a record that can be read it fails too.

Rejected: making this the default. Whoever starts a run a second time by mistake should hear of it. Checksums
of the input: reading it all again takes as long as the run. Resuming inside an output: outputs are quick
to redo, and a half-written file is a risk.

Consequences: input files that were copied or touched count as changed. A comment in the code does as well.
Files written before the record had the code can't be kept.
