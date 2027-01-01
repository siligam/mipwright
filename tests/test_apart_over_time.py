"""Inputs with different time steps in one recipe (ADR 0097), on a grid with paths (ADR 0086)."""

from dataclasses import replace
from types import SimpleNamespace
from typing import Any, cast

import numpy as np
import pandas as pd
import pytest
import xarray as xr
from test_across_latitudes import paths

from mipwright.errors import MipwrightError
from mipwright.model import Geometry, ModelDescription
from mipwright.recipe.evaluate import evaluate
from mipwright.stages import (
    Plugins,
    check_years,
    compile_spec,
    find_files,
    needs,
    read_inputs,
    take_time,
)

MONTHLY = "ocean.tos.tavg-u-hxy-sea.mon.glb"
ACROSS = "ocean.hfbasin.tavg-u-hyb-sea.mon.glb"
OVERTURNING = "ocean.msftm.tavg-ol-hyb-sea.mon.glb"
STEPS = {"days": "D", "months": "MS"}
LAT, LON = np.array([-31.0, -30.0, -29.0, 31.0]), np.array([0.0, 90.0, 180.0, 270.0])
LEVEL = ("level", [5.0, 20.0], {"units": "m", "positive": "down", "level_kind": "depth"})
VALUES = {"fine": 6.0, "quick": 2.0, "coarse": 2.0}


class Reader:
    """Values by the files it is given, as a real one: their names say the steps. Each variable is
    its number in ``VALUES`` in every cell, and with ``levels`` twice that in the lower layer."""

    name = "toy"

    def __init__(self, levels=False):
        self.levels = levels

    def read(self, files, variables, geometry):
        [steps] = {f.name.split("_")[1] for f in files}
        edges = pd.date_range("1850-01-01", "1851-01-01", freq=STEPS[steps])
        starts, ends = edges[:-1], edges[1:]
        bounds = np.stack([starts.values, ends.values], axis=1)
        ds = xr.Dataset(
            {"time_bounds": (("time", "bound"), bounds)},
            coords={
                "time": (starts + (ends - starts) / 2).values,
                "lat": ("cell", LAT, {"units": "degrees_north"}),
                "lon": ("cell", LON, {"units": "degrees_east"}),
            },
        )
        for v in variables:
            x = np.full((len(starts), 4), VALUES[v.name])
            dims, units = ("time", "cell"), {"units": "W m-1"}
            if self.levels:
                dims, x = ("time", "level", "cell"), np.stack([x, 2 * x], axis=1)
            ds[v.name] = (dims, x, units)
        if self.levels:
            ds = ds.assign_coords(level=LEVEL)
            ds["level_bounds"] = (("level", "bound"), [[0.0, 10.0], [10.0, 30.0]])
        ds["time"].encoding = {"calendar": "standard", "units": "days since 1850-01-01"}
        return ds.chunk({"time": 31})


class Provider:
    name = "toy"

    def __init__(self, across):
        self.across = across

    def geometry(self, grid, sample):
        fields = xr.Dataset({"thickness": ("level", [10.0, 20.0], {"units": "m"})})
        return Geometry(grid.layout, xr.Dataset(), fields.assign_coords(level=LEVEL), self.across)


def describe(levels):
    grid = {"provider": "toy", "layout": "unstructured", "label": "gn"}
    grid |= {"nominal_resolution": "100 km", "path": "mesh"}
    files = "{variable}_%s_{year}"
    kind = {"level_kind": "depth"} if levels else {}
    return ModelDescription.from_mapping(
        {
            "name": "toy",
            "calendar": "standard",
            "reader": "toy",
            "grids": {"g": {**grid, "fields": ["thickness"], "levels": {"olevel": "depth_coord"}}},
            "streams": {
                name: {"grid": "g", "files": files % name, "frequency": frequency}
                for name, frequency in (("days", "day"), ("months", "mon"))
            },
            "variables": {
                "fine": {"streams": ["days"], **kind},
                "quick": {"streams": ["days"], **kind},
                "coarse": {"streams": ["months"], **kind},
            },
        }
    )


def result(tmp_path, recipe, branded=MONTHLY, *, levels=False, across: Any = paths):
    """The recipe's value, through the stages of a run."""
    model, found = describe(levels), Plugins.installed()
    found = replace(found, readers={"toy": Reader(levels)}, grids={"toy": Provider(across)})
    for name, steps in (("fine", "days"), ("quick", "days"), ("coarse", "months")):
        (tmp_path / f"{name}_{steps}_1850").touch()
    need = needs({branded: recipe}, model, found, branded)
    given = SimpleNamespace(years=(1850, 1850), months=(1, 12), input_directory=tmp_path)
    runs = cast(Any, given)
    files = find_files(runs, found, need)
    spec = compile_spec(found, need)
    read = [check_years(runs, p, read_inputs(model, found, p, files)) for p in need.taken]
    taken = take_time(found, need, read, spec)
    periods = taken.timing.periods
    last = taken.need.recipe
    return evaluate(last, taken.data, found.operations, "out", spec.frequency, periods)["out"]


def test_without_paths_it_works(tmp_path):
    got = result(tmp_path, "time_mean(fine) - time_mean(coarse)")
    np.testing.assert_allclose(got.values, 4.0)


def test_averages_with_different_steps_go_across_the_latitudes(tmp_path):
    """The operation gets the averages, which were put together without the grid's paths."""
    got = result(tmp_path, "across_latitudes(time_mean(fine), time_mean(coarse))", ACROSS)
    want = [[2 * 10 + 2 * 10 + 6 * 5, 2 * 40], [2 * 20, np.nan], [2 * 40 + 6 * 5, 2 * 40]]
    np.testing.assert_allclose(got.transpose("time", "category", "lat").values, [want] * 12)


@pytest.mark.parametrize("operation", ["across_latitudes({})", "overturning({}, thickness)"])
def test_it_is_the_same_with_an_input_of_the_same_steps(tmp_path, operation):
    """``quick`` is as large as ``coarse``, but daily, so both averages are read at once."""
    levels = "thickness" in operation
    both, one = (
        result(
            tmp_path,
            operation.format(f"time_mean(fine), time_mean({north})"),
            OVERTURNING if levels else ACROSS,
            levels=levels,
        )
        for north in ("coarse", "quick")
    )
    assert np.isfinite(both.values).any()
    xr.testing.assert_allclose(both, one)


def test_a_grid_without_paths_says_so(tmp_path):
    with pytest.raises(MipwrightError, match="makes no paths across the latitudes"):
        result(
            tmp_path, "across_latitudes(time_mean(fine), time_mean(coarse))", ACROSS, across=None
        )
