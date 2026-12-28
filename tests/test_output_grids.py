"""One output on several grids: the grid's name behind an ``@`` in the output's (ADR 0063)."""

import json
from dataclasses import replace

import numpy as np
import pytest
import xarray as xr
import yaml

from mipwright import mip
from mipwright.compare import compare
from mipwright.diagnose import diagnose
from mipwright.errors import MipwrightError
from mipwright.explain import explain
from mipwright.model import Geometry, ModelDescription
from mipwright.run import run
from mipwright.runfile import RunFile
from mipwright.stages import Plugins, needs
from mipwright.status import status

AREA = "ocean.areacello.ti-u-hxy-u.fx.glb"
ON_NODES, ON_FACES = f"{AREA}@nodes", f"{AREA}@faces"
RECIPES = {AREA: "node_area", ON_FACES: "face_area"}


class Mesh:
    """Four cells along the equator and the field each grid names, of another area on each."""

    name = "mesh"

    def geometry(self, grid, sample):
        lon = np.arange(4) * 90.0
        cell = ("cell", "vertex")
        coords = xr.Dataset(
            coords={
                "lat": ("cell", np.zeros(4)),
                "lon": ("cell", lon),
                "lat_vertices": (cell, np.tile([-5.0, -5.0, 5.0], (4, 1))),
                "lon_vertices": (cell, lon[:, None] + [-40.0, 40.0, 0.0]),
            }
        )
        [name] = grid.fields
        size = {"node_area": 2.0, "face_area": 1.0, "other_area": 3.0}[name]
        area = xr.Dataset({name: ("cell", np.full(4, size), {"units": "m2"})}, coords.coords)
        return Geometry(grid.layout, coords, area)


def grid(label, field):
    return {
        "provider": "mesh",
        "layout": "unstructured",
        "label": label,
        "nominal_resolution": "100 km",
        "fields": [field],
    }


MODEL = ModelDescription.from_mapping(
    {
        "name": "m",
        "calendar": "standard",
        "reader": "none",
        "grids": {
            "nodes": grid("g236", "node_area"),
            "faces": grid("g238", "face_area"),
            "others": grid("g236", "other_area"),  # another grid of the model with the same label
        },
        "streams": {"mon": {"grid": "nodes", "files": "{variable}", "frequency": "mon"}},
        "variables": {"x": {"streams": ["mon"]}},
    }
)


class NoReader:
    name = "none"

    def read(self, files, variables, geometry):  # pragma: no cover - never called
        raise AssertionError


@pytest.fixture
def found(monkeypatch):
    monkeypatch.setattr("mipwright.mips.cmip7.vocab.cells", lambda label: None)
    has = Plugins.installed()
    return replace(
        has, models={"m": MODEL}, readers={"none": NoReader()}, grids={**has.grids, "mesh": Mesh()}
    )


def run_file(tmp_path, recipes=RECIPES, version="v20261228", **more):
    (tmp_path / "recipes.yaml").write_text(yaml.safe_dump(recipes))
    data = {
        "model": "m",
        "recipes": "recipes.yaml",
        "identity": {
            "activity_id": "CMIP",
            "institution_id": "AWI",
            "source_id": "AWI-ESM3-5-2-cc-LR",
            "experiment_id": "historical",
            "variant_label": "r1i1p1f1",
            "license_id": "CC-BY-4.0",
            "parent": {
                "variant_label": "r1i1p1f1",
                "time_units": "days since 1850-01-01",
                "branch_time_in_parent": 0,
                "branch_time_in_child": 0,
            },
        },
        "input": {"directory": ".", "years": [1850, 1850]},
        "output": {"root": "out", "version": version},
        **more,
    }
    path = tmp_path / "run.yaml"
    path.write_text(yaml.safe_dump(data))
    return RunFile.load(path)


def test_the_grid_is_no_part_of_the_branded_name():
    assert mip.parse(ON_FACES) == mip.parse(AREA)
    assert mip.split(ON_FACES) == (AREA, "faces")


def test_one_output_on_two_grids_makes_two_files(tmp_path, found):
    runs = run_file(tmp_path)
    outcomes = run(runs, found)
    assert [(o.branded, o.error) for o in outcomes] == [(AREA, None), (ON_FACES, None)]
    for outcome, label, area in zip(outcomes, ("g236", "g238"), (2.0, 1.0), strict=True):
        assert outcome.path is not None and f"_{label}_" in outcome.path.name
        assert "@" not in str(outcome.path.relative_to(tmp_path))
        with xr.open_dataset(outcome.path) as ds:
            assert ds.attrs["grid_label"] == label
            assert not [k for k, v in ds.attrs.items() if "@" in str(v)]
            assert ds["areacello"].values.tolist() == [area] * 4
    records = [
        json.loads(p.read_text()) for p in sorted((runs.output_root / "records").glob("v*/*.json"))
    ]
    assert [(r["branded"], r["grid"], r["recipe"]) for r in records] == [
        (AREA, "nodes", "node_area"),
        (AREA, "faces", "face_area"),
    ]


