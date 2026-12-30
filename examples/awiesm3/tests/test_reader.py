"""The XIOS reader on files laid out like AWI-ESM3's esm-hist OpenIFS output (headers read on
Levante, 2026-12-20), and the whole path from those files to checked output."""

from dataclasses import replace
from typing import cast

import awiesm3
import numpy as np
import pytest
import xarray as xr
from awiesm3 import reader as reader_module
from awiesm3.fesom_mesh import FESOM_MESH
from awiesm3.reader import READER, to_canonical
from xios_files import (
    CORE3,
    PLEV19,
    fesom,
    mesh_diag,
    native,
    resolved,
    subdaily,
    variable,
    write,
    write_fesom,
    write_native,
    xios,
)

from mipwright import canonical, plugins
from mipwright.errors import MipwrightError
from mipwright.finish import finish
from mipwright.kinds import AxisKind
from mipwright.mip import compile_variable
from mipwright.model import ModelVariable
from mipwright.recipe import Operation, parse
from mipwright.recipe.evaluate import derive_units, evaluate
from mipwright.units import Correction, conversion, to_cf

MODEL = awiesm3.model()
OPS = {n: cast(Operation, op) for n, op in plugins.load("mipwright.operations").items()}
KINDS = {n: cast(AxisKind, k) for n, k in plugins.load("mipwright.kinds").items()}
CLAIMS = {name: kind.claims for name, kind in KINDS.items()}
# the package


def test_the_package_registers_its_model_and_reader():
    assert plugins.load("mipwright.models")["awiesm3-lr"] is awiesm3.model
    assert plugins.load("mipwright.readers")["xios"] is READER


def test_every_recipe_parses_against_the_model():
    for text in awiesm3.recipes().values():
        parse(text, MODEL.inputs(), OPS, MODEL.grid_fields())


# one file to canonical form


def test_2t_is_canonical_without_xios_names_or_attributes():
    ds = to_canonical(xios("2t", "K"), variable("2t"))
    assert canonical.problems(ds) == []
    assert sorted(map(str, ds.variables)) == ["2t", "lat", "lon", "time", "time_bounds"]
    assert ds["2t"].attrs == {"units": "K", "time_method": "mean"}
    assert ds["2t"].encoding == {}
    assert ds["time"].encoding == {"calendar": "gregorian"}


def test_snapshots_have_no_time_bounds():
    # XIOS writes bounds for them too, both equal to the instant
    raw = xios("2t", "K", hours=3, instant=True)
    ds = to_canonical(raw, variable("2t"))
    assert canonical.problems(ds) == []
    assert sorted(map(str, ds.variables)) == ["2t", "lat", "lon", "time"]
    assert ds["2t"].attrs == {"units": "K", "time_method": "point"}
    assert ds["time"].encoding == {"calendar": "gregorian"}
    np.testing.assert_array_equal(ds["time"].values, raw["time_counter"].values)


def test_snapshots_with_an_interval_keep_it_for_the_run_to_refuse():
    raw = xios("2t", "K", hours=3)
    raw["2t"].attrs["online_operation"] = "instant"
    assert "time_bounds" in to_canonical(raw, variable("2t"))


def test_accumulated_fields_say_so():
    ds = to_canonical(xios("tsr", "J m-2"), MODEL.readable()["tsr"])
    assert ds["tsr"].attrs == {"units": "J m-2", "accumulated": "1h", "time_method": "mean"}


def test_pressure_levels_point_down():
    ds = to_canonical(xios("t", "K", levels=PLEV19), variable("t"))
    assert ds["level"].attrs == {"units": "Pa", "positive": "down", "level_kind": "pressure"}
    assert canonical.problems(ds) == []


def test_levels_need_a_level_kind():
    t = replace(variable("t"), level_kind=None)
    with pytest.raises(
        MipwrightError, match="t: has levels; the model description gives no level_kind"
    ):
        to_canonical(xios("t", "K", levels=PLEV19), t)


def test_units_are_filled_but_never_replaced():
    filled = to_canonical(xios("tsr", None), replace(MODEL.readable()["tsr"], units="J m-2"))
    assert filled["tsr"].attrs["units"] == "J m-2"
    with pytest.raises(MipwrightError, match="file says 'K', model description says 'degC'"):
        to_canonical(xios("2t", "K"), replace(variable("2t"), units="degC"))


