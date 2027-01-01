"""The daily outputs of the atmosphere from OpenIFS's daily files, on its two grids, for one
January. Every input has another number, so that a mix-up shows. Those averaged from hourly files
are in ``test_subdaily_others.py``."""

from pathlib import Path

import awiesm3
import pytest
import xarray as xr
from test_official_checker import G235, G271, findings
from test_run import runfile
from xios_files import (
    DAILY_NATIVE,
    DAILY_REMAPPED,
    MODEL,
    PLEV19,
    write,
    write_native,
)

from mipwright.run import run
from mipwright.runfile import RunFile

FULL_SIZE = True  # the official checker counts the cells (conftest.py)
G = 9.80665  # m s-2, CMIP's standard gravity
JANUARY = {"directory": "outdata", "years": [1850, 1850], "months": [1, 1]}

INPUTS = {
    "2t@oifs_1d": 287.0,
    "2d@oifs_1d": 281.0,
    "sp@oifs_1d": 101325.0,  # 1000 hPa is above the ground, so nothing is left out
    "msl@oifs_1d": 101000.0,
    "10u@oifs_1d": 3.0,
    "10v@oifs_1d": -2.0,
    "t@oifs_1d_pl": 250.0,
    "u@oifs_1d_pl": 11.0,
    "v@oifs_1d_pl": 4.0,
    "q@oifs_1d_pl": 0.004,
    "w@oifs_1d_pl": 0.03,
    "z@oifs_1d_pl": 1500 * G,
    "prw": 25.0,
    "clivi": 0.02,
    "tclw@oifs_day": 0.05,
    "prc@oifs_day": 1e-5,
    "rls@oifs_day_rad": -53.0,
    "rss@oifs_day_rad": 160.0,
    "rldscs@oifs_day": 310.0,
    "rluscs@oifs_day": 397.0,
    "rsdscs@oifs_day": 245.0,
    "rsuscs@oifs_day": 30.0,
    "rsdt@oifs_day": 340.0,
    "rsut@oifs_day": 100.0,
    "rsutcs@oifs_day": 53.0,
    "rlut@oifs_day": 239.0,
    "rlutcs@oifs_day": 266.0,
}
WANT = {
    "tas_tavg-h2m-hxy-u": 287.0,
    "tdps_tavg-h2m-hxy-u": 281.0,
    "ps_tavg-u-hxy-u": 101325.0,
    "psl_tavg-u-hxy-u": 101000.0,
    "uas_tavg-h10m-hxy-u": 3.0,
    "vas_tavg-h10m-hxy-u": -2.0,
    "ta_tavg-p19-hxy-air": 250.0,
    "ua_tavg-p19-hxy-air": 11.0,
    "va_tavg-p19-hxy-air": 4.0,
    "zg_tavg-p19-hxy-air": 1500.0,
    "ta_tavg-700hPa-hxy-air": 250.0,
    "wap_tavg-500hPa-hxy-air": 0.03,
    "ta_tavg-850hPa-hxy-air": 250.0,
    "zg_tavg-500hPa-hxy-air": 1500.0,
    "zg_tavg-1000hPa-hxy-air": 1500.0,
    "zg_tavg-10hPa-hxy-air": 1500.0,
    "ua_tavg-10hPa-hxy-air": 11.0,
    "hus_tavg-p19-hxy-u": 0.004,
    "wap_tavg-p19-hxy-u": 0.03,
    "prw_tavg-u-hxy-u": 25.0,
    "clivi_tavg-u-hxy-u": 0.02,
    "clwvi_tavg-u-hxy-u": 0.07,
    "prc_tavg-u-hxy-u": 1e-5,
    "rls_tavg-u-hxy-u": -53.0,
    "rss_tavg-u-hxy-u": 160.0,
    "rldscs_tavg-u-hxy-u": 310.0,
    "rluscs_tavg-u-hxy-u": 397.0,
    "rsdscs_tavg-u-hxy-u": 245.0,
    "rsuscs_tavg-u-hxy-u": 30.0,
    "rsdt_tavg-u-hxy-u": 340.0,
    "rsut_tavg-u-hxy-u": 100.0,
    "rsutcs_tavg-u-hxy-u": 53.0,
    "rlut_tavg-u-hxy-u": 239.0,
    "rlutcs_tavg-u-hxy-u": 266.0,
}
# One of each sort for the official checker, which is slow: a year on 19 levels is 2 GB
CHECKED = [
    *("tas_tavg-h2m-hxy-u", "ps_tavg-u-hxy-u", "ta_tavg-p19-hxy-air", "wap_tavg-p19-hxy-u"),
    *("ta_tavg-700hPa-hxy-air", "zg_tavg-1000hPa-hxy-air", "ua_tavg-10hPa-hxy-air"),
    *("clwvi_tavg-u-hxy-u", "rls_tavg-u-hxy-u", "rlut_tavg-u-hxy-u"),
]


