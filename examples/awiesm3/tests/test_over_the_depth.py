"""At the sea floor, over a depth, and the mixing between layers: from FESOM's files to the outputs.

Six nodes on CORE3's levels. Node 1 begins at 10 m (an ice shelf), node 2 ends at 50 m, node 3 at
the first edge. Each layer's temperature and salinity are its number, plus a month's."""

from itertools import pairwise

import numpy as np
import pytest
import xarray as xr
from test_run import runfile
from xios_files import CORE3, mesh_diag, write_fesom

from mipwright.run import run
from mipwright.runfile import RunFile

EDGES = np.abs(CORE3)
UPPER, LOWER = EDGES[:-1], EDGES[1:]
DAYS = np.array([31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31])
WATER = np.ones((6, 47), bool)
WATER[1, UPPER < 10] = False
WATER[2, LOWER > 50] = False
WATER[3, 1:] = False
MONTH = np.arange(12.0)
LAYERS = np.where(WATER, np.arange(47.0), np.nan)[None] + MONTH[:, None, None]
THICK = np.where(WATER, LOWER - UPPER, np.nan)


@pytest.fixture(scope="module")
def outdata(tmp_path_factory):
    base = tmp_path_factory.mktemp("depth")
    mesh_diag(base / "core3", interfaces=CORE3)
    out = base / "outdata"
    write_fesom(out, "temp", "degC", interfaces=CORE3, value=LAYERS)
    write_fesom(out, "salt@fesom_mon", "1e-3", interfaces=CORE3, value=LAYERS)
    write_fesom(out, "hnode", "m", interfaces=CORE3, value=np.tile(THICK, (12, 1, 1)))
    write_fesom(out, "calcif", "mmolC/m2/d", interfaces=CORE3, value=LAYERS)
    edges = np.tile(np.arange(48.0), (12, 6, 1)) + MONTH[:, None, None]
    write_fesom(out, "Kv", "m2 s-1", interfaces=CORE3, value=edges * 1e-5)
    return base


def values(base, tmp_path, branded):
    given = {
        "directory": str(base / "outdata"),
        "years": [1850, 1850],
        "grids": {"core3": str(base / "core3")},
    }
    [outcome] = run(RunFile.load(runfile(tmp_path, input=given, select=[branded])))
    assert outcome.error is None and outcome.path is not None, outcome.error
    assert not outcome.warnings
    with xr.open_dataset(outcome.path) as ds:
        out = ds[branded.split(".")[1]].load()
    return out.transpose("time", ..., "i").values, out.attrs["units"]


@pytest.mark.parametrize("name", ["tob", "sob"])
def test_next_to_the_sea_floor(outdata, tmp_path, name):
    got, _ = values(outdata, tmp_path, f"ocean.{name}.tavg-u-hxy-sea.mon.glb")
    deepest = np.array([46, 46, int((LOWER <= 50).sum()) - 1, 0, 46, 46])
    np.testing.assert_allclose(got, deepest + MONTH[:, None])


@pytest.mark.parametrize(
    ("output", "depth"),
    [("thetao.tavg-d300m", 300), ("thetao.tavg-d700m", 700), ("thetao.tavg-d2000m", 2000)],
)
def test_means_down_to_a_depth_inside_a_layer(outdata, tmp_path, output, depth):
    assert depth not in EDGES
    got, _ = values(outdata, tmp_path, f"ocean.{output}-hxy-sea.mon.glb")
    above = np.clip(depth - UPPER, 0, LOWER - UPPER) * WATER
    want = (np.nan_to_num(LAYERS) * above).sum(-1) / above.sum(-1)
    np.testing.assert_allclose(got, want, rtol=1e-6)


def test_the_mean_over_all_of_the_depth(outdata, tmp_path):
    got, _ = values(outdata, tmp_path, "ocean.thetaot.tavg-u-hxy-sea.mon.glb")
    want = np.nansum(LAYERS * THICK, axis=-1) / np.nansum(THICK, axis=-1)
    np.testing.assert_allclose(got, want, rtol=1e-6)


@pytest.mark.parametrize(("name", "units"), [("opottempmint", "degC kg m-2"), ("somint", "g m-2")])
def test_the_sums_over_the_depth(outdata, tmp_path, name, units):
    got, found = values(outdata, tmp_path, f"ocean.{name}.tavg-u-hxy-sea.yr.glb")
    assert found == units
    want = 1030 * np.average(np.nansum(LAYERS * THICK, axis=-1), axis=0, weights=DAYS)
    np.testing.assert_allclose(got[0], want, rtol=1e-6)  # 1E-03 kg is 1 g


