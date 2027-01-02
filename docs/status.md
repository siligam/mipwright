# Status

mipwright is an early version: names and file formats can still change. The
[changelog](https://github.com/siligam/mipwright/blob/main/CHANGELOG.md) says when they do.

## How far each output has been tried

| Outputs | How far |
|---|---|
| 1695 | **Described.** mipwright knows every axis and can write the file, if a model provides the input. |
| 596 of them | **Written from real output**, of AWI-ESM3, and checked with the official CMIP7 checker. |

The checker looks at names, attributes and coordinates. It can't say whether the values are right.

## What it has written

| Outputs | Which |
|---|---|
| 126 atmosphere, daily, monthly or fixed | near-surface temperature with its daily extremes and their monthly means; the dew point and the surface temperature, daily and monthly; the depth of the boundary layer, monthly, and its daily extremes; near-surface wind speed, with its daily maximum and the monthly mean of it, and humidity, relative humidity with its daily extremes; the strongest gust of each month; the highest hourly precipitation of each day and month; rain, monthly and daily over land; ozone on 19 pressure levels, monthly; the mass of the CO2 in the whole atmosphere and the means of CH4, N2O and CFC-12 over all the air, monthly, for a run with prescribed gases; daily and monthly: surface pressure, sea level pressure, wind, precipitation and snowfall, clouds and water vapour in the column, heat fluxes, radiation at the surface and at the top of the atmosphere, with and without clouds; temperature, wind, humidity and height on 19 pressure levels; and only daily: temperature at 700 and 850 hPa, vertical velocity at 500 hPa, height at 10, 500 and 1000 hPa, and the eastward wind at 10 hPa; and only monthly: wind stress, evaporation and the net radiation at the top, the liquid water in clouds, the ozone in the column, and CO2 on 19 pressure levels; evaporation and cloud cover over land, daily; the highest hourly ozone near the surface, daily; the area of the cells, on both grids, and the share of land |
| 18 atmosphere, on model levels | on OpenIFS's 91 levels: monthly temperature, humidity, cloud water and ice, ozone and CO2, and CH4 and N2O for a run with prescribed gases; cloud cover, daily and monthly; pressure, daily; temperature, humidity, wind and height every 6 hours; and daily and monthly: the pressure at the 92 edges between them |
| 76 atmosphere, every 1, 3 or 6 hours | temperature, wind, humidity, pressure, precipitation with its highest hourly rate, rain, clouds, radiation and heat fluxes at the surface; ozone near the surface, hourly; temperature, wind, humidity and height on pressure levels, and height at 500, 700 and 925 hPa on its own |
| 89 ocean biogeochemistry | 66 monthly and 23 daily: carbon, alkalinity, oxygen, pH, nitrate, phosphate, silicon and iron in the water, and the iron that comes in; phytoplankton, zooplankton, detritus and calcite; primary production and grazing; south of 30 degrees south, all the carbon in the water column and how much nitrogen, phosphorus, iron, silica and calcite is made in it; how much nitrogen and iron limit the diatoms; what sinks through the water, in each layer, at 100 m and at 1000 m, and to the sea floor; carbonate, oxygen, pH, chlorophyll and phytoplankton at 200 m, daily; the CO2 flux and the partial pressures of CO2 and oxygen at the surface |
| 87 ocean | cell area, at the nodes and on the triangles of the mesh, and of the grid for the waves; volume, thickness and mass; the depth of the sea floor, the share of sea and the ocean each cell is in; sea surface height, vertical velocity, temperature and salinity at the surface and mixed layer depth, daily and monthly; the velocity at the surface, daily; mean temperature and salinity, of all the water and of its surface, total volume and mass; the heat and the salt in four layers; the salinity of each layer and the temperature at 200 m, daily; the temperature at the surface, and the fluxes of heat, fresh water, river water and melt water of ice shelves, every 3 hours; the temperature and salinity next to the sea floor, and the mean temperature of the upper 300, 700 and 2000 m and of the whole depth, monthly; the sunlight that stays in each layer, the volume of each layer, its vertical mixing, and the sum of temperature and salinity over the depth, yearly; every ten years: temperature, salinity, thickness, volume and mass of each layer, the stress on the ocean, and total volume and mass; and monthly: temperature, salinity, horizontal velocity, SF6 and the square of the buoyancy frequency in each layer, the squares of the surface temperature and salinity, of the mixed layer depth and of the sea surface height, the mass that moves upward in each layer, and the fluxes of heat, fresh water, river water, melt water of icebergs and of ice shelves, and salt into the ocean; the heat and the salt that the ocean carries northward across each latitude, in each basin, and the overturning at each depth and at each density, with the part of the eddies on its own; the stress on the ocean, monthly and every 3 hours, on the triangles of FESOM's mesh |
| 26 waves | monthly and every 3 hours: the height, the mean period and the direction of all waves, of the swell and of the waves that the wind is making, the period at the peak, and the Stokes drift at the surface; and the highest waves of each month and of every 3 hours. From the wave model's cells to a regular grid of one degree |
| 55 sea ice | sea-ice fraction, daily and monthly, on the ocean's and on the atmosphere's grid; thickness, velocity and temperature at the surface, the depth of the snow on it, the heat to melt the snow, the sunlight on the ice, its freeboard and the mass of its salt, daily and monthly; monthly: volume, mass and mass of the snow for each cell, how freezing, melting and movement change the fraction, the mass and the snow, snowfall onto the ice, and the melting and sublimation of the snow on it; and in each hemisphere: area, extent and volume of the ice, and the mass of the snow on it, daily and monthly |
| 119 land and snow | the height of the surface, the thickness of the soil layers, the area of the cells for the rivers and the share of floating ice shelves; leaf area, daily and monthly; monthly and daily: runoff, in all and at the surface, soil moisture, in all and in the uppermost 10 cm, the mass of snow and its melting; all the water on land; daily: runoff below the surface, and the change since the day before of the water in the soil, in the snow and on leaves, and the temperature at the top of the snow; every 3 hours: runoff, soil moisture in the uppermost 10 cm and in the uppermost metre, net radiation at the surface; and monthly: sunlight on the land and what it reflects; snow and ice that turn into vapour; temperature and liquid water in each of 15 soil layers, also daily; carbon in vegetation and in its leaves, roots and stems, in soil and each of its three pools, litter, in all, above and below the ground, woody debris and wood products, and in all of them together; nitrogen in vegetation and each of its parts, soil, litter, in all, above and below the ground, and woody debris, as ammonium and nitrate, in products, and in all of them together; nitrogen that comes from deposition, fixation and fertiliser, that is mineralised, that goes from the plants to the litter, and that is lost by leaching and as gas, from fires and from the soil, with N2O and NOx on their own; gross and net primary production, net ecosystem and net biome production, and the net flux of CO2 into the land; respiration of the soil, of the plants and of each of their parts; carbon from fires, and the area burnt; carbon that is leached from the soil; methane from wetlands, with what is produced and consumed; water that evaporates from leaves and from the soil, and what could evaporate, daily and monthly, and what the leaves catch and the plants transpire, monthly; gross and net primary production, and respiration of the plants and the soil, and the water for irrigation, for each of four land use types; the area of each of these types, monthly and at the end of each year, with the carbon in its plants, soil and products; the share of the cell that is crops, in all (also yearly) and of C3 and C4 plants, and the share that is wetland |

The official CMIP7 checker finds nothing in them, except two known findings on the outputs for
a latitude band ([ADR 0021](adr/0021-regions.md)).

## What it can describe

The CMIP7 data request (v1.2.2.6) has 1969 outputs. For 1695 of them, mipwright knows every axis
and can write the file, if a model provides the input. For the others something is missing, and
`diagnose` says what.

<figure class="mw-figure">
--8<-- "i17-coverage.svg"
<figcaption>Every output of the data request, by the first thing that stands in the way. The
numbers are counted by a test, not by hand.</figcaption>
</figure>

| Outputs | What is missing |
|---|---|
| 274 | **Another axis or region.** Fields for Antarctica and Greenland. Single sites, lines across a strait, satellite-like cloud diagnostics, climatologies. |

Most of the 1695 have never been tried with a real model. For aerosol and atmospheric chemistry, 186 and 79 outputs,
AWI-ESM3's plugin has recipes for a few only: ozone, CO2 and the liquid water in clouds.

## What it refuses on purpose

- **A mean from snapshots.** It can't be right ([ADR 0022](adr/0022-no-means-from-point-samples.md)).
- **Interpolation that no recipe asks for.** Pressure levels are picked from the data, and must be there, also for `at_pressure` ([ADR 0092](adr/0092-one-pressure-level.md)). For a depth in the
  ocean, the recipe says so (`at_depth`, [ADR 0078](adr/0078-a-value-at-a-depth.md)), and nothing is made up outside the levels.
- **Regridding that no recipe asks for.** A recipe can put values on the cells of another grid (`regrid_mean`,
  [ADR 0098](adr/0098-values-on-the-cells-of-another-grid.md)), if the grid's provider says which go where.
- **A grid without a CMIP7 label.** Register the grid first, or put the values on one that has a label.
- **Cell corners, layer bounds or time intervals that nobody provides.**
- **Overwriting a file**, or writing a second one with some of the same years.

## What it can't do yet, though the output is described

- **Leaving out exactly what is below the ground, in a mean.** On pressure levels, CMIP7 asks for
  values where there is air. AWI-ESM3's output also has extrapolated values below the surface.
  `above_surface` takes them out of snapshots exactly. For daily and monthly means, such as `ta` and `ua`, it is
  approximate: a mean over steps above and below the ground can't be separated again
  ([ADR 0025](adr/0025-below-the-ground.md)).
- **Zonal means from a list of cells.** `zonal_mean` takes a regular grid only ([ADR 0093](adr/0093-means-around-a-latitude.md)), and
  mipwright doesn't take a zonal mean that the model made. AWI-ESM3 has no such output, because it writes 19
  pressure levels and CMIP7 wants 39.
- **Transports and the overturning on other grids.** The operations are in the core, but the paths along the cells come from the grid provider,
  and only the one for FESOM's triangles makes them.
- **Curvilinear grids**, with latitude and longitude in two dimensions. There are kinds for regular
  grids and for lists of cells.

## Next

- The [open issues](https://github.com/siligam/mipwright/issues).
- For land: more outputs of LPJ-GUESS, the vegetation model in AWI-ESM3.
