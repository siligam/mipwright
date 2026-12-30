from datetime import timedelta
from itertools import pairwise
from typing import cast

import cftime
import dask.array
import numpy as np
import pandas as pd
import pytest
import xarray as xr
from helpers import native_data
from hypothesis import given, settings
from hypothesis import strategies as st
from hypothesis.extra.numpy import arrays

from mipwright import plugins
from mipwright.errors import MipwrightError
from mipwright.finish import finish
from mipwright.kinds import AxisKind
from mipwright.mip import compile_variable
from mipwright.recipe import Operation, parse
from mipwright.recipe.evaluate import evaluate
from mipwright.recipe.timemean import (
    _equal_steps,
    _mean_per_period,
    extreme,
    mean,
    periods,
    weighted_mean,
)

OPS = {n: cast(Operation, op) for n, op in plugins.load("mipwright.operations").items()}
KINDS = {n: cast(AxisKind, k) for n, k in plugins.load("mipwright.kinds").items()}
MONTHLY = "seaIce.siconc.tavg-u-hxy-u.mon.glb"


def run(text, data, frequency="mon"):
    recipe = parse(text, {str(v) for v in data.data_vars}, OPS)
    return evaluate(recipe, data, OPS, "out", frequency)


def daily(days=59):
    """Daily data from 1850-01-01 (59 days: January and February)."""
    return native_data(days=days)


def noleap(days=59):
    ds = native_data(days=days)
    edges = [
        cftime.DatetimeNoLeap(1850, 1, 1) + np.timedelta64(d, "D").item() for d in range(days + 1)
    ]
    edges = np.array(edges, dtype=object)
    ds = ds.assign_coords(time=edges[:-1] + np.timedelta64(12, "h").item())
    ds["time_bounds"] = (("time", "bound"), np.stack([edges[:-1], edges[1:]], axis=1))
    ds["time"].encoding = {"calendar": "noleap"}
    return ds


def test_daily_to_monthly_means_bounds_and_stamps():
    data = daily()
    out = run("time_mean(x)", data)
    x = data["x"].values
    np.testing.assert_allclose(out["out"].values, [x[:31].mean(0), x[31:59].mean(0)], rtol=1e-6)
    np.testing.assert_array_equal(
        out["time_bounds"].values.astype("datetime64[D]").astype(str),
        [["1850-01-01", "1850-02-01"], ["1850-02-01", "1850-03-01"]],
    )
    assert out["time"].values.astype("datetime64[h]").astype(str).tolist() == [
        "1850-01-16T12",
        "1850-02-15T00",
    ]
    assert out["time"].encoding["calendar"] == "standard"
    assert out["out"].attrs == {"units": "K"}
    assert {"lat", "lon", "lat_vertices", "lon_vertices"} <= set(out.variables)


def test_noleap_calendar():
    out = run("time_mean(x)", noleap())
    assert [str(t) for t in out["time_bounds"].values[:, 0]] == [
        "1850-01-01 00:00:00",
        "1850-02-01 00:00:00",
    ]
    assert out["time"].encoding["calendar"] == "noleap"


def test_the_mean_stays_lazy():
    data = daily().chunk({"time": 10})
    out = run("time_mean(x) * 100", data)
    assert isinstance(out["out"].data, dask.array.Array)


def test_steps_are_weighted_by_their_length():
    data = daily(days=31).isel(time=slice(0, 3))
    edges = np.array(
        ["1850-01-01T00", "1850-01-01T06", "1850-01-02", "1850-02-01"], "datetime64[ns]"
    )
    data["time_bounds"] = (("time", "bound"), np.stack([edges[:-1], edges[1:]], axis=1))
    data["x"] = data["x"] * 0 + np.array([[4.0], [8.0], [1.0]])
    out = run("time_mean(x)", data)
    expected = (4 * 0.25 + 8 * 0.75 + 1 * 30) / 31
    np.testing.assert_allclose(out["out"].values, expected, rtol=1e-6)


