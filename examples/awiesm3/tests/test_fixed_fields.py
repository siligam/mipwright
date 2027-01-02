"""AWI-ESM3's fixed outputs besides areas and volumes: what the mesh says about the sea floor, the
ice shelves and the basins, and the fields that OpenIFS writes every month and never changes."""

from dataclasses import replace

import awiesm3
import numpy as np
import pytest
import xarray as xr
from awiesm3.fesom_mesh import BASIN_NUMBERS, FESOM_MESH
from awiesm3.lpj_guess_soil import LPJ_GUESS_SOIL
from awiesm3.openifs_fixed import OPENIFS_FIXED
from lpj_files import write_cells, write_lpj
from test_run import runfile
from xios_files import (
    BASIN_FLAGS,
    INTERFACES,
    mesh_diag,
    nod_area,
    write_basins,
    write_height,
    write_land_share,
    write_soil_types,
)

from mipwright.errors import MipwrightError
from mipwright.run import run
from mipwright.runfile import RunFile
from mipwright.stages import Plugins, compile_spec, needs

MODEL = awiesm3.model()
FLOOR, SEA = "ocean.deptho.ti-u-hxy-sea.fx.glb", "ocean.sftof.ti-u-hxy-u.fx.glb"
SHELF, BASIN = "landIce.sftflf.ti-u-hxy-u.fx.glb", "ocean.basin.ti-u-hxy-u.fx.glb"
RIVERS, HEIGHT = "land.areacellr.ti-u-hxy-u.fx.glb", "land.orog.ti-u-hxy-u.fx.glb"
LAND = "atmos.sftlf.ti-u-hxy-u.fx.glb"
HEIGHTS = np.linspace(-489.0, 5555.0, 32)
SHARE = np.linspace(0.0, 1.0001, 32).reshape(4, 8)


def fixed(base, grids, select):
    given = {"directory": "none", "years": [1850, 1850], "grids": grids}
    return run(RunFile.load(runfile(base, input=given, select=select)))


def on(name, path):
    return replace(MODEL.grids[name], path=str(path))


@pytest.fixture(scope="module")
def written(tmp_path_factory):
    base = tmp_path_factory.mktemp("fixed")
    grids = {
        "core3": str(write_basins(mesh_diag(base / "core3"))),
        "lpj_guess": str(write_cells(base / "cells.nc")),
        "oifs_height": str(write_height(base / "orog.nc", HEIGHTS)),
        "oifs_land_share": str(write_land_share(base / "lsm.nc", SHARE)),
    }
    select = [FLOOR, SEA, SHELF, BASIN, RIVERS, HEIGHT, LAND]
    outcomes = fixed(base, grids, select)
    assert [o.error for o in outcomes] == [None] * len(select)
    return {o.branded: o.path for o in outcomes}


def values(written, branded):
    with xr.open_dataset(written[branded]) as ds:
        assert "time" not in ds.dims
        return ds[branded.split(".")[1]].load()


def test_the_sea_floor_is_the_lower_edge_of_the_deepest_layer(written):
    wet = nod_area(len(INTERFACES), 6)[:-1] > 0
    want = [INTERFACES[int(np.flatnonzero(column)[-1]) + 1] for column in wet.T]
    assert values(written, FLOOR).values.tolist() == want
    assert want[0] == 5.0  # one layer, from 0 to 5 m; its middle is 2.5 m


def test_the_ocean_is_under_the_ice_shelves_too(written):
    assert values(written, SHELF).values.tolist() == [0, 100, 0, 0, 0, 0]
    assert values(written, SEA).values.tolist() == [100] * 6
    assert "area is in areacello" in values(written, SHELF).attrs["comment"]


def test_the_basins_have_cmip_s_numbers(written):
    with xr.open_dataset(written[BASIN], mask_and_scale=False) as ds:
        basin = ds["basin"].load()
    assert basin.dtype == np.int32
    assert basin.values.tolist() == [2, 3, 5, 1, 4, 2]  # Atlantic, Pacific, Indian, Southern...
    names = basin.attrs["flag_meanings"].split()
    assert dict(zip(names, basin.attrs["flag_values"].tolist(), strict=True)) == BASIN_NUMBERS
    assert basin.attrs["flag_values"].dtype == np.int32
    assert basin.attrs["_FillValue"] == basin.attrs["missing_value"] == -999
    assert "Only the five oceans" in basin.attrs["comment"]


def test_the_basin_numbers_are_the_table_s():
    found = Plugins.installed()
    spec = compile_spec(found, needs(awiesm3.recipes(), MODEL, found, BASIN))
    assert {name: number for number, name in spec.flags} == BASIN_NUMBERS


def test_without_a_basin_mask_only_basin_is_refused(tmp_path):
    grids = {"core3": str(mesh_diag(tmp_path / "core3"))}
    floor, basin = fixed(tmp_path, grids, [FLOOR, BASIN])
    assert floor.error is None
    assert "gave no basin" in str(basin.error)


@pytest.mark.parametrize(
    ("flags", "why"),
    [
        (BASIN_FLAGS | {4: "caspian_sea"}, "no basin 'caspian_sea' in CMIP's table"),
        ({}, "doesn't say what each of its numbers means"),
    ],
)
def test_a_basin_mask_that_says_something_else_is_refused(tmp_path, flags, why):
    mesh = write_basins(mesh_diag(tmp_path / "core3"))
    with xr.open_dataset(mesh / "basin_mask.nc") as ds:
        mask = ds.load()
    mask["basin"].attrs["flag_values"] = np.array(list(flags), "int32")
    mask["basin"].attrs["flag_meanings"] = " ".join(flags.values())
    mask.to_netcdf(mesh / "basin_mask.nc")
    with pytest.raises(MipwrightError, match=why):
        FESOM_MESH.geometry(on("core3", mesh), None)


