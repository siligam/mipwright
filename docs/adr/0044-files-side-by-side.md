# 44. Files run side by side, the most work first

Status: accepted, 2026-12-24. Extends 29 (outputs side by side) and 40 (a long run as several files).

Context: with `--jobs`, one output was one task, taken in the order of the run file. On one node of Levante,
two years with 121 outputs took 26 minutes. Five outputs, daily ocean data on all levels, took 11 to 18 minutes
each and were started last. Started first, they still took 18 minutes, as long as the longest of them. Each is
two files, one per year, and nothing in one file depends on the other. With a process per year and output the
five took 8 minutes.

Decision: with `--jobs` over 1 the task is one file, and there are two rounds.

- First every output is prepared: its inputs are opened, every check before the writing is made, and its files
  are known. Nothing is written yet. An output that can't work fails here, before the long ones start.
- Then the files are written, the one with the most work first. Its work is the bytes of its inputs and of the
  file itself, not compressed. Output alone would be wrong: a monthly mean of ten years of hours is a small file
  that takes long.
- The process that writes a file prepares the output again, since open files can't be handed from one process to
  another. It looks only at its own file's name, because the others may be there by now.
- After one file of an output failed, none of its other files is started. Those under way are finished and
  stay, and `--missing` writes the rest, as before.
- The history says for each file what it read and wrote, how long it took and the most memory its process used.

With one job nothing changes: each output is prepared and written in the order of the run file.

Rejected: ordering by the times of earlier runs, as the first run has none. In a replay of the measured times,
the order by size was as good. Writing small files already in the first round: the long ones would start later.
One process for all files of an output, with threads: netCDF's lock makes them wait for each other (ADR 29).

Consequences: file names, cuts and values are the same as before. The report keeps the order of the run file, but
outputs are started in another one. Preparing twice costs one to a few seconds per file. Several large files are
now written at the same time, so the same `--jobs` can need more memory than before. How many fit is still for
the user to say; what the history has about memory is meant for doing that better. `started` in a record is
when that file's inputs were opened, so the files of one output can have different ones.
