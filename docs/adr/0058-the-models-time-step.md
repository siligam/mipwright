# 58. A stream can say how long the model's time step is

Status: accepted, 2026-12-27. Extends ADR 30 and ADR 39.

Context: a mean over a single time step is the value of that step. If a stream has such a mean for every step,
the highest of them is the model's true maximum, and `time_max` could take them. Whether that is so depends on
the model. With a step of an hour, hourly means will do. With a step of 10 minutes each of them is
the average of six values, and the maximum is lost. ADR 30 has the same question, and guesses that a mean over an
hour or less is a single step.

Decision: a stream may have a `time_step`, like `1h` or `15min`: that of the part of the model that wrote it. Where the time
bounds of its means are exactly as long,

- they can make a maximum or minimum, as if each were the maximum or minimum of its step;
- they reach an operation that is not linear without the warning of ADR 30.

Where the means are longer than `time_step`, that warning comes, also below an hour. Time bounds shorter than
`time_step` are an error. Without `time_step` nothing changes: means can't make a maximum, and ADR 30 keeps its guess.
`diagnose` and the run record (`extreme_from_means`) say when a maximum or minimum rests on it.

Rejected:

- A flag such as `extremes_from_means: true`. It states a conclusion that nobody can check. The time step is a
  fact from the model's namelist, and mipwright draws the conclusion.
- Reading it from the files. XIOS writes `interval_operation`, but that is how often it samples. A model with
  a step of 15 minutes can be sampled once an hour, and its files look the same.
- One time step for the whole model. The ocean and the atmosphere have different ones.
- Taking hourly means with a warning. The output would be too low, and the file wouldn't show it.

Consequences: AWI-ESM3 at low resolution can write the daily maximum and minimum of `hurs` from its hourly means. A
model that writes such extremes itself needs nothing. One with shorter steps and only hourly means is still refused.
A wrong `time_step` can't be seen in the files, so it needs the same care as any fact in the model description.
