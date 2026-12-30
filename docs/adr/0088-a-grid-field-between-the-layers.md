# 88. A grid's field between the layers

Status: accepted, 2026-12-30.

Context: CMIP7 asks for `wmo`, the mass that moves upward through each cell of the ocean, in kg s-1. It is the vertical velocity times the
area it goes through. A model has both at the edges between its layers, and the area can shrink from one edge to the next: near the sea
floor, part of a FESOM cell is ground. ADR 62 brings values at the edges into the layers, but a grid's field could only be in the layers,
and said that an output that needs both waits for a model that needs it. `wmo` is that output.

Decision:

- **A grid provider can give a field at the edges.** It is on the dimension `level_edge`, with the depths of the edges as its coordinate. The
  geometry already has a `level` for the layers, and one dataset can't have two.
- **It goes with data at the edges only.** There it gets the data's `level`, after the depths are compared, and a recipe uses it like
  any other field. With data in the layers, or without levels, it is refused.
- **The product is made at the edges, and then brought into the layers**: `layer_mean((w + bolus_w) * edge_area)`. What flows through the edges
  is what the model knows. In a layer the flow through the sides adds up evenly with depth, so the mean of the two edges is the
  flow through the middle. At the sea floor the area is 0, and so is the flow.
- **The eddies are added in the recipe.** CMIP says "resolved plus parameterized".

Rejected:

- `layer_mean(w) * level_area`, the velocity in the layer times the area of its upper edge. It needs nothing new, but the area belongs to
  one edge only. In the deepest layer the result is too large if the area shrinks, and water would seem to appear there.
- The area of the cell at the surface for all depths. It counts ground as water.
- A second dataset for the edges in the geometry. Every provider and every check would have to know about it, for one field.

Consequences: `wmo` for AWI-ESM3. A provider with fields in the layers changes nothing.
