"""The run's read stage: what it adds to what the reader returns, for every reader alike."""

from dataclasses import replace
from types import SimpleNamespace
from typing import cast

import dask.array
import numpy as np
import pytest
import xarray as xr
from helpers import canonical_data

from mipwright.errors import MipwrightError
from mipwright.mips.cmip7 import vocab
from mipwright.model import Geometry, ModelDescription
from mipwright.stages import Needs, Plugins, _with_fields, compile_spec, needs, read_inputs


class WithGaps:
    """A reader returning lazy canonical data with the first cell missing in every month."""

    name = "gaps"

    def read(self, files, variables, geometry):
        ds = canonical_data()
        x = ds["x"].values.copy()
        x[:, 0, 0] = np.nan
        return ds.assign(x=ds["x"].copy(data=x).chunk({"time": 1}))


def model(label="gn", **variable) -> ModelDescription:
    return ModelDescription.from_mapping(
        {
            "name": "toy",
            "calendar": "standard",
            "reader": "gaps",
            "grids": {
                "g": {
                    "provider": "in_file",
                    "layout": "regular",
                    "label": label,
                    "nominal_resolution": "100 km",
                }
            },
            "streams": {"s": {"grid": "g", "files": "x.nc", "frequency": "mon"}},
            "variables": {"x": {"streams": ["s"], **variable}},
        }
    )


def read(description: ModelDescription):
    found = replace(Plugins.installed(), readers={"gaps": WithGaps()})
    need = needs({"out": "x"}, description, found, "out")
    return read_inputs(description, found, need, {"x": []})["x"]


def test_missing_values_are_filled_lazily_and_marked_where_the_description_says_what_they_mean():
    x = read(model(missing_means={"value": 0, "reason": "ice-free"}))
    assert isinstance(x.data, dask.array.Array)
    assert not np.isnan(x.values).any() and (x.values[:, 0, 0] == 0).all()
    assert (x.attrs["missing_means"], x.attrs["missing_note"]) == (0.0, "ice-free")


def test_without_it_missing_values_stay_missing():
    x = read(model())
    assert np.isnan(x.values[:, 0, 0]).all()
    assert "missing_means" not in x.attrs


class AtEdges:
    """A reader of values at four edges, 1 to 4 downwards. The first column ends at the third edge,
    where the value is 0, and the second has none."""

    name = "gaps"

    def __init__(self, positive="down", edges=True):
        self.positive, self.edges = positive, edges

    def read(self, files, variables, geometry):
        depths = [0.0, 10.0, 20.0, 40.0]
        ds = canonical_data(levels=depths if self.positive == "down" else [-d for d in depths])
        ds["level"].attrs = {"units": "m", "positive": self.positive, "level_kind": "depth"}
        if self.edges:
            ds["level"].attrs["level_at"] = "edges"
        x = np.ones(ds["x"].shape) * np.arange(1.0, 5.0)[:, None, None]
        x[:, 2, 0, 0], x[:, 3, 0, 0] = 0.0, np.nan
        x[:, :, 0, 1] = np.nan
        ds["x"] = (ds["x"].dims, x, {"units": "mol m-2 s-1"})
        return ds.chunk(time=1)


FLOOR = {"level_kind": "depth", "missing_at_floor": {"reason": "the model writes 0 there"}}


def at_edges(reader, **variable):
    found = replace(Plugins.installed(), readers={"gaps": reader})
    need = needs({"out": "x"}, model(**variable), found, "out")
    return read_inputs(model(**variable), found, need, {"x": []})["x"]


@pytest.mark.parametrize("positive", ["down", "up"])
def test_the_deepest_value_of_each_column_is_missing_where_the_description_says_so(positive):
    x = at_edges(AtEdges(positive), **FLOOR)
    assert isinstance(x.data, dask.array.Array) and x.dims == ("time", "level", "lat", "lon")
    np.testing.assert_array_equal(x.values[0, :, 0, 0], [1, 2, np.nan, np.nan])
    assert np.isnan(x.values[0, :, 0, 1]).all()
    np.testing.assert_array_equal(x.values[-1, :, 1, 1], [1, 2, 3, np.nan])  # not by its value
    assert x.attrs["missing_at_floor"] == "the model writes 0 there"
    assert x.attrs["units"] == "mol m-2 s-1"


