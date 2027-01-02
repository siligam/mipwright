"""The gases that the radiation was given: the mass of the CO2, three means over all the air, and
two gases on the model's levels."""

import os
from dataclasses import replace

import awiesm3
import netCDF4
import numpy as np
import pytest
import xarray as xr
from awiesm3.openifs_gases import (
    CLIMATOLOGY_GRID,
    CLIMATOLOGY_READER,
    GRID,
    LEVELS_GRID,
    LEVELS_READER,
    READER,
    in_columns,
    in_layers,
)
from test_model_levels import put
from test_official_checker import findings
from test_run import runfile
from xios_files import (
    variable,
    write,
    write_gas,
    write_gas_climatology,
    write_native,
    write_oifs_input,
)

from mipwright.errors import MipwrightError
from mipwright.record import find_record
from mipwright.run import run
from mipwright.runfile import RunFile
from mipwright.status import status

CO2_MASS = "atmos.co2mass.tavg-u-hm-u.mon.glb"
MODEL = awiesm3.model()
PRESSURE = 98000.0
# 20000 Pa with half as much as at the surface
SHARE = (20000.0 / 2 + PRESSURE - 20000.0) / PRESSURE


def geometry(path, grid="oifs_co2"):
    provider = CLIMATOLOGY_GRID if grid == "oifs_gas_climatology" else GRID
    return provider.geometry(replace(MODEL.grids[grid], path=str(path)), None)


def result(tmp_path, output=CO2_MASS, **grids):
    given = {"directory": "outdata", "years": [1850, 1851], "grids": grids}
    [done] = run(RunFile.load(runfile(tmp_path, select=[output], input=given)))
    return done


def pressures(tmp_path):
    for year in (1850, 1851):
        cells = write(tmp_path / "outdata", "sp", "Pa", year=year, value=PRESSURE)
    return cells


def test_the_mass_is_that_of_the_air_times_the_co2_in_it(tmp_path):
    cells, co2 = pressures(tmp_path), write_gas(tmp_path / "co2.nc")
    climatology = write_gas_climatology(tmp_path / "climatology.nc")
    grids = {"oifs_regular_cells": cells, "oifs_co2": co2, "oifs_gas_climatology": climatology}
    done = result(tmp_path, **{n: str(p) for n, p in grids.items()})
    assert done.error is None
    air = PRESSURE * 4 * np.pi * 6371000.0**2 / 9.80665
    # 1 ppm more every month, and the number of a year at the end of its June
    ppm = 300.0 + np.arange(24) - 5
    with xr.open_dataset(done.path) as ds:
        assert ds["co2mass"].dims == ("time",)
        want = SHARE * ppm * 1e-6 * 44.0095 / 28.9644 * air
        np.testing.assert_allclose(ds["co2mass"], want, rtol=1e-5)
        assert "radiation was given" in ds["co2mass"].attrs["comment"]
    record = str(find_record(str(done.path), tmp_path / "cmorized" / "records").record)
    assert str(co2) in record
    assert str(climatology) in record


@pytest.mark.parametrize(("gas", "units"), [("ch4", "ppb"), ("n2o", "ppb"), ("cfc12", "ppt")])
def test_the_mean_of_a_gas_is_over_all_the_air(tmp_path, gas, units):
    pressures(tmp_path)
    grids = {
        f"oifs_{gas}": str(write_gas(tmp_path / "gas.nc", gas, units=units)),
        "oifs_gas_climatology": str(write_gas_climatology(tmp_path / "climatology.nc")),
    }
    done = result(tmp_path, f"atmosChem.{gas}.tavg-u-hm-air.mon.glb", **grids)
    assert done.error is None
    with xr.open_dataset(done.path) as ds:
        np.testing.assert_allclose(ds[gas], SHARE * (300.0 + np.arange(24) - 5), rtol=1e-5)
        assert ds[gas].attrs["units"] == {"ppb": "1E-09", "ppt": "1E-12"}[units]
        assert "less of the gas higher up" in ds[gas].attrs["comment"]
    assert findings(done.path, gas) == {}


def in_air(tmp_path, values, pressure=PRESSURE):
    given = geometry(write_gas_climatology(tmp_path / "c.nc", values), "oifs_gas_climatology")
    file = write(tmp_path, "sp", "Pa", value=pressure)
    ds = CLIMATOLOGY_READER.read([file], [variable("ch4_in_air")], given)
    assert ds["ch4_in_air"].chunks is not None
    return ds["ch4_in_air"].values