def test_a_missing_value_makes_its_period_missing():
    data = daily()
    x = data["x"].values.copy()
    x[4, 0] = np.nan  # 1850-01-05, first cell
    data["x"] = data["x"].copy(data=x)
    out = run("time_mean(x)", data)["out"].values
    assert np.isnan(out[0, 0]) and not np.isnan(out[1, 0]) and not np.isnan(out[0, 1:]).any()


def test_a_gap_is_refused_with_its_month():
    data = daily().drop_isel(time=40)
    with pytest.raises(MipwrightError, match="doesn't cover each mon") as err:
        run("time_mean(x)", data)
    assert "1850-02" in str(err.value) and "1850-01" not in str(err.value)


def test_a_partial_month_is_refused():
    with pytest.raises(MipwrightError, match="partial mon"):
        run("time_mean(x)", daily(days=40))


def test_a_step_across_a_month_edge_is_refused():
    data = daily(days=59)
    bounds = data["time_bounds"].values.copy()
    bounds[30, 1] += np.timedelta64(12, "h")  # Jan 31 reaches into Feb 1
    bounds[31, 0] += np.timedelta64(12, "h")
    data["time_bounds"] = (("time", "bound"), bounds)
    with pytest.raises(MipwrightError, match="next mon"):
        run("time_mean(x)", data)


def test_accumulated_data_is_refused():
    data = daily()
    data["x"].attrs["accumulated"] = "1h"
    with pytest.raises(MipwrightError, match="deaccumulate it first"):
        run("time_mean(x)", data)


def test_without_time_bounds_it_is_refused():
    with pytest.raises(MipwrightError, match="no time bounds"):
        run("time_mean(x)", daily().drop_vars("time_bounds"))


def test_an_unknown_frequency_is_refused():
    with pytest.raises(MipwrightError, match="can't make '1hr' values"):
        run("time_mean(x)", daily(), frequency="1hr")


def test_finishing_a_monthly_mean_from_daily_passes_the_time_checks():
    data = daily().rename(x="a_ice")
    data["a_ice"].attrs = {"units": "1"}
    spec = compile_variable(
        MONTHLY, horizontal="unstructured_xy", kinds={n: k.claims for n, k in KINDS.items()}
    )
    result = finish(run("time_mean(a_ice)", data).rename(out=spec.out_name), spec, KINDS)
    statuses = {r.name: r.status for r in result.results if r.name.startswith("time.")}
    assert statuses and set(statuses.values()) == {"pass"}, statuses
    assert result.dataset.sizes["time"] == 2


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("time_mean(x) + y", "y: outside time_mean"),
        ("time_mean(time_mean(x))", "time_mean inside time_mean"),
        ("time_mean(time_max(x))", "time_max inside time_mean"),
        ("time_max(x) - y", "y: outside time_max"),
    ],
)
def test_every_input_inside_one_time_mean(text, message):
    with pytest.raises(MipwrightError, match=message):
        parse(text, {"x", "y"}, OPS)


def test_a_field_of_the_grid_may_stand_beside_a_time_mean():
    """It has no time axis to be mixed up with that of the mean (ADR 0083)."""
    recipe = parse("time_mean(x) * area", {"x", "y", "area"}, OPS, {"area"})
    assert recipe.inputs == ("area", "x")
    with pytest.raises(MipwrightError, match="1 problem") as err:
        parse("time_mean(x) * area + y", {"x", "y", "area"}, OPS, {"area"})
    assert err.value.problems[0].startswith("y: outside time_mean")


def test_inputs_inside_time_means_are_fine():
    data = daily()
    data["y"] = data["x"] * 2
    for text in ("time_mean(x) * 100", "time_mean(x + y)", "time_mean(x) - time_mean(y)"):
        assert run(text, data).sizes["time"] == 2


