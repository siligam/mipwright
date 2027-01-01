# 98. Values on the cells of another grid

Status: accepted, 2027-01-02.

Context: mipwright writes a field on the grid that the model wrote it on, and a grid needs a label that is registered with CMIP. OpenIFS's wave
model (ecWAM) has a grid of its own: a row of cells at each whole degree of latitude, fewer cells towards the poles, and only those at sea. No
label fits it. AWI publishes the waves on the regular grid of 1 x 1 degree (`g150`), whose rows are centred on the half degrees. So the values have to
get from one grid to the other, and how that is done changes the numbers.

Decision:

- **The recipe says it**, with an operation: `regrid_mean(swh)`. Nobody gets a field on other cells without seeing it in the recipe and in the
  run record.
- **The model description says where to.** A grid names the other one with `moves_to`. A grid with `moves_to` can be without a `label`. It can be read, and an output that
  stays on it is refused.
- **The grid provider says which cells go where**, because only it knows their shape: a list of pieces, each with a cell of the one grid, a row and
  a column of the other, and a weight (`Geometry.moves`). The operations know nothing about waves or degrees.
- **Three operations, for what a value can be.** `regrid_mean` is the mean of the cells that go to one. `regrid_maximum` is the highest of them, for a field that is a maximum
  already. `regrid_direction` is the direction of the mean unit vector, because the mean of 350 and 10 degrees is not 180.
- **A cell without a value doesn't count**, and the result is missing only if none has one. So at the coast and at the edge of the ice, the value is that of the cells at sea.
- **All of a recipe is on one grid.** If one input is moved, each has to be, and no cell is moved twice. The rule is that of the operations over time ([ADR 17](0017-time-mean-in-recipes.md)).
- **The other grid must be regular and known without a file.** Its provider gives the centres, and the number of cells is compared with the label before anything is read.
- **The file describes the grid it is on:** label, `nominal_resolution` and `grid`. The `description` of the grid has to say what was done. The run record has both grids.

For AWI-ESM3, a cell of `g150` lies half in one row of the wave model and half in the next. In each row it gets the cell that its middle longitude is in, and each of the two rows
counts half. This is how AWI does it, so the files can be compared.

`direction(sine, cosine)` comes with it. The wave model's monthly files have the means of the sine and the cosine of each direction, which is the right way to average one. The
operation makes the degrees from them, before the cells are moved.

How it is tested: pieces written down by hand, with the result worked out on paper; AWI-ESM3's list of pieces against the rule in plain loops; and every output with the
official checker.

Rejected:

- Asking for a label for the wave model's grid. It would be the better way for the data, as nothing would be changed. AWI has decided for `g150`, and files on two grids would
  be harder to use than either.
- The nearest cell. Each row of `g150` is exactly between two rows, so there are two nearest, and rounding would choose.
- Doing it without a word, as a stage, when a grid has `moves_to`. The recipe wouldn't show that the numbers aren't the model's own, and mipwright couldn't know that a
  direction needs another mean than a height.
- Any regridding, with a library such as ESMF. It needs weights for each pair of grids and a choice of method for each variable. Nothing that AWI-ESM3 writes needs it.

Consequences:

- A mean over two rows is smoother than the model's field, and a little less extreme.
- A derived input can't be moved, and neither can one grid be moved to several.
- The operations work for any pair of grids whose provider can say the pieces. Whether that is a good idea for a field, such as a flux whose sum has to stay the same, is for the author of the recipe to know.
- AWI-ESM3 gets 26 more outputs: 25 of the waves, and the area of the cells of `g150`.
