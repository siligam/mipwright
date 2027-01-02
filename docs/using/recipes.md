# Writing recipes

A recipe says how one CMIP7 output is made from the model's variables. It is one line in
`recipes.yaml`: the output's branded name, then an expression.

```yaml title="recipes.yaml"
atmos.tas.tavg-h2m-hxy-u.mon.glb: "`2t`"
atmos.rsut.tavg-u-hxy-u.mon.glb: deaccumulate(tisr - tsr)
ocnBgchem.phyc.tavg-ol-hxy-sea.mon.glb: PhyC + DiaC
ocnBgchem.fgco2.tavg-u-hxy-sea.mon.glb: scale(CO2f, factor=12.011, units="g mol-1")
ocnBgchem.dfe.tavg-ols-hxy-sea.mon.glb: surface_layer(DFe)
seaIce.siconc.tavg-u-hxy-u.mon.glb: time_mean(a_ice)
```

That is all a recipe holds: the science. It never says the output's name, units, bounds,
attributes or file name. Those come from the CMIP7 tables, through the branded name. A region is
the same: `ocnBgchem.intpbn.tavg-u-hxy-sea.mon.30S-90S` is cut to south of 30°S because its name
ends in `30S-90S`, while its recipe, `NNAn + NNAd`, is the same as it would be for the globe.

