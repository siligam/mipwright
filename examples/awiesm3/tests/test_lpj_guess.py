"""LPJ-GUESS's text tables: what the reader makes of them, what it refuses, and the outputs."""

from dataclasses import replace

import numpy as np
import pytest
import xarray as xr
from awiesm3 import lpj_guess
from awiesm3.lpj_guess import READER
from awiesm3.openifs_cells import OPENIFS_CELLS
from lpj_files import LAYERS, points, write_cells, write_lpj
from test_run import runfile
from xios_files import MODEL, variable

from mipwright.diagnose import diagnose
from mipwright.errors import MipwrightError
from mipwright.run import run
from mipwright.runfile import RunFile
from mipwright.status import status

LAND = [3, 9, 30]  # of 32 cells; cell 30 is west of Greenwich
CVEG = "land.cVeg.tavg-u-hxy-lnd.mon.glb"
GPP = "land.gpp.tavg-u-hxy-lnd.mon.glb"
CSOILPOOLS = "land.cSoilPools.tavg-u-hxy-lnd.mon.glb"
FRACLUT = "land.fracLut.tpt-u-hxy-u.mon.glb"
TSL = "land.tsl.tavg-sl-hxy-lnd.mon.glb"
TSL_DAY = "tsl@lpj_day"
GPPLUT = "land.gppLut.tavg-u-hxy-multi.mon.glb"
LANDUSE = {"psl": 0.1, "crp": 0.2, "pst": 0.3, "urb": 0.4}  # in the order of the files


def number(year, month, cell):
    """Another one for each year, month and cell."""
    return (year - 1850) * 100 + month + cell / 100


def small(year, month, cell):
    """The same for years far from 1850, whose numbers would fill the columns."""
    return year % 100 + month / 100 + cell / 10000


def by_landuse(year, month, cell, name):
    return number(year, month, cell) + LANDUSE[name] / 100


def cells(tmp_path):
    grid = replace(MODEL.grids["lpj_guess"], path=str(write_cells(tmp_path / "cells.nc")))
    return OPENIFS_CELLS.geometry(grid, None)


def read(tmp_path, *paths, name="cVeg"):
    return READER.read(paths, [variable(name)], cells(tmp_path))


def refused(tmp_path, *paths, name="cVeg"):
    with pytest.raises(MipwrightError) as err:
        read(tmp_path, *paths, name=name)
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


def test_each_land_use_type_is_found_by_its_name(tmp_path):
    path = write_lpj(tmp_path, "gppLut", LAND, by_landuse)
    ds = read(tmp_path, path, name="gppLut")
    assert ds["gppLut"].dims == ("time", "category", "cell")
    assert ds["gppLut"].shape == (60, 4, 32)
    named = {"psl": "primary_and_secondary_land", "crp": "crops", "pst": "pastures", "urb": "urban"}
    for short, name in named.items():
        got = ds["gppLut"].sel(category=name).values
        want = [
            [by_landuse(y, m, c, short) for c in LAND]
            for y in range(1850, 1855)
            for m in range(1, 13)
        ]
        np.testing.assert_allclose(got[:, LAND], want, atol=1e-9)
        assert np.isnan(np.delete(got, LAND, axis=1)).all()
    # The same table with its columns in another order.
    rows = [line.split() for line in path.read_text().splitlines()]
    path.write_text("\n".join(" ".join([*r[:4], r[7], r[5], r[4], r[6]]) for r in rows) + "\n")
    xr.testing.assert_identical(read(tmp_path, path, name="gppLut"), ds)


@pytest.mark.parametrize(
    ("old", "new", "said"),
    [
        ("  crp", "  ice", "its columns are Lon Lat Year Mth psl ice pst urb; this reader knows"),
        ("  Mth", "  Day", "its columns are Lon Lat Year Day psl crp pst urb"),
        (" 1850    3", " 1850    4", "a point doesn't have each month of a year once"),
    ],
)
def test_another_table_of_land_use_is_refused(tmp_path, old, new, said):
    path = write_lpj(tmp_path, "gppLut", LAND, by_landuse, period=(1850, 1850))
    text = path.read_text()
    assert old in text
    path.write_text(text.replace(old, new, 1))
    assert said in refused(tmp_path, path, name="gppLut")


def test_a_missing_month_is_refused(tmp_path):
    path = write_lpj(tmp_path, "gppLut", LAND, by_landuse)
    path.write_text("".join(path.read_text().splitlines(keepends=True)[:-1]))
    assert "a point doesn't have each month" in refused(tmp_path, path, name="gppLut")
    months = write_lpj(tmp_path, "cVeg", LAND, number)
    path.write_text(months.read_text())
    assert "this reader knows Lon Lat Year Mth psl" in refused(tmp_path, path, name="gppLut")


def test_files_of_several_periods_are_joined_in_time(tmp_path):
    late = write_lpj(tmp_path, "cVeg", LAND, number, period=(1855, 1859))
    ds = read(tmp_path, late, write_lpj(tmp_path, "cVeg", LAND, number))
    assert ds.sizes["time"] == 120 and (np.diff(ds["time"].values).astype(int) > 0).all()
    np.testing.assert_allclose(ds["cVeg"].values[:, 9][[0, 119]], [1.09, 912.09])


def test_values_are_read_when_they_are_needed(tmp_path, monkeypatch):
    early = write_lpj(tmp_path, "cVeg", LAND, number)
    late = write_lpj(tmp_path, "cVeg", LAND, number, period=(1855, 1859))
    parsed = []

    def table(path, columns):
        parsed.append(path)
        return lpj_guess_table(path, columns)

    lpj_guess_table = lpj_guess.table
    monkeypatch.setattr(lpj_guess, "table", table)
    ds = read(tmp_path, early, late)
    assert parsed == [early, late]  # checked when opened
    parsed.clear()
    np.testing.assert_allclose(ds["cVeg"][-1, 9].values, 912.09)
    assert parsed == [late]
    parsed.clear()
    ds["cVeg"].load()
    assert sorted(parsed) == [early, late]  # once each, not once for each month