def test_the_opened_dataset_is_not_changed():
    raw = xios("2t", "K")
    before = {n: (dict(v.attrs), dict(v.encoding)) for n, v in raw.variables.items()}
    to_canonical(raw, variable("2t"))
    assert {n: (dict(v.attrs), dict(v.encoding)) for n, v in raw.variables.items()} == before


def test_native_cells_keep_their_corners():
    ds = to_canonical(native("tasmax", days=3), MODEL.readable()["tasmax"])
    assert canonical.problems(ds) == []
    assert canonical.layout(ds) == "unstructured"
    assert sorted(map(str, ds.variables)) == [
        "lat",
        "lat_vertices",
        "lon",
        "lon_vertices",
        "tasmax",
        "time",
        "time_bounds",
    ]
    assert ds["lat_vertices"].dims == ("cell", "vertex")
    assert ds["lat"].attrs == ds["lat_vertices"].attrs == {}
    assert ds["tasmax"].attrs == {"units": "K", "time_method": "maximum"}
    assert canonical.data_variables(ds) == ["tasmax"]


def test_native_years_join_with_one_set_of_corners(tmp_path):
    files = [write_native(tmp_path, "tasmin", year=y) for y in (1850, 1851)]
    data = READER.read(files, [MODEL.readable()["tasmin"]], None)
    assert data.sizes["time"] == 365 * 2
    assert data["lat_vertices"].dims == ("cell", "vertex")
    assert canonical.problems(data) == []


def test_only_a_file_in_many_small_pieces_is_read_ahead(tmp_path, monkeypatch):
    ahead = []
    monkeypatch.setattr(reader_module, "read_ahead", ahead.append)
    monkeypatch.setattr(reader_module, "MANY_STEPS", 700)
    v = variable("2t@oifs_1h")
    ds = native("2t", "K", **subdaily("oifs_1h"))  # 744 hours
    paths = []
    for steps, chunk in ((744, 1), (400, 1), (744, 24)):
        path = tmp_path / f"{steps}-{chunk}" / v.files.format(year=1850)
        path.parent.mkdir(parents=True)
        sizes = {"2t": {"chunksizes": (chunk, ds.sizes["cell"])}}
        ds.isel(time_counter=slice(steps)).to_netcdf(path, engine="netcdf4", encoding=sizes)
        assert READER.read([path], [v], None).sizes["time"] == steps
        paths.append(path)
    assert ahead == paths[:1]


def test_a_file_is_read_ahead_before_its_time_axis_is(tmp_path, monkeypatch):
    path = write_native(tmp_path, "2t@oifs_1h", **subdaily("oifs_1h"))
    done = []
    monkeypatch.setattr(reader_module, "in_small_pieces", lambda p: True)
    monkeypatch.setattr(reader_module, "read_ahead", lambda p: done.append("ahead"))
    really = xr.open_dataset
    monkeypatch.setattr(
        reader_module.xr, "open_dataset", lambda *a, **k: done.append("open") or really(*a, **k)
    )
    reader_module.opened(path)
    assert done == ["ahead", "open"]


def test_years_join_without_reading_the_data(tmp_path):
    files = [write_native(tmp_path, "tasmin", year=y) for y in (1850, 1851)]
    data = READER.read(files, [MODEL.readable()["tasmin"]], None)
    chunks = data["tasmin"].chunks
    assert chunks is not None and set(chunks[0]) == {1}  # dask, one time step per chunk
    eager = xr.concat([xr.open_dataset(f)["tasmin"] for f in files], dim="time_counter")
    np.testing.assert_array_equal(data["tasmin"].values, eager.values)


# files to checked output

CASES = {
    "atmos.tas.tavg-h2m-hxy-u.mon.glb": {"2t": ("K", {})},
    "atmos.rsut.tavg-u-hxy-u.mon.glb": {
        "tisr": ("J m-2", {"value": 3600.0 * 400}),
        "tsr": ("J m-2", {"value": 3600.0 * 300}),
    },
    "atmos.ta.tavg-p19-hxy-air.mon.glb": {
        "t": ("K", {"levels": PLEV19}),
        "sp": ("Pa", {"value": 95000.0}),  # 1000 hPa is below the ground, 925 hPa is not
    },
}


