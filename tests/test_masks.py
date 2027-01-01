"""Masks from the model description, applied by the run for every reader alike (ADR 0060)."""

from dataclasses import replace
from types import SimpleNamespace
from typing import Any, cast

import dask.array
import numpy as np
import pytest
import xarray as xr
from helpers import canonical_data

from mipwright import interactive
from mipwright.errors import MipwrightError
from mipwright.model import Mask, ModelDescription
from mipwright.provenance import model_facts
from mipwright.stages import Plugins, find_files, needs, read_inputs

SOIL = np.array([[0.0, 2.0, 3.0], [1.0, np.nan, 0.0], [5.0, 5.0, 0.0]])
LAND = SOIL > 0
OUT = "land.mrro.tavg-u-hxy-lnd.mon.glb"


class Reader:
    """``runoff`` is 0 in one cell of the land, as in a desert, and over the sea. ``soil`` is there
    for each month, or without time."""

    name = "toy"

    def __init__(self, soil=SOIL, monthly=True, shift=0.0):
        self.soil, self.monthly, self.shift = soil, monthly, shift

    def read(self, files, variables, geometry):
        ds = canonical_data()
        [name] = {v.name for v in variables} - {"heat"} or {"heat"}
        if name != "soil":
            flow = np.where(LAND, SOIL, 0.0) * np.arange(3.0).reshape(3, 1, 1)
            x = ds["x"].copy(data=flow.astype("float32")).chunk({"time": 1})
            return ds.drop_vars("x").assign({v.name: x for v in variables})
        soil = np.broadcast_to(self.soil, (3, 3, 3))
        ds = ds.assign(soil=ds["x"].copy(data=soil).chunk({"time": 1})).drop_vars("x")
        ds = ds.assign_coords(lat=ds["lat"] + self.shift)
        return ds if self.monthly else ds.isel(time=0, drop=True).drop_vars("time_bounds")


def describe(masks: Any = None, **variables: Any) -> dict[str, Any]:
    grid = {"provider": "in_file", "layout": "regular", "label": "gn"}
    grid["nominal_resolution"] = "100 km"
    stream = {"files": "{variable}_{year}", "frequency": "mon"}
    return {
        "name": "toy",
        "calendar": "standard",
        "reader": "toy",
        "grids": {
            "g": {**grid, "masks": masks or {"land": {"variable": "soil", "above": 0}}},
            "other": grid,
        },
        "streams": {"s": {**stream, "grid": "g"}, "far": {**stream, "grid": "other"}},
        "variables": {
            "soil": {"streams": ["s"]},
            "runoff": {"streams": ["s"], "mask": "land"},
            "heat": {"streams": ["s"]},
            **variables,
        },
    }


def read(tmp_path, reader: Any = None, recipe="runoff", masks: Any = None, **variables: Any):
    model = ModelDescription.from_mapping(describe(masks, **variables))
    found = replace(Plugins.installed(), readers={"toy": reader or Reader()})
    need = needs({OUT: recipe}, model, found, OUT)
    for name in ("soil", "runoff", "heat"):
        (tmp_path / f"{name}_1850").touch()
    runs = cast(Any, SimpleNamespace(years=(1850, 1850), months=(1, 12), input_directory=tmp_path))
    return read_inputs(model, found, need, find_files(runs, found, need))


def test_values_outside_are_missing_and_a_zero_inside_stays(tmp_path):
    x = read(tmp_path)["runoff"]
    assert isinstance(x.data, dask.array.Array)
    assert x.dtype == "float32" and x.dims == ("time", "lat", "lon")
    assert (np.isfinite(x.values) == LAND).all()
    assert (x.values[0][LAND] == 0).all()  # the first month is 0 everywhere
    assert (x.values[2][LAND] == 2 * SOIL[LAND]).all()
    assert x.attrs["mask"] == "land: soil > 0, 5 of 9 cells"
    assert x.attrs["units"]


def test_only_the_variable_that_names_the_mask_gets_it(tmp_path):
    data = read(tmp_path, recipe="runoff + heat")
    assert np.isnan(data["runoff"].values).any() and not np.isnan(data["heat"].values).any()
    assert "mask" not in data["heat"].attrs


def test_the_limit_can_be_an_upper_one_and_the_mask_without_time(tmp_path):
    masks = {"land": {"variable": "soil", "below": 3}}
    x = read(tmp_path, Reader(monthly=False), masks=masks)["runoff"]
    assert (np.isfinite(x.values[1]) == (SOIL < 3)).all()