def test_a_file_that_changes_after_it_was_opened_is_refused(tmp_path):
    path = write_lpj(tmp_path, "cVeg", LAND, number)
    ds = read(tmp_path, path)
    path.write_text(path.read_text().replace(" 1854 ", " 1855 "))
    with pytest.raises(MipwrightError, match="has other years than when it was opened"):
        ds["cVeg"].load()


@pytest.mark.parametrize("first", [1600, 1675, 2259, 2300])
def test_years_that_numpy_s_nanoseconds_can_t_hold(tmp_path, first):
    path = write_lpj(tmp_path, "cVeg", LAND, small, period=(first, first + 4))
    ds = read(tmp_path, path)
    edges = [(t.year, t.month, t.day) for t in ds["time_bounds"].values[:, 0]]
    assert edges == [(y, m, 1) for y in range(first, first + 5) for m in range(1, 13)]
    assert (ds["time_bounds"].values[1:, 0] == ds["time_bounds"].values[:-1, 1]).all()
    last = ds["time_bounds"].values[-1, 1]
    assert (last.year, last.month, last.day) == (first + 5, 1, 1)
    assert str(ds["time"].values[0]) == f"{first}-01-16 12:00:00"
    np.testing.assert_allclose(ds["cVeg"].values[-1, 9], small(first + 4, 12, 9))


def test_a_run_writes_years_after_2261(tmp_path):
    for period in ((2255, 2259), (2260, 2264)):
        write_lpj(tmp_path / "outdata", "cVeg", LAND, small, period=period)
    given = {
        "directory": "outdata",
        "years": [2259, 2262],
        "grids": {"lpj_guess": str(write_cells(tmp_path / "cells.nc"))},
    }
    [outcome] = run(RunFile.load(runfile(tmp_path, select=[CVEG], input=given)))
    assert outcome.error is None and outcome.path is not None
    assert outcome.path.name.endswith("_225901-226212.nc")
    with xr.open_dataset(
        outcome.path, decode_times=xr.coders.CFDatetimeCoder(use_cftime=True)
    ) as ds:
        assert [t.year for t in ds["time"].values[::12]] == [2259, 2260, 2261, 2262]
        want = [small(y, m, 9) for y in range(2259, 2263) for m in range(1, 13)]
        np.testing.assert_allclose(ds["cVeg"].values[:, 9], want, rtol=1e-6)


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


def day_number(year, day, cell):
    """Another one for each year, day and cell."""
    return (year - 1850) * 1000 + day + cell / 100


def test_every_day_gets_to_its_cell_and_date(tmp_path):
    ds = read(tmp_path, write_lpj(tmp_path, "lai", LAND, day_number), name="lai")
    assert ds["lai"].dims == ("time", "cell") and ds["lai"].shape == (5 * 365 + 1, 32)
    days = [(y, d) for y in range(1850, 1855) for d in range(1, 367 if y == 1852 else 366)]
    want = [[day_number(y, d, c) for c in LAND] for y, d in days]
    np.testing.assert_allclose(ds["lai"].values[:, LAND], want, atol=1e-9)
    assert np.isnan(np.delete(ds["lai"].values, LAND, axis=1)).all()
    leap = 2 * 365 + 59  # the 60th day of 1852
    bounds = ds["time_bounds"].values.astype("datetime64[D]").astype(str)
    assert bounds[leap].tolist() == ["1852-02-29", "1852-03-01"]
    assert bounds[-1].tolist() == ["1854-12-31", "1855-01-01"]
    assert str(ds["time"].values[leap])[:16] == "1852-02-29T12:00"
    assert ds["lai"].attrs["units"] == "1"


def test_a_daily_file_is_the_same_in_pieces(tmp_path, monkeypatch):
    path = write_lpj(tmp_path, "lai", LAND, day_number)
    whole = read(tmp_path, path, name="lai").load()
    monkeypatch.setattr(lpj_guess, "ROWS", 1000)  # of 5478
    xr.testing.assert_identical(read(tmp_path, path, name="lai").load(), whole)


@pytest.mark.parametrize("first", [1600, 2259])
def test_days_of_years_that_numpy_s_nanoseconds_can_t_hold(tmp_path, first):
    path = write_lpj(
        tmp_path, "lai", LAND, lambda y, d, c: y % 100 + d / 1000, period=(first, first + 4)
    )
    ds = read(tmp_path, path, name="lai")
    bounds = ds["time_bounds"].values
    assert len(bounds) == 5 * 365 + 1 + (first == 1600)  # 1600 and 1604, or 2260
    assert (bounds[1:, 0] == bounds[:-1, 1]).all()
    assert str(bounds[0, 0]) == f"{first}-01-01 00:00:00"
    assert str(bounds[-1, 1]) == f"{first + 5}-01-01 00:00:00"
    np.testing.assert_allclose(
        ds["lai"].values[-1, 9], (first + 4) % 100 + 0.365 + 0.001 * (first == 1600)
    )


@pytest.mark.parametrize(
    ("old", "new", "said"),
    [
        ("Total", "  psl", "its columns are Lon Lat Year Day psl; this reader knows"),
        (" 1850   60", " 1850   61", "a point doesn't have each day of a year once"),
        (" 1850  365", " 1850  366", "a point doesn't have each day of a year once"),
        (" 1850    1", " 1850    0", "a point doesn't have each day of a year once"),
        (" 1850   60", " 1850  6.5", "can't read"),
        ("   60.0900", "      nan", "values that aren't numbers"),
        ("   60.0900", "         ", "values that aren't numbers"),
        ("   60.0900", "  60.09 1", "can't read"),
    ],
)
def test_another_daily_table_is_refused(tmp_path, old, new, said):
    path = write_lpj(tmp_path, "lai", LAND, day_number, period=(1850, 1850))
    text = path.read_text()
    assert old in text
    path.write_text(text.replace(old, new, 1))
    assert said in refused(tmp_path, path, name="lai")


