# Changelog

What changed for people who use mipwright, newest version first.

While the version starts with 0, names and file formats can still change. A new minor version
(0.1 to 0.2) may need a change to your run file, recipes or plugin, and this page says which. A new
patch version (0.1.0 to 0.1.1) doesn't.

After any update, `mipwright status` and `mipwright run --missing` call the files you already have
out of date, because another version made them. Finish a set of outputs with the version you started
it with, or write a new `output.version`.

## Unreleased

What is new:

- The files of a monthly output can be joined into one virtual Zarr array, for example with VirtualiZarr. They all have
  the same chunk size now, and it divides the months in a file. Some chunks are a little larger for it, such as 15 months
  instead of 14. The values don't change. Daily files in the standard calendar still can't be joined this way.

## 0.17.0 (2027-01-02)

What is new:

- For AWI-ESM3, CH4 and N2O on the model's levels, monthly, as the model's radiation was given them. The run file says where
  OpenIFS's input is, `input.grids: {oifs_gas_levels: <path>}`, the folder `oifs-48r1` with the table of the levels and the
  climatology of the gases. CMIP's files are the same as for the means over all the air.
- A grid provider can say which files it reads, with a method `grid_files(grid)`. They go into the run record. This is for a grid whose path is a folder
  with its files in folders of their own.

What is fixed:

- `status` and `run --missing` didn't notice when the run file named another file for a grid that isn't the output's own, and kept the file made from
  the old one. For AWI-ESM3 this can happen with the files of the gases (`oifs_co2`, `oifs_ch4`, `oifs_n2o`, `oifs_cfc12`, `oifs_gas_climatology`), such as for
  `co2mass`. If you changed one of these paths and then ran with `--missing`, write these outputs again. Files with the same path that were replaced were
  always noticed.
- `status` still said `done` when a file of such a grid was gone.
- For AWI-ESM3, `status` and `run --missing` didn't notice when a file for the thickness of LPJ-GUESS's soil layers was replaced.

## 0.16.0 (2027-01-02)

What you may have to change:

- For AWI-ESM3, `co2mass` needs one more file in the run file: `input.grids: {oifs_gas_climatology: <path>}`, with the
  `greenhouse_gas_climatology_48r1.nc` from the `ifsdata` of the run. Without it the output is refused, and the message says so.

What is new:

- For AWI-ESM3, the means of CH4, N2O and CFC-12 over all the air, monthly, as the model's radiation was given them. The run file says where CMIP's
  files are (`oifs_ch4`, `oifs_n2o`, `oifs_cfc12`), only for a run that follows them year by year.

What is fixed:

- For AWI-ESM3, `co2mass` was about 0.9 % too high, in single months 0.7 to 1.2 %. It took the CO2 at the surface for all of the air. The model's radiation
  has less of it higher up, from a climatology by latitude, height and month, and `co2mass` has that now too. This is in every file of `co2mass` from 0.14.0 to 0.15.1: write them again.

## 0.15.1 (2027-01-02)

What is new:

- `layer_integrals(x, thickness, edges="300 700 2000")` adds up a field in the ocean in a few thick layers, and a new axis kind writes CMIP7's layers between
  two pressures of the sea water (`oplayer4`) ([ADR 0100](docs/adr/0100-the-content-of-the-oceans-layers.md)). mipwright can describe 5 outputs more.
- For AWI-ESM3, the heat and the salt in the ocean in four layers, monthly (`phcint`, `scint`).
- For AWI-ESM3, the melt water of the floating ice shelves, monthly and every 3 hours (`flandice`).

What is fixed:

- For AWI-ESM3, the fresh water into the ocean (`wfo`) was 2.5 % too high under the ice shelves. What melts there is in m of fresh water,
  and the recipe took the density of sea water. Elsewhere nothing changes. This is in every file of `wfo` from 0.15.0 or earlier, monthly and every 3 hours: write them again.

## 0.15.0 (2027-01-02)

What you may have to change:

- For AWI-ESM3, `zg` on 19 pressure levels, monthly and daily, is on the model's native grid (`g235`) now and no longer on the regular one
  (`g271`), as AWI publishes it. What is below the ground is left out with the mean of the hourly surface pressure.
  The grid label is part of the path, so the new files go beside the old ones. Write a new `output.version`, so that nobody finds both in one.

What is new:

- For AWI-ESM3, 3 more outputs of the land, monthly: the carbon that is leached from the soil on its way to the ocean, the water for
  irrigation in each land use type, and the area burnt. A note in the file says which fires the area burnt has.
- For AWI-ESM3, the waves: 26 outputs, monthly and every 3 hours, and the area of their cells. They are on the regular grid of one degree (`g150`), as AWI publishes them.
- A recipe can put values on the cells of another grid, if the model's own has no label in CMIP: `regrid_mean`, `regrid_maximum` and `regrid_direction`. In the model
  description, the grid names the other one (`moves_to`), and its provider says which cells go where (`Geometry.moves`)
  ([ADR 0098](docs/adr/0098-values-on-the-cells-of-another-grid.md)).
- The model description can say that a value over some hours is given as a snapshot at their end (`at_end_of_step`). AWI-ESM3's highest waves every 3 hours need it, and a note in the
  file says what the values are ([ADR 0099](docs/adr/0099-a-value-over-a-step-given-at-its-end.md)).
- `direction(sine, cosine)` makes a direction in degrees from the means of its sine and cosine.
- A grid provider of a plugin that reads no files of its own can say `takes_path = False`. A path for its grid in the run file is then refused.

What is fixed:

- A transport across latitudes, or an overturning, can be made from averages of inputs with different time steps:
  `across_latitudes(time_mean(a), time_mean(b))`. It was refused, and the message said that the grid has no paths.
- Two averages with different time steps can have inputs with the same mask that changes in time. Each reads the mask at its own steps.
  It was refused, and the message said that the mask doesn't fit the data.

What looks different:

- In the run record and in `diagnose`, a mask's variable that is read at other steps than the output's has the name of its stream, such as
  `snw@oifs_day`. No output of AWI-ESM3 has one.

## 0.14.0 (2027-01-01)

What you may have to change:

- A yearly snapshot is the state at the end of a year now, stamped at 00:00 on January 1 of the next year, as the official checker wants it.
  The file name has the year of the stamp ([ADR 0096](docs/adr/0096-the-state-at-the-end-of-a-year.md)). Before, mipwright counted that
  instant to the year it starts. If your plugin reads yearly snapshots, its reader has to stamp them there: another stamp is refused, and so is
  input without the state at the end of the last year. AWI-ESM3 had no such outputs before.

