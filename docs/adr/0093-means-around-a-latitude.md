# 93. Means around a circle of latitude

Status: proposed, 2026-12-31

Context: CMIP7 has 54 outputs with a value for each latitude and no longitude (`hy` in the branded name): temperature, wind, height and
gases on 39 pressure levels, and what waves and eddies carry. mipwright has had the axis since the transports (ADR 86), but no operation to
make the mean, so no recipe could fill one.

Decision: a new operation, `zonal_mean(x)`. It averages over the longitudes of a regular grid and keeps its latitudes.

- **A regular grid only, once around the globe in equal steps.** Then all cells of a row have the same area, and the mean needs no weights.
  A region, unequal steps, or a first column that is there twice are refused, because the plain mean would be wrong.
- **A missing value is left out**, as CMIP7's "mean where air" asks. Values below the ground are taken out first, with `above_surface` (ADR 25).
  A row without any value is missing.
- **It is linear**, so it doesn't matter whether time or longitude is averaged first, if nothing is missing. For levels that are below the
  ground at times, average around the latitude first: `time_mean(zonal_mean(x))`. A month's mean of a cell needs all its steps.
- **An eddy flux needs no operation of its own.** It is `zonal_mean(v * t) - zonal_mean(v) * zonal_mean(t)`.
- **The grid label stays that of the model's grid.** The only label for such rows in the vocabulary is `g239`, with 180 bands of one degree, and a
  model has other rows. The official checker permits the label of the grid that the mean is made from. It recommends to register one for
  the rows, and says so for each file. That is up to the people who register grids.

Rejected:

- Lists of cells. On a triangular mesh there are no rows, and a mean over bands needs a choice of bands and of what to do with cells that
  lie in two of them. OpenIFS's own grid has rows, but nothing in the canonical form says so. AWI-ESM3 also writes its pressure levels on a regular
  grid, so nothing needs it now.
- Weights from the bounds of the longitudes. No grid we have seen needs them.
- A mean that the model has made itself. A reader could bring `lat` alone, but the checks of the grid expect cells. That is another decision, when
  a model has one.

Consequences: AWI-ESM3 gets no new output. It writes 19 pressure levels, and CMIP7 wants 39. The tests use a made-up file with all of
them. On a year of AWI-ESM3's monthly temperature on its 19 levels, the operation gives the same as numpy.
