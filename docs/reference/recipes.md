# Recipes

A YAML file, usually `recipes.yaml`: branded name on the left, one expression on the right.
A name can be there only once.

```yaml title="recipes.yaml"
atmos.tas.tavg-h2m-hxy-u.mon.glb: "`2t`"
atmos.rsut.tavg-u-hxy-u.mon.glb: deaccumulate(tisr - tsr)
ocnBgchem.intpp.tavg-u-hxy-sea.mon.glb: NPPn + NPPd
ocnBgchem.dfe.tavg-ols-hxy-sea.mon.glb: surface_layer(DFe)
seaIce.siconc.tavg-u-hxy-u.mon.glb: time_mean(a_ice)
```

A recipe that starts with a backtick needs quotes, because YAML doesn't allow one there.
Explained in [Writing recipes](../using/recipes.md).

## The branded name

Five parts, joined by dots: `realm.variable.branding.frequency.region`.

| Part | Example | What it decides |
|---|---|---|
| realm and variable | `ocnBgchem.intpbn` | the entry in the CMIP7 tables: units, attributes |
| branding | `tavg-u-hxy-sea` | time method, levels, horizontal axes, where values are valid |
| frequency | `mon` | the output's time steps, and which stream an input is read from |
| region | `glb` | the whole grid, or the band to cut: `30S-90S` |

