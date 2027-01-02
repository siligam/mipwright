# 100. The content of the ocean's layers

Status: accepted, 2027-01-02.

Context: CMIP7 asks for the heat and the salt in the ocean in four layers (`phcint`, `chcint`, `scint`, `absscint`, `pfscint`, on the axis `oplayer4`).
The table names the layers by the pressure of the water: 0 to 30.3, 70.7, 202.5 and 10000 bar. These are the layers that observations use, between 300, 700 and
2000 m and the sea floor, "where meter ranges imply their hydrostatic pressure equivalents" ([the paper on CMIP7's ocean data](https://gmd.copernicus.org/articles/19/6043/2026/)).
The values of the axis, 15, 50, 136 and 1000, are inside the single layers, so the layers don't overlap. ADR 85 has the sum over the whole column and no others.

Decision: an operation and an axis kind.

- **`layer_integrals(x, thickness, edges="300 700 2000")`** is the sum of `x` times the thickness in each of these layers. The last one goes down to the sea floor.
  The edges are in metres and in the recipe, because a recipe doesn't see the axis of its output. The density or heat capacity is a factor, with `scale`.
- **The kind `sea_pressure`** writes the axis. The layers have to begin at the depths of the requested pressures, to half a percent, with 1030 kg m-3
  for sea water. Other edges, or data without such layers, are refused before any value is computed. The file has the table's pressures, exactly.
- **Depths are counted from the top of the water**, by adding up the thicknesses, and not by the levels' bounds. The paper asks for the depth from the free surface, and
  below ice for the depth of the liquid water. Below an ice shelf, the first 300 m begin where the water does.
- **A layer of the model that an edge cuts** counts in both by its parts, as in ADR 85. So the sums of the layers add up to `depth_integral`.
- **A layer without any water is missing**, not 0. A field that is missing where there is a thickness makes only the layers missing that it is in. A missing thickness makes the
  column missing, because nobody knows where the water below it is.
- **In the table of values after a run, the layers count equally.** Each value is a sum over its layer already, and by the bounds of the axis the lowest one would count almost alone.

Which of the five outputs a model gives follows from its equation of state. The paper lets a model publish only the variables that fit it. FESOM calculates with potential
temperature and practical salinity, so AWI-ESM3 gives `phcint` and `scint`. The others need conservative temperature, absolute salinity or preformed salinity. Another program could convert
them, but the model didn't calculate with them.

Rejected:

- `depth_mean` with two depths, times the thickness. The recipe would be four recipes, and an output has one.
- Cutting by pressure, from the model's density. CMIP means the depths, and another density would move the edges by a few metres.
- Letting the kind add up the layers. Kinds name and check an axis, and the science is in the recipe.

Consequences: `depth_mean` still counts from the bounds of the levels. With a sea surface that is half a metre higher, its 300 m are half a metre deeper than the 300 m here.
