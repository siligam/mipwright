"""LPJ-GUESS text files for tests, laid out like AWI-ESM3's ``*_monthly.out`` (read on Levante,
2026-12-26): a folder for each few years, only points with land, no order in the rows."""

from calendar import isleap

import numpy as np
from xios_files import native, variable

MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


LAYERS = [f"Depth{n / 10:g}" for n in range(1, 16)]  # Depth0.1 ... Depth1 ... Depth1.5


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
    is what stands there. If the stream has categories, or the variable soil layers, there is a row
    for each month and a column for each of them; its name in the file is the fourth argument. In a
    yearly stream there is a row for each year, with ``value(year, cell, name)``. In a
    daily stream there is a row for each day, with ``value(year, day, cell)``, and the name of the
    column as well if the variable has soil layers. The rows are shuffled, always in the same
    way."""
    first, last = period
    path = outdata / variable(name).files.format(period=f"{first}0101-{last}1231")
    path.parent.mkdir(parents=True, exist_ok=True)
    where = points(**grid)
    head = "".join(f"{h:>{w}}" for h, w in (("Lon", 13), ("Lat", 13), ("Year", 6)))
    rows = [
        (f"{where[c, 0]:13.6f}{where[c, 1]:13.6f}{y:6d}", y, c)
        for y in (years or range(first, last + 1))
        for c in land
    ]
    wide = places + 6
    if variable(name).frequency == "yr":
        names = list(variable(name).categories)
        lines = [
            row + "".join(f"{value(y, c, n):{wide}.{places}f}" for n in names) for row, y, c in rows
        ]
    elif variable(name).frequency == "day":
        names = LAYERS if variable(name).level_kind else ["Total"]
        each = [(n,) for n in LAYERS] if variable(name).level_kind else [()]
        head += f"{'Day':>5}"
        lines = [
            f"{row}{d:5d}" + "".join(f"{value(y, d, c, *n):{wide}.{places}f}" for n in each)
            for row, y, c in rows
            for d in range(1, 366 + isleap(y))
        ]
    elif names := LAYERS if variable(name).level_kind else list(variable(name).categories):
        head += f"{'Mth':>5}"
        lines = [
            f"{row}{m:5d}" + "".join(f"{value(y, m, c, n):{wide}.{places}f}" for n in names)
            for row, y, c in rows
            for m in range(1, 13)
        ]
    else:
        lines = [
            row + "".join(f"{value(y, m, c):{wide}.{places}f}" for m in range(1, 13))
            for row, y, c in rows
        ]
    np.random.default_rng(0).shuffle(lines)
    header = head + "".join(f"{m:>{wide}}" for m in names or MONTHS)
    path.write_text("\n".join([header, *lines]) + "\n")
    return path