def test_a_daily_file_without_some_rows_is_refused(tmp_path):
    path = write_lpj(tmp_path, "lai", LAND, day_number, period=(1850, 1850))
    lines = path.read_text().splitlines(keepends=True)
    path.write_text("".join(lines[:-1]))
    assert "a point doesn't have each day" in refused(tmp_path, path, name="lai")
    path.write_text(lines[0])
    assert "no rows" in refused(tmp_path, path, name="lai")


def test_a_daily_file_that_changes_after_it_was_opened_is_refused(tmp_path):
    path = write_lpj(tmp_path, "lai", LAND, day_number, period=(1850, 1850))
    ds = read(tmp_path, path, name="lai")
    path.write_text(path.read_text().replace(" 1850 ", " 1851 "))
    with pytest.raises(MipwrightError, match="other years or points than when it was opened"):
        ds["lai"].load()


def test_daily_categories_are_refused(tmp_path):
    path = write_lpj(tmp_path, "lai", LAND, day_number, period=(1850, 1850))
    crops = replace(variable("lai"), categories={"Total": "crops"})
    with pytest.raises(MipwrightError, match="this reader takes no categories by day"):
        READER.read([path], [crops], cells(tmp_path))


def test_a_run_writes_the_leaf_area_of_days_and_months(tmp_path):
    write_lpj(tmp_path / "outdata", "lai", LAND, day_number)
    given = {
        "directory": "outdata",
        "years": [1852, 1852],
        "grids": {"lpj_guess": str(write_cells(tmp_path / "cells.nc"))},
    }
    names = [f"land.lai.tavg-u-hxy-lnd.{f}.glb" for f in ("day", "mon")]
    outcomes = {
        o.branded: o for o in run(RunFile.load(runfile(tmp_path, select=names, input=given)))
    }
    assert [o.error for o in outcomes.values()] == [None, None]
    with xr.open_dataset(outcomes[names[0]].path) as ds:
        want = [day_number(1852, d, 9) for d in range(1, 367)]
        np.testing.assert_allclose(ds["lai"].values[:, 9], want, rtol=1e-6)
    with xr.open_dataset(outcomes[names[1]].path) as ds:
        assert ds["lai"].attrs["cell_methods"] == "area: mean where land time: mean"
        january, february = day_number(1852, 16, 9), day_number(1852, 46, 9)  # the middle days
        np.testing.assert_allclose(ds["lai"].values[:2, 9], [january, february], rtol=1e-6)
        assert np.isnan(np.delete(ds["lai"].values, LAND, axis=1)).all()


def test_litter_is_written_without_the_coarse_woody_debris(tmp_path):
    amounts = {"cLitter": 5.0, "cLitterSurf": 3.5, "cLitterCwd": 3.0}
    for name, amount in amounts.items():
        value = lambda y, m, c, amount=amount: amount * m  # noqa: E731
        write_lpj(tmp_path / "outdata", name, LAND, value)
    given = {
        "directory": "outdata",
        "years": [1851, 1851],
        "grids": {"lpj_guess": str(write_cells(tmp_path / "cells.nc"))},
    }
    names = [f"land.{n}.tavg-u-hxy-lnd.mon.glb" for n in ("cLitter", "cLitterSurf")]
    outcomes = {
        o.branded: o for o in run(RunFile.load(runfile(tmp_path, select=names, input=given)))
    }
    months = np.arange(1, 13)
    for branded, each in zip(names, (2.0, 0.5), strict=True):
        assert outcomes[branded].error is None
        with xr.open_dataset(outcomes[branded].path) as ds:
            np.testing.assert_allclose(
                ds[branded.split(".")[1]].values[:, 9], each * months, rtol=1e-6
            )


def test_nitrogen_in_plants_and_on_land_is_the_sum_of_its_parts(tmp_path):
    plants = {"nLeaf": 1.0, "nRoot": 2.0, "nStem": 4.0, "nOther": 8.0}
    others = {"nLitter": 16.0, "nSoil": 32.0, "nMineral": 64.0, "nProduct": 128.0}
    wood = {"nLitterCwd": 10.0, "nLitterSurf": 13.0}
    for name, amount in (plants | others | wood).items():
        value = lambda y, m, c, amount=amount: amount * m  # noqa: E731
        write_lpj(tmp_path / "outdata", name, LAND, value)
    given = {
        "directory": "outdata",
        "years": [1851, 1851],
        "grids": {"lpj_guess": str(write_cells(tmp_path / "cells.nc"))},
    }
    want = {"nVeg": 15.0, "nLand": 255.0, "nLitter": 6.0, "nLitterSurf": 3.0}
    names = [f"land.{n}.tavg-u-hxy-lnd.mon.glb" for n in want]
    outcomes = {
        o.branded: o for o in run(RunFile.load(runfile(tmp_path, select=names, input=given)))
    }
    for branded, (name, each) in zip(names, want.items(), strict=True):
        assert outcomes[branded].error is None
        with xr.open_dataset(outcomes[branded].path) as ds:
            np.testing.assert_allclose(ds[name].values[:, 9], each * np.arange(1, 13), rtol=1e-6)
            # the parts have the store of grasses and crops twice, and the file says so
            assert ("Note: The sum of nLeaf" in ds[name].comment) == (name == "nVeg")