@pytest.mark.parametrize("branded", sorted(CASES))
def test_files_to_checked_output(tmp_path, branded):
    files = []
    for name, (units, kwargs) in CASES[branded].items():
        for year in (1850, 1851):
            files.append(write(tmp_path, name, units, year=year, **kwargs))
    # rsut from the fields on the regular grid; AWI-ESM3's own recipe reads it from one file
    recipes = {**awiesm3.recipes(), "atmos.rsut.tavg-u-hxy-u.mon.glb": "deaccumulate(tisr - tsr)"}
    recipe = parse(recipes[branded], MODEL.inputs(), OPS, MODEL.grid_fields())
    data = READER.read(files, resolved(branded, recipe), None)
    assert data.sizes["time"] == 24
    out_name = branded.split(".")[1]
    result = evaluate(recipe, data, OPS, out_name)
    spec = compile_variable(branded, horizontal="regular_xy", kinds=CLAIMS)
    finished = finish(result, spec, KINDS)
    assert {r.status for r in finished.results} <= {"pass", "na"}
    if out_name == "rsut":
        np.testing.assert_allclose(finished.dataset["rsut"].values, 100.0)
    if out_name == "ta":
        ta = finished.dataset["ta"].load()
        assert ta["plev"][ta.isnull().all(["time", "lat", "lon"])].values.tolist() == [100000.0]
        assert int(ta.isnull().sum()) == ta.sel(plev=100000.0).size


def test_a_variable_no_file_has(tmp_path):
    path = write(tmp_path, "tisr", "J m-2")
    with pytest.raises(MipwrightError, match="no file has tsr"):
        READER.read([path], [MODEL.readable()["tisr"], MODEL.readable()["tsr"]], None)


@pytest.mark.parametrize(
    ("branded", "name", "units"),
    [
        ("atmos.tas.tmax-h2m-hxy-u.day.glb", "tasmax", "K"),
        ("atmos.tas.tmin-h2m-hxy-u.day.glb", "tasmin", "K"),
        ("atmos.sfcWind.tmax-h10m-hxy-u.day.glb", "sfcWindmax", "m s-1"),
    ],
)
def test_native_files_to_checked_output(tmp_path, branded, name, units):
    out_name = branded.split(".")[1]
    files = [write_native(tmp_path, name, units, year=y) for y in (1850, 1851)]
    recipe = parse(awiesm3.recipes()[branded], MODEL.inputs(), OPS, MODEL.grid_fields())
    data = READER.read(files, resolved(branded, recipe), None)
    result = evaluate(recipe, data, OPS, out_name)
    spec = compile_variable(branded, horizontal="unstructured_xy", kinds=CLAIMS)
    finished = finish(result, spec, KINDS)
    assert {r.status for r in finished.results} <= {"pass", "na"}
    out = finished.dataset
    assert out[out_name].dims == ("time", "i")
    assert out[out_name].encoding["coordinates"] == "height latitude longitude"
    np.testing.assert_array_equal(out[out_name].values, data[name].values)  # cell order kept


# FESOM (REcoM): nodes, z-levels, level bounds from the mesh

DIC = ModelVariable(name="DIC", grid="core3", files="DIC.fesom.{year}.nc", level_kind="depth")
CO2F = ModelVariable(name="CO2f", grid="core3", files="CO2f.fesom.{year}.nc")


def core3(path):
    return replace(MODEL.grids["core3"], path=str(path))


def test_fesom_nodes_and_levels_are_canonical():
    ds = to_canonical(fesom("DIC"), DIC)
    assert canonical.problems(ds) == []
    assert ds["DIC"].dims == ("time", "cell", "level")
    assert ds["level"].values.tolist() == [2.5, 7.5, 15.0, 25.0]
    assert ds["level"].attrs == {"units": "m", "positive": "down", "level_kind": "depth"}
    assert ds["lat_vertices"].shape == (6, 8)
    assert "time_bounds" in ds


def test_fesom_surface_fields_have_no_levels():
    ds = to_canonical(fesom("CO2f", levels=False), CO2F)
    assert canonical.problems(ds) == []
    assert ds["CO2f"].dims == ("time", "cell")


