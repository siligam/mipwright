"""XIOS-like files for tests, laid out like AWI-ESM3's esm-hist OpenIFS output (headers read on
Levante, 2026-12-20): names, dimensions, time_centered, XIOS attributes, positive "up" levels."""

import awiesm3
import numpy as np
import pandas as pd
import xarray as xr
from awiesm3.fesom_triangles import middle

from mipwright.model import ModelVariable
from mipwright.recipe import Recipe

MODEL = awiesm3.model()

PLEV19 = [
    100000.0,
    92500.0,
    85000.0,
    70000.0,
    60000.0,
    50000.0,
    40000.0,
    30000.0,
    25000.0,
    20000.0,
    15000.0,
    10000.0,
    7000.0,
    5000.0,
    3000.0,
    2000.0,
    1000.0,
    500.0,
    100.0,
]
DATES = xr.coders.CFDatetimeCoder(time_unit="us")  # so that files after 2262 can be made
ORIGIN = pd.Timestamp("1845-01-01")
TIME_ATTRS = {
    "standard_name": "time",
    "long_name": "Time axis",
    "calendar": "gregorian",
    "units": "seconds since 1845-01-01 00:00:00",
    "time_origin": "1845-01-01 00:00:00",
}
XIOS_ATTRS = {
    "online_operation": "average",
    "cell_methods": "time: mean (interval: 3600 s)",
    "interval_operation": "1 month",
    "interval_write": "1 month",
}


def xios(
    name,
    units,
    *,
    year=1850,
    levels=None,
    value=280.0,
    grid=(4, 8),
    hours=None,
    month=1,
    instant=False,
):
    """One XIOS file's dataset, undecoded, as the real files are laid out (small grid): the
    year's monthly means or, with ``hours``, one ``month`` (None: the whole year) every so many
    hours. ``instant``: snapshots stamped at the end of each step, with ``time_instant`` and bounds
    of no width, like the real ``atmos_1h_pt_*`` and ``atmos_3h_pt_*`` (Levante, 2026-12-22)."""
    starts = pd.date_range(f"{year}-01-01", periods=13, freq="MS")
    if hours is not None:
        first, last = (month - 1, month) if month else (0, 12)
        starts = pd.date_range(starts[first], starts[last], freq=f"{hours}h")
    steps = len(starts) - 1
    edges = np.array([(t - ORIGIN).total_seconds() for t in starts])
    bounds = np.stack([edges[:-1], edges[1:]], axis=1)
    mid = bounds.mean(axis=1)
    nlat, nlon = grid  # the real files: (192, 400), g271
    lat = np.linspace(-89.53125, 89.53125, nlat, dtype="float32")
    lon = (0.45 + 360.0 / nlon * np.arange(nlon)).astype("float32")  # one full circle
    dims, shape = ("time_counter", "lat", "lon"), (steps, nlat, nlon)
    coords = {
        "lat": ("lat", lat, {"axis": "Y", "standard_name": "latitude", "units": "degrees_north"}),
        "lon": ("lon", lon, {"axis": "X", "standard_name": "longitude", "units": "degrees_east"}),
        "time_counter": (
            "time_counter",
            mid,
            {**TIME_ATTRS, "axis": "T", "bounds": "time_counter_bounds"},
        ),
        "time_centered": ("time_counter", mid, {**TIME_ATTRS, "bounds": "time_centered_bounds"}),
    }
    if levels is not None:
        dims, shape = (
            ("time_counter", "pressure_levels", "lat", "lon"),
            (steps, len(levels), nlat, nlon),
        )
        coords["pressure_levels"] = (
            "pressure_levels",
            np.array(levels, "float32"),
            {"units": "Pa", "positive": "up"},
        )
    attrs = {"standard_name": "x", "units": units, **XIOS_ATTRS, "coordinates": "time_centered"}
    if units is None:
        del attrs["units"]
    data = np.full(shape, value, "float32")
    ds = xr.Dataset({name: (dims, data, attrs)}, coords=coords)
    ds["time_counter_bounds"] = (("time_counter", "axis_nbounds"), bounds)
    ds["time_centered_bounds"] = (("time_counter", "axis_nbounds"), bounds)
    ds[name].encoding = {"_FillValue": np.float32(1e20)}
    if instant:
        ds = as_snapshots(ds, name, edges[1:])
    return xr.decode_cf(ds, decode_times=DATES)


def as_snapshots(ds: xr.Dataset, name: str, stamps: np.ndarray) -> xr.Dataset:
    """``ds`` with ``name`` as XIOS writes ``instant``: ``time_instant`` for ``time_centered``,
    and both times' bounds equal to the stamp."""
    ds = ds.rename(time_centered="time_instant", time_centered_bounds="time_instant_bounds")
    ds["time_instant"].attrs["bounds"] = "time_instant_bounds"
    others = ds[name].attrs["coordinates"].removeprefix("time_centered")
    ds[name].attrs |= {
        "online_operation": "instant",
        "cell_methods": "time: point",
        "coordinates": f"time_instant{others}",
    }
    for time in ("time_counter", "time_instant"):
        ds = ds.assign_coords({time: ds[time].copy(data=stamps)})
        ds[f"{time}_bounds"] = (("time_counter", "axis_nbounds"), np.stack([stamps, stamps], 1))
    return ds


def variable(name: str, frequency: str = "mon") -> ModelVariable:
    """``name`` as a recipe for an output at ``frequency`` reads it (``NPPn``: the monthly
    stream), or as ``ModelDescription.readable`` names it (``NPPn@fesom_day``)."""
    return MODEL.readable().get(name) or MODEL.resolve(name, frequency)


