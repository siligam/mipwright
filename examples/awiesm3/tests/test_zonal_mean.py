"""A zonal mean from files to a checked CMIP7 file (ADR 0093). AWI-ESM3 has no recipe for one: it
writes 19 pressure levels, and CMIP7 wants 39. The made-up file here has them all."""

import numpy as np
import pytest
import xarray as xr
import yaml
from test_official_checker import G271, findings
from test_run import runfile
from xios_files import write

from mipwright.diagnose import diagnose
from mipwright.mips.cmip7 import tables
from mipwright.run import run
from mipwright.runfile import RunFile

FULL_SIZE = True  # the official checker counts the cells (conftest.py)
TA = "atmos.ta.tavg-p39-hy-air.mon.glb"


@pytest.fixture(scope="module")
def loaded(tmp_path_factory) -> RunFile:
    base = tmp_path_factory.mktemp("zonal")
    levels = [float(p) for p in tables.axis_entry("plev39")["requested"]]
    write(base / "outdata", "t", "K", value=250.0, grid=G271, levels=levels)
    given = {"directory": "outdata", "years": [1850, 1850]}
    path = runfile(base, select=[TA], input=given)
    (base / "recipes.yaml").write_text(yaml.safe_dump({TA: "zonal_mean(t)"}))
    return RunFile.load(path)


def test_a_zonal_mean_is_written(loaded):
    [planned] = diagnose(loaded).outputs
    [written] = run(loaded)
    assert written.error is None and written.path is not None
    assert not written.warnings
    assert planned.would_write == (written.path,)
    with xr.open_dataset(written.path) as ds:
        assert ds["ta"].dims == ("time", "plev", "lat")
        assert ds["ta"].shape == (12, 39, G271[0])
        assert "lon" not in ds.variables
        assert "longitude: time: mean" in ds["ta"].attrs["cell_methods"]
        np.testing.assert_allclose(ds["ta"].values, 250.0)
        np.testing.assert_allclose(ds["lat_bnds"].values[[0, -1], [0, 1]], [-90, 90])
        assert ds.attrs["grid_label"] == "g271"  # of the grid it is made from
    [[about, [said]]] = findings(written.path, "ta").items()
    assert "cell count" in about  # it recommends a label for the rows, and there is none yet
    assert "Reusing the parent grid_label is permitted" in said