def test_what_is_lost_is_gas_and_leaching_only(tmp_path):
    amounts = {
        "fNgas": 1e-9,
        "fNleach": 4e-9,
        "fN2O": 2e-10,
        "fNnetmin": -3e-9,
        "fCLandToOcean": 7e-9,
    }
    for name, amount in amounts.items():
        value = lambda y, m, c, amount=amount: amount * m  # noqa: E731
        write_lpj(tmp_path / "outdata", name, LAND, value, places=14)
    given = {
        "directory": "outdata",
        "years": [1851, 1851],
        "grids": {"lpj_guess": str(write_cells(tmp_path / "cells.nc"))},
    }
    want = {
        "fNloss": 5e-9,
        "fNLandToOcean": 4e-9,
        "fN2O": 2e-10,
        "fNnetmin": -3e-9,
        "fCLandToOcean": 7e-9,
    }
    names = [f"land.{n}.tavg-u-hxy-lnd.mon.glb" for n in want]
    outcomes = {
        o.branded: o for o in run(RunFile.load(runfile(tmp_path, select=names, input=given)))
    }
    for branded, (name, each) in zip(names, want.items(), strict=True):
        assert outcomes[branded].error is None
        with xr.open_dataset(outcomes[branded].path) as ds:
            np.testing.assert_allclose(ds[name].values[:, 9], each * np.arange(1, 13), rtol=1e-6)


def test_water_from_the_soil_is_what_leaves_and_transpiration_leave_over(tmp_path):
    """There is no daily table for the soil alone. The monthly one is the model's own."""
    daily = {"evspsbl_lpj": 9e-6, "ec": 2e-6, "tran@lpj_day": 4e-6, "evspsblpot@lpj_day": 2e-5}
    months = {"evspsblveg": 1e-6, "evspsblsoi": 5e-6, "tran@lpj_mon": 7e-6}
    for name, amount in (daily | months).items():
        value = lambda y, m, c, amount=amount: amount * m  # noqa: E731
        write_lpj(tmp_path / "outdata", name, LAND, value, places=12)
    given = {
        "directory": "outdata",
        "years": [1851, 1851],
        "grids": {"lpj_guess": str(write_cells(tmp_path / "cells.nc"))},
    }
    want = {
        "land.evspsblveg.tavg-u-hxy-u.day.glb": 2e-6,
        "land.evspsblsoi.tavg-u-hxy-u.day.glb": 3e-6,
        "land.evspsblpot.tavg-u-hxy-lnd.day.glb": 2e-5,
        "land.evspsblveg.tavg-u-hxy-lnd.mon.glb": 1e-6,
        "land.prveg.tavg-u-hxy-lnd.mon.glb": 1e-6,
        "land.evspsblsoi.tavg-u-hxy-lnd.mon.glb": 5e-6,
        "land.tran.tavg-u-hxy-lnd.mon.glb": 7e-6,
    }
    outcomes = {
        o.branded: o for o in run(RunFile.load(runfile(tmp_path, select=list(want), input=given)))
    }
    for branded, each in want.items():
        assert outcomes[branded].error is None
        name = branded.split(".")[1]
        with xr.open_dataset(outcomes[branded].path) as ds:
            steps = np.arange(1, ds.sizes["time"] + 1)
            np.testing.assert_allclose(ds[name].values[:, 9], each * steps, rtol=1e-5)
            assert np.isnan(np.delete(ds[name].values, LAND, axis=1)).all()
            assert ("Note: From the vegetation model" in ds[name].comment) == (
                name not in ("prveg", "evspsblpot")
            )


def test_tiny_fluxes_stay_as_they_are(tmp_path):
    """Nitrogen deposition is below 1e-10 kg m-2 s-1 everywhere: nothing may take that for 0."""
    fluxes = {3: 4e-14, 9: 5.6e-11, 30: 0.0}
    write_lpj(tmp_path / "outdata", "fNdep", LAND, lambda y, m, c: fluxes[c] * m, places=16)
    given = {
        "directory": "outdata",
        "years": [1851, 1851],
        "grids": {"lpj_guess": str(write_cells(tmp_path / "cells.nc"))},
    }
    select = ["land.fNdep.tavg-u-hxy-lnd.mon.glb"]
    [outcome] = run(RunFile.load(runfile(tmp_path, select=select, input=given)))
    assert outcome.error is None and outcome.path is not None
    with xr.open_dataset(outcome.path) as ds:
        values = ds["fNdep"].values
    for cell, each in fluxes.items():
        np.testing.assert_allclose(values[:, cell], each * np.arange(1, 13), rtol=1e-6)
    assert np.isnan(np.delete(values, LAND, axis=1)).all()  # no land is missing, not 0


def test_a_run_writes_land_use_in_cmip_s_order(tmp_path):
    def value(year, month, cell, name):
        return 0.0 if name == "urb" else month * 1e-8 + LANDUSE[name] * 1e-9

    write_lpj(tmp_path / "outdata", "gppLut", LAND, value, places=14)
    given = {
        "directory": "outdata",
        "years": [1851, 1851],
        "grids": {"lpj_guess": str(write_cells(tmp_path / "cells.nc"))},
    }
    [outcome] = run(RunFile.load(runfile(tmp_path, select=[GPPLUT], input=given)))
    assert outcome.error is None
    with xr.open_dataset(outcome.path) as ds:
        assert ds["gppLut"].dims[:2] == ("time", "landuse")
        names = [n.decode() if isinstance(n, bytes) else str(n) for n in ds["sector"].values]
        assert names == ["primary_and_secondary_land", "pastures", "crops", "urban"]
        want = [[value(1851, m, 9, n) for n in ("psl", "pst", "crp", "urb")] for m in range(1, 13)]
        np.testing.assert_allclose(ds["gppLut"].values[:, :, 9], want, rtol=1e-6)
        assert (ds["gppLut"].values[:, 3, LAND] == 0).all()  # no area: the model's 0 stays