@pytest.mark.parametrize("streams", [["s"], ["s", "daily"]])
def test_the_mask_can_name_the_stream_of_its_variable(tmp_path, streams):
    given = describe({"land": {"variable": "soil@s", "above": 0}}, soil={"streams": streams})
    given["streams"]["daily"] = {"grid": "g", "files": "{variable}_day_{year}", "frequency": "day"}
    model = ModelDescription.from_mapping(given)
    found = replace(Plugins.installed(), readers={"toy": Reader()})
    need = needs({OUT: "runoff"}, model, found, OUT)
    [soil] = need.masks["land"].variables
    assert (soil.name, soil.in_file, soil.stream) == ("soil@s", "soil", "s")


SNOW = np.stack([SOIL, np.zeros((3, 3)), SOIL - 1])
"""Snow in five cells, in none, and in four."""
CHANGING = {"snow": {"variable": "soil", "above": 0, "changes": True}}
FROM_SNOW = {"streams": ["s"], "mask": "snow"}


def test_a_mask_that_changes_is_applied_step_by_step(tmp_path):
    x = read(tmp_path, Reader(soil=SNOW), masks=CHANGING, runoff=FROM_SNOW)["runoff"]
    assert isinstance(x.data, dask.array.Array)
    assert x.dtype == "float32" and x.dims == ("time", "lat", "lon")
    assert (np.isfinite(x.values) == (SNOW > 0)).all()
    assert (x.values[2][SNOW[2] > 0] == 2 * SOIL[SNOW[2] > 0]).all()
    assert x.attrs["mask"] == "snow: soil > 0, at each time step"


def test_a_mask_that_changes_may_be_made_from_a_variable_with_a_mask(tmp_path):
    masks = {**CHANGING, "land": {"variable": "heat", "above": 1}}
    masks["snow"] = {**CHANGING["snow"], "variable": "soil"}

    class Both(Reader):
        def read(self, files, variables, geometry):
            data = super().read(files, variables, geometry)
            if "heat" in data:  # the same at all steps: 1 in the first row, 2 elsewhere
                rows = np.broadcast_to([[1.0], [2.0], [2.0]], (3, 3, 3))
                data["heat"] = data["heat"].copy(data=rows.astype("float32"))
            return data

    soil = {"streams": ["s"], "mask": "land"}
    x = read(tmp_path, Both(soil=SNOW), masks=masks, runoff=FROM_SNOW, soil=soil)["runoff"]
    want = SNOW > 0
    want[:, 0] = False
    assert (np.isfinite(x.values) == want).all()


class OtherSteps(Reader):
    """The mask's variable with other time steps than the data."""

    def __init__(self, change):
        super().__init__(soil=SNOW)
        self.change = change

    def read(self, files, variables, geometry):
        data = super().read(files, variables, geometry)
        return self.change(data) if "soil" in data else data


def a_day_later(data):
    return data.assign_coords(time=data["time"] + np.timedelta64(1, "D"))


@pytest.mark.parametrize(
    ("reader", "message"),
    [
        (OtherSteps(lambda d: d.isel(time=[0, 1])), "time: 2, the output has 3"),
        (OtherSteps(a_day_later), "other time steps; the first is 1850-01-17"),
        (OtherSteps(lambda d: d.drop_vars("time_bounds")), "the data has time_bounds, the mask"),
        (Reader(monthly=False), "it has no time steps, so it can't change"),
        (Reader(soil=SNOW, shift=0.5), "lat: up to 0.5 degrees off the output's cells"),
    ],
)
def test_a_mask_that_changes_needs_the_steps_and_the_cells_of_the_data(tmp_path, reader, message):
    with pytest.raises(MipwrightError, match="mask snow doesn't fit the data") as err:
        read(tmp_path, reader, masks=CHANGING, runoff=FROM_SNOW)
    assert message in str(err.value)


@pytest.mark.parametrize("operation", ["time_mean", "time_change"])
def test_a_mask_that_changes_goes_with_no_operation_over_several_steps(tmp_path, operation):
    with pytest.raises(MipwrightError, match=f"{operation} with an input whose mask changes"):
        read(tmp_path, recipe=f"{operation}(runoff)", masks=CHANGING, runoff=FROM_SNOW)


ZERO = {"value": 0, "reason": "no snow has no area"}