def test_a_variable_named_otherwise_in_its_files():
    daily = ModelVariable(name="NPPn@fesom_day", grid="core3", files="x", variable="NPPn")
    ds = to_canonical(fesom("NPPn", levels=False), daily)
    assert canonical.problems(ds) == []
    assert "NPPn@fesom_day" in ds and "NPPn" not in ds
    with pytest.raises(
        MipwrightError, match=r"NPPn@fesom_day \(NPPn in the files\): not in the file"
    ):
        to_canonical(fesom("CO2f", levels=False), daily)


def test_two_variables_with_one_name_in_the_files_are_refused(tmp_path):
    monthly = ModelVariable(name="NPPn", grid="core3", files="x")
    daily = ModelVariable(name="NPPn@fesom_day", grid="core3", files="y", variable="NPPn")
    with pytest.raises(MipwrightError) as err:
        READER.read([], [monthly, daily], None)
    assert err.value.problems == ("NPPn, NPPn@fesom_day are all 'NPPn' in the files",)


def test_the_mesh_gives_level_bounds(tmp_path):
    geometry = FESOM_MESH.geometry(core3(mesh_diag(tmp_path / "core3")), None)
    assert geometry.coords["level_bounds"].values.tolist() == [
        [0.0, 5.0],
        [5.0, 10.0],
        [10.0, 20.0],
        [20.0, 30.0],
    ]
    path = tmp_path / "DIC.fesom.1850.nc"
    fesom("DIC").to_netcdf(path)
    ds = READER.read([path], [DIC], geometry)
    assert ds["level_bounds"].dims == ("level", "bound")
    assert ds["level_bounds"].values[0].tolist() == [0.0, 5.0]


def test_a_mesh_with_other_levels_is_refused(tmp_path):
    mesh = mesh_diag(tmp_path / "other", interfaces=[0.0, 10.0, 20.0, 40.0, 60.0])
    geometry = FESOM_MESH.geometry(core3(mesh), None)
    path = tmp_path / "DIC.fesom.1850.nc"
    fesom("DIC").to_netcdf(path)
    with pytest.raises(MipwrightError, match="not the mesh's 4 mid-points"):
        READER.read([path], [DIC], geometry)


W = ModelVariable(name="w", grid="core3", files="w.fesom.{year}.nc", level_kind="depth")


def test_the_edges_of_the_layers(tmp_path):
    """The files have the edges as float32, the mesh in full; it gives them no bounds."""
    mesh = mesh_diag(tmp_path / "core3", interfaces=[-0.0, 5.1, 10.3, 20.7, 31.0])
    geometry = FESOM_MESH.geometry(core3(mesh), None)
    path = tmp_path / "w.fesom.1850.nc"
    fesom("w", "m s-1", edges=True, interfaces=[-0.0, 5.1, 10.3, 20.7, 31.0]).to_netcdf(path)
    ds = READER.read([path], [W], geometry)
    assert ds["level"].values.tolist() == [0.0, 5.1, 10.3, 20.7, 31.0]
    assert ds["level"].attrs["level_at"] == "edges" and "level_bounds" not in ds


def test_the_edges_of_another_mesh_are_refused(tmp_path):
    mesh = mesh_diag(tmp_path / "other", interfaces=[0.0, 10.0, 20.0, 40.0, 60.0])
    path = tmp_path / "w.fesom.1850.nc"
    fesom("w", "m s-1", edges=True).to_netcdf(path)
    with pytest.raises(MipwrightError, match="not the mesh's 4 mid-points or their 5 edges"):
        READER.read([path], [W], FESOM_MESH.geometry(core3(mesh), None))


O2_200 = ModelVariable(name="O2", grid="core3", files="x", level_kind="depth")


def around_200(tmp_path, interfaces, positions=None):
    path = tmp_path / "O2_200.fesom.1850.nc"
    ds = fesom("O2", daily=True, days=3, around_200=True, interfaces=interfaces)
    if positions:
        ds = ds.assign_coords(nz_200=ds["nz_200"].copy(data=np.array(positions, "float32")))
    ds.to_netcdf(path)
    mesh = mesh_diag(tmp_path / "core3", interfaces=CORE3)
    return READER.read([path], [O2_200], FESOM_MESH.geometry(core3(mesh), None))


