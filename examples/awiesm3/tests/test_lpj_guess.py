"""LPJ-GUESS's text tables: what the reader makes of them, what it refuses, and the outputs."""

from dataclasses import replace

import numpy as np
import pytest
import xarray as xr
from awiesm3.lpj_guess import READER
from awiesm3.openifs_cells import OPENIFS_CELLS
from lpj_files import points, write_cells, write_lpj
from test_run import runfile
from xios_files import MODEL, variable

from mipwright.errors import MipwrightError
from mipwright.run import run
from mipwright.runfile import RunFile

LAND = [3, 9, 30]  # of 32 cells; cell 30 is west of Greenwich
CVEG = "land.cVeg.tavg-u-hxy-lnd.mon.glb"
GPP = "land.gpp.tavg-u-hxy-lnd.mon.glb"


def number(year, month, cell):
    """Another one for each year, month and cell."""
    return (year - 1850) * 100 + month + cell / 100


def cells(tmp_path):
    grid = replace(MODEL.grids["lpj_guess"], path=str(write_cells(tmp_path / "cells.nc")))
    return OPENIFS_CELLS.geometry(grid, None)


def read(tmp_path, *paths, name="cVeg"):
    return READER.read(paths, [variable(name)], cells(tmp_path))


def refused(tmp_path, *paths):
    with pytest.raises(MipwrightError) as err:
        read(tmp_path, *paths)
    assert err.value.layer == "model"
    return str(err.value)


def test_every_number_gets_to_its_cell_and_month(tmp_path):
    ds = read(tmp_path, write_lpj(tmp_path, "cVeg", LAND, number))
    assert ds["cVeg"].dims == ("time", "cell") and ds["cVeg"].shape == (60, 32)
    for c in range(32):
        want = [number(y, m, c) for y in range(1850, 1855) for m in range(1, 13)]
        got = ds["cVeg"].values[:, c]
        if c in LAND:
            np.testing.assert_allclose(got, want, atol=1e-9)
        else:
            assert np.isnan(got).all()
    february = ds["time_bounds"].values[2 * 12 + 1].astype("datetime64[D]").astype(str)
    assert february.tolist() == ["1852-02-01", "1852-03-01"]  # a leap year
    assert str(ds["time"].values[25])[:16] == "1852-02-15T12:00"
    assert ds["time"].encoding["calendar"] == "standard"
    assert ds["cVeg"].attrs["units"] == "kg m-2"
    assert ds["lat_vertices"].dims == ("cell", "vertex")


def test_files_of_several_periods_are_joined_in_time(tmp_path):
    late = write_lpj(tmp_path, "cVeg", LAND, number, period=(1855, 1859))
    ds = read(tmp_path, late, write_lpj(tmp_path, "cVeg", LAND, number))
    assert ds.sizes["time"] == 120 and (np.diff(ds["time"].values).astype(int) > 0).all()
    np.testing.assert_allclose(ds["cVeg"].values[:, 9][[0, 119]], [1.09, 912.09])


def test_the_folder_that_holds_the_year_is_found(tmp_path):
    early = write_lpj(tmp_path, "cVeg", LAND, number)
    last = write_lpj(tmp_path, "cVeg", LAND, number, period=(1855, 1856))  # a shorter one
    found = [READER.files(variable("cVeg"), tmp_path, y) for y in (1850, 1854, 1855, 1856)]
    assert found == [[early], [early], [last], [last]]
    [missing] = READER.files(variable("cVeg"), tmp_path, 1857)
    assert "1857" in str(missing) and not missing.is_file()
    (tmp_path / "lpj_guess" / "18540101-18581231").mkdir()
    with pytest.raises(MipwrightError, match="1854 is in several folders"):
        READER.files(variable("cVeg"), tmp_path, 1854)


def test_a_point_that_is_no_cell_is_refused(tmp_path):
    path = write_lpj(tmp_path, "cVeg", LAND, number)
    lon = points()[3, 0]  # no other point has this number
    path.write_text(path.read_text().replace(f"{lon:13.6f}", f"{lon + 0.01:13.6f}"))
    assert "1 of 3 points are not the centre of a cell" in refused(tmp_path, path)


