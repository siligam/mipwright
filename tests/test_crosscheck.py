"""``mipwright crosscheck``: whether related files fit together. The files are made up here, as any
tool could have written them: no model, run file or record belongs to them."""

import json
from itertools import pairwise

import netCDF4
import numpy as np
import pytest

from mipwright.cli import main
from mipwright.crosscheck import LIMIT, Output, crosscheck
from mipwright.errors import MipwrightError
from mipwright.mips.cmip7 import tables

RUN = "M_historical_r1i1p1f1"
LATS = np.array([-80.0, -50.0, 0.0, 50.0])
LONS = np.array([0.0, 120.0, 240.0])
MONTHS = np.array([0, 31, 59, 90])  # January to March, in days
DAYS = np.arange(91)
rng = np.random.default_rng(47)


def write(folder, name, values, edges, *, version="", units="K", **options):
    """One file: ``name`` up to the grid, ``values`` by time (and place), ``edges`` of the steps in
    days. Options: ``lats``, ``cells`` (a list of cells), ``since``, ``calendar``, ``stamps``,
    ``bounds`` (the name of the attribute) and ``part`` (the time range in the file's name)."""
    where = folder / version if version else folder
    where.mkdir(parents=True, exist_ok=True)
    path = where / f"{name}_g1_{RUN}_{options.get('part', '1850-1850')}.nc"
    variable = name.split("_")[0]
    values, edges = np.asarray(values), np.asarray(edges, dtype="f8")
    with netCDF4.Dataset(path, "w") as ds:
        ds.createDimension("time", None)
        ds.createDimension("bnds", 2)
        time = ds.createVariable("time", "f8", ("time",))
        time.units = f"days since {options.get('since', '1850-01-01')}"
        time.calendar = options.get("calendar", "noleap")
        time[:] = options.get("stamps", (edges[:-1] + edges[1:]) / 2)
        if attribute := options.get("bounds", "bounds"):
            time.setncattr(attribute, "time_bnds")
            ds.createVariable("time_bnds", "f8", ("time", "bnds"))[:] = np.stack(
                [edges[:-1], edges[1:]], axis=1
            )
        dims = ("time",)
        if "cells" in options:
            lat, lon = options["cells"]
            cell = options.get("dim", "i")
            dims = ("time", cell)
            ds.createDimension(cell, len(lat))
            ds.createVariable(cell, "i4", (cell,))[:] = np.arange(len(lat))
            for n, numbers in (("latitude", lat), ("longitude", lon)):
                ds.createVariable(n, "f8", (cell,))[:] = numbers
                ds[n].standard_name = n
        elif "names" in options:
            dims = ("time", "landuse")
            ds.createDimension("landuse", len(options["names"]))
            ds.createDimension("strlen", 8)
            text = np.array([n.encode() for n in options["names"]], "S8")
            ds.createVariable("sector", "S1", ("landuse", "strlen"))[:] = netCDF4.stringtochar(text)
        elif values.ndim == 3:
            dims = ("time", "lat", "lon")
            for n, numbers in (("lat", options.get("lats", LATS)), ("lon", LONS)):
                ds.createDimension(n, len(numbers))
                ds.createVariable(n, "f8", (n,))[:] = numbers
        var = ds.createVariable(variable, "f4", dims, fill_value=1e20)
        var.units = units
        var[:] = np.where(np.isnan(values), 1e20, values)
    return path


def daily(low=250.0, high=300.0):
    return rng.uniform(low, high, (90, len(LATS), len(LONS)))


def monthly(values, how=np.mean):
    return np.stack([how(values[a:b], axis=0) for a, b in pairwise(MONTHS)])


def one(folder):
    [pair] = crosscheck(folder).pairs
    return pair


def test_a_monthly_mean_and_its_days(tmp_path):
    days = daily()
    write(tmp_path, "tas_tavg-h2m-hxy-u_day_glb", days, DAYS)
    write(tmp_path, "tas_tavg-h2m-hxy-u_mon_glb", monthly(days), MONTHS)
    pair = one(tmp_path)
    assert (pair.rule, pair.state, pair.steps, pair.values) == ("mean", "ok", 3, 36)
    assert pair.relative < 1e-6
    assert crosscheck(tmp_path).ok


