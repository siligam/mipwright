"""The years stage cuts the data to the run's span: ``input.years`` and ``input.months``."""

from types import SimpleNamespace
from typing import Any, cast

import numpy as np
import pandas as pd
import pytest
import xarray as xr
from helpers import canonical_data

from mipwright.errors import MipwrightError
from mipwright.runfile import RunFile
from mipwright.stages import Needs, check_years, cut_to_run, find_files, start_assumption


def need_of(frequency: str, *inputs: str) -> Needs:
    """What the years stage asks of the needs of an output with this ``frequency``, whose inputs
    have the same, or those of ``inputs``."""
    return cast(
        Needs,
        SimpleNamespace(
            branded=f"atmos.x.tpt-u-hxy-u.{frequency}.glb",
            variables=tuple(SimpleNamespace(frequency=f) for f in inputs or (frequency,)),
            step_before=False,
        ),
    )


NEED = need_of("mon")


def run_over(years, months=(1, 12)):
    return cast(RunFile, SimpleNamespace(years=years, months=months))


def months_of(ds):
    return [(t.year, t.month) for t in pd.DatetimeIndex(ds["time"].values)]


@pytest.mark.parametrize("bounds", [True, False])
def test_years_beyond_the_run_are_cut(bounds):
    data = canonical_data(months=36, bounds=bounds)  # 1850-1852
    cut = check_years(run_over((1851, 1851)), NEED, data)
    assert months_of(cut) == [(1851, m) for m in range(1, 13)]
    if bounds:
        assert str(cut["time_bounds"].values[0, 0])[:10] == "1851-01-01"
        assert str(cut["time_bounds"].values[-1, 1])[:10] == "1852-01-01"


@pytest.mark.parametrize("bounds", [True, False])
def test_input_months_cut_the_first_and_last_year(bounds):
    data = canonical_data(months=24, bounds=bounds)  # 1850-1851
    cut = check_years(run_over((1850, 1851), (3, 5)), NEED, data)
    assert months_of(cut)[0] == (1850, 3) and months_of(cut)[-1] == (1851, 5)
    assert cut.sizes["time"] == 15


def test_a_stamp_at_the_end_of_its_interval_stays():
    # ICON stamps a monthly mean at its end: December 1850 at 1851-01-01. The bounds decide.
    data = canonical_data(months=24)
    data = data.assign_coords(time=data["time_bounds"].values[:, 1])
    cut = cut_to_run(run_over((1850, 1850)), NEED, data)
    assert cut.sizes["time"] == 12
    assert str(cut["time"].values[-1])[:10] == "1851-01-01"


def test_nothing_to_cut_is_the_data_itself():
    data = canonical_data(months=12)
    assert check_years(run_over((1850, 1850)), NEED, data) is data


def test_no_time_axis_nothing_to_cut():
    data = canonical_data(months=12).isel(time=0, drop=True).drop_vars("time_bounds")
    assert cut_to_run(run_over((1850, 1850)), NEED, data) is data


def test_a_step_reaching_across_the_end_is_cut():
    # one 'interval' from mid-December to mid-January: inside neither year
    data = canonical_data(months=24)
    bounds = data["time_bounds"].values.copy()
    bounds[11, 1] = bounds[12, 0] + (bounds[12, 1] - bounds[12, 0]) / 2
    data["time_bounds"] = (("time", "bound"), bounds)
    cut = cut_to_run(run_over((1850, 1850)), NEED, data)
    assert months_of(cut) == [(1850, m) for m in range(1, 12)]


def test_nothing_inside_the_run_is_an_error():
    data = canonical_data(months=12)
    with pytest.raises(MipwrightError, match="no time step lies inside the run"):
        cut_to_run(run_over((1900, 1900)), NEED, data)


SIX_HOURLY = need_of("6hr")


def snapshots(first, last, noleap=False):
    """Every six hours, without time bounds."""
    times = xr.date_range(first, last, freq="6h", calendar="noleap" if noleap else "standard")
    return xr.Dataset({"x": ("time", np.zeros(len(times)))}, coords={"time": times})


@pytest.mark.parametrize("noleap", [False, True])
@pytest.mark.parametrize(
    ("first", "last"),
    [
        ("1850-01-01T00:00", "1850-12-31T18:00"),  # stamped at the start of each step
        ("1850-01-01T06:00", "1851-01-01T00:00"),  # at its end
        ("1850-01-01T03:00", "1850-12-31T21:00"),  # in the middle
    ],
)
def test_snapshots_may_be_stamped_anywhere_in_their_step(first, last, noleap):
    cut = check_years(run_over((1850, 1850)), SIX_HOURLY, snapshots(first, last, noleap))
    assert str(cut["time"].values[0]).replace(" ", "T")[:16] == first
    assert str(cut["time"].values[-1])[:10] == "1850-12-31"


