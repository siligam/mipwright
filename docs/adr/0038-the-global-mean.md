# 38. The global mean is an operation, and the recipe names the cell areas

Status: accepted, 2026-12-23

Context: CMIP7 wants `zos` with a global area mean of zero. That is written only in the data request's
description of the variable, so no check can find that it is missing. A model that writes its sea
surface height with another mean needs it taken out, and so far each plugin had to bring its own operation.

Decision: `global_mean(x, area)` gives the area-weighted mean over all cells, for each time step and
level. Recipes already subtract, so `zos` is `ssh - global_mean(ssh, cell_area)`.

- The areas are an input of the recipe, usually a field of the grid (ADR 11). They are the model's own, the
  ones it conserves water with, and they show in the run record like every input.
- The mean is taken over the cells that have a value. A cell with a value but without an area makes the
  mean missing: leaving it out would give a wrong mean that looks right.
- Every time step loses its own mean. What the global mean does over time is another output, `zostoga`.
- An output for `30S-90S` loses the mean of the whole ocean as well, as the data request says. That
  follows from the order: recipes come before the cut (ADR 21).

Rejected: an operation that subtracts, `remove_global_mean(x, area)`. It does the same for `zos` and
nothing else, and the subtraction is easier to see in the recipe. Areas worked out from the cell corners:
the recipe would be shorter, but an operation sees no corners, and the result would differ a little from
the model's own areas. Doing it in finishing for `zos`: it would hide a change to the values (ADR 4).

Consequences: a model whose grid has no area field needs one, from its grid provider or as a variable.
The mean shown after a run is weighted by the areas from the file's cell corners (ADR 35), so it
can be a tiny number and not exactly zero. The operation counts as linear (ADR 30): that is exact as long as
the same cells have values in every step.