def test_the_highest_day_instead_of_the_mean_of_the_days(tmp_path):
    """The error this command is for: right name, units and axes, wrong numbers (ADR 0047)."""
    days = daily()
    write(tmp_path, "tas_tmax-h2m-hxy-u_day_glb", days, DAYS)
    wrong = monthly(days, np.max)
    write(tmp_path, "tas_tmaxavg-h2m-hxy-u_mon_glb", wrong, MONTHS, bounds="climatology")
    found = crosscheck(tmp_path)
    [pair] = found.pairs
    assert not found.ok and pair.state == "differs"
    off = wrong - monthly(days)
    assert pair.largest == pytest.approx(off.max(), rel=1e-4)
    assert pair.mean == pytest.approx(off.mean(), rel=1e-4)
    month, lat, lon = np.unravel_index(off.argmax(), off.shape)
    middle = ("01-16 12:00", "02-15 00:00", "03-16 12:00")[month]
    assert pair.where == f"time 1850-{middle}, lat {LATS[lat]:g}, lon {LONS[lon]:g}"


def test_months_of_a_year_count_by_their_length(tmp_path):
    values = np.array([1.0, 2.0, 4.0])
    write(tmp_path, "siarea_tavg-u-hm-u_mon_nh", values, MONTHS)
    year = [(31 * 1.0 + 28 * 2.0 + 31 * 4.0) / 90]
    write(tmp_path, "siarea_tavg-u-hm-u_yr_nh", year, [0, 90])
    assert one(tmp_path).state == "ok"


def test_the_limit(tmp_path):
    days = daily()
    write(tmp_path, "tas_tavg-h2m-hxy-u_day_glb", days, DAYS)
    for factor, state in ((0.5, "ok"), (2.0, "differs")):
        months = monthly(days)
        months[1, 2, 1] += factor * LIMIT * 300
        write(tmp_path, "tas_tavg-h2m-hxy-u_mon_glb", months, MONTHS)
        assert one(tmp_path).state == state


def test_infinite_values_dont_hide_a_difference(tmp_path):
    days = daily()
    write(tmp_path, "tas_tavg-h2m-hxy-u_day_glb", days, DAYS)
    months = monthly(days)
    months[0, 0, 0] = np.inf
    write(tmp_path, "tas_tavg-h2m-hxy-u_mon_glb", months, MONTHS)
    pair = one(tmp_path)
    assert pair.state == "differs"
    assert json.loads(json.dumps(pair.as_dict(), allow_nan=False))["largest"] == "inf"


def test_the_next_finer_one_is_taken(tmp_path):
    days = daily()
    six_hours = np.repeat(days, 4, axis=0)
    write(tmp_path, "tas_tavg-h2m-hxy-u_6hr_glb", six_hours, np.arange(361) / 4)
    write(tmp_path, "tas_tavg-h2m-hxy-u_day_glb", days, DAYS)
    write(tmp_path, "tas_tavg-h2m-hxy-u_mon_glb", monthly(days), MONTHS)
    pairs = {(p.output.split("_")[2], p.source.split("_")[2]) for p in crosscheck(tmp_path).pairs}
    assert pairs == {("mon", "day"), ("day", "6hr")}


@pytest.mark.parametrize("which", ["tmax", "tmin"])
def test_extremes_of_extremes(tmp_path, which):
    days, how = daily(), np.max if which == "tmax" else np.min
    write(tmp_path, f"tas_{which}-h2m-hxy-u_day_glb", days, DAYS)
    write(tmp_path, f"tas_{which}-h2m-hxy-u_mon_glb", monthly(days, how), MONTHS)
    assert one(tmp_path).state == "ok"
    write(tmp_path, f"tas_{which}-h2m-hxy-u_mon_glb", monthly(days), MONTHS)
    assert one(tmp_path).state == "differs"


