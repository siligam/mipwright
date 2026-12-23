# 31. The nominal resolution belongs to the grid

Status: accepted, 2026-12-23

Context: `nominal_resolution` was one value in the run file's `identity`, for every output of the run.
But it describes a grid. Someone who added a second model, with a 100 km atmosphere and a 25 km ocean,
needed two run files, and nothing said so: with one, half the files would have had the wrong
resolution, and every check would have passed.

Decision: each grid in the model description says its `nominal_resolution`. It is required, like the
label, and checked against the vocabulary before anything is computed. `identity` no longer takes it; a
run file that has it is refused, with a message that says where it goes.

The command line can read the vocabulary itself (new layer entry: `cli` may import `spec`), for
`mipwright grids`, which lists the registered labels and finds one by its number of cells.

Rejected: keeping the run file's value for grids that don't say theirs. Then a description that forgets
it would go on writing wrong files without a message. Computing it from the corners: the class is
settled once per grid, and a mean close to a class limit needs a person to look at it.

Consequences: every model description needs one more line per grid, and every run file loses one.
