"""At the sea floor, over a depth, and the mixing between layers: from FESOM's files to the outputs.

Six nodes on CORE3's levels. Node 1 begins at 10 m (an ice shelf), node 2 ends at 50 m, node 3 at
the first edge. Each layer's temperature and salinity are its number, plus a month's."""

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
