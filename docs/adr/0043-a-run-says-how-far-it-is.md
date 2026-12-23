# 43. A run says how far it is, while it is going

Status: accepted, 2026-12-23

Context: `run` said which output it had started, and whether an output worked only at the very end. With a
hundred outputs, a failure in the second one was seen hours later. `status`, from another terminal, showed
the finished ones, but an output being written looked the same as one that waits.

Decision: `run` prints a line when each output is finished: how many are, `ok`, `kept` or `FAIL`, the name,
how long it took, and the first line of the error. It goes to standard error like the other progress; the
report on standard output stays as it was. In Python, `run` takes `finished` for this, next to `progress`,
which still gets the name of an output that is started. The two are never called at the same time, so a
caller needs no lock.

The history (ADR 34) is also written when an output is started, as `running` with the time. `status`
(ADR 36) has a fifth state for it, `running`. The files still decide first: an output whose file is there is
never `running`.

A run that is killed can't write that it ended, so `running` can also mean that nobody is writing any more.
`status` says so and gives the time since the start; whoever started the run knows which it is.

Rejected: looking whether the process is still there, because it may be on another node. A sign of life
written every few seconds: a thread and many small writes, for a question the job scheduler answers. Calling
an output `failed` after some time: how long one may take depends on the model and the machine.

Consequences: the history is written twice per output. A script that reads the states from `status --json`
has to know one more.