def test_snapshots(tmp_path):
    hours = rng.uniform(9e4, 1e5, (48, 4, 3))
    every, third = np.arange(1, 49) / 24, np.arange(3, 49, 3) / 24
    name = "ps_tpt-u-hxy-u_{}_glb"
    write(
        tmp_path, name.format("1hr"), hours, np.arange(49) / 24, stamps=every, bounds="", units="Pa"
    )
    edges = np.arange(17) / 8
    write(tmp_path, name.format("3hr"), hours[2::3], edges, stamps=third, bounds="", units="Pa")
    pair = one(tmp_path)
    assert (pair.rule, pair.state, pair.steps) == ("snapshot", "ok", 16)
    write(tmp_path, name.format("3hr"), hours[1::3], edges, stamps=third, bounds="", units="Pa")
    assert one(tmp_path).state == "differs"


def test_minimum_mean_and_maximum(tmp_path):
    days = daily()
    write(tmp_path, "tas_tavg-h2m-hxy-u_day_glb", days, DAYS)
    write(tmp_path, "tas_tmax-h2m-hxy-u_day_glb", days + 3, DAYS)
    low = days - 3
    low[40, 1, 1] += 5
    write(tmp_path, "tas_tmin-h2m-hxy-u_day_glb", low, DAYS)
    found = {p.rule: p for p in crosscheck(tmp_path).pairs}
    assert {rule: p.state for rule, p in found.items()} == {
        "not below": "ok",
        "not above": "differs",
    }
    assert found["not above"].largest == pytest.approx(2.0, rel=1e-4)
    assert found["not above"].where.startswith("time 1850-02-10 12:00")


def test_a_region_of_a_regular_grid(tmp_path):
    months = monthly(daily())
    write(tmp_path, "tas_tavg-h2m-hxy-u_mon_glb", months, MONTHS)
    south = "tas_tavg-h2m-hxy-u_mon_30S-90S"
    write(tmp_path, south, months[:, :2], MONTHS, lats=LATS[:2])
    pair = one(tmp_path)
    assert (pair.rule, pair.state, pair.values) == ("region", "ok", 18)
    write(tmp_path, south, months[:, 1:3], MONTHS, lats=LATS[:2])
    assert one(tmp_path).state == "differs"
    write(tmp_path, south, months[:, :2], MONTHS, lats=[-81.0, -51.0])
    pair = one(tmp_path)
    assert pair.state == "failed" and "2 of 2 places along lat" in pair.problems[0]


def test_a_region_of_a_list_of_cells(tmp_path):
    """The cells of a region are numbered from 0 again; their positions say which they are."""
    lat, lon = np.array([10.0, -70.0, 40.0, -40.0]), np.array([1.0, 2.0, 3.0, 4.0])
    months = rng.uniform(0, 1, (3, 4))
    write(tmp_path, "tos_tavg-u-hxy-sea_mon_glb", months, MONTHS, cells=(lat, lon))
    south = [3, 1]
    write(
        tmp_path,
        "tos_tavg-u-hxy-sea_mon_30S-90S",
        months[:, south],
        MONTHS,
        cells=(lat[south], lon[south]),
    )
    assert one(tmp_path).state == "ok"


def test_a_list_of_cells_with_another_name(tmp_path):
    """The dimension can be ``cell`` in one file and ``ncells`` in the other."""
    cells = np.array([10.0, -70.0, 40.0]), np.array([1.0, 2.0, 3.0])
    days = rng.uniform(0, 1, (90, 3))
    months = monthly(days)
    months[0, 1] += 1
    write(tmp_path, "snm_tavg-u-hxy-lnd_day_glb", days, DAYS, cells=cells, dim="cell")
    write(tmp_path, "snm_tavg-u-hxy-lnd_mon_glb", months, MONTHS, cells=cells, dim="ncells")
    pair = one(tmp_path)
    assert pair.state == "differs"
    assert pair.where == "time 1850-01-16 12:00, ncells 1, at latitude -70, longitude 2"


