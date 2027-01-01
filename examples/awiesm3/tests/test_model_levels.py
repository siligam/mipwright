"""The atmosphere's model levels: OpenIFS's table of coefficients, the reader, and runs with the
surface pressure averaged from hourly files."""

from dataclasses import replace

import awiesm3
import numpy as np
import pytest
import xarray as xr
from awiesm3.openifs_levels import OPENIFS_EDGES, OPENIFS_LEVELS
from awiesm3.reader import READER, to_canonical
from test_official_checker import findings
from test_run import runfile
from xios_files import (
    MODEL_LEVELS,
    MODEL_LEVELS_DAILY_OR_6H,
    model_levels,
    native,
    variable,
    write_vtable,
)

from mipwright import canonical
from mipwright.diagnose import diagnose
from mipwright.errors import MipwrightError
from mipwright.record import find_record
from mipwright.run import run
from mipwright.runfile import RunFile

A, B = [0.0, 2000.0, 1000.0, 0.0], [0.0, 0.1, 0.6, 1.0]  # three levels, top first
OUTPUTS = {
    name: f"atmos{'Chem' * (name == 'o3_ml')}.{name.removesuffix('_ml')}.tavg-al-hxy-u.mon.glb"
    for name in MODEL_LEVELS
}
MOLES = {"o3": 28.9644 / 47.9942, "co2": 28.9644 / 44.0095}  # from a share of the mass
MODEL = awiesm3.model()


def put(directory, name, units, values, **kwargs):
    """A native file whose values are ``values`` for each level, or ``values(time)``."""
    v = variable(name)
    ds = native(v.in_file, units, **kwargs)
    x = ds[v.in_file]
    along = "time_counter" if callable(values) else "model_levels"
    numbers = values(np.arange(x.sizes[along])) if callable(values) else values
    shape = [-1 if d == along else 1 for d in x.dims]
    data = np.broadcast_to(np.reshape(numbers, shape), x.shape).astype("float32")
    ds[v.in_file] = x.copy(data=data)
    path = directory / v.files.format(year=1850)
    path.parent.mkdir(parents=True, exist_ok=True)
    ds.to_netcdf(path, engine="netcdf4")


def write_inputs(base, names, **grid):
    for name in names:
        options = {**model_levels(name, 3), **grid}
        put(base / "outdata", name, MODEL_LEVELS[name], [1.0, 2.0, 3.0], **options)
    hourly = {"hours": 1, "month": None, "operation": "average", **grid}
    # hour after hour 1 Pa more
    put(base / "outdata", "sp@oifs_1h", "Pa", lambda t: 90000.0 + t, **hourly)
    return write_vtable(base / "vtable_L3", A, B)


def run_file(base, names, table, **inputs):
    given = {"directory": "outdata", "years": [1850, 1850], **inputs}
    if table:
        given["grids"] = {"oifs_levels": str(table)}
    return RunFile.load(runfile(base, input=given, select=[OUTPUTS[n] for n in names]))


@pytest.fixture(scope="module")
def written(tmp_path_factory):
    base = tmp_path_factory.mktemp("levels")
    table = write_inputs(base, MODEL_LEVELS)
    outcomes = run(run_file(base, MODEL_LEVELS, table))
    assert {o.branded: o.error for o in outcomes} == dict.fromkeys(OUTPUTS.values())
    return {o.branded.split(".")[1]: o for o in outcomes}


@pytest.mark.parametrize("name", ["cl", "cli", "clw", "hus", "ta", "o3", "co2"])
def test_the_levels_are_written_from_the_surface_upwards(written, name):
    with xr.open_dataset(written[name].path) as ds:
        assert ds[name].dims == ("time", "lev", "i")
        want = np.array([3.0, 2.0, 1.0]) * MOLES.get(name, 1)
        np.testing.assert_allclose(ds[name][0, :, 0], want, rtol=1e-5)
        np.testing.assert_allclose(ds["ap"], [500.0, 1500.0, 1000.0])
        np.testing.assert_allclose(ds["b"], [0.8, 0.35, 0.05])
        np.testing.assert_allclose(ds["lev"], ds["ap"] / 1e5 + ds["b"])
        np.testing.assert_allclose(ds["b_bnds"], [[1.0, 0.6], [0.6, 0.1], [0.1, 0.0]])