def resolved(branded: str, recipe: Recipe) -> list[ModelVariable]:
    """The model variables ``recipe`` reads for output ``branded``, in their chosen streams."""
    return [MODEL.resolve(n, branded.split(".")[3]) for n in recipe.inputs]


def write(tmp_path, name, units, **kwargs):
    year = kwargs.get("year", 1850)
    path = tmp_path / variable(name).files.format(year=year)
    path.parent.mkdir(parents=True, exist_ok=True)
    ds = xios(variable(name).in_file, units, **kwargs)
    ds.to_netcdf(path, engine="netcdf4")
    return path


def native(
    name,
    units="K",
    *,
    year=1850,
    rows=4,
    per_row=8,
    days=None,
    value=290.0,
    operation=None,
    hours=None,
    month=1,
    levels=None,
    monthly=False,
):
    """One XIOS file on the native grid (``atmos_day_minmax_*``), undecoded, as the real
    ones are laid out: ``cell`` with float32 ``lat``/``lon`` and their corners ``bounds_lat``/
    ``bounds_lon`` (``cell``, ``nvertex``). A small grid of ``rows`` x ``per_row`` quads (the real
    one: 40320 cells, g235); ``days`` defaults to the whole year. With ``hours``, one ``month``
    (None: the whole year) every so many hours (``atmos_1h_sfc_*``...). ``levels``: the name of the
    level dimension and its pressures (``atmos_6h_pl7h_*``...). ``monthly``: the year's months
    (``atmos_mon_ml_*``). ``operation="instant"``: snapshots."""
    starts = pd.date_range(f"{year}-01-01", f"{year + 1}-01-01", freq="D")
    if days is not None:
        starts = starts[: days + 1]
    if monthly:
        starts = pd.date_range(f"{year}-01-01", f"{year + 1}-01-01", freq="MS")
    if hours is not None:
        first = pd.Timestamp(year, month or 1, 1)
        after = first + pd.DateOffset(months=1 if month else 12)
        starts = pd.date_range(first, after, freq=f"{hours}h")
    edges = np.array([(t - ORIGIN).total_seconds() for t in starts])
    bounds = np.stack([edges[:-1], edges[1:]], axis=1)
    mid = bounds.mean(axis=1)
    lat_edges = np.linspace(-90.0, 90.0, rows + 1)
    lon_edges = np.linspace(0.0, 360.0, per_row + 1)
    south, west = np.meshgrid(lat_edges[:-1], lon_edges[:-1], indexing="ij")
    north, east = np.meshgrid(lat_edges[1:], lon_edges[1:], indexing="ij")
    corners_lat = np.stack([south, south, north, north], axis=-1).reshape(-1, 4)
    corners_lon = np.stack([west, east, east, west], axis=-1).reshape(-1, 4)
    cell_lat = corners_lat.mean(axis=1).astype("float32")
    cell_lon = corners_lon.mean(axis=1).astype("float32")
    ntime = len(mid)
    coords = {
        "lat": (
            "cell",
            cell_lat,
            {"standard_name": "latitude", "units": "degrees_north", "bounds": "bounds_lat"},
        ),
        "lon": (
            "cell",
            cell_lon,
            {"standard_name": "longitude", "units": "degrees_east", "bounds": "bounds_lon"},
        ),
        "time_counter": (
            "time_counter",
            mid,
            {**TIME_ATTRS, "axis": "T", "bounds": "time_counter_bounds"},
        ),
        "time_centered": ("time_counter", mid, {**TIME_ATTRS, "bounds": "time_centered_bounds"}),
    }
    operation = operation or ("maximum" if name.endswith("max") else "minimum")
    attrs = {
        "standard_name": "surface_air_temperature",
        "units": units,
        "online_operation": operation,
        "interval_operation": "3600 s",
        "interval_write": "1 d",
        "cell_methods": f"time: {operation} (interval: 3600 s)",
        "coordinates": "time_centered lat lon",
    }
    dims, shape = ("time_counter", "cell"), (ntime, len(cell_lat))
    if levels is not None:
        level, pressures = levels
        dims, shape = ("time_counter", level, "cell"), (ntime, len(pressures), len(cell_lat))
        coords[level] = (level, np.array(pressures, "float32"), {"units": "Pa", "positive": "up"})
    data = np.full(shape, value, "float32")
    ds = xr.Dataset({name: (dims, data, attrs)}, coords=coords)
    ds["bounds_lat"] = (("cell", "nvertex"), corners_lat.astype("float32"))
    ds["bounds_lon"] = (("cell", "nvertex"), corners_lon.astype("float32"))
    ds["time_counter_bounds"] = (("time_counter", "axis_nbounds"), bounds)
    ds["time_centered_bounds"] = (("time_counter", "axis_nbounds"), bounds)
    ds[name].encoding = {"_FillValue": np.float32(1e20), "missing_value": np.float32(1e20)}
    if operation == "instant":
        ds = as_snapshots(ds, name, edges[1:])
    return xr.decode_cf(ds, decode_times=DATES)