def test_the_two_layers_around_200_m(tmp_path):
    """They get the mesh's depths and the bounds of these two."""
    ds = around_200(tmp_path, CORE3)
    assert ds["level"].values.tolist() == [175.0, 210.0]
    assert ds["level_bounds"].values.tolist() == [[160.0, 190.0], [190.0, 230.0]]
    assert canonical.problems(ds) == []


@pytest.mark.parametrize("positions", [(175.0, 255.0), (170.0, 210.0), (210.0, 175.0)])
def test_two_layers_that_are_not_neighbours_in_the_mesh_are_refused(tmp_path, positions):
    with pytest.raises(MipwrightError, match="not neighbours among the mesh's 47 mid-points"):
        around_200(tmp_path, CORE3, positions)


def surface_file(name, depth=2.5):
    """A daily ``_sfc`` file: one layer ``nz_sfc`` (the uppermost mid-point), as on Levante."""
    ds = fesom(name, levels=False, daily=True, surface=True)
    return ds.assign_coords(nz_sfc=ds["nz_sfc"].copy(data=np.array([depth], "float32")))


PHYC_SFC = ModelVariable(name="PhyC_sfc", grid="core3", files="x", variable="PhyC")


def test_a_surface_file_has_no_levels(tmp_path):
    ds = to_canonical(surface_file("PhyC"), PHYC_SFC)
    assert canonical.problems(ds) == []
    assert ds["PhyC_sfc"].dims == ("time", "cell")
    assert "nz_sfc" not in ds.variables
    geometry = FESOM_MESH.geometry(core3(mesh_diag(tmp_path / "core3")), None)
    path = tmp_path / "PhyC_sfc.fesom.1850.nc"
    surface_file("PhyC").to_netcdf(path)
    assert READER.read([path], [PHYC_SFC], geometry)["PhyC_sfc"].dims == ("time", "cell")


def test_a_surface_layer_below_the_top_is_refused(tmp_path):
    geometry = FESOM_MESH.geometry(core3(mesh_diag(tmp_path / "core3")), None)
    path = tmp_path / "PhyC_sfc.fesom.1850.nc"
    surface_file("PhyC", depth=7.5).to_netcdf(path)
    with pytest.raises(
        MipwrightError, match=r"surface layer is at 7\.5 m, the mesh's top mid-point at 2\.5 m"
    ):
        READER.read([path], [PHYC_SFC], geometry)


def test_the_mesh_must_be_there(tmp_path):
    with pytest.raises(MipwrightError, match=r"no fesom\.mesh\.diag\.nc"):
        FESOM_MESH.geometry(core3(tmp_path), None)
    with pytest.raises(MipwrightError, match="doesn't say where the mesh is"):
        FESOM_MESH.geometry(replace(MODEL.grids["core3"], path=None), None)


def test_fesom_files_to_checked_depth_output(tmp_path):
    geometry = FESOM_MESH.geometry(core3(mesh_diag(tmp_path / "core3")), None)
    path = tmp_path / "DIC.fesom.1850.nc"
    fesom("DIC").to_netcdf(path)
    data = READER.read([path], [DIC], geometry)
    branded = "ocnBgchem.dissic.tavg-ol-hxy-sea.mon.glb"
    spec = compile_variable(
        branded, horizontal="unstructured_xy", kinds=CLAIMS, levels=MODEL.grids["core3"].levels
    )
    result = evaluate(parse("DIC", {"DIC"}, OPS), data, OPS, spec.out_name)
    done = finish(result, spec, KINDS)
    assert done.dataset["dissic"].dims == ("time", "lev", "i")
    assert done.dataset["lev_bnds"].values[-1].tolist() == [20.0, 30.0]
    assert {r.status for r in done.results} <= {"pass", "na"}


def test_a_units_correction_replaces_the_files_units_and_says_so():
    fix = Correction(found="[mmol/m3]", units="mmol m-3", reason="REcoM puts units in brackets")
    ds = to_canonical(fesom("DIC", "[mmol/m3]"), replace(DIC, units_correction=fix))
    assert ds["DIC"].attrs == {
        "units": "mmol m-3",
        "units_source": "corrected",
        "units_note": "REcoM puts units in brackets",
        "time_method": "mean",
    }


