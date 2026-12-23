# 36. The status of a run file is found without reading model output

Status: accepted, 2026-12-23

Context: with a hundred outputs, some done, some failed and some from before a correction, the only way to
see where a run file stands was to start it again with `--missing`. That opens every input and computes
whatever isn't there.

Decision: `mipwright status` puts each selected output in one of four states. The files decide:

- `done`: the file over the run's time is there, and `run --missing` would keep it (ADR 33);
- `out of date`: it is there, but this run would make it differently. All differences are listed;
- `failed` and `missing`: there is no file. The last run in the history (ADR 34) that was asked for the
  output says which of the two, and why.

For the comparison, `planned_record` gives the part of a record that is known before an input is opened:
recipe, streams and files, code, model description, tables and vocabulary. `run` builds its records from the
same function. The rest (units, time methods, conversion) follows from that part and from what is in the
files, and a file that changed is noticed by its time. A test lists what is left out, so a new entry
in the record needs a decision.

Rejected: letting the history say what is done; files are moved and deleted without it. Going through the
stages as `diagnose` does: it takes minutes, and answers another question, whether an output would work now.

Consequences: the history is now read, but only to explain. Removing it changes no output from done to
something else. A reader's `files` may look into a file to say whether it belongs to a year; it should
read no more than it needs, because `status` waits for it.
