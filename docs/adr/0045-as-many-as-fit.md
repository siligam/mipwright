# 45. As many files at a time as there are cores and memory for

Status: accepted, 2026-12-24. Extends 29 (outputs side by side) and 44 (files side by side).

Context: how many files can be written at a time was for the user to say, and the only way to know was to try.
Too few leave most of a node idle. With too many the memory runs out, and the system kills a process, whose
output then failed. Since ADR 44 the history has the peak memory of each file. In a run of 121 outputs on
Levante (two years, 126 files, 48 at a time) a process needed 0.7 to 1.6 GB for a file below 20 GB of input and
output, hardly depending on its size, and 1.8 to 2.1 GB for the largest, daily ocean data on all levels.

Decision:

- `--jobs auto` takes one file per core this process may use, but no more than its memory is enough for. The
  default stays one file at a time.
- Cores and memory are read from the CPU affinity, the control groups (cgroup v2) at every level above the
  process, and the free memory of the computer. The smallest holds. So Slurm and containers are respected
  without mipwright knowing them. Of the memory found, a tenth is left free.
- A file is expected to need 1.7 GB and four of its chunks. The next file is started when its estimate fits
  beside those of the files being written. One that needs more than there is runs alone.
- `--memory` sets the limit by hand. With a number of jobs and no `--memory` there is no limit, as before.
- A file whose process was killed is tried once more after all others, with no other process there. If it is
  killed again, its output fails. The same holds for preparing an output, and also with a fixed number of jobs.
- One loop hands out the work and waits for it, not a thread per lane as before, so that one place knows what
  is running.

Tried on Levante, each on a node of its own at the same time: the 121 outputs with `auto` (128 jobs) and with 48
jobs both took 10 min 17 s, with the same numbers in all 126 records. The longest file alone takes 9 minutes.
With 128 the files took 10 % more time in sum, and the node used 87 GB instead of 63, so there is no upper limit
besides the cores. With 5 GB for 10 outputs and 12 jobs, two processes were killed, their second try worked, and
all outputs were written. Slurm still called that job or step `OUT_OF_MEMORY`.

Rejected: letting a small file overtake one that doesn't fit yet, because the large one could then wait until
the end, which is what ADR 44 avoids. Reading Slurm's variables: they don't cover containers, and what the
system enforces is what counts. Measuring the memory of running processes and starting more while some is free:
a file needs its most memory late, so too many would be started. Deleting the hidden `.tmp` file of a killed
try: it can't be told from the file of another run that is still writing.

Consequences: the estimate comes from one model and one computer, so for others it can be too low; the second
try is there for that. A file is started later than possible when it needs less than expected. A process that
dies for another reason than memory is tried twice too.
