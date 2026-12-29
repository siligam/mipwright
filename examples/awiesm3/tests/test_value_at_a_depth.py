"""What sinks through the water, and concentrations at 200 m: from FESOM's files to the outputs.

Six nodes on CORE3's levels. The values at the edges are the depth in km, and 0 at the sea floor, as
REcoM writes them. Node 0 is deep, the floor of node 1 is at 100 m, that of node 2 at 115 m, and
that of node 3 at 1040 m."""

import json

import numpy as np
import pytest
import xarray as xr
from test_run import runfile
from xios_files import CORE3, mesh_diag, write_fesom

from mipwright.diagnose import diagnose
from mipwright.run import run
from mipwright.runfile import RunFile

EDGES = np.abs(CORE3)
FLOOR = {0: 6250.0, 1: 100.0, 2: 115.0, 3: 1040.0, 4: 6250.0, 5: 6250.0}
NAN = np.nan


def sinking():
    """A year of what is at the edges: time, node, edge."""
    x = np.tile(EDGES / 1000, (12, 6, 1))
    for node, floor in FLOOR.items():
        x[:, node, floor == EDGES] = 0.0
        x[:, node, floor < EDGES] = NAN
    return x


def described(tmp_path, select, **given) -> RunFile:
    mesh = mesh_diag(tmp_path / "core3", interfaces=CORE3)
    given = {"directory": "outdata", "years": [1850, 1850], "grids": {"core3": str(mesh)}} | given
    return RunFile.load(runfile(tmp_path, input=given, select=[select]))


def written(tmp_path, select, **given):
    [outcome] = run(described(tmp_path, select, **given))
    assert outcome.error is None and outcome.path is not None, outcome.error
    record = tmp_path / "cmorized" / "records" / outcome.path.parent.name
    return outcome.path, json.loads((record / f"{outcome.path.stem}.json").read_text())


@pytest.mark.parametrize(
    ("depth", "want"),
    [
        ("d100m", [1e-4, NAN, 1e-4, 1e-4]),  # mol; an edge of the mesh, so nothing is interpolated
        ("d1000m", [1e-3, NAN, NAN, NAN]),  # between 910 and 1040 m
    ],
)
def test_the_flux_at_a_depth(tmp_path, depth, want):
    write_fesom(tmp_path / "outdata", "expC", "mmolC/m2/s", interfaces=CORE3, value=sinking())
    path, record = written(tmp_path, f"ocnBgchem.expc.tavg-{depth}-hxy-sea.mon.glb")
    with xr.open_dataset(path) as ds:
        got = ds["expc"].isel(time=0).values[:4]
        np.testing.assert_allclose(got, want, rtol=1e-6)
        assert ds["depth"].item() == float(depth[1:-1])
        assert "Note: Per area of open water at this depth." in ds["expc"].attrs["comment"]
    assert record["inputs"]["expC"]["missing_at_floor"].startswith("REcoM writes 0 there")


def test_the_flux_in_the_layers_is_missing_in_the_deepest(tmp_path):
    write_fesom(tmp_path / "outdata", "expCalc", "mmolC/m2/s", interfaces=CORE3, value=sinking())
    path, _ = written(tmp_path, "ocnBgchem.expcalc.tavg-ol-hxy-sea.mon.glb")
    with xr.open_dataset(path) as ds:
        got = ds["expcalc"].isel(time=0).transpose("i", "lev").values
        middle = ds["lev"].values
    layers = {n: int((floor >= EDGES).sum()) - 1 for n, floor in FLOOR.items()}
    for node, count in layers.items():
        there = ~np.isnan(got[node])
        assert there.tolist() == [k < count - 1 for k in range(47)], node
        np.testing.assert_allclose(got[node][there], middle[there] * 1e-6, rtol=1e-6)


def test_a_daily_concentration_at_200_m(tmp_path):
    value = np.tile([100.0, 170.0], (31, 6, 1))
    value[:, 1, 1] = NAN  # the floor is between the two
    name = "O2@fesom_day_200"
    write_fesom(tmp_path / "outdata", name, "[mmol/m3]", interfaces=CORE3, days=31, value=value)
    path, _ = written(tmp_path, "ocnBgchem.o2.tavg-op20bar-hxy-sea.day.glb", months=[1, 1])
    with xr.open_dataset(path) as ds:
        assert ds["o2"].dims == ("time", "i")
        np.testing.assert_allclose(ds["o2"].values[0, :3], [0.15, NAN, 0.15], rtol=1e-6)
        assert ds["pdepth"].item() == 20.2


def test_diagnose_says_what_is_missing_at_the_floor(tmp_path):
    write_fesom(tmp_path / "outdata", "expN", "mmolN/m2/s", interfaces=CORE3, value=sinking())
    said = str(diagnose(described(tmp_path, "ocnBgchem.epn.tavg-d100m-hxy-sea.mon.glb")))
    assert "missing at the sea floor (REcoM writes 0 there" in said