def test_each_grid_has_its_own_state(tmp_path, found):
    runs = run_file(tmp_path)
    run(replace(runs, select=(ON_FACES,)), found)
    states = {o.branded: o.state for o in status(runs, found).outputs}
    assert states == {AREA: "missing", ON_FACES: "done"}
    kept = {o.branded: o.kept for o in run(runs, found, missing=True)}
    assert kept == {AREA: False, ON_FACES: True}
    assert {o.branded: o.state for o in status(runs, found).outputs} == dict.fromkeys(
        RECIPES, "done"
    )


def test_diagnose_has_a_report_for_each(tmp_path, found):
    report = diagnose(run_file(tmp_path), found)
    assert report.ok
    assert [o.branded for o in report.outputs] == [AREA, ON_FACES]
    assert len({o.would_write for o in report.outputs}) == 2


def test_the_name_must_say_the_grid_the_inputs_are_on(found):
    assert needs({ON_FACES: "face_area"}, MODEL, found, ON_FACES).grid.name == "faces"
    for wrong in (ON_NODES, f"{AREA}@", f"{AREA}@g238"):
        said = wrong.partition("@")[2]
        with pytest.raises(MipwrightError, match=f"on grid 'faces', but its name says '{said}'"):
            needs({wrong: "face_area"}, MODEL, found, wrong)


@pytest.mark.parametrize("other", [{ON_NODES: "node_area * 1"}, {f"{AREA}@others": "other_area"}])
def test_two_recipes_for_one_file_are_both_refused(found, other):
    recipes = {AREA: "node_area", **other}
    for output in recipes:
        with pytest.raises(MipwrightError, match="another recipe would write the same file") as err:
            needs(recipes, MODEL, found, output)
        assert err.value.layer == "recipe"
        [problem] = err.value.problems
        assert problem.startswith(next(o for o in recipes if o != output))


def test_a_mistake_in_one_recipe_leaves_the_other_alone(found):
    recipes = {AREA: "node_area", ON_FACES: "no_such_thing"}
    assert needs(recipes, MODEL, found, AREA).grid.name == "nodes"


def test_compare_names_the_grid_where_there_are_several(tmp_path, found):
    for version in ("v20261228", "v20261229"):
        run(run_file(tmp_path, version=version), found)
    old, new = (tmp_path / "out" / "records" / v for v in ("v20261228", "v20261229"))
    both = compare(old, new)
    assert [(o.branded, o.state) for o in both.outputs] == [(ON_FACES, "same"), (ON_NODES, "same")]
    assert len(compare(old, new, only=[AREA]).outputs) == 2
    assert [o.branded for o in compare(old, new, only=[ON_FACES]).outputs] == [ON_FACES]
    with pytest.raises(MipwrightError, match=r"in neither version: .*@others"):
        compare(old, new, only=[f"{AREA}@others"])


def test_compare_says_only_the_branded_name_of_an_output_on_one_grid(tmp_path, found):
    for version in ("v20261228", "v20261229"):
        run(run_file(tmp_path, {ON_FACES: "face_area"}, version), found)
    old, new = (tmp_path / "out" / "records" / v for v in ("v20261228", "v20261229"))
    assert [o.branded for o in compare(old, new).outputs] == [AREA]


def test_compare_with_records_that_do_not_say_the_grid(tmp_path, found):
    """Those of an older mipwright, for files that the new version doesn't have."""
    for version in ("v20261228", "v20261229"):
        run(run_file(tmp_path, {AREA: "node_area"}, version), found)
    old, new = (tmp_path / "out" / "records" / v for v in ("v20261228", "v20261229"))
    [path] = old.glob("*.json")
    record = json.loads(path.read_text())
    del record["grid"]
    path.with_stem(f"{path.stem}_185001-185012").write_text(json.dumps(record))
    path.unlink()
    assert {(o.branded, o.state) for o in compare(old, new).outputs} == {
        (AREA, "only in old"),
        (AREA, "only in new"),
    }


def test_explain_shows_the_recipes_of_every_grid(tmp_path, found, monkeypatch):
    monkeypatch.setattr(Plugins, "installed", classmethod(lambda cls: found))
    runs = run_file(tmp_path)
    for output, recipe, other in ((AREA, "node_area", ON_FACES), (ON_FACES, "face_area", AREA)):
        said = explain(output, runs)
        assert said.standard_name == "cell_area"
        assert said.model is not None
        assert said.model.recipe == recipe and list(said.model.others) == [other]
    only = explain(AREA, run_file(tmp_path, {ON_FACES: "face_area"}))
    assert "none yet" not in str(only) and "face_area (@faces)" in str(only)
