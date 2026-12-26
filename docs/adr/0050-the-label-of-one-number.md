# 50. An output that is one number has the label of a single cell

Status: accepted, 2026-12-26

Context: some outputs are one number for a whole region, such as the mean temperature of the ocean. They have `hm` in
their branded name. mipwright gave them the label of the model's grid, though the file has no grid any more. CMIP7
has registered a grid of one cell for each region: `g010` for the globe, `g011` and `g012` for the hemispheres, `g015` for
30S-90S, `g016` for Greenland and `g017` for Antarctica. The official checker allows the label of the model's grid but
recommends these.

Decision: an output with `hm` in its name gets the label for its region. It isn't written in the model description
or the recipe, because the name says it already.

- The labels are listed in `write.py`, as in the checker's own table. The vocabulary alone doesn't decide it: it has two
  grids with one cell for the globe, `g010` and `g190`. A test compares the list with the vocabulary.
- `nominal_resolution` and `grid` still describe the model's grid. Both the model's resolution and `None` are allowed here.
  The model's says how fine the data was that the number is made from, which someone searching for data may want to know.

Consequences:

- Only outputs for the globe can be made so far. The other regions are refused for such outputs (ADR 21), and their
  labels are there for when they aren't.
- The number of cells (ADR 49) is still compared for the model's grid, before the mean is taken.
- Zonal means, sites and lines need labels of their own as well. mipwright can't make those outputs yet.