def hourly(hours=48):
    """Hourly means from 1850-01-01 (48 hours: two days)."""
    ds = native_data(days=hours)
    starts = pd.date_range("1850-01-01", periods=hours + 1, freq="h").values
    ds = ds.assign_coords(time=starts[:-1] + np.timedelta64(30, "m"))
    ds["time_bounds"] = (("time", "bound"), np.stack([starts[:-1], starts[1:]], axis=1))
    ds["time"].encoding = {"calendar": "standard"}
    return ds


def test_hourly_to_daily_means():
    data = hourly()
    out = run("time_mean(x)", data, frequency="day")
    x = data["x"].values
    np.testing.assert_allclose(out["out"].values, [x[:24].mean(0), x[24:].mean(0)], rtol=1e-6)
    assert out["time"].values.astype("datetime64[h]").astype(str).tolist() == [
        "1850-01-01T12",
        "1850-01-02T12",
    ]


def test_daily_to_yearly_means():
    data = daily(days=365 + 365)  # 1850 and 1851, neither a leap year
    out = run("time_mean(x)", data, frequency="yr")
    np.testing.assert_array_equal(
        out["time_bounds"].values.astype("datetime64[D]").astype(str),
        [["1850-01-01", "1851-01-01"], ["1851-01-01", "1852-01-01"]],
    )
    assert out["time"].values.astype("datetime64[h]").astype(str).tolist() == [
        "1850-07-02T12",
        "1851-07-02T12",
    ]
    np.testing.assert_allclose(out["out"].values[0], data["x"].values[:365].mean(0), rtol=1e-6)


def test_a_plugin_operation_that_resamples_time_gets_the_periods_and_their_bounds():
    def biggest(x, periods):
        parts = [x.isel(time=s).max("time") for s in periods.steps]
        return xr.concat(parts, "time").assign_coords(time=periods.stamps)

    ops = OPS | {"biggest": Operation("biggest", biggest, lambda u: u, "max", resamples_time=True)}
    data = daily()
    out = evaluate(parse("biggest(x)", {"x"}, ops), data, ops, "out", "mon")
    x = data["x"].values
    np.testing.assert_array_equal(out["out"].values, [x[:31].max(0), x[31:59].max(0)])
    assert out["time_bounds"].shape == (2, 2)
    with pytest.raises(MipwrightError, match="y: outside biggest"):
        parse("biggest(x) + y", {"x", "y"}, ops)


def test_equal_periods_are_reshaped_and_agree_with_one_slice_per_period():
    data = hourly(hours=72)
    x = data["x"].values.copy()
    x[30, 1] = np.nan  # day 2, second cell
    data["x"] = data["x"].copy(data=x).chunk({"time": 10})  # chunks across day edges
    found = periods(data["time_bounds"], "day", "x")
    assert _equal_steps(found) == 24
    fast = mean(data["x"], found)
    assert isinstance(fast.data, dask.array.Array)
    assert len(fast.data.__dask_graph__()) < len(
        _mean_per_period(data["x"], found).data.__dask_graph__()
    )
    slow = _mean_per_period(data["x"], found)
    np.testing.assert_allclose(fast.values, slow.values, rtol=1e-6)
    assert np.isnan(fast.values[1, 1]) and np.isnan(fast.values).sum() == 1


def across_months(hours=12, noleap=False):
    """Hourly data from 1850-02-28T18:00, across the end of the month."""
    ds = native_data(days=hours)
    if noleap:
        first = cftime.DatetimeNoLeap(1850, 2, 28, 18)
        edges = np.array([first + timedelta(hours=h) for h in range(hours + 1)], dtype=object)
        half = timedelta(minutes=30)
    else:
        edges = pd.date_range("1850-02-28T18:00", periods=hours + 1, freq="h").values
        half = np.timedelta64(30, "m")
    ds = ds.assign_coords(time=edges[:-1] + half)
    ds["time_bounds"] = (("time", "bound"), np.stack([edges[:-1], edges[1:]], axis=1))
    ds["time"].encoding = {"calendar": "noleap" if noleap else "standard"}
    return ds


