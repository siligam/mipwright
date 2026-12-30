"""Inputs made by a recipe of their own, before the output's recipe uses them (ADR 0089)."""

from dataclasses import replace
from types import SimpleNamespace
from typing import Any, cast

import dask.array
import numpy as np
import pytest
import xarray as xr
from helpers import canonical_data

from mipwright import interactive
from mipwright.conformance import check_model, definition_review, factor_review
from mipwright.errors import MipwrightError
from mipwright.model import ModelDescription
from mipwright.recipe.operations import Operation
from mipwright.stages import (
    Plugins,
    check_time,
    check_units,
    compile_spec,
    derived_in,
    find_files,
    needs,
    read_inputs,
)

OUT = "ocean.tos.tavg-u-hxy-sea.mon.glb"
RECIPE = "heat - offset"


class Reader:
    """``heat`` is on the grid ``g``. ``far`` is on another one, with fewer cells: 1, 2 and 3 in the
    three months. ``more`` changes what is read of it."""

    name = "toy"

    def __init__(self, more=lambda ds: ds):
        self.more = more

    def read(self, files, variables, geometry):
        ds = canonical_data()
        x = ds["x"].chunk({"time": 1}).assign_attrs(units="K")
        ds = ds.drop_vars("x")
        if {v.name for v in variables} & {"far", "wind"}:
            months = np.arange(1.0, 4.0).reshape(3, 1, 1)
            ds = ds.assign({v.name: x.copy(data=x.data * 0 + months) for v in variables})
            return self.more(ds.isel(lat=slice(0, 2)))
        return ds.assign({v.name: x for v in variables})


def _mean(x: xr.DataArray) -> xr.DataArray:
    return x.mean(["lat", "lon"])


def _speed(x: xr.DataArray) -> xr.DataArray:
    return abs(x).mean(["lat", "lon"])


OPERATIONS = {
    "over_cells": Operation("over_cells", _mean, lambda x: x, "the mean of all cells"),
    "not_linear": Operation("not_linear", _speed, lambda x: x, "not linear", linear=False),
}


def model(derived: Any = None, **variables: Any) -> ModelDescription:
    grid = {"provider": "in_file", "layout": "regular", "label": "gn"}
    grid["nominal_resolution"] = "100 km"
    stream = {"files": "{variable}_{year}", "frequency": "mon"}
    return ModelDescription.from_mapping(
        {
            "name": "toy",
            "calendar": "standard",
            "reader": "toy",
            "grids": {"g": grid, "other": grid},
            "streams": {"s": {**stream, "grid": "g"}, "o": {**stream, "grid": "other"}},
            "variables": {
                "heat": {"streams": ["s"]},
                "warm": {"streams": ["s"]},
                "far": {"streams": ["o"]},
                "wind": {"streams": ["o"]},
                **variables,
            },
            "derived": {n: {"recipe": r} for n, r in (derived or {}).items()}
            or {"offset": {"recipe": "over_cells(far)"}},
        }
    )


def plugins(reader: Any = None) -> Plugins:
    found = Plugins.installed()
    operations = {**found.operations, **OPERATIONS}
    return replace(found, readers={"toy": reader or Reader()}, operations=operations)


def read(tmp_path, derived: Any = None, recipe=RECIPE, reader: Any = None, **variables: Any):
    described, found = model(derived, **variables), plugins(reader)
    need = needs({OUT: recipe}, described, found, OUT)
    for name in ("heat", "warm", "far", "wind"):
        (tmp_path / f"{name}_1850").touch()
    runs = cast(Any, SimpleNamespace(years=(1850, 1850), months=(1, 12), input_directory=tmp_path))
    return found, need, read_inputs(described, found, need, find_files(runs, found, need))


def test_an_input_without_cells_can_come_from_another_grid(tmp_path):
    _, need, data = read(tmp_path)
    offset = data["offset"]
    assert isinstance(offset.data, dask.array.Array)
    assert offset.dims == ("time",) and offset.values.tolist() == [1.0, 2.0, 3.0]
    assert offset.attrs["units"] == "K"
    assert data["heat"].sizes["lat"] == 3  # the grid of the recipe stays as it is
    assert need.grid.name == "g" and need.derived["offset"].grid.name == "other"
    assert "far" not in data


