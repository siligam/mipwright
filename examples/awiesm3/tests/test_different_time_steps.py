"""Inputs with different time steps in one recipe: each is taken over time by itself (ADR 0097)."""

import json

import numpy as np
import pytest
import xarray as xr
import yaml
from test_run import runfile
from xios_files import (
    FESOM_UNITS,
    PLEV19,
    mesh_diag,
    subdaily,
    variable,
    write_fesom,
    write_native,
)

from mipwright.diagnose import diagnose
from mipwright.errors import MipwrightError
from mipwright.interactive import Workbench
from mipwright.run import run
from mipwright.runfile import RunFile

RAIN = "atmos.prra.tavg-u-hxy-u.6hr.glb"
OZONE = "atmosChem.o3.tavg-p19-hxy-air.mon.glb"
RIVERS = "ocean.friver.tavg-u-hxy-sea.mon.glb"
FILE_OF_SNOW = variable("prsn").files.format(year=1850)
JANUARY = {"directory": "outdata", "years": [1850, 1850], "months": [1, 1]}


def put(base, name, values, units="kg m-2 s-1", **how):
    """One January of ``name``, with a number for each time step, the same in every cell."""
    path = write_native(base / "outdata", name, units, **how)
    with xr.open_dataset(path, decode_times=False) as ds:
        ds = ds.load()
    source = variable(name).in_file
    ds[source][:] = np.reshape(values, (-1, *[1] * (ds[source].ndim - 1)))
    ds.to_netcdf(path, engine="netcdf4")


def change_snow(base, change):
    """The file of the snow, as ``change`` makes it from what was written."""
    path = base / "outdata" / FILE_OF_SNOW
    with xr.open_dataset(path, decode_times=False) as ds:
        changed = change(ds).load()
    path.unlink()
    changed.to_netcdf(path, engine="netcdf4")


def loaded(base, branded, recipe=None, **given):
    file = runfile(base, select=[branded], input={**JANUARY, **given})
    if recipe:
        path = base / "recipes.yaml"
        path.write_text(yaml.safe_dump({**yaml.safe_load(path.read_text()), branded: recipe}))
    return RunFile.load(file)


@pytest.fixture
def precipitation(tmp_path):
    """Precipitation every hour and snowfall every 3 hours, both different in each step."""
    hourly, three_hourly = 10.0 + np.arange(744) % 7, np.arange(248) % 5
    put(tmp_path, "pr", hourly * 1e-5, **subdaily("oifs_1h_own"))
    put(tmp_path, "prsn", three_hourly * 1e-5, **subdaily("oifs_3h_own"))
    return tmp_path, hourly.reshape(-1, 6).mean(1) - three_hourly.reshape(-1, 2).mean(1)


def test_each_input_is_averaged_over_its_own_steps(precipitation):
    base, want = precipitation
    [done] = run(loaded(base, RAIN))
    assert done.error is None and done.warnings == () and done.path is not None
    with xr.open_dataset(done.path) as ds:
        np.testing.assert_allclose(ds["prra"][:, 3], want * 1e-5, rtol=1e-5)
        bounds = ds["time_bnds"].values
        assert (bounds[1:, 0] == bounds[:-1, 1]).all()
        assert set(np.diff(bounds, axis=1).ravel()) == {np.timedelta64(6, "h")}
    [record] = [json.loads(f.read_text()) for f in base.rglob(f"records/**/{done.path.stem}.json")]
    assert record["recipe"] == "time_mean(pr) - time_mean(prsn)"
    assert sorted(record["inputs"]) == ["pr", "prsn"]
    steps = {n: record[n]["input_steps"] for n in ("time_mean(pr)", "time_mean(prsn)")}
    assert steps == {"time_mean(pr)": 744, "time_mean(prsn)": 248}
    assert "time_mean" not in record


def test_diagnose_shows_both_time_axes(precipitation):
    [found] = diagnose(loaded(precipitation[0], RAIN)).outputs
    stages = {s.name: s for s in found.stages}
    assert {s.status for s in found.stages} == {"ok"}
    said = " | ".join(stages["read"].notes)
    assert "time_mean(pr): time: 744 steps" in said
    assert "time_mean(prsn): time: 248 steps" in said
    said = " | ".join(stages["time"].notes)
    assert "time_mean(pr): 124 6hr periods from 744 input steps" in said
    assert "time_mean(prsn): 124 6hr periods from 248 input steps" in said


