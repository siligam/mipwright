"""The CO2, CH4, N2O and CFC-12 that OpenIFS's radiation was given: as means over all the air, and
on the model's levels.

With CMIP's greenhouse gases prescribed, the radiation has two things for each gas. The model writes
out neither, so they are worked out here again, for each month.

**What the gas has at the surface** is from CMIP's forcing file, which has one number for each year.
OpenIFS makes one for each month from them: the number of a year is that of the turn from June to
July, and the month m, counted from there, gets m twelfths of the way to the next year's: July 1,
December 6, June 12 (``ece_cmip_ghg.F90``). That is the ``openifs_gases`` grid provider, which reads
the file, and the reader of the same name.

**How much less there is higher up** is from a climatology by latitude, height and month, which
comes with OpenIFS. The model scales it so that its mean at the surface over the year is CMIP's
number (``NGHGRAD = 16`` in ``suecrad.F90``, ``yomclim.F90``, ``upd_ghgclim.F90``), and puts it on
its own levels so that no gas is lost (``radghg.F90``). So what is in a column depends only on the
latitude, the month and the pressure at the surface, and the levels aren't needed. Between the
middles of two months the model goes from one to the other in a straight line; here is the mean of
that over the month. That is the ``openifs_gas_climatology`` provider and reader.

**What is in each layer** is the same sum from the top, taken at the two edges of the layer: what
lies between them, by the air between them (``radghg.F90``). The edges move with the pressure at the
surface; here they are those of its mean over the month. That is the ``openifs_gas_levels`` provider
and reader. It needs the table of the levels too, so its ``path`` is the folder that has both files.

The files are the grids' ``path`` in the run file. Only who set up the run knows CMIP's: a run
that works out its CO2 by itself (``esm-hist``) has none for it, and a run that holds one year
(``piControl``) or changes the numbers (``1pctCO2``) doesn't follow the file, which isn't done here.
CFC-11 isn't here: the model's stands for all the minor gases together (``cfc11eq``).
"""

from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path

import netCDF4
import numpy as np
import xarray as xr

from awiesm3.openifs_cells import regular_areas
from awiesm3.openifs_levels import edges as listed
from awiesm3.openifs_levels import geometry as levels_between
from awiesm3.reader import READER as XIOS
from mipwright import canonical
from mipwright.errors import MipwrightError
from mipwright.model import Geometry, Grid, ModelVariable
from mipwright.recipe.timemean import mean, periods
from mipwright.units import resolve

GASES = ("co2", "ch4", "n2o", "cfc12")
GIVEN, IN_AIR, IN_LAYERS = "_given", "_in_air", "_in_layers"  # the ends of the variables' names
TABLE = "vtables/vtable_L91"  # in OpenIFS's input
CLIMATOLOGY = "ifsdata/greenhouse_gas_climatology_48r1.nc"
LOWEST_EDGE = 110000.0  # Pa: the climatology's lowest layer goes down to here (yoeradghg.F90)
DAYS = np.array([31, 28.25, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31])


def in_month(by_year: dict[int, float], year: int, month: int) -> float:
    """The number OpenIFS has in this month, from those of the years.

    >>> [in_month({1989: 340.0, 1990: 352.0, 1991: 364.0}, 1990, m) for m in (1, 6, 7, 12)]
    [347.0, 352.0, 353.0, 358.0]
    """
    first, steps = (year - 1, month + 6) if month <= 6 else (year, month - 6)
    return by_year[first] + steps * (by_year[first + 1] - by_year[first]) / 12


def over_the_month(middles: np.ndarray) -> np.ndarray:
    """The mean over each month of what goes in straight lines from the middle of a month to the
    middle of the next, with December before January. The months are the first dimension.

    >>> over_the_month(np.array([8.0] + [0.0] * 11)).round(2)[[0, 1, 2, 11]]
    array([5.95, 0.95, 0.  , 1.  ])
    """
    days = DAYS.reshape(-1, *[1] * (middles.ndim - 1))
    out = middles.copy()
    for step in (1, -1):  # the month before, the month after
        share = days / (4 * (days + np.roll(days, step, 0)))
        out += share * (np.roll(middles, step, 0) - middles)
    return out


