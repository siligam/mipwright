# 85. At the sea floor, and over the depth of the ocean

Status: accepted, 2026-12-30.

Context: CMIP7 asks for ocean fields that are one value for each column: the temperature and salinity next to the sea floor (`tob`,
`sob`), the mean temperature of the upper 300, 700 and 2000 m and of the whole column (`thetao`, `thetaot`), and the sum of temperature
and salinity over the column, times the density (`opottempmint`, `somint`). ADR 80 has a mean over the upper ocean, but with a weight,
and only down to an edge between two layers. 300 m is inside a layer of FESOM's mesh, and so are 700 and 2000 m.

Decision: three new operations.

- **`deepest_layer(x)`** is the value in the deepest layer that has one. It is found for each cell from the data, so the model
  description doesn't need the number of layers.
- **`depth_mean(x, thickness)`** is the mean over the column, each layer counted by its thickness. With `depth=300` it is the mean
  above 300 m.
- **`depth_integral(x, thickness)`** is the sum of `x` times the thickness. The density is a factor in the recipe, with `scale`, as for
  `masscello`.

What they have in common:

- **A layer that the depth cuts counts by its part above.** The field is one value for the layer, so this adds no information and guesses
  nothing. If a layer is thicker or thinner than its bounds say (a free surface), the same share of it counts.
- **A column that ends earlier** has the mean or sum of the water it has. So has one that begins below an ice shelf.
- **A layer where only one of the two is missing** makes the column missing. It isn't left out silently. Where both are missing, or the
  thickness is 0, there is no water.
- **The depth has to fit the output.** For an output down to 300 m, a recipe with another depth, or with none, is refused before
  data is read.
- **A depth below the deepest layer is refused**, as in `at_depth`.

They give no warning on monthly means (ADR 30). The mean of a product isn't the product of the means, so with a thickness that changes
within a month the result is slightly off. It is the same with `x * thickness` in a recipe, which ADR 30 leaves out for the same reason:
a recipe can't say whether both change.

Rejected:

- Letting `weighted_depth_mean` cut layers and take no weight. It would be one operation with two meanings, and a forgotten weight
  would go unnoticed.
- The layer whose edge is nearest to 300 m. The file would say 300 m, and the mean would be down to 280 m.
- `at_depth` with the depth of the sea floor. It interpolates between layers, and CMIP asks for the value in the last one.

Consequences: eight outputs of AWI-ESM3 become possible with these. ADR 80's operation stays as it is.
