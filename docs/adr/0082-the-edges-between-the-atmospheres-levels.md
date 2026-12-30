# 82. The edges between the atmosphere's levels

Status: accepted, 2026-12-30

Context: CMIP7 asks for 40 outputs at the edges between the atmosphere's model levels (`alevhalf`), such as the mass flux of
convection, radiation going up and down, and the pressure there. Such a flux passes from one level to the next, so its place is
the edge. No axis kind took this axis.

The table has a coordinate at the edges for each one in the levels, with the same formula, terms and direction. The
only difference is that it asks for no bounds: an edge has no extent.

Decision:

- The kind `formula_levels` (ADR 56) takes `alevhalf` as well as `alevel`. A grid names its coordinate for the edges in the
  same place: `levels: {alevhalf: alternate_hybrid_sigma_half}`.
- The canonical form says that data is at the edges as it does in the ocean, with `level_at: edges` (ADR 62). `level` and the terms
  then have one value for each edge, and neither has bounds.
- Data in the levels is refused for an output at the edges, and data at the edges for an output in the levels. The kind
  never brings one to the other. That would be a choice about the science, and belongs in a recipe.

- The table describes the terms at the edges in entries of their own (`ap_half`, written as `ap`), but its coordinates at the
  edges name the ones in the levels. mipwright takes the entry that is on the edges, if there is one. The official checker
  expects its description too.

Rejected: a kind of its own for the edges. Everything but the bounds would be there twice.

Rejected: telling the edges by the number of levels. The kind sees one output and doesn't know how many levels the model
has. The reader does.

Consequences:

- mipwright can describe 29 more outputs. The other 11 also lack another axis: ten are at single sites, and one is a
  climatology.
- Some models leave out the edge at the top or at the ground. mipwright can't see that, and writes the edges it gets. The reader has
  to give each value the right edge.
- `modified_sleve_half_level` has no formula, like its partner in the levels. Neither is covered.
- AWI-ESM3's output has nothing at the edges. The tests use made-up data, with one file that the official checker reads.