def test_the_surface_pressure_is_the_mean_of_each_month(written):
    with xr.open_dataset(written["ta"].path) as ds:
        assert ds["ps"].dims == ("time", "i")
        january = 31 * 24
        assert ds["ps"][0, 0] == pytest.approx(90000 + (january - 1) / 2)
        assert ds["ps"][1, 0] == pytest.approx(90000 + january + (28 * 24 - 1) / 2)


SIX_HOURLY = {"hus_ml@oifs_6h_ml": "hus", "ta_ml@oifs_6h_ml": "ta", "ua_ml": "ua", "va_ml": "va"}
SIX_HOURLY |= {"zg_ml": "zg"}


def test_snapshots_have_the_surface_pressure_of_the_same_instant(tmp_path):
    out = tmp_path / "outdata"
    for name in SIX_HOURLY:
        units = MODEL_LEVELS_DAILY_OR_6H[name]
        put(out, name, units, [1.0, 2.0, 3.0], **model_levels(name, 3))
    snapshots = {"hours": 6, "month": None, "operation": "instant"}
    put(out, "sp@oifs_6h_pt", "Pa", lambda t: 90000.0 + t, **snapshots)
    # the hourly means are there too, with other numbers: they must not be taken
    hourly = {"hours": 1, "month": None, "operation": "average"}
    put(out, "sp@oifs_1h", "Pa", lambda t: 50000.0 + t, **hourly)
    names = [f"atmos.{name}.tpt-al-hxy-u.6hr.glb" for name in SIX_HOURLY.values()]
    given = {"directory": "outdata", "years": [1850, 1850], "months": [1, 1]}
    given["grids"] = {"oifs_levels": str(write_vtable(tmp_path / "vtable_L3", A, B))}
    outcomes = run(RunFile.load(runfile(tmp_path, input=given, select=names)))
    assert {o.branded: o.error for o in outcomes} == dict.fromkeys(names)
    for o in outcomes:
        with xr.open_dataset(o.path) as ds:
            assert "time_bnds" not in ds.variables
            np.testing.assert_array_equal(ds[o.branded.split(".")[1]][0, :, 0], [3.0, 2.0, 1.0])
            assert str(ds["time"].values[0])[:16] == "1850-01-01T06:00"
            np.testing.assert_array_equal(ds["ps"][:, 0], 90000.0 + np.arange(ds.sizes["time"]))


def test_daily_levels_have_the_surface_pressure_of_their_day(tmp_path):
    table = write_inputs(tmp_path, ["cl"])
    put(tmp_path / "outdata", "pfull", "Pa", [1e4, 5e4, 9e4], **model_levels("pfull", 3))
    names = [f"atmos.{name}.tavg-al-hxy-u.day.glb" for name in ("cl", "pfull")]
    given = {"directory": "outdata", "years": [1850, 1850], "grids": {"oifs_levels": str(table)}}
    outcomes = run(RunFile.load(runfile(tmp_path, input=given, select=names)))
    assert {o.branded: o.error for o in outcomes} == dict.fromkeys(names)
    want = {"cl": [3.0, 2.0, 1.0], "pfull": [9e4, 5e4, 1e4]}
    for o in outcomes:
        name = o.branded.split(".")[1]
        with xr.open_dataset(o.path) as ds:
            assert ds.sizes["time"] == 365
            np.testing.assert_allclose(ds[name][1, :, 0], want[name])
            assert ds["ps"][1, 0] == pytest.approx(90000 + 24 + 23 / 2)


def test_the_record_has_the_surface_pressure_among_the_inputs(written):
    path = written["ta"].path
    [root] = [p for p in path.parents if p.name == "cmorized"]
    record = find_record(str(path), root / "records").record
    assert record["level_terms"] == {"ps": "time_mean(`sp@oifs_1h`)"}
    assert sorted(record["inputs"]) == ["sp@oifs_1h", "ta_ml"]
    assert record["inputs"]["sp@oifs_1h"]["units"] == "Pa"
    [files] = record["inputs"]["sp@oifs_1h"]["files"]
    assert files in str(record["input_files"])


