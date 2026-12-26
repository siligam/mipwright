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
from mipwright.model import Geometry, ModelDescription
from mipwright.spec import vocab
from mipwright.stages import Needs, Plugins, _with_fields, needs, read_inputs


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


def test_a_variable_with_a_mask_is_refused_before_reading():
    """Nothing applied the mask: what the model wrote outside it went into the file."""
    with pytest.raises(MipwrightError) as err:
        needs({"out": "x"}, model(mask="sea"), Plugins.installed(), "out")
    assert "masks are not applied yet" in str(err.value)
    assert err.value.problems == ("x: mask 'sea'",)


class WithMask(WithGaps):
    def read(self, files, variables, geometry):
        ds = super().read(files, variables, geometry)
        ds["mask_sea"] = (("lat", "lon"), np.ones((3, 3), bool))
        return ds.assign(x=ds["x"].assign_attrs(mask="sea"))


def test_a_mask_only_the_reader_knows_is_refused_too():
    description = model()
    found = replace(Plugins.installed(), readers={"gaps": WithMask()})
    need = needs({"out": "x"}, description, found, "out")
    with pytest.raises(MipwrightError, match="masks are not applied yet"):
        read_inputs(description, found, need, {"x": []})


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
        (None, f"{ICE}.nh", "x: a field; no operation makes one number for nh from it yet"),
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
