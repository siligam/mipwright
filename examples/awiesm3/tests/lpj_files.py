"""LPJ-GUESS text files for tests, laid out like AWI-ESM3's ``*_monthly.out`` (read on Levante,
2026-12-26): a folder for each few years, only points with land, no order in the rows."""

import numpy as np
from xios_files import native, variable

MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def write_cells(path, **grid):
    """An OpenIFS file on the native grid at ``path``, of one day, to take the cells from."""
    path.parent.mkdir(parents=True, exist_ok=True)
    native("tasmax", days=1, **grid).to_netcdf(path, engine="netcdf4")
    return path


def points(**grid):
    """Longitude and latitude of every cell as LPJ-GUESS writes them: from -180 to 180."""
    ds = native("tasmax", days=1, **grid)
    lon = ds["lon"].values.astype("float64")
    return np.stack([np.where(lon > 180, lon - 360, lon), ds["lat"].values], axis=1)


def write_lpj(outdata, name, land, value, *, period=(1850, 1854), years=None, places=4, **grid):
    """``name``'s file for ``period``. ``land``: the cells with land; ``value(year, month, cell)``
    is what stands there. The rows are shuffled, always in the same way."""
    first, last = period
    path = outdata / variable(name).files.format(period=f"{first}0101-{last}1231")
    path.parent.mkdir(parents=True, exist_ok=True)
    where = points(**grid)
    head = "".join(f"{h:>{w}}" for h, w in (("Lon", 13), ("Lat", 13), ("Year", 6)))
    lines = [
        f"{where[c, 0]:13.6f}{where[c, 1]:13.6f}{y:6d}"
        + "".join(f"{value(y, m, c):{places + 6}.{places}f}" for m in range(1, 13))
        for y in (years or range(first, last + 1))
        for c in land
    ]
    np.random.default_rng(0).shuffle(lines)
    header = head + "".join(f"{m:>{places + 6}}" for m in MONTHS)
    path.write_text("\n".join([header, *lines]) + "\n")
    return path
