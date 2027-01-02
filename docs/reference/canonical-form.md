# Canonical form

What a reader must return: an `xarray.Dataset` that uses these dimensions and no others, with the
coordinates and attributes below. `canonical.require(ds, "the mymodel reader")` checks it and lists every problem.
Explained in [The canonical form](../concepts/canonical-form.md).

## Dimensions

| Dimension | For |
|---|---|
| `time` | time steps |
| `lat`, `lon` | a regular grid |
| `cell` | an unstructured grid |
| `level` | vertical levels |
| `category` | a list of names, such as land use types |
| `bound` | the two ends of an interval |
| `vertex` | the corners of a cell |
| `path_piece`, `path_latitude`, `path_basin` | [paths](#paths) across the latitudes |
| `move_piece`, `move_lat`, `move_lon` | [moves](#moves) to another grid |

A dataset is on `lat` and `lon`, or on `cell`, never both. Only the result of a recipe can have `lat` alone, such as a
transport across each latitude.

## Coordinates and bounds

| Name | On | Needed | What it is |
|---|---|---|---|
| `time` | `time` | with a time axis | Dates, with the calendar kept in the encoding. The middle of the interval for a mean, the instant for a snapshot. |
| `time_bounds` | `time`, `bound` | unless the data is instantaneous | The start and end of each step. Instantaneous data must not have it. |
| `lat`, `lon` | themselves, or `cell` | with a horizontal grid | Cell centres in degrees. |
| `lat_vertices`, `lon_vertices` | `cell`, `vertex` | for a mesh | Cell corners in degrees. |
| `level` | `level` | with levels | The levels, with the attributes below. |
| `level_bounds` | `level`, `bound` | for depth and model levels | The top and bottom of each layer. |
| `category` | `category` | with categories | The name of each category, as text. |

The canonical check itself accepts data without bounds or corners. Where the output needs them,
the axis kind that finishes it refuses instead of guessing.

The names in `category` are CMIP's, such as `pastures` for the axis `landuse`, not the model's short ones. A stream's
[`categories`](model-description.md#streams) say which is which. Their order doesn't
matter: an output gets the order of its table. Where the table lists no names (`modelvegtype`, `soilpools`), the output
has the names and the order that the reader gives.

`level` has three attributes, and a fourth for values between the layers:

| Attribute | Value |
|---|---|
| `units` | like `Pa` or `m` |
| `positive` | `up` or `down` |
| `level_kind` | `pressure`, `depth`, `height`, `model`, or `sigma2`: classes of potential density referenced to 2000 dbar, less 1000 kg m-3. `water_column` is only for the result of [`layer_integrals`](recipes.md#layer_integralsx-thickness-edges) |
| `level_at` | `edges` if the values are at the edges of the layers, not in them. There is one more than there are layers, and no `level_bounds`. Left out otherwise. |

### Levels with a formula

The atmosphere's model levels have a formula for their pressure or height, such as `p = ap + b*ps`. The terms go with the
data, under the names in the formula:

| Name | On | What it is |
|---|---|---|
| `level_term_<name>` | `level`, or the field's own dimensions, or none | A term, with `units`: `level_term_ap`, `level_term_b`, `level_term_ps`. |
| `level_term_bounds_<name>` | `level`, `bound` | Its values at the edges of each level, in the same units. For terms with a value for each level. |

`level` itself is the level's nominal value, in the units of the CMIP7 coordinate: for `ap + b*ps` it is `ap/p0 + b`, with
`p0` = 100000 Pa. If a term is the level itself, like `a` in `z = a + b*orog`, it isn't given again. The reader
gives the numbers. A field such as `ps` it leaves out: mipwright adds it, from the stream's
[`level_terms`](model-description.md#streams). It has a value for each time step where CMIP's table says so, like `ps`, and
none where it doesn't, like `orog`.

Values at the edges between these levels, such as a flux from one level to the next, have `level_at: edges`. Then `level` and
the terms have one value for each edge, and there are no bounds of either.

## Paths

For the transports across latitudes ([`across_latitudes`](recipes.md#across_latitudeseastward-northward)) and the overturning
([`overturning`](recipes.md#overturningeastward-northward-thickness)). A reader never gives them. They come from the grid provider's [`Geometry.paths`](python.md#gridprovider), because only it knows
the shape of the cells.

| Name | On | What it is |
|---|---|---|
| `path_latitude` | itself | The latitudes in degrees, increasing. |
| `path_basin` | itself | CMIP's names of the basins, as text. |
| `path_cell` | `path_piece` | The cell that the flow is taken from, counted from 0. |
| `path_row` | `path_piece` | Which latitude the piece is part of, counted from 0. |
| `path_eastward`, `path_northward` | `path_piece` | How many metres count for the eastward and for the northward flow, in geographic directions. A positive product goes north. |
| `path_in` | `path_piece`, `path_basin` | Whether the piece belongs to the basin. |
| `path_closed` | `path_latitude`, `path_basin` | Whether the basin's path runs from coast to coast. Where it doesn't, the result is missing. |

A provider can also say where the basins are open to each other north of their paths, as at the Bering Strait, and where each cell is.
[`through_openings`](recipes.md#through_openingseastward-northward-thickness) and
[`overturning_by_density`](recipes.md#overturning_by_densityinflow-openings) need that. The basins and latitudes are those above, and `path_latitude` and `path_basin` have to come along: if the openings
and the cells are on two grids, both need the same latitudes, and mipwright compares them.

| Name | On | What it is |
|---|---|---|
| `opening_cell` | `opening_piece` | The cell that the flow is taken from, counted from 0. |
| `opening_row` | `opening_piece` | The northernmost latitude that the opening is north of, counted from 0. An opening is on the side of its basin's cell. |
| `opening_basin` | `opening_piece` | The basin that the opening leads into, counted from 0. An opening between two basins is there twice. |
| `opening_eastward`, `opening_northward` | `opening_piece` | How many metres count for the eastward and for the northward flow. A positive product goes into the basin. |
| `cell_row` | `cell` | The northernmost latitude that the cell is north of, counted from 0. -1 if there is none. |
| `cell_in` | `cell`, `path_basin` | Whether the cell is in the basin. |

## Moves

For an operation that puts the values on another grid, such as [`regrid_mean`](recipes.md#regrid_meanx). A
reader never gives them. They come from [`Geometry.moves`](python.md#gridprovider) of the grid that the values are on.

| Name | On | What it is |
|---|---|---|
| `move_cell` | `move_piece` | The cell that the value is taken from, counted from 0. |
| `move_row`, `move_column` | `move_piece` | The latitude and the longitude of the cell that it goes to, counted from 0. |
| `move_weight` | `move_piece` | How much it counts there, above 0. Only the ratio between the pieces of one cell matters. |
| `move_lat`, `move_lon` | themselves | The centres of the other grid's cells in degrees. mipwright adds them, from that grid's provider. |

A cell of the other grid that no piece goes to is missing.

## Data variables

Each has the name the recipe uses, in the model's units. Its attributes:

| Attribute | Needed | Value |
|---|---|---|
| `units` | always | CF units, from `mipwright.units.resolve` |
| `units_source`, `units_note` | when the units aren't the file's | `declared`, `refined` or `corrected`, and why |
| `accumulated` | for summed fields | the period, like `1h`, from the model description |
| `time_method` | when the file says it | `mean`, `point`, `maximum`, `minimum` or `sum` |

Values that aren't valid are missing.

After reading, the run adds `missing_means` and `missing_note` where the model description says
what a missing value stands for, `missing_at_floor` where it has set the value at the sea floor to missing, `at_end_of_step` where it has put a value over a step at its end, and `mask` where it has set the cells outside a
[mask](model-description.md#masks) to missing. `outside` and `outside_note` are there if they got a value instead. A reader doesn't set those.

## What isn't checked here

The check reads names, attributes, types and coordinates, never the data's values. It refuses a
global grid in radians. Whether latitudes and longitudes are in range, time has no gaps and the data
is still lazy is for the
[conformance kit](python.md#the-conformance-kit).
