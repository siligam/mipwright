"""Sea ice from FESOM, whose daily files have values only where there is ice, and the fraction from
OpenIFS: what is missing, and what a day without ice counts."""

import json

import numpy as np
import pytest
import xarray as xr
from test_run import runfile
from xios_files import (
    FESOM_UNITS,
    MONTHLY_REMAPPED,
    fesom,
    mesh_diag,
    variable,
    write,
    write_fesom,
)

from mipwright.explain import explain
from mipwright.run import run
from mipwright.runfile import RunFile

THICK = "seaIce.sithick.tavg-u-hxy-si.day.glb"
THICK_MONTH = "seaIce.sithick.tavg-u-hxy-si.mon.glb"
SNOW_DEPTH = "seaIce.snd.tavg-u-hxy-sn.day.glb"
SNOW_DEPTH_MONTH = "seaIce.snd.tavg-u-hxy-sn.mon.glb"
VOLUME = "seaIce.sieqthick.tavg-u-hxy-si.mon.glb"
MASS = "seaIce.simass.tavg-u-hxy-si.mon.glb"
SNOW_MASS = "seaIce.snw.tavg-u-hxy-si.mon.glb"
MELT = "seaIce.sidmassth.tavg-u-hxy-si.mon.glb"
SNOWFALL = "seaIce.prsn.tavg-u-hxy-si.mon.glb"
SNOW_MELT = "seaIce.snm.tavg-u-hxy-si.mon.glb"
SUBLIMATION = "seaIce.sbl.tavg-u-hxy-si.mon.glb"
SALT = "seaIce.sisaltmass.tavg-u-hxy-si.mon.glb"
HEAT = "seaIce.sisnhc.tavg-u-hxy-si.mon.glb"
HEAT_DAY = "seaIce.sisnhc.tavg-u-hxy-si.day.glb"
FREEBOARD = "seaIce.sifb.tavg-u-hxy-si.mon.glb"
FREEBOARD_DAY = "seaIce.sifb.tavg-u-hxy-si.day.glb"
SALT_DAY = "seaIce.sisaltmass.tavg-u-hxy-si.day.glb"
# Of six nodes: ice all January, for the first ten days, never, and as the first for the rest
ICE = np.ones((31, 6), bool)
ICE[10:, 1] = ICE[:, 2] = False


def write_daily(base, name, value, there=ICE):
    ds = fesom(variable(name).in_file, FESOM_UNITS[name], levels=False, daily=True, days=31)
    x = np.where(there, np.asarray(value, "float32"), np.nan)
    ds[variable(name).in_file][:] = x
    path = base / "outdata" / variable(name).files.format(year=1850)
    path.parent.mkdir(parents=True, exist_ok=True)
    ds.to_netcdf(path, engine="netcdf4")


def january(base, select):
    mesh_diag(base / "core3")
    given = {
        "directory": "outdata",
        "years": [1850, 1850],
        "months": [1, 1],
        "grids": {"core3": "core3"},
    }
    outcomes = run(RunFile.load(runfile(base, select=select, input=given)))
    assert {o.branded: (o.error, o.warnings) for o in outcomes} == dict.fromkeys(select, (None, ()))
    values = {}
    for o in outcomes:
        with xr.open_dataset(o.path) as ds:
            values[o.branded] = ds[o.branded.split(".")[1]].values
    return values


def test_the_ice_is_missing_on_days_without_it(tmp_path):
    write_daily(tmp_path, "h_ice", 1.5)
    x = january(tmp_path, [THICK])[THICK]
    assert (np.isfinite(x) == ICE).all() and x[ICE] == pytest.approx(1.5)


def test_the_depth_of_the_snow_is_missing_on_bare_ice_too(tmp_path):
    snow = np.full((31, 6), 0.2)
    snow[5:, 3] = 0.0
    write_daily(tmp_path, "h_snow", snow)
    write_daily(tmp_path, "m_snow", snow * 0.5)
    x = january(tmp_path, [SNOW_DEPTH])[SNOW_DEPTH]
    there = ICE & (snow > 0)
    assert (np.isfinite(x) == there).all() and x[there] == pytest.approx(0.2)


