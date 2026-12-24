# 46. A run says where it is, so a killed one can be told from one that goes on

Status: accepted, 2026-12-24. Extends 34 (history) and replaces part of 43 (a run says how far it is).

Context: a run that is killed can't write that it ended, so its outputs stay `running` in the history. `status`
says "unless the run was killed since" and leaves the question to the user. ADR 43 rejected looking whether the
process is still there, because it may be on another node. That is true, but often it isn't, and even on another
node the user has to know which job to look for.

Decision: the history of a run also has `host`, `pid`, `pid_started` and `slurm_job`.

- `host` is the computer's name, `pid` the process of the run itself, not of the files side by side.
- `pid_started` tells that process from a later one with the same number: when the computer was started (boot ID),
  the process namespace, because a container can have numbers of its own, and when the process was started. It is
  null where the system doesn't say (only Linux does).
- `slurm_job` is `SLURM_JOB_ID` if it is set, else null. mipwright only writes it down. It never asks Slurm.

`status` uses them only for a run that has no end:

- on the same computer, and the process is gone or is another one: the run was killed. What it was writing is
  `failed`, with "the run was killed while it was writing this", and what it hadn't reached is `missing`. The history is read once more before, in case the run just came to its end;
- on the same computer, and the process is there: `running`, without "unless";
- on another computer or in another container, or if the system doesn't say: `running` as today, with the computer, the process and the
  Slurm job to look for.

The files still decide first (ADR 36): an output whose files are all there is `done`, whatever happened to its run.

Rejected: a sign of life every minute (as in ADR 43: many small writes, and a full disk or a slow file system
would make a healthy run look dead). Asking Slurm: mipwright must work without it, and the job number is enough
for `squeue` or `sacct`. Writing the end from a signal handler: SIGKILL, which the memory limit uses, can't be
caught.

Consequences: a killed output counts as `failed` and not as `running`, so a script that waits while anything is
`running` no longer waits for ever on the same computer. From a login node, looking at a job on a compute node,
the answer is still "look for job N". The history has the name of a computer and a job number now, which are not
in the output files or their records.
