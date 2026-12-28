# 70. What is unusual but can be right gets a warning, such as years beyond the experiment

Status: accepted, 2026-12-28.

Context: with `experiment_id: esm-hist` and the years 2500 to 2501, `run` wrote files and nothing said that this is odd.
The vocabulary has a start and an end for many experiments, 1850 to 2021 for `esm-hist`, and nothing used them. The
likely mistakes are an identity copied from another run file, and a scenario that is written as the historical run it
continues. But a historical run can also have gone on for longer, and not everybody writes files to publish them.

Decision: mipwright refuses where the output would be wrong, or where it can't tell what is right. Where the output is
right and only something about it is unusual, it writes it and says so.

The years are the second kind. The model's data comes through a plugin, and turning it into the right output is what
people rely on mipwright for. How long a simulation went on is what its owner says about it, and the values of 2022 are
as good as those of 2021.

- `RunFile.warnings` compares `input.years` with the vocabulary (`years` of the profile's vocabulary, ADR 61). If it has
  only a start or only an end, only that one counts. If it has none, as for `piControl`, any years are fine.
- `diagnose` shows the warning on top, `run` at the end, once and not for each output. The run record has it as
  `run_file_warnings`. It is not part of how a file was made, so `run --missing` keeps files with and without it.

Rejected:

- Refusing. The only way around it would be to name another experiment, and then the file says something false.
- Refusing, with a key in the run file to allow it: one more key to explain, for the same result.
- A warning for a run that is shorter than the experiment (`min_number_yrs_per_sim`): a short run is how one starts, and
  long ones are written in parts.

Consequences: a file with the wrong experiment in its name can still be written, if nobody reads the warning.
`input.months` is not compared: all starts in the vocabulary are a 1 January, and all ends a 31 December. Whether the
years are fit for publishing isn't checked.