def test_a_correction_the_file_no_longer_needs_is_refused():
    fix = Correction(found="[mmol/m3]", units="mmol m-3", reason="REcoM puts units in brackets")
    with pytest.raises(MipwrightError, match="check the correction is still needed"):
        to_canonical(fesom("DIC", "mmol m-3"), replace(DIC, units_correction=fix))


def test_brackets_without_a_correction_are_refused():
    with pytest.raises(MipwrightError, match="not CF"):
        to_canonical(fesom("DIC", "[mmol/m3]"), DIC)


# REcoM outputs from files laid out and labelled as the real ones (units as REcoM writes them)

FOUND = {  # units: as REcoM writes them
    "mmol m-2 d-1": {"mmolC/m2/d", "mmolN/m2/d"},
    "mmol m-3": {"[mmol/m3]"},
    "mg m-3": {"[mg/m3]"},
}
RECOM = {  # branded: ({input: value}, expected output value)
    "ocnBgchem.fgco2.tavg-u-hxy-sea.mon.glb": ({"CO2f": 1.0}, 12.011e-6 / 86400),
    "ocnBgchem.dissic.tavg-ol-hxy-sea.mon.glb": ({"DIC": 2.0}, 2e-3),
    "ocnBgchem.phyc.tavg-ol-hxy-sea.mon.glb": ({"PhyC": 1.0, "DiaC": 2.0}, 3e-3),
    "ocnBgchem.chl.tavg-ol-hxy-sea.mon.glb": ({"PhyChl": 1.0, "DiaChl": 2.0}, 3e-6),
    "ocnBgchem.intpp.tavg-u-hxy-sea.mon.glb": ({"NPPn": 1.0, "NPPd": 2.0}, 3e-3 / 86400),
    "ocnBgchem.intpbn.tavg-u-hxy-sea.mon.30S-90S": ({"NNAn": 1.0, "NNAd": 2.0}, 3e-3 / 86400),
}


@pytest.mark.parametrize("branded", sorted(RECOM))
def test_recom_files_to_checked_output(tmp_path, branded):
    inputs, expected = RECOM[branded]
    files = []
    for name, value in inputs.items():
        fix = variable(name).units_correction
        assert fix is not None and fix.found in FOUND[fix.units]
        files.append(write_fesom(tmp_path, name, fix.found, value=value))
    grid = MODEL.grids["core3"]
    geometry = FESOM_MESH.geometry(core3(mesh_diag(tmp_path / "core3")), None)
    recipe = parse(awiesm3.recipes()[branded], MODEL.inputs(), OPS, MODEL.grid_fields())
    data = READER.read(files, resolved(branded, recipe), geometry)
    out_name = branded.split(".")[1]
    spec = compile_variable(branded, horizontal="unstructured_xy", kinds=CLAIMS, levels=grid.levels)
    finished = finish(evaluate(recipe, data, OPS, out_name), spec, KINDS)
    assert {r.status for r in finished.results} <= {"pass", "na"}
    np.testing.assert_allclose(finished.dataset[out_name].values, expected, rtol=1e-6)
    assert ("lev" in finished.dataset.dims) == any(a.kind == "depth" for a in spec.axes)
    if spec.region == "30S-90S":  # the test mesh's nodes at 30S and 56S, of six
        assert finished.dataset["latitude"].values.round(6).tolist() == [-30.0, -56.442690]


# FESOM cells: the mesh's closed cells and exact centres replace the files' (open at the coast)


def test_the_mesh_gives_the_cells(tmp_path):
    geometry = FESOM_MESH.geometry(core3(mesh_diag(tmp_path / "core3")), None)
    path = tmp_path / "CO2f.fesom.1850.nc"
    fesom("CO2f", levels=False).to_netcdf(path)
    ds = READER.read([path], [CO2F], geometry)
    assert ds["lat_vertices"].shape == (6, 16)
    assert ds["lat"].dtype == np.float64
    np.testing.assert_array_equal(ds["lat"].values, geometry.coords["lat"].values)


