"""A stream can name its own reader (ADR 0053): a run, step-by-step work, the run record and the
conformance kit all use it."""

from dataclasses import replace
from types import SimpleNamespace
from typing import Any, cast

import pytest
from helpers import canonical_data

from mipwright.conformance import check_model, check_reader, failures
from mipwright.errors import MipwrightError
from mipwright.interactive import Workbench
from mipwright.model import ModelDescription
from mipwright.provenance import code_used
from mipwright.stages import Plugins, find_files, needs

TAS = "atmos.tas.tavg-h2m-hxy-u.mon.glb"


class Named:
    """A reader that notes what it is asked for. It finds its files under its own name."""

    def __init__(self, name: str) -> None:
        self.name = name
        self.asked: list[str] = []

    def files(self, variable, directory, year):
        return [directory / f"{variable.name}.{self.name}"]

    def read(self, files, variables, geometry):
        self.asked += [v.name for v in variables]
        x = canonical_data(months=12).chunk()
        return x.rename(x=variables[0].name).assign(
            {v.name: x["x"] for v in variables[1:]},
        )


def description(**stream: Any) -> dict[str, Any]:
    """``air`` is read by the model's reader, ``land`` by the one of its stream."""
    grid = {"provider": "in_file", "layout": "regular", "label": "gn"}
    shared = {"grid": "g", "files": "{variable}", "frequency": "mon"}
    return {
        "name": "toy",
        "calendar": "standard",
        "reader": "netcdf",
        "grids": {"g": {**grid, "nominal_resolution": "100 km"}},
        "streams": {"a": shared, "l": {**shared, "reader": "text", **stream}},
        "variables": {"air": {"streams": ["a"]}, "land": {"streams": ["l"]}},
    }


MODEL = ModelDescription.from_mapping(description())


@pytest.fixture
def found() -> Plugins:
    readers = {"netcdf": Named("netcdf"), "text": Named("text")}
    return replace(Plugins.installed(), models={"toy": MODEL}, readers=readers)


def asked(found: Plugins) -> dict[str, list[str]]:
    return {name: cast(Any, reader).asked for name, reader in found.readers.items()}


def test_a_variable_has_the_reader_of_its_stream_or_the_model_s():
    assert {n: v.reader for n, v in MODEL.readable().items()} == {"air": "netcdf", "land": "text"}
    assert MODEL.readers == ("netcdf", "text")


@pytest.mark.parametrize(("name", "reader"), [("air", "netcdf"), ("land", "text")])
def test_the_files_are_found_by_that_reader(found, tmp_path, name, reader):
    (tmp_path / f"{name}.{reader}").touch()
    runfile = cast(Any, SimpleNamespace(years=(1850, 1850), input_directory=tmp_path))
    files = find_files(runfile, found, needs({TAS: name}, MODEL, found, TAS))
    assert files == {name: [tmp_path / f"{name}.{reader}"]}


def test_a_workbench_reads_with_it_too(found, tmp_path, monkeypatch):
    monkeypatch.setattr(Plugins, "installed", lambda: found)
    bench = Workbench("toy", {TAS: "land"})
    (tmp_path / "land.out").touch()
    data = bench.read(TAS, [tmp_path / "land.out"])
    assert asked(found) == {"netcdf": [], "text": ["land"]}
    assert bench.make(TAS, data).mip.view(TAS)["tas"].attrs["units"] == "K"


def test_inputs_of_two_readers_in_one_output_are_refused_before_any_file(found, monkeypatch):
    with pytest.raises(MipwrightError, match="its inputs need 2 readers") as err:
        needs({TAS: "air + land"}, MODEL, found, TAS)
    assert err.value.layer == "model"
    assert err.value.problems == (
        "air: stream a, reader netcdf",
        "land: stream l, reader text",
    )
    monkeypatch.setattr(Plugins, "installed", lambda: found)
    with pytest.raises(MipwrightError, match="its inputs need 2 readers"):
        Workbench("toy", {TAS: "air + land"}).read(TAS, ["any.nc"])


def test_a_reader_that_is_not_there_stops_only_the_outputs_that_need_it(found):
    without = replace(found, readers={"netcdf": found.readers["netcdf"]})
    assert needs({TAS: "air"}, MODEL, without, TAS).readers == ("netcdf",)
    with pytest.raises(MipwrightError, match="no reader 'text' for model 'toy'"):
        needs({TAS: "land"}, MODEL, without, TAS)


def test_the_record_names_the_reader_that_was_used(found, monkeypatch):
    used = {}
    monkeypatch.setattr("mipwright.provenance.packages_used", lambda u: used.update(u) or {})
    code_used("toy", found, needs({TAS: "land"}, MODEL, found, TAS))
    assert used["mipwright.readers"] == ("text",)


def test_the_conformance_kit_uses_and_checks_every_reader(found, tmp_path):
    for name in ("air.netcdf", "land.text"):
        (tmp_path / name).touch()
    assert failures(check_reader(MODEL, tmp_path, [1850], found=found)) == []
    assert asked(found) == {"netcdf": ["air"], "text": ["land"]}
    without = replace(found, readers={"netcdf": found.readers["netcdf"]})
    lines = failures(check_model(MODEL, {TAS: "air"}, found=without))
    assert lines == ["reader_registered: no reader 'text' registered (registered: netcdf)"]


def test_a_reader_is_named_as_text_and_on_the_stream():
    with pytest.raises(MipwrightError) as err:
        ModelDescription.from_mapping(description(reader=None))
    assert "streams.l.reader: expected text, got nothing" in str(err.value)
    data = description()
    data["variables"]["air"]["reader"] = "text"
    with pytest.raises(MipwrightError) as err:
        ModelDescription.from_mapping(data)
    assert "variables.air.reader: a stream fact" in str(err.value)
