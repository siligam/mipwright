"""The outputs for land made from OpenIFS's daily, 3-hourly and hourly files, for one January, with
as many cells as the real grid. Every input has another number, so that a mix-up shows, and has it
over the sea too, where the output must have none."""

import awiesm3
import numpy as np
import pytest
import xarray as xr
from test_official_checker import G235, KNOWN, findings
from test_run import runfile
from xios_files import (
    DAILY_NATIVE,
    MODEL,
    SUBDAILY_UNITS,
    subdaily,
    variable,
    write_native,
    write_soil_types,
)

from mipwright.mips.cmip7 import vocab
from mipwright.recipe import parse
from mipwright.run import run
from mipwright.runfile import RunFile
from mipwright.stages import Plugins

FULL_SIZE = True  # the official checker counts the cells (conftest.py)
JANUARY = {"directory": "outdata", "years": [1850, 1850], "months": [1, 1]}
SEA = slice(0, 28000)
OPERATIONS = Plugins.installed().operations
FIELDS = MODEL.grid_fields()

INPUTS = {
    "evspsbl_land": 1e-5,
    "mrrob": 2e-5,
    "mrso@oifs_day_land": 700.0,
    "mrsol10@oifs_day_mrsol10": 25.0,
    "snw@oifs_day": 40.0,
    "snm": 3e-5,
    "src": 0.0002,
    "tsns": 265.0,
    "mrro@oifs_3h_land": 5e-5,
    "mrros@oifs_3h_land": 4e-5,
    "mrsol100": 240.0,
    "mrsol10@oifs_3h_mrsol10_pt": 26.0,
    "rsds_land": 180.0,
    "rsus_land": 30.0,
    "clt_land": 60.0,
    "pr_land": 6e-5,
    "prsn_land": 1e-5,
}
CHANGES = [f"land.{name}.tavg-u-hxy-lnd.day.glb" for name in ("dcw", "dslw", "dsn")]
"""Always 0 here, where every day has the same number. ``test_change_since_the_day_before.py`` has
others."""
STEPS = {"mon": 1, "day": 31, "3hr": 248}
WANT = {
    "atmos.evspsbl.tavg-u-hxy-lnd.day.glb": 1e-5,
    "atmos.ts.tavg-u-hxy-lnd.day.glb": 265.0,
    "atmos.clt.tavg-u-hxy-lnd.day.glb": 60.0,
    "atmos.prra.tavg-u-hxy-lnd.day.glb": 5e-5,
    **dict.fromkeys(CHANGES, 0.0),
    "land.mrro.tavg-u-hxy-lnd.day.glb": 5e-5,
    "land.mrro.tavg-u-hxy-lnd.3hr.glb": 5e-5,
    "land.mrros.tavg-u-hxy-lnd.day.glb": 4e-5,
    "land.mrros.tavg-u-hxy-lnd.3hr.glb": 4e-5,
    "land.mrrob.tavg-u-hxy-lnd.day.glb": 2e-5,
    "land.mrso.tavg-u-hxy-lnd.day.glb": 700.0,
    "land.mrsol.tavg-d10cm-hxy-lnd.day.glb": 25.0,
    "land.mrsol.tpt-d10cm-hxy-lnd.3hr.glb": 26.0,
    "land.mrsol.tavg-d100cm-hxy-lnd.3hr.glb": 240.0,
    "land.mrtws.tavg-u-hxy-lnd.day.glb": 740.2,  # 0.2 mm of water on the leaves is 0.2 kg m-2
    "land.mrtws.tavg-u-hxy-lnd.mon.glb": 740.2,
    "land.rsds.tavg-u-hxy-lnd.mon.glb": 180.0,
    "land.rsus.tavg-u-hxy-lnd.mon.glb": 30.0,
    "landIce.snm.tavg-u-hxy-lnd.day.glb": 3e-5,
    "landIce.snm.tavg-u-hxy-lnd.mon.glb": 3e-5,
    "landIce.snw.tavg-u-hxy-lnd.day.glb": 40.0,
}


def from_days_or_hours(branded: str) -> bool:
    """Whether the recipe reads something for land only, or for land and sea in the files for land,
    from OpenIFS's daily, 3-hourly or hourly files."""
    names = parse(awiesm3.recipes()[branded], MODEL.inputs(), OPERATIONS, FIELDS).inputs
    names = [n for n in names if n not in FIELDS and n not in MODEL.derived]
    read = [MODEL.resolve(n, branded.split(".")[3]) for n in names]
    own = [v for v in read if v.grid == "oifs_native" and v.frequency != "mon"]
    return any(v.mask or v.in_file == "srfrad" for v in own)


@pytest.fixture(scope="module")
def written(tmp_path_factory):
    vocab.use()
    base = tmp_path_factory.mktemp("land-days")
    for name, value in INPUTS.items():
        v = variable(name)
        if v.frequency == "day":
            options = {"days": 31, "operation": "average"}
            units = DAILY_NATIVE[name]
        else:
            options, units = subdaily(v.stream), SUBDAILY_UNITS[v.in_file]
        write_native(base / "outdata", name, units, value=value, **options, **G235)
    write_soil_types(base / "outdata", SEA, **G235)
    outcomes = run(RunFile.load(runfile(base, select=list(WANT), input=JANUARY)))
    assert {o.branded: o.error for o in outcomes} == dict.fromkeys(WANT)
    assert {o.branded for o in outcomes if o.warnings} == set(CHANGES)  # no December before
    return {o.branded: o.path for o in outcomes if o.path is not None}


def test_every_output_and_every_input_is_here():
    native = {n: v for n, v in MODEL.readable().items() if v.grid == "oifs_native"}
    masked = {n: v for n, v in native.items() if v.mask and v.frequency != "mon"}
    assert set(INPUTS) == set(masked)
    # srfrad is for land and sea: test_subdaily.py
    here = {b for b in awiesm3.recipes() if from_days_or_hours(b)}
    assert set(WANT) == here - {"land.srfrad.tavg-u-hxy-u.3hr.glb"}


@pytest.mark.parametrize("branded", sorted(WANT))
def test_the_number_on_land_and_none_over_the_sea(written, branded):
    _realm, name, branding, frequency, _region = branded.split(".")
    with xr.open_dataset(written[branded]) as ds:
        x = ds[name]
        point = branding.startswith("tpt")
        assert ds.sizes["time"] == STEPS[frequency] - point  # the snapshot of February 1st is cut
        assert ("time_bnds" in ds) != point
        values = x.values
    assert np.isnan(values[:, SEA]).all()
    first = 1 if branded in CHANGES else 0
    assert np.isnan(values[:first]).all()
    np.testing.assert_allclose(values[first:, SEA.stop :], WANT[branded], rtol=1e-4)


@pytest.mark.parametrize("branded", sorted(WANT))
def test_the_checker_finds_nothing(written, branded):
    found = findings(written[branded], branded.split(".")[1])
    assert {n: m for n, m in found.items() if n not in KNOWN} == {}