@pytest.mark.parametrize("calendar", ["standard", "noleap"])
@pytest.mark.parametrize(("frequency", "n"), [("3hr", 3), ("6hr", 6)])
def test_hourly_to_periods_of_hours(frequency, n, calendar):
    data = across_months(noleap=calendar == "noleap")
    out = run("time_mean(x)", data, frequency=frequency)
    want = data["x"].values.reshape(-1, n, data.sizes["cell"]).mean(axis=1)
    np.testing.assert_allclose(out["out"].values, want, rtol=1e-6)
    edges = out["time_bounds"].values
    assert str(edges[0, 0]).replace(" ", "T")[:16] == "1850-02-28T18:00"
    assert (edges[1:, 0] == edges[:-1, 1]).all() and len(edges) == 12 // n
    middle = {3: "1850-02-28T19:30", 6: "1850-02-28T21:00"}[n]
    assert str(out["time"].values[0]).replace(" ", "T")[:16] == middle


def test_periods_of_hours_start_at_midnight_and_are_whole():
    with pytest.raises(MipwrightError, match="doesn't cover each 6hr") as err:
        run("time_mean(x)", across_months().isel(time=slice(1, None)), frequency="6hr")
    assert "1850-02-28T18: steps from 1850-02-28 19:00:00" in str(err.value)


def test_the_mean_of_a_field_without_time_says_what_to_write():
    data = daily()
    data["cell_area"] = (("cell",), np.ones(4), {"units": "m2"})
    with pytest.raises(MipwrightError, match=r"like time_mean\(x \* cell_area\)") as err:
        run("time_mean(x) * time_mean(cell_area)", data)
    assert err.value.layer == "recipe"
    assert run("time_mean(x * cell_area)", data).sizes["time"] == 2


EXTREMES = [("time_max", "max"), ("time_min", "min")]


@pytest.mark.parametrize(("operation", "which"), EXTREMES)
def test_daily_to_monthly_extremes(operation, which):
    data = daily()
    values = np.random.default_rng(1).normal(280, 5, data["x"].shape).astype("float32")
    data["x"] = data["x"].copy(data=values)
    out = run(f"{operation}(x)", data)
    want = [getattr(values[:31], which)(0), getattr(values[31:], which)(0)]
    np.testing.assert_array_equal(out["out"].values, want)
    assert out["out"].dtype == "float32" and out["out"].attrs == {"units": "K"}
    same = run("time_mean(x)", data)
    xr.testing.assert_identical(out["time_bounds"], same["time_bounds"])
    assert out["time"].encoding["calendar"] == "standard"


@pytest.mark.parametrize(("operation", "which"), EXTREMES)
def test_an_extreme_is_the_same_whichever_way_it_is_computed(operation, which):
    """Hours to a day are reshaped, days to a month are sliced; both keep missing values."""
    data = hourly(hours=72)
    x = np.random.default_rng(2).normal(size=data["x"].shape)
    x[30, 1] = np.nan  # day 2, second cell
    data["x"] = data["x"].copy(data=x).chunk({"time": 10})  # chunks across day edges
    out = run(f"{operation}(x)", data, frequency="day")["out"]
    assert isinstance(out.data, dask.array.Array)
    want = getattr(x.reshape(3, 24, -1), which)(axis=1)
    np.testing.assert_array_equal(out.values, want)
    assert np.isnan(out.values[1, 1]) and np.isnan(out.values).sum() == 1


def test_a_missing_step_makes_the_monthly_maximum_missing():
    data = daily()
    x = data["x"].values.copy()
    x[4, 0] = np.nan
    data["x"] = data["x"].copy(data=x).chunk({"time": 7})
    assert np.isnan(run("time_max(x)", data)["out"].values).tolist()[0] == [True, *[False] * 3]