def test_the_year_at_the_surface_is_what_cmip_gives(tmp_path):
    """Where the gas is the same at all heights, the months are more or less than the year's mean,
    by the climatology, and each goes over into the next."""
    months = np.array([1.0, 1, 1, 1, 1, 1, 3, 1, 1, 1, 1, 1])
    got = in_air(tmp_path, np.broadcast_to(months[:, None, None], (12, 3, 4)))
    want = np.ones(12)
    want[6] += 2 * 0.75 - 2 * (31 / (4 * 61) - 1 / 8)  # July: June is shorter, August is not
    want[[5, 7]] += 2 * np.array([30 / (4 * 61), 31 / (4 * 62)])
    np.testing.assert_allclose(got, want / months.mean(), rtol=1e-6)


def test_a_mountain_has_less_of_the_lowest_layers_above_it(tmp_path):
    values = np.broadcast_to(np.array([1.0, 2.0, 4.0])[:, None], (12, 3, 4))
    got = in_air(tmp_path, values, pressure=70000.0)
    column = (20000 * 1.0 + 40000 * 2.0 + 10000 * 4.0) / 4.0
    np.testing.assert_allclose(got, column / 70000.0, rtol=1e-6)


def test_the_rows_count_by_their_area(tmp_path):
    """Only the northern half has the gas, with a straight line in the sine of the latitude between
    the rows at 22.5 degrees south and north."""
    values = np.broadcast_to(np.array([0.0, 0.0, 1.0, 1.0]), (12, 3, 4))
    file = write(tmp_path, "sp", "Pa", value=PRESSURE)
    with xr.open_dataset(file, decode_times=False) as raw:
        lat = raw["lat"].values
    got = in_air(tmp_path, values)
    sine = np.sin(np.deg2rad(22.5))
    row = np.interp(np.sin(np.deg2rad(lat)), [-sine, sine], [0.0, 1.0])
    cuts = np.concatenate([[-90.0], (np.sort(lat)[1:] + np.sort(lat)[:-1]) / 2, [90.0]])
    size = np.diff(np.sin(np.deg2rad(cuts)))[np.argsort(np.argsort(lat))] / 2
    np.testing.assert_allclose(got, (row * size).sum() / 0.5, rtol=1e-6)


def test_a_run_file_without_the_files_is_told_which_are_missing(tmp_path):
    cells = str(pressures(tmp_path))
    climatology = str(write_gas_climatology(tmp_path / "climatology.nc"))
    error = str(result(tmp_path, oifs_regular_cells=cells, oifs_gas_climatology=climatology).error)
    assert "input.grids: {oifs_co2:" in error
    assert "Only for a run that follows this file year by year" in error
    co2 = str(write_gas(tmp_path / "co2.nc"))
    error = str(result(tmp_path, oifs_regular_cells=cells, oifs_co2=co2).error)
    assert "input.grids: {oifs_gas_climatology:" in error


def test_a_year_that_the_file_does_not_have_is_refused(tmp_path):
    files = [write(tmp_path, "sp", "Pa")]
    for years, absent in ((range(1850, 1853), 1849), (range(1849, 1851), 1851)):
        given = geometry(write_gas(tmp_path / f"{absent}.nc", years=years))
        with pytest.raises(MipwrightError, match=f"no value for {absent};"):
            READER.read(files, [variable("co2_given")], given)


def test_the_file_of_another_gas_is_refused(tmp_path):
    given = geometry(write_gas(tmp_path / "n2o.nc", "n2o", units="ppb"), "oifs_ch4")
    with pytest.raises(MipwrightError, match="grid oifs_ch4 has n2o, not ch4"):
        READER.read([write(tmp_path, "sp", "Pa")], [variable("ch4_given")], given)


def test_files_that_are_not_the_gas_of_each_year_are_refused(tmp_path):
    with pytest.raises(MipwrightError, match="isn't the file of one gas"):
        geometry(write(tmp_path, "sp", "Pa"))
    with pytest.raises(MipwrightError, match="can't read"):
        geometry(tmp_path / "nothing.nc")
    twice = write_gas(tmp_path / "twice.nc")
    with netCDF4.Dataset(twice, "a") as raw:
        raw["time"][1] = raw["time"][0] + 1
    with pytest.raises(MipwrightError, match="more than one co2 for a year"):
        geometry(twice)


def test_files_that_are_not_the_climatology_are_refused(tmp_path):
    with pytest.raises(MipwrightError, match="isn't OpenIFS's climatology"):
        geometry(write_gas(tmp_path / "co2.nc"), "oifs_gas_climatology")
    with pytest.raises(MipwrightError, match="can't read"):
        geometry(tmp_path / "nothing.nc", "oifs_gas_climatology")
    upside_down = write_gas_climatology(tmp_path / "c.nc")
    with netCDF4.Dataset(upside_down, "a") as raw:
        raw["pressure"][:] = raw["pressure"][::-1]
    with pytest.raises(MipwrightError, match="the pressure has to grow"):
        geometry(upside_down, "oifs_gas_climatology")