def test_a_number_without_a_name_and_a_mask_of_another_mesh_are_refused(tmp_path):
    mesh = write_basins(mesh_diag(tmp_path / "core3"))
    with xr.open_dataset(mesh / "basin_mask.nc") as ds:
        mask = ds.load()
    mask["basin"][3] = 7
    mask.to_netcdf(mesh / "basin_mask.nc")
    with pytest.raises(MipwrightError, match=r"1 node\(s\) with a number that has no name"):
        FESOM_MESH.geometry(on("core3", mesh), None)
    write_basins(mesh, nodes=5)
    with pytest.raises(MipwrightError, match="expected basin for 6 nodes"):
        FESOM_MESH.geometry(on("core3", mesh), None)


def test_the_height_is_the_model_s_with_its_waves(written):
    orog = values(written, HEIGHT)
    np.testing.assert_allclose(orog.values, HEIGHTS, rtol=1e-6)
    assert "not 0 over the ocean" in orog.attrs["comment"]


def test_the_share_of_land_ends_at_100_percent(written):
    np.testing.assert_allclose(values(written, LAND).values, 100 * SHARE.clip(max=1), rtol=1e-6)


def test_the_rivers_have_the_atmosphere_s_cells(written):
    assert values(written, RIVERS).values.sum() == pytest.approx(4 * np.pi * 6371000.0**2)


def test_a_share_far_above_1_is_refused(tmp_path):
    path = write_land_share(tmp_path / "lsm.nc", SHARE * 1.1)
    with pytest.raises(MipwrightError, match=r"lsm is a share, from 0 to 1\.1"):
        OPENIFS_FIXED.geometry(on("oifs_land_share", path), None)


def test_a_field_that_changes_is_not_fixed(tmp_path):
    path = write_height(tmp_path / "orog.nc", HEIGHTS)
    with xr.open_dataset(path, decode_times=False) as ds:
        changed = ds.load()
    changed["orog"][5, 3] += 1.0
    changed.to_netcdf(path)
    with pytest.raises(MipwrightError, match=r"orog changes in time in 1 cell\(s\)"):
        OPENIFS_FIXED.geometry(on("oifs_height", path), None)


def test_the_file_with_the_field_has_to_be_named_and_have_it(tmp_path):
    with pytest.raises(MipwrightError, match=r"add input\.grids: \{oifs_height: <an"):
        OPENIFS_FIXED.geometry(MODEL.grids["oifs_height"], None)
    with pytest.raises(MipwrightError, match="no orog with a time and units"):
        OPENIFS_FIXED.geometry(on("oifs_height", write_cells(tmp_path / "cells.nc")), None)


def soil(base, land=(3, 9, 30)):
    """A run's outdata with what the soil layers are taken from."""
    write_soil_types(base / "outdata", slice(0, 3))
    write_lpj(base / "outdata", "tsl", land, lambda *_: 280.0, period=(1850, 1850))
    return base / "outdata"


def test_the_soil_layers_are_those_of_the_soil_temperature(tmp_path):
    outdata = soil(tmp_path)
    cells = str(write_cells(tmp_path / "cells.nc"))
    given = {
        "directory": "outdata",
        "years": [1850, 1850],
        "grids": {"lpj_guess": cells, "lpj_guess_soil": str(outdata)},
    }
    select = ["land.slthick.ti-sl-hxy-lnd.fx.glb", "land.tsl.tavg-sl-hxy-lnd.mon.glb"]
    outcomes = run(RunFile.load(runfile(tmp_path, input=given, select=select)))
    assert [o.error for o in outcomes] == [None, None]
    thick, warm = (xr.load_dataset(o.path) for o in outcomes)
    assert thick["slthick"].dims[0] == "depth" and thick["slthick"].shape == (15, 32)
    for name in ("depth", "depth_bnds", "latitude", "longitude"):
        np.testing.assert_array_equal(thick[name].values, warm[name].values)
    there = thick["slthick"].notnull()
    np.testing.assert_array_equal(there.values, warm["tsl"][0].notnull().values)
    assert np.flatnonzero(there[0].values).tolist() == [3, 9, 30]
    np.testing.assert_allclose(thick["slthick"].values[there.values], 0.1)
    assert "another soil" in thick["slthick"].attrs["comment"]


def test_the_record_has_the_two_files_of_the_soil_layers(tmp_path):
    outdata = soil(tmp_path)
    table, cells = LPJ_GUESS_SOIL.grid_files(on("lpj_guess_soil", outdata))
    assert table.name == "tsl_monthly.out"
    assert "static_slt" in cells.name
    assert LPJ_GUESS_SOIL.grid_files(on("lpj_guess_soil", tmp_path / "nothing")) == []


def test_the_soil_layers_need_both_files(tmp_path):
    with pytest.raises(MipwrightError, match=r"add input\.grids: \{lpj_guess_soil: <the run's"):
        LPJ_GUESS_SOIL.geometry(MODEL.grids["lpj_guess_soil"], None)
    outdata = soil(tmp_path)
    next(outdata.glob("oifs/*slt*")).unlink()
    with pytest.raises(MipwrightError, match=r"no file .*static_slt"):
        LPJ_GUESS_SOIL.geometry(on("lpj_guess_soil", outdata), None)