def test_snapshots_that_stop_early_or_start_late_do_not_cover_the_run():
    data = snapshots("1850-01-01T12:00", "1850-11-30T18:00")
    with pytest.raises(MipwrightError, match="time stamps, no bounds") as err:
        check_years(run_over((1850, 1850)), SIX_HOURLY, data)
    assert err.value.problems == (
        "starts 1850-01-01T12, more than one step (6 h) after 1850-01-01",
        "ends 1850-11-30T18, more than one step (6 h) before 1851-01-01",
    )


def test_a_snapshot_at_the_very_end_does_not_hide_an_early_stop():
    # The run doesn't write it: it is cut, and so nothing after it would show the gap.
    until_november = snapshots("1850-01-01T06:00", "1850-12-01T00:00")
    data = xr.concat([until_november, snapshots("1851-01-01T00:00", "1851-01-01T00:00")], "time")
    with pytest.raises(MipwrightError) as err:
        check_years(run_over((1850, 1850)), SIX_HOURLY, data)
    assert err.value.problems == ("ends 1850-12-01, more than one step (6 h) before 1851-01-01",)


@pytest.mark.parametrize("frequency", ["1hr", "3hr", "6hr", "day", "mon"])
def test_snapshots_at_the_end_of_each_step_cover_the_run(frequency):
    step = {"1hr": "1h", "3hr": "3h", "6hr": "6h", "day": "1D", "mon": "MS"}[frequency]
    times = xr.date_range("1850-01-01", "1851-01-01", freq=step)[1:]
    data = xr.Dataset({"x": ("time", np.zeros(len(times)))}, coords={"time": times})
    cut = check_years(run_over((1850, 1850)), need_of(frequency), data)
    assert cut.sizes["time"] == len(times) - 1


def test_a_file_from_the_year_before_does_not_hide_a_late_start():
    before = snapshots("1849-01-01T06:00", "1849-12-31T18:00")
    data = xr.concat([before, snapshots("1850-03-01T00:00", "1851-01-01T00:00")], "time")
    with pytest.raises(MipwrightError) as err:
        check_years(run_over((1850, 1850)), SIX_HOURLY, data)
    assert err.value.problems == ("starts 1850-03-01, more than one step (6 h) after 1850-01-01",)


def test_a_file_two_years_need_is_read_once(tmp_path):
    for year in (1849, 1850, 1851):
        (tmp_path / f"{year}.nc").touch()

    class Reader:
        name = "both"
        read = None

        def files(self, variable, directory, year):
            return [directory / f"{y}.nc" for y in (year - 1, year)]

    found = SimpleNamespace(readers={"both": Reader()})
    need = SimpleNamespace(
        branded="x", variables=(SimpleNamespace(name="x"),), readers=("both",), step_before=False
    )
    need.parts = (need,)
    runs = SimpleNamespace(years=(1850, 1851), input_directory=tmp_path)
    files = find_files(cast(Any, runs), cast(Any, found), cast(Any, need))
    assert [f.stem for f in files["x"]] == ["1849", "1850", "1851"]


def test_monthly_snapshots_need_their_last_month():
    data = canonical_data(months=11, bounds=False)
    with pytest.raises(MipwrightError) as err:
        check_years(run_over((1850, 1850)), NEED, data)
    assert err.value.problems == ("ends 1850-11-16, more than one step before 1851-01-01",)


@pytest.mark.parametrize("noleap", [False, True])
@pytest.mark.parametrize(
    ("first", "noted"),
    [("1850-01-01T00:00", False), ("1850-01-01T03:00", False), ("1850-01-01T06:00", True)],
)
def test_a_snapshot_missing_at_the_start_is_said(first, noted, noleap):
    # Stamped at 03:00, 09:00, ... there is none at the start to miss.
    data = snapshots(first, "1850-12-31T21:00", noleap)
    said = start_assumption(run_over((1850, 1850)), SIX_HOURLY, data)
    assert said == (
        "the run starts at 1850-01-01 00:00, its first snapshot is 6 h later; "
        "one at the start may be in an earlier file"
        if noted
        else ""
    )


def test_the_second_of_two_runs_says_what_the_first_one_cut():
    # Stamped at the end of each step, one file per year: 1851-01-01 00:00 is in 1850's file.
    whole = snapshots("1850-01-01T06:00", "1852-01-01T00:00")
    file_1850, file_1851 = whole.isel(time=slice(0, 1460)), whole.isel(time=slice(1460, None))
    one, two = run_over((1850, 1850)), run_over((1851, 1851))
    written = [
        check_years(one, SIX_HOURLY, file_1850).sizes["time"],
        check_years(two, SIX_HOURLY, file_1851).sizes["time"],
    ]
    both = check_years(run_over((1850, 1851)), SIX_HOURLY, whole)
    assert sum(written) == both.sizes["time"] - 1
    assert "one at the start may be" in start_assumption(two, SIX_HOURLY, file_1851)
    # With the file before it, the second run has the snapshot and nothing to say.
    cut = check_years(two, SIX_HOURLY, whole)
    assert cut.sizes["time"] == 1460 and start_assumption(two, SIX_HOURLY, cut) == ""


