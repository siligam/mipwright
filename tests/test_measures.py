"""The areas and volumes that the files name and that nobody has written (ADR 0064)."""

from dataclasses import replace
from pathlib import Path

from test_output_grids import AREA, MODEL, ON_FACES, RECIPES, found, run_file

from mipwright import cli
from mipwright.errors import MipwrightError
from mipwright.measures import missing_measures
from mipwright.mips.cmip7 import vocab
from mipwright.run import Outcome, run

__all__ = ["found"]  # the fixture
TOS, SALT = "ocean.tos.tavg-u-hxy-sea.mon.glb", "ocean.so.tavg-ol-hxy-sea.mon.glb"
WITH_TOS = {**RECIPES, TOS: "x"}
NOTE = "output names areacello on grid g236 for the area of the cells, and there is no such file"


def test_an_area_that_is_not_there_is_named_with_its_recipe(tmp_path, found):
    notes = missing_measures(run_file(tmp_path, WITH_TOS), [Outcome(TOS)], found)
    assert notes == [f"1 {NOTE} yet (written by {AREA})"]


def test_an_area_no_recipe_writes(tmp_path, found):
    recipes = {ON_FACES: "face_area", TOS: "x"}  # the area of another grid doesn't count
    runs = run_file(tmp_path, recipes)
    run(replace(runs, select=(ON_FACES,)), found)
    assert missing_measures(runs, [Outcome(TOS)], found) == [f"1 {NOTE} yet (no recipe writes it)"]


def test_an_area_in_any_version_counts_as_long_as_its_file_is_there(tmp_path, found):
    [area] = run(replace(run_file(tmp_path, WITH_TOS), select=(AREA,)), found)
    later = run_file(tmp_path, WITH_TOS, version="v20261229")
    assert missing_measures(later, [area, Outcome(TOS)], found) == []
    assert isinstance(area.path, Path)
    area.path.unlink()
    assert len(missing_measures(later, [Outcome(TOS)], found)) == 1


def test_an_output_that_failed_names_nothing(tmp_path, found):
    failed = Outcome(TOS, error=MipwrightError("model", "no files"))
    assert missing_measures(run_file(tmp_path, WITH_TOS), [failed], found) == []


def test_a_recipe_that_does_not_work_writes_no_area(tmp_path, found):
    runs = run_file(tmp_path, {AREA: "no_such_thing", TOS: "x"})
    [note] = missing_measures(runs, [Outcome(TOS)], found)
    assert note.endswith("(no recipe writes it)")


def test_a_recipe_on_a_grid_without_a_known_label_writes_no_area(tmp_path, found):
    grids = {**MODEL.grids, "faces": replace(MODEL.grids["faces"], label="g99999")}
    found = replace(found, models={"m": replace(MODEL, grids=grids)})
    [note] = missing_measures(run_file(tmp_path, WITH_TOS), [Outcome(TOS)], found)
    assert note == f"1 {NOTE} yet (written by {AREA})"


def test_the_run_command_says_it(tmp_path, found, monkeypatch, capsys):
    monkeypatch.setattr("mipwright.stages.Plugins.installed", lambda: found)
    monkeypatch.setattr(cli, "run_outputs", lambda *_, **__: [Outcome(TOS)])
    runs = run_file(tmp_path, WITH_TOS)
    assert cli.app(["run", str(runs.path)]) == 0
    assert f"\nnote: 1 {NOTE} yet" in capsys.readouterr().out


def test_no_output_has_a_placeholder_as_its_measures():
    terms = vocab.terms("branded_variable")
    left = [k for k, t in terms.items() if "--MODEL" in (getattr(t, "cell_measures", None) or ())]
    assert left
    assert {vocab.cell_measures(k) for k in left} == {None}
    assert not [k for k in terms if "--" in (vocab.cell_measures(k) or "")]


def test_the_volume_too(tmp_path, found):
    nodes = replace(MODEL.grids["nodes"], levels={"olevel": "depth_coord"})
    found = replace(found, models={"m": replace(MODEL, grids={**MODEL.grids, "nodes": nodes})})
    notes = missing_measures(run_file(tmp_path, {SALT: "x"}), [Outcome(SALT)], found)
    assert [n.partition(", and")[0] for n in notes] == [
        "1 output names areacello on grid g236 for the area of the cells",
        "1 output names volcello on grid g236 for the volume of the cells",
    ]