def test_per_area_of_the_cell_a_day_without_ice_counts_as_0(tmp_path):
    write_daily(tmp_path, "m_ice", 3.1)
    write_daily(tmp_path, "m_snow", 0.31)
    x = january(tmp_path, [VOLUME, MASS, SNOW_MASS])
    share = np.array([1, 10 / 31, 0, 1, 1, 1])
    assert x[VOLUME][0] == pytest.approx(3.1 * share)
    assert x[MASS][0] == pytest.approx(3.1 * 910 * share)
    assert x[SNOW_MASS][0] == pytest.approx(0.31 * 290 * share)


def test_a_change_of_the_ice_is_0_without_ice_and_that_of_the_snow_missing(tmp_path):
    """CMIP names a mask for the snow's, siconc, and none for the ice's."""
    write_fesom(tmp_path / "outdata", "m_ice_month", "m", months=1, missing=[2])
    for name in ("sidm_th", "sisn_snf"):
        write_fesom(tmp_path / "outdata", name, "kg m-2 s-1", months=1, value=0.0)
    x = january(tmp_path, [MELT, SNOWFALL])
    assert (x[MELT][0] == 0).all()
    assert np.isnan(x[SNOWFALL][0]).tolist() == [False, False, True, False, False, False]


def test_the_melting_of_the_snow_is_below_0_and_missing_without_ice(tmp_path):
    """Over sea ice it is a change of the snow's mass, for FESOM and CMIP: a loss is negative."""
    write_fesom(tmp_path / "outdata", "m_ice_month", "m", months=1, missing=[2])
    write_fesom(tmp_path / "outdata", "sisn_mlt", "kg m-2 s-1", months=1, value=-2e-5)
    x = january(tmp_path, [SNOW_MELT])[SNOW_MELT][0]
    assert np.isnan(x).tolist() == [False, False, True, False, False, False]
    assert x[~np.isnan(x)] == pytest.approx(-2e-5)


def test_the_file_and_its_record_explain_the_sign_of_the_melting(tmp_path):
    write_fesom(tmp_path / "outdata", "m_ice_month", "m", months=1)
    write_fesom(tmp_path / "outdata", "sisn_mlt", "kg m-2 s-1", months=1, value=-2e-5)
    january(tmp_path, [SNOW_MELT])
    [file] = (tmp_path / "cmorized").rglob("snm_*.nc")
    with xr.open_dataset(file) as ds:
        cmip, note = ds["snm"].comment.split(" Note: ")
    assert cmip == explain(SNOW_MELT).description and "lways negative or zero" in cmip
    assert note.startswith("Melting is negative here")
    [record] = (tmp_path / "cmorized" / "records").glob("v*/*.json")
    said = json.loads(record.read_text())["note"]
    assert said["text"] == note and "Notz et al. (2016)" in said["reason"]


def test_the_monthly_thickness_is_weighted_by_the_ice_of_each_day(tmp_path):
    """Node 1 has ten days with ice: five with 1 m on 0.8 of the cell, five with 2 m on 0.2."""
    first = np.arange(31)[:, None] < 5
    fraction = np.where(first, 0.8, 0.2)
    write_daily(tmp_path, "a_ice", fraction)
    write_daily(tmp_path, "m_ice", fraction * np.where(first, 1.0, 2.0))
    x = january(tmp_path, [THICK_MONTH])[THICK_MONTH][0]
    assert x[1] == pytest.approx(1.2)
    assert np.isnan(x).tolist() == [False, False, True, False, False, False]