What is new:

- For AWI-ESM3, 16 more outputs of the atmosphere and the land. Daily and monthly: the dew point near the surface. Daily: the surface
  temperature, the extremes of the depth of the boundary layer, and cloud cover over land. Monthly: the depth of the boundary layer,
  the liquid water in clouds, ozone on model levels and in the column, CO2 on model and pressure levels, and over land the reflected
  sunlight and all the water. Every 6 hours and monthly: the highest hourly precipitation.
- For AWI-ESM3, 11 more outputs of the ocean. Every 3 hours: the surface temperature as a snapshot, and the river water. Daily: the
  freeboard of the sea ice and the mass of its salt. Monthly, south of 30 degrees south, as CMIP7 asks: all the dissolved and particulate
  carbon in the water column, and how much phosphorus, iron, silica and calcite is made in it.
- For AWI-ESM3, 2 more outputs of the land: the net flux of CO2 into it, monthly, and the share of crops, yearly.
- For AWI-ESM3, the melt water of icebergs, monthly.
- For AWI-ESM3, the mass of the CO2 in the atmosphere, monthly, for a run with prescribed CO2. The run file says which of CMIP's files with
  the CO2 of each year the run was given (`input.grids: {oifs_co2: ...}`).
- A recipe can have inputs with different time steps, if each is taken over time by itself: `time_mean(pr) - time_mean(prsn)`
  ([ADR 0097](docs/adr/0097-inputs-with-different-time-steps.md)).
- For AWI-ESM3, rain, monthly, every 6 hours and daily over land, and ozone on pressure levels, monthly.
- For AWI-ESM3, ozone near the surface, hourly and as the highest hourly mean of each day. It is that of the lowest model level, at about
  10 m, and the files say so.
- For AWI-ESM3, 4 more outputs of the land at the end of each year, for each land use type: its area, and the carbon in its plants, soil and
  products.

What is fixed:

- A derived input whose cells are in another order than those of the recipe's other inputs is refused. Before, the values of different
  places were put together, without an error, if the files had the same number of cells.

## 0.13.0 (2027-01-01)

What you may have to change:

- mipwright is tested with the CMIP7 vocabulary 2.5.13 and esgvoc 7.4.1 now. Run `mipwright versions install` once after the update. The
  tables are the same. A run file that names `vocabulary: 2.5.11` still works, with a note that it isn't the tested one.
- The time bounds of a mean have to join to the second. A gap or an overlap of up to 1 % of the step passed before, about 7 hours for a
  month. If `time.bounds` fails now, the reader gives wrong bounds.
- In a calendar without leap years (`noleap`, `365_day`), a month of 29 days, a year of 366 days and ten years with leap days are refused.
- On the atmosphere's model levels, one surface pressure for all months is refused, and so is a terrain height (`orog`) with time steps, as
  in CMIP's tables. Before, both were written without a word. Give `level_terms` a recipe with the steps that the table asks for.
- A plugin's grid provider that gives `cell_row` and `cell_in` must also give the coordinate `path_latitude`.
- The conformance kit's `check_reader` refuses a reader's data that has `lat` without `lon`. `factor_review` and `time_review` also list the
  inputs of `level_terms`.

What is new:

- A stream with `level_terms` can also hold the surface pressure that they need, and give outputs without model levels. Before, a plugin had to
  describe the same files as a second stream.

What is fixed:

- `overturning_by_density` refuses openings at other latitudes than those of the inflow's grid. Before, the values were wrong, without an
  error. AWI-ESM3 has the same latitudes on both grids, so its files are not affected.
- `across_latitudes`, `overturning`, `through_openings` and `overturning_by_density` refuse parts that are summed over different periods.
  Before, the period of the first part was taken for both.
- In Python, `time_mean` on data that has a surface pressure for its levels gives only the new time steps. Before, it put the old ones,
  without values, between them.
- `ds.mip.check` gives a report, and not an error, for model levels whose formula isn't complete.
- A grid that only says where its cells are gives a clear message in `across_latitudes`, and not a `KeyError`.
- For AWI-ESM3, the transports across latitudes and the overturning work with a `basin_mask.nc` that names the Mediterranean, Black, Baltic or
  Red Sea or Hudson Bay. Each counts to the ocean it opens to. Before, that ocean had no value at the latitudes where they meet, and the
  overturning by density counted the strait as an opening. A mask with only the five oceans, as for CORE3, gives the same files as before.
- An input in `micron` works. mipwright took it for an atomic mass and refused it.
- Units are read more like CF does: `W.m-2` is `W m-2`, and `ppb`, `ppbv`, `ppmv` and `pptv` are known. `ppt` is refused with the reason:
  it is parts per trillion in CF, and often parts per thousand for salinity.
- The run record and the messages write a year as `yr` and a degree as `degree`, which CF knows, and not as `a` and `deg`.

## 0.12.0 (2026-12-31)

What you may have to change:

- A plugin with its own operation called `at_pressure`, `take_snapshots` or `zonal_mean`: rename it. mipwright has these now.
- A yearly or ten-year recipe of your own that reads AWI-ESM3's `temp`, `tsl` or `mrsll`: name the monthly stream, as in `` `temp@fesom_mon` ``. They
  are also in a daily stream now, and mipwright refuses to choose.

What is new:

- `at_pressure(x, pressure=70000)` takes one pressure level, for outputs such as the temperature at 700 hPa. For AWI-ESM3, 2 more
  daily outputs use it: temperature at 700 hPa and vertical velocity at 500 hPa.
- For AWI-ESM3, 3 more daily outputs: temperature and liquid water in LPJ-GUESS's 15 soil layers, and the temperature of the ocean at
  20 bar, which is at 200 m.
- For AWI-ESM3, 5 more monthly outputs from LPJ-GUESS: the share of the cell that is crops, in all and of C3 and C4 plants, the share
  that is wetland, and the nitrogen in products.
- AWI-ESM3's `cli`, `clivi` and `clwvi` have a note in their `comment`: the falling snow is not in them. CMIP7 wants it there
  if the model's radiation sees it, and OpenIFS's does, but the model output doesn't have it. The numbers are the same as before.