def test_rows_missing_or_twice_are_refused(tmp_path):
    path = write_lpj(tmp_path, "cVeg", LAND, number)
    lines = path.read_text().splitlines(keepends=True)
    path.write_text("".join(lines[:-1]))
    assert "1 points without a row for one of the years, 0 with several" in refused(tmp_path, path)
    path.write_text("".join([*lines, lines[1]]))
    assert "0 points without a row for one of the years, 1 with several" in refused(tmp_path, path)


@pytest.mark.parametrize(
    ("old", "new", "said"),
    [
        ("Jan", "Day", "its columns are Lon Lat Year Day Feb"),
        ("1.0900", "  **  ", "can't read"),
        ("1.0900", "   nan", "values that aren't numbers"),
    ],
)
def test_a_file_that_is_no_table_of_months_is_refused(tmp_path, old, new, said):
    path = write_lpj(tmp_path, "cVeg", LAND, number, period=(1850, 1850))
    path.write_text(path.read_text().replace(old, new, 1))
    assert said in refused(tmp_path, path)


def test_an_empty_or_unfinished_file_is_refused(tmp_path):
    path = write_lpj(tmp_path, "cVeg", LAND, number)
    text = path.read_text()
    path.write_text("")
    assert "its columns are missing" in refused(tmp_path, path)
    path.write_text(text.splitlines()[0] + "\n")
    assert "no rows" in refused(tmp_path, path)
    path.write_text(text[:-30])
    assert "can't read" in refused(tmp_path, path)


def test_the_same_year_in_two_files_is_refused(tmp_path):
    paths = [
        write_lpj(tmp_path, "cVeg", LAND, number, period=p) for p in ((1850, 1854), (1854, 1855))
    ]
    assert "a year is in several files" in refused(tmp_path, *paths)


def test_the_cells_need_a_native_openifs_file(tmp_path):
    grid = MODEL.grids["lpj_guess"]
    with pytest.raises(MipwrightError, match="doesn't say where its cells are"):
        OPENIFS_CELLS.geometry(grid, None)
    regular = tmp_path / "regular.nc"
    xr.Dataset(coords={"lat": [0.0, 1.0], "lon": [0.0, 1.0]}).to_netcdf(regular)
    with pytest.raises(MipwrightError, match=r"not on OpenIFS's native grid .*no bounds_lat"):
        OPENIFS_CELLS.geometry(replace(grid, path=str(regular)), None)
    with pytest.raises(MipwrightError, match="can't read"):
        OPENIFS_CELLS.geometry(replace(grid, path=str(tmp_path / "none.nc")), None)


def test_a_run_writes_its_years_only(tmp_path):
    write_lpj(tmp_path / "outdata", "cVeg", LAND, number)
    write_lpj(tmp_path / "outdata", "gpp", LAND, lambda y, m, c: 1e-8 * m, places=14)
    given = {
        "directory": "outdata",
        "years": [1851, 1852],
        "grids": {"lpj_guess": str(write_cells(tmp_path / "cells.nc"))},
    }
    path = runfile(tmp_path, select=[CVEG, GPP], input=given)
    outcomes = {o.branded: o for o in run(RunFile.load(path))}
    assert [o.error for o in outcomes.values()] == [None, None]
    path = outcomes[CVEG].path
    assert path is not None and path.name.endswith("_185101-185212.nc")
    with xr.open_dataset(outcomes[CVEG].path) as ds:
        land = ds["cVeg"].values[:, LAND]
        want = [[number(y, m, c) for c in LAND] for y in (1851, 1852) for m in range(1, 13)]
        np.testing.assert_allclose(land, want, rtol=1e-6)
        assert np.isnan(np.delete(ds["cVeg"].values, LAND, axis=1)).all()
        assert ds["cVeg"].attrs["cell_methods"] == "area: mean where land time: mean"
    with xr.open_dataset(outcomes[GPP].path) as ds:
        np.testing.assert_allclose(ds["gpp"].values[:12, 9], 1e-8 * np.arange(1, 13), rtol=1e-6)