`30S-90S` is the only band so far ([ADR 0021](../adr/0021-regions.md)). An output that is one number (`hm` in the
branding) can also be for `nh`, `sh`, `ata` or `grl`, if the model wrote that number itself
([`one_number_for`](model-description.md#variables)). Outputs can be `1hr`,
`3hr`, `6hr`, `day`, `mon`, `yr`, `dec` (ten years) or `fx` (fixed).

### One output on several grids

Some outputs exist once for each grid, such as the area of the cells. Then the name of the grid in the
[model description](model-description.md#grids) follows the branded name, after an `@`:

```yaml title="recipes.yaml"
ocean.areacello.ti-u-hxy-u.fx.glb: cell_area
ocean.areacello.ti-u-hxy-u.fx.glb@triangles: triangle_area
```

The name after `@` doesn't choose the grid, because the inputs do. It says which one it is, and mipwright refuses the
recipe if the inputs are on another. One of the recipes can stay without it. Two recipes for grids with the same
`label` are refused, as they would write the same file.

Everything that takes an output's name takes the whole of it: `select`, `--only`, `status`. The `@` isn't in the
written files or their names, where the grid label tells them apart
([ADR 0063](../adr/0063-one-output-on-several-grids.md)).

## The language

| Piece | Written | Rule |
|---|---|---|
| variable | `NPPn` | a key of `variables` in the [model description](model-description.md) |
| variable from one stream | `` `NPPn@fesom_day` `` | always in backticks; needed only for a variable in several streams |
| grid field | `cell_area` | one of the grid's `fields`, usable alone or with variables on that grid |
| derived input | `strait_flow` | a key of [`derived`](model-description.md#derived) in the model description |
| name that isn't a plain word | `` `2t` `` | in backticks |
| number | `12.01`, `1e-3` | has no units |
| arithmetic | `+` `-` `*` `/`, `-x`, `( )` | nothing else: no `**`, no comparisons |
| operation | `scale(x, factor=12.011)` | expressions by position; keyword values are numbers or text |

All inputs of one recipe must be on one grid. Something from another grid can go in as a
[derived input](model-description.md#derived), if it has no cells any more. The result must be a field: a bare number is
refused.

For example, `NPPn * cell_area` weights each value of `NPPn` by its cell's area.
A recipe using only grid fields, such as `level_area * level_thickness`, does not read a model
stream. The frequency `fx` is required for a result without a time dimension, not for using grid
fields. See [ADR 0011](../adr/0011-grid-fields-for-fixed-fields.md).

### Units

| Expression | Units of the result |
|---|---|
| `a + b`, `a - b` | those of `a`; `b` is converted to them. Units that don't convert are refused. |
| `a * b`, `a / b` | the product, the quotient |
| `x * 1000` | those of `x`: a plain number changes values, not units |
| an operation | see below |

At the end, the result is converted to the units CMIP asks for, or the recipe is refused.

### Which stream an input is read from

Grid fields come from their grid, not a stream. For a model variable:

1. The one it names: `` `NPPn@fesom_day` ``.
2. Its only stream.
3. The one at the output's frequency.

If none of these gives exactly one stream, the recipe is refused.

## Operations

These come with mipwright. A plugin can register more, and
`mipwright plugins` lists all of them.

### `deaccumulate(x, period=None)`

Turns a field summed over each model step into a rate.

| Part | Meaning |
|---|---|
| `x` | a field with an accumulation period (`accumulated` on its stream) |
| `period` | optional: `"1h"`, `"30min"`, `"3600s"` or `"1d"`, in place of the stream's |
| units of the result | those of `x`, per second |
| refuses | a field that has no period, when the recipe gives none |

Fields can only be added or subtracted if they are summed over the same period.

### `scale(x, factor=1.0, units="1")`

Multiplies by a number that has units.

| Part | Meaning |
|---|---|
| `x` | any field |
| `factor` | the number |
| `units` | its units, like `"g mol-1"` |
| units of the result | those of `x`, times `units` |
| refuses | a factor that isn't a number, units that aren't CF |

### `time_mean(x)`

The mean over each period of the output's frequency, weighted by the length of the steps. A value
missing in one step makes its whole period missing.

| Part | Meaning |
|---|---|
| `x` | a field with time bounds, at a finer frequency |
| to | `3hr`, `6hr`, `day`, `mon`, `yr` or `dec`, from the branded name |
| units of the result | those of `x` |
| refuses | instantaneous data; an output that isn't a mean; a gap or a partial period; a step that reaches into the next period; accumulated data that isn't deaccumulated first |

Every variable of the model must be inside `time_mean`, and never inside two. The [fields of the grid](model-description.md#grids),
such as the area of the cells, have no time axis and may stand outside.

Inputs with different time steps go into a `time_mean` of their own each: `time_mean(pr) - time_mean(prsn)`, with precipitation every
hour and snowfall every 3 hours. Inside one `time_mean` all inputs have the same steps
([ADR 0097](../adr/0097-inputs-with-different-time-steps.md)). The same holds for the other operations over time.
Each of them needs an input from a file. One with nothing but a [derived input](model-description.md#derived) isn't possible here yet:
write out the recipe of the derived input.

For the monthly mean of daily maxima or minima (`tmaxavg`, `tminavg`), `x` holds daily maxima or minima.
Steps of any other length are refused.

### `weighted_time_mean(x, weight)`

The mean over each period, where each step counts by its length times `weight`: a day with much ice counts more than one
with little. It is for outputs that CMIP7 wants as `area: time: mean where sea_ice`, and the like.

| Part | Meaning |
|---|---|
| `x` | a field with time bounds, at a finer frequency |
| `weight` | a field at the same time steps, 0 or more, such as the fraction of ice; it has no dimension that `x` doesn't have. Its units don't matter |
| to | as for `time_mean` |
| units of the result | those of `x` |
| weight 0 | the step doesn't count, whether `x` has a value there or not |
| missing | a period where the weight is 0 at every step; where `x` is missing at a step that counts; where a weight is missing or below 0 |
| refuses | a period with a single step, where a weight changes nothing; and what `time_mean` refuses |

If the model's files have no value for the weight where there is none of it, say so in the model description with
[`missing_means: 0`](model-description.md). If `x` has a
[mask that changes](../plugin/model.md#a-mask-that-changes-in-time), the weight needs the same one, with 0 outside. Explained in
[ADR 0074](../adr/0074-a-weighted-time-mean.md) and [ADR 0076](../adr/0076-a-masked-field-with-its-weight.md).

### `time_max(x)`

The highest value in each period of the output's frequency.

| Part | Meaning |
|---|---|
| `x` | a field of maxima with time bounds, at a finer frequency; or of means, where each is a single [time step](model-description.md#streams) of the model, and hourly means for `pr` |
| to | as for `time_mean` |
| units of the result | those of `x` |
| refuses | other means, and snapshots; an output that isn't a maximum; and what `time_mean` refuses about gaps, periods and accumulated data |

### `time_min(x)`

The lowest value in each period. Everything is as for `time_max`, with minima in place of maxima.

### `take_snapshots(x)`

The snapshots at the output's frequency, from more frequent ones ([ADR 0094](../adr/0094-snapshots-from-more-frequent-ones.md)).

| Part | Meaning |
|---|---|
| `x` | a field of snapshots, more frequent than the output |
| to | `1hr`, `3hr` or `6hr`: at midnight and every so many hours after it, by the times in the file |
| units of the result | those of `x` |
| refuses | means, maxima and minima; an output that isn't snapshots; a snapshot of the output that is missing between two others; times that aren't on the hour |

Values and times stay as they are. Every input has to be inside it, as for `time_mean`. It can be inside or outside an operation that is
[not linear](#operations-that-are-not-linear).

### `time_change(x)`

Each time step less the one before it. For daily means it is the change over 24 hours, averaged over
the day, and not the change from midnight to midnight.

| Part | Meaning |
|---|---|
| `x` | a field of means with time bounds, at the output's frequency |
| units of the result | those of `x` |
| first step | less the last one before the run, from the file of the year before. Without that file it is missing, and `run` warns |
| refuses | instantaneous data; a gap between two steps; accumulated data that isn't deaccumulated first; a temperature in `degC`; a recipe that has `time_mean`, `weighted_time_mean`, `time_max` or `time_min` as well |

Explained in [ADR 0072](../adr/0072-the-change-since-the-step-before.md).

### `surface_layer(x)`

The uppermost layer of data on depth levels, as it is.

| Part | Meaning |
|---|---|
| `x` | a field whose levels are depths |
| units of the result | those of `x` |
| refuses | a field without levels, or on levels that aren't depths |

### `deepest_layer(x)`

The deepest layer with water of an ocean field, as it is, for each cell.

| Part | Meaning |
|---|---|
| `x` | a field in the ocean's layers |
| units of the result | those of `x` |
| refuses | a field without levels, at the edges of the layers, or on levels that aren't depths |

Missing where the column has no value at all. Explained in [ADR 0085](../adr/0085-over-the-depth-of-the-ocean.md).

### `layer_mean(x)`

Values at the edges of the ocean's layers, brought into the layers: the mean of a layer's upper and
lower edge.

| Part | Meaning |
|---|---|
| `x` | a field at the edges of layers in depth; the reader [marks it](canonical-form.md#coordinates-and-bounds) with `level_at: edges` |
| levels of the result | one fewer than the edges: the mid-points, with the edges as bounds |
| units of the result | those of `x` |
| refuses | a field without levels, or in the layers already, or on levels that aren't depths |

A layer is missing where one of its edges is.

### `at_depth(x, depth)`

The value at one depth, such as the sinking flux at 100 m.

| Part | Meaning |
|---|---|
| `x` | a field whose levels are depths, in the layers or at their edges |
| `depth` | the depth in metres, always written |
| units of the result | those of `x` |
| refuses | a field without levels, or on levels that aren't depths; a depth above the first level or below the last; a depth that isn't the output's, if the output is at a depth in metres |

A level at that depth is taken as it is. Otherwise the value is linear in depth between the level above and the one
below, and missing where one of the two is. For values in the layers, the depth of a level is its mid-point.
Explained in [ADR 0078](../adr/0078-a-value-at-a-depth.md).

### `depth_mean(x, thickness, depth=None)`

One value for each column: the mean over its layers, each counted by its thickness.

| Part | Meaning |
|---|---|
| `x` | a field in the ocean's layers |
| `thickness` | the thickness of each layer |
| `depth` | optional: how far down from the surface, in metres. A layer that it cuts counts by its part above |
| units of the result | those of `x` |
| refuses | a field without levels, at the edges of the layers, or on levels that aren't depths; layers without bounds; with a `depth`: layers that don't begin at the surface, and a depth below the deepest one; a thickness that isn't a length |

Where the sea is shallower than the depth, the mean is over the water there is. It is missing where only one of the two inputs has a
value in a layer that counts. For an output down to a depth, such as `d300m`, a recipe with another `depth` or without one is refused.
Explained in [ADR 0085](../adr/0085-over-the-depth-of-the-ocean.md).

### `depth_integral(x, thickness)`

One value for each column: the sum over its layers of `x` times the thickness.

| Part | Meaning |
|---|---|
| `x`, `thickness` | as in `depth_mean` |
| units of the result | the product of the two |
| refuses | a field without levels, at the edges of the layers, or on levels that aren't depths; a thickness that isn't a length |

Missing where a layer has a value in only one of the two. Explained in [ADR 0085](../adr/0085-over-the-depth-of-the-ocean.md).

### `layer_integrals(x, thickness, edges)`

A value for each of a few thick layers: the sum over the model's layers in it of `x` times the thickness.

| Part | Meaning |
|---|---|
| `x`, `thickness` | as in `depth_mean` |
| `edges` | the depths in metres between the thick layers, from the top down, as text: `"300 700 2000"` gives four. The last one goes down to the sea floor |
| units of the result | the product of the two |
| refuses | what `depth_integral` refuses; edges that aren't depths, or not in order; edges that aren't those of the output's axis |

```yaml
ocean.phcint.tavg-op4-hxy-sea.mon.glb: scale(layer_integrals(temp, hnode, edges="300 700 2000"), factor=4.2e6, units="J m-3 degC-1")
```

Depths are counted from the top of the water, by the thicknesses. A layer of the model that an edge cuts counts in both by its parts, so the results add
up to `depth_integral`. A thick layer without water is missing, and so is one where `x` is missing in the water. A missing thickness makes the whole column missing.
CMIP7 names these layers by the pressure in bar that goes with the depth (`oplayer4`).
Explained in [ADR 0100](../adr/0100-the-content-of-the-oceans-layers.md).

### `weighted_depth_mean(x, weight, thickness, depth)`

One value for the upper ocean: the mean from the surface down to a depth. Each layer counts by `weight` times its thickness.

| Part | Meaning |
|---|---|
| `x` | a field in the ocean's layers |
| `weight` | how much each layer counts, such as the carbon of the diatoms; below 0 counts as 0 |
| `thickness` | the thickness of each layer |
| `depth` | the depth in metres, always written; an edge between two layers |
| units of the result | those of `x` |
| refuses | a field without levels, at the edges of the layers, or on levels that aren't depths; layers without bounds, or that don't begin at the surface; a depth inside a layer; a thickness that isn't a length |
| warns | when the inputs are averages: [not linear](#operations-that-are-not-linear) |

Where the sea is shallower than the depth, the mean is over the water there is. It is missing where no layer has a weight
above 0, and where one of the three inputs is missing in a layer that another one has a value in.
Explained in [ADR 0080](../adr/0080-a-weighted-mean-over-depth.md).

### `at_pressure(x, pressure)`

The value at one pressure, such as the temperature at 700 hPa.

| Part | Meaning |
|---|---|
| `x` | a field on pressure levels |
| `pressure` | the pressure in Pa, always written |
| units of the result | those of `x` |
| refuses | a field without levels, or on levels that aren't pressures; a pressure the field has no level at; a pressure that isn't the output's |

The level is taken as it is. Nothing is interpolated, unlike in `at_depth`. For an output with `air` in its name, leave out what is below
the ground first: `at_pressure(above_surface(t, sp), pressure=70000)`. Explained in [ADR 0092](../adr/0092-one-pressure-level.md).

### `above_surface(x, surface_pressure)`

Pressure-level data where there is air. A value is missing where its level's pressure is higher
than the surface pressure, because that is below the ground.

| Part | Meaning |
|---|---|
| `x` | a field on pressure levels |
| `surface_pressure` | the surface pressure at the same cells and times, in any unit of pressure |
| units of the result | those of `x` |
| refuses | a field without levels, or on levels that aren't pressures; a second input that isn't a pressure, or has other dimensions than `x` without its levels |

A level exactly at the surface is kept. Where the surface pressure is missing, the result is too.

### `global_mean(x, area)`

The mean over all cells, weighted by their area. `x - global_mean(x, area)` has a global mean of zero.

| Part | Meaning |
|---|---|
| `x` | a field on a regular grid or a list of cells |
| `area` | the cells' areas, in any unit of area: usually a [grid field](model-description.md) |
| gives | one value for each time step, and for each level if `x` has levels |
| units of the result | those of `x` |
| refuses | a second input that isn't an area, or has other dimensions than `x`; a field without horizontal dimensions |

Missing values are left out, together with their area. A cell with a value but no area makes the
whole mean missing.

An output that is the mean itself has `hm` in its branded name, as in `ocean.thetao.tavg-u-hm-sea.mon.glb`. Its file
has the grid label `g010`, CMIP7's label for a single cell around the globe, and not the one of the model's grid
([ADR 0050](../adr/0050-the-label-of-one-number.md)). If the model has written that number itself, the recipe is just its
name, as in `ocean.volo.tavg-u-hm-sea.mon.glb: volo`.

### `zonal_mean(x)`

The mean around each circle of latitude ([ADR 0093](../adr/0093-means-around-a-latitude.md)).

| Part | Meaning |
|---|---|
| `x` | a field on a regular grid, whose longitudes go once around the globe in equal steps |
| gives | one value for each latitude and time step, and for each level if `x` has levels |
| units of the result | those of `x` |
| refuses | a list of cells; a region; longitudes with unequal steps, or with the first column there twice |

Missing values are left out, such as those below the ground, and a row without any value is missing. The file keeps the grid label of the grid
that the mean is made from.

### `region_sum(x, area)`

The sum over the cells of the output's region, each times its area.

| Part | Meaning |
|---|---|
| `x` | a field on a regular grid or a list of cells |
| `area` | the cells' areas, in any unit of area: usually a [grid field](model-description.md) |
| gives | one value for each time step, and for each level if `x` has levels |
| units of the result | those of `x`, times those of `area` |
| refuses | a second input that isn't an area, or has other dimensions than `x`; a field without horizontal dimensions; a region without a cell; `ata` and `grl`, whose cells aren't known from their latitude; a [derived input](model-description.md#derived) that uses it |

The region is the last part of the output's name: `glb`, `nh`, `sh` or `30S-90S`. The recipe doesn't repeat it. A cell belongs to a
hemisphere by the latitude of its centre, and one on the equator to the south.

A cell with a missing value counts as nothing. If the model writes ice only where there is some, that is right. A cell in the region with a
value but without an area makes the sum missing, unless the value is 0. Explained in [ADR 0091](../adr/0091-sums-over-a-region.md).

### `at_least(x, limit, units="1")`

1 where a field reaches a limit, 0 where it doesn't, missing where the field is.

| Part | Meaning |
|---|---|
| `x` | any field |
| `limit` | the limit, given by its name: `limit=15`. A value equal to it counts as reached |
| `units` | the limit's units, like `"%"`; they are converted to those of `x` |
| units of the result | `1` |
| refuses | a recipe without `limit`; units that don't fit those of `x` |
| warns | when the input is an average: [not linear](#operations-that-are-not-linear) |

### `across_latitudes(eastward, northward)`

How much a flow carries northward across each latitude, in each ocean basin: the transport of heat or salt.

| Part | Meaning |
|---|---|
| `eastward`, `northward` | the two parts of the flow at the same cells and times, summed over the depth (`depth_integral`). They are in geographic directions, not those of a rotated grid |
| gives | one value for each time step, basin and latitude |
| units of the result | those of the flow, times `m` |
| refuses | a grid whose provider makes no [paths](canonical-form.md#paths); a flow without cells, or with levels ([`overturning`](#overturningeastward-northward-thickness) takes those); two parts that differ in units or shape, or are [summed over different periods](model-description.md#streams) |

The sum is along the sides of the model's own cells, so that the water that crosses adds up. A basin has a value only where
its path runs from coast to coast: in the Southern Ocean the basins are open to each other, and the value is missing. A cell
on the path without a value makes it missing too.

```yaml
ocean.hfbasin.tavg-u-hyb-sea.mon.glb: scale(across_latitudes(depth_integral(utemp, triangle_thickness), depth_integral(vtemp, triangle_thickness)), factor=4.2e6, units="J m-3 degC-1")
```

The temperature is in degrees Celsius, as CMIP says for `hfbasin`. `J m-3 degC-1` is the heat capacity of a volume of
seawater, and with `K-1` the units would not become `W`.

mipwright can't see a rotated grid. If the parts of the flow are in its directions, the result looks like a transport and is
wrong. Check it once: across every latitude, the water itself has to add up to nearly 0.

The file has the grid label `g262`, "basin by latitude", and not the one of the model's grid. Explained in
[ADR 0086](../adr/0086-transports-across-latitudes.md).

### `overturning(eastward, northward, thickness)`

The meridional overturning: minus what flows northward across each latitude between the sea floor and each level, in each ocean
basin. Water that goes north near the surface and comes back south below it gives a positive value.

| Part | Meaning |
|---|---|
| `eastward`, `northward` | the two parts of the velocity in the ocean's layers, at the same cells and times, in geographic directions |
| `thickness` | the thickness of each layer |
| gives | one value for each time step, level, basin and latitude, at the middle of the layer |
| units of the result | those of the velocity, times `m` and those of the thickness: `m3 s-1` |
| refuses | a grid whose provider makes no [paths](canonical-form.md#paths); a flow without levels, at the edges of the layers, or on levels that aren't depths; two parts that differ in units, shape or accumulation period; a thickness that isn't a length |

```yaml
ocean.msftm.tavg-ol-hyb-sea.mon.glb: scale(overturning(u_sea + bolus_u, v_sea + bolus_v, triangle_thickness), factor=1030, units="kg m-3")
```

`msftm` is all of the flow, with the part that stands for the eddies. Some models, like FESOM, write that part on its own, and
the recipe adds it. `msftmmpa` is that part alone.

A cell that ends above a level adds nothing there. Missing are the depths where the path has no water, and the basins whose
path has an open end. A cell with water but no value makes its layer and all above it missing.

The uppermost value isn't 0: it is nearly minus the net flow across the latitude, and water flows through the Bering Strait. The
grid label is `g262`, as for `across_latitudes`. Explained in [ADR 0087](../adr/0087-the-overturning.md).

### `overturning_by_density(inflow, openings)`

The meridional overturning in classes of density in place of depths: minus what flows northward across each latitude in the water of
each class and all denser ones, in each ocean basin.

| Part | Meaning |
|---|---|
| `inflow` | how much water flows into each cell in each class. The model has to sort the water while it runs; monthly means can't be sorted afterwards |
| `openings` | what comes into each basin through its openings to others, from [`through_openings`](#through_openingseastward-northward-thickness) |
| gives | one value for each time step, class, basin and latitude |
| units of the result | those of the inflow. The openings have to have the same |
| refuses | an inflow without cells, or on levels that aren't classes of density (`level_kind: sigma2`); an inflow and openings that are summed over different periods; openings at other latitudes than those of the inflow's grid; a grid whose provider doesn't say [where its cells are](canonical-form.md#paths) |

```yaml
ocean.msftm.tavg-rho-hyb-sea.mon.glb: scale(overturning_by_density(std_dens_DIV + std_dens_DIVbolus, strait_flow), factor=1030, units="kg m-3")
```

What flows into all cells north of a latitude came across it, or through another opening of the basin. `strait_flow` is a
[derived input](model-description.md#derived), because the velocity is on another grid.

A class counts at its own value, as if all of its water were denser than that. This fits a model that puts water between two values into the class
of the lower one. If yours puts it into the nearest, the result is off by about half a class. Check which it is.

The lightest class has minus the net flow across the latitude. A density that no water reaches has 0, and is not missing. The grid label
is `g262`. [With small numbers](../concepts/overturning.md), step by step; explained in [ADR 0090](../adr/0090-the-overturning-by-density.md).

### `through_openings(eastward, northward, thickness)`

What flows into each ocean basin through its openings to the others north of each latitude, in classes of density. It is made for a
[derived input](model-description.md#derived) that `overturning_by_density` takes.

| Part | Meaning |
|---|---|
| `eastward`, `northward` | the two parts of the flow, summed over the depth, in geographic directions |
| `thickness` | how thick the water of each class is, in the same cells |
| gives | one value for each time step, class, basin and latitude, without cells. It counts for every latitude south of the opening |
| units of the result | those of the flow, times `m` |
| refuses | a flow with levels (`depth_integral` sums them up); two parts that differ in units, shape or accumulation period; a thickness that isn't a length, or not in classes of density; a grid whose provider gives no [paths and openings](canonical-form.md#paths) |

```yaml
derived:
  column_u: {recipe: "depth_integral(u_sea, triangle_thickness)"}
  column_v: {recipe: "depth_integral(v_sea, triangle_thickness)"}
  strait_flow: {recipe: "through_openings(column_u, column_v, std_dens_H)"}
```

Each class gets the part of the flow that its share of the thickness is, as if the whole column moved at one speed. The sum of all classes is
exact, and the split is good where the water is shallow. It isn't linear, so a run on monthly means warns about it.

### `regrid_mean(x)`

The values on the cells of another grid: the one that the input's grid names with [`moves_to`](model-description.md#grids).
Each cell gets the mean of the cells that go to it, by their weights.

| Part | Meaning |
|---|---|
| `x` | a field on a list of cells |
| gives | a field with `lat` and `lon`. The output has the label, the `nominal_resolution` and the `description` of the other grid |
| units of the result | those of `x` |
| refuses | a grid without `moves_to`, or whose provider doesn't say [which cells go where](canonical-form.md#moves); a recipe where another input stays on its own grid; one inside another |

A cell without a value doesn't count, so at the coast and at the edge of the ice the result is that of the others. It is missing
only where none has a value.

```yaml
ocean.swh.tavg-u-hxy-sea.mon.glb: regrid_mean(swh)
```

The sum over all cells doesn't stay exactly the same, so don't use it where that matters. Explained in
[ADR 0098](../adr/0098-values-on-the-cells-of-another-grid.md).

### `regrid_maximum(x)`

Like [`regrid_mean`](#regrid_meanx), with the highest value of the cells that go to one, whatever their weights. It is for a field that is a maximum over time
already: the highest of two such maxima is the maximum of both. Of averages it would be the highest average, and nothing warns about that.

```yaml
ocean.swhmax.tmax-u-hxy-sea.mon.glb: regrid_maximum(swh_max)
```

### `regrid_direction(x)`

Like [`regrid_mean`](#regrid_meanx), for a direction in degrees: that of the mean of the unit vectors. The mean of 350 and 10 is 0, not 180. The result
is from 0 to below 360, and missing where the vectors cancel out. Other units are refused.

```yaml
ocean.wdir.tpt-u-hxy-sea.3hr.glb: regrid_direction(mwd)
```

### `direction(sine, cosine)`

A direction in degrees, from the means of its sine and its cosine.

| Part | Meaning |
|---|---|
| `sine`, `cosine` | the two means, at the same cells and times |
| units of the result | `degree`, from 0 to below 360 |
| refuses | inputs whose units aren't `1`; two that differ in shape |

It is missing where both are 0. A direction can't be averaged itself, so a model that writes monthly means of one writes these two. They are means of
unit vectors: how high the waves were doesn't count in them.

```yaml
ocean.wdir.tavg-u-hxy-sea.mon.glb: regrid_direction(direction(mwd_sin, mwd_cos))
```

### `wind_speed(u, v)`

The speed of the wind from its two components.

| Part | Meaning |
|---|---|
| `u`, `v` | the components, at the same cells and times |
| units of the result | those of `u` |
| refuses | an input that isn't a speed |
| warns | when the inputs are averages: [not linear](#operations-that-are-not-linear) |

### `relative_humidity(temperature, dewpoint)`

Relative humidity: over water where the temperature is 0 °C or more, over ice below.

| Part | Meaning |
|---|---|
| `temperature` | the air temperature |
| `dewpoint` | the dew point at the same cells and times, over water at every temperature |
| units of the result | `1`, a fraction; finishing makes it percent |
| refuses | an input that isn't a temperature |
| warns | when the inputs are averages: [not linear](#operations-that-are-not-linear) |

Not cut at 100 %: below 0 °C it can be more. The two inputs have the same units, so swapping them
is not noticed.

### `specific_humidity(dewpoint, pressure)`

The mass of water vapour in a mass of moist air.

| Part | Meaning |
|---|---|
| `dewpoint` | the dew point, over water at every temperature |
| `pressure` | the pressure at the same cells and times |
| units of the result | `1`, a fraction |
| refuses | a first input that isn't a temperature, a second that isn't a pressure |
| warns | when the inputs are averages: [not linear](#operations-that-are-not-linear) |

The formulas are in [ADR 0026](../adr/0026-wind-speed-and-humidity.md).

## Operations that are not linear

`wind_speed`, `relative_humidity`, `specific_humidity`, `weighted_depth_mean`, `through_openings` and `at_least`, and those of a plugin that say so. The
average comes last: `time_mean(wind_speed(u, v))`. The time stage warns, and the output is still
written, when one of them has

- a `time_mean`, `time_max` or `time_min` inside one of its arguments, at any depth
- an input whose values are a mean, maximum, minimum or sum over more than an hour, by its time bounds

Explained in [Average last](../using/recipes.md#average-last).