def test_its_files_and_facts_are_part_of_the_output(tmp_path):
    found, need, data = read(tmp_path)
    assert [v.name for p in need.parts for v in p.variables] == ["heat", "far"]
    timing = check_time(found, need, data, compile_spec(found, need))
    assert timing.methods["offset"].source == "derived"
    assert timing.methods["far"].method == "mean"
    assert set(timing.steps) == {"heat", "far"}
    how = derived_in(data)["offset"]
    assert how.recipe == "over_cells(far)" and how.inputs["far"]["units"] == "K"
    assert how.nbytes > 0


def test_one_with_cells_has_to_be_on_the_grid_of_the_recipe(tmp_path):
    _, _, data = read(tmp_path, {"offset": "scale(warm, factor=2)"})
    assert data["offset"].dims == ("time", "lat", "lon")
    assert np.allclose(data["offset"].values, 2 * data["heat"].values, equal_nan=True)
    with pytest.raises(MipwrightError, match="only an input without cells can come from another"):
        read(tmp_path, {"offset": "far"})


def test_one_can_be_made_from_another(tmp_path):
    derived = {"offset": "scale(first, factor=10)", "first": "over_cells(far)"}
    with pytest.raises(MipwrightError, match="derived inputs only"):
        read(tmp_path, derived)
    derived["offset"] = "over_cells(far) + first"
    found, need, data = read(tmp_path, derived)
    assert data["offset"].values.tolist() == [2.0, 4.0, 6.0]
    assert [p.recipe.text for p in need.with_derived[1:]] == [derived["offset"], derived["first"]]
    assert "far" in check_time(found, need, data, compile_spec(found, need)).methods


def test_none_is_made_from_itself(tmp_path):
    derived = {"offset": "over_cells(far) + first", "first": "over_cells(far) + offset"}
    with pytest.raises(MipwrightError, match="offset -> first -> offset"):
        read(tmp_path, derived)


@pytest.mark.parametrize(
    ("more", "says"),
    [
        (lambda ds: ds.isel(time=slice(0, 2)), "2 time steps, where the data has 3"),
        (lambda ds: ds.drop_vars("time_bounds"), "hasn't: means against snapshots"),
        (lambda ds: ds.assign_coords(time=ds["time"].values[::-1]), "other time steps"),
    ],
)
def test_the_time_steps_have_to_be_the_same(tmp_path, more, says):
    with pytest.raises(MipwrightError) as err:
        read(tmp_path, reader=Reader(more))
    assert says in str(err.value) and "derived input offset" in str(err.value)


def _levels(values, kind="depth"):
    attrs = {"units": "m", "positive": "down", "level_kind": kind}
    return xr.DataArray(values, dims="level", attrs=attrs)


class Layers(Reader):
    """Both inputs on two levels; ``level`` is that of ``far``."""

    def __init__(self, level):
        super().__init__()
        self.level = level

    def read(self, files, variables, geometry):
        ds = super().read(files, variables, geometry)
        level = self.level if "far" in ds else _levels([5.0, 15.0])
        [name] = {v.name for v in variables}
        return ds.assign({name: ds[name].expand_dims(level=level.size, axis=-1)}).assign_coords(
            level=level
        )


@pytest.mark.parametrize(
    ("level", "says"),
    [
        (_levels([5.0, 15.0]), ""),
        (_levels([5.0, 16.0]), "its level values are not those of the other inputs"),
        (_levels([5.0]), "1 on level, the other inputs 2"),
        (_levels([5.0, 15.0], "height"), "its levels have level_kind 'height'"),
    ],
)
def test_the_levels_have_to_be_the_same(tmp_path, level, says):
    if says:
        with pytest.raises(MipwrightError, match=says):
            read(tmp_path, reader=Layers(level))
        return
    _, _, data = read(tmp_path, reader=Layers(level))
    assert set(data["offset"].dims) == {"time", "level"}