def test_missing_at_floor_is_for_the_edges_of_layers():
    with pytest.raises(MipwrightError, match="the files have them in the layers"):
        at_edges(AtEdges(edges=False), **FLOOR)
    with pytest.raises(MipwrightError, match="the files have no levels"):
        at_edges(WithGaps(), **FLOOR)


def planned(branded, recipe, **derived):
    found = replace(Plugins.installed(), readers={"gaps": AtEdges()})
    described = replace(model(**FLOOR), derived=derived)
    return compile_spec(found, needs({branded: recipe}, described, found, branded))


def test_the_depth_of_the_recipe_is_that_of_the_output():
    """Known from the names alone, so nothing is read."""
    at_100 = "ocnBgchem.expc.tavg-d100m-hxy-sea.mon.glb"
    assert planned(at_100, "at_depth(x, depth=100)").axis("scalar").value == 100
    with pytest.raises(MipwrightError) as err:
        planned(at_100, "at_depth(x, depth=1000)")
    assert str(err.value) == (
        f"[recipe] {at_100}: the output is at 100 m, and the recipe takes the value at 1000 m"
    )


def test_a_mean_over_the_upper_ocean_goes_as_deep_as_the_output():
    upper = "ocean.thetao.tavg-d300m-hxy-sea.mon.glb"
    axis = planned(upper, "depth_mean(x, x, depth=300)").axis("scalar")
    assert axis.bounds_values == (0, 300)
    for recipe, end in (("depth_mean(x, x, depth=700)", "700 m"), ("depth_mean(x, x)", "the sea")):
        with pytest.raises(
            MipwrightError, match=f"mean down to 300 m, and the recipe's goes to {end}"
        ):
            planned(upper, recipe)


@pytest.mark.parametrize("recipe", ["weighted_depth_mean(x, x, x, depth={})", "x * upper"])
def test_so_do_a_weighted_mean_and_one_in_a_derived_input(recipe):
    upper = "ocean.thetao.tavg-d300m-hxy-sea.mon.glb"
    made = "depth_mean(x, x, depth={})"
    planned(upper, recipe.format(300), upper=made.format(300))
    with pytest.raises(MipwrightError, match=r"down to 300 m, and the recipe's goes to 100 m$"):
        planned(upper, recipe.format(100), upper=made.format(100))


def test_the_value_at_a_depth_in_a_derived_input_is_that_of_the_output_too():
    at_100 = "ocnBgchem.expc.tavg-d100m-hxy-sea.mon.glb"
    planned(at_100, "x * there", there="at_depth(x, depth=100)")
    with pytest.raises(MipwrightError, match="the recipe takes the value at 1000 m"):
        planned(at_100, "x * there", there="at_depth(x, depth=1000)")


def test_the_pressure_of_the_recipe_is_that_of_the_output():
    at_700 = "atmos.ta.tavg-700hPa-hxy-air.day.glb"
    assert planned(at_700, "at_pressure(x, pressure=70000)").axis("scalar").value == 70000
    planned(at_700, "x * there", there="at_pressure(x, pressure=70000)")
    for recipe, more in (
        ("at_pressure(x, pressure=700)", {}),
        ("x * there", {"there": "at_pressure(x, pressure=700)"}),
    ):
        with pytest.raises(MipwrightError) as err:
            planned(at_700, recipe, **more)
        assert str(err.value) == (
            f"[recipe] {at_700}: the output is at 70000 Pa, and the recipe takes the value at "
            "700 Pa"
        )


def test_an_output_at_a_pressure_has_no_depth_to_compare():
    at_pressure = "ocnBgchem.o2.tavg-op20bar-hxy-sea.day.glb"
    assert planned(at_pressure, "at_depth(x, depth=200)").axis("scalar").units == "bar"


def test_a_calendar_that_is_not_the_descriptions_is_refused():
    with pytest.raises(MipwrightError) as err:
        read(replace(model(), calendar="noleap"))
    assert str(err.value) == (
        "[model] out: the model description says calendar 'noleap', the files 'standard'"
    )


def test_a_label_registered_with_another_number_of_cells_is_refused():
    with pytest.raises(MipwrightError) as err:
        read(model(label="g271"))
    assert str(err.value) == (
        "[model] out: grid 'g' has 9 cells (3 x 3) in the data, but its label g271 is registered "
        "with 76800; to find the right label: mipwright grids --cells 9"
    )


def test_a_label_registered_with_the_same_number_of_cells_is_fine(monkeypatch):
    monkeypatch.setattr(vocab, "cells", {"g271": 9}.get)
    assert read(model(label="g271")).sizes["time"] == 3