PLEVELS = {  # the level dimension of each pressure level stream, with its pressures in Pa
    "oifs_3h_pl6": ("pressure_levels_6", [95000.0, 90000.0, 85000.0, 80000.0, 75000.0, 70000.0]),
    "oifs_6h_pl3": ("pressure_levels_3", [85000.0, 50000.0, 25000.0]),
    "oifs_6h_pl7h": (
        "pressure_levels_7h",
        [92500.0, 85000.0, 70000.0, 60000.0, 50000.0, 25000.0, 5000.0],
    ),
}
SUBDAILY_UNITS = {  # as in the real files (read on Levante, 2026-12-22)
    **dict.fromkeys(("2t", "2d", "ts", "t", "ta"), "K"),
    **dict.fromkeys(("10u", "10v", "100u", "100v", "wsg10", "u", "v", "ua", "va"), "m s-1"),
    **dict.fromkeys(("hfls", "hfss", "rlds", "rlus", "rsds", "rsus"), "W m-2"),
    **dict.fromkeys(("sp", "msl"), "Pa"),
    **dict.fromkeys(("pr", "prsn", "mrro", "mrros"), "kg m-2 s-1"),
    **dict.fromkeys(("blh", "zg"), "m"),
    "o3": "kg*kg-1",
    "mrsol": "kg m-2",
    "srfrad": "W m-2",
    "clt": "%",
    "hus": "kg*kg-1",
    "wap": "Pa s-1",
}


def subdaily(stream: str | None) -> dict:
    """``native``'s options for a file of one of AWI-ESM3's sub-daily streams."""
    assert stream is not None
    snapshots = stream.endswith("_pt") or stream in PLEVELS
    operation = "instant" if snapshots else "maximum" if stream.endswith("_gust") else "average"
    hours = int(str(MODEL.streams[stream].frequency).removesuffix("hr"))
    return {"hours": hours, "operation": operation, "levels": PLEVELS.get(stream)}


MONTHLY_REMAPPED = {  # in the monthly files on the regular grid (read on Levante, 2026-12-27)
    "ci": "1",
    **dict.fromkeys(("sp", "msl"), "Pa"),
    "co2": "kg*kg-1",  # read 2027-01-01, as 2d and tco3
    **dict.fromkeys(("2t", "2d", "skt", "t"), "K"),
    **dict.fromkeys(("10u", "10v", "u", "v"), "m s-1"),
    **dict.fromkeys(("tciw", "tclw", "tcwv", "tco3"), "kg m-2"),
    **dict.fromkeys(("tisr", "tsr"), "J m-2"),
    "q": "kg*kg-1",
    "w": "Pa s-1",
    "z": "m2 s-2",
}
MONTHLY_NATIVE = {  # and on the native grid
    **dict.fromkeys(("rldscs", "rluscs", "rsdscs", "rsuscs", "rls", "rss"), "W m-2"),
    **dict.fromkeys(("rsdt", "rsut", "rsutcs", "rlut", "rlutcs"), "W m-2"),
    **dict.fromkeys(("tauu", "tauv"), "Pa"),
    **dict.fromkeys(("prc", "evspsbl", "mrro", "mrros", "sbl"), "kg m-2 s-1"),
    **dict.fromkeys(("mrso", "mrsol10", "snw", "lwp"), "kg m-2"),
    "slt": "1",
}


DAILY_REMAPPED = {  # the daily files have the same units as the monthly ones (read 2026-12-27)
    f"{name}@oifs_1d{'_pl' * (name in 'tuvqwz')}": MONTHLY_REMAPPED[name]
    for name in ("ci", "2t", "2d", "sp", "msl", "10u", "10v", "t", "u", "v", "q", "w", "z")
} | {"ssrd": "J m-2"}  # header read on Levante, 2026-12-29
DAILY_NATIVE = {
    **{f"{name}@oifs_day_rad": "W m-2" for name in ("rls", "rss")},
    **{
        f"{name}@oifs_day": MONTHLY_NATIVE[name]
        for name in ("rldscs", "rluscs", "rsdscs", "rsuscs", "rsdt", "rsut", "rsutcs", "rlut")
    },
    "rlutcs@oifs_day": "W m-2",
    "prc@oifs_day": "kg m-2 s-1",
    "tclw@oifs_day": "kg m-2",
    "clivi": "kg m-2",
    "prw": "kg m-2",
    **dict.fromkeys(("evspsbl_land", "mrrob", "snm"), "kg m-2 s-1"),
    **dict.fromkeys(("mrso@oifs_day_land", "mrsol10@oifs_day_mrsol10", "snw@oifs_day"), "kg m-2"),
    "src": "m",
    "tsns": "K",
}


MODEL_LEVELS = {  # in the files on model levels (read on Levante, 2026-12-27)
    "cl": "%",
    "cli": "kg kg-1",
    "clw": "kg kg-1",
    "hus_ml": "kg*kg-1",
    "ta_ml": "K",
    "o3_ml": "kg*kg-1",  # read 2027-01-01, as co2_ml
    "co2_ml": "kg*kg-1",
}
MODEL_LEVELS_DAILY_OR_6H = {  # read on Levante, 2026-12-31
    "pfull": "Pa",
    "hus_ml@oifs_6h_ml": "kg*kg-1",
    "ta_ml@oifs_6h_ml": "K",
    "ua_ml": "m s-1",
    "va_ml": "m s-1",
    "zg_ml": "m",
}


def model_levels(name: str, count: int) -> dict:
    """``native``'s options for a file on ``count`` model levels: their numbers, from the top."""
    levels = ("model_levels", list(range(1, count + 1)))
    if variable(name).stream == "oifs_6h_ml":
        return {"levels": levels, "operation": "instant", "hours": 6, "month": None}
    monthly = variable(name).frequency == "mon"
    return {"levels": levels, "operation": "average", "monthly": monthly}


