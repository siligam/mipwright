# 91. A sum over a region takes the region from the output's name

Status: accepted, 2026-12-31

Context: CMIP7 wants the area, extent and volume of the sea ice, and the mass of the snow on it, as one number for each
hemisphere (`nh`, `sh`). FESOM writes some of these numbers itself, but only monthly (ADR 52). For the daily ones there are only the
fields. No operation added up a part of the cells, and ADR 21 and 52 left that open.

Decision: `region_sum(x, area)` gives the sum of `x` times `area` over the cells of the output's region, for each time step and level.

- The recipe doesn't name the region. It is in the output's name already, and a recipe that said it again could say another one. North and
  south have the same recipe.
- A cell belongs to a hemisphere by the latitude of its centre. One on the equator counts as south, as in FESOM, so each cell is counted
  once. `glb` is all cells, and `30S-90S` the same cells as the cut (ADR 21). `ata` and `grl` need a mask and are refused.
- A missing value counts as nothing. A cell in the region with a value but without an area makes the sum missing, as in `global_mean`
  (ADR 38). Only a value of 0 needs no area, because it adds nothing: FESOM has no surface area under an ice shelf, and no ice there.
  A sum is also missing for a time step without any value in the region. A region without a cell is an error.
- An output that is one number for `nh`, `sh` or `30S-90S` may use fields only inside `region_sum`, next to the model's own numbers for that
  region. Anything else is refused before a file is opened.
- A derived input (ADR 89) can't use it: it is the same for every output, so it has no region.

The extent is the area of all cells with at least 15 % of ice. For that there is a second operation, `at_least(x, limit=15, units="%")`:
1 where the field reaches the limit, 0 where it doesn't. The limit has units, because the same field is a fraction in one model and in percent in
another. A value equal to the limit counts, as CMIP says (`siconc >= 15`).

`at_least` isn't linear (ADR 30). From daily means it gives the extent of the day's mean ice, not the mean extent of the day's time steps. The
run warns about that, as for every operation that isn't linear.

Rejected: `hemisphere_sum(x, area, "nh")`, for the reason above. Rejected: one operation for the extent. The limit would be hidden in it, and
the area of all cells above some limit is useful for other fields too.

Which areas are right is up to the recipe. AWI-ESM3 takes those that FESOM itself uses, so that the daily sums fit its monthly ones. They are
not quite the published `areacello`, whose Earth has a slightly larger radius.

Consequences: `evaluate` gets the cells of the region from the stage that calls it, so recipes still know no regions. Means over a region are
a quotient of two sums. If `x` has missing values, the second sum has to leave out the same cells.