An output can exist on several of the model's grids, as the area of the cells does. Then the name of the grid
follows its branded name: `ocean.areacello.ti-u-hxy-u.fx.glb@triangles`
([Recipes](../reference/recipes.md#one-output-on-several-grids)).

This page is about the language. If you have an output and wonder what its recipe could be, start with
[From an output to its recipe](new-recipe.md).

## The language

A recipe is a small expression, and only these pieces are allowed:

| piece | example |
|---|---|
| a model variable, by its name in the model description | `DIC` |
| a name that doesn't start with a letter, in backticks | `` `2t` `` |
| a variable from a given stream | `` `NPPn@fesom_day` `` |
| numbers, `+ - * /`, a leading minus, brackets | `-(a + b) / 2` |
| an operation, with variables or expressions, and keywords that are numbers or text | `scale(CO2f, factor=12.011, units="g mol-1")` |

Anything else is refused at once, with every problem in the recipe listed, and a close match
when there is one:

```text
[recipe] 'NPPn + NNPd': 1 problem
  - no input 'NNPd'; did you mean 'NPPd'?
[recipe] 'max(`2t`)': 1 problem
  - no operation 'max'; operations: above_surface, across_latitudes, at_depth, at_least, at_pressure, deaccumulate, deepest_layer, depth_integral, depth_mean, direction, global_mean, layer_integrals, layer_mean, overturning, overturning_by_density, region_sum, regrid_direction, regrid_maximum, regrid_mean, relative_humidity, scale, specific_humidity, surface_layer, take_snapshots, through_openings, time_change, time_max, time_mean, time_min, weighted_depth_mean, weighted_time_mean, wind_speed, zonal_mean
[recipe] 'NPPn ** 2': 1 problem
  - not allowed in a recipe: 'NPPn ** 2'
```

## The operations

These are the ones most recipes need. The [reference](../reference/recipes.md) has all that mipwright comes with. A plugin can add more (they are registered under
`mipwright.operations`, like the built-in ones).

**`deaccumulate(x)`** turns a field summed over each model step into a rate per second. The
model description says how long the step is (`accumulated: 1h` on the stream), so the recipe
doesn't. `period="6h"` overrides it for one recipe. Two accumulated fields can only be added or
subtracted if they were summed over the same period.

**`scale(x, factor=..., units=...)`** multiplies by a number that has units, such as carbon's
molar mass in `fgco2` (12.011 g mol-1, to turn mol of carbon into grams). A plain number needs no
operation: `x * 1000`. [When you need a factor](#when-you-need-a-factor) says which of the two to take.

**`time_mean(x)`** averages over each period of the output's frequency: a month for `mon`, a
day for `day`, six hours from midnight for `6hr`. The period comes from the branded name, so the recipe doesn't
say it. For `dec` it is ten years, 1850 to 1859 and so on, and the run file needs whole decades
([ADR 0084](../adr/0084-ten-year-means.md)). It is only for outputs that are means ([Time methods](../concepts/time-methods.md) says
why). Steps are weighted by their length. A gap or a partial month is refused, not averaged
over. Every variable must be inside the `time_mean`: `time_mean(NPPn) + NPPd` would add a monthly
axis to a daily one, so it is refused.

**`weighted_time_mean(x, weight)`** is the mean of something that isn't always there, such as the speed of the ice.
`weighted_time_mean(uice, a_ice)` counts each day by its ice, and a day without ice not at all. `time_mean(uice)`
would be missing in every month that has one day without ice. CMIP7 asks for this mean where the cell methods say
`area: time: mean where sea_ice` ([ADR 0074](../adr/0074-a-weighted-time-mean.md)).

**`time_max(x)`** and **`time_min(x)`** take the highest or lowest value of each period instead. They need
input that holds maxima or minima already: the strongest gust of a month comes from the strongest gust of
each hour, `time_max(wsg10)`. From hourly means the result would be too low, so that is refused, unless each is a
single time step of the model or CMIP asks for the highest hourly mean, as for `pr`
([Time methods](../concepts/time-methods.md#why-so-strict)).
The mean of daily maxima is another output (`tmaxavg`), and its recipe is `time_mean(tasmax)`.

**`take_snapshots(x)`** is for snapshots (`tpt`) that the model writes more often than the output wants them. It takes those at midnight and
every 3 or 6 hours after it, as they are:

```yaml title="recipes.yaml"
atmos.uas.tpt-h10m-hxy-u.6hr.glb: "take_snapshots(`10u@oifs_3h_pt`)"
```

The recipe names the finer stream ([ADR 0094](../adr/0094-snapshots-from-more-frequent-ones.md)).

**`time_change(x)`** takes each time step less the one before it: `time_change(mrso)` is how much the water in the
soil changed since the day before. For January 1st, the run also reads the file of the year before. If there is
none, as in a simulation's first year, that day has no value, and
[the run says so](refusals.md#no-time-step-before-the-run). It is the change from one day's mean to the next, not
from midnight to midnight, so it doesn't add up exactly with the rain and the evaporation of the day.

**`surface_layer(x)`** takes the uppermost layer of data on depth levels, as it is: no
interpolation to a depth, no integral. It is for the ocean's surface outputs (branding `ols`),
when the model writes only full-depth fields.

**`layer_mean(x)`** is for values that a model has at the edges between the ocean's layers, such as the
vertical velocity. CMIP7 wants them in the layers, like the temperature, and the mean of a layer's two
edges gives that: `layer_mean(w)`. For the vertical velocity this is exact, because it is linear from
one edge to the next. For other variables it can be an approximation
([ADR 0062](../adr/0062-the-edges-of-the-layers.md)). What has to be multiplied at the edges goes inside it: the mass that
moves upward, `wmo`, is `layer_mean((w + bolus_w) * edge_area)` times the density, because the area shrinks near the sea floor
([ADR 0088](../adr/0088-a-grid-field-between-the-layers.md)).

**`at_depth(x, depth=100)`** is for outputs at one depth, in metres. If the model has a level there, it takes that. Otherwise the
value is on a straight line between the level above and the one below. Where one of these is missing, because the sea is
shallower, the result is missing too. `at_depth(expC, depth=100)` is the carbon that sinks through 100 m. For an output at 100 m,
any other `depth` is refused. Seven daily outputs are at a pressure of 20.2 bar (`op20bar`), which is at a depth of 200 m, so their
recipes say `depth=200` ([ADR 0078](../adr/0078-a-value-at-a-depth.md)).

**`at_pressure(x, pressure=70000)`** is for outputs at one pressure, in Pa. The model has to write a level there, because nothing is
interpolated. The temperature at 700 hPa is `at_pressure(above_surface(t, sp), pressure=70000)`
([ADR 0092](../adr/0092-one-pressure-level.md)).

**`deepest_layer(x)`** is the value next to the sea floor: `deepest_layer(temp)`. Each cell has its own deepest layer.

**`depth_mean(x, thickness)`** is the mean over the whole depth of the ocean, and `depth_mean(temp, hnode, depth=300)` the mean over the
upper 300 m. Thick layers count more. If 300 m is inside a layer, only the part of it above 300 m counts.
**`depth_integral(x, thickness)`** is the sum instead of the mean, such as the heat in the column before it is multiplied by the density
([ADR 0085](../adr/0085-over-the-depth-of-the-ocean.md)).

**`layer_integrals(x, thickness, edges="300 700 2000")`** is the same sum in layers: down to 300 m, from there to 700 m, to 2000 m, and to
the sea floor. The depths are counted from the top of the water. The heat in the ocean (`phcint`) needs it
([ADR 0100](../adr/0100-the-content-of-the-oceans-layers.md)).

**`weighted_depth_mean(x, weight, thickness, depth=100)`** is for outputs that are one value for the upper ocean, where some layers
count more than others. `weighted_depth_mean(limNd, DiaC, hnode, depth=100)` is how much nitrogen limits the growth of diatoms in the
upper 100 m: a layer counts by the carbon of its diatoms (`DiaC`) times its thickness (`hnode`). A model's transport can make a
concentration slightly negative; as a weight that counts as 0. The depth has to be an edge between two of the model's layers
([ADR 0080](../adr/0080-a-weighted-mean-over-depth.md)).

**`above_surface(x, surface_pressure)`** leaves out what is below the ground. On pressure levels,
CMIP7 asks for values where there is air, but many models fill the levels inside mountains with
extrapolated values. `above_surface(ta, sp)` compares each level with the surface pressure, cell
by cell and step by step. On snapshots that is exact. On a monthly mean, with the monthly mean
surface pressure, it is approximate: where the ground was above the level for part of the month,
the mean already contains extrapolated values ([ADR 0025](../adr/0025-below-the-ground.md)).

**`across_latitudes(eastward, northward)`** is what a flow carries northward across each latitude, in the
Atlantic with the Arctic, in the Indian and Pacific Ocean, and in all oceans. `hfbasin` and `sltbasin`, the
transports of heat and salt, are made with it. The grid provider has to know the way along the cells
([how it works](../reference/recipes.md#across_latitudeseastward-northward)).

**`overturning(eastward, northward, thickness)`** is the circulation in depth and latitude, in the same basins: how much water
goes north near the surface and comes back south below. It is `msftm`, once it is multiplied by the density. CMIP7 wants all of
the flow in it. If the model writes the part that stands for the eddies on its own, add it in the recipe
([how it works](../reference/recipes.md#overturningeastward-northward-thickness)).

**`overturning_by_density(inflow, openings)`** is the same circulation, sorted by the density of the water in place of its depth. The model has
to do the sorting while it runs. **`through_openings(eastward, northward, thickness)`** makes its second input: what flows through the
Bering Strait ([how it works](../reference/recipes.md#overturning_by_densityinflow-openings)).

**`regrid_mean(x)`** puts a field on the cells of another grid, if the model's own has no label in CMIP. AWI-ESM3's waves need it. **`regrid_maximum(x)`** does it for a field that is a maximum,
and **`regrid_direction(x)`** for a direction. **`direction(sine, cosine)`** makes the direction from the two means that a model writes for it
([how it works](../reference/recipes.md#regrid_meanx)).

**`region_sum(x, area)`** adds up the cells of the output's region, each times its area. The region comes from the output's name, so
both hemispheres have the same recipe. **`at_least(x, limit=15, units="%")`** is 1 where a field reaches a limit and 0 elsewhere. The two
together make the extent of the sea ice, the area of all cells with 15 % of ice or more:

```yaml title="recipes.yaml"
seaIce.siarea.tavg-u-hm-u.day.nh: region_sum(a_ice, cell_area)
seaIce.siarea.tavg-u-hm-u.day.sh: region_sum(a_ice, cell_area)
seaIce.siextent.tavg-u-hm-u.day.nh: region_sum(at_least(a_ice, limit=15, units="%"), cell_area)
```

**`global_mean(x, area)`** is the mean over all cells, each counted by its area: one value per time
step. Its main use is to take that mean out. CMIP7 wants `zos`, the sea surface height, with a global
mean of zero, and many models write it with another one:

```yaml title="recipes.yaml"
ocean.zos.tavg-u-hxy-sea.mon.glb: ssh - global_mean(ssh, cell_area)
```

`cell_area` is a field of the model's grid, or any variable with the areas. For a band like `30S-90S` the
recipe is the same, and what goes is still the mean of the whole ocean, because the band is cut
afterwards ([ADR 0038](../adr/0038-the-global-mean.md)).

**`zonal_mean(x)`** is the mean around each circle of latitude, for the outputs with `hy` in their name. It needs a regular grid
that goes once around the globe. CMIP7 wants most of these outputs on 39 pressure levels:

```yaml title="recipes.yaml"
atmos.ta.tavg-p39-hy-air.mon.glb: zonal_mean(t)
```

A flux by the eddies is the mean of the product less the product of the means: `zonal_mean(v * t) - zonal_mean(v) * zonal_mean(t)`.
Products are only right on the time steps themselves, so put `time_mean` around the whole
([ADR 0093](../adr/0093-means-around-a-latitude.md)).

**`wind_speed(u, v)`**, **`relative_humidity(temperature, dewpoint)`** and
**`specific_humidity(dewpoint, pressure)`** work out what a model doesn't write. For a mean, put
them inside: `time_mean(wind_speed(u, v))` is the mean of the speeds, while the speed of the mean
wind is too low wherever the wind turns. mipwright [warns about the other
order](#average-last). Relative humidity is over ice below 0 °C, as CMIP asks,
and can be above 100 % there. Both humidities take a dew point over water at every temperature,
which is the usual convention, but check it for your model
([ADR 0026](../adr/0026-wind-speed-and-humidity.md)).

## Units flow up

You never write units in a recipe. mipwright works them out from the inputs' units, through
each operation, before reading any value. Then it checks that the result can become the units
the CMIP7 table asks for. The one exception is a [factor that has units](#when-you-need-a-factor).

<figure class="mw-figure">
--8<-- "i7-recipe-units.svg"
<figcaption><code>rsut</code>'s recipe, from the bottom up. The inputs' units come from the
files (or the model description, where the files are wrong). The result has to convert to the
table's units, or the output stops before any value is computed.</figcaption>
</figure>

`+` and `-` need units that fit together (`mmol m-3` and `mol m-3` do: the right side is
converted to the left's). `*` and `/` combine units. A plain number has none. 0 divided by 0
is missing.

So `PhyC + DiaC` is in `mmol m-3`, and the finish stage converts it to the table's `mol m-3`.
`scale(CO2f, factor=12.011, units="g mol-1")` takes `CO2f`'s `mmol m-2 d-1` to grams of carbon
per m² and day, and the finish stage converts that to the table's `kg m-2 s-1`. Getting the
science wrong in a way the units can see is caught, as on the right of the picture. Getting it
wrong in a way they can't see (a wrong sign, a factor of 2) is not. That is what the review lists
are for ([What no file can tell](comparing.md#what-no-file-can-tell)).

### When you need a factor

mipwright converts between units of the same quantity. A factor in the recipe is for the rest:

| What you have | What CMIP wants | In the recipe |
|---|---|---|
| `hPa`, `degC`, `mmol m-3`, a fraction | `Pa`, `K`, `mol m-3`, `%` | nothing: a factor would count twice |
| mol of carbon, `mmol m-2 d-1` | mass of carbon, `kg m-2 s-1` | `scale(CO2f, factor=12.011, units="g mol-1")` |
| metres of water, `m s-1` | mass of water, `kg m-2 s-1` | `scale(runoff, factor=1000, units="kg m-3")` |
| geopotential, `m2 s-2` | height, `m` | `scale(z, factor=0.10197, units="s2 m-1")`, which is 1 / 9.80665 |
| a mass fraction, `kg kg-1` | a mole fraction, `mol mol-1` | `co2 * 28.9644 / 44.0095`, the molar masses of air and CO2 |
| values that are wrong by a known number | the right values | a plain number, `x * 1000` |

If you forget a factor from the second to the fourth row, the units don't fit and the recipe is refused. In the fifth row
they do fit, because both are plain numbers, so mipwright compares how the units are written and
[refuses it too](refusals.md#a-mass-fraction-where-cmip-wants-moles). Units of `1` don't say which fraction they are. It
can't tell whether a factor has the right value either.

## Which stream an input is read from

A model often writes the same variable more than once: monthly means and daily means of net
primary production, say. In the model description, each set of files is a *stream*, with its
own frequency, and a variable lists the streams it is in. A recipe names the variable, and
mipwright chooses the stream.

<figure class="mw-figure">
--8<-- "i9-stream-choice.svg"
<figcaption>Three questions, in order, for each input. The first answer that fits decides.
When none does, the recipe names the stream itself.</figcaption>
</figure>

The recipe stage says what it chose and why. For `NPPn + NPPd`, the same recipe gives a monthly
and a daily output:

```text
ok   ocnBgchem.intpp.tavg-u-hxy-sea.mon.glb
  recipe   ok
    note: NPPd: stream fesom_mon (the output's frequency)
    note: NPPn: stream fesom_mon (the output's frequency)
  ...
ok   ocnBgchem.intpp.tavg-u-hxy-sea.day.glb
  recipe   ok
    note: NPPd: stream fesom_day (the output's frequency)
    note: NPPn: stream fesom_day (the output's frequency)
```

When none of a variable's streams is at the output's frequency, mipwright doesn't pick one for
you. For a yearly output from `NPPn`:

```text
[recipe] NPPn: in streams fesom_mon (mon), fesom_day (day), none at the output's frequency yr; name one in the recipe, in backticks: `NPPn@fesom_mon`
```

### No quiet averaging

mipwright never averages a finer stream behind the recipe's back. FESOM writes sea-ice
concentration daily only, so a monthly `siconc` needs `time_mean`. Without it, the time stage
stops the output and says what to write:

```text
FAIL seaIce.siconc.tavg-u-hxy-u.mon.glb
  ...
  time     failed
    [recipe] seaIce.siconc.tavg-u-hxy-u.mon.glb: the output is mon, its input comes more often; average it in the recipe: time_mean(a_ice)
    a_ice: stream fesom_ice_day is day
```

An input that comes less often than the output (monthly files for a daily output) is refused
the same way: no recipe can make daily values from monthly ones.

With `time_mean(a_ice)`, the time stage says what the mean will be made of:

```text
  time     ok
    note: a_ice: steps day (stream fesom_ice_day, time bounds)
    note: a_ice: mean (file)
    note: time_mean: 24 mon periods from 730 input steps, 1850-01-01 until 1852-01-01
```

You can also average on purpose when a coarser stream exists. To build monthly net primary
production from the daily files rather than the monthly ones, name the stream:

```yaml title="recipes.yaml"
ocnBgchem.intpp.tavg-u-hxy-sea.mon.glb: time_mean(`NPPn@fesom_day` + `NPPd@fesom_day`)
```

```text
  recipe   ok
    note: NPPd@fesom_day: stream fesom_day (named in the recipe)
    note: NPPn@fesom_day: stream fesom_day (named in the recipe)
```

### Average last

`wind_speed`, the two humidities and `weighted_depth_mean` are not linear: on means they don't give the mean of what they
give on each step. Take a wind of 5 m/s that turns round every day. The mean of its speed is 5 m/s,
and the speed of its monthly mean is close to zero. So `time_mean` goes around the operation, not
inside it:

| recipe for a monthly `sfcWind` | |
|---|---|
| ``time_mean(wind_speed(`10u@oifs_1h`, `10v@oifs_1h`))`` | right |
| ``wind_speed(time_mean(`10u@oifs_1h`), time_mean(`10v@oifs_1h`))`` | warns: averaged too early |
| `wind_speed(u, v)`, from files of monthly means | warns: averaged before mipwright saw it |

In real output the difference is large for wind. This is how far the global mean of one January is
off in a coupled model run, against hourly steps averaged last:

| what is averaged first | `sfcWind` | `hurs` |
|---|---|---|
| the inputs, over each day | -6 % | -0.7 % |
| the inputs, over the month | -30 % | -1.1 % |

North of 60°N the monthly order loses half of the wind speed. Humidity looks nearly right in the
global mean, but an eighth of the globe is off by more than 2 percentage points, and single cells
by up to 12. (The daily means are on a remapped grid, which adds a small difference of its own.)

The output is still written, since monthly means may be all your model has. The time stage of
`diagnose` says what is wrong, and so do `run` and the [run record](records.md#averages-in-the-wrong-order):

```text
  time     ok
    ...
    note: warning: wind_speed: in the files, each value of u, v is a time mean over 28 to 31 days; wind_speed is not linear, so the result is not the time mean of wind_speed; if the model has means over an hour or less, average last: time_mean(wind_speed(...))
```

Means over an hour or less count as single model steps and don't warn, and neither do snapshots. If
your model's step is shorter, its hourly means are averages too: say how long the step is with
[`time_step`](../reference/model-description.md#streams) on the stream, and they warn as well
([ADR 0030](../adr/0030-averages-before-a-non-linear-operation.md)).

## What a recipe can't fix

Some things are not the recipe's to say, and writing them into a recipe won't work:

- **How a field was sampled in time.** A monthly mean (`tavg`) can't be made from
  instantaneous samples. If the model wrote snapshots, the time stage refuses
  ([ADR 0022](../adr/0022-no-means-from-point-samples.md)). Have the model write means, or use
  the output's `tpt` version if the data request has one.
- **Units the model writes wrongly.** `[mmol/m3]` is fixed once, in the model description, with
  the reason, and not in every recipe that reads it.
- **Signs.** A recipe can flip a sign (`-x`), but whether it should is a fact about the model.
  The plugin's sign review lists every output whose table fixes a direction
  ([4. Recipes and reviews](../plugin/recipes.md#signs)).