def test_categories_in_another_order(tmp_path):
    days = rng.uniform(0, 1, (90, 2))
    months = monthly(days)
    write(tmp_path, "gppLut_tavg-u-hxy-multi_day_glb", days, DAYS, names=["pastures", "crops"])
    mon = "gppLut_tavg-u-hxy-multi_mon_glb"
    write(tmp_path, mon, months, MONTHS, names=["pastures", "crops"])
    assert one(tmp_path).state == "ok"
    write(tmp_path, mon, months, MONTHS, names=["crops", "pastures"])
    pair = one(tmp_path)
    assert pair.state == "failed"
    assert "landuse is not the same in both: other names" in pair.problems[0]
    months[0, 1] += 1
    write(tmp_path, mon, months, MONTHS, names=["pastures", "crops"])
    assert one(tmp_path).where == "time 1850-01-16 12:00, landuse crops"


def test_a_hemisphere_sum_is_no_piece_of_the_global_one(tmp_path):
    for region in ("glb", "nh"):
        write(tmp_path, f"siarea_tavg-u-hm-u_mon_{region}", [1.0, 2.0, 3.0], MONTHS)
    found = crosscheck(tmp_path)
    assert found.pairs == () and len(found.alone) == 2 and found.ok


def test_missing_values_are_counted_and_not_compared(tmp_path):
    days = daily()
    months = monthly(days)
    days[5, 0, 0] = np.nan  # one day of January, as sea ice does
    days[:, 1, 1] = months[:, 1, 1] = np.nan  # never there
    write(tmp_path, "tas_tavg-h2m-hxy-u_day_glb", days, DAYS)
    write(tmp_path, "tas_tavg-h2m-hxy-u_mon_glb", months, MONTHS)
    pair = one(tmp_path)
    assert (pair.state, pair.values, pair.left_out) == ("ok", 36 - 3 - 1, 1)


def test_only_what_the_finer_file_covers(tmp_path):
    days = daily()
    write(tmp_path, "tas_tavg-h2m-hxy-u_day_glb", days[:40], DAYS[:41])
    write(tmp_path, "tas_tavg-h2m-hxy-u_mon_glb", monthly(days), MONTHS)
    pair = one(tmp_path)
    assert (pair.state, pair.steps, pair.steps_not_covered) == ("ok", 1, 2)
    assert "2 of 3 time steps not compared" in str(pair)
    write(tmp_path, "tas_tavg-h2m-hxy-u_day_glb", days[:20], DAYS[:21])
    found = crosscheck(tmp_path)
    assert found.pairs[0].state == "not compared" and found.ok


def test_a_series_in_several_files_with_other_time_units(tmp_path):
    days = daily()
    name = "tas_tavg-h2m-hxy-u_day_glb"
    write(tmp_path, name, days[:50], DAYS[:51], part="18500101-18500219")
    # the second one counts from another day, and has the last five days of the first one again
    later = DAYS[45:] + 365
    write(tmp_path, name, days[45:], later, part="18500215-18500331", since="1849-01-01")
    write(tmp_path, "tas_tavg-h2m-hxy-u_mon_glb", monthly(days), MONTHS)
    pair = one(tmp_path)
    assert (pair.state, pair.steps) == ("ok", 3)


def test_the_newest_version(tmp_path):
    days = daily()
    write(tmp_path, "tas_tavg-h2m-hxy-u_day_glb", days, DAYS, version="v20260101")
    mon = "tas_tavg-h2m-hxy-u_mon_glb"
    write(tmp_path, mon, monthly(days) + 1, MONTHS, version="v20260101")
    write(tmp_path, mon, monthly(days), MONTHS, version="v20260102")
    found = crosscheck(tmp_path)
    assert found.ok and len(found.other_versions) == 1
    assert "1 file of older versions left out" in str(found)


@pytest.mark.parametrize(
    ("changes", "says"),
    [
        ({"units": "degC"}, "the units are 'K' and 'degC'"),
        ({"calendar": "360_day"}, "calendars noleap and 360_day"),
        ({"lats": LATS + 1}, "lat is not the same in both: other coordinates"),
        ({"bounds": ""}, "has no time bounds"),
    ],
)
def test_what_cant_be_compared(tmp_path, changes, says):
    days = daily()
    write(tmp_path, "tas_tavg-h2m-hxy-u_day_glb", days, DAYS)
    write(tmp_path, "tas_tavg-h2m-hxy-u_mon_glb", monthly(days), MONTHS, **changes)
    found = crosscheck(tmp_path)
    assert not found.ok
    assert found.pairs[0].state == "failed" and says in found.pairs[0].problems[0]


