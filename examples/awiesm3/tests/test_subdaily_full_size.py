"""Twelve outputs every 1, 3 and 6 hours or made from hourly files, one of each sort, at the real
grid size and through the official checker: one January, as a year of hourly data is 1.4 GB.

A file of its own, so that it runs beside ``test_subdaily.py`` when the tests run in parallel.
"""

import json
from pathlib import Path

import numpy as np
import pytest
import xarray as xr
from test_run import runfile
from test_subdaily import JANUARY, MODEL, SEA_LEVEL, SNAPSHOTS
from xios_files import SUBDAILY_UNITS, native, subdaily

from mipwright.diagnose import diagnose
from mipwright.run import run
from mipwright.runfile import RunFile

FULL_SIZE = True  # the grids have as many cells as their labels say (conftest.py)
HOURLY = "atmos.tas.tavg-h2m-hxy-u.1hr.glb"
AVERAGED = "atmos.tas.tavg-h2m-hxy-u.6hr.glb"
LEVELS = "atmos.hus.tpt-p7h-hxy-air.6hr.glb"
MAXIMUM = "atmos.wsg.tmax-h10m-hxy-u.1hr.glb"
REGION = "atmos.clt.tavg-u-hxy-u.1hr.30S-90S"
FLUX = "atmos.hfls.tavg-u-hxy-u.3hr.glb"
WIND = "atmos.sfcWind.tavg-h10m-hxy-u.mon.glb"
RELATIVE = "atmos.hurs.tavg-h2m-hxy-u.day.glb"
WETTEST = "atmos.pr.tmax-u-hxy-u.day.glb"
DRIEST = "atmos.hurs.tmin-h2m-hxy-u.day.glb"
SPECIFIC = "atmos.huss.tpt-h2m-hxy-u.1hr.glb"
MOUNTAIN = 65000.0  # Pa: the first 100 cells of the full size files


def write_big(directory: Path, name: str) -> None:
    v = MODEL.readable()[name]
    ds = native(v.in_file, SUBDAILY_UNITS[v.in_file], rows=160, per_row=252, **subdaily(v.stream))
    steps = np.arange(ds.sizes["time_counter"], dtype="float32") / 100
    ramp = steps.reshape(-1, *[1] * (ds[v.in_file].ndim - 1))
    base = 280 if SUBDAILY_UNITS[v.in_file] == "K" else 0
    scale = 1e-4 if v.in_file == "hus" else 1
    shape = ds[v.in_file].shape
    data = np.broadcast_to(base + scale * ramp, shape).copy()
    if v.in_file == "sp":
        data[:] = SEA_LEVEL
        data[:, :100] = MOUNTAIN
    ds[v.in_file] = ds[v.in_file].copy(data=data)
    path = directory / v.files.format(year=1850)
    path.parent.mkdir(parents=True, exist_ok=True)
    ds.to_netcdf(path, engine="netcdf4")


CHECKED = [
    *(HOURLY, SNAPSHOTS, AVERAGED, LEVELS, MAXIMUM, REGION, FLUX),
    *(WIND, RELATIVE, SPECIFIC, WETTEST, DRIEST),
]


@pytest.fixture(scope="module")
def written(tmp_path_factory) -> dict[str, Path]:
    base = tmp_path_factory.mktemp("subdaily")
    inputs = ("2t@oifs_1h", "2t@oifs_3h_pt", "hus@oifs_6h_pl7h", "sp@oifs_6h_pt")
    near = ("2d@oifs_1h", "10u@oifs_1h", "10v@oifs_1h", "2d@oifs_1h_pt", "sp@oifs_1h_pt")
    for name in (*inputs, *near, "wsg10", "clt", "hfls", "pr"):
        write_big(base / "outdata", name)
    outcomes = run(RunFile.load(runfile(base, input=JANUARY, select=CHECKED)))
    assert {o.branded: o.error for o in outcomes} == dict.fromkeys(CHECKED)
    return {o.branded: o.path for o in outcomes if o.path is not None}


