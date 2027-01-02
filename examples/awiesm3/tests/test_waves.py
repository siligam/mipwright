"""The waves: from the cells of OpenIFS's wave model to the regular grid of one degree (ADR 0098).
Which cell goes where is compared with the rule written out as loops. Then every output, with the
official checker."""

from math import ceil
from pathlib import Path

import awiesm3
import numpy as np
import pytest
import xarray as xr
from awiesm3.openifs_cells import RADIUS
from awiesm3.reader import READER
from awiesm3.waves import LAT, LON, ONE_DEGREE, WAVE_CELLS
from test_official_checker import findings
from test_run import runfile
from xios_files import wave_grid, write_waves

from mipwright.errors import MipwrightError
from mipwright.run import run
from mipwright.runfile import RunFile

FULL_SIZE = True  # g150 has all its cells, whatever the wave model has (conftest.py)
MODEL = awiesm3.model()
OUTPUTS = [k for k, r in awiesm3.recipes().items() if "regrid_" in r or k.endswith("@one_degree")]
TARGET = ONE_DEGREE.geometry(MODEL.grids["one_degree"], None)


def cells(rows, per_row=4, **changes) -> xr.Dataset:
    """The cells as the reader gives them."""
    grid = wave_grid(rows, per_row) | changes
    both = ("cell", "vertex")
    return xr.Dataset(
        coords={
            "lat": ("cell", grid["lat"]),
            "lon": ("cell", grid["lon"]),
            "lat_vertices": (both, grid["bounds_lat"]),
            "lon_vertices": (both, grid["bounds_lon"]),
        }
    )


def moved(data: xr.Dataset) -> list[tuple[int, int, int, float]]:
    to = WAVE_CELLS.geometry(MODEL.grids["waves"], None).moves
    assert to is not None
    got = to(data, TARGET.coords)
    parts = [got[n].values.tolist() for n in ("move_cell", "move_row", "move_column")]
    return sorted(zip(*parts, got["move_weight"].values.tolist(), strict=True))


# 7 and 131 to a row: sides that are on no whole degree. 8, 36 and 360: many that are, or on a half
@pytest.mark.parametrize("per_row", [4, 7, 8, 36, 131, 360])
def test_each_cell_goes_to_the_two_rows_it_lies_in(per_row):
    rows = (-78, -77, 0, 89, 90)
    data = cells(rows, per_row)
    want = []
    for cell, (lat, corners) in enumerate(
        zip(data["lat"].values, data["lon_vertices"].values.astype("float64"), strict=True)
    ):
        for row in (lat - 0.5, lat + 0.5):
            if row > 90:
                continue
            for degree in range(ceil(corners.min() - 1e-6), ceil(corners.max() - 1e-6)):
                want.append((cell, round(row + 89.5), degree % 360, 0.5))
    assert moved(data) == sorted(want)
    there = {(row, column) for _, row, column, _ in want}
    assert len(there) == 360 * len({row for row, _ in there})  # no gap in a row


def test_a_side_that_is_a_whole_degree_but_for_the_rounding_is_in_one_cell():
    """Two cells of the real row at 51 S (read on Levante, 2027-01-02). Measured from the centres,
    the side between them is the whole degree for both, and both took it."""
    data = cells((0,), 2)
    data["lat"] = ("cell", np.array([0, 0], "float32"))
    data["lon"] = ("cell", np.array([14.210526, 15.7894745], "float32"))
    sides = np.array([[13.421053, 15.000001], [15.000001, 16.578947]], "float32")
    data["lon_vertices"] = (("cell", "vertex"), sides[:, [0, 1, 1, 0]])
    south = [(cell, column) for cell, row, column, _ in moved(data) if row == 89]
    assert south == [(0, 14), (1, 15), (1, 16)]


def test_cells_that_overlap_are_refused():
    data = cells((0, 1))
    with pytest.raises(MipwrightError, match="overlap in 180 place"):
        moved(xr.concat([data, data.isel(cell=[0])], dim="cell"))