def test_a_label_registered_without_a_number_of_cells_is_fine():
    assert read(model(label="g013")).sizes["time"] == 3


@pytest.mark.parametrize("same", ["standard", "gregorian", "Gregorian", "proleptic_gregorian"])
def test_other_names_for_the_same_calendar_are_fine(same):
    assert read(replace(model(), calendar=same)).sizes["time"] == 3


def _levels(data_levels, field_levels):
    data = canonical_data(levels=data_levels)
    data = data.assign_coords(level=data["level"].astype("float32"))
    thickness = xr.DataArray(np.ones(len(field_levels)), {"level": field_levels}, ["level"])
    geometry = Geometry(layout="regular", coords=xr.Dataset(), fields=xr.Dataset({"dz": thickness}))
    grid = SimpleNamespace(name="g")
    need = cast(Needs, SimpleNamespace(branded="out", fields=("dz",), grid=grid))
    return _with_fields(data, geometry, need)


def test_a_field_fits_levels_that_differ_in_the_last_float32_digit():
    """xarray matched them exactly: the two layers became missing in the output."""
    data = _levels([2.55, 7.7, 15.5], [2.55, 7.7, 15.5])
    assert data["dz"].values.tolist() == [1.0, 1.0, 1.0]


@pytest.mark.parametrize("field", [[2.55, 7.8, 15.5], [2.55, 7.7]])
def test_a_field_on_other_levels_is_refused(field):
    with pytest.raises(MipwrightError, match="don't fit the data"):
        _levels([2.55, 7.7, 15.5], field)


def test_a_field_with_a_time_axis_is_refused():
    """A recipe may have it beside a mean over time, where nothing would show two time axes."""
    data = canonical_data()
    fields = xr.Dataset({"area": data["x"]})
    geometry = Geometry(layout="regular", coords=xr.Dataset(), fields=fields)
    grid = SimpleNamespace(name="g")
    need = cast(Needs, SimpleNamespace(branded="out", fields=("area",), grid=grid))
    with pytest.raises(MipwrightError) as err:
        _with_fields(data, geometry, need)
    assert err.value.problems == ("area: has a time axis; a field of the grid has none",)


def test_a_missing_reader_and_grid_provider_are_reported_together():
    found = replace(Plugins.installed(), readers={}, grids={})
    with pytest.raises(MipwrightError) as err:
        needs({"out": "x"}, model(), found, "out")
    assert "no reader 'gaps'" in str(err.value) and "no grid provider 'in_file'" in str(err.value)


def test_problems_of_several_plugin_groups_are_reported_together(monkeypatch):
    def load(group):
        if group in ("mipwright.readers", "mipwright.kinds"):
            raise MipwrightError("plugin", f"{group}: plugins that don't load", ("x: ImportError",))
        return {}

    monkeypatch.setattr("mipwright.plugins.load", load)
    with pytest.raises(MipwrightError) as err:
        Plugins.installed()
    assert [p.split(":")[0] for p in err.value.problems] == ["mipwright.readers", "mipwright.kinds"]


class WithoutCells(WithGaps):
    """A reader whose ``x`` is one number for each month; ``y``, if asked for, has cells."""

    def read(self, files, variables, geometry):
        ds = super().read(files, variables, geometry)
        number = ds["x"].isel(lat=0, lon=0, drop=True)
        if len(variables) == 1:
            return ds.drop_dims(["lat", "lon"]).assign(x=number)
        return ds.assign(x=number, y=ds["x"])


def read_numbers(reader, recipe="x", **variable):
    description = model(**variable)
    x = description.variables["x"]
    both = {"x": x, "y": replace(x, name="y", one_number_for=None)}
    description = replace(description, variables=both)
    found = replace(Plugins.installed(), readers={"gaps": reader})
    need = needs({"out": recipe}, description, found, "out")
    return read_inputs(description, found, need, {"x": []})


def test_one_number_for_a_region_needs_no_cells(monkeypatch):
    monkeypatch.setattr(vocab, "cells", lambda label: 9)  # nothing to count
    assert read_numbers(WithoutCells(), one_number_for="glb")["x"].dims == ("time",)


def test_a_reader_that_loses_the_cells_is_noticed():
    with pytest.raises(MipwrightError, match="without a horizontal dimension"):
        read_numbers(WithoutCells())


def test_one_number_with_cells_is_refused():
    with pytest.raises(MipwrightError) as err:
        read_numbers(WithGaps(), one_number_for="glb")
    assert err.value.problems == ("x: one_number_for says glb, the data has lat, lon",)