def test_a_run_writes_the_areas_without_time_bounds(tmp_path):
    def value(year, month, cell, name):
        return 100 * LANDUSE[name] + (year - 1850) * (1 if name == "crp" else -1)

    write_lpj(tmp_path / "outdata", "fracLut", LAND, value)
    given = {
        "directory": "outdata",
        "years": [1851, 1852],
        "grids": {"lpj_guess": str(write_cells(tmp_path / "cells.nc"))},
    }
    [outcome] = run(RunFile.load(runfile(tmp_path, select=[FRACLUT], input=given)))
    assert outcome.error is None and outcome.path is not None
    assert outcome.path.name.endswith("_185101-185212.nc")
    with xr.open_dataset(outcome.path) as ds:
        assert "time_bnds" not in ds.variables and "bounds" not in ds["time"].attrs
        stamps = ds["time"].values.astype("datetime64[h]").astype(str)
        assert stamps[[0, 11, 13, 23]].tolist() == [
            "1851-01-16T12",
            "1851-12-16T12",
            "1852-02-15T12",
            "1852-12-16T12",
        ]
        assert ds["fracLut"].attrs["cell_methods"] == "area: mean time: point"
        want = [
            [value(y, 1, 9, n) for n in ("psl", "pst", "crp", "urb")]
            for y in (1851, 1852)
            for _ in range(12)
        ]
        np.testing.assert_allclose(ds["fracLut"].values[:, :, 9], want, rtol=1e-6)


def of_year(year, cell, name):
    return (year - 1850) + cell / 100 + LANDUSE[name]


def test_the_state_at_the_end_of_each_year_is_stamped_at_its_last_instant(tmp_path):
    path = write_lpj(tmp_path, "cVegLut", LAND, of_year)
    ds = read(tmp_path, path, name="cVegLut")
    assert ds["cVegLut"].dims == ("time", "category", "cell")
    assert ds["cVegLut"].shape == (5, 4, 32)
    assert "time_bounds" not in ds.variables
    stamps = ds["time"].values.astype("datetime64[h]").astype(str)
    assert stamps.tolist() == [f"{y}-01-01T00" for y in range(1851, 1856)]
    for short, name in variable("cVegLut").categories.items():
        want = [[of_year(y, c, short) for c in LAND] for y in range(1850, 1855)]
        np.testing.assert_allclose(ds["cVegLut"].sel(category=name).values[:, LAND], want)
    assert np.isnan(np.delete(ds["cVegLut"].values, LAND, axis=2)).all()


def test_the_end_of_a_year_that_numpy_s_nanoseconds_can_t_hold(tmp_path):
    path = write_lpj(tmp_path, "cVegLut", LAND, lambda y, c, n: 1.0, period=(2300, 2304))
    stamps = read(tmp_path, path, name="cVegLut")["time"].values
    assert [str(t) for t in stamps[:2]] == ["2301-01-01 00:00:00", "2302-01-01 00:00:00"]


def test_a_yearly_file_with_a_missing_or_double_year_is_refused(tmp_path):
    path = write_lpj(tmp_path, "cVegLut", LAND, of_year)
    lines = path.read_text().splitlines(keepends=True)
    path.write_text("".join(lines[:-1]))
    assert "1 points without a row for one of the years" in refused(tmp_path, path, name="cVegLut")
    path.write_text("".join([*lines, lines[-1]]))
    assert "1 with several" in refused(tmp_path, path, name="cVegLut")


def test_a_monthly_file_is_no_yearly_one(tmp_path):
    path = write_lpj(tmp_path, "gppLut", LAND, by_landuse)
    assert "this reader knows Lon Lat Year psl crp pst urb" in refused(
        tmp_path, path.rename(path.with_name("cVegLut_yearly.out")), name="cVegLut"
    )


@pytest.mark.parametrize("change", [{"categories": {}}, {"time_method": "mean"}])
def test_other_yearly_streams_are_refused(tmp_path, change):
    path = write_lpj(tmp_path, "cVegLut", LAND, of_year)
    with pytest.raises(MipwrightError, match="only with categories and time_method: point"):
        READER.read([path], [replace(variable("cVegLut"), **change)], cells(tmp_path))


def test_a_run_writes_land_use_at_the_end_of_the_year(tmp_path):
    names = ("fracLut", "cVegLut", "cSoilLut", "cProductLut")
    files = {n: n if n != "fracLut" else "fracLut@lpj_yr_landuse" for n in names}
    for i, name in enumerate(names):
        value = lambda y, c, n, i=i: 10 * i + of_year(y, c, n)  # noqa: E731
        write_lpj(tmp_path / "outdata", files[name], LAND, value)
    given = {
        "directory": "outdata",
        "years": [1851, 1852],
        "grids": {"lpj_guess": str(write_cells(tmp_path / "cells.nc"))},
    }
    select = [f"land.{n}.tpt-u-hxy-{'u' if n == 'fracLut' else 'multi'}.yr.glb" for n in names]
    outcomes = {
        o.branded: o for o in run(RunFile.load(runfile(tmp_path, select=select, input=given)))
    }
    for i, (name, branded) in enumerate(zip(names, select, strict=True)):
        assert outcomes[branded].error is None
        path = outcomes[branded].path
        assert path is not None and path.name.endswith("_1852-1853.nc")
        with xr.open_dataset(path) as ds:
            assert "time_bnds" not in ds.variables
            stamps = ds["time"].values.astype("datetime64[h]").astype(str)
            assert stamps.tolist() == ["1852-01-01T00", "1853-01-01T00"]
            want = [
                [10 * i + of_year(y, 9, n) for n in ("psl", "pst", "crp", "urb")]
                for y in (1851, 1852)
            ]
            np.testing.assert_allclose(ds[name].values[:, :, 9], want, rtol=1e-6)