def test_extremes_refuse_what_a_mean_refuses_in_their_own_name():
    data = daily()
    with pytest.raises(MipwrightError, match=r"time_max\(x\): the input doesn't cover each mon"):
        run("time_max(x)", data.drop_isel(time=40))
    with pytest.raises(MipwrightError, match=r"time_min\(x\): .* don't make a time minimum"):
        run("time_min(x)", data.drop_vars("time_bounds"))
    data["cell_area"] = (("cell",), np.ones(4), {"units": "m2"})
    with pytest.raises(MipwrightError, match=r"like time_max\(x \* cell_area\)"):
        run("time_max(x) * time_max(cell_area)", data)
    data["x"].attrs["accumulated"] = "1h"
    with pytest.raises(MipwrightError, match=r"time_max\(x\): .*deaccumulate it first"):
        extreme(data["x"], periods(data["time_bounds"], "mon", "x", "time_max"), "max")


def ice(days=59):
    """Daily speed ``u`` and ice fraction ``a``; no speed where there is no ice, as in FESOM."""
    data = daily(days)
    rng = np.random.default_rng(3)
    a = rng.uniform(0.1, 1, data["x"].shape)
    a[5:20, 0] = 0  # half of January without ice in the first cell
    a[:31, 1] = 0  # all of January in the second
    u = np.where(a > 0, rng.normal(size=a.shape), np.nan)
    data["u"] = data["x"].copy(data=u.astype("float32")).assign_attrs(units="m s-1")
    data["a"] = data["x"].copy(data=a.astype("float32")).assign_attrs(units="1")
    return data


def test_a_weighted_mean_counts_each_day_by_its_ice():
    data = ice().chunk({"time": 10})
    result = run("weighted_time_mean(u, a)", data)
    out = result["out"]
    assert isinstance(out.data, dask.array.Array)
    assert out.attrs == {"units": "m s-1"}
    u, a = data["u"].values.astype("float64"), data["a"].values.astype("float64")
    for month, days in enumerate((slice(0, 31), slice(31, 59))):
        for cell in range(4):
            there = a[days, cell] > 0
            if there.any():
                want = np.average(u[days, cell][there], weights=a[days, cell][there])
                np.testing.assert_allclose(out.values[month, cell], want, rtol=1e-6)
    assert np.isnan(out.values).tolist() == [[False, True, False, False], [False] * 4]
    assert np.isnan(run("time_mean(u)", data)["out"].values[0, 0])  # why it is needed
    same = run("time_mean(a)", data)
    xr.testing.assert_identical(result["time_bounds"], same["time_bounds"])


def test_a_weighted_mean_is_the_quotient_of_two_means_where_nothing_is_missing():
    data = ice()
    data["u"] = data["u"].fillna(0)
    ours = run("weighted_time_mean(u, a)", data)["out"]
    np.testing.assert_allclose(ours, run("time_mean(u * a) / time_mean(a)", data)["out"], rtol=1e-5)


def test_a_weighted_mean_ignores_what_x_is_where_the_weight_is_0():
    data = ice()
    want = run("weighted_time_mean(u, a)", data)["out"].values
    for filler in (1e30, np.inf):
        data["u"] = data["u"].where(data["a"] > 0, filler)
        np.testing.assert_array_equal(run("weighted_time_mean(u, a)", data)["out"].values, want)


@pytest.mark.parametrize(("name", "value"), [("u", np.nan), ("a", np.nan), ("a", -0.1)])
def test_a_weighted_mean_is_missing_where_a_step_that_counts_is_not_known(name, value):
    data = ice()
    values = data[name].values.copy()
    values[2, 3] = value
    data[name] = data[name].copy(data=values)
    out = run("weighted_time_mean(u, a)", data)["out"].values
    assert np.isnan(out[:, 3]).tolist() == [True, False] and not np.isnan(out[:, 2]).any()


