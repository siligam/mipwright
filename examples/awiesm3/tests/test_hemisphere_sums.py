"""Sums over a hemisphere that mipwright makes from FESOM's daily fields (ADR 0091), and what the
official checker says about each file. Node n of the made-up mesh has n + 1 times the area of the
first. Node 1 is under an ice shelf: no ice there, and no area at the surface."""

import awiesm3
import netCDF4
import numpy as np
import pytest
import xarray as xr
import yaml
from test_official_checker import findings
from test_run import runfile
from xios_files import CELL_AREA, mesh_diag, nodes_on_sphere, write_fesom

from mipwright.diagnose import diagnose
from mipwright.interactive import Workbench
from mipwright.run import run
from mipwright.runfile import RunFile

AREA = CELL_AREA * np.array([1, 0, 3, 4, 5, 6 / 4])  # node 5: at the edge of the ice shelf
NORTH = nodes_on_sphere(6)[0] > 0
FRACTION = np.array([0.14, 0.0, 0.15, 0.5, 0.1, 1.0])  # 15 % counts for the extent
ICE = 2 * FRACTION
SNOW = 0.1 * FRACTION
DAY = {
    "siarea.tavg-u-hm-u.day": FRACTION * AREA / 1e12,
    "siextent.tavg-u-hm-u.day": (FRACTION > 0.149) * AREA / 1e12,
    "sivol.tavg-u-hm-u.day": ICE * AREA / 1e12,  # 1e3 km3
    "sisnmass.tavg-u-hm-si.day": SNOW * 290 * AREA,
    "sisnmass.tavg-u-hm-si.mon": SNOW * 290 * AREA,
}
OUTPUTS = [f"seaIce.{name}.{region}" for name in DAY for region in ("nh", "sh")]


def files(base, months=(1, 1), **options) -> RunFile:
    fields = {"a_ice": ("1", FRACTION), "m_ice": ("m", ICE), "m_snow": ("m", SNOW)}
    for name, (units, value) in fields.items():
        write_fesom(base / "outdata", name, units, value=value, missing=[1])
    mesh = mesh_diag(base / "core3")
    with netCDF4.Dataset(mesh / "fesom.mesh.diag.nc", "a") as diag:
        diag["nod_area"][0, 5] /= 4  # the cell's own area, in mesh.nc, stays
    given = {
        "directory": "outdata",
        "years": [1850, 1850],
        "months": list(months),
        "grids": {"core3": str(mesh)},
    }
    return RunFile.load(runfile(base, input=given, **options))


@pytest.fixture(scope="module")
def loaded(tmp_path_factory) -> RunFile:
    return files(tmp_path_factory.mktemp("hemispheres"), select=OUTPUTS)


@pytest.fixture(scope="module")
def written(loaded):
    return {o.branded: o for o in run(loaded)}


def test_the_mesh_has_nodes_in_both_hemispheres():
    assert 0 < NORTH.sum() < NORTH.size


def test_every_such_recipe_is_here():
    sums = [b for b, recipe in awiesm3.recipes().items() if "region_sum" in recipe]
    assert sorted(OUTPUTS) == sorted(b for b in sums if not b.endswith(".glb"))


@pytest.mark.parametrize("branded", OUTPUTS)
def test_the_cells_of_the_hemisphere_are_added_up(written, branded):
    outcome = written[branded]
    assert outcome.error is None and outcome.path is not None
    _, name, branding, frequency, region = branded.split(".")
    cells = NORTH if region == "nh" else ~NORTH
    with xr.open_dataset(outcome.path) as ds:
        assert ds[name].dims == ("time",)
        assert ds.sizes["time"] == (31 if frequency == "day" else 1)
        want = DAY[f"{name}.{branding}.{frequency}"][cells].sum()
        np.testing.assert_allclose(ds[name].values, want, rtol=1e-6)
        label = {"nh": "g011", "sh": "g012"}[region]
        assert (ds.attrs["region"], ds.attrs["grid_label"]) == (region, label)
    assert findings(outcome.path, name) == {}


def test_only_the_extent_warns_that_it_is_made_from_daily_means(written):
    warned = {b for b, o in written.items() if o.warnings}
    assert warned == {b for b in OUTPUTS if "siextent" in b}
    [said] = written["seaIce.siextent.tavg-u-hm-u.day.nh"].warnings
    assert "at_least is not linear" in said


def test_diagnose_finds_nothing_wrong(loaded):
    assert all(s.status == "ok" for o in diagnose(loaded).outputs for s in o.stages)


def test_the_workbench_makes_the_same(loaded):
    base = loaded.path.parent
    branded = "seaIce.siarea.tavg-u-hm-u.day.nh"
    bench = Workbench("awiesm3-lr", awiesm3.recipes(), {"core3": base / "core3"})
    made = bench.make(branded, bench.read(branded, [base / "outdata/fesom/a_ice.fesom.1850.nc"]))
    np.testing.assert_allclose(made["siarea"].values, (FRACTION * AREA)[NORTH].sum(), rtol=1e-6)


OUTSIDE = "outside region_sum, the only operation that keeps to the region (nh)"


@pytest.mark.parametrize(
    ("recipe", "problems"),
    [
        (
            "global_mean(a_ice, cell_area)",
            (f"a_ice: {OUTSIDE}", f"cell_area: {OUTSIDE}"),
        ),
        (
            "region_sum(a_ice, cell_area) + siareas",
            ("siareas: the model's number for sh, the output is for nh",),
        ),
    ],
)
def test_what_is_not_of_the_hemisphere_is_refused(tmp_path, recipe, problems):
    branded = "seaIce.siarea.tavg-u-hm-u.day.nh"
    path = runfile(tmp_path, select=[branded])
    (tmp_path / "recipes.yaml").write_text(yaml.safe_dump({branded: recipe}))
    [outcome] = run(RunFile.load(path))
    assert outcome.error is not None and outcome.error.layer == "recipe"
    assert outcome.error.problems == problems
