"""The area of the cells on each of AWI-ESM3's grids, and that every output has one on its own."""

from dataclasses import replace

import awiesm3
import numpy as np
import pytest
import xarray as xr
from awiesm3.openifs_cells import NAMES, OPENIFS_CELLS, RADIUS
from lpj_files import write_cells
from test_run import runfile
from xios_files import CELL_AREA, mesh_diag, triangle_diag, write

from mipwright import mip
from mipwright.errors import MipwrightError
from mipwright.run import run
from mipwright.runfile import RunFile
from mipwright.stages import Plugins, compile_spec, needs

MODEL = awiesm3.model()
ATMOS, OCEAN = "atmos.areacella.ti-u-hxy-u.fx.glb", "ocean.areacello.ti-u-hxy-u.fx.glb"
REGULAR, TRIANGLES = f"{ATMOS}@oifs_regular_cells", f"{OCEAN}@core3_triangles"
# The ice shelves (sftflf) are in the ocean's mesh, but CMIP's vocabulary names the atmosphere's
# area for them, and the official checker warns about another one. A note in the file says where
# the right one is.
NOT_THERE = {("areacella", "g236")}
SPHERE = 4 * np.pi * RADIUS**2


def geometry(name, path):
    return OPENIFS_CELLS.geometry(replace(MODEL.grids[name], path=str(path)), None)


@pytest.fixture(scope="module")
def areas(tmp_path_factory):
    """The four files of a run, from one file of each grid and without any other input."""
    base = tmp_path_factory.mktemp("areas")
    grids = {
        "core3": mesh_diag(base / "core3"),
        "core3_triangles": triangle_diag(base / "triangles"),
        "lpj_guess": write_cells(base / "cells.nc"),
        "oifs_regular_cells": write(base / "outdata", "2t", "K"),
    }
    given = {
        "directory": "none",
        "years": [1850, 1850],
        "grids": {k: str(v) for k, v in grids.items()},
    }
    select = [ATMOS, REGULAR, OCEAN, TRIANGLES]
    outcomes = run(RunFile.load(runfile(base, input=given, select=select)))
    assert {o.branded: (o.error, o.warnings) for o in outcomes} == dict.fromkeys(select, (None, ()))
    return {o.branded: xr.load_dataset(o.path) for o in outcomes if o.path is not None}


@pytest.mark.parametrize(
    ("output", "label"), [(ATMOS, "g235"), (REGULAR, "g271"), (OCEAN, "g236"), (TRIANGLES, "g238")]
)
def test_each_grid_has_a_file_of_its_own(areas, output, label):
    ds = areas[output]
    name = output.split(".")[1]
    assert ds.attrs["grid_label"] == label
    assert ds[name].attrs["units"] == "m2"
    assert "time" not in ds.dims


def test_the_native_cells_cover_the_globe(areas):
    area = areas[ATMOS]["areacella"].values
    assert area.shape == (32,)
    assert area.sum() == pytest.approx(SPHERE, rel=1e-6)
    # 4 rows of 45 degrees: the outer ones are from 45 N to the pole
    assert area[-1] == pytest.approx(SPHERE / 8 * (1 - np.sin(np.pi / 4)) / 2, rel=1e-6)


def test_the_native_cells_have_the_centres_and_corners_of_the_data(tmp_path):
    """The other outputs on these cells read them from their own files, by their decimals. With 7
    rows of 11 cells, they are no round numbers."""
    path = write_cells(tmp_path / "cells.nc", rows=7, per_row=11)
    given = geometry("lpj_guess", path).coords
    with xr.open_dataset(path, decode_times=False) as ds:
        for ours, theirs in NAMES.items():
            assert ds[theirs].dtype == "float32"
            want = [float(str(x)) for x in ds[theirs].values.ravel()]
            assert given[ours].values.ravel().tolist() == want, ours


def test_the_regular_areas_are_those_of_the_written_bounds(areas):
    ds = areas[REGULAR]
    south, north = np.sin(np.deg2rad(ds["lat_bnds"].values)).T
    width = np.deg2rad(np.diff(ds["lon_bnds"].values)[:, 0])
    want = RADIUS**2 * (north - south)[:, None] * width[None, :]
    np.testing.assert_allclose(ds["areacella"].values, want, rtol=1e-6)
    assert ds["areacella"].values.sum() == pytest.approx(SPHERE, rel=1e-6)


def test_the_ocean_s_areas_are_the_mesh_s(areas):
    np.testing.assert_allclose(areas[OCEAN]["areacello"].values, CELL_AREA * np.arange(1, 7))
    np.testing.assert_allclose(areas[TRIANGLES]["areacello"].values, 1e9 + np.arange(20))


def test_rows_from_north_to_south_keep_their_areas(tmp_path):
    lat, lon = np.array([75.0, 40.0, 0.0, -45.0]), np.array([0.0, 100.0, 180.0, 270.0])
    path = tmp_path / "south.nc"
    xr.Dataset(coords={"lat": lat, "lon": lon}).to_netcdf(path)
    turned = tmp_path / "north.nc"
    xr.Dataset(coords={"lat": lat[::-1], "lon": lon}).to_netcdf(turned)
    down, up = (
        geometry("oifs_regular_cells", p).fields["regular_cell_area"] for p in (path, turned)
    )
    np.testing.assert_array_equal(down.values, up.values[::-1])
    assert down.values.sum() == pytest.approx(SPHERE)


def test_cells_that_are_no_boxes_are_refused(tmp_path):
    path = write_cells(tmp_path / "cells.nc")
    with xr.open_dataset(path, decode_times=False) as ds:
        crooked = ds.load()
    crooked["bounds_lat"][3, 0] += 1.0
    crooked.to_netcdf(path)
    with pytest.raises(MipwrightError, match=r"1 cell\(s\) are not between two latitudes"):
        geometry("lpj_guess", path)


def test_a_part_of_the_globe_is_refused(tmp_path):
    path = write_cells(tmp_path / "cells.nc")
    with xr.open_dataset(path, decode_times=False) as ds:
        part = ds.isel(cell=slice(16)).load()
    part.to_netcdf(path)
    with pytest.raises(MipwrightError, match=r"cover 0\.50000 of the globe"):
        geometry("lpj_guess", path)


def test_the_regular_grid_needs_a_file_on_it(tmp_path):
    with pytest.raises(MipwrightError, match="an OpenIFS file on the regular grid"):
        OPENIFS_CELLS.geometry(MODEL.grids["oifs_regular_cells"], None)
    with pytest.raises(MipwrightError, match="has no regular grid"):
        geometry("oifs_regular_cells", write_cells(tmp_path / "cells.nc"))


def test_every_area_that_a_file_names_is_written():
    """The ``cell_measures`` of a file name the area of its cells, which has to be on its grid."""
    recipes, found = awiesm3.recipes(), Plugins.installed()
    named, written = set(), set()
    for output in recipes:
        need = needs(recipes, MODEL, found, output)
        spec = compile_spec(found, need)
        written.add((mip.parse(output).variable, need.file_grid.label))
        words = (spec.cell_measures or "").split()
        if "area:" in words and not spec.one_number:
            named.add((words[words.index("area:") + 1], need.file_grid.label))
    assert named == {
        ("areacella", "g235"),
        ("areacella", "g271"),
        ("areacellr", "g235"),
        ("areacello", "g236"),
        ("areacello", "g238"),
        ("areacello", "g150"),
        *NOT_THERE,
    }
    assert named - NOT_THERE <= written
