"""Builders for test data shared by several test files."""

import numpy as np
import pandas as pd
import xarray as xr
from cyclopts import App

from mipwright.kinds.unstructured_xy import mesh


def commands(app: App) -> list[str]:
    """The names of the commands of ``app``, without ``--help`` and ``--version``."""
    return [name for name in app if not name.startswith("-")]


# The pressure levels an XIOS "pl" file has, in hPa, top first; 950 hPa isn't in plev19.
LEVELS_HPA = [
    1,
    5,
    10,
    20,
    30,
    50,
    70,
    100,
    150,
    200,
    250,
    300,
    400,
    500,
    600,
    700,
    850,
    925,
    950,
    1000,
]


def canonical_data(*, levels=None, months=3, bounds=True, calendar="standard"):
    """Canonical data like a reader returns it: lat north to south, lon -180..180."""
    starts = pd.date_range("1850-01-01", periods=months + 1, freq="MS").values
    time = starts[:-1] + (starts[1:] - starts[:-1]) / 2
    lat = np.array([60.0, 0.0, -60.0])
    lon = np.array([-120.0, 0.0, 120.0])
    dims, shape = ("time", "lat", "lon"), (months, 3, 3)
    coords = {"time": time, "lat": lat, "lon": lon}
    if levels is not None:
        dims, shape = ("time", "level", "lat", "lon"), (months, len(levels), 3, 3)
        coords["level"] = (
            "level",
            np.array(levels, float),
            {"units": "hPa", "positive": "down", "level_kind": "pressure"},
        )
    data = np.arange(np.prod(shape), dtype="float32").reshape(shape)
    ds = xr.Dataset({"x": (dims, data, {"units": "K"})}, coords=coords)
    if bounds:
        ds["time_bounds"] = (("time", "bound"), np.stack([starts[:-1], starts[1:]], axis=1))
    ds["time"].encoding = {"calendar": calendar, "units": "hours since 1850-01-01"}
    return ds


LAND_USE = ("primary_and_secondary_land", "pastures", "crops", "urban")


def with_categories(ds, names=LAND_USE):
    """``ds`` with ``x`` for each of ``names``: the first as it was, the next 100 more, ..."""
    x = xr.concat([ds["x"] + 100 * i for i in range(len(names))], "category")
    x = x.transpose("time", ..., "category").assign_attrs(ds["x"].attrs)
    return ds.assign(x=x).assign_coords(category=list(names))


def native_data(cells=4, days=3, vertices=True):
    """Canonical daily data on a small unstructured mesh, with its corners."""
    ds = mesh(cells)
    starts = pd.date_range("1850-01-01", periods=days + 1, freq="D").values
    data = np.arange(days * cells, dtype="float32").reshape(days, cells)
    ds["x"] = (("time", "cell"), data, {"units": "K"})
    ds = ds.assign_coords(time=starts[:-1] + np.timedelta64(12, "h"))
    ds["time_bounds"] = (("time", "bound"), np.stack([starts[:-1], starts[1:]], axis=1))
    ds["time"].encoding = {"calendar": "standard"}
    if not vertices:
        ds = ds.drop_vars(["lat_vertices", "lon_vertices"])
    return ds
