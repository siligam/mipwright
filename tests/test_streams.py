"""The run's recipe stage chooses the stream each variable is read from, and the time stage
checks its declared frequency against the time steps read (ADR 0020)."""

from dataclasses import replace
from types import SimpleNamespace
from typing import cast

import cftime
import numpy as np
import pytest
import xarray as xr
from helpers import canonical_data, native_data

from mipwright.errors import MipwrightError
from mipwright.kinds.time import STEP_DAYS
from mipwright.model import FREQUENCIES, ModelDescription
from mipwright.spec import VariableSpec
from mipwright.stages import Needs, Plugins, check_frequency, check_steps, needs


class Unused:
    name = "r"

    def read(self, files, variables, geometry):  # pragma: no cover - never called
        raise AssertionError


MODEL = ModelDescription.from_mapping(
    {
        "name": "m",
        "calendar": "standard",
        "reader": "r",
        "grids": {
            "g": {
                "provider": "in_file",
                "layout": "unstructured",
                "label": "g1",
                "nominal_resolution": "100 km",
            }
        },
        "streams": {
            "mon": {"grid": "g", "files": "{variable}.{year}.nc", "frequency": "mon"},
            "day": {"grid": "g", "files": "{variable}_day.{year}.nc", "frequency": "day"},
        },
        "variables": {"NPPn": {"streams": ["mon", "day"]}, "NPPd": {"streams": ["mon", "day"]}},
    }
)
FOUND = replace(Plugins.installed(), readers={"r": Unused()})
DAILY = "ocnBgchem.intpp.tavg-u-hxy-sea.day.glb"
YEARLY = "ocnBgchem.intpp.tavg-u-hxy-sea.yr.glb"


def test_the_output_frequency_chooses_and_the_choice_is_said():
    need = needs({DAILY: "NPPn + NPPd"}, MODEL, FOUND, DAILY)
    assert [(v.name, v.stream, v.files) for v in need.variables] == [
        ("NPPd", "day", "NPPd_day.{year}.nc"),
        ("NPPn", "day", "NPPn_day.{year}.nc"),
    ]
    assert dict(need.streams) == {
        "NPPd": "day (the output's frequency)",
        "NPPn": "day (the output's frequency)",
    }


def test_every_input_without_a_stream_is_named_at_once():
    with pytest.raises(MipwrightError) as err:
        needs({YEARLY: "NPPn + NPPd"}, MODEL, FOUND, YEARLY)
    assert err.value.layer == "recipe"
    assert [p.split(":")[0] for p in err.value.problems] == ["NPPd", "NPPn"]


def test_a_recipe_names_the_stream():
    need = needs({YEARLY: "`NPPn@mon` + `NPPd@mon`"}, MODEL, FOUND, YEARLY)
    assert {v.name: v.in_file for v in need.variables} == {"NPPd@mon": "NPPd", "NPPn@mon": "NPPn"}
    assert dict(need.streams)["NPPn@mon"] == "mon (named in the recipe)"


def inputs(ds):
    return ds.rename({"x": "NPPn"}).assign(NPPd=lambda d: d["NPPn"])


def test_every_declared_frequency_has_a_step_length():
    assert set(FREQUENCIES) == set(STEP_DAYS)


def test_daily_steps_fit_a_daily_stream_and_the_fit_is_said():
    need = needs({DAILY: "NPPn + NPPd"}, MODEL, FOUND, DAILY)
    steps = check_steps(need, inputs(native_data()))
    assert steps["NPPn"] == "day (stream day, time bounds)"


def test_monthly_steps_in_a_daily_stream_are_refused_naming_each_input():
    need = needs({DAILY: "NPPn + NPPd"}, MODEL, FOUND, DAILY)
    with pytest.raises(MipwrightError) as err:
        check_steps(need, inputs(canonical_data(months=3)))
    assert err.value.layer == "model"
    assert "time bounds" in str(err.value)
    assert err.value.problems[1] == (
        "NPPn: stream day is day (1 day), 3 of 3 steps are not (28, 31 days)"
    )


