# 34. Each run leaves a history, failures included

Status: accepted, 2026-12-23

Context: a written file has a record. An output that failed had nothing but a message in the terminal or a
job's log, which is often gone when someone asks why a variable is missing, or what fixed it.

Decision: every `run` writes one JSON file to `<root>/records/runs/`: the run file, versions, the code of
mipwright, the model and its reader (ADR 32), start, end, and for each output whether it was written, kept,
failed (with the message) or not reached. It is written at the start and again after every output, each
time in one step.

One file per run and not one log for all, because several jobs may write into the same output root at once,
and appending from different nodes isn't safe on every cluster file system.

A history that can't be written is reported once and stops nothing. This differs from the record, without
which no file is kept: the record belongs to the data, the history to the work.

Rejected: a database, for the same reason as one log. Writing only at the end: a job that hits its time
limit is the one whose history is needed most. Letting `--missing` read it: the files and their records say
what is there, and the history could be out of date.

Consequences: output roots get one small file per run. Nothing in mipwright reads them yet.
