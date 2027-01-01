"""A mask that changes, for inputs with different time steps in one recipe (ADRs 0073, 0097)."""

from dataclasses import replace
from types import SimpleNamespace
from typing import Any, cast

import numpy as np
import pandas as pd
import pytest
import xarray as xr

from mipwright.model import Geometry, ModelDescription
from mipwright.provenance import model_facts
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
STEPS = {"days": "D", "quarters": "6h", "months": "MS"}
ZERO = {"value": 0, "reason": "nothing is there"}
LAT, LON = np.array([-31.0, -30.0, -29.0, 31.0]), np.array([0.0, 90.0, 180.0, 270.0])


def wet(starts):
    """The first cell has snow in the first half of each month only, the last one never; a whole
    month has snow where one of its days has."""
    first = starts.day <= 15
    return np.stack([first, first | True, first | True, first & False], axis=1)


class Reader:
    """Values by the files it is given, as a real one: their names say the steps. Each variable is
    its number in ``VALUES`` in every cell, but ``snow``, which is 1 where ``wet``."""

    name = "toy"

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
            source = v.name.partition("@")[0]
            x = wet(starts) * 1.0 if source == "snow" else np.full((len(starts), 4), VALUES[source])
            ds[v.name] = (("time", "cell"), x, {"units": "W m-1"})
        ds["time"].encoding = {"calendar": "standard", "units": "days since 1850-01-01"}
        return ds.chunk({"time": 31})


VALUES = {"fine": 6.0, "finer": 10.0, "coarse": 2.0}


class Provider:
    name = "toy"

    def geometry(self, grid, sample):
        return Geometry(grid.layout, xr.Dataset())


def describe(snow=("days", "quarters", "months"), above: float = 0):
    grid: dict[str, Any] = {"provider": "toy", "layout": "unstructured", "label": "gn"}
    grid |= {"nominal_resolution": "100 km", "path": "mesh"}
    grid["masks"] = {"snow": {"variable": "snow", "above": above, "changes": True}}
    files = "{variable}_%s_{year}"
    covered = {"mask": "snow", "outside": ZERO}
    said = {
        "name": "toy",
        "calendar": "standard",
        "reader": "toy",
        "grids": {"g": grid},
        "streams": {
            name: {"grid": "g", "files": files % name, "frequency": frequency}
            for name, frequency in (("days", "day"), ("quarters", "6hr"), ("months", "mon"))
        },
        "variables": {
            "snow": {"streams": list(snow)},
            "fine": {"streams": ["days"], **covered},
            "finer": {"streams": ["quarters"], **covered},
            "coarse": {"streams": ["months"], **covered},
        },
    }
    return ModelDescription.from_mapping(said)


def plugins():
    found = Plugins.installed()
    return replace(found, readers={"toy": Reader()}, grids={"toy": Provider()})


def result(tmp_path, model, recipe):
    """The recipe's value, through the stages of a run, what it needs, and the files found."""
    found = plugins()
    for name in ("snow", *VALUES):
        for steps in STEPS:
            (tmp_path / f"{name}_{steps}_1850").touch()
    need = needs({MONTHLY: recipe}, model, found, MONTHLY)
    given = SimpleNamespace(years=(1850, 1850), months=(1, 12), input_directory=tmp_path)
    runs = cast(Any, given)
    files = find_files(runs, found, need)
    spec = compile_spec(found, need)
    read = [check_years(runs, p, read_inputs(model, found, p, files)) for p in need.taken]
    taken = take_time(found, need, read, spec)
    done = evaluate(
        taken.need.recipe, taken.data, found.operations, "out", spec.frequency, taken.timing.periods
    )
    return done["out"], need, files


DAYS = np.asarray(pd.date_range("1850-01-01", periods=12, freq="MS").days_in_month)
SNOWY = 15 / DAYS  # the share of each month in which the first cell has snow


def by_cell(first, others):
    """What is expected with the mask: the first cell, the two with snow all the time, and none."""
    first = np.broadcast_to(first, 12)
    return np.stack([first, first * 0 + others, first * 0 + others, first * 0], axis=1)


@pytest.mark.parametrize(
    ("recipe", "first", "others"),
    [
        ("time_mean(fine)", 6 * SNOWY, 6),
        ("time_mean(finer)", 10 * SNOWY, 10),
        ("coarse", 2, 2),
        ("time_mean(fine) - time_mean(coarse)", 6 * SNOWY - 2, 4),
        ("time_mean(finer) - time_mean(fine)", 4 * SNOWY, 4),
        ("time_mean(finer) - time_mean(fine) + time_mean(coarse)", 4 * SNOWY + 2, 6),
    ],
)
def test_each_average_has_the_mask_at_its_own_steps(tmp_path, recipe, first, others):
    got, _, _ = result(tmp_path, describe(), recipe)
    np.testing.assert_allclose(got.values, by_cell(first, others))


def test_the_mask_is_only_there_at_the_steps_of_the_inputs(tmp_path):
    """The output is monthly, and nothing needs the snow of a month."""
    model = describe(snow=("days", "quarters"))
    got, _, _ = result(tmp_path, model, "time_mean(finer) - time_mean(fine)")
    np.testing.assert_allclose(got.values, by_cell(4 * SNOWY, 4))


def test_the_files_of_both_are_found_and_recorded(tmp_path):
    """They were kept under the name of the mask's variable, which was one of the two."""
    _, need, files = result(tmp_path, describe(), "time_mean(fine) - time_mean(coarse)")
    assert {n: [f.name for f in found] for n, found in files.items()} == {
        "fine": ["fine_days_1850"],
        "coarse": ["coarse_months_1850"],
        "snow@days": ["snow_days_1850"],
        "snow": ["snow_months_1850"],
    }
    streams = {n: s for p in need.parts for n, s in p.streams.items()}
    assert streams["snow@days"] == "days (the input's frequency)"
    assert streams["snow"] == "months (the output's frequency)"


def test_another_limit_makes_the_output_out_of_date():
    def facts(limit, recipe):
        model = describe(above=limit)
        return model_facts(model, needs({MONTHLY: recipe}, model, plugins(), MONTHLY))

    both = "time_mean(fine) - time_mean(coarse)"
    assert facts(0, both) != facts(0.5, both)
    assert facts(0, both) == facts(0, both)
