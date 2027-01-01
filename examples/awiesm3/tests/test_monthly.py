"""The monthly outputs of the atmosphere from OpenIFS's monthly files, on its two grids. Every
input has another number, so that a mix-up shows. Those averaged from hourly files are in
``test_subdaily.py``."""

from pathlib import Path

import awiesm3
import pytest
import xarray as xr
from test_official_checker import G235, G271, findings
from test_run import runfile
from xios_files import (
    MONTHLY_NATIVE,
    MONTHLY_REMAPPED,
    PLEV19,
    write,
    write_native,
)

from mipwright.run import run
from mipwright.runfile import RunFile

FULL_SIZE = True  # the official checker counts the cells (conftest.py)
G = 9.80665  # m s-2, CMIP's standard gravity

# On the regular grid: the inputs' numbers, and the output's
REGULAR = {
    "ps_tavg-u-hxy-u": ({"sp": 101325.0}, 101325.0),
    "psl_tavg-u-hxy-u": ({"msl": 101000.0}, 101000.0),
    "ts_tavg-u-hxy-u": ({"skt": 288.0}, 288.0),
    "tdps_tavg-h2m-hxy-u": ({"2d": 281.0}, 281.0),
    "uas_tavg-h10m-hxy-u": ({"10u": 3.0}, 3.0),
    "vas_tavg-h10m-hxy-u": ({"10v": -2.0}, -2.0),
    "prw_tavg-u-hxy-u": ({"tcwv": 25.0}, 25.0),
    "clivi_tavg-u-hxy-u": ({"tciw": 0.02}, 0.02),
    "clwvi_tavg-u-hxy-u": ({"tclw": 0.05, "tciw": 0.02}, 0.07),
    "hus_tavg-p19-hxy-u": ({"q": 0.004}, 0.004),
    "ua_tavg-p19-hxy-air": ({"u": 11.0, "sp": 101325.0}, 11.0),
    "va_tavg-p19-hxy-air": ({"v": 4.0, "sp": 101325.0}, 4.0),
    "wap_tavg-p19-hxy-air": ({"w": 0.03, "sp": 101325.0}, 0.03),
    "zg_tavg-p19-hxy-air": ({"z": 1500 * G, "sp": 101325.0}, 1500.0),
    "co2_tavg-p19-hxy-air": ({"co2": 6e-4, "sp": 101325.0}, 6e-4 * 28.9644 / 44.0095),
    "toz_tavg-u-hxy-u": ({"tco3": 0.0064245}, 0.003),  # 300 Dobson units of 2.1415e-5 kg m-2
}
# On the native grid, from monthly files
NATIVE = {
    "prc_tavg-u-hxy-u": ({"prc": 1e-5}, 1e-5),
    "lwp_tavg-u-hxy-u": ({"lwp": 0.05}, 0.05),
    "evspsbl_tavg-u-hxy-u": ({"evspsbl": 3e-5}, 3e-5),
    "tauu_tavg-u-hxy-u": ({"tauu": 0.1}, 0.1),
    "tauv_tavg-u-hxy-u": ({"tauv": 0.06}, 0.06),
    "rls_tavg-u-hxy-u": ({"rls": -53.0}, -53.0),
    "rss_tavg-u-hxy-u": ({"rss": 160.0}, 160.0),
    "rldscs_tavg-u-hxy-u": ({"rldscs": 310.0}, 310.0),
    "rluscs_tavg-u-hxy-u": ({"rluscs": 397.0}, 397.0),
    "rsdscs_tavg-u-hxy-u": ({"rsdscs": 245.0}, 245.0),
    "rsuscs_tavg-u-hxy-u": ({"rsuscs": 30.0}, 30.0),
    "rsdt_tavg-u-hxy-u": ({"rsdt": 340.0}, 340.0),
    "rsut_tavg-u-hxy-u": ({"rsut": 100.0}, 100.0),
    "rsutcs_tavg-u-hxy-u": ({"rsutcs": 53.0}, 53.0),
    "rlut_tavg-u-hxy-u": ({"rlut": 239.0}, 239.0),
    "rlutcs_tavg-u-hxy-u": ({"rlutcs": 266.0}, 266.0),
    "rtmt_tavg-u-hxy-u": ({"rsdt": 340.0, "rsut": 100.0, "rlut": 239.0}, 1.0),
}
WANT = {k: want for k, (_, want) in {**REGULAR, **NATIVE}.items()}