def test_a_variable_can_have_a_value_outside_a_mask_that_changes(tmp_path):
    runoff = {**FROM_SNOW, "outside": ZERO}
    x = read(tmp_path, Reader(soil=SNOW), masks=CHANGING, runoff=runoff)["runoff"]
    assert isinstance(x.data, dask.array.Array) and x.dtype == "float32"
    flow = np.where(LAND, SOIL, 0.0) * np.arange(3.0).reshape(3, 1, 1)
    assert (x.values == np.where(SNOW > 0, flow, 0)).all()
    assert x.attrs["mask"] == "snow: soil > 0, at each time step"
    assert (x.attrs["outside"], x.attrs["outside_note"]) == (0.0, "no snow has no area")


def test_a_missing_value_inside_stays_missing(tmp_path):
    class Gap(Reader):
        def read(self, files, variables, geometry):
            data = super().read(files, variables, geometry)
            if "runoff" in data:
                data["runoff"] = data["runoff"].where(data["runoff"] != 2)
            return data

    runoff = {**FROM_SNOW, "outside": ZERO}
    x = read(tmp_path, Gap(soil=np.stack([SOIL] * 3)), masks=CHANGING, runoff=runoff)["runoff"]
    assert np.argwhere(np.isnan(x.values)).tolist() == [[1, 0, 1], [2, 1, 0]]


@pytest.mark.parametrize("operation", ["time_mean", "time_max", "time_min"])
def test_with_a_value_outside_it_goes_with_operations_over_a_period(tmp_path, operation):
    runoff = {**FROM_SNOW, "outside": ZERO}
    x = read(tmp_path, Reader(soil=SNOW), f"{operation}(runoff)", CHANGING, runoff=runoff)
    assert np.isfinite(x["runoff"].values).all()


def test_one_input_without_a_value_outside_is_enough_to_refuse_it(tmp_path):
    area = {**FROM_SNOW, "outside": ZERO, "variable": "heat"}
    recipe = "time_mean(runoff) / time_mean(area)"
    with pytest.raises(MipwrightError, match=r"in time \(runoff: snow\): one step outside"):
        read(tmp_path, recipe=recipe, masks=CHANGING, runoff=FROM_SNOW, area=area)


WEIGHT = {**FROM_SNOW, "outside": ZERO, "variable": "heat"}


def planned(recipe, **variables):
    masks = {**CHANGING, "other": {**CHANGING["snow"], "above": 1}}
    given = {"runoff": FROM_SNOW, "weight": WEIGHT, **variables}
    model = ModelDescription.from_mapping(describe(masks, **given))
    found = replace(Plugins.installed(), readers={"toy": Reader()})
    return needs({OUT: recipe}, model, found, OUT)


@pytest.mark.parametrize(
    "field", ["runoff", "scale(runoff, factor=2, units='1')", "runoff + runoff"]
)
def test_a_field_can_be_missing_where_its_weight_is_0(field):
    planned(f"weighted_time_mean({field}, weight)")


@pytest.mark.parametrize(
    ("recipe", "weight"),
    [
        ("weighted_time_mean(runoff, heat)", WEIGHT),  # no mask: a weight on days without snow
        ("weighted_time_mean(runoff, weight)", {**WEIGHT, "outside": {**ZERO, "value": 1}}),
        ("weighted_time_mean(runoff, weight)", {**WEIGHT, "mask": "other"}),
        ("weighted_time_mean(runoff, weight * 2)", WEIGHT),  # not a variable
        ("weighted_time_mean(weight, runoff)", WEIGHT),  # the weight is what is missing
        ("weighted_time_mean(runoff, weight) + time_mean(runoff)", WEIGHT),
        ("time_mean(runoff * weight)", WEIGHT),
    ],
)
def test_a_step_outside_that_may_count_is_refused(recipe, weight):
    with pytest.raises(MipwrightError, match=r"input whose mask changes in time \(runoff: snow\)"):
        planned(recipe, weight=weight)


@pytest.mark.parametrize("derived", [{"flow": "runoff * 2"}, {"flow": "a * heat", "a": "runoff"}])
@pytest.mark.parametrize("recipe", ["time_mean(flow + heat)", "weighted_time_mean(flow, weight)"])
def test_a_derived_input_does_not_hide_a_mask_that_changes(recipe, derived):
    given = describe(CHANGING, runoff=FROM_SNOW, weight=WEIGHT)
    given["derived"] = {name: {"recipe": text} for name, text in derived.items()}
    found = replace(Plugins.installed(), readers={"toy": Reader()})

    def plan():
        return needs({OUT: recipe}, ModelDescription.from_mapping(given), found, OUT)

    with pytest.raises(MipwrightError, match=r"\(runoff: snow, in derived input flow\): one step"):
        plan()
    given["variables"]["runoff"] = {**FROM_SNOW, "outside": ZERO}
    assert set(plan().derived) == {"flow"}