def write_vtable(path, a, b):
    """OpenIFS's table of the coefficients at the edges of its levels, a number in each line."""
    lists = [",\n".join(f" {x:.10f}" for x in v) for v in (a, b)]
    path.write_text(f" &NAMVV1\n  DVALH(0:)={lists[0]},\n   DVBH(0:)={lists[1]},\n /\n")
    return path


def write_soil_types(tmp_path, sea, **grid):
    """OpenIFS's soil type for the land mask: 2, and 0 in the cells ``sea``."""
    ds = native("slt", "1", value=2.0, monthly=True, operation="average", **grid)
    ds["slt"][:, sea] = 0.0
    path = tmp_path / variable("slt").files.format(year=1850)
    path.parent.mkdir(parents=True, exist_ok=True)
    ds.to_netcdf(path, engine="netcdf4")
    return path


def write_gas(path, gas="co2", years=range(1849, 1853), units="ppm"):
    """CMIP's file with one gas in each year: 300 in 1850, 12 more each year."""
    days = [(pd.Timestamp(y, 7, 2) - pd.Timestamp(1850, 1, 1)).days for y in years]
    time = ("time", days, {"units": "days since 1850-01-01", "calendar": "proleptic_gregorian"})
    values = ("time", [300.0 + 12 * (y - 1850) for y in years], {"units": units})
    xr.Dataset({gas: values}, {"time": time}).to_netcdf(path)
    return path


def write_gas_climatology(path, values=None):
    """OpenIFS's climatology of the gases, with layers from 0 to 20000, 60000 and 110000 Pa and four
    rows. ``values`` (month, level, latitude) are for every gas: if not given, half as much in the
    uppermost layer as in the two below."""
    if values is None:
        values = np.broadcast_to(np.array([2e-4, 4e-4, 4e-4])[:, None], (12, 3, 4))
    dims = ("month", "level", "latitude")
    gases = {f"{g}_vmr": (dims, values, {"units": "1"}) for g in ("co2", "ch4", "n2o", "cfc12")}
    pressure = ("level", [10000.0, 30000.0, 90000.0], {"units": "Pa"})
    ds = xr.Dataset(gases | {"pressure": pressure}, {"latitude": [-67.5, -22.5, 22.5, 67.5]})
    ds.to_netcdf(path)
    return path


def write_oifs_input(path, a, b, values=None):
    """OpenIFS's input folder with the table of the levels and the climatology of the gases."""
    for part in ("vtables", "ifsdata"):
        (path / part).mkdir(parents=True)
    write_vtable(path / "vtables" / "vtable_L91", a, b)
    write_gas_climatology(path / "ifsdata" / "greenhouse_gas_climatology_48r1.nc", values)
    return path


def write_native(tmp_path, name, units="K", **kwargs):
    year = kwargs.get("year", 1850)
    path = tmp_path / variable(name).files.format(year=year)
    path.parent.mkdir(parents=True, exist_ok=True)
    native(variable(name).in_file, units, **kwargs).to_netcdf(path, engine="netcdf4")
    return path


WAVE_UNITS = {  # the wave model's files (read on Levante, 2027-01-02)
    **dict.fromkeys(("swh", "shts", "shww", "swh_max"), "m"),
    **dict.fromkeys(("mwp", "mpts", "mpww", "pp1d"), "s"),
    **dict.fromkeys(("ust", "vst"), "m s-1"),
    **dict.fromkeys(("mwd", "mdts", "mdww"), "degree"),
    **{f"{v}_{part}": "1" for v in ("mwd", "mdts", "mdww") for part in ("sin", "cos")},
}


def wave_grid(rows, per_row=4) -> dict[str, np.ndarray]:
    """The cells of the wave model in the ``rows`` at these whole degrees: ``per_row`` of them (2 at
    the pole), the first around 0 E, with float32 corners. So its western side is below 0."""
    counts = [2 if abs(row) == 90 else per_row for row in rows]
    lat = np.repeat(np.array(rows, "float64"), counts)
    width = np.repeat([360.0 / n for n in counts], counts)
    lon = np.concatenate([np.arange(n) * 360.0 / n for n in counts])
    south, north = np.maximum(lat - 0.5, -90.0), np.minimum(lat + 0.5, 90.0)
    west, east = lon - width / 2, lon + width / 2
    corners = {
        "bounds_lat": np.stack([south, south, north, north], axis=1),
        "bounds_lon": np.stack([west, east, east, west], axis=1),
    }
    return {n: v.astype("float32") for n, v in {"lat": lat, "lon": lon, **corners}.items()}


