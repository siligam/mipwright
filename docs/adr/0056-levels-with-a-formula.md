# 56. Levels with a formula: the table names the terms, the grid and the stream give them

Status: proposed, 2026-12-27

Context: the atmosphere's model levels have no pressure or height of their own. A file gives a formula, such as
`p = ap + b*ps`, and its terms: numbers for each level (`ap`, `b`) and a field (`ps`). CMIP7 asks for such levels as
`alevel`, and has six coordinates to choose from. Models differ in all of it: IFS uses `ap + b*ps`, others
have `a*p0 + b*ps`, or a height, `a + b*orog`. The first model here is AWI-ESM3, and its choice must not become the
core's.

Three things were missing. Nothing in the canonical form could hold a term. The numbers for each level may not be in the
output at all: OpenIFS has them in a table of its own. And the field may be written at another frequency than the
variable: `ps` on OpenIFS's native grid is there every hour, the variables on model levels every month.

Decision:

- **One kind, `formula_levels`, reads the formula from the CMIP7 table.** Which terms an axis has, their names, units and
  descriptions come from `CMIP7_coordinate.json` and `CMIP7_formula_terms.json`. The kind has no list of terms. It takes
  every entry of `alevel` that has a formula: five of the six.
- **The canonical form has a place for terms:** `level_term_<name>`, with the name the formula uses, and
  `level_term_bounds_<name>` for the values at the edges of each level. A term that is the level itself (`a` in
  `a + b*orog`) is `level`. `level` has the level's nominal value in the table's units, and `level_kind: model`.
- **Numbers come from the grid,** through its provider, like the depths of an ocean mesh.
- **A field comes from a recipe on the stream:** `level_terms: {ps: time_mean(sp)}`. It is the surface pressure that belongs
  to these files. The recipe goes through the same stages as any other, by itself, at the output's frequency and with the
  output's time method. Then it must have the output's times and cells.
- The kind writes the levels in the table's `stored_direction` and turns everything on them together. It doesn't guess
  which end is the top. The provider and the reader say it.

Rejected: a kind for each formula. They would differ only in the names of the terms, which the table has.

Rejected: the field as one more input of the recipe. Then each recipe would name a pressure that isn't part of its science,
and inputs with other time steps can't be read together.

Rejected: a kind in the plugin. Two installed plugins that both take `alternate_hybrid_sigma` would refuse each other's
outputs, since exactly one kind may take an axis (ADR 7). Kinds for CMIP's own axes belong in the core.

Consequences:

- A model with another formula names its entry in `levels`, and gives other terms. The core doesn't change. A made-up model
  with `hybrid_height`, whose levels count upwards and whose field has no time, is in the tests to keep it that way. Only
  `alternate_hybrid_sigma` has been tried with a real model.
- The sixth entry, `modified_sleve_model_level`, has only level numbers and no formula. It needs a kind of its own.
- 93 more outputs of the data request can be described. Levels at the edges (`alevhalf`) and climatologies are not covered
  yet.
- The field is stored in one piece, without compression. CMIP7 wants the index of all chunks before the data, and
  netCDF can only do that for one variable. On 91 levels this makes a file about 1 % larger.
- The run record lists the fields' recipes (`level_terms`) and their files among the inputs.
- `Workbench` refuses outputs with such fields: its one dataset can't hold two time axes.