def test_the_calcite_made_in_the_column(outdata, tmp_path):
    """The file says per area, but it is per volume (recom_sms.F90). Two nodes are south of 30S."""
    branded = "ocnBgchem.intpcalcite.tavg-u-hxy-sea.mon.30S-90S"
    got, found = values(outdata, tmp_path, branded)
    assert found == "mol m-2 s-1"
    want = np.nansum(LAYERS * THICK, axis=-1)[:, -2:] / 1000 / 86400
    np.testing.assert_allclose(got, want, rtol=1e-6)


@pytest.mark.parametrize("name", ["difvho", "difvso"])
def test_the_mixing_in_each_layer(outdata, tmp_path, name):
    got, _ = values(outdata, tmp_path, f"ocean.{name}.tavg-ol-hxy-sea.yr.glb")
    want = (np.arange(47) + 0.5 + np.average(MONTH, weights=DAYS)) * 1e-5
    np.testing.assert_allclose(got[0], np.tile(want[:, None], 6), rtol=1e-6)


LAYER_EDGES = (0, 300, 700, 2000, np.inf)


@pytest.mark.parametrize(
    ("name", "factor", "units"), [("phcint", 4.2e6, "J m-2"), ("scint", 1030e-3, "kg m-2")]
)
def test_heat_and_salt_in_four_layers(outdata, tmp_path, name, factor, units):
    """Counted from the top of the water: node 1 begins at 10 m, so its layers are 10 m deeper."""
    got, found = values(outdata, tmp_path, f"ocean.{name}.tavg-op4-hxy-sea.mon.glb")
    assert found == units and got.shape == (12, 4, 6)
    thick = np.nan_to_num(THICK)
    below = np.cumsum(thick, axis=-1)
    for n, (begin, end) in enumerate(pairwise(LAYER_EDGES)):
        part = np.clip(np.minimum(below, end) - np.maximum(below - thick, begin), 0, None)
        want = factor * (np.nan_to_num(LAYERS) * part).sum(-1)
        np.testing.assert_allclose(got[:, n], np.where(part.any(-1), want, np.nan), rtol=1e-6)
    assert np.isnan(got[:, 1:, 2:4]).all() and np.isfinite(got[:, 0]).all()


def test_the_layers_are_written_as_the_pressures_of_cmip7(outdata, tmp_path):
    given = {
        "directory": str(outdata / "outdata"),
        "years": [1850, 1850],
        "grids": {"core3": str(outdata / "core3")},
    }
    branded = "ocean.phcint.tavg-op4-hxy-sea.mon.glb"
    [outcome] = run(RunFile.load(runfile(tmp_path, input=given, select=[branded])))
    with xr.open_dataset(outcome.path) as ds:
        assert ds["pdepth"].values.tolist() == [15, 50, 136, 1000]
        bounds = [[0, 30.3], [30.3, 70.7], [70.7, 202.5], [202.5, 10000]]
        assert ds["pdepth_bnds"].values.tolist() == bounds
        assert ds["pdepth"].attrs["units"] == "bar" and ds["pdepth"].attrs["positive"] == "down"
        assert "4.2e6 J m-3 K-1" in ds["phcint"].attrs["comment"]


@pytest.mark.parametrize(
    ("recipe", "message"),
    [
        ("depth_integral(temp, hnode)", "needs dimension 'level' and the data has none"),
        ("temp * hnode", "use layer_integrals in the recipe"),
        ('layer_integrals(temp, hnode, edges="300 700")', "the layers begin at 0, 300, 700 m"),
        ('layer_integrals(temp, hnode, edges="300 800 2000")', "about 0, 299.9, 699.7, 2004 m"),
    ],
)
def test_other_layers_are_refused(outdata, tmp_path, recipe, message):
    branded = "ocean.phcint.tavg-op4-hxy-sea.mon.glb"
    given = {
        "directory": str(outdata / "outdata"),
        "years": [1850, 1850],
        "grids": {"core3": str(outdata / "core3")},
    }
    path = runfile(tmp_path, input=given, select=[branded])
    text = f'{branded}: scale({recipe}, factor=4.2e6, units="J m-3 degC-1")\n'
    (tmp_path / "recipes.yaml").write_text(text)
    [outcome] = run(RunFile.load(path))
    assert message in str(outcome.error)
