# 63. One output on several grids

Status: accepted, 2026-12-28

Context: a file names the variable with the area of its cells, and that has to be on the same grid. So a model with
several grids has several outputs `areacello`, one for each. A recipe's key is the branded name, which is the same for
all of them, and a YAML file can have it only once. File names, folders and run records don't have this problem: the
grid label is in them.

Decision: the name of the grid can follow the branded name, after an `@`, as the name of the stream follows an input's:
`ocean.areacello.ti-u-hxy-u.fx.glb@triangles`.

- It is the grid's name in the model description. The grid still follows from the recipe's inputs. The name only says
  which one it is, and if the inputs are on another, the output is refused.
- Without `@`, everything is as before.
- The whole name is the output's name in `select`, `--only`, the run history, `status` and `diagnose`. The MIP profile
  never sees the `@`: `mip.parse` takes it away. It is not in the files.
- Two recipes for the same output on grids with the same label are both refused, since they would write one file. The
  same holds for an output that is one number, which has the same label on every grid (ADR 50).
- The run record has the branded name and, in an entry of its own, the grid. `compare` shows the grid only for outputs
  that are on several.

Rejected:

- The grid label after the `@`. The model description, its streams and `input.grids` all use the grid's name, and two
  grids of a model can have one label.
- A list of grids under one branded name. Each grid needs its own recipe, so the file would be nested for a few outputs.
- A key in the run file. Which grids a model has an output on is a fact about the model, not about a run.

Consequences: `explain` shows the recipes for all grids of an output. Nothing says yet which area an output's file names
and whether anybody writes it.