def test_an_input_that_ends_too_early_is_named(precipitation):
    base, _ = precipitation
    with xr.open_dataset(base / "outdata" / FILE_OF_SNOW, decode_times=False) as ds:
        short = ds.isel(time_counter=slice(0, 240)).load()
    short.to_netcdf(base / "outdata" / FILE_OF_SNOW, engine="netcdf4")
    [done] = run(loaded(base, RAIN))
    assert "the data doesn't cover the run" in str(done.error)
    assert "ends 1850-01-31, before 1850-02-01" in str(done.error)


def test_one_average_has_levels_and_the_other_has_none(tmp_path):
    monthly = {"monthly": True, "operation": "average", "levels": ("pressure_levels", PLEV19)}
    put(tmp_path, "o3_pl", np.full(12, 1e-6), "kg*kg-1", **monthly)
    pressure = np.where(np.arange(744) < 372, 94000.0, 98000.0)  # 96000 Pa in the mean
    put(tmp_path, "sp@oifs_1h", pressure, "Pa", **subdaily("oifs_1h"))
    [done] = run(loaded(tmp_path, OZONE))
    assert done.error is None
    with xr.open_dataset(done.path) as ds:
        column = ds["o3"][0, :, 0]
        assert np.isnan(column.sel(plev=100000.0))
        np.testing.assert_allclose(column.sel(plev=92500.0), 0.603498e-6, rtol=1e-5)


@pytest.mark.parametrize("frequency", ["mon", "day"])
def test_the_height_of_a_pressure_is_left_out_below_the_ground(tmp_path, frequency):
    """With the mean surface pressure of the same month or day, from the hourly one."""
    days = {"monthly": True} if frequency == "mon" else {"days": 31}
    levels = {"operation": "average", "levels": ("pressure_levels", PLEV19)}
    stream = f"zg@oifs_{frequency}_pl"
    heights = np.arange(12 if frequency == "mon" else 31) + 700.0
    put(tmp_path, stream, heights, "m", **days, **levels)
    pressure = np.where(np.arange(744) < 360, 94000.0, 98000.0)  # 96065 Pa in the mean
    put(tmp_path, "sp@oifs_1h", pressure, "Pa", **subdaily("oifs_1h"))
    [done] = run(loaded(tmp_path, f"atmos.zg.tavg-p19-hxy-air.{frequency}.glb"))
    assert done.error is None and done.path is not None
    assert "_g235_" in done.path.name
    with xr.open_dataset(done.path) as ds:
        column = ds["zg"][:, :, 0]
        assert ds.sizes["time"] == (1 if frequency == "mon" else 31)
        assert column.sel(plev=100000.0).isnull().all()
        np.testing.assert_allclose(column.sel(plev=92500.0), heights[: ds.sizes["time"]], rtol=1e-5)


def rivers(tmp_path, recipe):
    """The river water, every 3 hours, and the ice, daily, in ``recipe``."""
    out = tmp_path / "outdata"
    write_fesom(out, "runoff@fesom_3h", FESOM_UNITS["runoff"], value=7.0, days=31)
    write_fesom(out, "a_ice", "1", daily=True, days=31, value=0.5)
    mesh = {"core3": str(mesh_diag(tmp_path / "core3"))}
    return loaded(tmp_path, RIVERS, recipe, grids=mesh)


def test_a_field_of_the_grid_beside_the_averages(tmp_path):
    """The ice and the area cancel out, so the river water is left."""
    own = 'scale(time_mean(`runoff@fesom_3h`), factor=1000, units="kg m-3")'
    area = "surface_layer(level_area)"
    both = f"{own} * {area} * time_mean(a_ice) / (time_mean(a_ice) * {area})"
    [alone] = run(rivers(tmp_path / "alone", own))
    [done] = run(rivers(tmp_path / "both", both))
    assert done.error is None
    with xr.open_dataset(done.path) as ds, xr.open_dataset(alone.path) as want:
        there = np.isfinite(ds["friver"].values)
        assert there.sum() == 5  # one node is under ice and has no area at the surface
        np.testing.assert_allclose(ds["friver"].values[there], want["friver"].values[there])