def test_a_climatology_with_its_pressure_in_other_units_is_refused(tmp_path):
    path = write_gas_climatology(tmp_path / "c.nc")
    with netCDF4.Dataset(path, "a") as raw:
        raw["pressure"][:] = raw["pressure"][:] / 100
        raw["pressure"].units = "hPa"
    with pytest.raises(MipwrightError, match="is in 'hPa', not in Pa"):
        geometry(path, "oifs_gas_climatology")


def test_a_pressure_in_other_units_is_refused(tmp_path):
    given = geometry(write_gas_climatology(tmp_path / "c.nc"), "oifs_gas_climatology")
    with pytest.raises(MipwrightError, match="in 'hPa', not in Pa"):
        CLIMATOLOGY_READER.read([write(tmp_path, "sp", "hPa")], [variable("co2_in_air")], given)


A, B = [0.0, 2000.0, 1000.0, 0.0], [0.0, 0.1, 0.6, 1.0]  # three levels, top first
HOURLY = {"hours": 1, "month": None, "operation": "average"}


@pytest.mark.parametrize("gas", ["ch4", "n2o"])
def test_a_gas_in_each_layer_is_what_lies_between_its_edges(tmp_path, gas):
    """The climatology has half as much above 20000 Pa as below."""
    out = tmp_path / "outdata"
    write(out, "sp", "Pa", value=PRESSURE)  # the months of CMIP's number
    put(out, "sp@oifs_1h", "Pa", lambda t: 90000.0 + 0 * t, **HOURLY)
    folder = write_oifs_input(tmp_path / "oifs-48r1", A, B)
    grids = {f"oifs_{gas}": str(write_gas(tmp_path / "gas.nc", gas, units="ppb"))}
    grids |= {"oifs_gas_levels": str(folder)}
    given = {"directory": "outdata", "years": [1850, 1850], "grids": grids}
    output = f"atmosChem.{gas}.tavg-al-hxy-u.mon.glb"
    [done] = run(RunFile.load(runfile(tmp_path, select=[output], input=given)))
    assert done.error is None
    # the edges are at 0, 11000, 55000 and 90000 Pa; the file begins at the ground
    share = np.array([1.0, (9000 * 0.5 + 35000) / 44000, 0.5])
    with xr.open_dataset(done.path) as ds:
        assert ds[gas].dims == ("time", "lev", "i")
        assert ds[gas].attrs["units"] == "mol mol-1"
        want = (300.0 + np.arange(12) - 5)[:, None] * share * 1e-9
        np.testing.assert_allclose(ds[gas][:, :, 0], want, rtol=1e-5)
        np.testing.assert_allclose(ds["ps"], 90000.0)
        np.testing.assert_allclose(ds["b"], [0.8, 0.35, 0.05])
        assert "less of the gas higher up" in " ".join(ds[gas].attrs["comment"].split())
    # the small grid has fewer cells than its label says
    assert {k for k in findings(done.path, gas) if "cell count" not in k} == set()


def test_a_replaced_climatology_makes_the_file_out_of_date(tmp_path):
    """The folder's files are in folders of their own; the provider names them (ADR 0101)."""
    out = tmp_path / "outdata"
    write(out, "sp", "Pa", value=PRESSURE)
    put(out, "sp@oifs_1h", "Pa", lambda t: 90000.0 + 0 * t, **HOURLY)
    folder = write_oifs_input(tmp_path / "oifs-48r1", A, B)
    (folder / "unrelated.nc").touch()
    grids = {"oifs_ch4": str(write_gas(tmp_path / "gas.nc", "ch4", units="ppb"))}
    grids |= {"oifs_gas_levels": str(folder)}
    given = {"directory": "outdata", "years": [1850, 1850], "grids": grids}
    output = "atmosChem.ch4.tavg-al-hxy-u.mon.glb"
    file = RunFile.load(runfile(tmp_path, select=[output], input=given))
    [done] = run(file)
    assert done.error is None
    grid = replace(MODEL.grids["oifs_gas_levels"], path=str(folder))
    table, climatology = LEVELS_GRID.grid_files(grid)
    record = find_record(str(done.path), tmp_path / "cmorized" / "records").record
    assert record["grid_files"]["oifs_gas_levels"] == [str(table), str(climatology)]
    assert record["grid_files"]["oifs_ch4"] == [grids["oifs_ch4"]]
    assert {str(table), str(climatology)} <= record["input_files"].keys()
    assert str(folder / "unrelated.nc") not in record["input_files"]
    (folder / "unrelated.nc").unlink()  # not read, so it doesn't matter
    [again] = run(file, missing=True)
    assert again.error is None
    date = climatology.stat().st_mtime - 60
    os.utime(climatology, (date, date))
    [again] = run(file, missing=True)
    assert again.error is not None
    [problem] = again.error.problems
    assert problem.startswith(f"{climatology}: was ")
    climatology.unlink()
    [now] = status(file).outputs  # opens no file, so the record has to show it
    assert (now.state, now.why) == ("out of date", (f"{climatology}: no longer there",))