def test_a_damaged_file_stops_no_other_pair(tmp_path):
    days = daily()
    for variable in ("tas", "ts"):
        write(tmp_path, f"{variable}_tavg-u-hxy-u_day_glb", days, DAYS)
        file = write(tmp_path, f"{variable}_tavg-u-hxy-u_mon_glb", monthly(days), MONTHS)
    file.write_text("no NetCDF")
    states = {p.output.split("_")[0]: p for p in crosscheck(tmp_path).pairs}
    assert states["tas"].state == "ok" and states["ts"].state == "failed"
    assert "can't be read" in states["ts"].problems[0]


def test_every_name_in_the_data_request_is_known():
    """Some have capitals: ``tavg-700hPa-hxy-air``."""
    unknown = []
    for branded in sorted(tables._descriptions()):
        _, variable, branding, frequency, region = branded.split(".")
        stem = f"{variable}_{branding}_{frequency}_{region}"
        found = Output.from_name(f"{stem}_g1_{RUN}_1850-1850.nc")
        if found is None or str(found) != f"{stem}_g1":
            unknown.append(branded)
    assert unknown == []


def test_two_runs_in_one_folder_are_kept_apart(tmp_path):
    days = daily()
    write(tmp_path, "tas_tavg-h2m-hxy-u_day_glb", days, DAYS)
    file = write(tmp_path, "tas_tavg-h2m-hxy-u_mon_glb", monthly(days), MONTHS)
    file.rename(file.with_name(file.name.replace("r1i1p1f1", "r2i1p1f1")))
    found = crosscheck(tmp_path)
    assert found.pairs == ()
    assert [a.split("_")[-1] for a in found.alone] == ["r1i1p1f1", "r2i1p1f1"]


def test_several_at_a_time_say_the_same(tmp_path):
    days = daily()
    write(tmp_path, "tas_tavg-h2m-hxy-u_day_glb", days, DAYS)
    write(tmp_path, "tas_tavg-h2m-hxy-u_mon_glb", monthly(days) + 1, MONTHS)
    write(tmp_path, "tas_tmax-h2m-hxy-u_day_glb", days + 1, DAYS)
    assert crosscheck(tmp_path, jobs=2) == crosscheck(tmp_path)


def test_the_command_line(tmp_path, capsys):
    days = daily()
    write(tmp_path, "tas_tavg-h2m-hxy-u_day_glb", days, DAYS)
    write(tmp_path, "tas_tavg-h2m-hxy-u_mon_glb", monthly(days), MONTHS)
    write(tmp_path, "pr_tavg-u-hxy-u_mon_glb", monthly(days), MONTHS)
    (tmp_path / "notes.nc").write_text("")
    assert main(["crosscheck", str(tmp_path)]) == 0
    said = capsys.readouterr()
    assert said.out.splitlines() == [
        f"folder: {tmp_path}",
        "3 outputs, 1 pair: 1 ok",
        "1 output has no partner here and was not checked",
        "1 file without a CMIP7 name left out",
        "ok            tas_tavg-h2m-hxy-u_mon_glb_g1: the mean of tas_tavg-h2m-hxy-u_day_glb_g1",
    ]
    assert said.err.startswith("... tas_tavg-h2m-hxy-u_mon_glb_g1: the mean of ")
    write(tmp_path, "tas_tavg-h2m-hxy-u_mon_glb", monthly(days) + 1, MONTHS)
    assert main(["crosscheck", str(tmp_path), "--json"]) == 1
    said = json.loads(capsys.readouterr().out)
    assert not said["ok"] and said["pairs"][0]["state"] == "differs"
    assert said["alone"] == ["pr_tavg-u-hxy-u_mon_glb_g1"]


def test_folders_without_cmip7_files(tmp_path):
    with pytest.raises(MipwrightError, match="no files with CMIP7 names"):
        crosscheck(tmp_path)
    with pytest.raises(MipwrightError, match="is not a folder"):
        crosscheck(tmp_path / "gone")
