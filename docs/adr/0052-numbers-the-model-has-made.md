# 52. Numbers the model has already made for a region

Status: accepted, 2026-12-26

Context: some models write the mean or the sum over a region themselves. FESOM writes the mean temperature and salinity
of the ocean, its volume, and the area, extent and volume of the sea ice in each hemisphere: one number for each month,
in a file without cells. mipwright refuses such a file, because the data has to have the layout of its grid. The
hemispheres are refused a second time, for the region in the output's name (ADR 21).

Nothing in the files says which region a number is for, apart from the variable's name and `long_name`. If the ice area of
the south is taken for the north, the units, the time axis and the name of the output are all still right, and no check
would notice.

Decision: the model description says it, for each variable: `one_number_for: glb`, or `nh`, `sh` or another region of CMIP7.

- It belongs to the variable, not to the grid or the stream. FESOM's numbers come in files named like all the others,
  and north and south are two variables of the same stream.
- The variable stays on its model's grid, which gives the output its `nominal_resolution` and `grid` (ADR 50). The label is
  that of the region's single cell.
- Such a variable must have no horizontal dimension in the data. Every other variable must have the layout of its grid,
  as before. The cells (ADR 49) are counted if any input has them.
- The region has to be the one in the output's name. The recipe stage compares them, before a file is opened.
- A number may be used together with a field, `x - number` for example. The region is compared then too.
- An output with `hm` in its name can now be for any region, if all its inputs are numbers for that region. Made from a
  field it can still only be for the globe, since `global_mean` knows no other region.

Rejected: a grid of one cell in the model description, with a layout of its own. It needs a grid for each region, each
repeating the resolution and description of the real one, and a second stream for the same files.

Rejected: accepting any data without cells. A reader that loses the cells by mistake would no longer be noticed, and
neither would north and south exchanged.

Rejected: calling the key `region`. In CMIP7 a region is only an area, and `hm` or a grid of one cell says that there is one
number for it. `region: nh` could be read as a field that covers only the north.

Rejected: working out the region from the variable's name. That is a rule of one model.

Consequences:

- A reader has to let a variable without cells through. The conformance kit checks that it has none.
- mipwright doesn't check the number itself: how the model weighted it, and whether it counted the water under ice
  shelves, is for someone who knows the model.
- The model description now knows CMIP7's regions, so `model` may import `region`, and `stages` as well.
- Sums over a hemisphere made from a field (ADR 21) are still missing. They need an operation of their own.
