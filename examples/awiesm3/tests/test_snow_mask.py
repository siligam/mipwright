"""The temperature of the snow on land and its sublimation: missing where there is no snow, which
changes from day to day and from month to month (ADRs 0073, 0076)."""

import json

import numpy as np
import pytest
import xarray as xr
from test_run import runfile
from xios_files import (
    DAILY_NATIVE,
    MONTHLY_NATIVE,
    native,
    variable,
    write_native,
    write_soil_types,
)

from mipwright.diagnose import diagnose
from mipwright.run import run
from mipwright.runfile import RunFile

TS = "atmos.ts.tavg-u-hxy-lnd.day.glb"
TSN = "landIce.tsn.tavg-u-hxy-lnd.mon.glb"
SBL = "landIce.sbl.tavg-u-hxy-lnd.mon.glb"
SEA = [0, 5, 31]  # of 32 cells
FILLER = 273.16


def write_changing(out, name, units, values, **options):
    """``values`` by time step, the same in every cell but the last ten, which are 100."""
    ds = native(variable(name).in_file, units, operation="average", **options)
    x = np.broadcast_to(np.asarray(values)[:, None], ds[variable(name).in_file].shape).copy()
    x[:, 22:] = 100.0
    ds[variable(name).in_file][:] = x
    path = out / variable(name).files.format(year=1850)
    path.parent.mkdir(parents=True, exist_ok=True)
    ds.to_netcdf(path, engine="netcdf4")


def run_file(base, branded, months):
    given = {"directory": "outdata", "years": [1850, 1850], "months": months}
    return RunFile.load(runfile(base, select=[branded], input=given))


def expected(snow):
    """Where the output has a value, by time step and cell."""
    inside = np.repeat(snow[:, None], 32, axis=1)
    inside[:, 22:] = True
    inside[:, SEA] = False
    return inside


def test_the_temperature_of_the_snow_is_there_on_days_with_snow(tmp_path):
    out = tmp_path / "outdata"
    amount = np.zeros(31)
    amount[:4] = [1e-15, 0.001, 0.0011, 25.0]  # a rest, the limit itself, just above it, snow
    write_changing(out, "snw@oifs_day", DAILY_NATIVE["snw@oifs_day"], amount, days=31)
    write_native(out, "tsns", "K", value=FILLER, days=31, operation="average")
    write_soil_types(out, SEA)
    given = run_file(tmp_path, TS, [1, 1])
    [outcome] = run(given)
    assert outcome.error is None and outcome.warnings == () and outcome.path is not None
    with xr.open_dataset(outcome.path) as ds:
        assert (np.isfinite(ds["ts"].values) == expected(amount > 0.001)).all()
        assert np.nanmax(abs(ds["ts"].values - FILLER)) < 1e-4  # melting snow has it too: it stays

    [path] = (tmp_path / "cmorized" / "records").rglob(f"{outcome.path.stem}.json")
    record = json.loads(path.read_text())
    assert record["inputs"]["tsns"]["mask"] == "snow: snw > 0.001, at each time step"
    for made_from in ("snw", "slt"):  # the snow, and the land that the snow is on
        [file] = record["inputs"][made_from]["files"]
        assert file in record["input_files"]

    notes = {s.name: s.notes for s in diagnose(given)[TS].stages}
    assert any(
        n.startswith("mask snow, snw > 0.001: snw: stream oifs_day") for n in notes["recipe"]
    )
    assert any(n.startswith("mask land, slt > 0: slt: stream") for n in notes["recipe"])


def test_sublimation_goes_by_the_months_snow(tmp_path):
    out = tmp_path / "outdata"
    amount = np.array([50.0, 40, 20, 5, 0.0005, 0, 0, 0, 0, 0.002, 3, 20])
    write_changing(out, "snw@oifs_mon_land", MONTHLY_NATIVE["snw"], amount, monthly=True)
    write_native(out, "sbl", MONTHLY_NATIVE["sbl"], value=0.0, monthly=True, operation="average")
    write_soil_types(out, SEA)
    [outcome] = run(run_file(tmp_path, SBL, [1, 12]))
    assert outcome.error is None and outcome.warnings == () and outcome.path is not None
    with xr.open_dataset(outcome.path) as ds:
        assert (np.isfinite(ds["sbl"].values) == expected(amount > 0.001)).all()
        assert np.nanmax(abs(ds["sbl"].values)) == 0.0  # snow that doesn't sublimate stays 0


@pytest.mark.parametrize("snow", [True, False])
def test_the_monthly_temperature_is_weighted_by_the_snow_of_each_day(tmp_path, snow):
    """Snow on three days, a rest on one, none on the others, where the file has the filler. The
    last ten cells have 100 kg m-2 every day, at 100 K as ``write_changing`` has it."""
    out = tmp_path / "outdata"
    amount, kelvin = np.zeros(31), np.full(31, FILLER)
    amount[4] = 0.0009
    if snow:
        amount[:3], kelvin[:3] = [30.0, 10.0, 0.002], [250.0, 260.0, 270.0]
    write_changing(out, "snw@oifs_day", DAILY_NATIVE["snw@oifs_day"], amount, days=31)
    write_changing(out, "tsns", "K", kelvin, days=31)
    write_soil_types(out, SEA)
    given = run_file(tmp_path, TSN, [1, 1])
    [outcome] = run(given)
    assert outcome.error is None and outcome.warnings == () and outcome.path is not None
    with xr.open_dataset(outcome.path) as ds:
        [x] = ds["tsn"].values
    assert (np.isfinite(x) == expected(np.array([1.0 if snow else 0.0]))[0]).all()
    assert x[22:31] == pytest.approx(100.0)
    if snow:  # the plain mean of the three days is 260 K
        want = (30 * 250 + 10 * 260 + 0.002 * 270) / 40.002
        assert x[1:5] == pytest.approx(want, abs=1e-4)

    notes = {s.name: s.notes for s in diagnose(given)[TSN].stages}
    said = "mask snow, snw > 0.001: snw: stream oifs_day (the input's frequency)"
    assert said in notes["recipe"]