@pytest.mark.parametrize(("calendar", "fits"), [("360_day", True), ("noleap", False)])
def test_a_year_of_360_days_fits_only_the_360_day_calendar(calendar, fits):
    year = SimpleNamespace(name="x", frequency="yr", stream="yearly")
    need = cast(Needs, SimpleNamespace(branded="b", variables=(year,)))
    edges = xr.date_range("1850-01-01", periods=3, freq="360D", calendar=calendar, use_cftime=True)
    data = xr.Dataset(
        {
            "x": ("time", np.zeros(2), {"units": "K"}),
            "time_bounds": (("time", "bound"), np.stack([edges[:-1], edges[1:]], axis=1)),
        },
        coords={"time": edges[:-1] + (edges[1] - edges[0]) / 2},
    )
    data["time"].encoding["calendar"] = calendar
    if fits:
        assert check_steps(need, data) == {"x": "yr (stream yearly, time bounds)"}
    else:
        with pytest.raises(MipwrightError, match="2 of 2 steps are not \\(360 days\\)"):
            check_steps(need, data)


@pytest.mark.parametrize(
    ("frequency", "first", "after", "says"),
    [
        ("mon", (2000, 2, 1), (2000, 3, 2), "mon \\(28, 30 or 31 days\\), 1 of 1 .* \\(29 days\\)"),
        (
            "yr",
            (2000, 1, 1),
            (2001, 1, 2),
            "yr \\(365 days\\), 1 of 1 steps are not \\(366 days\\)",
        ),
        ("dec", (2000, 1, 1), (2010, 1, 4), "dec \\(3650 days\\), 1 of 1 .* \\(3653 days\\)"),
    ],
)
@pytest.mark.parametrize("calendar", ["noleap", "365_day"])
def test_steps_with_a_leap_day_do_not_fit_a_calendar_without(
    frequency, first, after, says, calendar
):
    step = SimpleNamespace(name="x", frequency=frequency, stream="s")
    need = cast(Needs, SimpleNamespace(branded="b", variables=(step,)))
    edges = np.array([[cftime.DatetimeNoLeap(*first), cftime.DatetimeNoLeap(*after)]])
    data = xr.Dataset(
        {"x": ("time", np.zeros(1), {"units": "K"}), "time_bounds": (("time", "bound"), edges)},
        coords={"time": edges[:, 0]},
    )
    data["time"].encoding["calendar"] = calendar
    with pytest.raises(MipwrightError, match=says):
        check_steps(need, data)


def test_stamps_29_days_apart_fit_a_calendar_without_leap_years():
    """January 30th and February 28th: only bounds say how long a month is."""
    step = SimpleNamespace(name="x", frequency="mon", stream="s")
    need = cast(Needs, SimpleNamespace(branded="b", variables=(step,)))
    stamps = np.array([cftime.DatetimeNoLeap(2000, 1, 30), cftime.DatetimeNoLeap(2000, 2, 28)])
    data = xr.Dataset({"x": ("time", np.zeros(2), {"units": "K"})}, coords={"time": stamps})
    data["time"].encoding["calendar"] = "noleap"
    assert check_steps(need, data) == {"x": "mon (stream s, time spacing)"}


def test_without_bounds_the_spacing_is_measured():
    need = needs({YEARLY: "`NPPn@mon` + `NPPd@mon`"}, MODEL, FOUND, YEARLY)
    data = inputs(canonical_data(months=4, bounds=False))
    data = data.rename({"NPPn": "NPPn@mon", "NPPd": "NPPd@mon"})
    assert check_steps(need, data)["NPPn@mon"] == "mon (stream mon, time spacing)"


def test_one_time_without_bounds_cannot_be_measured_and_passes():
    need = needs({DAILY: "NPPn + NPPd"}, MODEL, FOUND, DAILY)
    data = inputs(canonical_data(months=1, bounds=False))
    assert check_steps(need, data)["NPPd"] == "day (stream day; one time, not measured)"


MONTHLY = "ocnBgchem.intpp.tavg-u-hxy-sea.mon.glb"
DAY_FOR_MON = "`NPPn@day` + `NPPd@day`"


def named(ds):
    return inputs(ds).rename({"NPPn": "NPPn@day", "NPPd": "NPPd@day"})


def output(frequency, cell_methods="area: mean where sea time: mean"):
    return VariableSpec("intpp", "intpp", "mol m-2 s-1", None, cell_methods, frequency, axes=())