def branded(entry: str) -> str:
    realm = "aerosol" if "-10hPa-" in entry else "atmos"  # where CMIP7 has them
    return f"{realm}.{entry.replace('_', '.')}.day.glb"


def results(base: Path, entries, inputs) -> dict[str, Path]:
    for name, value in inputs.items():
        if name in DAILY_NATIVE:
            options = {"days": 31, "operation": "average", **G235}
            write_native(base / "outdata", name, DAILY_NATIVE[name], value=value, **options)
        else:
            levels = {"levels": PLEV19} if name.endswith("_pl") else {}
            options = {"hours": 24, "value": value, "grid": G271, **levels}
            write(base / "outdata", name, DAILY_REMAPPED[name], **options)
    select = [branded(e) for e in entries]
    outcomes = run(RunFile.load(runfile(base, rsut="rsut", input=JANUARY, select=select)))
    assert {o.branded: o.error for o in outcomes} == dict.fromkeys(select)
    assert not any(o.warnings for o in outcomes)
    paths = {o.branded: o.path for o in outcomes if o.path is not None}
    return {e: paths[branded(e)] for e in entries}


@pytest.fixture(scope="module")
def files(tmp_path_factory) -> dict[str, Path]:
    return results(tmp_path_factory.mktemp("daily"), WANT, INPUTS)


def test_every_output_from_these_files_is_here():
    streams = {"oifs_1d", "oifs_1d_pl", "oifs_day", "oifs_day_rad"}
    here = {n for n, v in MODEL.readable().items() if v.stream in streams and v.mask is None}
    here.remove("ci@oifs_1d")  # test_sea_ice.py
    assert set(INPUTS) == here  # those for land are in test_land_days_and_hours.py
    plain = {k for k in awiesm3.recipes() if k.startswith(("atmos.", "aerosol.")) and ".day." in k}
    plain = {k for k in plain if "-lnd." not in k and "-al-" not in k}  # test_model_levels.py
    others = {k for k in plain if "time_mean" in awiesm3.recipes()[k] or ".tm" in k}
    assert {branded(e) for e in WANT} == plain - others


@pytest.mark.parametrize("entry", sorted(WANT))
def test_the_number_and_the_days(files, entry):
    with xr.open_dataset(files[entry]) as ds:
        x = ds[entry.split("_")[0]]
        assert ds.sizes["time"] == 31
        assert "time_bnds" in ds
        if "p19" in entry:
            assert x.sizes["plev"] == 19 and not x.isnull().any()
        if "hPa" in entry:
            assert ds["plev"].item() == 100 * int(entry.split("-")[1].removesuffix("hPa"))
        assert float(x.min()) == pytest.approx(WANT[entry], rel=1e-4)
        assert float(x.max()) == pytest.approx(WANT[entry], rel=1e-4)


@pytest.mark.parametrize("entry", CHECKED)
def test_the_official_checker_finds_nothing(files, entry):
    assert findings(files[entry], entry.split("_")[0]) == {}


def test_wap_is_kept_below_the_ground_and_the_wind_is_not(tmp_path):
    """As their CMIP7 names say: daily ``wap`` is ``-u``, everywhere, the monthly one ``-air``."""
    entries = ["wap_tavg-p19-hxy-u", "ua_tavg-p19-hxy-air"]
    given = {"w@oifs_1d_pl": 0.03, "u@oifs_1d_pl": 11.0, "sp@oifs_1d": 90000.0}
    missing = {}
    for entry, path in results(tmp_path, entries, given).items():
        with xr.open_dataset(path) as ds:
            x = ds[entry.split("_")[0]].isel(time=0)
            gone = x.isnull().any([d for d in x.dims if d != "plev"])
            missing[entry[:3]] = ds["plev"].values[gone.values].tolist()
    assert missing == {"wap": [], "ua_": [100000.0, 92500.0]}