def test_a_run_finds_its_own_files_of_the_end_of_a_year(tmp_path):
    """Their names have the year after each state (ADR 0096)."""
    write_lpj(tmp_path / "outdata", "cVegLut", LAND, of_year)
    grids = {"lpj_guess": str(write_cells(tmp_path / "cells.nc"))}
    select = ["land.cVegLut.tpt-u-hxy-multi.yr.glb"]

    def over(first, last):
        given = {"directory": "outdata", "years": [first, last], "grids": grids}
        return RunFile.load(runfile(tmp_path, select=select, input=given))

    def states(first, last):
        return [o.state for o in status(over(first, last)).outputs]

    [first] = run(over(1850, 1851))
    assert first.error is None and first.path is not None
    assert states(1850, 1851) == ["done"]
    assert states(1852, 1853) == ["missing"]
    [second] = run(over(1852, 1853))  # the years after them don't overlap
    assert second.error is None
    [again] = run(over(1850, 1851), missing=True)
    assert again.error is None and again.kept


def test_a_run_that_stops_inside_a_year_is_done_without_that_years_state(tmp_path):
    """``status`` called its file out of date, however often it was written again."""
    write_lpj(tmp_path / "outdata", "cVegLut", LAND, of_year)
    grids = {"lpj_guess": str(write_cells(tmp_path / "cells.nc"))}
    select = ["land.cVegLut.tpt-u-hxy-multi.yr.glb"]
    given = {"directory": "outdata", "years": [1850, 1852], "months": [1, 6], "grids": grids}
    runs = RunFile.load(runfile(tmp_path, select=select, input=given))
    [output] = run(runs)
    assert output.error is None and output.path is not None
    assert output.path.name.endswith("_1851-1852.nc")
    assert [o.state for o in status(runs).outputs] == ["done"]


def test_diagnose_says_nothing_about_years_that_the_run_does_write(tmp_path):
    write_lpj(tmp_path / "outdata", "cVegLut", LAND, of_year)  # 1850 to 1854
    grids = {"lpj_guess": str(write_cells(tmp_path / "cells.nc"))}
    select = ["land.cVegLut.tpt-u-hxy-multi.yr.glb"]

    def notes(first, last):
        given = {"directory": "outdata", "years": [first, last], "grids": grids}
        report = diagnose(RunFile.load(runfile(tmp_path, select=select, input=given)))
        [output] = report.outputs
        return " ".join(n for stage in output.stages for n in stage.notes)

    assert "the run leaves out" not in notes(1850, 1854)
    assert "one at the start may be" not in notes(1850, 1854)
    assert "the files hold 1850-1854; input.years takes 1850-1853: 1 year(s)" in notes(1850, 1853)


def test_the_crops_of_a_year_are_the_mean_over_its_days(tmp_path):
    write_lpj(tmp_path / "outdata", "cropFrac", LAND, lambda y, m, c: m + c / 100)
    given = {
        "directory": "outdata",
        "years": [1851, 1851],
        "grids": {"lpj_guess": str(write_cells(tmp_path / "cells.nc"))},
    }
    select = ["land.cropFrac.tavg-u-hxy-u.yr.glb"]
    [outcome] = run(RunFile.load(runfile(tmp_path, select=select, input=given)))
    assert outcome.error is None and outcome.path is not None
    days = [31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]
    with xr.open_dataset(outcome.path) as ds:
        want = np.average(np.arange(1, 13), weights=days) + 0.09
        np.testing.assert_allclose(ds["cropFrac"].values[:, 9], [want], rtol=1e-6)


def test_the_net_flux_of_co2_is_positive_into_the_land(tmp_path):
    write_lpj(tmp_path / "outdata", "nbp", LAND, lambda y, m, c: (m - 6) * 1e-9, places=16)
    given = {
        "directory": "outdata",
        "years": [1851, 1851],
        "grids": {"lpj_guess": str(write_cells(tmp_path / "cells.nc"))},
    }
    select = ["land.netAtmosLandCO2Flux.tavg-u-hxy-lnd.mon.glb"]
    [outcome] = run(RunFile.load(runfile(tmp_path, select=select, input=given)))
    assert outcome.error is None and outcome.path is not None
    with xr.open_dataset(outcome.path) as ds:
        flux = ds["netAtmosLandCO2Flux"]
        np.testing.assert_allclose(flux.values[:, 9], (np.arange(1, 13) - 6) * 1e-9, atol=1e-16)


def test_a_run_writes_shares_of_the_cell_with_their_area_type(tmp_path):
    types = {
        "cropFrac": "crops",
        "cropFracC3": "crops_of_c3_plant_functional_types",
        "cropFracC4": "crops_of_c4_plant_functional_types",
        "wetlandFrac": "wetland",
    }
    for i, name in enumerate(types):  # the same all year, another one in the next
        value = lambda y, m, c, i=i: 10 * i + (y - 1850) + c / 100  # noqa: E731
        write_lpj(tmp_path / "outdata", name, LAND, value)
    given = {
        "directory": "outdata",
        "years": [1851, 1852],
        "grids": {"lpj_guess": str(write_cells(tmp_path / "cells.nc"))},
    }
    names = [f"land.{n}.tavg-u-hxy-u.mon.glb" for n in types]
    outcomes = {
        o.branded: o for o in run(RunFile.load(runfile(tmp_path, select=names, input=given)))
    }
    for i, (branded, (name, area_type)) in enumerate(zip(names, types.items(), strict=True)):
        assert outcomes[branded].error is None
        with xr.open_dataset(outcomes[branded].path) as ds:
            assert ds[name].attrs["units"] == "%"
            assert ds[name].attrs["cell_methods"] == "area: time: mean"
            [kind] = [c for c in ds.coords.values() if c.attrs.get("standard_name") == "area_type"]
            text = kind.values.item()
            assert (text.decode() if isinstance(text, bytes) else text) == area_type
            want = np.repeat([10 * i + 1.09, 10 * i + 2.09], 12)
            np.testing.assert_allclose(ds[name].values[:, 9], want, rtol=1e-6)
            assert np.isnan(ds[name].values[:, 0]).all()  # no land


