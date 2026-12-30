"""How much iron limits the growth of diatoms in the upper 100 m: from FESOM's files to the output.

Six nodes on CORE3's levels. The limitation is 0.2 down to 50 m, 0.8 from there to 100 m, 1 below.
There is as much carbon above 50 m as below, unless a node says otherwise."""

import json

import numpy as np
import xarray as xr
from test_run import runfile
from xios_files import CORE3, mesh_diag, write_fesom

from mipwright.diagnose import diagnose
from mipwright.run import run
from mipwright.runfile import RunFile

OUTPUT = "ocnBgchem.limfediat.tavg-u-hxy-sea.mon.glb"
EDGES = np.abs(CORE3)
UPPER, LOWER = EDGES[:-1], EDGES[1:]


def described(tmp_path) -> RunFile:
    mesh = mesh_diag(tmp_path / "core3", interfaces=CORE3)
    shape = (12, 6, 47)
    limit = np.broadcast_to(np.where(LOWER <= 50, 0.2, np.where(LOWER <= 100, 0.8, 1.0)), shape)
    limit, carbon, thick = (
        limit.copy(),
        np.ones(shape),
        np.broadcast_to(LOWER - UPPER, shape).copy(),
    )
    carbon[:, 1, LOWER <= 50] = 3.0
    carbon[:, 2, LOWER <= 50] = -1e-4
    carbon[:, 3] = -1e-4
    for x in (limit, carbon, thick):
        x[:, 4, LOWER > 50] = np.nan  # the floor is at 50 m
        x[:, 5] = np.nan  # under an ice shelf
    out = tmp_path / "outdata"
    write_fesom(out, "limFed", "1", interfaces=CORE3, value=limit)
    write_fesom(out, "DiaC", "[mmol/m3]", interfaces=CORE3, value=carbon)
    write_fesom(out, "hnode", "m", interfaces=CORE3, value=thick)
    given = {"directory": "outdata", "years": [1850, 1850], "grids": {"core3": str(mesh)}}
    return RunFile.load(runfile(tmp_path, input=given, select=[OUTPUT]))


def test_the_iron_limitation_of_diatoms(tmp_path):
    [outcome] = run(described(tmp_path))
    assert outcome.error is None and outcome.path is not None, outcome.error
    with xr.open_dataset(outcome.path) as ds:
        got = ds["limfediat"]
        assert got.dims == ("time", "i") and got.attrs["units"] == "1"
        want = [0.5, 0.35, 0.8, np.nan, 0.2, np.nan]
        np.testing.assert_allclose(got.values, np.tile(want, (12, 1)), rtol=1e-6)
        assert "Note: The mean over the upper 100 m, weighted by the carbon" in got.attrs["comment"]
    record = tmp_path / "cmorized" / "records" / outcome.path.parent.name
    said = json.loads((record / f"{outcome.path.stem}.json").read_text())
    [warning] = said["averaging_order"]
    assert "each value of DiaC, hnode, limFed is a time mean over 28 to 31 days" in warning


def test_diagnose_warns_about_the_monthly_means(tmp_path):
    assert "weighted_depth_mean is not linear" in str(diagnose(described(tmp_path)))
