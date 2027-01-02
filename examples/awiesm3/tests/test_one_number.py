"""FESOM's own means and sums over the globe or a hemisphere: one number each month, without cells
(ADR 0052). Values worked out by hand, and the official checker on each file."""

import awiesm3
import numpy as np
import pytest
import xarray as xr
import yaml
from test_official_checker import findings
from test_run import runfile
from xios_files import mesh_diag, write_fesom

from mipwright.diagnose import diagnose
from mipwright.run import run
from mipwright.runfile import RunFile

# output: the variable, its units in the files, a value, that value in CMIP's units, the label
NUMBERS = {
    "ocean.thetao.tavg-u-hm-sea.mon.glb": ("thetaoga", "degC", 3.5, 3.5, "g010"),
    "ocean.so.tavg-u-hm-sea.mon.glb": ("soga", "psu", 34.7, 34.7, "g010"),
    "ocean.volo.tavg-u-hm-sea.mon.glb": ("volo", "m3", 1.3e18, 1.3e18, "g010"),
    "ocean.masso.tavg-u-hm-sea.mon.glb": ("volo", "m3", 1.3e18, 1.339e21, "g010"),
    # 1e12 m2 is 1e6 km2, and 1e9 m3 is 1 km3
    "seaIce.siarea.tavg-u-hm-u.mon.nh": ("siarean", "1e12 m2", 11.0, 11.0, "g011"),
    "seaIce.siarea.tavg-u-hm-u.mon.sh": ("siareas", "1e12 m2", 9.0, 9.0, "g012"),
    "seaIce.siextent.tavg-u-hm-u.mon.nh": ("siextentn", "1e12 m2", 12.0, 12.0, "g011"),
    "seaIce.siextent.tavg-u-hm-u.mon.sh": ("siextents", "1e12 m2", 13.0, 13.0, "g012"),
    "seaIce.sivol.tavg-u-hm-u.mon.nh": ("sivoln", "1e9 m3", 20000.0, 20.0, "g011"),
    "seaIce.sivol.tavg-u-hm-u.mon.sh": ("sivols", "1e9 m3", 8000.0, 8.0, "g012"),
}


def test_every_such_recipe_is_here():
    assert sorted(NUMBERS) == sorted(
        branded
        for branded, recipe in awiesm3.recipes().items()
        if "-hm-" in branded
        and ".dec." not in branded  # ten years: test_ten_years.py
        and "global_mean" not in recipe  # not FESOM's own: test_ocean_means.py
        and "region_sum" not in recipe  # nor these: test_hemisphere_sums.py
        and "_in_air" not in recipe  # the gases of OpenIFS's radiation: test_openifs_gases.py
    )


@pytest.fixture(scope="module")
def loaded(tmp_path_factory) -> RunFile:
    base = tmp_path_factory.mktemp("numbers")
    for name, units, value, _, _ in NUMBERS.values():
        write_fesom(base / "outdata", name, units, value=value)
    given = {
        "directory": "outdata",
        "years": [1850, 1850],
        "grids": {"core3": str(mesh_diag(base / "core3"))},
    }
    return RunFile.load(runfile(base, select=sorted(NUMBERS), input=given))


@pytest.fixture(scope="module")
def written(loaded):
    return {o.branded: o for o in run(loaded)}


@pytest.mark.parametrize("branded", sorted(NUMBERS))
def test_the_models_number_is_written_for_its_region(written, branded):
    _, _, _, value, label = NUMBERS[branded]
    outcome = written[branded]
    assert outcome.error is None
    name, region = branded.split(".")[1], branded.split(".")[-1]
    with xr.open_dataset(outcome.path) as ds:
        assert ds[name].dims == ("time",) and ds.sizes["time"] == 12
        np.testing.assert_allclose(ds[name].values, value, rtol=1e-6)
        assert (ds.attrs["region"], ds.attrs["grid_label"]) == (region, label)
        assert ds.attrs["nominal_resolution"] == "100 km"  # of the grid it is made from
    assert findings(outcome.path, name) == {}


def test_diagnose_says_what_the_number_is_for(loaded):
    text = "\n".join(n for o in diagnose(loaded).outputs for s in o.stages for n in s.notes)
    assert "siarean: time=12; units 1e12 m2; the model's number for nh" in text


def test_north_for_south_is_refused_before_a_file_is_opened(tmp_path):
    south = "seaIce.siarea.tavg-u-hm-u.mon.sh"
    path = runfile(tmp_path, select=[south])
    (tmp_path / "recipes.yaml").write_text(yaml.safe_dump({south: "siarean"}))
    [outcome] = run(RunFile.load(path))
    assert outcome.error is not None and outcome.error.layer == "recipe"
    assert outcome.error.problems == ("siarean: the model's number for nh, the output is for sh",)