def test_a_mesh_with_other_centres_is_refused(tmp_path):
    geometry = FESOM_MESH.geometry(core3(mesh_diag(tmp_path / "core3", shift=0.5)), None)
    path = tmp_path / "CO2f.fesom.1850.nc"
    fesom("CO2f", levels=False).to_netcdf(path)
    with pytest.raises(MipwrightError, match="6 cell centre"):
        READER.read([path], [CO2F], geometry)


def test_a_mesh_with_other_nodes_is_refused(tmp_path):
    geometry = FESOM_MESH.geometry(core3(mesh_diag(tmp_path / "core3", nodes=7)), None)
    path = tmp_path / "CO2f.fesom.1850.nc"
    fesom("CO2f", levels=False).to_netcdf(path)
    with pytest.raises(MipwrightError, match="the files have 6 cells, the mesh 7"):
        READER.read([path], [CO2F], geometry)


@pytest.mark.parametrize(
    ("branded", "scale"),
    [
        # AWI's published dfe is DFe x 1e-6 and pp is (NPPn3D + NPPd3D) / 86400 / 1000 (checked
        # on Levante 2026-12-20): the corrections give the same factors.
        ("ocnBgchem.dfe.tavg-ol-hxy-sea.mon.glb", 1e-6),
        ("ocnBgchem.pp.tavg-ol-hxy-sea.mon.glb", 1e-3 / 86400),
    ],
)
def test_corrected_recom_units_convert_like_awis_output(branded, scale):
    recipe = parse(awiesm3.recipes()[branded], MODEL.inputs(), OPS, MODEL.grid_fields())
    units = {v.name: cast(Correction, v.units_correction).units for v in resolved(branded, recipe)}
    spec = compile_variable(
        branded, horizontal="unstructured_xy", kinds=CLAIMS, levels=MODEL.grids["core3"].levels
    )
    convert = conversion(to_cf(derive_units(recipe, units, OPS)), spec.units, layer="finish")
    assert convert.scale == pytest.approx(scale) and convert.offset == 0.0


def test_the_meshs_levels_replace_the_files_float32_ones(tmp_path):
    mesh = mesh_diag(tmp_path / "core3", interfaces=[0.0, 5.1, 10.3, 20.7, 31.0])
    geometry = FESOM_MESH.geometry(core3(mesh), None)
    levels = geometry.coords["level"].values
    raw = fesom("DIC")
    raw = raw.assign_coords(nz=raw["nz"].copy(data=levels.astype("float32")))
    path = tmp_path / "DIC.fesom.1850.nc"
    raw.to_netcdf(path)
    ds = READER.read([path], [DIC], geometry)
    assert ds["level"].values.tolist() == levels.tolist()
    assert ds["level"].attrs["level_kind"] == "depth"


def test_a_field_without_time_in_yearly_files(tmp_path):
    paths = []
    for year in (1850, 1851):
        raw = xios("2t", "K", year=year).isel(time_counter=0, drop=True)
        raw = raw.drop_vars(
            ["time_counter_bounds", "time_centered_bounds", "time_centered"], errors="ignore"
        )
        raw["2t"].attrs["online_operation"] = "once"
        paths.append(tmp_path / f"2t_{year}.nc")
        raw.to_netcdf(paths[-1])
    ds = READER.read(paths, [variable("2t")], None)
    assert ds["2t"].dims == ("lat", "lon")


def test_years_on_different_grids_are_named(tmp_path):
    paths = []
    for year, grid in ((1850, (4, 8)), (1851, (6, 8))):
        paths.append(tmp_path / f"2t_{year}.nc")
        xios("2t", "K", year=year, grid=grid).to_netcdf(paths[-1])
    with pytest.raises(MipwrightError, match="2t: its files don't agree") as err:
        READER.read(paths, [variable("2t")], None)
    assert err.value.problems == ("lat: 4 in 2t_1850.nc; 6 in 2t_1851.nc",)


def attribute(name, value):
    return lambda ds: ds.assign(tasmin=ds["tasmin"].assign_attrs({name: value}))


LATER_YEAR = {
    "units": (attribute("units", "degC"), "units: K in {0}; degC in {1}"),
    "time method": (
        attribute("online_operation", "average"),
        "time_method: minimum in {0}; mean in {1}",
    ),
    "no time bounds": (
        lambda ds: ds.drop_vars("time_counter_bounds"),
        "time_bounds: there in {0}; missing in {1}",
    ),
    "no corners": (
        lambda ds: ds.drop_vars("bounds_lat"),
        "lat_vertices: there in {0}; missing in {1}",
    ),
    "other corners": (
        lambda ds: ds.assign(bounds_lat=ds["bounds_lat"] + 1),
        "lat_vertices: other values in {1} than in {0}",
    ),
}