def test_monthly_snapshots_at_the_end_of_the_month_and_means():
    data = canonical_data(months=12)
    ends = data["time_bounds"].values[:, 1]
    assert start_assumption(run_over((1850, 1850)), NEED, data) == ""
    data = data.drop_vars("time_bounds").assign_coords(time=ends)
    assert "its first snapshot is 31 days later" in start_assumption(
        run_over((1850, 1850)), NEED, data
    )


def test_a_monthly_snapshot_missing_at_the_start_is_said_in_the_360_day_calendar():
    times = xr.date_range("1850-02-01", periods=11, freq="30D", calendar="360_day", use_cftime=True)
    data = xr.Dataset({"x": ("time", np.zeros(11), {"units": "K"})}, coords={"time": times})
    data["time"].encoding["calendar"] = "360_day"
    assert "its first snapshot is 30 days later" in start_assumption(
        run_over((1850, 1850)), NEED, data
    )


def test_a_step_that_reaches_minutes_past_the_end_is_cut():
    """Only the hours were compared: a step ending at 00:30 counted as ending at 00:00."""
    starts = pd.date_range("1850-12-31T20:30", periods=6, freq="h").values
    data = canonical_data(months=5).drop_vars("time_bounds")
    data = data.assign_coords(time=starts[:-1] + np.timedelta64(30, "m"))
    data["time_bounds"] = (("time", "bound"), np.stack([starts[:-1], starts[1:]], axis=1))
    cut = cut_to_run(run_over((1850, 1850)), NEED, data)
    assert str(cut["time_bounds"].values[-1, 1])[:16] == "1850-12-31T23:30"


def test_data_that_starts_minutes_late_does_not_cover_the_run():
    data = canonical_data(months=12)
    bounds = data["time_bounds"].values.copy()
    bounds[0, 0] += np.timedelta64(30, "m")
    data["time_bounds"] = (("time", "bound"), bounds)
    with pytest.raises(MipwrightError) as err:
        check_years(run_over((1850, 1850)), NEED, data)
    assert err.value.problems == ("starts 1850-01-01T00:30, after 1850-01-01",)


yearly = need_of("yr")


def ends_of(first, last):
    """The states at the end of these years, each stamped at 00:00 on January 1 after it."""
    time = np.array([f"{y + 1}-01-01" for y in range(first, last + 1)], "datetime64[ns]")
    return xr.Dataset({"x": ("time", np.arange(first, last + 1))}, coords={"time": time})


def test_the_state_at_the_end_of_a_year_belongs_to_that_year():
    cut = check_years(run_over((1851, 1852)), yearly, ends_of(1849, 1855))
    assert cut["x"].values.tolist() == [1851, 1852]
    assert cut["time"].values.astype("datetime64[D]").astype(str).tolist() == [
        "1852-01-01",
        "1853-01-01",
    ]


@pytest.mark.parametrize(("years", "said"), [((1850, 1852), "starts"), ((1851, 1854), "ends")])
def test_a_missing_state_at_either_end_is_refused(years, said):
    with pytest.raises(MipwrightError) as err:
        check_years(run_over(years), yearly, ends_of(1852, 1852))
    assert any(said in p for p in err.value.problems)


@pytest.mark.parametrize(("held", "said"), [((1850, 1851), "ends"), ((1851, 1852), "starts")])
def test_one_missing_state_is_enough_to_refuse(held, said):
    """The last one was let through: a stamp could be a whole step before the end of the run."""
    with pytest.raises(MipwrightError) as err:
        check_years(run_over((1850, 1852)), yearly, ends_of(*held))
    [problem] = err.value.problems
    assert problem.startswith(said)


def test_states_stamped_at_the_start_of_their_year_do_not_cover_the_run():
    with pytest.raises(MipwrightError) as err:
        check_years(run_over((1850, 1852)), yearly, ends_of(1849, 1851))
    assert err.value.problems == ("ends 1852-01-01, a whole year before 1853-01-01",)


def test_a_run_that_stops_inside_a_year_has_no_state_for_that_year():
    cut = check_years(run_over((1850, 1852), (1, 6)), yearly, ends_of(1849, 1855))
    assert cut["x"].values.tolist() == [1850, 1851]


def test_a_field_without_time_does_not_change_which_year_a_state_belongs_to():
    """Its stream can say ``mon``: the states were cut as if 00:00 on January 1 began a year."""
    data = ends_of(1848, 1853).assign(share=("cell", np.ones(3)))
    need = need_of("yr", "yr", "mon")
    assert check_years(run_over((1850, 1852)), need, data)["x"].values.tolist() == [
        1850,
        1851,
        1852,
    ]


def test_the_first_state_is_not_said_to_follow_a_missing_one():
    runs = run_over((1850, 1852))
    cut = check_years(runs, yearly, ends_of(1850, 1852))
    assert start_assumption(runs, yearly, cut) == ""