- `zonal_mean(x)` is the mean around each circle of latitude of a regular grid. CMIP7 has 54 outputs with a value for each latitude, and
  a recipe can make them now if the model writes the 39 pressure levels that most of them need.
- `take_snapshots(x)` takes the 3- or 6-hourly snapshots from more frequent ones. For AWI-ESM3, 2 more outputs use it: the wind at
  10 m every 6 hours.
- For AWI-ESM3, 8 more outputs at one pressure. Daily: temperature at 850 hPa, height at 10, 500 and 1000 hPa, and the eastward wind
  at 10 hPa. Every 6 hours: height at 500, 700 and 925 hPa.

## 0.11.0 (2026-12-31)

What you may have to change:

- A plugin with its own operation called `region_sum` or `at_least`: rename it. mipwright has these now.

What is new:

- For AWI-ESM3, 21 more outputs. On model levels: temperature, humidity, wind and height every 6 hours, cloud cover and pressure
  daily. From LPJ-GUESS: carbon in leaves, roots and stems, the water that evaporates from leaves and soil and that plants
  transpire, the potential evaporation, and methane from wetlands.
- Sums over a hemisphere, or another region with known latitudes: `region_sum(x, area)` adds up the cells of the output's region. The
  region comes from the output's name, so the recipe can't contradict it.
- `at_least(x, limit=15, units="%")` is 1 where a field reaches a limit and 0 elsewhere, such as for the extent of the sea ice.
- For AWI-ESM3, 10 more outputs, five for each hemisphere: the area, extent and volume of the sea ice daily, and the mass of the snow on
  it daily and monthly.

## 0.10.0 (2026-12-30)

What you may have to change:

- If you installed another release of the CMOR tables than the one that comes with mipwright, install it again. mipwright needs two
  more files from it, for aerosol and atmospheric chemistry, and says so.

What is new:

- Means over ten years. `time_mean`, `time_max` and `time_min` also make outputs with the frequency `dec`. A decade is 1850 to 1859,
  1860 to 1869 and so on, and has to be complete. For a run whose years don't end with a decade, write these outputs with a
  run file of their own. mipwright can describe 11 more outputs, 1369 of 1969.
- The tables for aerosol and atmospheric chemistry, so all realms of the release come with mipwright. It can describe 252 more outputs,
  1621 of 1969. No plugin has recipes for them yet.
- An axis kind for a latitude without a longitude, and the basins as a list of names. mipwright can describe 67 more outputs, 1688 of 1969.
- For AWI-ESM3, nine ocean outputs every ten years: temperature, salinity, thickness, volume and mass in each layer
  (`thetao`, `so`, `thkcello`, `volcello`, `masscello`), the stress on the ocean (`tauuo`, `tauvo`), and its whole volume and mass
  (`volo`, `masso`).
- For AWI-ESM3, the monthly mass of the whole ocean (`masso`).
- Three operations for the depth of the ocean: `deepest_layer` for the value next to the sea floor, `depth_mean` for the mean over the
  whole depth or down to a depth that may be inside a layer, and `depth_integral` for the sum (ADR 0085). An output down to a depth
  (`d300m`) refuses a recipe with another one.
- For AWI-ESM3, 10 more outputs of the ocean: `tob`, `sob`, `thetaot`, `thetao` over the upper 300, 700 and 2000 m, `opottempmint`,
  `somint`, `difvho` and `difvso`.
- Transports across latitudes, for each ocean basin: the operation `across_latitudes` (ADR 0086). It follows the sides of the model's
  own cells, on paths that the grid provider makes (`Geometry.paths`). A basin has a value only where its path runs from coast to coast.
  The files have the grid label `g262`.
- For AWI-ESM3, the northward transport of heat and of salt (`hfbasin`, `sltbasin`), monthly. The folder of the mesh needs its
  `basin_mask.nc` for them.
- The overturning of the ocean, for each latitude, depth and basin: the operation `overturning` (ADR 0087). It sums the flow from the sea
  floor up, along the same paths.
- For AWI-ESM3, the monthly overturning (`msftm`) and the part of it due to the parameterized eddies (`msftmmpa`), on depth.
- A grid provider can give a field at the edges between the layers, such as the area there. It is on the dimension `level_edge` and goes
  with data at the edges (ADR 0088).
- For AWI-ESM3, the mass that moves upward in each layer (`wmo`), monthly, with the part of the eddies.
- An input that is made by a recipe of its own: `derived` in the model description (ADR 0089). It can come from another grid if it has no
  cells any more, such as a mean over all of them.
- The overturning in classes of density: the operations `overturning_by_density` and `through_openings`, and an axis kind for `rho`
  (ADR 0090). A grid provider can say where the basins are open to each other and where its cells are. mipwright can describe 2 more
  outputs, 1690 of 1969.
- For AWI-ESM3, `msftm` and `msftmmpa` on density, monthly. The folder of the nodes' mesh needs its `basin_mask.nc` for them.
- For AWI-ESM3, 7 more outputs of the ocean: the monthly mean temperature and salinity of the whole surface (`tos`, `sos`), weighted by
  the open water; the flux of heat and of fresh water every 3 hours (`hfds`, `wfo`); the daily salinity in each layer (`so`); and
  yearly the volume of each layer (`volcello`) and the sunlight that stays in it (`rsdoabsorb`).

What is fixed:

- A recipe with `weighted_depth_mean` down to another depth than the output's was accepted for an output such as `d300m`. It is
  refused now, as with `depth_mean`. No recipe for AWI-ESM3 had this mistake.
- `mipwright run` ended with an error, after it had written every output, if a recipe for the area or the volume of the cells was on a
  grid whose label isn't in CMIP7's vocabulary.

## 0.9.1 (2026-12-30)

Nothing you have to change.

What is new:

- Values at the edges between the atmosphere's model levels (`alevhalf`), such as the mass flux of convection and the
  radiation between the levels. mipwright can describe 29 more outputs, 1358 of 1969. A model that has such output
  names the coordinate in its grid's `levels`, and its reader marks the data with `level_at: edges`. AWI-ESM3's files have none.
- For AWI-ESM3, the pressure at these edges (`phalf`), daily and monthly, made from the surface pressure and OpenIFS's
  coefficients. Only these two outputs need a new line in the run file: where the table of the coefficients is, once more, as
  `oifs_edges` in `input.grids`.