def test_files_without_corners_are_refused():
    with pytest.raises(MipwrightError, match="no corners"):
        moved(cells((0, 1)).drop_vars("lon_vertices"))


def test_the_regular_grid_and_its_areas():
    assert (LAT[0], LAT[-1], LAT.size) == (-89.5, 89.5, 180)
    assert (LON[0], LON[-1], LON.size) == (0.0, 359.0, 360)
    area = TARGET.fields["one_degree_cell_area"]
    assert area.attrs["units"] == "m2"
    assert float(area.sum()) == pytest.approx(4 * np.pi * RADIUS**2)
    strip = 2 * np.pi * RADIUS**2 * np.sin(np.deg2rad(1.0)) / 360  # from the equator to 1 N
    np.testing.assert_allclose(area.sel(lat=0.5).values, strip)


ROWS = (-1, 0, 1, 89, 90)
SIZE = 4 * 4 + 2
SPEEDS = ("swh", "shts", "shww", "mwp", "mpts", "mpww", "pp1d", "ust", "vst")
DIRECTIONS = ("mwd", "mdts", "mdww")


def by_row(*numbers: float) -> np.ndarray:
    """A number for the cells of each of ``ROWS``."""
    return np.repeat(np.array(numbers), [4, 4, 4, 4, 2])


def without_ice(values: np.ndarray) -> np.ndarray:
    """``values``, missing in the cell around 0 E at the equator."""
    return np.where(np.arange(SIZE) == 4, -999.0, values)


@pytest.fixture(scope="module")
def written(tmp_path_factory) -> dict[str, Path]:
    """Every output of January 1850. Each variable has its own number, more by 1 to the north, and
    each direction turns from 350 over 10 to 30 degrees."""
    base = tmp_path_factory.mktemp("waves")
    values = {v: without_ice(i + by_row(1.0, 2.0, 3.0, 4.0, 5.0)) for i, v in enumerate(SPEEDS, 10)}
    angles = {
        v: without_ice((i + by_row(350.0, 10.0, 30.0, 90.0, 110.0)) % 360)
        for i, v in enumerate(DIRECTIONS)
    }
    parts = {
        f"{v}_{name}": np.where(a == -999, -999, 0.7 * part(np.deg2rad(a)))
        for v, a in angles.items()
        for name, part in (("sin", np.sin), ("cos", np.cos))
    }
    highest = {"swh_max": values["swh"] + 20}
    write_waves(base / "outdata", "waves_mon", {**values, **highest, **parts}, rows=ROWS)
    write_waves(base / "outdata", "waves_3h_pt", {**values, **angles}, month=1, rows=ROWS)
    write_waves(base / "outdata", "waves_3h_max", highest, month=1, rows=ROWS)
    january = {"directory": "outdata", "years": [1850, 1850], "months": [1, 1]}
    outcomes = run(RunFile.load(runfile(base, input=january, select=OUTPUTS)))
    assert {o.branded: o.error for o in outcomes} == dict.fromkeys(OUTPUTS)
    assert not any(o.warnings for o in outcomes)
    return {o.branded: o.path for o in outcomes if o.path is not None}


NAMES = {
    "swh": "swh",
    "swhswell": "shts",
    "swhwindsea": "shww",
    "mpw": "mwp",
    "mpwswell": "mpts",
    "mpwwindsea": "mpww",
    "wpp": "pp1d",
    "sduo": "ust",
    "sdvo": "vst",
}
ANGLES = {"wdir": "mwd", "wdirswell": "mdts", "wdirwindsea": "mdww"}


def wanted(name: str) -> dict[tuple[float, float], float]:
    """What ``name`` has at some places: between two rows, where one has no value (the equator at
    0 E), at the edge of the rows there are, and next to the pole."""
    if name in ANGLES:
        i = DIRECTIONS.index(ANGLES[name])
        numbers = (0, 20, 350, 30, 100)
        return dict(zip(PLACES, [(n + i) % 360 for n in numbers], strict=True))
    i = 30 if name == "swhmax" else 10 + SPEEDS.index(NAMES[name])
    numbers = (2, 3, 1, 3, 5) if name == "swhmax" else (1.5, 2.5, 1, 3, 4.5)
    return dict(zip(PLACES, [n + i for n in numbers], strict=True))