def test_another_file_for_a_second_grid_makes_the_file_out_of_date(tmp_path):
    """The gas isn't on the output's own grid, so ``grid_path`` doesn't name its file."""
    out = tmp_path / "outdata"
    write(out, "sp", "Pa", value=PRESSURE)
    put(out, "sp@oifs_1h", "Pa", lambda t: 90000.0 + 0 * t, **HOURLY)
    folder = write_oifs_input(tmp_path / "oifs-48r1", A, B)
    first, second = (write_gas(tmp_path / f"{n}.nc", "ch4", units="ppb") for n in ("one", "two"))

    def given(gas):
        grids = {"oifs_ch4": str(gas), "oifs_gas_levels": str(folder)}
        data = {"directory": "outdata", "years": [1850, 1850], "grids": grids}
        select = ["atmosChem.ch4.tavg-al-hxy-u.mon.glb"]
        return RunFile.load(runfile(tmp_path, select=select, input=data))

    [done] = run(given(first))
    assert done.error is None
    [now] = status(given(first)).outputs
    assert now.state == "done"
    file = given(second)
    [now] = status(file).outputs
    assert (now.state, now.why) == (
        "out of date",
        (f"grid_files.oifs_ch4: another list, 1 no longer there and 1 new, such as {second}",),
    )
    [again] = run(file, missing=True)
    assert again.error is not None
    file = given(first)
    first.unlink()
    [now] = status(file).outputs
    assert (now.state, now.why) == ("out of date", (f"{first}: no longer there",))


def levels_geometry(path):
    grid = replace(MODEL.grids["oifs_gas_levels"], path=str(path) if path else None)
    return LEVELS_GRID.geometry(grid, None)


def test_the_layers_add_up_to_the_column(tmp_path):
    """Whatever the gas and the pressure are, no gas is lost between the edges."""
    random = np.random.default_rng(1)
    folder = write_oifs_input(tmp_path / "oifs", A, B, random.uniform(1, 2, (12, 3, 4)))
    above = levels_geometry(folder).fields["ch4"].sel(month=3)
    lat = np.array([-80.0, 10.0, 10.0, 55.0])
    pressure = np.array([68000.0, 101000.0, 99000.0, 85000.0])
    a, b = np.array(A), np.array(B)
    got = in_layers(above, lat, pressure, a, b)
    thickness = np.diff(a[:, None] + b[:, None] * pressure, axis=0)
    column = in_columns(above, lat, pressure[:, None])[:, 0]
    np.testing.assert_allclose((got * thickness).sum(0), column, rtol=1e-12)


def test_the_edges_are_those_of_the_mean_pressure_of_the_month(tmp_path):
    put(tmp_path, "sp@oifs_1h", "Pa", lambda t: 90000.0 + t, **HOURLY)
    given = levels_geometry(write_oifs_input(tmp_path / "oifs", A, B))
    files = sorted(tmp_path.rglob("atmos_1h_sfc_sp_*.nc"))
    ds = LEVELS_READER.read(files, [variable("ch4_in_layers")], given)
    assert ds["ch4_in_layers"].dims == ("time", "level", "cell")
    assert ds["ch4_in_layers"].chunksizes["time"] == (1,) * 12
    january = 90000 + (31 * 24 - 1) / 2
    upper, lower = 2000 + 0.1 * january, 1000 + 0.6 * january
    want = ((20000 - upper) * 0.5 + lower - 20000) / (lower - upper)
    np.testing.assert_allclose(ds["ch4_in_layers"][0, 1], want, rtol=1e-7)


def test_the_input_folder_has_to_be_given_and_have_both_files(tmp_path):
    with pytest.raises(MipwrightError, match=r"input.grids: \{oifs_gas_levels:"):
        levels_geometry(None)
    with pytest.raises(MipwrightError, match=r"can't read .*vtable_L91"):
        levels_geometry(tmp_path)
    folder = write_oifs_input(tmp_path / "oifs", A, B)
    next(folder.rglob("*.nc")).unlink()
    with pytest.raises(MipwrightError, match=r"can't read .*climatology_48r1\.nc"):
        levels_geometry(folder)


def test_hourly_pressure_in_other_units_is_refused(tmp_path):
    given = levels_geometry(write_oifs_input(tmp_path / "oifs", A, B))
    file = write_native(tmp_path, "sp@oifs_1h", "hPa", **HOURLY)
    with pytest.raises(MipwrightError, match="in 'hPa', not in Pa"):
        LEVELS_READER.read([file], [variable("ch4_in_layers")], given)