def test_the_area_burnt_says_which_fires_it_has(tmp_path):
    write_lpj(tmp_path / "outdata", "burntFractionAll", LAND, lambda y, m, c: m + c / 100)
    given = {
        "directory": "outdata",
        "years": [1851, 1851],
        "grids": {"lpj_guess": str(write_cells(tmp_path / "cells.nc"))},
    }
    select = ["land.burntFractionAll.tavg-u-hxy-u.mon.glb"]
    [outcome] = run(RunFile.load(runfile(tmp_path, select=select, input=given)))
    assert outcome.error is None and outcome.path is not None
    with xr.open_dataset(outcome.path) as ds:
        burnt = ds["burntFractionAll"]
        assert burnt.attrs["units"] == "%"
        assert "added up" in burnt.comment and "don't burn cropland" in burnt.comment
        [kind] = [c for c in ds.coords.values() if c.attrs.get("standard_name") == "area_type"]
        text = kind.values.item()
        assert (text.decode() if isinstance(text, bytes) else text) == "burnt_vegetation"
        np.testing.assert_allclose(burnt.values[:, 9], np.arange(1, 13) + 0.09, rtol=1e-6)
        assert np.isnan(np.delete(burnt.values, LAND, axis=1)).all()


def test_irrigation_stays_with_the_crops(tmp_path):
    def value(year, month, cell, name):
        return month * 1e-8 if name == "crp" else 0.0

    write_lpj(tmp_path / "outdata", "irrLut", LAND, value, places=14)
    given = {
        "directory": "outdata",
        "years": [1851, 1851],
        "grids": {"lpj_guess": str(write_cells(tmp_path / "cells.nc"))},
    }
    select = ["land.irrLut.tavg-u-hxy-multi.mon.glb"]
    [outcome] = run(RunFile.load(runfile(tmp_path, select=select, input=given)))
    assert outcome.error is None and outcome.path is not None
    with xr.open_dataset(outcome.path) as ds:
        names = [n.decode() if isinstance(n, bytes) else str(n) for n in ds["sector"].values]
        water = ds["irrLut"].values[:, :, 9]
    crops = names.index("crops")
    np.testing.assert_allclose(water[:, crops], np.arange(1, 13) * 1e-8, rtol=1e-6)
    assert (np.delete(water, crops, axis=1) == 0).all()


def test_a_run_writes_the_soil_pools_with_the_model_s_names(tmp_path):
    pools = {"Fast": 0.1, "Medium": 2.0, "Slow": 8.0}

    def value(year, month, cell, name):
        return pools[name] + month / 100

    write_lpj(tmp_path / "outdata", "cSoilPools", LAND, value)
    given = {
        "directory": "outdata",
        "years": [1851, 1851],
        "grids": {"lpj_guess": str(write_cells(tmp_path / "cells.nc"))},
    }
    [outcome] = run(RunFile.load(runfile(tmp_path, select=[CSOILPOOLS], input=given)))
    assert outcome.error is None
    with xr.open_dataset(outcome.path) as ds:
        assert ds["cSoilPools"].dims[:2] == ("time", "type")
        names = [n.decode() if isinstance(n, bytes) else str(n) for n in ds["sector"].values]
        assert names == list(pools)
        want = [[value(1851, m, 9, n) for n in pools] for m in range(1, 13)]
        np.testing.assert_allclose(ds["cSoilPools"].values[:, :, 9], want, rtol=1e-6)


def by_layer(year, month, cell, name):
    return number(year, month, cell) + float(name.removeprefix("Depth")) / 1000


def test_each_soil_layer_is_found_by_its_name(tmp_path):
    path = write_lpj(tmp_path, "tsl", LAND, by_layer)
    ds = read(tmp_path, path, name="tsl")
    assert ds["tsl"].dims == ("time", "level", "cell") and ds["tsl"].shape == (60, 15, 32)
    assert ds["level"].values.tolist() == [round(0.05 + n / 10, 2) for n in range(15)]
    assert ds["level"].attrs == {"units": "m", "positive": "down", "level_kind": "depth"}
    assert ds["level_bounds"].values[[0, 1, 14]].tolist() == [[0.0, 0.1], [0.1, 0.2], [1.4, 1.5]]
    for n, name in enumerate(LAYERS):
        want = [
            [by_layer(y, m, c, name) for c in LAND] for y in range(1850, 1855) for m in range(1, 13)
        ]
        np.testing.assert_allclose(ds["tsl"].values[:, n][:, LAND], want, atol=1e-4)
    assert np.isnan(np.delete(ds["tsl"].values, LAND, axis=2)).all()
    # The same table with its layers from the bottom up.
    rows = [line.split() for line in path.read_text().splitlines()]
    path.write_text("\n".join(" ".join([*r[:4], *r[:3:-1]]) for r in rows) + "\n")
    xr.testing.assert_identical(read(tmp_path, path, name="tsl"), ds)


def day_by_layer(year, day, cell, name):
    return day_number(year, day, cell) + float(name.removeprefix("Depth")) / 1000


