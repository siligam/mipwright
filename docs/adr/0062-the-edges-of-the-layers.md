# 62. The edges of the ocean's layers

Status: accepted, 2026-12-28

Context: some models have the vertical velocity, and other fields, at the edges between their
layers. CMIP7 asks for `wo` on `olevel`, the levels of the temperature, with the cell volume as its
measure. The canonical form had one meaning for a depth level, the middle of a layer, so a reader
couldn't pass such a field on.

Decision: the canonical `level` can say `level_at: edges`. Then it has one value more than there are
layers, and no `level_bounds`. The recipe brings the field into the layers with `layer_mean(x)`: the
mean of a layer's two edges, missing if either is missing. The new levels are the mid-points, and
their bounds are the edges. Everything that expects layers refuses edges and says why: the `depth`
kind, `surface_layer`, and arithmetic with a field in the layers, where xarray would keep only the
depths both have and give an empty result.

Why this isn't the interpolation that mipwright refuses: in a model with layers, the horizontal flow
is the same through all of a layer. What flows in or out at the sides then adds up evenly with depth, so
the vertical velocity is linear between the two edges, and its mean over the layer is the mean of the two.
That holds for the vertical velocity where the layers stay in place. For another field, such as the
stability of the water, the mean of two edges is an approximation. The recipe shows that it was
taken, and whoever writes it decides whether that is right.

Rejected: doing this in the reader or in the `depth` kind, which hides a choice outside the recipe
(ADR 0004). Writing the edges as if they were levels: they don't fit the cell volume, and need bounds
that the model doesn't have.

Consequences: a grid's field in the layers, such as `level_area`, can't be in one recipe with data
at the edges, because a dataset has one `level`. An output that needs both waits for a model that needs it.
The edges of the atmosphere's levels (`alevhalf`) are another matter: there CMIP7 asks for the edges
themselves.