def branded(entry: str) -> str:
    realm = "aerosol" if entry.startswith(("lwp", "toz")) else "atmos"  # where CMIP7 has them
    return f"{realm}.{entry.replace('_', '.')}.mon.glb"


def results(base: Path, entries) -> dict[str, Path]:
    given = {"directory": "outdata", "years": [1850, 1850]}
    select = [branded(e) for e in entries]
    outcomes = run(RunFile.load(runfile(base, rsut="rsut", input=given, select=select)))
    assert {o.branded: o.error for o in outcomes} == dict.fromkeys(select)
    assert not any(o.warnings for o in outcomes)
    paths = {o.branded: o.path for o in outcomes if o.path is not None}
    return {e: paths[branded(e)] for e in entries}


@pytest.fixture(scope="module")
def files(tmp_path_factory) -> dict[str, Path]:
    """The outputs of 1850, at the real grid sizes."""
    base = tmp_path_factory.mktemp("monthly")
    for name, value in {n: x for given, _ in REGULAR.values() for n, x in given.items()}.items():
        levels = {"levels": PLEV19} if name in ("q", "u", "v", "w", "z", "co2") else {}
        units = MONTHLY_REMAPPED[name]
        write(base / "outdata", name, units, value=value, grid=G271, **levels)
    for name, value in {n: x for given, _ in NATIVE.values() for n, x in given.items()}.items():
        options = {"monthly": True, "operation": "average", **G235}
        write_native(base / "outdata", name, MONTHLY_NATIVE[name], value=value, **options)
    return results(base, [*REGULAR, *NATIVE])


@pytest.mark.parametrize("entry", sorted(WANT))
def test_the_number_and_the_months(files, entry):
    with xr.open_dataset(files[entry]) as ds:
        x = ds[entry.split("_")[0]]
        assert ds.sizes["time"] == 12
        assert "time_bnds" in ds
        if "p19" in entry:  # 1000 hPa is above the ground here, so nothing is left out
            assert x.sizes["plev"] == 19 and not x.isnull().any()
        assert float(x.min()) == pytest.approx(WANT[entry], rel=1e-4)
        assert float(x.max()) == pytest.approx(WANT[entry], rel=1e-4)


@pytest.mark.parametrize("entry", sorted(WANT))
def test_the_official_checker_finds_nothing(files, entry):
    assert findings(files[entry], entry.split("_")[0]) == {}


@pytest.mark.parametrize("name", ["clivi", "clwvi"])
def test_the_file_says_that_the_falling_snow_is_missing(files, name):
    with xr.open_dataset(files[f"{name}_tavg-u-hxy-u"]) as ds:
        cmip, note = ds[name].comment.split(" Note: ")
    assert "ONLY if the precipitating hydrometeor" in cmip
    assert "without the falling snow" in note


def test_every_output_of_cloud_ice_has_that_note():
    """At every frequency. A recipe that adds the snow needs its note taken out."""
    ice = {b for b in awiesm3.recipes() if b.split(".")[1] in ("cli", "clivi", "clwvi")}
    notes = awiesm3.model().notes
    assert len(ice) == 5
    assert {b for b, n in notes.items() if "without the falling snow" in n.text} == ice


def test_hus_is_kept_below_the_ground_and_the_wind_is_not(tmp_path):
    """As their CMIP7 names say: ``-u`` is everywhere, ``-air`` where there is air."""
    for name, value in (("q", 0.004), ("u", 11.0)):
        units = MONTHLY_REMAPPED[name]
        write(tmp_path / "outdata", name, units, value=value, grid=G271, levels=PLEV19)
    write(tmp_path / "outdata", "sp", "Pa", value=90000.0, grid=G271)
    written = results(tmp_path, ["hus_tavg-p19-hxy-u", "ua_tavg-p19-hxy-air"])
    missing = {}
    for entry, path in written.items():
        with xr.open_dataset(path) as ds:
            x = ds[entry.split("_")[0]].isel(time=0)
            gone = x.isnull().any([d for d in x.dims if d != "plev"])
            missing[entry[:3]] = ds["plev"].values[gone.values].tolist()
    assert missing == {"hus": [], "ua_": [100000.0, 92500.0]}
