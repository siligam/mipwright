"""A warning where an operation that is not linear gets averages (ADR 0030)."""

from dataclasses import replace
from types import SimpleNamespace
from typing import cast

import numpy as np
import pandas as pd
import pytest
import xarray as xr

from mipwright.recipe import non_linear_uses, parse
from mipwright.recipe.evaluate import evaluate
from mipwright.stages import Needs, Plugins, averaging_order
from mipwright.timemethod import Method

FOUND = Plugins.installed()
SPEED = "wind_speed(u, v)"
INSIDE = "wind_speed(time_mean(u), time_mean(v))"


def wind(freq: str, periods: int) -> xr.Dataset:
    """5 m/s, turning round from one step to the next."""
    edges = pd.date_range("1850-01-01", periods=periods + 1, freq=freq).values
    turn = np.where(np.arange(periods) % 2, -1.0, 1.0)
    return xr.Dataset(
        {
            "u": ("time", 3 * turn, {"units": "m s-1"}),
            "v": ("time", 4 * turn, {"units": "m s-1"}),
            "time_bounds": (("time", "bound"), np.stack([edges[:-1], edges[1:]], axis=1)),
        },
        coords={"time": edges[:-1] + (edges[1:] - edges[:-1]) / 2},
    )


def warned(text, data, method="mean", time_step=None):
    recipe = parse(text, {"u", "v"}, FOUND.operations)
    methods = {n: Method(method, "file") for n in recipe.inputs}
    need = cast(Needs, SimpleNamespace(recipe=recipe))
    steps = dict.fromkeys(recipe.inputs, time_step) if time_step else {}
    return averaging_order(FOUND, need, data, methods, steps)


HOURLY, DAILY, MONTHLY = wind("h", 48), wind("D", 4), wind("MS", 3)


def test_the_order_changes_the_result():
    days = wind("D", 28 + 31).isel(time=slice(31))  # January
    for text, speed in ((f"time_mean({SPEED})", 5.0), (INSIDE, 5 / 31)):
        recipe = parse(text, {"u", "v"}, FOUND.operations)
        out = evaluate(recipe, days, FOUND.operations, "out", "mon")["out"]
        np.testing.assert_allclose(out.values, speed)


def test_a_mean_inside_is_seen_in_the_recipe():
    assert warned(INSIDE, HOURLY) == (
        "wind_speed: the recipe averages u, v before wind_speed, which is not linear, so the "
        "result is not the mean of wind_speed; average last: time_mean(wind_speed(...))",
    )


@pytest.mark.parametrize(
    "text",
    [
        f"scale({INSIDE}, factor=2.0)",
        f"-{INSIDE} / 2",
        "wind_speed(scale(time_mean(u), factor=2.0), time_mean(v) + 1)",
    ],
)
def test_a_mean_inside_is_seen_at_any_depth(text):
    (warning,) = warned(text, HOURLY)
    assert "averages u, v before wind_speed" in warning


def test_inputs_that_are_long_means_already():
    assert warned(SPEED, MONTHLY) == (
        "wind_speed: in the files, each value of u, v is a time mean over 28 to 31 days; "
        "wind_speed is not linear, so the result is not the time mean of wind_speed; if the model "
        "has means over an hour or less, average last: time_mean(wind_speed(...))",
    )
    (daily,) = warned(f"time_mean({SPEED})", DAILY)
    assert "over 1 day;" in daily
    (three,) = warned(f"time_mean({SPEED})", wind("3h", 8))
    assert "over 3 hours;" in three


def test_both_at_once_are_both_said():
    assert len(warned(INSIDE, DAILY)) == 2


def test_daily_maxima_are_not_told_to_average():
    (warning,) = warned(SPEED, DAILY, "maximum")
    assert "a time maximum over 1 day" in warning and "time_mean" not in warning


@pytest.mark.parametrize("text", [SPEED, f"time_mean({SPEED})", f"time_mean({SPEED} * 2)"])
def test_single_steps_are_fine(text):
    assert warned(text, HOURLY) == ()
    assert warned(text, wind("30min", 48)) == ()


def test_the_models_time_step_counts_where_the_stream_says_it():
    """ADR 0058: instead of the hour that is taken for a single step otherwise."""
    assert warned(SPEED, HOURLY, time_step="1h") == ()
    assert warned(SPEED, wind("3h", 8), time_step="3h") == ()
    (warning,) = warned(SPEED, HOURLY, time_step="15min")
    assert "each value of u, v is a time mean over 1 hour;" in warning
    assert "if the model has means over a single time step (15min), average last" in warning


def test_snapshots_are_fine_at_any_frequency():
    assert warned(SPEED, wind("3h", 8).drop_vars("time_bounds"), "point") == ()


def test_linear_recipes_are_fine():
    for text in ("time_mean(u) + time_mean(v)", "scale(time_mean(u), factor=2.0)", "u + v"):
        assert warned(text, MONTHLY) == ()


def test_inputs_without_time_are_no_averages():
    recipe = parse(SPEED, {"u", "v"}, FOUND.operations)
    need = cast(Needs, SimpleNamespace(recipe=recipe))
    assert averaging_order(FOUND, need, MONTHLY, {}) == ()


def test_an_operation_is_taken_for_linear_until_it_says_otherwise():
    assert [n for n, op in sorted(FOUND.operations.items()) if not op.linear] == [
        "at_least",
        "relative_humidity",
        "specific_humidity",
        "through_openings",
        "weighted_depth_mean",
        "wind_speed",
    ]
    silent = dict(FOUND.operations)
    silent["wind_speed"] = replace(silent["wind_speed"], linear=True)
    assert non_linear_uses(parse(INSIDE, {"u", "v"}, silent), silent) == ()


def test_a_maximum_taken_too_early_is_told_to_take_it_last():
    (warning,) = warned("wind_speed(time_max(u), time_max(v))", HOURLY, "maximum")
    assert warning == (
        "wind_speed: the recipe takes the time maximum of u, v before wind_speed, which is not "
        "linear, so the result is not the time maximum of wind_speed; take it last: "
        "time_max(wind_speed(...))"
    )