@pytest.mark.parametrize("recipe", ["time_mean(over_cells(far))", "over_cells(time_change(far))"])
def test_it_keeps_its_time_steps(tmp_path, recipe):
    with pytest.raises(MipwrightError, match="keeps its time steps"):
        read(tmp_path, {"offset": recipe})


def test_no_change_since_the_step_before(tmp_path):
    with pytest.raises(MipwrightError, match="step before can't have a derived input"):
        read(tmp_path, recipe="time_change(heat - offset)")


def test_a_warning_about_what_it_is_made_from_is_told(tmp_path):
    found, need, data = read(tmp_path, {"offset": "not_linear(far)"})
    [said] = check_time(found, need, data, compile_spec(found, need)).warnings
    assert "not_linear" in said and "far" in said


def test_a_scale_that_is_assumed_in_it_is_told(tmp_path):
    def plain(ds):
        ds["far"].attrs["units"] = "1"
        return ds

    found, need, data = read(tmp_path, recipe="heat * offset", reader=Reader(plain))
    _, _, assumed = check_units(found, need, data, compile_spec(found, need))
    assert any("far" in a for a in assumed)


def test_inputs_of_different_time_methods_are_refused(tmp_path):
    def highest(ds):
        if "far" in ds:
            ds["far"].attrs["time_method"] = "maximum"
        return ds

    class Two(Reader):
        def read(self, files, variables, geometry):
            return highest(super().read(files, variables, geometry))

    with pytest.raises(MipwrightError, match="different time methods"):
        read(tmp_path, {"offset": "over_cells(far) + over_cells(wind)"}, reader=Two())


def test_the_review_of_factors_sees_what_it_is_made_from(tmp_path):
    class Plain(Reader):
        def read(self, files, variables, geometry):
            ds = super().read(files, variables, geometry)
            if "far" in ds:
                ds["far"].attrs["units"] = "1"
            return ds

    found = plugins(Plain())
    said = factor_review(model(), {OUT: "heat * offset"}, tmp_path, 1850, found)
    assert len(said) == 1 and "far" in said[0]


@pytest.mark.parametrize(
    ("derived", "says"),
    [
        ({"heat": {"recipe": "far"}}, "derived.heat: also a variable"),
        ({"a@b": {"recipe": "far"}}, "an @ is for the stream"),
        ({"a": {}}, "derived.a.recipe: missing"),
        ({"a": {"recipe": 1}}, "derived.a.recipe: expected text"),
        ({"a": {"recipe": "far", "unit": "K"}}, "unit"),
    ],
)
def test_what_the_description_can_say(derived, says):
    grid = {"provider": "in_file", "layout": "regular", "label": "gn", "nominal_resolution": "1 km"}
    given = {
        "name": "toy",
        "calendar": "standard",
        "reader": "toy",
        "grids": {"g": grid},
        "streams": {"s": {"grid": "g", "files": "{variable}", "frequency": "mon"}},
        "variables": {"heat": {"streams": ["s"]}, "far": {"streams": ["s"]}},
        "derived": derived,
    }
    with pytest.raises(MipwrightError) as err:
        ModelDescription.from_mapping(given)
    assert says in str(err.value)


def test_the_workbench_says_that_it_cannot(monkeypatch):
    found = plugins()
    monkeypatch.setattr(interactive.Plugins, "installed", classmethod(lambda _: found))
    monkeypatch.setattr(interactive, "model_with_grids", lambda *_: model())
    bench = interactive.Workbench("toy", {OUT: RECIPE})
    with pytest.raises(MipwrightError, match="made by a recipe of its own"):
        bench.read(OUT, ["x"])


def test_the_conformance_kit_shows_them():
    [entry] = definition_review(model(), {OUT: RECIPE}, plugins())
    assert "recipe  heat - offset" in entry and "made    offset: over_cells(far)" in entry
    unused = check_model(model(), {OUT: "heat"}, plugins())
    assert [r.messages for r in unused if r.name == "derived"] == [("offset: no recipe uses it",)]
    assert all(r.status == "pass" for r in check_model(model(), {OUT: RECIPE}, plugins()))