- In a recipe, a field of the grid, such as the area of the cells, may stand outside `time_mean`: `cell_area * time_mean(x)`.
- For AWI-ESM3, a note in the files of the nitrogen in plants (`nVeg`): the nitrogen that grasses and crops store is in the sum
  twice, so it is somewhat too high where they grow. The model's output doesn't have the store on its own, so it can't be
  taken out. The values are the same as before.

## 0.9.0 (2026-12-30)

What you may have to change:

- For AWI-ESM3, the monthly temperature of the snow on land (`tsn`) is no longer written. CMIP asks for the mean over the whole
  depth of the snow, and OpenIFS writes only the temperature of the uppermost of its five layers. Don't use the `tsn` files
  that 0.8.0 made, and take `landIce.tsn.tavg-u-hxy-lnd.mon.glb` out of your run file if it is there. The daily `ts` over land
  is this uppermost layer, and stays.

What is new:

- For AWI-ESM3, more notes in the files: that `tossq`, `sossq`, `zossq` and `mlotstsq` are made from daily means, that `mrso`
  is from another soil than `mrsll` and `tsl`, and that `friver` also has the ice that glaciers lose to the ocean.
- For AWI-ESM3, 4 more outputs of LPJ-GUESS: the leaf area (`lai`), daily and monthly, and the monthly carbon in litter, in
  all (`cLitter`) and above the ground (`cLitterSurf`). Both are without coarse woody debris, which has its own output,
  `cLitterCwd`. The monthly leaf area is the mean of the daily one, as in AWI's files.
- For AWI-ESM3, 14 monthly outputs of LPJ-GUESS for nitrogen: in the plants (`nVeg`) and their leaves, roots, stems and other
  parts, in litter, soil and coarse woody debris, as ammonium and nitrate, and in all of them together (`nLand`). `nVeg` and
  `nLand` are added up from their parts, not taken from the model's own tables, so they include the plants' store and count
  the crops once. Dead leaves of crops are in two of the parts, so they still count twice. `nLitter` and `nLitterSurf` are
  without coarse woody debris.
- For AWI-ESM3, 13 monthly nitrogen fluxes of LPJ-GUESS: deposition (`fNdep`), fixation (`fBNF`), fertiliser (`fNfert`), net
  mineralisation (`fNnetmin`), from the plants to the litter (`fNVegLitter`), leaching (`fNleach`, `fNLandToOcean`) and gases
  (`fNgas`, `fNgasFire`, `fNgasNonFire`, `fN2O`, `fNOx`). `fNloss` is the sum of gases and leaching, as CMIP describes it; the
  model's own table also has harvest and land use change. `fNLandToOcean` is what is leached, since the model has no rivers.
  Leached nitrogen is mineral and organic; the model doesn't write them apart.
- For AWI-ESM3, the monthly melting of the snow on sea ice (`snm`). Melting is below zero, as CMIP7's description says
  ("always negative or zero"): over sea ice `snm` is a change of the snow's mass. On land, `snm` is positive.
- For AWI-ESM3, 7 more outputs of the sea ice: the heat it takes to melt the snow on it (`sisnhc`) and the sunlight on it
  (`rsds`), daily and monthly, and monthly its freeboard (`sifb`), the salt in it (`sisaltmass`) and the sublimation of the snow
  (`sbl`), which is below zero, as the melting is. `sisnhc` is per area of the whole cell, as CMIP describes it. `rsds` is on the
  atmosphere's grid.
- For AWI-ESM3, the monthly iron that comes into the ocean from dust and from the sediment (`fsfe`), and the square of the
  buoyancy frequency (`obvfsq`). FESOM has the frequency at the edges of the layers; the output is the mean of the two edges.
- For AWI-ESM3, 26 more outputs of the ocean's biogeochemistry. Monthly: nitrate (`no3`), phosphate (`po4`), oxygen at saturation
  (`o2sat`), grazing (`graz`), the difference in the partial pressure of oxygen between water and air (`dpo2`), what sinks to the sea
  floor (`expcob`, `expcalcob`, `expnob`, `exppob`, `expsiob`, `expfeob`, `froc`, `fric`, `frn`, `frfe`), and calcite, chlorophyll,
  nitrate, oxygen, phytoplankton and silicon at the surface. Daily: `co3satarag` and `phynano` at the surface, `expcob`, `o2min` and
  `intpoc`. REcoM has no phosphorus and no iron in particles, so `po4`, `exppob`, `expfeob` and a part of `frfe` are made from nitrogen
  with the model's fixed ratios. `froc`, `fric` and `frn` are all that reaches the floor, without what the sediment gives back later.
  Notes in these files say so.
- A new operation, `at_depth(x, depth=100)`, takes the value at a depth in metres. Between two levels it is linear in depth. For an
  output at a depth, a recipe with another one is refused.