def test_the_refusal_says_what_the_weight_has_to_be():
    with pytest.raises(MipwrightError, match="a variable with the same mask and the value 0"):
        planned("weighted_time_mean(runoff, heat)")


@pytest.mark.parametrize("changes", [True, False])
def test_a_mask_that_changes_is_read_at_the_frequency_of_its_input(changes):
    """For a monthly output from days. A mask that stays the same goes by the output."""
    said = describe({"snow": {**CHANGING["snow"], "changes": changes}})
    said["streams"]["days"] = {**said["streams"]["s"], "frequency": "day"}
    said["variables"]["soil"] = {"streams": ["s", "days"]}
    said["variables"]["runoff"] = {"streams": ["days"], "mask": "snow"}
    said["variables"]["weight"] = {**said["variables"]["runoff"], "variable": "heat"}
    if changes:
        said["variables"]["weight"]["outside"] = ZERO
    model = ModelDescription.from_mapping(said)
    found = replace(Plugins.installed(), readers={"toy": Reader()})
    need = needs({OUT: "weighted_time_mean(runoff, weight)"}, model, found, OUT)
    if changes:  # a plain soil would be the monthly one
        want = {"soil@days": "days (the input's frequency)"}
    else:
        want = {"soil": "s (the output's frequency)"}
    assert dict(need.masks["snow"].streams) == want


def test_the_step_before_goes_with_no_mask_that_changes(tmp_path):
    runoff = {**FROM_SNOW, "outside": ZERO}
    with pytest.raises(MipwrightError, match=r"time_change with .*\(runoff: snow\): not possible"):
        read(tmp_path, recipe="time_change(runoff)", masks=CHANGING, runoff=runoff)


def test_the_same_field_with_and_without_a_value_outside():
    area = {**FROM_SNOW, "outside": ZERO, "variable": "heat"}
    model = ModelDescription.from_mapping(describe(CHANGING, runoff=FROM_SNOW, area=area))
    assert model.variables["area"].in_file == model.variables["heat"].in_file == "heat"


def test_another_value_outside_makes_an_output_out_of_date():
    found = replace(Plugins.installed(), readers={"toy": Reader()})

    def facts(value: float) -> str:
        runoff = {**FROM_SNOW, "outside": {**ZERO, "value": value}}
        model = ModelDescription.from_mapping(describe(CHANGING, runoff=runoff))
        return model_facts(model, needs({OUT: "runoff"}, model, found, OUT))

    assert facts(0) != facts(1)


def test_the_workbench_refuses_data_that_nobody_masked(monkeypatch):
    model = ModelDescription.from_mapping(describe())
    found = replace(Plugins.installed(), readers={"toy": Reader()})
    monkeypatch.setattr(interactive.Plugins, "installed", lambda: found)
    monkeypatch.setattr(interactive, "model_with_grids", lambda *_: model)
    bench = interactive.Workbench("toy", {OUT: "runoff"})
    data = canonical_data().rename(x="runoff")
    for step in (lambda: bench.read(OUT), lambda: bench.make(OUT, data)):
        with pytest.raises(MipwrightError, match=r"have a mask \(land\)"):
            step()


def test_missing_means_does_not_fill_the_outside(tmp_path):
    fill = {"value": 7, "reason": "a test"}
    runoff = {"streams": ["s"], "mask": "land", "missing_means": fill}
    x = read(tmp_path, runoff=runoff)["runoff"]
    assert np.isnan(x.values[1][~LAND]).all()


def test_the_masks_files_are_found_but_its_values_are_not_an_input(tmp_path):
    model = ModelDescription.from_mapping(describe())
    found = replace(Plugins.installed(), readers={"toy": Reader()})
    need = needs({OUT: "runoff"}, model, found, OUT)
    assert [v.name for p in need.parts for v in p.variables] == ["runoff", "soil"]
    assert [v.name for p in need.written for v in p.variables] == ["runoff"]
    runs = cast(Any, SimpleNamespace(years=(1850, 1850), months=(1, 12), input_directory=tmp_path))
    with pytest.raises(MipwrightError, match="2 input file") as err:
        find_files(runs, found, need)
    assert any(p.endswith("soil_1850") for p in err.value.problems)