def test_the_surface_pressure_is_cut_to_the_region_too(tmp_path):
    table = write_inputs(tmp_path, ["cli"])
    path = run_file(tmp_path, ["cli"], table).path
    band = "atmos.cli.tavg-al-hxy-u.mon.30S-90S"
    recipes = path.with_name("recipes.yaml")
    recipes.write_text(f"{recipes.read_text()}\n{band}: cli\n")
    path.write_text(path.read_text().replace(OUTPUTS["cli"], band))
    [outcome] = run(RunFile.load(path))
    assert outcome.error is None
    with xr.open_dataset(outcome.path) as ds:
        assert float(ds["latitude"].max()) < -30
        assert ds["ps"].sizes["i"] == ds["cli"].sizes["i"] == ds.sizes["i"] < 32


def test_diagnose_names_the_stream_of_the_surface_pressure(tmp_path):
    table = write_inputs(tmp_path, ["ta_ml"])
    found = diagnose(run_file(tmp_path, ["ta_ml"], table))
    assert found.ok
    assert "level term ps, time_mean(`sp@oifs_1h`): sp@oifs_1h: stream oifs_1h" in str(found)


def test_without_the_surface_pressure_nothing_is_written(tmp_path):
    table = write_inputs(tmp_path, ["ta_ml"])
    next((tmp_path / "outdata").rglob("atmos_1h_sfc_sp_*")).unlink()
    [outcome] = run(run_file(tmp_path, ["ta_ml"], table))
    assert "atmos_1h_sfc_sp_1850-1850.nc" in str(outcome.error)


def test_the_run_file_must_say_where_the_table_is(tmp_path):
    write_inputs(tmp_path, ["ta_ml"])
    [outcome] = run(run_file(tmp_path, ["ta_ml"], None))
    assert "add input.grids: {oifs_levels: <OpenIFS's vtable_L91>}" in str(outcome.error)


def geometry(path):
    return OPENIFS_LEVELS.geometry(replace(MODEL.grids["oifs_levels"], path=str(path)), None)


def test_the_levels_come_from_the_table(tmp_path):
    coords = geometry(write_vtable(tmp_path / "vtable", A, B)).coords
    np.testing.assert_allclose(coords["level"], [0.06, 0.365, 0.805])
    np.testing.assert_allclose(coords["level_term_bounds_ap"][0], [0.0, 2000.0])


@pytest.mark.parametrize(
    ("text", "said"),
    [
        ("&NAMVV1\n DVALH(0:)=0., 1.,\n/", "no DVBH(0:)"),
        ("&NAMVV1\n DVALH(0:)=0., 0.,\n DVBH(0:)=1., 0.,\n/", "expected the top first"),
        ("&NAMVV1\n DVALH(0:)=0., 0., 0.,\n DVBH(0:)=0., 1.,\n/", "3 coefficients A and 2 B"),
        ("&NAMVV1\n DVALH(0:)=0., x,\n DVBH(0:)=0., 1.,\n/", "could not convert"),
    ],
)
def test_a_table_that_makes_no_sense_is_refused(tmp_path, text, said):
    path = tmp_path / "vtable"
    path.write_text(text)
    with pytest.raises(MipwrightError, match="can't read") as err:
        geometry(path)
    assert said in str(err.value)


def test_a_table_of_another_resolution_is_refused(tmp_path):
    grid = geometry(write_vtable(tmp_path / "vtable", A, B))
    put(tmp_path, "ta_ml", "K", [1.0, 2.0], **model_levels("ta_ml", 2))
    files = sorted(tmp_path.rglob("*.nc"))
    with pytest.raises(MipwrightError, match="levels are 2, numbered 1 to 2; the grid has 3"):
        READER.read(files, [variable("ta_ml")], grid)


def test_the_canonical_data_has_the_terms(tmp_path):
    grid = geometry(write_vtable(tmp_path / "vtable", A, B))
    put(tmp_path, "ta_ml", "K", [1.0, 2.0, 3.0], **model_levels("ta_ml", 3))
    data = READER.read(sorted(tmp_path.rglob("*.nc")), [variable("ta_ml")], grid)
    assert canonical.problems(data) == []
    assert canonical.level_terms(data) == ["ap", "b"]
    assert data["level"].attrs["positive"] == "down"


def test_the_official_checker_finds_nothing(written):
    # the small grid has fewer cells than its label says
    for name, outcome in written.items():
        assert {k for k in findings(outcome.path, name) if "cell count" not in k} == set()


