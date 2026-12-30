# 89. An input made by a recipe of its own

Status: proposed, 2026-12-30.

Context: all inputs of a recipe have to be on one grid, because cells of different grids can't be added or multiplied. Some
outputs need one small thing from another grid. The overturning of the ocean on classes of density is an example. FESOM writes how
much water of each class flows into a cell, on the nodes of its mesh. Summed over all cells north of a latitude, that is the flow
across the latitude. But a basin has a second opening, the Bering Strait, and the flow there has to come from the velocity, which
FESOM has on the triangles. What is needed from there has no cells any more: one number for each class, basin and time step.

There is also a step in between that no recipe can write: the flow through the strait needs the velocity on the layers and the
thickness of the classes, and one dataset has one set of levels.

Decision: the model description can have inputs that are made by a recipe.

```yaml
derived:
  strait_flow: {recipe: "..."}
```

- **A recipe uses it by its name,** like a variable. The names of variables, grid fields and derived inputs are all different.
- **It has no cells, or those of the recipe's grid.** Cells of another grid are refused, as before. So the rule about one grid stays for
  everything that has cells, and nothing is ever interpolated without a word.
- **It keeps its time steps, and they are those of the other inputs.** Stamps, bounds and number are compared. Time means and extremes
  belong into the output's recipe, where the check against `cell_methods` sees them. For now it can't be in a recipe with `time_change`.
- **Its levels, if both have some, are the same:** number, values, units and direction.
- **It goes through the same stages** as an output's own inputs: streams, files, masks, units, length of the time steps. What these
  find is told for the output: an assumed scale, an average before an operation that is not linear. The time method is that of what it
  is made from, which has to be one.
- **One can be made from another,** but not from itself.
- **An output needs at least one input of its own.** Its grid is that of the file.
- **The run record** has its recipe (`derived_inputs`), and what it is made from is among the `inputs`. A changed recipe makes the file
  out of date. `diagnose`, `explain` and `definition_review` show it, and `check_model` reports one that no recipe uses.

This works like the fields in the formula of the levels (ADR 56) and the variables of a mask (ADR 60). Both already come from other
files, through the same stages.

Rejected:

- Inputs on several grids in one recipe. Each operation would have to say which grid its arguments are on, and a mistake in it would give
  numbers.
- An operation that opens files itself. Nobody would see what it reads: not the record, not `diagnose`, not the check of the time steps.
- A reader that gives the result as if it were in the files. The science would move from the recipe to a place where nobody looks for it.
- The recipe for it in `recipes.yaml`. Every name there is an output, and a run file can bring its own recipes. What a derived input is
  belongs to the model, as `level_terms` does.

Consequences:

- `Workbench` can't read an output with a derived input yet, as with masks.
- Nothing in the package for AWI-ESM3 uses it yet. The overturning on classes of density will.