def test_each_soil_layer_of_each_day_is_found_by_its_name(tmp_path, monkeypatch):
    path = write_lpj(tmp_path, TSL_DAY, LAND, day_by_layer, period=(1851, 1852))
    ds = read(tmp_path, path, name=TSL_DAY)
    assert ds[TSL_DAY].dims == ("time", "level", "cell") and ds[TSL_DAY].shape == (731, 15, 32)
    assert ds[TSL_DAY].data.chunksize == (1, 15, 32)
    assert ds["level_bounds"].values[[0, 14]].tolist() == [[0.0, 0.1], [1.4, 1.5]]
    days = [(y, d) for y in (1851, 1852) for d in range(1, 367 if y == 1852 else 366)]
    for n, name in enumerate(LAYERS):
        want = [[day_by_layer(y, d, c, name) for c in LAND] for y, d in days]
        np.testing.assert_allclose(ds[TSL_DAY].values[:, n][:, LAND], want, atol=1e-4)
    assert np.isnan(np.delete(ds[TSL_DAY].values, LAND, axis=2)).all()
    # The same table read in pieces, and with its layers from the bottom up.
    ds.load()
    monkeypatch.setattr(lpj_guess, "ROWS", 1000)
    xr.testing.assert_identical(read(tmp_path, path, name=TSL_DAY).load(), ds)
    rows = [line.split() for line in path.read_text().splitlines()]
    path.write_text("\n".join(" ".join([*r[:4], *r[:3:-1]]) for r in rows) + "\n")
    xr.testing.assert_identical(read(tmp_path, path, name=TSL_DAY).load(), ds)


@pytest.mark.parametrize(
    ("old", "new", "said"),
    [
        ("Depth0.3", "Height.3", "its columns are not soil layers"),
        ("  Day", "  Mth", "its columns are Lon Lat Year Mth Depth0.1"),
        (" 1850   60", " 1850   61", "a point doesn't have each day of a year once"),
        ("   60.0901", "      nan", "values that aren't numbers"),
    ],
)
def test_another_daily_table_of_layers_is_refused(tmp_path, old, new, said):
    path = write_lpj(tmp_path, TSL_DAY, LAND, day_by_layer, period=(1850, 1850))
    text = path.read_text()
    assert old in text
    path.write_text(text.replace(old, new, 1))
    assert said in refused(tmp_path, path, name=TSL_DAY)


@pytest.mark.parametrize(
    ("old", "new", "said"),
    [
        ("Depth0.3", "Height.3", "its columns are not soil layers"),
        ("Depth0.1", "Depth0.0", "its columns are not soil layers"),
        ("Depth0.3", "Depth0.2", "its columns are"),
        ("  Mth", "  Day", "its columns are Lon Lat Year Day Depth0.1"),
    ],
)
def test_another_table_of_layers_is_refused(tmp_path, old, new, said):
    path = write_lpj(tmp_path, "tsl", LAND, by_layer, period=(1850, 1850))
    text = path.read_text()
    assert old in text
    path.write_text(text.replace(old, new, 1))
    assert said in refused(tmp_path, path, name="tsl")


def test_a_table_without_layers_is_refused(tmp_path):
    path = write_lpj(tmp_path, "tsl", LAND, by_layer)
    path.write_text(write_lpj(tmp_path, "cVeg", LAND, number).read_text())
    assert "its columns are not soil layers" in refused(tmp_path, path, name="tsl")


def test_files_with_different_layers_are_refused(tmp_path):
    early = write_lpj(tmp_path, "tsl", LAND, by_layer)
    late = write_lpj(tmp_path, "tsl", LAND, by_layer, period=(1855, 1859))
    late.write_text(late.read_text().replace("Depth1.5", "Depth2.0", 1))
    assert "different soil layers" in refused(tmp_path, early, late, name="tsl")


def test_a_variable_with_layers_and_categories_is_refused(tmp_path):
    path = write_lpj(tmp_path, "tsl", LAND, by_layer)
    both = replace(variable("tsl"), categories={"psl": "primary_and_secondary_land"})
    with pytest.raises(MipwrightError, match="categories or soil layers, not both"):
        READER.read([path], [both], cells(tmp_path))


def test_a_run_writes_the_soil_layers_with_their_bounds(tmp_path):
    def value(year, month, cell, name):
        return 270 + month + float(name.removeprefix("Depth"))

    write_lpj(tmp_path / "outdata", "tsl", LAND, value)
    given = {
        "directory": "outdata",
        "years": [1851, 1851],
        "grids": {"lpj_guess": str(write_cells(tmp_path / "cells.nc"))},
    }
    [outcome] = run(RunFile.load(runfile(tmp_path, select=[TSL], input=given)))
    assert outcome.error is None
    with xr.open_dataset(outcome.path) as ds:
        assert ds["tsl"].dims[:2] == ("time", "depth")
        assert ds["depth"].attrs["positive"] == "down" and ds["depth"].attrs["units"] == "m"
        assert ds["depth_bnds"].values[[0, 14]].tolist() == [[0.0, 0.1], [1.4, 1.5]]
        want = [[value(1851, m, 9, n) for n in LAYERS] for m in range(1, 13)]
        np.testing.assert_allclose(ds["tsl"].values[:, :, 9], want, rtol=1e-6)


def test_a_run_writes_the_soil_layers_of_each_day(tmp_path):
    def value(year, day, cell, name):
        return 250 + day / 10 + float(name.removeprefix("Depth"))

    names = ["tsl", "mrsll"]
    for name in names:
        write_lpj(tmp_path / "outdata", f"{name}@lpj_day", LAND, value, period=(1850, 1851))
    given = {
        "directory": "outdata",
        "years": [1851, 1851],
        "grids": {"lpj_guess": str(write_cells(tmp_path / "cells.nc"))},
    }
    select = [f"land.{n}.tavg-sl-hxy-lnd.day.glb" for n in names]
    outcomes = run(RunFile.load(runfile(tmp_path, select=select, input=given)))
    assert [o.error for o in outcomes] == [None, None]
    for outcome in outcomes:
        name = outcome.branded.split(".")[1]
        with xr.open_dataset(outcome.path) as ds:
            assert ds[name].sizes["time"] == 365 and ds[name].sizes["depth"] == 15
            assert "15 layers down to 1.5 m" in ds[name].comment
            want = [[value(1851, d, 9, n) for n in LAYERS] for d in range(1, 366)]
            np.testing.assert_allclose(ds[name].values[:, :, 9], want, rtol=1e-6)