def refused(tmp_path, recipe) -> MipwrightError:
    [done] = run(loaded(tmp_path, RAIN, recipe))
    assert isinstance(done.error, MipwrightError)
    return done.error


def test_different_steps_in_one_operation_are_refused(precipitation):
    err = refused(precipitation[0], "time_mean(pr - prsn) + time_mean(pr)")
    assert "don't have the same coordinates" in err.message
    assert "time_mean(pr - prsn): pr is 1hr, prsn is 3hr" in err.problems[-1]
    assert "take each over time by itself" in err.problems[-1]


@pytest.mark.parametrize("more", ["", " + 0 * time_mean(pr)"])
def test_an_input_without_time_goes_with_any_steps(precipitation, more):
    """Its stream can have another frequency: this was refused before a file was read."""
    base, _ = precipitation
    times = ["time_counter_bounds", "time_centered_bounds", "time_centered"]
    change_snow(base, lambda ds: ds.drop_vars(times).isel(time_counter=1, drop=True))
    recipe = f'scale(time_mean(pr * prsn), factor=1, units="m2 s kg-1"){more}'
    [done] = run(loaded(base, RAIN, recipe))
    assert done.error is None and done.path is not None
    want = (10.0 + np.arange(744) % 7).reshape(-1, 6).mean(1) * 1e-10  # the snow is 1e-5
    with xr.open_dataset(done.path) as ds:
        np.testing.assert_allclose(ds["prra"][:, 3], want, rtol=1e-5)


def test_cells_in_another_order_are_refused(precipitation):
    """They were subtracted by position: the snow of another place, without a word."""
    base, _ = precipitation
    change_snow(base, lambda ds: ds.isel(cell=slice(None, None, -1)))
    err = refused(base, "time_mean(pr) - time_mean(prsn)")
    assert "time_mean(prsn) doesn't fit the others" in err.message
    assert any("degrees off the other inputs' cells" in p for p in err.problems)


def test_a_sum_over_a_region_has_the_averages_inside(tmp_path):
    """Each average was checked without the sum around it, and refused for the region."""
    ice = "seaIce.siarea.tavg-u-hm-u.mon.nh"
    river = 'scale(time_mean(`runoff@fesom_3h`), factor=1, units="m-1 s")'
    out = tmp_path / "outdata"
    write_fesom(out, "runoff@fesom_3h", FESOM_UNITS["runoff"], value=7.0, days=31)
    write_fesom(out, "a_ice", "1", daily=True, days=31, value=0.5)
    grids = {"core3": str(mesh_diag(tmp_path / "core3"))}
    values = []
    for recipe in (
        "region_sum(time_mean(a_ice), cell_area)",
        f"region_sum(time_mean(a_ice) * {river}, cell_area)",
    ):
        [found] = diagnose(loaded(tmp_path, ice, recipe, grids=grids)).outputs
        values.append({s.name: s.status for s in found.stages})
    assert values[0] == values[1]
    assert set(values[1].values()) == {"ok"}


def test_the_units_are_those_of_the_inputs_as_written(precipitation):
    err = refused(precipitation[0], "time_mean(pr) * time_mean(prsn)")
    assert err.layer == "recipe"
    assert "kg m-2 s-1" in str(err)


def test_an_average_before_an_operation_that_is_not_linear_is_told(precipitation):
    base, _ = precipitation
    recipe = 'scale(wind_speed(time_mean(pr), time_mean(prsn)), factor=1, units="1")'
    [found] = diagnose(loaded(base, RAIN, recipe)).outputs
    notes = " ".join(n for s in found.stages for n in s.notes)
    assert "the recipe averages pr, prsn before wind_speed" in notes


def test_the_workbench_says_that_it_cannot():
    recipe = {RAIN: "time_mean(pr) - time_mean(prsn)"}
    with pytest.raises(MipwrightError, match="different time steps") as err:
        Workbench("awiesm3-lr", recipe).read(RAIN)
    assert "mipwright run can" in str(err.value)