def gas_of(name: str, ending: str) -> str:
    """``co2`` of ``co2_given``."""
    gas = name.removesuffix(ending)
    if gas not in GASES or gas == name:
        known = ", ".join(g + ending for g in GASES)
        raise MipwrightError("model", f"{name}: this reader has {known}")
    return gas


def months_of(ds: xr.Dataset, name: str) -> list[tuple[int, int]]:
    """The year and month of each time step."""
    if canonical.TIME_BOUNDS not in ds:
        raise MipwrightError("model", f"{name}: the files have no monthly means")
    starts = ds[canonical.TIME_BOUNDS][:, 0].dt
    return [(int(y), int(m)) for y, m in zip(starts.year.values, starts.month.values, strict=True)]


class OpenifsGasGrid:
    """Registered as ``openifs_gases`` under ``mipwright.grids``. It has no cells: what the file has
    is for the whole globe."""

    name = "openifs_gases"

    def geometry(self, grid: Grid, sample: xr.Dataset | None) -> Geometry:
        """The gas of each year in the file at the grid's ``path``."""
        if not grid.path:
            raise MipwrightError(
                "edge",
                f"grid {grid.name!r}: the run file doesn't say how much of the gas the run was "
                f"given; add input.grids: {{{grid.name}: <CMIP's file with the gas of each "
                "year>}. Only for a run that follows this file year by year",
            )
        try:
            with netCDF4.Dataset(Path(grid.path)) as raw:
                here = [g for g in GASES if g in raw.variables]
                time = raw.variables.get("time")
                if len(here) != 1 or time is None or raw[here[0]].dimensions != ("time",):
                    raise MipwrightError(
                        "model",
                        f"grid {grid.name!r}: {grid.path} isn't the file of one gas "
                        f"({', '.join(GASES)}) with only a time",
                    )
                dates = netCDF4.num2date(time[:], time.units, getattr(time, "calendar", "standard"))
                values = np.ma.filled(np.ma.asarray(raw[here[0]][:], "float64"), np.nan)
                units = getattr(raw[here[0]], "units", None)
        except (OSError, ValueError, AttributeError) as err:
            raise MipwrightError(
                "model", f"grid {grid.name!r}: can't read {grid.path}: {err}"
            ) from err
        years = [d.year for d in np.atleast_1d(np.asarray(dates))]
        if len(set(years)) != len(years):
            raise MipwrightError(
                "model", f"grid {grid.name!r}: {grid.path} has more than one {here[0]} for a year"
            )
        fields = xr.Dataset({here[0]: ("year", values, {"units": units})}, {"year": years})
        return Geometry(layout=grid.layout, coords=xr.Dataset(), fields=fields)


class OpenifsGasReader:
    """Registered as ``openifs_gases`` under ``mipwright.readers``."""

    name = "openifs_gases"

    def files(self, variable: ModelVariable, directory: Path, year: int) -> list[Path]:
        """The monthly file that the time steps are taken from."""
        return XIOS.files(variable, directory, year)

    def read(
        self, files: Sequence[Path], variables: Sequence[ModelVariable], geometry: Geometry
    ) -> xr.Dataset:
        """What the gas has at the surface in each month of the files, one number for the globe."""
        [variable] = variables
        gas = gas_of(variable.name, GIVEN)
        own = replace(variable, units=None, units_correction=None)  # the file has another field
        ds = XIOS.read(files, [own], None)
        months = months_of(ds, variable.name)
        if gas not in geometry.fields:
            raise MipwrightError(
                "model",
                f"{variable.name}: the file given for grid {variable.grid} has "
                f"{', '.join(map(str, geometry.fields))}, not {gas}",
            )
        given = geometry.fields[gas]
        by_year = {
            int(y): float(v) for y, v in zip(given["year"], given, strict=True) if np.isfinite(v)
        }
        needed = {y + (m > 6) - i for y, m in months for i in (0, 1)}
        if absent := sorted(needed - by_year.keys()):
            raise MipwrightError(
                "model",
                f"{variable.name}: the file with the gas has no value for "
                f"{', '.join(map(str, absent))}; a month needs the years before and after it",
            )
        units = resolve(
            variable.name, given.attrs["units"], variable.units, variable.units_correction
        )
        attrs = {"units": units.units, "time_method": "mean"}
        if units.source != "file":
            attrs |= {"units_source": units.source, "units_note": units.note}
        values = np.array([in_month(by_year, y, m) for y, m in months])
        data = xr.DataArray(values, dims=canonical.TIME, attrs=attrs).chunk({canonical.TIME: 1})
        ds = ds[[canonical.TIME_BOUNDS]].assign({variable.name: data})
        return canonical.require(ds, f"the {self.name} reader")