@pytest.mark.parametrize(
    ("reader", "message"),
    [
        (
            Reader(soil=np.stack([SOIL, SOIL, np.zeros((3, 3))])),
            "mask land: soil > 0 changes in time in 5 cells; a mask has to stay the same",
        ),
        (Reader(soil=np.zeros((3, 3))), "soil > 0 in none of 9 cells"),
        (Reader(soil=np.ones((3, 3))), "soil > 0 in all of 9 cells"),
        (Reader(shift=0.5), "lat: up to 0.5 degrees off the output's cells"),
    ],
)
def test_a_mask_that_can_not_be_right_is_refused(tmp_path, reader, message):
    with pytest.raises(MipwrightError) as err:
        read(tmp_path, reader)
    assert err.value.layer == "model" and message in str(err.value)


@pytest.mark.parametrize(
    ("masks", "variables", "problem"),
    [
        (
            None,
            {"runoff": {"streams": ["s"], "mask": "sea"}},
            "variables.runoff.mask: grid 'g' has no mask 'sea' (masks: land)",
        ),
        (
            None,
            {"runoff": {"streams": ["far"], "mask": "land"}},
            "variables.runoff.mask: grid 'other' has no mask 'land' (masks: none)",
        ),
        (
            None,
            {"runoff": {"streams": ["s"], "mask": "land", "one_number_for": "glb"}},
            "variables.runoff.mask: one number for a region has no cells",
        ),
        (
            None,
            {"soil": {"streams": ["far"]}},
            "grids.g.masks.land.variable: 'soil' is on grid other",
        ),
        (
            None,
            {"soil": {"streams": ["s"], "mask": "land"}},
            "grids.g.masks.land.variable: 'soil' has a mask itself",
        ),
        (
            CHANGING,
            {"soil": {"streams": ["s"], "mask": "snow"}, "runoff": {"streams": ["s"]}},
            "grids.g.masks.snow.variable: 'soil' has a mask itself that changes, snow",
        ),
        (
            None,
            {"runoff": {"streams": ["s"], "mask": "land", "outside": ZERO}},
            "variables.runoff.outside: only for a mask that changes, and land doesn't",
        ),
        (
            None,
            {"runoff": {"streams": ["s"], "outside": ZERO}},
            "variables.runoff.outside: outside of what? It needs a mask",
        ),
        (
            CHANGING,
            {"runoff": {**FROM_SNOW, "outside": {"value": 0, "reason": " "}}},
            "variables.runoff.outside.reason: expected a non-empty string",
        ),
        (
            {"land": {"variable": "soil", "above": 0, "changes": "daily"}},
            {},
            "grids.g.masks.land.changes: expected true or false, got 'daily'",
        ),
        (
            {"land": {"variable": "slt", "above": 0}},
            {},
            "grids.g.masks.land.variable: 'slt' is not a variable of the model",
        ),
        (
            {"land": {"variable": "soil"}},
            {"runoff": {"streams": ["s"]}},
            "grids.g.masks.land: expected one limit, above or below, got 0",
        ),
        (
            {"land": {"variable": "soil", "above": "0"}},
            {"runoff": {"streams": ["s"]}},
            "grids.g.masks.land.above: expected a number, got '0'",
        ),
        (
            {"land": "soil > 0"},
            {"runoff": {"streams": ["s"]}},
            "grids.g.masks.land: expected a mapping with variable, and above or below",
        ),
    ],
)
def test_a_description_whose_masks_can_not_work_does_not_load(masks, variables, problem):
    with pytest.raises(MipwrightError) as err:
        ModelDescription.from_mapping(describe(masks, **variables))
    assert err.value.problems == (problem,)


def test_another_limit_makes_an_output_out_of_date_only_if_it_uses_the_mask():
    found = replace(Plugins.installed(), readers={"toy": Reader()})

    def facts(limit: float, recipe: str) -> str:
        masks = {"land": {"variable": "soil", "above": limit}}
        model = ModelDescription.from_mapping(describe(masks))
        return model_facts(model, needs({OUT: recipe}, model, found, OUT))

    assert facts(0, "runoff") != facts(1, "runoff")
    assert facts(0, "heat") == facts(1, "heat")


def test_a_limit_is_needed_whether_the_mask_changes_or_not():
    with pytest.raises(MipwrightError, match="one limit, above or below"):
        Mask("snow", changes=True)


def test_xarray_is_not_asked_to_match_cells_by_value(tmp_path):
    """A centre that differs in the last digit would drop the cell."""
    x = read(tmp_path, Reader(shift=1e-6))["runoff"]
    assert x.sizes == {"time": 3, "lat": 3, "lon": 3}
    assert (np.isfinite(x.values) == LAND).all()
    assert isinstance(x, xr.DataArray)
