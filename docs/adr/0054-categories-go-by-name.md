# 54. Categories go by name

Status: accepted, 2026-12-27

Context: some outputs have a list of names where others have numbers. The gross primary production `gppLut` has one field
for each of four land use types. The CMIP7 tables ask for 29 such outputs, with land use types, vegetation types or soil
pools. The canonical form had no dimension for them, and no axis kind took these axes.

Models have their own short names for the types, and their own order. LPJ-GUESS writes `psl crp pst urb`, and CMIP asks
for primary and secondary land, pastures, crops, urban. If the order of the model is kept, crops and pastures are
exchanged. Units, shape and attributes are all still right, and no check on the file would notice.

Decision: the canonical form has a dimension `category`, with a coordinate of the same name that holds CMIP's name for each
category, as text. The reader provides it. A new axis kind, `category`, does the rest:

- It compares names, never positions. The order of the data doesn't matter.
- If the table lists the names, the data must have exactly those. Missing and unknown ones are errors, and are listed
  together. An unknown one isn't left out silently, as an extra pressure level is: it is a part of the land.
- If the table lists none (`modelvegtype`, `soilpools`), the names and the order of the data are written.
- In the file, the names are in the character variable `sector`, and the dimension has no variable of its own. CMOR writes
  it like this, and the cell methods in the tables say `where sector`.
- The dimension comes after the time and before levels and cells. CF wants dimensions without a direction to the left of
  Z, Y and X, and CMOR has the same order. Finishing tells it by its text coordinate.

`crosscheck` compares the names too, so two files with another order are not compared value by value.

Rejected: numbers for the categories, with the names in an attribute. A reader could then give a wrong order without
anybody noticing, which is the mistake to prevent.

Rejected: one input variable for each category, put together in the recipe. The recipe would need an operation that
names the types, and each output four inputs.

Rejected: taking the axes of ocean basins and of lines across a strait as well. They are lists of names too, but the names
are places, in outputs without grid cells. A run refuses data without cells unless it is one number for a region
([ADR 52](0052-numbers-the-model-has-made.md)). That has to be solved first.

Consequences:

- Readers without categories don't change.
- What a value means where a category has no area, zero or missing, is not decided here. The file gets what the reader gives.
- The mean that a run prints for such an output counts each category the same, whatever its area.
