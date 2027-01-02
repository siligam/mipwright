# Axis kinds and finishing

After the recipe, the science is done, but the result is far from a CMIP7 file. It needs CMIP's
names, coordinates as doubles, bounds that touch, longitudes from 0 to 360, a calendar, and
attributes that match the tables to the letter. This is where most of the work in CMORization
goes, and none of it depends on the variable. A time axis is a time axis.

mipwright calls this **finishing**. It is a fixed sequence that nobody has to write or put
in order.

## One kind per axis

The spec lists the axes of the output. Each one is handed to an **axis kind**, a module that
knows one sort of axis, and how to write and check it:

<figure class="mw-figure">
--8<-- "i8-axis-kinds.svg"
<figcaption>The ten kinds that come with mipwright. An axis
must be claimed by exactly one kind. If none takes it, the output is refused.</figcaption>
</figure>

Most kinds look at the table's entry for an axis and claim it. The horizontal plane is
different. The tables say longitude and latitude, whatever the grid, so the grid's layout in the
model description decides. In the same way, the ocean tables ask for a generic `olevel`, and the
grid says what that is for this model (`levels: {olevel: depth_coord}`). The layers of the soil go to the same
kind, `depth`. The land tables name them `sdepth`, so the grid has nothing to say there.

The atmosphere's `alevel` works the same way. Model levels have a formula for their pressure or height, and CMIP7 knows
five of them. AWI-ESM3 says `levels: {alevel: alternate_hybrid_sigma}`, which is `p = ap + b*ps`. The kind
`formula_levels` reads in the table which terms that formula has, and writes them next to the levels. `ap` and `b` are
numbers for each level, from the grid. `ps`, the surface pressure, is a field, and the stream has a recipe for it
([`level_terms`](../reference/model-description.md#streams)).

Some outputs are at the edges between these levels (`alevhalf`), such as the mass flux of convection. The same kind writes
them, with the same formula and without bounds. The reader says which data is at the edges, and data in the levels is
never moved there.

A latitude without a longitude is an axis of its own, and the kind `latitude` takes it. The transports of the ocean have one:
a value for each latitude and basin. The basins are a list of names, like the land use types.

The overturning is also wanted for classes of density in place of depths (`rho`). The kind `density` works like `depth`: it keeps the
model's own classes, with the bounds that come with the data. The table wants the potential density referenced to 2000 dbar, and models
write it as sigma-2, which is 1000 kg m-3 less.

The heat and the salt in the ocean are wanted in four layers, which the table names by the pressure of the water (`oplayer4`). The kind
`sea_pressure` takes them: the recipe adds up the water between 300, 700 and 2000 m, and the kind checks that these are the depths of the
table's pressures, and writes the pressures.

## Two outputs, side by side

| | `tas`, monthly | `phyc`, monthly |
|---|---|---|
| grid | regular | FESOM's mesh |
| kinds | `regular_xy`, `time`, `scalar` | `unstructured_xy`, `depth`, `time` |
| the variable | `tas(time, lat, lon)` | `phyc(time, lev, i)` |
| its other coordinates | `height` | `latitude`, `longitude` |
| bounds | `lat_bnds`, `lon_bnds`, `time_bnds` | `vertices_latitude`, `vertices_longitude`, `lev_bnds`, `time_bnds` |

Both went through the same code. Only the list of kinds is different, and nobody wrote that list:
it follows from the output's name and the grid.

The monthly mean of daily maxima (`tmaxavg`) is the one place where `time` writes something else. CF
counts it as a climatology, because it is taken within days and then over days. So `time` has the
attribute `climatology` instead of `bounds`, and the bounds are called `climatology_bnds`. Their values
are those of any month ([ADR 0041](../adr/0041-monthly-means-of-daily-extremes.md)).

## What a kind won't make up

On a regular grid, bounds halfway between the points are a safe choice, so `regular_xy` writes
them. The rows next to the poles reach the poles. A region across 0° E is refused: with longitudes from
0 to 360 it falls into two pieces, and bounds would fill the gap between them. The corners of a mesh cell, the edges of a layer in the ocean or the soil and the interval of a mean can't be
told from their centres. Those must come from the reader, and a kind that misses them stops the
output. A list of names, such as land use types, is matched by name: a type that is
missing or that the table doesn't know stops the output. So does a term of the levels' formula that nobody gave. The same goes for pressure levels: they are picked from the data, never interpolated.
The nearest level counts if it is within the tolerance of the CMIP table (1 Pa), and two equally close ones are
refused.

## Every kind brings its checks

Whoever writes an axis also knows what can be wrong with it, so each kind has its own checks:
times increase, each lies in the middle of its bounds, the levels are the requested ones. They
run on the finished data and again on the written file, and the run record keeps each result.

## What it means for you

You don't choose kinds, and there is nothing to set. You meet them in two places: in a check's
name when finishing fails (`time.bounds`, `regular_xy.values`), and in `no kind takes it`, when
CMIP asks for an axis mipwright can't write yet. A new kind is one new module, in mipwright or in a
plugin, and no existing one has to change.

More: [ADR 0003](../adr/0003-finishing-from-the-spec.md),
[ADR 0007](../adr/0007-kinds-claim-table-axes.md),
[ADR 0010](../adr/0010-generic-levels-from-the-grid.md),
[ADR 0054](../adr/0054-categories-go-by-name.md),
[ADR 0056](../adr/0056-levels-with-a-formula.md),
[ADR 0082](../adr/0082-the-edges-between-the-atmospheres-levels.md),
[ADR 0086](../adr/0086-transports-across-latitudes.md).
