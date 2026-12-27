# 59. A warning when an output for land has values everywhere

Status: accepted, 2026-12-27. Extends ADR 35.

Context: OpenIFS writes runoff, soil water and snow with 0 over the sea. CMIP7 wants them `where land`, so the sea has
to be missing. With the zeros left in, every check passes, the official checker's too, and a mean over all cells is about a
third of the one on land. The guide for plugin authors warns of it, but nothing did while working.

Decision: `run` looks for it while the values go into the file (ADR 35), and warns if

- the output's `cell_methods` name a part of the globe: land, sea, sea ice or an ice sheet;
- the cells cover the whole globe, by their area; and
- not a single value is missing.

The run record has it in `values`, as `unmasked`, so a file that is kept gets the warning again. It fails nothing.

Rejected:

- An error. The values may be right in a setup nobody has thought of, such as a planet without land. And they are only
  known once the file is written.
- Leaving out the condition on the area. An ocean model's mesh has no cells on land, so each of its outputs would get
  the warning.
- Counting zeros. It would also find a mask that is only partly there, but has to know how many are too many.
- Doing it in `diagnose`, which reads no values.

Consequences: a mask that is wrong, or missing in some cells only, is not found. Nor is a grid for land alone with zeros in
it. mipwright still can't apply a mask itself: the reader has to.