class OpenifsGasClimatology:
    """Registered as ``openifs_gas_climatology`` under ``mipwright.grids``. Its fields are, for each
    gas, month and row of latitude, how much of it is above each edge of the climatology's layers:
    in Pa, as the air is, and as a share of the gas's mean at the surface."""

    name = "openifs_gas_climatology"

    def geometry(self, grid: Grid, sample: xr.Dataset | None) -> Geometry:
        if not grid.path:
            raise MipwrightError(
                "edge",
                f"grid {grid.name!r}: the run file doesn't say where OpenIFS's climatology of the "
                f"gases is; add input.grids: {{{grid.name}: <greenhouse_gas_climatology_48r1.nc "
                "from the ifsdata of the run>}",
            )
        above = gas_above(grid, Path(grid.path))
        return Geometry(layout=grid.layout, coords=xr.Dataset(), fields=above)


def gas_above(grid: Grid, path: Path) -> xr.Dataset:
    """For each gas in OpenIFS's climatology, how much of it is above each edge of its layers
    (month, edge, row)."""
    names = {g: f"{g}_vmr" for g in GASES}
    try:
        with netCDF4.Dataset(path) as raw:
            wrong = [
                n
                for n, dims in {
                    "pressure": ("level",),
                    "latitude": ("latitude",),
                    **dict.fromkeys(names.values(), ("month", "level", "latitude")),
                }.items()
                if n not in raw.variables or raw[n].dimensions != dims
            ]
            if wrong or raw.dimensions["month"].size != 12:
                raise MipwrightError(
                    "model",
                    f"grid {grid.name!r}: {path} isn't OpenIFS's climatology of the gases "
                    f"by month, level and latitude ({', '.join(wrong) or 'not 12 months'})",
                )
            if (units := getattr(raw["pressure"], "units", None)) != "Pa":
                raise MipwrightError(
                    "model",
                    f"grid {grid.name!r}: the pressure in {path} is in {units!r}, not in Pa",
                )
            pressure, latitude = (
                np.ma.filled(np.ma.asarray(raw[n][:], "float64"), np.nan)
                for n in ("pressure", "latitude")
            )
            found = {
                g: np.ma.filled(np.ma.asarray(raw[n][:], "float64"), np.nan)
                for g, n in names.items()
            }
    except (OSError, ValueError) as err:
        raise MipwrightError("model", f"grid {grid.name!r}: can't read {path}: {err}") from err
    if not ((np.diff(pressure) > 0).all() and (np.diff(latitude) > 0).all()):
        raise MipwrightError(
            "model",
            f"grid {grid.name!r}: in {path} the pressure has to grow with the level and "
            "the latitude from south to north",
        )
    lowest = max(LOWEST_EDGE, 1.5 * pressure[-1] - 0.5 * pressure[-2])
    edges = np.concatenate([[0.0], (pressure[1:] + pressure[:-1]) / 2, [lowest]])
    rows = np.cos(np.deg2rad(latitude))
    fields = {}
    for gas, values in found.items():
        surface = (values[:, -1] @ rows).mean() / rows.sum()
        layers = over_the_month(values / surface) * np.diff(edges)[:, None]
        above = np.concatenate([np.zeros_like(layers[:, :1]), layers.cumsum(1)], axis=1)
        fields[gas] = (("month", "edge", "row"), above, {"units": "Pa"})
    coords = {"month": np.arange(1, 13), "edge": edges, "row": np.sin(np.deg2rad(latitude))}
    return xr.Dataset(fields, coords)


def in_columns(above: xr.DataArray, lat: np.ndarray, pressure: np.ndarray) -> np.ndarray:
    """How much of a gas is in the column over each cell (lat, lon) with this ``pressure`` at the
    surface, in Pa: between the rows of latitude and between the edges in a straight line."""
    edges, rows = above["edge"].values, above["row"].values
    sines = np.sin(np.deg2rad(lat))
    at = np.stack([np.interp(sines, rows, row) for row in above.values], axis=1)  # (lat, edge)
    return np.stack([np.interp(p, edges, a) for p, a in zip(pressure, at, strict=True)])