def write_waves(
    directory, stream, values, *, year=1850, month=None, rows=(-1, 0, 1, 89, 90), per_row=4
) -> list:
    """The files of the wave model for ``year`` in ``stream``, or one ``month`` of it: ``values``
    has a number for each variable, or one for each cell. Time is ``time``, not ``time_counter``.
    Snapshots are stamped at the end of their step, with bounds of no width; -999 is missing."""
    monthly = stream == "waves_mon"
    first = pd.Timestamp(year, month or 1, 1)
    after = first + pd.DateOffset(months=1 if month else 12)
    edges = pd.date_range(first, after, freq="MS" if monthly else "3h")
    edges = np.array([(t - ORIGIN).total_seconds() for t in edges])
    over = [edges[:-1], edges[1:]] if stream != "waves_3h_pt" else [edges[1:]] * 2
    bounds = np.stack(over, axis=1)
    grid = wave_grid(rows, per_row)
    ds = xr.Dataset(
        {
            "bounds_lat": (("cell", "nvertex"), grid["bounds_lat"]),
            "bounds_lon": (("cell", "nvertex"), grid["bounds_lon"]),
            "time_bounds": (("time", "axis_nbounds"), bounds),
        },
        coords={
            "lat": ("cell", grid["lat"], {"units": "degrees_north", "bounds": "bounds_lat"}),
            "lon": ("cell", grid["lon"], {"units": "degrees_east", "bounds": "bounds_lon"}),
            "time": ("time", bounds.mean(axis=1), {**TIME_ATTRS, "bounds": "time_bounds"}),
        },
    )
    for name, value in values.items():
        operation = "average" if monthly else "instant"
        operation = "maximum" if name.endswith("_max") else operation
        method = {"average": "mean", "instant": "point", "maximum": "maximum"}[operation]
        data = np.broadcast_to(np.asarray(value, "float32"), (len(bounds), ds.sizes["cell"])).copy()
        attrs = {
            "units": WAVE_UNITS[name],
            "online_operation": operation,
            "interval_operation": "3600 s",
            "interval_write": "1 month" if monthly else "3 h",
            "cell_methods": f"time: {method}",
            "coordinates": "lat lon",
        }
        ds[name] = (("time", "cell"), data, attrs)
        ds[name].encoding = {"_FillValue": np.float32(-999), "missing_value": np.float32(-999)}
    paths = []
    for group in [list(values)] if monthly else [[v] for v in values]:
        path = variable(f"{group[0]}{'_3h' * (stream == 'waves_3h_max')}@{stream}")
        path = directory / path.files.format(year=year)
        path.parent.mkdir(parents=True, exist_ok=True)
        ds.drop_vars([v for v in values if v not in group]).to_netcdf(path, engine="netcdf4")
        paths.append(path)
    return paths


# FESOM (REcoM) output: headers read on Levante, 2026-12-20 (DIC/CO2f.fesom.1850.nc, esm-hist)

INTERFACES = [-0.0, 5.0, 10.0, 20.0, 30.0]  # fesom.mesh.diag.nc nz: "meters", top written -0.0
# CORE3's 48 layer interfaces in m (core3/fesom.mesh.diag.nc, read on Levante 2026-12-20).
CORE3 = [
    -0.0,
    5.0,
    10.0,
    20.0,
    30.0,
    40.0,
    50.0,
    60.0,
    70.0,
    80.0,
    90.0,
    100.0,
    115.0,
    135.0,
    160.0,
    190.0,
    230.0,
    280.0,
    340.0,
    410.0,
    490.0,
    580.0,
    680.0,
    790.0,
    910.0,
    1040.0,
    1180.0,
    1330.0,
    1500.0,
    1700.0,
    1920.0,
    2150.0,
    2400.0,
    2650.0,
    2900.0,
    3150.0,
    3400.0,
    3650.0,
    3900.0,
    4150.0,
    4400.0,
    4650.0,
    4900.0,
    5150.0,
    5400.0,
    5650.0,
    6000.0,
    6250.0,
]
CORE3_NODES = 220509
CORE3_TRIANGLES = 426403
# Units in the CORE3 files that need no correction (headers read on Levante, 2026-12-27).
FESOM_UNITS = {
    "hnode": "m",
    "ssh": "m",
    "sst": "degC",
    "sss": "1e-3",
    "MLD4": "m",
    "temp": "degC",
    "salt": "1e-3",
    "unod": "m s-1",
    "vnod": "m s-1",
    "unod_sfc": "m s-1",
    "vnod_sfc": "m s-1",
    "pCO2s": "uatm",
    "dpCO2s": "uatm",
    "dpO2s": "Pa",
    "limNd": "1",
    "limFed": "1",
    "w_sea": "m s-1",
    "bolus_w": "m s-1",
    "N2": "s-2",
    "Kv": "m2 s-1",
    "sf6": "mol m-3",
    "rsdoabsorb": "W m-2",
    "fh": "W m-2",
    "fw": "m s-1",
    "runoff": "m s-1",
    **dict.fromkeys(("ibfwb", "ibfwbv", "ibfwl", "ibfwe"), "m s-1"),
    "tx_sur": "N m-2",
    "utemp": "m s-1 degC",
    "vtemp": "m s-1 degC",
    "ty_sur": "N m-2",
    **dict.fromkeys(("u_sea", "v_sea", "bolus_u", "bolus_v"), "m s-1"),
    **dict.fromkeys(("std_dens_DIV", "std_dens_DIVbolus"), "m3 s-1"),
    "std_dens_H": "m",
    # Sea ice (headers read on Levante, 2026-12-29)
    "a_ice": "1",
    **dict.fromkeys(("h_ice", "h_snow", "h_snow_or_bare", "m_ice", "m_ice_month", "m_snow"), "m"),
    **dict.fromkeys(("uice", "vice"), "m s-1"),
    "ist": "K",
    **dict.fromkeys(("sidc_th", "sidc_dyn", "sidc_cut"), "s-1"),
    **dict.fromkeys(("sidm_th", "sidm_gbot", "sidm_gwat", "sidm_si"), "kg m-2 s-1"),
    **dict.fromkeys(("sidm_mbot", "sidm_mtop", "sidm_dyn", "sidm_cut"), "kg m-2 s-1"),
    **dict.fromkeys(("sisn_dyn", "sisn_cut", "sisn_si", "sisn_snf"), "kg m-2 s-1"),
    **dict.fromkeys(("sisn_mlt", "sisn_sbl"), "kg m-2 s-1"),
}