@pytest.mark.parametrize(
    ("branded", "name"),
    [
        ("seaIce.siu.tavg-u-hxy-si.mon.glb", "uice"),
        ("seaIce.siv.tavg-u-hxy-si.mon.glb", "vice"),
        ("seaIce.ts.tavg-u-hxy-si.mon.glb", "ist"),
    ],
)
def test_the_monthly_velocity_and_temperature_are_weighted_by_the_ice(tmp_path, branded, name):
    """Node 1 has ten days with ice, five on 0.8 of the cell and five on 0.2, and no value after."""
    first = np.arange(31)[:, None] < 5
    write_daily(tmp_path, "a_ice", np.where(first, 0.8, 0.2))
    write_daily(tmp_path, name, np.where(first, 250.0, 260.0))
    x = january(tmp_path, [branded])[branded][0]
    assert x[1] == pytest.approx(252.0)  # the plain mean of the ten days is 255
    assert x[0] == pytest.approx((250 * 0.8 * 5 + 260 * 0.2 * 26) / (0.8 * 5 + 0.2 * 26))
    assert np.isnan(x).tolist() == [False, False, True, False, False, False]


def test_the_monthly_depth_of_the_snow_is_its_volume_by_its_area(tmp_path):
    """Node 1 has ten days with ice: five with 0.4 m of snow on 0.8 of the cell, five with 0.1 m on
    0.2. Node 3 has bare ice after five days, node 4 all month."""
    first = np.arange(31)[:, None] < 5
    fraction = np.broadcast_to(np.where(first, 0.8, 0.2), (31, 6))
    depth = np.broadcast_to(np.where(first, 0.4, 0.1), (31, 6)).copy()
    depth[5:, 3] = depth[:, 4] = 0.0
    write_daily(tmp_path, "a_ice", fraction)
    write_daily(tmp_path, "m_snow", fraction * depth)
    x = january(tmp_path, [SNOW_DEPTH_MONTH])[SNOW_DEPTH_MONTH][0]
    assert x[1] == pytest.approx((0.4 * 0.8 + 0.1 * 0.2) / (0.8 + 0.2))
    assert x[3] == pytest.approx(0.4)  # with the days of bare ice it would be 0.17
    assert np.isnan(x).tolist() == [False, False, True, False, True, False]


@pytest.mark.parametrize("frequency", ["mon", "day"])
def test_the_fraction_on_the_atmospheres_grid_is_0_without_ice(tmp_path, frequency):
    branded = f"seaIce.siconca.tavg-u-hxy-u.{frequency}.glb"
    stream = {"mon": "oifs_1m", "day": "oifs_1d"}[frequency]
    options = {"hours": 24, "month": 1} if frequency == "day" else {}
    write(tmp_path / "outdata", f"ci@{stream}", MONTHLY_REMAPPED["ci"], value=0.25, **options)
    given = {"directory": "outdata", "years": [1850, 1850], "months": [1, 1]}
    [outcome] = run(RunFile.load(runfile(tmp_path, select=[branded], input=given)))
    assert outcome.error is None and outcome.path is not None
    with xr.open_dataset(outcome.path) as ds:
        assert ds["siconca"].units == "%" and ds["siconca"].values == pytest.approx(25.0)
        assert ds.sizes["time"] == (31 if frequency == "day" else 1)


def test_salt_and_heat_are_per_area_of_the_cell(tmp_path):
    """Node 1 has ice on ten days of 31. The heat is missing where there is none all month; the
    salt is 0 there, as CMIP wants it "over all_area_types"."""
    write_daily(tmp_path, "a_ice", 0.5)
    write_daily(tmp_path, "m_ice", 1.0)
    write_daily(tmp_path, "m_snow", 0.1)
    x = january(tmp_path, [SALT, SALT_DAY, HEAT, HEAT_DAY])
    share = np.array([1, 10 / 31, 0, 1, 1, 1])
    assert x[SALT][0] == pytest.approx(910 * 0.004 * share)
    assert x[SALT_DAY] == pytest.approx(910 * 0.004 * ICE)
    there = share > 0
    assert (np.isfinite(x[HEAT][0]) == there).all()
    assert x[HEAT][0][there] == pytest.approx((-0.1 * 290 * 3.34e5 * share)[there])
    assert (np.isfinite(x[HEAT_DAY]) == ICE).all()
    assert x[HEAT_DAY][ICE] == pytest.approx(-0.1 * 290 * 3.34e5)