def test_a_number_and_a_field_together_are_checked_one_by_one():
    assert read_numbers(WithoutCells(), "y - x", one_number_for="glb")["y"].ndim == 3
    with pytest.raises(MipwrightError) as err:
        read_numbers(WithoutCells(), "y - x")
    assert err.value.problems[0].startswith("x: no horizontal dimension; if it is")


ICE = "seaIce.siarea.tavg-u-hm-u.mon"


@pytest.mark.parametrize(
    ("region", "output", "problem"),
    [
        ("nh", f"{ICE}.nh", None),
        ("sh", f"{ICE}.nh", "x: the model's number for sh, the output is for nh"),
        ("nh", f"{ICE}.glb", "x: the model's number for nh, the output is for glb"),
        (
            None,
            f"{ICE}.nh",
            "x: outside region_sum, the only operation that keeps to the region (nh)",
        ),
        (None, f"{ICE}.ata", "x: a field; no operation makes one number for ata from it yet"),
        (None, f"{ICE}.glb", None),  # with global_mean
    ],
)
def test_a_number_goes_only_into_an_output_for_its_region(region, output, problem):
    description = model(**({"one_number_for": region} if region else {}))
    found = replace(Plugins.installed(), readers={"gaps": WithGaps()})
    if problem is None:
        assert needs({output: "x"}, description, found, output).branded == output
        return
    with pytest.raises(MipwrightError) as err:
        needs({output: "x"}, description, found, output)
    assert err.value.layer == "recipe" and err.value.problems == (problem,)


def every_three_hours(bounds=True, hours=3, **variables):
    """Two steps of three hours, read with what ``variables`` says of each. The files have the
    highest value of each step, or of its last ``hours``, stamped in the middle of the step."""

    class Highest:
        name = "gaps"

        def read(self, files, variables, geometry):
            ds = canonical_data().isel(time=[0, 1])
            edges = np.array(["1850-01-01T00", "1850-01-01T03", "1850-01-01T06"], "datetime64[ns]")
            ds = ds.assign_coords(time=edges[:-1] + np.timedelta64(90, "m"))
            ds["time_bounds"] = (
                ("time", "bound"),
                np.stack([edges[1:] - np.timedelta64(hours, "h"), edges[1:]], axis=1),
            )
            x = ds["x"].assign_attrs(time_method="maximum")
            ds = ds.drop_vars("x").assign({v.name: x.rename(v.name) for v in variables})
            return ds if bounds else ds.drop_vars("time_bounds")

    described = model()
    stream = replace(described.streams["s"], frequency="3hr")
    quantities = {n: replace(described.variables["x"], name=n, **v) for n, v in variables.items()}
    described = replace(described, streams={"s": stream}, variables=quantities)
    found = replace(Plugins.installed(), readers={"gaps": Highest()})
    name = "ocean.swhmax.tpt-u-hxy-sea.3hr.glb"
    need = needs({name: " + ".join(variables)}, described, found, name)
    return read_inputs(described, found, need, {n: [] for n in variables})


AT_END = {"at_end_of_step": "CMIP7 wants it so"}


def test_a_value_over_a_step_is_put_at_its_end_where_the_description_says_so():
    data = every_three_hours(x=AT_END)
    assert "time_bounds" not in data
    want = np.array(["1850-01-01T03", "1850-01-01T06"], "datetime64[ns]")
    assert (data["time"].values == want).all()
    assert data["x"].attrs["time_method"] == "point"
    assert data["x"].attrs["at_end_of_step"] == "CMIP7 wants it so"
    as_written = every_three_hours(x={})
    assert "time_bounds" in as_written and as_written["x"].attrs["time_method"] == "maximum"
    np.testing.assert_array_equal(data["x"].values, as_written["x"].values)


def test_the_end_of_a_step_is_for_all_inputs_and_needs_bounds():
    with pytest.raises(
        MipwrightError, match=r"x is given at the end of each step .*, and y is not"
    ):
        every_three_hours(x=AT_END, y={})
    with pytest.raises(MipwrightError, match="the files have no time bounds"):
        every_three_hours(bounds=False, x=AT_END)


def test_a_value_at_the_end_of_a_step_has_to_cover_the_step():
    with pytest.raises(MipwrightError, match=r"stream s is 3hr .*2 of 2 steps are not"):
        every_three_hours(hours=1, x=AT_END)
