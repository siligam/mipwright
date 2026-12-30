"""Means of the ocean over the globe, over a year and over a day: from FESOM's files to the outputs.

Six nodes; node 1 is under an ice shelf, where the surface fields are missing."""

import netCDF4
import numpy as np
import pytest
import xarray as xr
from test_official_checker import findings
from test_run import runfile
from xios_files import CORE3, mesh_diag, write_fesom

from mipwright.run import run
from mipwright.runfile import RunFile

DAYS = np.array([31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31])


def written(tmp_path, branded):
    mesh = tmp_path / "core3"
    if not mesh.exists():
        mesh_diag(mesh, interfaces=CORE3)
    given = {"directory": "outdata", "years": [1850, 1850], "grids": {"core3": str(mesh)}}
    [outcome] = run(RunFile.load(runfile(tmp_path, input=given, select=[branded])))
    assert outcome.error is None and outcome.path is not None, outcome.error
    return outcome.path


@pytest.mark.parametrize(
    ("name", "variable", "units"), [("tos", "sst", "degC"), ("sos", "sss", "1e-3")]
)
def test_the_mean_of_the_surface_is_weighted_by_the_open_water(tmp_path, name, variable, units):
    """At the edge of an ice shelf the area at the surface is less than the cell's: node 5 here."""
    mesh_diag(tmp_path / "core3", interfaces=CORE3)
    with netCDF4.Dataset(tmp_path / "core3" / "fesom.mesh.diag.nc", "a") as mesh:
        mesh["nod_area"][0, 5] /= 4
    days = np.arange(365.0)[:, None] / 100
    value = days + np.array([1.0, np.nan, 3.0, 4.0, 5.0, 6.0])
    write_fesom(tmp_path / "outdata", variable, units, interfaces=CORE3, value=value)
    path = written(tmp_path, f"ocean.{name}.tavg-u-hm-sea.mon.glb")
    area = [1, 3, 4, 5, 1.5]  # of nodes 0, 2, 3, 4, 5, in cells of the first one's size
    with xr.open_dataset(path) as ds:
        assert ds[name].dims == ("time",) and ds.attrs["grid_label"] == "g010"
        january = days[:31].mean() + np.average([1.0, 3.0, 4.0, 5.0, 6.0], weights=area)
        np.testing.assert_allclose(ds[name].values[0], january, rtol=1e-6)
    assert findings(path, name) == {}


def test_a_yearly_mean_counts_the_days_of_each_month(tmp_path):
    months = np.arange(12.0)
    value = np.tile(months[:, None, None], (1, 6, 47))
    write_fesom(tmp_path / "outdata", "rsdoabsorb", "W m-2", interfaces=CORE3, value=value)
    path = written(tmp_path, "ocean.rsdoabsorb.tavg-ol-hxy-sea.yr.glb")
    assert path.name.endswith("_1850-1850.nc")
    found = findings(path, "rsdoabsorb")
    found.pop("[COORD011] Horizontal grid cell count", None)  # six nodes, not CORE3's
    assert found == {}
    with xr.open_dataset(path) as ds:
        assert ds["rsdoabsorb"].dims == ("time", "lev", "i")
        want = np.average(months, weights=DAYS)
        np.testing.assert_allclose(ds["rsdoabsorb"].values, want, rtol=1e-6)


def test_the_volume_of_a_year_is_the_area_times_the_mean_thickness(tmp_path):
    thick = np.tile((1 + np.arange(12.0))[:, None, None], (1, 6, 47))
    write_fesom(tmp_path / "outdata", "hnode", "m", interfaces=CORE3, value=thick)
    path = written(tmp_path, "ocean.volcello.tavg-ol-hxy-sea.yr.glb")
    with netCDF4.Dataset(tmp_path / "core3" / "fesom.mesh.diag.nc") as mesh:
        area = np.asarray(mesh["nod_area"][:47])
    with xr.open_dataset(path) as ds:
        got = ds["volcello"].values[0]
        want = area * np.average(1 + np.arange(12.0), weights=DAYS)
        there = np.isfinite(got)
        assert there.any()
        np.testing.assert_allclose(got[there], want[there], rtol=1e-6)


def test_daily_salinity_on_the_levels(tmp_path):
    write_fesom(tmp_path / "outdata", "salt@fesom_day", "1e-3", interfaces=CORE3, value=34.5)
    path = written(tmp_path, "ocean.so.tavg-ol-hxy-sea.day.glb")
    with xr.open_dataset(path) as ds:
        assert ds.sizes["time"] == 365 and ds.sizes["lev"] == 47
        np.testing.assert_allclose(ds["so"].values, 34.5, rtol=1e-6)