def test_a_finer_stream_for_a_coarser_output_is_refused_with_the_time_mean_to_write():
    need = needs({MONTHLY: DAY_FOR_MON}, MODEL, FOUND, MONTHLY)
    with pytest.raises(MipwrightError) as err:
        check_frequency(FOUND, need, named(native_data()), output("mon"))
    assert err.value.layer == "recipe"
    assert err.value.message.endswith(f"time_mean({DAY_FOR_MON})")
    assert err.value.problems == ("NPPd@day: stream day is day", "NPPn@day: stream day is day")


def test_with_time_mean_a_finer_stream_is_fine():
    recipe = f"time_mean({DAY_FOR_MON})"
    need = needs({MONTHLY: recipe}, MODEL, FOUND, MONTHLY)
    check_frequency(FOUND, need, named(native_data()), output("mon"))


def test_a_coarser_stream_cannot_make_the_output():
    recipe = "`NPPn@mon` + `NPPd@mon`"
    need = needs({DAILY: recipe}, MODEL, FOUND, DAILY)
    data = inputs(canonical_data(months=3)).rename({"NPPn": "NPPn@mon", "NPPd": "NPPd@mon"})
    with pytest.raises(MipwrightError, match="less often and can't make it"):
        check_frequency(FOUND, need, data, output("day"))


def test_the_output_frequency_matching_passes():
    need = needs({DAILY: "NPPn + NPPd"}, MODEL, FOUND, DAILY)
    check_frequency(FOUND, need, inputs(native_data()), output("day"))


RIGHT = {"mean": "time_mean", "maximum": "time_max", "minimum": "time_min"}


@pytest.mark.parametrize("method", RIGHT)
@pytest.mark.parametrize("operation", RIGHT.values())
def test_only_the_operation_that_makes_the_output_is_used(operation, method):
    spec = output("mon", f"area: mean where sea time: {method}")
    need = needs({MONTHLY: f"{operation}({DAY_FOR_MON})"}, MODEL, FOUND, MONTHLY)
    if operation == RIGHT[method]:
        check_frequency(FOUND, need, named(native_data()), spec)
        return
    with pytest.raises(MipwrightError) as err:
        check_frequency(FOUND, need, named(native_data()), spec)
    assert err.value.message.endswith(f"{operation} can't make it; use {RIGHT[method]}")


@pytest.mark.parametrize("method", ["maximum", "minimum"])
def test_an_extreme_from_a_finer_stream_is_advised(method):
    spec = output("mon", f"area: mean where sea time: {method}")
    need = needs({MONTHLY: DAY_FOR_MON}, MODEL, FOUND, MONTHLY)
    with pytest.raises(MipwrightError) as err:
        check_frequency(FOUND, need, named(native_data()), spec)
    advised = f"take the {method} in the recipe: {RIGHT[method]}({DAY_FOR_MON})"
    assert err.value.message.endswith(advised)


@pytest.mark.parametrize("operation", RIGHT.values())
def test_nothing_makes_a_snapshot_from_a_finer_stream(operation):
    method = "point"
    spec = output("mon", f"area: mean where sea time: {method}")
    need = needs({MONTHLY: f"{operation}({DAY_FOR_MON})"}, MODEL, FOUND, MONTHLY)
    with pytest.raises(MipwrightError, match=f"is a time {method} .* {operation} can't make it"):
        check_frequency(FOUND, need, named(native_data()), spec)
    need = needs({MONTHLY: DAY_FOR_MON}, MODEL, FOUND, MONTHLY)
    with pytest.raises(MipwrightError) as err:
        check_frequency(FOUND, need, named(native_data()), spec)
    assert err.value.message.endswith(f"read a mon stream of time method {method}")
    assert "time_m" not in err.value.message
    assert err.value.problems == ("NPPd@day: stream day is day", "NPPn@day: stream day is day")


def test_a_mean_over_days_of_daily_maxima_may_be_averaged():
    spec = output("mon", "area: mean time: maximum within days time: mean over days")
    need = needs({MONTHLY: f"time_mean({DAY_FOR_MON})"}, MODEL, FOUND, MONTHLY)
    check_frequency(FOUND, need, named(native_data()), spec)
