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

A dataset is on `lat` and `lon`, or on `cell`, never both.

## Coordinates and bounds

| Name | On | Needed | What it is |
|---|---|---|---|
| `time` | `time` | with a time axis | Dates, with the calendar kept in the encoding. The middle of the interval for a mean, the instant for a snapshot. |
| `time_bounds` | `time`, `bound` | unless the data is instantaneous | The start and end of each step. Instantaneous data must not have it. |
| `lat`, `lon` | themselves, or `cell` | with a horizontal grid | Cell centres in degrees. |
| `lat_vertices`, `lon_vertices` | `cell`, `vertex` | for a mesh | Cell corners in degrees. |
| `level` | `level` | with levels | The levels, with the attributes below. |
| `level_bounds` | `level`, `bound` | for depth levels | The top and bottom of each layer. |
| `category` | `category` | with categories | The name of each category, as text. |

The canonical check itself accepts data without bounds or corners. Where the output needs them,
the axis kind that finishes it refuses instead of guessing.

The names in `category` are CMIP's, such as `pastures` for the axis `landuse`, not the model's short ones. A stream's
[`categories`](model-description.md#streams) say which is which. Their order doesn't
matter: an output gets the order of its table. Where the table lists no names (`modelvegtype`, `soilpools`), the output
has the names and the order that the reader gives.

`level` has three attributes:

| Attribute | Value |
|---|---|
| `units` | like `Pa` or `m` |
| `positive` | `up` or `down` |
| `level_kind` | `pressure`, `depth`, `height` or `model` |

## Data variables

Each has the name the recipe uses, in the model's units. Its attributes:

| Attribute | Needed | Value |
|---|---|---|
| `units` | always | CF units, from `mipwright.units.resolve` |
| `units_source`, `units_note` | when the units aren't the file's | `declared`, `refined` or `corrected`, and why |
| `accumulated` | for summed fields | the period, like `1h`, from the model description |
| `time_method` | when the file says it | `mean`, `point`, `maximum`, `minimum` or `sum` |
| `mask` | for masked fields | the mask's name, like `sea`, from the model description |

A mask is a variable of its own, `mask_sea` for `sea`: true or false, on dimensions the
data has too. No stage applies masks yet, and a run refuses a variable that has one: leave values
that aren't valid missing.

After reading, the run adds `missing_means` and `missing_note` where the model description says
what a missing value stands for. A reader doesn't set those.

## What isn't checked here

The check reads names, attributes, types and coordinates, never the data's values. It refuses a
global grid in radians. Whether latitudes and longitudes are in range, time has no gaps and the data
is still lazy is for the
[conformance kit](python.md#the-conformance-kit).