def test_a_weighted_mean_counts_the_length_of_the_steps_too():
    data = daily(days=31).isel(time=slice(0, 2))
    edges = np.array(["1850-01-01", "1850-01-02", "1850-02-01"], "datetime64[ns]")
    data["time_bounds"] = (("time", "bound"), np.stack([edges[:-1], edges[1:]], axis=1))
    data["a"] = data["x"] * 0 + np.array([[3.0], [1.0]])
    data["x"] = data["x"] * 0 + np.array([[4.0], [8.0]])
    out = run("weighted_time_mean(x, a)", data)["out"].values
    np.testing.assert_allclose(out, (4 * 3 * 1 + 8 * 1 * 30) / (3 * 1 + 1 * 30), rtol=1e-6)


def test_a_weighted_mean_is_the_same_whichever_way_it_is_computed():
    """Hours to a day are reshaped, days to a month are sliced."""
    data = hourly(hours=72)
    a = np.random.default_rng(4).uniform(size=data["x"].shape)
    a[30:40, 1] = 0
    data["a"] = data["x"].copy(data=a)
    data["x"] = data["x"].where(data["a"] > 0)
    out = run("weighted_time_mean(x, a)", data.chunk({"time": 10}), frequency="day")["out"].values
    x = np.nan_to_num(data["x"].values)
    want = (x * a).reshape(3, 24, -1).sum(1) / a.reshape(3, 24, -1).sum(1)
    np.testing.assert_allclose(out, want, rtol=1e-6)


def test_a_weight_can_have_fewer_dimensions_but_not_more():
    data = ice()
    data["layers"] = xr.concat([data["u"], data["u"] * 2], "layer").transpose("time", ...)
    data["layers"].attrs = {"units": "m s-1"}
    found = periods(data["time_bounds"], "mon", "u")
    out = weighted_mean(data["layers"], data["a"], found)
    assert out.dims == data["layers"].dims
    np.testing.assert_allclose(out.isel(layer=1), 2 * out.isel(layer=0))
    with pytest.raises(MipwrightError, match="dimension the field doesn't: layer"):
        weighted_mean(data["u"], data["layers"], found)


def test_what_a_weighted_mean_refuses():
    data = ice()
    with pytest.raises(MipwrightError, match="a day with a single input step"):
        run("weighted_time_mean(u, a)", data, frequency="day")
    with pytest.raises(
        MipwrightError, match=r"weighted_time_mean\(a, u\): .*doesn't cover each mon"
    ):
        run("weighted_time_mean(u, a)", data.drop_isel(time=40))
    with pytest.raises(MipwrightError, match="takes 2 inputs, got 1"):
        run("weighted_time_mean(u)", data)
    with pytest.raises(MipwrightError, match="keyword values must be numbers or text"):
        run("weighted_time_mean(u, weight=a)", data)
    data["cell_area"] = (("cell",), np.ones(4), {"units": "m2"})
    with pytest.raises(MipwrightError, match="the weight has no time axis"):
        run("weighted_time_mean(u, cell_area)", data)
    data["a"].attrs["accumulated"] = "1h"
    with pytest.raises(MipwrightError, match="deaccumulate it first"):
        run("weighted_time_mean(u, a)", data)


# Rules that hold for any input. Hypothesis makes up the data.

ANY_INPUT = settings(max_examples=50, deadline=None)  # no deadline: other workers slow a test down


def numbers(low, high):
    return st.floats(low, high, width=32, allow_subnormal=False)


