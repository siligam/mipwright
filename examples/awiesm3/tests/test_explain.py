"""``mipwright explain``: what CMIP asks for, the recipe there is, and all the model has."""

import json
import re
from dataclasses import replace
from pathlib import Path

import pytest
from test_run import RSUT, runfile

from mipwright.cli import main
from mipwright.errors import MipwrightError
from mipwright.explain import explain
from mipwright.runfile import RunFile

ZOS = "ocean.zos.tavg-u-hxy-sea.mon.glb"
PHYC = "ocnBgchem.phyc.tavg-ol-hxy-sea.mon.glb"


def test_what_cmip_asks_for_needs_no_run_file():
    rsut = explain(RSUT)
    assert (rsut.units, rsut.positive, rsut.cell_methods) == ("W m-2", "up", "area: time: mean")
    assert rsut.dimensions == ("longitude", "latitude", "time")
    assert rsut.model is None
    assert "zero global area mean" in (explain(ZOS).description or "")
    assert "Your recipe" not in str(rsut)


def test_an_output_without_a_recipe_shows_the_models_side(tmp_path):
    """Nothing is read: the input folder isn't even there."""
    run = replace(RunFile.load(runfile(tmp_path)), recipes={})
    side = explain(ZOS, run).model
    assert side is not None and side.recipe is None
    streams = {s.stream: s for s in side.streams}
    assert list(streams) == sorted(streams)
    assert streams["fesom_2d_day"].variables == dict.fromkeys(
        ("MLD4", "ssh", "sss", "sst", "unod_sfc", "vnod_sfc")
    )
    assert streams["oifs_1m_accumulated"].accumulated == "1h"
    assert "cell_area" in side.fields["core3"]


def test_the_note_that_goes_into_the_file_is_shown_with_its_reason(tmp_path):
    snm = "seaIce.snm.tavg-u-hxy-si.mon.glb"
    run = RunFile.load(runfile(tmp_path))
    lines = str(explain(snm, run)).splitlines()
    at = lines.index("Note in the file, after the description")
    assert lines[at + 1].startswith("  Melting is negative here")
    assert any(line.startswith("  reason  ") for line in lines[at:])
    assert "Note in the file" not in str(explain(ZOS, run))


def test_every_output_gets_the_same_list(tmp_path):
    """No variable is picked out or moved up: that would be a suggestion."""
    run = RunFile.load(runfile(tmp_path))
    zos, rsut = explain(ZOS, run).model, explain(RSUT, run).model
    assert zos is not None and rsut is not None
    assert zos.streams == rsut.streams and zos.fields == rsut.fields
    assert rsut.recipe == run.recipes[RSUT]


def test_a_recipe_is_shown_as_written_even_if_it_is_wrong(tmp_path):
    run = replace(RunFile.load(runfile(tmp_path)), recipes={ZOS: "no_such(thing)"})
    assert "  no_such(thing)" in str(explain(ZOS, run)).splitlines()


def test_a_name_without_a_description_says_where_there_is_one():
    """The tables have no frequencies, so a wrong one is only seen here."""
    yearly = explain(PHYC.replace(".mon.", ".yr."))
    assert yearly.description is None and yearly.described_as == (PHYC,)
    assert f"the data request has one for {PHYC}" in str(yearly)


@pytest.mark.parametrize(
    ("name", "said"),
    [("run.yaml", "a branded name is"), (ZOS.replace("zos", "zoss"), "closest: .*zos_tavg-u")],
)
def test_a_name_cmip_does_not_have_is_refused(name, said):
    with pytest.raises(MipwrightError, match=said):
        explain(name)


def test_units_are_not_cut_at_the_end_of_a_line(tmp_path):
    lines = str(explain(PHYC, RunFile.load(runfile(tmp_path)))).splitlines()
    assert any("PhyC [mmol m-3]" in line for line in lines)
    listed = lines[lines.index("Your recipe") :]
    assert [line for line in listed if line.count("[") != line.count("]")] == []


def test_the_guide_shows_what_is_printed():
    page = Path(__file__).parents[3] / "docs" / "using" / "new-recipe.md"
    shown = re.search(
        rf"^\$ mipwright explain {PHYC}\n(.*?)^```", page.read_text("utf-8"), re.S | re.M
    )
    assert shown and shown[1].rstrip() == str(explain(PHYC))


def test_the_command(tmp_path, capsys):
    path = runfile(tmp_path)
    assert main(["explain", RSUT, str(path)]) == 0
    assert capsys.readouterr().out.startswith(f"{RSUT}\n")
    assert main(["explain", RSUT, str(path), "--json"]) == 0
    told = json.loads(capsys.readouterr().out)
    assert told["positive"] == "up" and told["model"]["model"] == "awiesm3-lr"
    assert main(["explain", "tas"]) == 1
    assert "a branded name is" in capsys.readouterr().err
