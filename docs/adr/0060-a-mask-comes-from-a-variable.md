# 60. A mask comes from a variable of the model

Status: accepted, 2026-12-27

Context: some models write 0 over the sea for quantities that only exist on land. CMIP7 wants them missing there. The
model description can say `mask: land` for a variable, but nothing applies it: a run refuses the variable, and the reader
has to do it. No page says how a reader finds out where land is. ADR 59 only warns when the zeros are left in.

A 0 can't be taken for missing: runoff in a desert is 0 too. So something has to say where land is. A model usually
writes that itself, as a land fraction or a soil type.

Decision:

- The grid says what its masks are made from: a variable of the model and a limit. The variable says which mask it needs.

  ```yaml
  grids:
    oifs_native:
      masks:
        land: {variable: slt, above: 0}  # soil type; 0 is the sea
  streams:
    oifs_mon_static:
      grid: oifs_native
      files: oifs/atmos_mon_land_static_{variable}_{year}-{year}.nc
      frequency: mon
  variables:
    slt: {streams: [oifs_mon_static]}
    mrro: {streams: [oifs_mon_land], mask: land}
  ```

- `above` or `below`, exactly one, and the limit itself is outside. For a land fraction it is `{variable: lsm, above: 0.5}`.
- The run applies the mask, for every reader alike. The mask's variable has a stream and files like any other, and may have
  another reader than the output. Its values are read here, before the output is written. The read stage sets the values outside to missing, after `missing_means` (ADR 16) and
  before the recipe.
- A cell is inside or outside as a whole. The value of a cell that is inside isn't changed.
- A mask doesn't change in time. If the variable has time steps, all that are read must give the same mask.
- Refused: a mask that the grid doesn't have (when the description is loaded), one on other cells than the data, and one
  that has all cells or none inside. A cell where the mask's variable is missing is outside.
- The run record has the mask's rule and how many cells are inside. Its files are among the inputs, so an output is out of
  date when they change.
- Readers have nothing to do. `mask` and `mask_<name>` leave the canonical form and the conformance kit. No plugin can depend
  on them, because every run refused them.

Rejected:

- Applying it in the reader. Every reader would need the same code, and the run record wouldn't show it.
- A field from the grid's provider. It works, but needs code, a second entry for the same cells, and one more path in
  each run file. Outputs that need no mask would have to name the file as well.
- An operation in the recipe, `where_land(mrro)`. That the sea holds 0 is a fact about the model's file, not science, and
  each recipe would have to repeat it.
- Taking it from the output's `cell_methods` alone. `where land` says that a mask is needed, not whether the file has it already.
- Multiplying by the land fraction. That would change the values, and what they are an average over differs between models.

Consequences:

- A mask from a variable that changes in time, such as sea ice, isn't possible yet.
- `Workbench` refuses an output with a mask at first, as it does for levels with such fields.
- The warning of ADR 59 stays: it finds a variable whose description lacks the mask.