PLACES = [(-0.5, 90.0), (0.5, 90.0), (-0.5, 0.0), (0.5, 0.0), (89.5, 200.0)]


@pytest.mark.parametrize("branded", OUTPUTS)
def test_every_output(written, branded):
    name = branded.split(".")[1]
    assert findings(written[branded], name) == {}
    with xr.open_dataset(written[branded]) as ds:
        assert ds.attrs["grid_label"] == "g150"
        assert (
            "29530" in ds.attrs["grid"] or name == "areacello" or "wave model" in ds.attrs["grid"]
        )
        if name == "areacello":
            assert float(ds[name].sum()) == pytest.approx(4 * np.pi * RADIUS**2, rel=1e-6)
            return
        hours = ".3hr." in branded
        assert ds.sizes == {"time": 247 if hours else 1, "lat": 180, "lon": 360} | {
            k: v for k, v in ds.sizes.items() if k not in ("time", "lat", "lon")
        }
        values = ds[name].isel(time=0)
        for (lat, lon), want in wanted(name).items():
            got = float(values.sel(lat=lat, lon=lon))
            gap = (got - want + 180) % 360 - 180 if name in ANGLES else got - want
            assert abs(gap) < 1e-3, (lat, lon, got, want)
        assert np.isnan(values.sel(lat=40.5)).all()  # no cell there
        assert int(values.count()) == 360 * 6  # two rows for each of -1, 0, 1 and 89, 90 share some


def test_a_direction_is_written_from_0_to_below_360(written):
    with xr.open_dataset(written["ocean.wdir.tpt-u-hxy-sea.3hr.glb"]) as ds:
        assert float(ds["wdir"].min()) >= 0 and float(ds["wdir"].max()) < 360


def test_the_highest_of_three_hours_is_at_their_end(written):
    with xr.open_dataset(written["ocean.swhmax.tpt-u-hxy-sea.3hr.glb"]) as ds:
        assert "time_bnds" not in ds
        assert str(ds["time"].values[0]).startswith("1850-01-01T03:00")
        assert "time: point" in ds["swhmax"].attrs["cell_methods"]
        assert "the 3 hours that end at its time" in ds["swhmax"].attrs["comment"]


def test_the_maximum_up_to_new_year_comes_from_the_file_before(tmp_path):
    variable = MODEL.readable()["swh_max_3h"]
    [own] = write_waves(tmp_path, "waves_3h_max", {"swh_max": 1.0}, year=1851, month=1)
    [before] = write_waves(tmp_path, "waves_3h_max", {"swh_max": 12.0}, month=12)
    assert READER.files(variable, tmp_path, 1851) == [before, own]
    write_waves(tmp_path, "waves_3h_max", {"swh_max": 12.0}, month=11)
    assert READER.files(variable, tmp_path, 1851) == [own]


def test_the_snapshot_at_new_year_comes_from_the_file_before(tmp_path):
    variable = MODEL.readable()["swh@waves_3h_pt"]
    [own] = write_waves(tmp_path, "waves_3h_pt", {"swh": 1.0}, year=1851, month=1)
    assert READER.files(variable, tmp_path, 1851) == [own]
    [before] = write_waves(tmp_path, "waves_3h_pt", {"swh": 12.0}, month=12)
    assert READER.files(variable, tmp_path, 1851) == [before, own]
    write_waves(tmp_path, "waves_3h_pt", {"swh": 12.0}, month=11)
    assert READER.files(variable, tmp_path, 1851) == [own]
    write_waves(tmp_path, "waves_mon", {"swh": 12.0})
    monthly = MODEL.readable()["swh@waves_mon"]
    assert READER.files(monthly, tmp_path, 1851) == [tmp_path / monthly.files.format(year=1851)]
