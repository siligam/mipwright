# 49. A grid has as many cells as its label says

Status: accepted, 2026-12-26

Context: the label of a grid is typed into the model description by hand. mipwright checked that CMIP7 has
registered it, but not that it is the label of this grid. With `g235` where `g271` belongs, every file would have
passed the checks and named the wrong grid. The vocabulary has the number of cells of nearly every registered
grid.

Decision: the read stage counts the cells of the data and compares them with the registered number. Another number
is refused, with both numbers and the command that finds the right label.

- The cells are counted before a region is cut out. An output for `30S-90S` keeps the label of its model's grid
  (ADR 21), so its file has fewer cells than the label says.
- A label registered without a number passes. In vocabulary 2.5.11 these are 4 of 198.
- A label that isn't registered is refused by the identity stage, as before.

Rejected: a warning. The number of cells is exact, so another number means another grid.

Rejected for now: comparing the grid's type and region as well. The registry has them, but its types are finer than
mipwright's two layouts, and a type would have to be worked out from the coordinates.

Consequences:

- Two grids with the same number of cells are not told apart.
- A model that leaves cells out of its files, such as an ocean without its land points, needs a label registered
  with the number of cells in the files.
- Tests with a small grid under a real label have to turn the check off.