@st.composite
def uneven_steps(draw):
    """A field ``x`` and a weight ``a`` over one to three days or months, each cut into two to five
    steps of any length, and the frequency of these periods. In either calendar."""
    frequency = draw(st.sampled_from(["day", "mon"]))
    count = draw(st.integers(1, 3))
    year, month = draw(st.integers(1850, 1852)), draw(st.integers(1, 12))
    calendar = draw(st.sampled_from(["standard", "noleap"]))
    if frequency == "day":
        first = cftime.datetime(year, month, 1, calendar=calendar)
        starts = [first + timedelta(days=d) for d in range(count + 1)]
    else:
        months = [year * 12 + month - 1 + m for m in range(count + 1)]
        starts = [cftime.datetime(m // 12, m % 12 + 1, 1, calendar=calendar) for m in months]
    edges = []
    for start, end in pairwise(starts):
        hours = (end - start) // timedelta(hours=1)
        cuts = draw(st.sets(st.integers(1, hours - 1), min_size=1, max_size=4))
        edges += [start, *(start + timedelta(hours=h) for h in sorted(cuts))]
    edges = np.array([*edges, starts[-1]], dtype=object)
    if calendar == "standard":
        edges = np.array([t.isoformat() for t in edges], dtype="datetime64[ns]")
    shape = (len(edges) - 1, 2)
    ds = native_data(cells=2, days=shape[0])
    ds = ds.assign_coords(time=edges[:-1] + (edges[1:] - edges[:-1]) / 2)
    ds["time_bounds"] = (("time", "bound"), np.stack([edges[:-1], edges[1:]], axis=1))
    ds["time"].encoding = {"calendar": calendar}
    ds["x"] = ds["x"].copy(data=draw(arrays("float32", shape, elements=numbers(-1e6, 1e6))))
    weight = draw(arrays("float32", shape, elements=st.just(0.0) | numbers(0.0009765625, 1)))
    ds["a"] = ds["x"].copy(data=weight).assign_attrs(units="1")
    return ds, frequency


@ANY_INPUT
@given(uneven_steps())
def test_a_mean_lies_between_the_lowest_and_the_highest_value(made):
    data, frequency = made
    out = run("time_mean(x)", data, frequency)["out"].values
    low = run("time_min(x)", data, frequency)["out"].values
    high = run("time_max(x)", data, frequency)["out"].values
    rounding = 1e-6 * np.maximum(abs(low), abs(high))
    assert (low - rounding <= out).all() and (out <= high + rounding).all()


@ANY_INPUT
@given(uneven_steps())
def test_a_weighted_mean_lies_between_the_values_that_count(made):
    """Those where the weight isn't 0. Without any, the period is missing."""
    data, frequency = made
    out = run("weighted_time_mean(x, a)", data, frequency)["out"].values
    x, a = data["x"].values.astype("float64"), data["a"].values
    found = periods(data["time_bounds"], frequency, "x")
    for period, steps in enumerate(found.steps):
        for cell in range(2):
            counts = x[steps, cell][a[steps, cell] > 0]
            if not counts.size:
                assert np.isnan(out[period, cell])
                continue
            rounding = 1e-6 * abs(counts).max()
            assert counts.min() - rounding <= out[period, cell] <= counts.max() + rounding


@pytest.mark.parametrize(
    "text", ["time_mean(x)", "weighted_time_mean(x, a)", "time_max(x)", "time_min(x)"]
)
@ANY_INPUT
@given(made=uneven_steps(), draw=st.data())
def test_chunks_dont_change_the_result(text, made, draw):
    data, frequency = made
    steps = data.sizes["time"]
    cuts = draw.draw(st.sets(st.integers(1, steps - 1)), label="chunks start at")
    chunks = tuple(int(n) for n in np.diff([0, *sorted(cuts), steps]))
    whole = run(text, data, frequency)
    chunked = run(text, data.chunk({"time": chunks}), frequency)
    assert isinstance(chunked["out"].data, dask.array.Array)
    rounding = 1e-6 * float(abs(data["x"]).max())  # a sum in another order
    np.testing.assert_allclose(chunked["out"].values, whole["out"].values, rtol=0, atol=rounding)
    xr.testing.assert_identical(chunked["time_bounds"], whole["time_bounds"])
