# 70. A run has only years that its experiment has

Status: accepted, 2026-12-28.

Context: with `experiment_id: esm-hist` and the years 2500 to 2501, `run` wrote files and every check passed. The likely
mistakes are an identity copied from another run file, and a scenario that is written as the historical run it continues.
The files look right, and only their name and their dates don't belong together. The vocabulary has a start and an end
for many experiments, 1850 to 2021 for `esm-hist`, and nothing used them.

Decision: loading a run file compares `input.years` with them, once the identity is valid. Years before the start or
after the end are a problem like any other in the run file, so nothing is read or written. If the vocabulary has only one
of the two, only that one counts. If it has none, as for `piControl`, any years are fine. The profile's vocabulary
answers it (`years`, ADR 61).

Rejected:

- A warning. A file with the wrong experiment in its name is wrong as a whole, and a warning is easily missed.
- A key in the run file to allow it. Nobody has needed one yet, and the years can end where the experiment does.
- Refusing a run that is shorter than the experiment (`min_number_yrs_per_sim`): a short run is how one starts, and long
  ones are written in parts.

Consequences: a historical run that went on after 2021 can be written only until then. `input.months` is not compared: all
starts in the vocabulary are a 1 January, and all ends a 31 December. If the vocabulary gets a date wrong, its next
version has to put it right.