class OpenifsGasClimatologyReader:
    """Registered as ``openifs_gas_climatology`` under ``mipwright.readers``."""

    name = "openifs_gas_climatology"

    def files(self, variable: ModelVariable, directory: Path, year: int) -> list[Path]:
        """The file with the monthly pressure at the surface."""
        return XIOS.files(variable, directory, year)

    def read(
        self, files: Sequence[Path], variables: Sequence[ModelVariable], geometry: Geometry
    ) -> xr.Dataset:
        """The mean of the gas over all the air, by its mass, as a share of what the gas has at the
        surface over the year, in each month of the files."""
        [variable] = variables
        gas = gas_of(variable.name, IN_AIR)
        own = replace(variable, units=None, units_correction=None)  # the file has the pressure
        ds = XIOS.read(files, [own], None)
        months = months_of(ds, variable.name)
        pressure = ds[variable.name]
        if pressure.dims != (canonical.TIME, canonical.LAT, canonical.LON):
            raise MipwrightError(
                "model", f"{variable.name}: the pressure at the surface isn't on a regular grid"
            )
        if (units := pressure.attrs.get("units")) != "Pa":
            raise MipwrightError(
                "model", f"{variable.name}: the pressure at the surface is in {units!r}, not in Pa"
            )
        lat, lon = (ds[n].values for n in (canonical.LAT, canonical.LON))
        area, above = regular_areas(lat, lon), geometry.fields[gas]

        def share(values: np.ndarray, month: np.ndarray) -> np.ndarray:
            out = np.empty(values.shape[0])
            for i, (p, m) in enumerate(zip(values.astype("float64"), month, strict=True)):
                gas_there = in_columns(above.sel(month=int(m)), lat, p)
                out[i] = (gas_there * area).sum() / (p * area).sum()
            return out

        data = xr.apply_ufunc(
            share,
            pressure.drop_vars((canonical.LAT, canonical.LON)).chunk(
                {canonical.TIME: 1, canonical.LAT: -1, canonical.LON: -1}
            ),
            xr.DataArray([m for _, m in months], dims=canonical.TIME).chunk({canonical.TIME: 1}),
            input_core_dims=[[canonical.LAT, canonical.LON], []],
            dask="parallelized",
            output_dtypes=["float64"],
        )
        units = resolve(variable.name, "1", variable.units, variable.units_correction)
        data.attrs = {"units": units.units, "time_method": "mean"}
        if units.source != "file":
            data.attrs |= {"units_source": units.source, "units_note": units.note}
        ds = ds[[canonical.TIME_BOUNDS]].assign({variable.name: data})
        return canonical.require(ds, f"the {self.name} reader")


class OpenifsGasLevels:
    """Registered as ``openifs_gas_levels`` under ``mipwright.grids``: the levels of the model, and
    the fields of ``openifs_gas_climatology``."""

    name = "openifs_gas_levels"

    def grid_files(self, grid: Grid) -> list[Path]:
        """The table of the levels and the climatology, for the run record too."""
        return [Path(str(grid.path)) / part for part in (TABLE, CLIMATOLOGY)]

    def geometry(self, grid: Grid, sample: xr.Dataset | None) -> Geometry:
        """Both from the folder at the grid's ``path``. The cells are in the model's files."""
        if not grid.path:
            raise MipwrightError(
                "edge",
                f"grid {grid.name!r}: the run file doesn't say where OpenIFS's input is; add "
                f"input.grids: {{{grid.name}: <the oifs-48r1 folder of the run's input, with "
                f"{TABLE} and {CLIMATOLOGY}>}}",
            )
        table, climatology = self.grid_files(grid)
        try:
            text = table.read_text(encoding="utf-8")
            coords = levels_between(listed(text, "DVALH"), listed(text, "DVBH"))
        except (OSError, ValueError) as err:
            raise MipwrightError("model", f"grid {grid.name!r}: can't read {table}: {err}") from err
        above = gas_above(grid, climatology)
        return Geometry(layout=grid.layout, coords=coords, fields=above)


