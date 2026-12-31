# 95. Surface fields in the same stream as model levels

Status: accepted, 2026-12-31. Extends ADR 56.

Context: a stream of files on model levels says how to make the fields in the formula of its levels, `level_terms: {ps: ...}`.
Until now this counted for every output from the stream. So an output without levels was refused, because its levels
"have no such field", and so was a surface pressure from the same stream, because it was taken to be on levels itself. OpenIFS writes
the surface pressure into files of its own, and nobody noticed. Other models may write it beside the variables on levels.
Their plugins would have to describe the same files twice.

Decision:

- **The output decides.** If CMIP asks for it on levels whose formula has a field, the stream has to give exactly these fields, as
  before. Any other output leaves `level_terms` alone: they are not read, and not in its run record.
- **A field of the formula may come from the same stream.** It is refused if the model description gives it a `level_kind`, and
  otherwise if its data turns out to have levels.

Rejected: a list on the stream of the variables that are on levels. The table already says which outputs are.

Rejected: leaving it as it was, with a second stream over the same files. It works, but the message didn't say so, and a stream is a set of
files (ADR 20).

Consequences: a variable on levels in the recipe of an output without them is still refused, when the output is finished. It was noticed
earlier before, but only for streams with `level_terms`.