# On nz1, the edges between the layers (headers read on Levante, 2026-12-28 and 2026-12-29)
ON_EDGES = ("w_sea", "bolus_w", "Kv", "N2", "expC", "expCalc", "expN", "expSi")


def nodes_on_sphere(n):
    """``n`` nodes spread evenly over the sphere (Fibonacci lattice) and their hexagons:
    lat, lon (n,) and 6 corners each, as FESOM's dual cells around its nodes."""
    i = np.arange(n) + 0.5
    lat = np.rad2deg(np.arcsin(1 - 2 * i / n))
    lon = (i * 180.0 * (3 - np.sqrt(5))) % 360.0 - 180.0
    radius = 0.45 * np.rad2deg(np.sqrt(4 * np.pi / n))  # under half the node spacing
    angle = np.deg2rad(np.arange(6) * 60.0)
    corners_lat = np.clip(lat[:, None] + radius * np.sin(angle)[None, :], -90.0, 90.0)
    stretch = radius / np.maximum(np.cos(np.deg2rad(lat)), 0.05)
    corners_lon = lon[:, None] + stretch[:, None] * np.cos(angle)[None, :]
    return lat, lon, corners_lat, corners_lon


def fesom(
    name,
    units="mol m-3",
    *,
    year=1850,
    nodes=6,
    levels=True,
    value=2.0,
    months=12,
    interfaces=INTERFACES,
    daily=False,
    missing=(),
    surface=False,
    around_200=False,
    days=None,
    edges=False,
    hours=24,
    classes=None,
):
    """One monthly FESOM XIOS file, undecoded: ``time`` + ``time_bounds``, nodes ``nod2`` with
    8 corners padded by repeating one, ``nz`` level mid-points (positive down) when ``levels``.
    The real files: 220509 nodes (CORE3), 47 levels, 12 months. ``daily``: one step per day of
    the year (a_ice: 365 daily means); ``missing``: nodes written as the fill value;
    ``surface``: the uppermost layer only, on its own axis ``nz_sfc`` (the daily ``_sfc`` files);
    ``around_200``: the two mid-points around 200 m only, on ``nz_200`` (the daily ``_200`` files);
    ``days``: daily files with only the first ``days`` days (full-size meshes);
    ``edges``: values at the edges of the layers, on ``nz1`` (the vertical velocity);
    ``hours``: with ``daily``, the length of a step;
    ``classes``: the values of sigma-2 on ``std_dens`` in place of the layers."""
    if daily:
        starts = pd.date_range(f"{year}-01-01", f"{year + 1}-01-01", freq=f"{hours}h")
        starts = starts[: days * 24 // hours + 1] if days else starts
        months = len(starts) - 1
    else:
        starts = pd.date_range(f"{year}-01-01", periods=months + 1, freq="MS")
    origin = pd.Timestamp("1850-01-01")
    seconds = np.array([(t - origin).total_seconds() for t in starts])
    bounds = np.stack([seconds[:-1], seconds[1:]], axis=1)
    lat, lon, corners_lat, corners_lon = nodes_on_sphere(nodes)
    pad = lambda c: np.concatenate([c, np.repeat(c[:, -1:], 2, axis=1)], axis=1)  # noqa: E731
    coords = {
        "lat": ("nod2", lat.astype("float32"), {"units": "degrees_north", "bounds": "bounds_lat"}),
        "lon": ("nod2", lon.astype("float32"), {"units": "degrees_east", "bounds": "bounds_lon"}),
        "time": (
            "time",
            bounds.mean(axis=1),
            {
                "axis": "T",
                "calendar": "gregorian",
                "units": "seconds since 1850-01-01 00:00:00",
                "time_origin": "1850-01-01 00:00:00",
                "bounds": "time_bounds",
            },
        ),
    }
    dims, shape = ("time", "nod2"), (months, nodes)
    if classes is not None:
        coords["std_dens"] = (
            "std_dens",
            np.asarray(classes, "float32"),
            {"standard_name": "sea_water_sigma_2", "units": "kg m-3", "axis": "Z"},
        )
        dims, shape = ("time", "nod2", "std_dens"), (months, nodes, len(classes))
    elif levels and edges:
        coords["nz1"] = (
            "nz1",
            np.abs(interfaces).astype("float32"),
            {"standard_name": "depth", "units": "m", "axis": "Z", "positive": "down"},
        )
        dims, shape = ("time", "nod2", "nz1"), (months, nodes, len(interfaces))
    elif levels:
        mid = (np.abs(interfaces[:-1]) + np.array(interfaces[1:])) / 2
        coords["nz"] = (
            "nz",
            mid.astype("float32"),
            {"standard_name": "depth", "units": "m", "axis": "Z", "positive": "down"},
        )
        dims, shape = ("time", "nod2", "nz"), (months, nodes, len(mid))
        if around_200:
            below = min(int(np.searchsorted(mid, 200.0)), len(mid) - 1)  # shallow: the last
            _, _, attrs = coords.pop("nz")
            coords["nz_200"] = ("nz_200", mid[below - 1 : below + 1].astype("float32"), attrs)
            dims, shape = ("time", "nod2", "nz_200"), (months, nodes, 2)
    elif surface:
        top = (abs(interfaces[0]) + interfaces[1]) / 2
        coords["nz_sfc"] = (
            "nz_sfc",
            np.array([top], "float32"),
            {"standard_name": "depth", "units": "m", "axis": "Z", "positive": "down"},
        )
        dims, shape = ("time", "nod2", "nz_sfc"), (months, nodes, 1)
    attrs = {"units": units, **XIOS_ATTRS, "coordinates": "lat lon"}
    data = np.full(shape, value, "float32")
    data[:, list(missing)] = np.nan
    ds = xr.Dataset({name: (dims, data, attrs)}, coords=coords)
    ds["bounds_lat"] = (("nod2", "nvertex"), pad(corners_lat).astype("float32"))
    ds["bounds_lon"] = (("nod2", "nvertex"), pad(corners_lon).astype("float32"))
    ds["time_bounds"] = (("time", "axis_nbounds"), bounds)
    ds[name].encoding = {"_FillValue": np.float32(9.96921e36)}
    return xr.decode_cf(ds, decode_times=DATES)


CELL_AREA = 1e8
CLASSES = (0.0, 30.0, 30.55556, 35.0, 37.0, 40.0)
"""Some of FESOM's 89 values of sigma-2, with the first and the last (std_dens, 2026-12-30)."""


BASIN_FLAGS = {  # core3/basin_mask.nc (read on Levante 2026-12-30)
    1: "atlantic_ocean",
    2: "pacific_ocean",
    3: "indian_ocean",
    10: "southern_ocean",
    11: "arctic_ocean",
}


def nod_area(interfaces, nodes):
    """FESOM's ``nod_area(nz, nod2)``: node n's cell area, 10% less per layer, on its wet layers
    and 0 elsewhere. Node n is wet from the top down to layer n % layers; node 1 is under an ice
    shelf, so its top layer is dry. The last row (the bottom interface) is 0."""
    layers = interfaces - 1
    area = np.zeros((interfaces, nodes))
    for n in range(nodes):
        top = 1 if n == 1 else 0
        bottom = max(n % layers, top) + 1
        for k in range(top, bottom):
            area[k, n] = CELL_AREA * (1 + n) * (1 - 0.1 * k)
    return area


def mesh_diag(directory, interfaces=INTERFACES, nodes=6, shift=0.0):
    """A mesh directory: ``fesom.mesh.diag.nc`` with its levels, ``mesh.nc`` (pyfesom2 CDO grid)
    with the nodes of ``fesom(nodes=...)`` (moved north by ``shift`` degrees) and closed cells of
    16 corners."""
    nz = np.array(interfaces)
    mid = (np.abs(nz[:-1]) + nz[1:]) / 2
    ds = xr.Dataset(
        coords={
            "nz": (
                "nz",
                nz,
                {"long_name": "depth of levels", "units": "meters", "positive": "down"},
            ),
            "nz1": ("nz1", mid, {"units": "meters"}),
        }
    )
    ds["nod_area"] = (("nz", "nod2"), nod_area(len(nz), nodes))
    directory.mkdir(exist_ok=True)
    ds.to_netcdf(directory / "fesom.mesh.diag.nc")
    lat, lon, corners_lat, corners_lon = nodes_on_sphere(nodes)
    pad = lambda c: np.concatenate([c, np.repeat(c[:, -1:], 10, axis=1)], axis=1)  # noqa: E731
    xr.Dataset(
        {
            "lat_bnds": (("ncells", "vertices"), pad(corners_lat)),
            "lon_bnds": (("ncells", "vertices"), pad(corners_lon)),
            "cell_area": ("ncells", CELL_AREA * (1 + np.arange(nodes)), {"units": "m2"}),
        },
        coords={
            "lat": ("ncells", lat + shift, {"units": "degrees_north"}),
            "lon": ("ncells", lon, {"units": "degrees_east"}),
        },
    ).to_netcdf(directory / "mesh.nc")
    return directory


def write_basins(directory, nodes=6, flags=BASIN_FLAGS):
    """The mesh's ``basin_mask.nc``: the nodes take the basins in turn."""
    attrs = {
        "flag_values": np.array(list(flags), "int32"),
        "flag_meanings": " ".join(flags.values()),
        "units": "1",
    }
    basin = np.resize(np.array(list(flags), "int32"), nodes)
    file = directory / "basin_mask.nc"
    xr.Dataset({"basin": ("ncells", basin, attrs)}).to_netcdf(file)
    return directory


def write_height(path, height, **grid):
    """OpenIFS's height of the surface, the same in all months; ``height``: one, or per cell."""
    path.parent.mkdir(parents=True, exist_ok=True)
    ds = native("orog", "m", monthly=True, operation="average", **grid)
    ds["orog"][:] = np.asarray(height, "float32")
    ds.to_netcdf(path, engine="netcdf4")
    return path


def write_land_share(path, share, **grid):
    """OpenIFS's land-sea mask on the regular grid, the same in all months."""
    path.parent.mkdir(parents=True, exist_ok=True)
    ds = xios("lsm", "1", **grid)
    ds["lsm"][:] = np.asarray(share, "float32")
    ds.to_netcdf(path, engine="netcdf4")
    return path


def triangle_mesh(count=20, per_ring=3):
    """A mesh of ``count`` triangles: nodes on rings from north to south, each turned by half a
    step, and the triangles between them. With three nodes in a ring, the first triangle has the
    north pole in it and the last one the south pole. Node latitudes and longitudes, and the three
    nodes of each triangle from 0, clockwise as FESOM has them."""
    caps = per_ring == 3
    strips = -(-(count - 2 * caps) // (2 * per_ring))
    ring, place = np.divmod(np.arange((strips + 1) * per_ring), per_ring)
    lat = 80.0 - 160.0 * ring / strips
    lon = (place + ring % 2 / 2) * 360.0 / per_ring % 360.0 - 180.0
    upper, k = np.divmod(np.arange(strips * per_ring), per_ring)
    after = (k + 1) % per_ring
    here, below = upper * per_ring, (upper + 1) * per_ring
    odd = upper % 2 == 1
    under = below + np.where(odd, after, k)  # between nodes k and k + 1 of the ring above
    over = here + np.where(odd, k, after)  # between nodes k and k + 1 of the ring below
    down = np.stack([here + k, here + after, under], axis=1)
    up = np.stack([below + k, over, below + after], axis=1)
    faces = np.stack([down, up], axis=1).reshape(-1, 3)
    if caps:
        last = strips * per_ring
        faces = np.concatenate([[[2, 1, 0]], faces, [[last, last + 1, last + 2]]])
    return lat, lon, faces[:count]


def triangle_diag(directory, count=20, per_ring=3, shift=0.0, interfaces=INTERFACES, layers=None):
    """A mesh directory with what ``fesom.mesh.diag.nc`` says about the triangles of
    ``triangle_mesh`` (moved north by ``shift`` degrees). ``layers``: the first and the last layer
    with water of each triangle, from 1; all of them by default."""
    lat, lon, faces = triangle_mesh(count, per_ring)
    directory.mkdir(exist_ok=True)
    first, last = layers or (np.ones(count, int), np.full(count, len(interfaces) - 1))
    ds = xr.Dataset(
        {
            "nz": ("nz", np.asarray(interfaces, "float64"), {"units": "meters"}),
            "ulevels": ("elem", np.asarray(first, "int32")),
            "nlevels": ("elem", np.asarray(last, "int32") + 1),
            "face_nodes": (("n3", "elem"), faces.T.astype("int32") + 1, {"start_index": 1}),
            "lat": ("nod2", lat + shift, {"units": "degrees_north"}),
            "lon": ("nod2", lon, {"units": "degrees_east"}),
            "elem_area": ("elem", 1e9 + np.arange(count)),  # the real file gives no units
        }
    )
    ds.to_netcdf(directory / "fesom.mesh.diag.nc")
    return directory


def on_triangles(ds, per_ring=3):
    """A file made by ``fesom``, on triangles: ``elem`` with 3 corners. The first one's centre is
    off the middle by 0.1 degrees, as FESOM's are near the pole."""
    lat, lon, faces = triangle_mesh(ds.sizes["nod2"], per_ring)
    centre_lat, centre_lon = middle(lat[faces], lon[faces])
    centre_lat[0] -= 0.1
    ds = ds.drop_vars(["bounds_lat", "bounds_lon"]).rename(nod2="elem")
    for name, centre, corners in (("lat", centre_lat, lat), ("lon", centre_lon, lon)):
        ds[name] = ds[name].copy(data=centre.astype("float32"))
        ds[f"bounds_{name}"] = (("elem", "nvertex"), corners[faces].astype("float32"))
    return ds


def write_fesom(directory, name, units, *, per_ring=3, **kwargs):
    """A FESOM file where the model description puts it (``fesom/<VAR>.fesom.<year>.nc``), with
    the variable under its name in the files; ``name`` as ``variable`` takes it. Files of a daily
    stream are daily; those of ``fesom_day_sfc`` hold the uppermost layer on ``nz_sfc``, those of
    ``fesom_day_200`` the two around 200 m on ``nz_200``. A variable that is one number for a region
    has no nodes, and one on the triangles has those of ``triangle_mesh`` (``nodes``: how many,
    ``per_ring``: as there)."""
    v = variable(name)
    path = directory / v.files.format(year=kwargs.get("year", 1850))
    path.parent.mkdir(parents=True, exist_ok=True)
    surface = v.stream == "fesom_day_sfc"
    kwargs.setdefault("daily", v.frequency in ("day", "3hr"))
    kwargs.setdefault("hours", 3 if v.frequency == "3hr" else 24)
    if v.grid == "core3_triangles":
        kwargs.setdefault("nodes", 20)
    kwargs.setdefault("surface", surface)
    kwargs.setdefault("around_200", v.stream == "fesom_day_200")
    kwargs.setdefault("edges", name.partition("@")[0] in ON_EDGES)
    if v.level_kind == "sigma2":
        kwargs.setdefault("classes", CLASSES)
    levels = v.level_kind is not None and not surface
    ds = fesom(v.in_file, units, levels=levels, **kwargs)
    if v.stream == "fesom_3h_pt":  # stamped at the end of the step, with bounds of no width
        ends = ds["time_bounds"].values[:, 1]
        ds = ds.assign_coords(time=ds["time"].copy(data=ends))
        ds["time_bounds"] = (("time", "axis_nbounds"), np.stack([ends, ends], 1))
        ds[v.in_file].attrs |= {"online_operation": "instant", "cell_methods": "time: point"}
    if v.one_number_for:  # only time and its bounds (headers read on Levante, 2026-12-26)
        number = ds[v.in_file].isel(nod2=0, drop=True)
        ds = ds.drop_dims(["nod2"]).assign({v.in_file: number})
    if v.grid == "core3_triangles":
        ds = on_triangles(ds, per_ring)
    ds.to_netcdf(path, engine="netcdf4")
    return path