def test_the_freeboard_is_that_of_floating_ice_weighted_by_its_area(tmp_path):
    """Node 1: five days with 2 m of ice and 0.3 m of snow on 0.8 of the cell, five with 1 m of
    ice and no snow on 0.2."""
    first = np.arange(31)[:, None] < 5
    fraction = np.where(first, 0.8, 0.2)
    write_daily(tmp_path, "a_ice", fraction)
    write_daily(tmp_path, "m_ice", fraction * np.where(first, 2.0, 1.0))
    write_daily(tmp_path, "m_snow", fraction * np.where(first, 0.3, 0.0))
    write_daily(tmp_path, "h_ice", np.where(first, 2.0, 1.0))
    write_daily(tmp_path, "h_snow_or_bare", np.where(first, 0.3, 0.0))
    got = january(tmp_path, [FREEBOARD, FREEBOARD_DAY])
    x = got[FREEBOARD][0]
    # Ice floats as deep as it displaces its own mass and that of the snow
    one, two = (2 - (910 * 2 + 290 * 0.3) / 1025), (1 - 910 / 1025)
    assert x[1] == pytest.approx(0.8 * one + 0.2 * two)
    day = got[FREEBOARD_DAY]
    assert (np.isfinite(day) == ICE).all()
    assert day[ICE] == pytest.approx(np.broadcast_to(np.where(first, one, two), ICE.shape)[ICE])
    assert np.isnan(x).tolist() == [False, False, True, False, False, False]


def test_sublimation_is_below_0_and_the_file_says_so(tmp_path):
    write_fesom(tmp_path / "outdata", "m_ice_month", "m", months=1, missing=[2])
    write_fesom(tmp_path / "outdata", "sisn_sbl", "kg m-2 s-1", months=1, value=-1e-6)
    x = january(tmp_path, [SUBLIMATION])[SUBLIMATION][0]
    assert np.isnan(x).tolist() == [False, False, True, False, False, False]
    assert x[~np.isnan(x)] == pytest.approx(-1e-6)
    [file] = (tmp_path / "cmorized").rglob("sbl_*.nc")
    with xr.open_dataset(file) as ds:
        assert "Note: Sublimation is negative here" in ds["sbl"].comment


@pytest.mark.parametrize("frequency", ["mon", "day"])
def test_sunlight_over_the_ice_is_missing_without_ice(tmp_path, frequency):
    """200 W m-2 on the first ten days, with ice on 0.8 of each cell, then 100 with 0.2. The
    first row of cells never has ice."""
    first = np.arange(31)[:, None, None] < 10
    for name, units, value in (("ssrd", "J m-2", (200, 100)), ("ci@oifs_1d", "1", (0.8, 0.2))):
        path = write(tmp_path / "outdata", name, units, value=0.0, hours=24, month=1)
        with xr.open_dataset(path, decode_times=False) as ds:
            ds = ds.load()
        x = ds[variable(name).in_file]
        x[:] = np.where(first, *value) * (3600 if units == "J m-2" else 1)
        if name.startswith("ci"):
            x[:, 0] = 0
        ds.to_netcdf(path, engine="netcdf4")
    branded = f"seaIce.rsds.tavg-u-hxy-si.{frequency}.glb"
    given = {"directory": "outdata", "years": [1850, 1850], "months": [1, 1]}
    [outcome] = run(RunFile.load(runfile(tmp_path, select=[branded], input=given)))
    assert outcome.error is None and outcome.path is not None
    with xr.open_dataset(outcome.path) as ds:
        x = ds["rsds"].transpose("time", "lat", "lon").values
    none = np.isnan(x).all(axis=(0, 2))
    assert none.sum() == 1 and (none[0] or none[-1]) and np.isfinite(x[:, ~none]).all()
    got = x[:, ~none][:, 0, 0]
    if frequency == "day":
        assert got == pytest.approx([200.0] * 10 + [100.0] * 21)
    else:
        assert got == pytest.approx([(200 * 0.8 * 10 + 100 * 0.2 * 21) / (0.8 * 10 + 0.2 * 21)])
