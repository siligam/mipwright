"""An output that is one number for the globe (``hm``), made with ``global_mean``: its label is
that of a single cell (ADR 0050), and the official checker has nothing to say about the file."""

import pytest
import xarray as xr
import yaml
from test_official_checker import findings
from test_run import runfile
from xios_files import mesh_diag, write_fesom

from mipwright.diagnose import diagnose
from mipwright.run import run
from mipwright.runfile import RunFile
from mipwright.status import status

ZOSTOGA = "ocean.zostoga.tavg-u-hm-sea.mon.glb"
RECIPE = "time_mean(global_mean(ssh, cell_area))"  # its form is right; zostoga is another quantity


@pytest.fixture
def one_number(tmp_path) -> RunFile:
    mesh = mesh_diag(tmp_path / "core3")
    write_fesom(tmp_path / "outdata", "ssh", "m", year=1850, value=0.5)
    given = {"directory": "outdata", "years": [1850, 1850], "grids": {"core3": str(mesh)}}
    path = runfile(tmp_path, select=[ZOSTOGA], input=given)
    (tmp_path / "recipes.yaml").write_text(yaml.safe_dump({ZOSTOGA: RECIPE}))
    return RunFile.load(path)


def test_a_global_mean_has_the_label_of_a_single_cell(one_number):
    [planned] = diagnose(one_number).outputs
    [written] = run(one_number)
    assert written.error is None and written.path is not None
    assert planned.would_write == (written.path,)
    assert written.path.parent.parent.name == "g010" and "_glb_g010_" in written.path.name
    with xr.open_dataset(written.path) as ds:
        assert ds["zostoga"].dims == ("time",)
        assert ds.attrs["grid_label"] == "g010"
        assert ds.attrs["nominal_resolution"] == "100 km"  # of the grid it is made from
        assert ds.attrs["grid"].startswith("FESOM2 CORE3")
    assert [o.state for o in status(one_number).outputs] == ["done"]
    assert findings(written.path, "zostoga") == {}