- A model description can say that a variable's value at the sea floor isn't one:
  [`missing_at_floor`](https://siligam.github.io/mipwright/reference/model-description/#missing_at_floor). The run sets it to missing.
- For AWI-ESM3, 14 more outputs of the ocean's biogeochemistry, with both of these. Monthly: the carbon and the calcite that sink
  (`expc`, `expcalc`) in each layer, at 100 m and at 1000 m, and nitrogen and silica (`epn`, `epsi`) at 100 m. Daily at 20.2 bar, which is
  at a depth of 200 m: `chl`, `co3`, `co3satarag`, `o2`, `ph` and `phyc`. REcoM writes 0 for what sinks at the sea floor, so `expc` and
  `expcalc` are missing in the deepest layer. Notes in the files say so.
- A new operation, `weighted_depth_mean(x, weight, thickness, depth=100)`, takes the mean from the surface down to a depth, where each
  layer counts by a weight times its thickness.
- For AWI-ESM3, 2 more monthly outputs with it: how much nitrogen (`limndiat`) and iron (`limfediat`) limit the growth of diatoms, in
  the upper 100 m and weighted by the diatoms' carbon. They are made from monthly means, so they are approximate. A run warns about
  that, and a note in the files says so.
- For AWI-ESM3, 8 more fixed outputs. From FESOM's mesh: the depth of the sea floor (`deptho`), the share of sea (`sftof`) and of
  floating ice shelves (`sftflf`), and the ocean each cell is in (`basin`), if the mesh has a `basin_mask.nc`. From OpenIFS: the height
  of the surface (`orog`) and the share of land (`sftlf`); the run file says which files they are in (`input.grids`, `oifs_height` and
  `oifs_land_share`). The cells' area for the rivers (`areacellr`) is that of the atmosphere's cells. And from LPJ-GUESS the thickness
  of its 15 soil layers (`slthick`), which `tsl` and `mrsll` are on (`input.grids`, `lpj_guess_soil`). Notes in the files say
  what isn't obvious, such as that `orog` isn't 0 over the ocean and that `basin` has the five oceans only.
- An output whose numbers stand for something, such as `basin`, is written in whole numbers, with what each means in `flag_values` and
  `flag_meanings`. A recipe that gives decimal numbers for it is refused.
- A plugin's operation can ask for the bounds of the layers (`layer_bounds=True`).
- A model description can have [notes](https://siligam.github.io/mipwright/plugin/model/#a-note-for-users-of-the-file) for its
  outputs. A note is added to the file's `comment`, after CMIP's description, and its reason goes into the run record. The first one
  explains the signs of `snm` and `sbl` over sea ice.
- AWI-ESM3's reader for LPJ-GUESS also reads tables with a value for each day.

## 0.8.0 (2026-12-29)

What you may have to change:

- A name that is twice in the recipes, the run file or the model description is refused now, with its lines. Before, the
  last one was used and nothing said so. Delete the one you don't want. If your model package has a `recipes()` for its
  tests, it can refuse them too: [the plugin guide](https://siligam.github.io/mipwright/plugin/package/#the-two-functions)
  shows how.
- Fluxes no longer have the attribute `positive` in the file. CF has it for vertical coordinates only, and CMOR doesn't
  write it for CMIP7 either. The values are the same, so you don't have to write files again for this. `explain` and
  `run` still show the direction.
- Coordinates and their bounds are checked against the data type in CMIP's table, nearly always `double`. What mipwright
  writes has it already. Only an axis kind of your own can fail this: let it write float64.
- For AWI-ESM3, files of different years that don't agree are refused: other units, time method, cells, corners or
  levels in one of them. Before, those of the first file were used for all years and nothing said so. If you have a
  reader of your own, `same_in_every_file` from `mipwright.model` does the same for it.
- An output without a single value fails now. Before, `run` said `ok`. `run --missing` doesn't keep such a file from an
  earlier run either: find out why it is empty, and remove it.
- For AWI-ESM3, `areacella` on OpenIFS's native grid (g235) and the outputs of LPJ-GUESS had cells up to 0.000015 degrees
  off those of the other outputs on that grid. Now they are the same, and the areas differ by up to 0.003 % from before.
  Write these files again if you compare or join cells by their exact coordinates.
- A recipe that hands a mass fraction (`kg kg-1`) to an output that CMIP wants as a mole fraction (`mol mol-1`), or the
  other way round, is refused if it has no factor. Before, the values were written as they were, for CO2 1.5 times too
  high. Multiply by the molar masses:
  [When you need a factor](https://siligam.github.io/mipwright/using/recipes/#when-you-need-a-factor).

What is new:

- For AWI-ESM3, the vertical velocity of the ocean (`wo`) also as daily means.
- For AWI-ESM3, 17 more monthly outputs of the ocean's biogeochemistry: oxygen, pH, alkalinity, silicon, dissolved and
  detrital organic carbon, calcite, diatoms, zooplankton in all and in three groups, the production of diatoms and of small
  phytoplankton, and the partial pressure of CO2 in the surface water and its difference to the air.
- For AWI-ESM3, 5 daily outputs of the ocean's surface: temperature, salinity, both velocities and the mixed layer depth.
- For AWI-ESM3, 17 more outputs of the land and its snow, from OpenIFS. Daily: evaporation, runoff, soil moisture, all the
  water on land, the mass of snow and its melting. Every 3 hours: runoff, soil moisture and the net radiation at the
  surface. Monthly: soil moisture in the uppermost 10 cm, melting snow and sunlight on the land.
- `time_change(x)` in a recipe: each time step less the one before it. The first step of a run is compared with the last
  one of the year before, if its file is there. See
  [Recipes](https://siligam.github.io/mipwright/reference/recipes/#time_changex). For AWI-ESM3 it makes the daily change
  of the water in the soil, in the snow and on leaves.
- `weighted_time_mean(x, weight)` in a recipe: a mean over time in which each step counts by a second field, such as the
  velocity of the ice by the ice of each day. See
  [Recipes](https://siligam.github.io/mipwright/reference/recipes/#weighted_time_meanx-weight).
- A mask in the model description can change in time, with `changes: true`: values only where there is snow on that day,
  for example. See
  [A mask that changes in time](https://siligam.github.io/mipwright/plugin/model/#a-mask-that-changes-in-time). For AWI-ESM3
  it makes the daily temperature of the snow (`ts` over land) and the monthly sublimation of snow and ice (`sbl`).
- A variable in the model description can have a value outside such a mask, with `outside`: the area of the snow is 0 where
  there is none. It can then go into a `time_mean`. See
  [A mask that changes in time](https://siligam.github.io/mipwright/plugin/model/#a-mask-that-changes-in-time).
- `weighted_time_mean` takes a field that is missing outside such a mask, if its weight is 0 there. The mask is made from each
  day's snow, also for a monthly output. For AWI-ESM3 it makes the monthly temperature of the snow on land (`tsn`), weighted by its mass.
  Both `tsn` and the daily `ts` over land are made from OpenIFS's temperature of the snow layer. Whether that is the right
  field for both is an open question to the model's developers, so these two recipes may change.
- For AWI-ESM3, 27 more outputs of the sea ice. Daily: thickness, velocity, temperature at the surface, the snow on it, and
  the fraction on the atmosphere's grid. Monthly: this fraction, the thickness, velocity and temperature, all three weighted
  by the ice of each day, the depth of the snow where there is some, the volume and the mass of the ice, the mass of the snow, and what changes them: freezing and
  melting, each in all and by where it happens, and movement.
- In a recipe, 0 divided by 0 is missing, now without numpy's warning. Any other number divided by 0 is infinite as before.
- `mipwright run` [warns](https://siligam.github.io/mipwright/using/running/#look-at-the-values) if a time step has no
  value, or an infinite one, and says which is the first.
- `diagnose` and `run` warn if the years go beyond the experiment: `esm-hist` goes from 1850 to 2021. The files are
  written all the same. The [run file page](https://siligam.github.io/mipwright/using/run-file/#the-span) says more.
- Depths and model levels in float32 are read by their decimals, as latitudes and longitudes are: 0.45, not
  0.44999998807907104. If you have a reader or a grid provider of your own, `as_float64` from `mipwright.canonical` does
  this.

## 0.7.0 (2026-12-28)

What you may have to change:

- For AWI-ESM3: some new outputs need a line in the run file, in
  [`input.grids`](https://siligam.github.io/mipwright/reference/run-file/#input). Without it only these outputs are refused.
    - `core3_triangles`, the FESOM mesh a second time: `ocean.tauuo`, `ocean.tauvo` and the area of the triangles.
    - `oifs_regular_cells`, any OpenIFS file on the regular grid: `atmos.areacella` on that grid.
    - `lpj_guess`, any OpenIFS file on the native grid, which the outputs of LPJ-GUESS need already: `atmos.areacella`.
- If your code imports `mipwright.spec.tables`, `mipwright.spec.vocab`, or `Identity` from `mipwright.write`: they are in
  `mipwright.mips.cmip7` and `mipwright.mip` now. They were never on the
  [Python page](https://siligam.github.io/mipwright/reference/python/), so most plugins have nothing to do.

What is new:

- One output can be written on several grids: the name of the grid follows the output's name in the recipes, as in
  [`ocean.areacello.ti-u-hxy-u.fx.glb@triangles`](https://siligam.github.io/mipwright/reference/recipes/#one-output-on-several-grids).
  Recipes without it stay as they are. The run record says which grid of the model description it was.
- [`layer_mean`](https://siligam.github.io/mipwright/reference/recipes/#layer_meanx) in a recipe brings values from the edges of
  the ocean's layers into the layers. A reader marks such values with `level_at: edges`. For AWI-ESM3 this gives the vertical
  velocity (`wo`).
- [`mipwright run`](https://siligam.github.io/mipwright/using/running/#are-the-cell-areas-there) says at the end which cell
  areas and volumes the files name that you haven't written yet, and which recipe writes them.
- Where CMIP7 leaves the cells to the model, as for the velocity of sea ice, a file has no `cell_measures` now. Before, it
  had the placeholder `--MODEL`.
- For AWI-ESM3, the area of the cells on every grid that has outputs: `areacella` on OpenIFS's native and regular grids,
  and `areacello` on the triangles of FESOM's mesh too.
- For AWI-ESM3, the stress on the ocean (`tauuo`, `tauvo`), monthly and every 3 hours, on the triangles of FESOM's mesh.
- All that CMIP7 decides, such as names, tables, vocabulary, attributes and paths, is in one place, the MIP profile, so that
  a later CMIP era doesn't touch the rest. The files stay the same. The run record says `"era": "cmip7"`, and a run file can
  say it too, with [`cmip.era`](https://siligam.github.io/mipwright/reference/run-file/#cmip).

## 0.6.0 (2026-12-28)

What you may have to change:

- AWI-ESM3's monthly `rsut` is now on OpenIFS's native grid (`g235`), like the rest of the radiation and as AWI publishes it.
  Before, it was on the regular one (`g271`). The files get another name, and mipwright leaves the old ones where they are.
- In a recipe with several inputs, one without cells next to one with cells is refused now, unless the model
  description says `one_number_for`. Before, it passed.
- For plugin authors: `mask` in a model description now needs a mask of that name on the grid
  ([`masks`](https://siligam.github.io/mipwright/reference/model-description/#masks)). Before, every run refused such a
  variable. A reader no longer gives `mask_<name>`.
- If you installed another release of the CMIP7 tables than the one that comes with mipwright, install it again with
  `mipwright versions install <tag>`. mipwright calls it damaged, because it has no tables for land, land ice and formula terms.

What is new:

- Means and sums that the model has already made, such as the sea-ice area of a hemisphere. The model description says
  for which region they are, with [`one_number_for`](https://siligam.github.io/mipwright/reference/model-description/#variables),
  and an output for another region is refused. Outputs for `nh` and `sh` can be written this way.
- AWI-ESM3: 37 more monthly outputs of the atmosphere: precipitation, evaporation, pressure, surface temperature, wind and
  wind stress, clouds and water vapour, heat fluxes, radiation with and without clouds, and wind, humidity and height on
  19 pressure levels. Most are on OpenIFS's native grid, the others on the regular one.
- Daily maxima and minima from means, where that is right: if a stream says with
  [`time_step`](https://siligam.github.io/mipwright/reference/model-description/#streams) that each mean is a single time step of
  the model, and for the maximum of `pr`, which CMIP7 wants from hourly means. With `time_step`, the warning about averages
  before `wind_speed` and the like also goes by the model's real step, not by an hour.
- AWI-ESM3: the daily maximum and minimum of `hurs`, and the daily maximum of `pr`.
- AWI-ESM3: 35 daily outputs of the atmosphere: the same as the monthly ones, without surface temperature, wind stress,
  evaporation and the net radiation at the top, and with near-surface and upper-air temperature.
- AWI-ESM3: 17 monthly outputs of the ocean: temperature, salinity, horizontal velocity, SF6 and volume in each layer;
  temperature and salinity at the surface, the mixed layer depth, and the squares of these and of the sea surface height;
  and the fluxes of heat, fresh water, river water and salt into the ocean.
- AWI-ESM3: FESOM's mean ocean temperature and salinity, ocean volume, and the area, extent and volume of sea ice in each
  hemisphere.
- AWI-ESM3: monthly runoff (`mrro`, `mrros`), soil moisture (`mrso`) and snow (`snw`) on land, from OpenIFS.
- AWI-ESM3: 27 monthly outputs of LPJ-GUESS, from its text files: the temperature and the liquid water of each soil layer; carbon in vegetation, soil and its pools, litter and wood products,
  primary production, respiration, carbon from fires, and the net exchange with the atmosphere. Five of
  them are for each land use type: its area, primary production, gross and net, and the respiration of plants and soil. The run
  file has to say where to find the cells of the grid: `input.grids`, `lpj_guess`, any OpenIFS file on the native grid.
- The CMIP7 tables for land and land ice. mipwright knows every axis for 320 of their 415 outputs. Most of the others need
  a cut to Antarctica or Greenland.
- Outputs on the layers of the soil, such as `tsl`. A reader gives them as depth levels with their bounds, as for the ocean.
- Outputs with a list of names, such as `gppLut` for four land use types: also those for vegetation types and soil pools. A
  reader gives the names in the new canonical dimension
  [`category`](https://siligam.github.io/mipwright/reference/canonical-form/#dimensions), and they are matched by name.
- Outputs on the atmosphere's model levels, such as `ta` on `alevel`, written with the formula of the levels and its terms.
  mipwright knows five of CMIP7's formulas. The one used so far with a real model is `p = ap + b*ps`.
- AWI-ESM3: monthly temperature, humidity, cloud cover, cloud water and cloud ice on OpenIFS's 91 levels. The run file has
  to say where the table of the levels is: `input.grids`, `oifs_levels`, the file `vtable_L91` of the model's input.
- AWI-ESM3: a run with files from before and after the year 2262 is written now. Before, it stopped with an error about
  `DatetimeGregorian`, and so did snapshots from 2262 on. In Python, `Workbench` therefore
  shows AWI-ESM3's times as `datetime64[us]`, not `datetime64[ns]`.
- `run` warns if an output is for land, sea or ice only, but every cell of a global grid has a value
  ([Look at the values](https://siligam.github.io/mipwright/using/running/#look-at-the-values)).
- A land mask from the model description, for models that write 0 over the sea. The grid says what the mask is made from,
  the variable names it, and the run sets the other cells to missing
  ([A mask for land or sea](https://siligam.github.io/mipwright/plugin/model/#a-mask-for-land-or-sea)).
- A `variant_label`, also the parent's, that ends with a line break or has digits other than 0 to 9 is refused, and so is
  an `output.version` with such digits. Before, they got into folder names, file names or attributes.
- For plugin authors: a recipe and a mask can name the stream of any variable (`` `slt@static` ``), also of one that is in a
  single stream. Before, that was refused.
- For plugin authors: `sign_review` also lists outputs where only the standard name says which way is positive, such as `wfo`
  (`water_flux_into_sea_water`) and `mlotst`. Before, it listed those with `positive` in CMIP's table.
- For plugin authors: a grid provider can give the terms of a level's formula, `level_term_<name>`
  ([canonical form](https://siligam.github.io/mipwright/reference/canonical-form/#levels-with-a-formula)), and a stream has a
  recipe for each field in it, such as the surface pressure, in
  [`level_terms`](https://siligam.github.io/mipwright/reference/model-description/#streams).
- For plugin authors: a stream in the model description can name its own
  [`reader`](https://siligam.github.io/mipwright/reference/model-description/#streams), for a part of the model that writes
  its files in another way than the rest.
- For plugin authors: a stream can say what the land use types, soil pools and the like in its files are in CMIP's names, with
  [`categories`](https://siligam.github.io/mipwright/reference/model-description/#streams).

## 0.5.0 (2026-12-26)

What you may have to change:

- A grid with another number of cells than its CMIP7 label is registered with is refused when it is read. Before,
  a wrong but registered `label` went into the files. Correct `label` in the model description;
  `mipwright grids --cells N` finds the right one. See
  [When mipwright says no](https://siligam.github.io/mipwright/using/refusals/#a-grid-with-another-number-of-cells-than-its-label).
- A global grid whose latitudes and longitudes are in radians is refused when it is read. Before, a mesh in
  radians was written as if it were in degrees. The plugin's reader has to convert them. The conformance kit now
  reports this under `canonical` instead of `coordinates`.
- An output that is one number for the globe, such as `ocean.thetao.tavg-u-hm-sea.mon.glb`, has the grid label `g010` in
  its path, file name and attributes. Before, it had the label of the model's grid, which CMIP7's checker advises
  against. A script that looks for such a file needs the new name.
- A plugin's test that sends a small made-up grid under a real label through `diagnose` or `run` is refused now. The
  conformance kit doesn't count the cells.
- Code that imports from `mipwright.run`: much of it has moved to other modules, such as `model_description` to
  `mipwright.stages`. It is internal. [The Python page](https://siligam.github.io/mipwright/reference/python/) lists
  what a plugin can build on.

What is new:

- Experimental: make an output [step by step in Python](https://siligam.github.io/mipwright/using/python/), for
  example in a notebook. `Workbench` reads a model's files and evaluates recipes, `ds.mip.check` says what a dataset still
  lacks for an output, and `ds.mip.view` shows it as CMIP wants it. Files are still written by `mipwright run` only.
- Two pages for people who write a plugin:
  [Before you write: look at the output](https://siligam.github.io/mipwright/plugin/output/) and
  [When mipwright changes](https://siligam.github.io/mipwright/plugin/versions/). The guide also says
  [where a plugin lives, and who looks after it](https://siligam.github.io/mipwright/plugin/#where-it-lives-and-who-looks-after-it).
- The page "Files and records" is now four: [Running](https://siligam.github.io/mipwright/using/running/),
  [Following a run](https://siligam.github.io/mipwright/using/following/),
  [Comparing outputs](https://siligam.github.io/mipwright/using/comparing/) and
  [The run record](https://siligam.github.io/mipwright/using/records/). Links to a section of the old page may need
  changing.
- The [Status](https://siligam.github.io/mipwright/status/) page says how far the outputs have been tried:
  described, or also written from real output and checked.

## 0.4.0 (2026-12-25)

What you may have to change:

- Options have to be written in full. `mipwright run --miss` was taken for `--missing` before, and is refused now.
- Mistakes are found earlier: units that can't be read in a model description, `true` or `None` in a recipe, `true`
  as a year or month, and an `output.version` that is no date, such as `v20261322`.
- The conformance kit also checks that each grid provider is one and has the name it is registered under. It accepts
  `units_source: file` without a note, and says when the data has no time steps.

What is new:

- `mipwright watch run.yaml` shows the status on a full screen and keeps it up to date while a run goes on. It
  needs Textual, which `mipwright[tui]` installs.
- `mipwright status` and `mipwright run --missing` notice an input file that was replaced by one with an older
  date, as `rsync -a` and `cp -p` do it. The run record now has the size and date of each input file and each file
  of the grid (`input_files`), and the message gives both, before and now.
- `mipwright compare` names the input files that differ between the two versions.
- `mipwright status` still shows why an output failed, or that its file is gone, if a later run was stopped or killed
  before it got to that output.
- `mipwright status` and `mipwright run --missing` are faster when many outputs are there already.
- The help is easier to read, and a mistyped command or option gets a suggestion. `mipwright` alone shows the help
  and is no error any more.
- An output with more than 4.3 GB in one time step is refused with a message that says so.

What is fixed:

- Of several pressure levels within 1 Pa of a requested one, mipwright took the first in the file. It takes
  the nearest now, and refuses two that are equally close. This only matters for levels up to 2 Pa apart, high in
  the atmosphere.
- Snapshots missing at the end of a run weren't noticed if the file also had one at the very end, such as
  1851-01-01 00:00 for a run over 1850.
- A longitude just below zero, such as -1e-14, was written as 360 instead of 0.

## 0.3.0 (2026-12-25)

What you may have to change:

- `mipwright run --jobs N` can need more memory than before, since the largest files are now written at the same
  time. Use `--jobs auto`, or give a limit with `--memory`.
- `mipwright status` prints a short report, and the totals are its last line instead of the first. A script that
  reads the lines of single outputs needs `--all`, or better `--json`, which only has more keys now.

What is new:

- `mipwright run --jobs auto` writes as many files at a time as there are cores and memory for. It respects
  what a Slurm job or a container gives it. The default is still one file at a time.
- `--memory 40G` limits the memory of all files being written together, with `auto` or a number.
- `mipwright diagnose` takes `--jobs` and `--memory` too, and looks at several outputs at a time. The report
  is the same.
- With `--jobs` over 1, a file whose process was killed is tried once more at the end, alone.
- `mipwright run --jobs N` is faster when a few outputs are much larger than the others: it writes the largest
  files first, and the files of one output side by side.
- `mipwright status` is faster with many outputs.
- `mipwright status` counts the outputs by realm and frequency, says a reason that many of them share once, and
  when the last run was. `mipwright status run.yaml tas`, `--state failed,missing` and `--all` list single outputs
  with the size of their files and the time these took.
- `mipwright status b*/run.yaml` takes several run files: a line for each, and the totals of all.
- `mipwright status` sees that a run was killed, if it ran on the same computer; what it was writing is `failed`
  then, not `running`. For another computer it names the Slurm job and the process to look for. The history of a
  run has both.
- With `--jobs` over 1, every output is prepared before anything is written, so one that can't work fails early.
- `mipwright crosscheck FOLDER` checks related outputs against each other: a monthly mean has to be the mean of its
  daily values, a region a piece of the globe, a maximum not below the mean. It works on any folder with CMIP7
  files, also from other tools.
- The history of a run says for each file how much was read and written, how long it took and how much memory
  it needed.

## 0.2.1 (2026-12-24)

What you may have to change: nothing.

What is corrected:

- `mipwright status` called an output out of date if its files were written by separate runs, one for each
  year for example, although `run --missing` over all the years kept them. It says `done` now.

## 0.2.0 (2026-12-24)

What you may have to change:

- Your run file and recipes: nothing.
- A script that reads `mipwright status --json` or the history of runs: `files` (a list) replaces `file`. In
  Python, `Outcome` and `OutputStatus` have `files` too.
- A script that expects one file per output: an output of more than 8 GB, uncompressed, is now several files.
- A plugin with its own operation called `global_mean`, `time_max` or `time_min`: rename it. mipwright has
  operations with these names now, and refuses a second one.

What is new:

- `mipwright explain <branded name>` shows what CMIP asks for in one output: units, cell methods, sign and
  description. With a run file it adds your recipe and every variable of the model. It doesn't suggest a recipe.
- The conformance kit has `definition_review(model, recipes)`: every recipe beside CMIP's description, for
  someone who knows the model to read.
- `mipwright record <file>` shows the run record of a file, even if the file was copied or renamed. It also takes a
  `tracking_id`.
- The run record has the file's `tracking_id`, so it can be matched to a file that was copied or renamed. Files
  written before have no ID in their record, and `run --missing` still keeps them.
- `mipwright compare` says which outputs differ between two versions, and by how much.
- A new operation for recipes, `global_mean(x, area)`. `ssh - global_mean(ssh, cell_area)` gives `zos` the
  global mean of zero that CMIP7 wants.
- New operations `time_max(x)` and `time_min(x)`: the maximum or minimum of a month from hourly or daily ones.
  The input has to hold maxima or minima already.
- Monthly means of daily maxima and minima can be written: `tas` (`tmaxavg`, `tminavg`) and `sfcWind`
  (`tmaxavg`). The recipe is `time_mean(tasmax)`, from daily maxima.
- An output of more than 8 GB, uncompressed, is written as several files, cut between years. Before, it was one
  file, or was refused when it was far too long. `run --missing` goes on after the last finished file.
- A run made longer keeps the files of the shorter one with `run --missing`, where an output is several files
  and their years stay the same.
- `mipwright run` prints a line when each output is finished: how many are, whether it worked, and how long it
  took. Before, a failure was only shown at the end. In Python, `run(..., finished=...)` gets the same.
- `mipwright status` has a new state, `running`, for an output a run is working on. It is also in `--json`, and
  the history of runs has it as a `status`.
- `mipwright diagnose --json` lists every file a run would write, as `would_write` of each output.
- The [Python reference](https://siligam.github.io/mipwright/reference/python/#helpers) lists every name a plugin
  can import. Some that the AWI-ESM3 example uses were missing.

## 0.1.0 (2026-12-23)

The first version with a number. It writes CMIP7 files and is tested with the tables
DR-1.2.2.6-v1.0.1 and the vocabulary 2.5.11.

What is there:

- `mipwright diagnose` tries every stage on the real files and reports every problem in one pass.
- `mipwright run` writes the files and a record of how each was made: the inputs, the recipe, the
  checks, the code, and the output's mean, minimum and maximum.
- `mipwright run --missing` continues a run that stopped, and `--jobs` writes several outputs at a
  time.
- `mipwright status` says which outputs are done, out of date, failed or missing.
- `mipwright grids` finds the registered label of a grid, and `mipwright versions` installs the
  vocabulary and the tables.
- Models come as plugins. The example is AWI-ESM3, with 113 outputs written from its real output.

What is missing is on the [status page](https://siligam.github.io/mipwright/status/).

If you used mipwright before it had a version number:

- Remove `nominal_resolution` from `identity` in your run files. It belongs to each grid in the
  model description now, and a run file that still has it is refused. If you have a
  plugin, add it to each of its grids.
- Two files with some of the same years can't be in one output version any more.
