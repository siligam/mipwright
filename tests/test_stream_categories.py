"""A stream says what the categories in its files mean (ADR 0055): a run and the conformance kit
check that the reader gave them."""

from dataclasses import replace
from typing import Any

import pytest
from helpers import canonical_data, with_categories
from test_stream_reader import TAS, description

from mipwright.conformance import check_reader, failures
from mipwright.errors import MipwrightError
from mipwright.model import ModelDescription
from mipwright.stages import Plugins, needs, read_inputs

NAMES = {"crp": "crops", "pst": "pastures"}
MODEL = ModelDescription.from_mapping(description(categories=NAMES))


class Tiles:
    """A reader that gives the categories it is told to, or none."""

    name = "text"

    def __init__(self, *categories: str) -> None:
        self.categories = categories

    def files(self, variable, directory, year):
        return [directory / "land.text"]

    def read(self, files, variables, geometry):
        ds = canonical_data(months=12)
        if self.categories:
            ds = with_categories(ds, self.categories)
        return ds.chunk().rename(x=variables[0].name)


def found(*categories: str) -> Plugins:
    readers: Any = {"netcdf": Tiles(), "text": Tiles(*categories)}
    return replace(Plugins.installed(), models={"toy": MODEL}, readers=readers)


WRONG = [
    ((), "none"),
    (("crops", "pst"), "crops, pst"),
    (("crops",), "crops"),
]


def test_the_order_of_the_categories_does_not_matter(tmp_path):
    (tmp_path / "land.text").touch()
    plugins = found("pastures", "crops")
    need = needs({TAS: "land"}, MODEL, plugins, TAS)
    data = read_inputs(MODEL, plugins, need, {"land": [tmp_path / "land.text"]})
    assert data["category"].values.tolist() == ["pastures", "crops"]
    results = check_reader(MODEL, tmp_path, [1850], ["land"], plugins)
    assert failures(results) == []


@pytest.mark.parametrize(("given", "said"), WRONG)
def test_other_categories_than_the_description_s_are_refused(tmp_path, given, said):
    (tmp_path / "land.text").touch()
    plugins = found(*given)
    need = needs({TAS: "land"}, MODEL, plugins, TAS)
    line = f"land: the description has the categories crops, pastures, the data {said}"
    with pytest.raises(MipwrightError) as err:
        read_inputs(MODEL, plugins, need, {"land": [tmp_path / "land.text"]})
    assert err.value.layer == "model" and err.value.problems == (line,)
    results = check_reader(MODEL, tmp_path, [1850], ["land"], plugins)
    assert failures(results) == [f"model_facts: land 1850: {line}"]
