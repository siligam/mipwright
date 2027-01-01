"""The mass of the CO2 in the atmosphere, from the CO2 that the run was given."""

from dataclasses import replace

import awiesm3
import netCDF4
import numpy as np
import pytest
import xarray as xr
from awiesm3.openifs_co2 import GRID, READER
from test_run import runfile
from xios_files import variable, write, write_co2

from mipwright.errors import MipwrightError
from mipwright.record import find_record
from mipwright.run import run
from mipwright.runfile import RunFile

CO2_MASS = "atmos.co2mass.tavg-u-hm-u.mon.glb"
MODEL = awiesm3.model()


def geometry(path):
    return GRID.geometry(replace(MODEL.grids["oifs_co2"], path=str(path)), None)


def result(tmp_path, **grids):
    [done] = run(
        RunFile.load(
            runfile(
                tmp_path,
                select=[CO2_MASS],
                input={"directory": "outdata", "years": [1850, 1851], "grids": grids},
            )
        )
    )
    return done


def test_the_mass_is_that_of_the_air_times_the_co2_of_the_month(tmp_path):
    for year in (1850, 1851):
        cells = write(tmp_path / "outdata", "sp", "Pa", year=year, value=98000.0)
    co2 = write_co2(tmp_path / "co2.nc")
    done = result(tmp_path, oifs_regular_cells=str(cells), oifs_co2=str(co2))
    assert done.error is None
    air = 98000.0 * 4 * np.pi * 6371000.0**2 / 9.80665
    # 1 ppm more every month, and the number of a year at the end of its June
    ppm = 300.0 + np.arange(24) - 5
    with xr.open_dataset(done.path) as ds:
        assert ds["co2mass"].dims == ("time",)
        want = ppm * 1e-6 * 44.0095 / 28.9644 * air
        np.testing.assert_allclose(ds["co2mass"], want, rtol=1e-5)
        assert "radiation was given" in ds["co2mass"].attrs["comment"]
    record = find_record(str(done.path), tmp_path / "cmorized" / "records").record
    assert str(co2) in str(record)


def test_a_run_file_without_the_co2_is_told_when_to_give_it(tmp_path):
    cells = write(tmp_path / "outdata", "sp", "Pa")
    write(tmp_path / "outdata", "sp", "Pa", year=1851)
    error = str(result(tmp_path, oifs_regular_cells=str(cells)).error)
    assert "input.grids: {oifs_co2:" in error
    assert "Only for a run whose CO2 is prescribed" in error


def test_a_year_that_the_file_does_not_have_is_refused(tmp_path):
    files = [write(tmp_path, "sp", "Pa")]
    for years, absent in ((range(1850, 1853), 1849), (range(1849, 1851), 1851)):
        given = geometry(write_co2(tmp_path / f"{absent}.nc", years))
        with pytest.raises(MipwrightError, match=f"no value for {absent};"):
            READER.read(files, [variable("co2_given")], given)


def test_files_that_are_not_the_co2_of_each_year_are_refused(tmp_path):
    with pytest.raises(MipwrightError, match="has no co2 with only a time"):
        geometry(write(tmp_path, "sp", "Pa"))
    with pytest.raises(MipwrightError, match="can't read"):
        geometry(tmp_path / "nothing.nc")
    twice = write_co2(tmp_path / "twice.nc")
    with netCDF4.Dataset(twice, "a") as raw:
        raw["time"][1] = raw["time"][0] + 1
    with pytest.raises(MipwrightError, match="more than one co2 for a year"):
        geometry(twice)
