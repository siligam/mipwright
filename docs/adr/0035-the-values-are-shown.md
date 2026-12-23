# 35. The values are shown to a person

Status: accepted, 2026-12-23

Context: a flux with the wrong sign, or a field a thousand times too large in a unit that says nothing, passes
every check. The checks read no values, and shouldn't: what is plausible depends on the variable and the model.
Someone who knows the model sees it at once, if there is a number to look at.

Decision: `run` ends with a table of each output's mean, minimum and maximum, with its units and, for a flux,
which direction is positive. The same numbers go into the run record, as `values`. They fail nothing.

The values are looked at chunk by chunk as they go into the file, so nothing is read or computed twice. `write`
takes a function for that (`watch`) and knows nothing else about it.

The mean is weighted by the size of the cells, from the bounds in the output: area for a grid with bounds or
corners, thickness for levels with bounds. No model has to provide anything. Time steps count the same, months
too, and so do levels without bounds. Where there is no area, the table says so.

Rejected: ranges per variable that fail or warn, because someone has to choose and maintain hundreds of them.
Reading the written file again: it costs time for long runs. The grid's own `cell_area`: not every provider has
one, and it has to be cut to the region as the output was.

Consequences: a cell that is partly land counts with its whole area, so the mean is for looking at, not for
budgets. `--missing` doesn't compare `values`, and shows a kept file's from its record.
