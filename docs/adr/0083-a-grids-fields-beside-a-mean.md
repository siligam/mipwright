# 83. A grid's fields may stand beside a mean over time

Status: accepted, 2026-12-30

Context: with a mean over time in a recipe, every input had to be inside it (ADR 17). Arithmetic on a monthly and a daily time
axis would line the two up, and lose data without a word. The rule was also applied to the fields of the grid, such as
the area of the cells, which have no time axis at all.

For the pressure at the edges between OpenIFS's levels, `edge_ap + edge_b * sp`, that was costly. The two coefficients had
to go inside the mean, so the pressure was worked out at 92 edges for every hour of the year before it was averaged.

Decision: a field of the grid may stand outside `time_mean` and the other operations over time:
``edge_ap + edge_b * time_mean(`sp@oifs_1h_edges`)``. The model description says which names are fields, so a recipe is still
accepted or refused before any file is read. A grid provider that gives a field with a time axis is refused.

The variables of the model still have to be inside, also those without a time axis. Whether a variable has one is only known
from its files.

Which place is right for a field is up to the recipe. For a factor or a sum both give the same result. In an operation that isn't
linear they don't, and the warning about that (ADR 30) works as before.

Consequences: recipes with a field inside the mean work as before. AWI-ESM3's `phalf` takes its mean first.
