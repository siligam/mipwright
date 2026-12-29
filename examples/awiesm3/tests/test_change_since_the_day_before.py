"""The first day of a run of ``time_change``: less the last day of the year before if its file is
there, else missing with a warning (ADR 0072)."""

import json

import numpy as np
import pytest
import xarray as xr
from test_run import runfile
from xios_files import DAILY_NATIVE, native, variable

from mipwright.diagnose import diagnose
from mipwright.run import run
from mipwright.runfile import RunFile

DSN = "land.dsn.tavg-u-hxy-lnd.day.glb"
SNW = "snw@oifs_day"
SEA = [0, 5, 31]  # of 32 cells


def write_year(base, year, start):
    """A year of snow: ``start`` on January 1st, and each day 2 more than the day before."""
    ds = native("snw", DAILY_NATIVE[SNW], year=year, value=0.0, operation="average")
    ds["snw"][:] = (start + 2.0 * np.arange(ds.sizes["time_counter"]))[:, None]
    path = base / "outdata" / variable(SNW).files.format(year=year)
    path.parent.mkdir(parents=True, exist_ok=True)
    ds.to_netcdf(path, engine="netcdf4")
    return path


def over(base, first, last, months=(1, 12)):
    write_types(base, first, last)
    given = {"directory": "outdata", "years": [first, last], "months": list(months)}
    return RunFile.load(runfile(base, select=[DSN], input=given))


def write_types(base, first, last):
    for year in range(first, last + 1):
        ds = native("slt", "1", value=2.0, year=year, monthly=True, operation="average")
        ds["slt"][:, SEA] = 0.0
        path = base / "outdata" / variable("slt").files.format(year=year)
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.exists():
            ds.to_netcdf(path, engine="netcdf4")


def values(path):
    with xr.open_dataset(path) as ds:
        return ds["dsn"].values, [str(t)[:10] for t in ds["time"].values]


def record_of(base, outcome):
    [path] = (base / "cmorized" / "records").rglob(f"{outcome.path.stem}.json")
    return json.loads(path.read_text())


def test_the_first_day_is_less_the_last_one_of_the_year_before(tmp_path):
    before = write_year(tmp_path, 1850, 0.0)  # 728 on December 31st
    write_year(tmp_path, 1851, 733.0)
    [outcome] = run(over(tmp_path, 1851, 1851))
    assert outcome.error is None and outcome.warnings == ()
    x, days = values(outcome.path)
    assert (days[0], days[-1], len(days)) == ("1851-01-01", "1851-12-31", 365)
    land = np.delete(x, SEA, axis=1)
    assert land[0] == pytest.approx(5.0) and land[1:] == pytest.approx(2.0)
    assert np.isnan(x[:, SEA]).all()
    record = record_of(tmp_path, outcome)
    assert "no_step_before" not in record
    assert str(before) in record["input_files"]


def test_without_a_file_before_the_first_day_is_missing_and_the_run_says_so(tmp_path):
    write_year(tmp_path, 1850, 10.0)
    [outcome] = run(over(tmp_path, 1850, 1850))
    assert outcome.error is None
    x, days = values(outcome.path)
    assert len(days) == 365 and np.isnan(x[0]).all()
    assert np.delete(x[1:], SEA, axis=1) == pytest.approx(2.0)
    said = "time_change: no time step before 1850-01-01, so the first one has no value; not there: "
    [warned] = [w for w in outcome.warnings if w.startswith("time_change")]
    assert warned.startswith(said) and warned.endswith("atmos_day_snw_1849-1849.nc")
    assert record_of(tmp_path, outcome)["no_step_before"] == [warned]


def test_diagnose_says_the_same(tmp_path):
    write_year(tmp_path, 1850, 10.0)
    report = diagnose(over(tmp_path, 1850, 1850))[DSN]
    assert report.ok
    assert any(n.startswith("warning: time_change: no time step") for n in report["years"].notes)


def test_a_run_that_starts_in_march_takes_february_from_the_same_file(tmp_path):
    write_year(tmp_path, 1850, 10.0)
    [outcome] = run(over(tmp_path, 1850, 1850, months=(3, 4)))
    assert outcome.error is None and outcome.warnings == ()
    x, days = values(outcome.path)
    assert (days[0], days[-1]) == ("1850-03-01", "1850-04-30")
    assert np.delete(x, SEA, axis=1) == pytest.approx(2.0)


def test_a_file_before_that_comes_later_makes_the_output_out_of_date(tmp_path):
    write_year(tmp_path, 1851, 10.0)
    given = over(tmp_path, 1851, 1851)
    [first] = run(given)
    assert first.error is None
    [again] = run(given, missing=True)
    assert again.kept
    write_year(tmp_path, 1850, 0.0)
    [changed] = run(given, missing=True)
    assert "would make it differently" in str(changed.error)


def test_two_years_in_one_run_have_one_first_day(tmp_path):
    write_year(tmp_path, 1850, 0.0)
    write_year(tmp_path, 1851, 730.0)  # 2 more than on December 31st
    [outcome] = run(over(tmp_path, 1850, 1851))
    x, _days = values(outcome.path)
    land = np.delete(x, SEA, axis=1)
    assert np.isnan(land[0]).all() and land[1:] == pytest.approx(2.0)