# The edges between the levels (ADR 0082). OpenIFS writes nothing there: their pressure is made from
# the table and the surface pressure.

PHALF = {f: f"atmos.phalf.tavg-alh-hxy-u.{f}.glb" for f in ("mon", "day")}


@pytest.fixture(scope="module")
def at_edges(tmp_path_factory):
    base = tmp_path_factory.mktemp("edges")
    table = write_inputs(base, [])
    given = {"directory": "outdata", "years": [1850, 1850]}
    given["grids"] = {"oifs_edges": str(table)}
    outcomes = run(RunFile.load(runfile(base, input=given, select=[*PHALF.values()])))
    assert {o.branded: o.error for o in outcomes} == dict.fromkeys(PHALF.values())
    return {o.branded.split(".")[3]: o.path for o in outcomes}


@pytest.mark.parametrize("frequency", ["mon", "day"])
def test_the_pressure_at_the_edges_of_the_levels(at_edges, frequency):
    with xr.open_dataset(at_edges[frequency]) as ds:
        assert ds["phalf"].dims == ("time", "lev", "i") and ds.sizes["lev"] == len(A)
        a, b = np.array(A[::-1]), np.array(B[::-1])  # from the surface upwards
        np.testing.assert_allclose(ds["ap"], a)
        np.testing.assert_allclose(ds["b"], b)
        np.testing.assert_allclose(ds["lev"], a / 1e5 + b)
        assert "lev_bnds" not in ds.variables
        steps = {"mon": 31 * 24, "day": 24}[frequency]
        ps = 90000 + (steps - 1) / 2
        np.testing.assert_allclose(ds["ps"][0], ps)
        np.testing.assert_allclose(ds["phalf"][0, :, 0], a + b * ps, rtol=1e-6)
        np.testing.assert_array_equal(ds["phalf"].isel(lev=0), ds["ps"])


@pytest.mark.parametrize("frequency", ["mon", "day"])
def test_the_official_checker_finds_nothing_at_the_edges(at_edges, frequency):
    found = findings(at_edges[frequency], "phalf")
    assert {k for k in found if "cell count" not in k} == set()


def test_the_edges_need_the_table_too(tmp_path):
    grid = replace(MODEL.grids["oifs_edges"], path=str(tmp_path / "none"))
    with pytest.raises(MipwrightError, match="can't read"):
        OPENIFS_EDGES.geometry(grid, None)
    with pytest.raises(MipwrightError, match=r"add input\.grids: \{oifs_edges: "):
        OPENIFS_EDGES.geometry(MODEL.grids["oifs_edges"], None)


def test_ozone_near_the_surface_is_that_of_the_lowest_level(tmp_path):
    hours = np.arange(8760.0)
    ds = native("o3", "kg*kg-1", hours=1, month=None, levels=("model_levels_lowest", [91.0]))
    ds["o3"][:] = (1e-8 * (1 + hours % 24))[:, None, None]
    ds["o3"].attrs["online_operation"] = "average"
    path = tmp_path / "outdata" / variable("o3_lowest", "1hr").files.format(year=1850)
    path.parent.mkdir(parents=True, exist_ok=True)
    ds.to_netcdf(path, engine="netcdf4")
    select = ["aerosol.o3.tavg-h2m-hxy-u.1hr.glb", "aerosol.o3.tmax-h2m-hxy-u.day.glb"]
    given = {"directory": "outdata", "years": [1850, 1850]}
    done = {o.branded: o for o in run(RunFile.load(runfile(tmp_path, select=select, input=given)))}
    for branded, want in zip(select, (hours % 24 + 1, np.full(365, 24.0)), strict=True):
        assert done[branded].error is None
        with xr.open_dataset(done[branded].path) as out:
            np.testing.assert_allclose(out["o3"][:, 5], want * 1e-8 * MOLES["o3"], rtol=1e-5)
            assert out["height"].item() == 2
            assert "lowest model level" in out["o3"].attrs["comment"]


def test_more_than_one_lowest_level_is_refused():
    ds = native("o3", "kg*kg-1", days=1, levels=("model_levels_lowest", [90.0, 91.0]))
    with pytest.raises(MipwrightError, match="2 layers on model_levels_lowest, expected one"):
        to_canonical(ds, variable("o3_lowest", "1hr"))
