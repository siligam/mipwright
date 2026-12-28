# 69. An output without a value fails, and a time step without one gets a warning

Status: accepted, 2026-12-28. Extends ADRs 35 and 59.

Context: the checks read no values. An output where every value was missing passed all of them: `run` said `ok`, the
record had `values: null`, and the table of the values left the output out. A single month without values, or with
infinite ones, was not mentioned at all.

Decision: `run` looks for it while the values go into the file (ADR 35).

- No value at all: the output fails before its file gets its name, so neither file nor record is left. In an output of
  several files (ADR 40) this holds for each file, and the ones before it stay.
- A time step without a value, or with an infinite one: a warning with the number of steps and the date of the first. The
  run record has it in `values`, as `empty_steps` and `infinite_steps`, so a file that is kept gets the warning again.
- `run --missing` and `status` don't take a file whose record says `values: null`. A record without `values` is from
  before ADR 35 and says nothing about them, so its file can stay.

Rejected:

- An error for a time step without a value. It can be right, such as for the thickness of sea ice in a month without ice.
- A list of variables that may have such steps, or a way to switch the warning off. Nobody has needed one yet.
- Looking before writing: the values would be computed twice.

Consequences: an output that is empty is computed in full before it fails. A level or a region without values is not
found, nor is a fill value the reader didn't recognise, and nor are missing values in the fields of the levels' formula
(ADR 56). `diagnose` reads no values, so it can't warn.
