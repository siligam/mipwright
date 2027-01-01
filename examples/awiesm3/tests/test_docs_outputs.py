"""The data of the page "Explore an output", from ``scripts/docs_outputs.py``."""

import importlib.util
import json
import re
from pathlib import Path

import pytest
from awiesm3 import recipes

from mipwright.stages import Plugins, model_description, needs

ROOT = Path(__file__).parents[3]
RAIN = "atmos.prra.tavg-u-hxy-lnd.day.glb"


@pytest.fixture(scope="module")
def script():
    spec = importlib.util.spec_from_file_location("docs_outputs", ROOT / "scripts/docs_outputs.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def data(script):
    return json.loads(json.dumps(script.everything()))


def test_every_output_is_there_with_all_that_is_read_for_it(data):
    written = recipes()
    assert list(data["outputs"]) == list(written)
    found = Plugins.installed()
    model = model_description(found.models["awiesm3-lr"], "awiesm3-lr")
    for name, output in data["outputs"].items():
        parts = needs(written, model, found, name).parts
        shown = [output, *output["first"].values()]
        read = {(v.name.split("@")[0], v.stream) for part in parts for v in part.variables}
        assert {(v, stream) for part in shown for v, stream, _ in part["inputs"]} == read, name
        fields = {field for part in parts for field in part.fields}
        assert {field for part in shown for field in part["fields"]} == fields, name


def test_what_the_page_looks_up_is_there(data):
    for name, output in data["outputs"].items():
        assert output["title"] and output["units"], name
        assert {kind for _, kind in output["axes"]} <= data["kinds"].keys(), name
        for part in (output, *output["first"].values()):
            assert part["grid"] in data["grids"], name
            assert set(part["operations"]) <= data["operations"].keys(), name
            assert {stream for _, stream, _ in part["inputs"]} <= data["streams"].keys(), name


def test_a_mask_of_an_average_comes_with_its_limit(data):
    land = data["outputs"][RAIN]["first"]["land"]
    assert (land["as"], land["recipe"]) == ("mask", "`slt`")
    assert (land["above"], land["below"]) == (0.0, None)


def test_an_input_comes_after_what_it_is_made_from(data):
    first = data["outputs"]["ocean.msftm.tavg-rho-hyb-sea.mon.glb"]["first"]
    assert list(first)[-1] == "strait_flow" and "column_u" in first


def test_the_examples_on_the_page_are_outputs(data):
    page = (ROOT / "docs" / "explore.md").read_text("utf-8")
    examples = re.findall(r'data-output="(.+?)"', page)
    assert len(examples) > 3
    assert [name for name in examples if name not in data["outputs"]] == []


def test_a_kind_without_a_first_sentence_is_refused(script):
    with pytest.raises(ValueError, match="doesn't begin with its kind"):
        script.summary(object())