@pytest.mark.parametrize(
    ("branded", "steps", "time_range"),
    [
        (HOURLY, 744, "185001010030-185001312330"),
        # The snapshot of February 1st at 00:00 is outside January, so it is cut.
        (SNAPSHOTS, 247, "185001010300-185001312100"),
        (AVERAGED, 124, "185001010300-185001312100"),
        (LEVELS, 123, "185001010600-185001311800"),
        (FLUX, 248, "185001010130-185001312230"),
    ],
)
def test_file_names_and_time_axes(written, branded, steps, time_range):
    path = written[branded]
    assert path.name.endswith(f"_{time_range}.nc")
    assert path.name.split("_")[2] == branded.split(".")[3]
    with xr.open_dataset(path) as ds:
        assert ds.sizes["time"] == steps
        assert ("time_bnds" in ds) == (".tpt-" not in branded)


START = (
    "the run starts at 1850-01-01 00:00, its first snapshot is 3 h later; "
    "one at the start may be in an earlier file"
)


def test_the_record_and_diagnose_say_the_first_snapshot_may_be_missing(written):
    root = next(p for p in written[SNAPSHOTS].parents if p.name == "cmorized")
    found = diagnose(RunFile.load(root.parent / "run.yaml"))
    for branded in (HOURLY, SNAPSHOTS, AVERAGED):
        record = json.loads(
            (
                root / "records" / written[branded].parent.name / f"{written[branded].stem}.json"
            ).read_text()
        )
        assert record.get("assumed_start") == ([START] if branded == SNAPSHOTS else None)
        notes = found[branded]["years"].notes
        assert (f"assumed start: {START}" in notes) == (branded == SNAPSHOTS)


def test_values(written):
    with xr.open_dataset(written[HOURLY]) as ds:
        np.testing.assert_allclose(ds["tas"][:, 0], 280 + np.arange(744) / 100, rtol=1e-6)
    with xr.open_dataset(written[WETTEST]) as ds:  # the last hour of each day
        np.testing.assert_allclose(ds["pr"][:, 0], (23 + 24 * np.arange(31)) / 100, rtol=1e-6)
        assert ds["pr"].attrs["cell_methods"] == "area: mean time: maximum"
    with xr.open_dataset(written[AVERAGED]) as ds:
        want = 280 + np.arange(744).reshape(-1, 6).mean(axis=1) / 100
        np.testing.assert_allclose(ds["tas"][:, 0], want, rtol=1e-6)


def test_the_record_says_why_means_can_make_the_extremes(written):
    root = next(p for p in written[WETTEST].parents if p.name == "cmorized")
    for branded, why in ((WETTEST, "means over 1h"), (DRIEST, "a single time step"), (WIND, None)):
        path = written[branded]
        record = json.loads((root / "records" / path.parent.name / f"{path.stem}.json").read_text())
        notes = record.get("extreme_from_means", [])
        assert all(why in note for note in notes) if why else notes == []
        assert len(notes) == {WETTEST: 1, DRIEST: 2, WIND: 0}[branded]


def test_levels_below_the_ground_are_missing(written):
    with xr.open_dataset(written[LEVELS]) as ds:
        missing = ds["hus"].isnull()
        below = ds["plev"] > MOUNTAIN
        assert int(below.sum()) == 3  # 925, 850 and 700 hPa
        np.testing.assert_array_equal(missing.isel(time=5)[:, :100].all("i"), below)
        assert not missing.isel(time=5)[:, 100:].any()


@pytest.mark.parametrize("branded", CHECKED)
def test_the_official_checker_finds_nothing_new(written, branded):
    pytest.importorskip("compliance_checker")
    from test_official_checker import KNOWN_IN_A_REGION, findings

    known = KNOWN_IN_A_REGION if branded == REGION else {}
    assert set(findings(written[branded], branded.split(".")[1])) <= set(known)
