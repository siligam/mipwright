"""The CO2 that OpenIFS's radiation was given, for the mass of it in the atmosphere.

In a run with prescribed CO2, OpenIFS reads one number for each year from CMIP's forcing file and
holds one number for each month. The number of a year is that of the turn from June to July. The
month m, counted from there, gets m twelfths of the way to the next year's: July 1, December 6,
June 12 (``ece_cmip_ghg.F90``). The model doesn't write it out, so it is worked out here again.

Two parts do it. The ``openifs_co2`` grid provider reads the yearly numbers from the file at the
grid's ``path``, which the run file gives. Only who set up the run knows it: a run that works out
its CO2 by itself (``esm-hist``) has none, and in ``1pctCO2`` or ``abrupt-4xCO2`` the model changes
the numbers of the file, which isn't done here. The ``openifs_co2`` reader takes the months from
a monthly file of the run, so that they are those of the other inputs.
"""

from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path

import netCDF4
import numpy as np
import xarray as xr

from awiesm3.reader import READER as XIOS
from mipwright import canonical
from mipwright.errors import MipwrightError
from mipwright.model import Geometry, Grid, ModelVariable
from mipwright.units import resolve

CO2 = "co2"


def in_month(by_year: dict[int, float], year: int, month: int) -> float:
    """The number OpenIFS has in this month, from those of the years.

    >>> [in_month({1989: 340.0, 1990: 352.0, 1991: 364.0}, 1990, m) for m in (1, 6, 7, 12)]
    [347.0, 352.0, 353.0, 358.0]
    """
    first, steps = (year - 1, month + 6) if month <= 6 else (year, month - 6)
    return by_year[first] + steps * (by_year[first + 1] - by_year[first]) / 12


class OpenifsCo2Grid:
    """Registered as ``openifs_co2`` under ``mipwright.grids``. It has no cells: what the file has
    is for the whole globe."""

    name = "openifs_co2"

    def geometry(self, grid: Grid, sample: xr.Dataset | None) -> Geometry:
        """The CO2 of each year in the file at the grid's ``path``."""
        if not grid.path:
            raise MipwrightError(
                "edge",
                f"grid {grid.name!r}: the run file doesn't say which CO2 the run was given; add "
                f"input.grids: {{{grid.name}: <CMIP's file with the CO2 of each year>}}. Only for "
                "a run whose CO2 is prescribed by this file",
            )
        try:
            with netCDF4.Dataset(Path(grid.path)) as raw:
                co2, time = raw.variables.get(CO2), raw.variables.get("time")
                if co2 is None or time is None or co2.dimensions != ("time",):
                    raise MipwrightError(
                        "model", f"grid {grid.name!r}: {grid.path} has no {CO2} with only a time"
                    )
                dates = netCDF4.num2date(time[:], time.units, getattr(time, "calendar", "standard"))
                values = np.ma.filled(np.ma.asarray(co2[:], "float64"), np.nan)
                units = getattr(co2, "units", None)
        except (OSError, ValueError, AttributeError) as err:
            raise MipwrightError(
                "model", f"grid {grid.name!r}: can't read {grid.path}: {err}"
            ) from err
        years = [d.year for d in np.atleast_1d(np.asarray(dates))]
        if len(set(years)) != len(years):
            raise MipwrightError(
                "model", f"grid {grid.name!r}: {grid.path} has more than one {CO2} for a year"
            )
        fields = xr.Dataset({CO2: ("year", values, {"units": units})}, {"year": years})
        return Geometry(layout=grid.layout, coords=xr.Dataset(), fields=fields)


class OpenifsCo2Reader:
    """Registered as ``openifs_co2`` under ``mipwright.readers``."""

    name = "openifs_co2"

    def files(self, variable: ModelVariable, directory: Path, year: int) -> list[Path]:
        """The monthly file that the time steps are taken from."""
        return XIOS.files(variable, directory, year)

    def read(
        self, files: Sequence[Path], variables: Sequence[ModelVariable], geometry: Geometry
    ) -> xr.Dataset:
        """The CO2 in each month of the files, one number for the globe."""
        [variable] = variables
        own = replace(variable, units=None, units_correction=None)  # the file has another field
        ds = XIOS.read(files, [own], None)
        if canonical.TIME_BOUNDS not in ds:
            raise MipwrightError("model", f"{variable.name}: the files have no monthly means")
        ds = ds[[canonical.TIME_BOUNDS]]
        given = geometry.fields[CO2]
        by_year = {
            int(y): float(v) for y, v in zip(given["year"], given, strict=True) if np.isfinite(v)
        }
        starts = ds[canonical.TIME_BOUNDS][:, 0]
        months = list(zip(starts.dt.year.values, starts.dt.month.values, strict=True))
        needed = {int(y) + (m > 6) - i for y, m in months for i in (0, 1)}
        if absent := sorted(needed - by_year.keys()):
            raise MipwrightError(
                "model",
                f"{variable.name}: the file with the CO2 has no value for "
                f"{', '.join(map(str, absent))}; a month needs the years before and after it",
            )
        units = resolve(
            variable.name, given.attrs["units"], variable.units, variable.units_correction
        )
        attrs = {"units": units.units, "time_method": "mean"}
        if units.source != "file":
            attrs |= {"units_source": units.source, "units_note": units.note}
        values = np.array([in_month(by_year, int(y), int(m)) for y, m in months])
        data = xr.DataArray(values, dims=canonical.TIME, attrs=attrs).chunk({canonical.TIME: 1})
        return canonical.require(ds.assign({variable.name: data}), f"the {self.name} reader")


GRID = OpenifsCo2Grid()
READER = OpenifsCo2Reader()