def in_layers(
    above: xr.DataArray, lat: np.ndarray, pressure: np.ndarray, a: np.ndarray, b: np.ndarray
) -> np.ndarray:
    """The mean of a gas in each layer (layer, cell), with this ``pressure`` at the surface and the
    layers' edges at ``a + b * pressure``, the top first."""
    rows, which = np.unique(lat, return_inverse=True)
    out = np.empty((a.size - 1, lat.size))
    for i, row in enumerate(rows):  # a circle of latitude has the same climatology
        cells = np.flatnonzero(which == i)
        edges = a[:, None] + b[:, None] * pressure[cells]
        there = in_columns(above, np.array([row]), edges[None])[0]
        out[:, cells] = np.diff(there, axis=0) / np.diff(edges, axis=0)
    return out


class OpenifsGasLevelsReader:
    """Registered as ``openifs_gas_levels`` under ``mipwright.readers``."""

    name = "openifs_gas_levels"

    def files(self, variable: ModelVariable, directory: Path, year: int) -> list[Path]:
        """The file with the hourly pressure at the surface."""
        return XIOS.files(variable, directory, year)

    def read(
        self, files: Sequence[Path], variables: Sequence[ModelVariable], geometry: Geometry
    ) -> xr.Dataset:
        """The mean of the gas in each layer of the model, as a share of what the gas has at the
        surface over the year, in each month of the files."""
        [variable] = variables
        gas = gas_of(variable.name, IN_LAYERS)
        own = replace(variable, units=None, units_correction=None)  # the file has the pressure
        ds = XIOS.read(files, [own], None)
        pressure = ds[variable.name]
        if set(pressure.dims) != {canonical.TIME, canonical.CELL}:
            raise MipwrightError(
                "model", f"{variable.name}: the pressure at the surface isn't on the native grid"
            )
        if (units := pressure.attrs.get("units")) != "Pa":
            raise MipwrightError(
                "model", f"{variable.name}: the pressure at the surface is in {units!r}, not in Pa"
            )
        if canonical.TIME_BOUNDS not in ds:
            raise MipwrightError("model", f"{variable.name}: the files have no means over time")
        found = periods(ds[canonical.TIME_BOUNDS], "mon", variable.name)
        monthly = mean(pressure, found)
        bounds = xr.DataArray(found.bounds, dims=(canonical.TIME, canonical.BOUND))
        ds = ds.drop_dims(canonical.TIME).assign_coords({canonical.TIME: found.stamps})
        ds = ds.assign({canonical.TIME_BOUNDS: bounds})
        months = [m for _, m in months_of(ds, variable.name)]
        levels = geometry.coords
        a, b = (
            np.append(pairs[:, 0], pairs[-1, 1])
            for pairs in (levels[canonical.LEVEL_TERM_BOUNDS + n].values for n in ("ap", "b"))
        )
        lat, above = ds[canonical.LAT].values, geometry.fields[gas]

        def share(values: np.ndarray, month: np.ndarray) -> np.ndarray:
            return np.stack(
                [
                    in_layers(above.sel(month=int(m)), lat, p, a, b)
                    for p, m in zip(values.astype("float64"), month, strict=True)
                ]
            )

        data = xr.apply_ufunc(
            share,
            monthly.reset_coords(drop=True).chunk({canonical.TIME: 1, canonical.CELL: -1}),
            xr.DataArray(months, dims=canonical.TIME).chunk({canonical.TIME: 1}),
            input_core_dims=[[canonical.CELL], []],
            output_core_dims=[[canonical.LEVEL, canonical.CELL]],
            dask="parallelized",
            output_dtypes=["float64"],
            dask_gufunc_kwargs={"output_sizes": {canonical.LEVEL: a.size - 1}},
        )
        units = resolve(variable.name, "1", variable.units, variable.units_correction)
        data.attrs = {"units": units.units, "time_method": "mean"}
        if units.source != "file":
            data.attrs |= {"units_source": units.source, "units_note": units.note}
        ds = ds.assign({variable.name: data})
        ds = ds.assign_coords({canonical.LEVEL: levels[canonical.LEVEL].variable})
        ds = ds.assign({n: levels[n].variable for n in levels.variables if n != canonical.LEVEL})
        return canonical.require(ds, f"the {self.name} reader")


GRID, READER = OpenifsGasGrid(), OpenifsGasReader()
CLIMATOLOGY_GRID, CLIMATOLOGY_READER = OpenifsGasClimatology(), OpenifsGasClimatologyReader()
LEVELS_GRID, LEVELS_READER = OpenifsGasLevels(), OpenifsGasLevelsReader()