def native_years(tmp_path, change):
    """Two years on the native grid, the second one changed."""
    paths = [write_native(tmp_path, "tasmin", year=y) for y in (1850, 1851)]
    with xr.open_dataset(paths[1], decode_times=False) as ds:
        changed = change(ds.load())
    paths[1].unlink()
    changed.to_netcdf(paths[1])
    return paths


@pytest.mark.parametrize("case", sorted(LATER_YEAR))
def test_a_later_year_that_differs_is_refused(tmp_path, case):
    change, said = LATER_YEAR[case]
    paths = native_years(tmp_path, change)
    with pytest.raises(MipwrightError, match="tasmin: its files don't agree") as err:
        READER.read(paths, [MODEL.readable()["tasmin"]], None)
    assert err.value.problems == (said.format(*(p.name for p in paths)),)


def test_a_later_year_with_its_cells_in_another_order_is_refused(tmp_path):
    paths = native_years(tmp_path, lambda ds: ds.isel(cell=slice(None, None, -1)))
    with pytest.raises(MipwrightError, match="its files don't agree") as err:
        READER.read(paths, [MODEL.readable()["tasmin"]], None)
    assert {p.split(":")[0] for p in err.value.problems} >= {"lat", "lon"}


def test_every_fesom_file_is_compared_not_only_the_first(tmp_path):
    """The mesh is compared with the joined files, which have the first one's cells."""
    geometry = FESOM_MESH.geometry(core3(mesh_diag(tmp_path / "core3")), None)
    paths = [tmp_path / f"CO2f.fesom.{year}.nc" for year in (1850, 1851)]
    raw = fesom("CO2f", levels=False)
    raw.to_netcdf(paths[0])
    raw.isel(nod2=slice(None, None, -1)).to_netcdf(paths[1])
    with pytest.raises(MipwrightError, match="CO2f: its files don't agree") as err:
        READER.read(paths, [CO2F], geometry)
    assert {p.split(":")[0] for p in err.value.problems} == {"lat", "lon"}


def test_corners_that_the_mesh_replaces_may_differ(tmp_path):
    geometry = FESOM_MESH.geometry(core3(mesh_diag(tmp_path / "core3")), None)
    paths = [tmp_path / f"CO2f.fesom.{year}.nc" for year in (1850, 1851)]
    fesom("CO2f", levels=False).to_netcdf(paths[0])
    later = fesom("CO2f", levels=False, year=1851)
    later.assign(bounds_lat=later["bounds_lat"] + 1).to_netcdf(paths[1])
    assert READER.read(paths, [CO2F], geometry).sizes["time"] == 24


def test_a_damaged_file_is_named(tmp_path):
    path = tmp_path / "2t.nc"
    path.write_bytes(b"not a netCDF file")
    with pytest.raises(MipwrightError, match=r"can't read .*2t\.nc"):
        READER.read([path], [variable("2t")], None)


def test_mesh_files_of_two_meshes_are_refused(tmp_path):
    mesh = mesh_diag(tmp_path / "core3")
    other = mesh_diag(tmp_path / "other", nodes=8)
    (mesh / "mesh.nc").write_bytes((other / "mesh.nc").read_bytes())
    grid = replace(core3(mesh), fields=("cell_area", "level_area"))
    with pytest.raises(MipwrightError, match=r"has 6 nodes, mesh\.nc 8"):
        FESOM_MESH.geometry(grid, None)


def test_snapshots_only_the_description_calls_so_have_no_time_bounds():
    """Without ``online_operation`` the bounds stayed, and the run refused the steps' length."""
    raw = xios("2t", "K", hours=3, instant=True)
    del raw["2t"].attrs["online_operation"]
    ds = to_canonical(raw, replace(variable("2t"), time_method="point"))
    assert canonical.TIME_BOUNDS not in ds
    assert canonical.TIME_BOUNDS in to_canonical(raw, variable("2t"))
