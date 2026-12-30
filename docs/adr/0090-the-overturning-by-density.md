# 90. The overturning in classes of density

Status: accepted, 2026-12-30.

Context: CMIP7 asks for the overturning (`msftm`, `msftmmpa`) on depth and also on density: the axis `rho`, the potential density
referenced to 2000 dbar. ADR 87 made the one on depth and left this one open. It can't be made from monthly means: the water has to be
sorted by its density in every time step. FESOM does that while it runs. It writes, for 89 classes of density, how much water flows into
each cell of its nodes.

Summed over all cells north of a latitude, that is what crossed the latitude. This holds for the whole ocean. The Atlantic with the Arctic
has a second opening, the Bering Strait, and so have the Indian and Pacific Ocean. What flows there is missing from the sum. FESOM has no
density classes for a flow through a line, only the velocity in layers and the thickness of each class, both on its triangles.

Decision:

- **A grid can say more than its paths** (ADR 86). `Geometry.paths` can also give the openings of each basin to the others, as pieces like those
  of a path, turned towards the basin, and the place of each cell: the northernmost latitude that it is north of, and its basins. The
  provider gives what it can. An operation refuses a grid that doesn't give what it needs.
- **`through_openings(eastward, northward, thickness)`** is what flows into each basin through its openings north of each latitude, for
  each class. The flow is summed over the depth, and each class gets the part that its share of the thickness is. The total is exact. The
  split is not: it takes the whole column to move at one speed, and monthly means for both. The Bering Strait is shallow, so
  that is a small error. The operation isn't linear, and a run warns about it (ADR 30). The files' `comment` says it too.
- **It is a derived input** (ADR 89), because it comes from the triangles and has no cells any more.
- **`overturning_by_density(inflow, openings)`** sums the inflow over the cells of a basin north of each latitude, takes away what came
  through the openings, and sums that from the densest class. The minus is that of ADR 87.
- **A class counts at its own value, with all denser ones.** So the lightest class is minus the net flow across the latitude. See below.
- **A basin that is open at the latitude itself has no value there,** as in ADR 86. At every other latitude and density there is one: 0 where
  no water is so dense.
- **The kind `density`** writes the axis. The levels of the data have to be sigma-2 (`level_kind: sigma2`), and 1000 kg m-3 is added. Classes with
  another reference pressure are refused. As for depth, the bounds have to come with the data.
- **For AWI-ESM3,** `msftm` has the eddies in it, `msftmmpa` is their part alone. That part adds up to 0 over the depth, so in the strait it is 0 in every class.

Which part of a class is denser than its value? FESOM puts a layer between two values into the class of the lower one, and so all of it
counts. It also puts a layer that crosses one value into that class, and then some of it is lighter. A layer across several values is shared out by the
middles between them. The files don't say how much of each there was. To find out, we sorted one flow twice, exactly and by
FESOM's rule, from the same monthly fields. All of the class is far better in light water, where the classes are wide and the layers are
thin. Only the part above the value, by the width of the class, is a little better for the dense water
of the Atlantic. For the whole ocean all of it is better.

How it is tested, with made-up data: numbers worked out by hand; and a random flow on a mesh with two basins and a strait, where the
cells and the openings have to give what the paths of ADR 86 give.

Rejected:

- The part of a class that is denser than its value, by the bounds of the class. It was the first plan. See above.
- Three quarters of each class. It was the best fit in our test, but it is a number from one year of one model.
- The flow through the strait taken as 0. The whole light end of the basins would be wrong by it.
- Only the whole ocean, without the basins. The Atlantic is what most people want from this output.
- Monthly temperature and salinity to sort the water in the strait. That needs the model's equation of state in a recipe, and it is a monthly
  mean too.
- The oceans in each basin as numbers in the core. Which cell is in which basin is for the grid to say, as for the paths.

Not decided here:

- The same on the latitudes of a model's own grid (`msfty`), which FESOM doesn't have.
