"""``take_snapshots``: the snapshots of the output, from more frequent ones (ADR 0094)."""

import cftime
import dask.array
import numpy as np
import pytest
import xarray as xr

from mipwright.errors import MipwrightError
from mipwright.recipe import non_linear_uses, parse
from mipwright.recipe.evaluate import evaluate
from mipwright.recipe.operations import BUILTIN as OPS


def hourly(first="1850-01-01T01", steps=48, every=1):
    """Snapshots whose value is the number of hours since 1850 began."""
    begin = np.datetime64(first, "h")
    time = begin + every * np.arange(steps)
    hours = (time - np.datetime64("1850-01-01T00", "h")).astype(float)
    ds = xr.Dataset(
        {"u": (("time", "cell"), hours[:, None] + [0.0, 0.5], {"units": "m s-1"})},
        coords={
            "time": time.astype("datetime64[ns]"),
            "lat": ("cell", [-10.0, 10.0]),
            "lon": ("cell", [0.0, 180.0]),
        },
    )
    ds["v"] = -ds["u"]
    ds["v"].attrs = {"units": "m s-1"}
    ds["time"].encoding = {"calendar": "standard", "units": "days since 1850-01-01"}
    return ds


def taken(data, frequency="6hr", text="take_snapshots(u)"):
    return evaluate(parse(text, {"u", "v"}, OPS), data, OPS, "ua", frequency)


@pytest.mark.parametrize(("frequency", "hours"), [("3hr", 3), ("6hr", 6), ("1hr", 1)])
@pytest.mark.parametrize("chunks", [None, {"time": 5}])
def test_each_value_and_its_time_are_those_of_the_snapshot(frequency, hours, chunks):
    data = hourly()
    out = taken(data.chunk(chunks) if chunks else data, frequency)
    want = np.arange(hours, 49, hours)
    np.testing.assert_array_equal(out["ua"].values[:, 0], want)
    time = np.datetime64("1850-01-01T00", "h") + want
    np.testing.assert_array_equal(out["time"].values.astype("datetime64[h]"), time)
    assert "time_bounds" not in out
    assert out["time"].encoding["calendar"] == "standard"
    assert out["ua"].attrs == {"units": "m s-1"}
    assert isinstance(out["ua"].data, dask.array.Array) == bool(chunks)


def test_a_missing_value_stays_and_others_are_not_touched():
    data = hourly()
    data["u"][5, 0] = np.nan  # 06:00
    data["u"][6] = np.nan  # 07:00 is not taken
    got = taken(data)["ua"].values
    assert np.isnan(got[0]).tolist() == [True, False] and not np.isnan(got[1:]).any()


def test_other_calendars():
    data = hourly(steps=24)
    start = cftime.Datetime360Day(1850, 2, 30, 1)
    times = np.array([start + np.timedelta64(h, "h").item() for h in range(24)], dtype=object)
    data = data.assign_coords(time=times)
    assert [str(t) for t in taken(data)["time"].values] == [
        "1850-02-30 06:00:00",
        "1850-02-30 12:00:00",
        "1850-02-30 18:00:00",
        "1850-03-01 00:00:00",
    ]


def test_a_snapshot_that_is_not_there_is_refused():
    data = hourly().isel(time=[*range(11), *range(12, 48)])  # without 12:00
    with pytest.raises(MipwrightError, match="not all there, one every 6 h") as err:
        taken(data)
    assert err.value.problems == ("1850-01-01 06:00:00 to 1850-01-01 18:00:00",)
    taken(hourly().isel(time=[*range(12), *range(13, 48)]))  # 13:00 isn't taken anyway


@pytest.mark.parametrize(
    ("data", "frequency", "said"),
    [
        (hourly(every=6, first="1850-01-01T06"), "3hr", "not all there, one every 3 h"),
        (hourly(every=6, first="1850-01-01T03"), "6hr", "no snapshot is at midnight"),
        (hourly(), "mon", "can't pick snapshots for 'mon'"),
        (hourly(), None, "no output frequency"),
    ],
)
def test_what_has_no_such_snapshots_is_refused(data, frequency, said):
    with pytest.raises(MipwrightError, match=said) as err:
        taken(data, frequency)
    assert err.value.layer == "recipe"


def test_half_past_is_not_the_hour():
    data = hourly()
    data = data.assign_coords(time=data["time"] + np.timedelta64(30, "m"))
    with pytest.raises(MipwrightError, match="no snapshot is at midnight"):
        taken(data)


def test_means_are_refused():
    data = hourly()
    time = data["time"].values
    hour = np.timedelta64(1, "h")
    data["time_bounds"] = (("time", "bound"), np.stack([time - hour, time], axis=1))
    with pytest.raises(MipwrightError, match="has time bounds"):
        taken(data)


def test_every_input_is_inside_and_the_order_with_wind_speed_does_not_matter():
    with pytest.raises(MipwrightError, match="v: outside take_snapshots"):
        parse("take_snapshots(u) + v", {"u", "v"}, OPS)
    texts = (
        "take_snapshots(wind_speed(u, v))",
        "wind_speed(take_snapshots(u), take_snapshots(v))",
    )
    first, second = (taken(hourly(), text=text)["ua"].values for text in texts)
    np.testing.assert_array_equal(first, second)
    for text in texts:
        assert all(not u.averaged for u in non_linear_uses(parse(text, {"u", "v"}, OPS), OPS))
