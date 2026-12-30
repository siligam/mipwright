"""Means over ten years: from FESOM's monthly means to one value for each decade (ADR 0084)."""

from dataclasses import replace

import awiesm3
import numpy as np
import pytest
import xarray as xr
from test_official_checker import findings
from test_run import runfile
from xios_files import FESOM_UNITS, mesh_diag, triangle_diag, variable, write_fesom

from mipwright.diagnose import diagnose
from mipwright.run import run
from mipwright.runfile import RunFile
from mipwright.status import status
from mipwright.write import time_covered, years_covered

SELECT = sorted(b for b in awiesm3.recipes() if ".dec." in b)
INPUTS = {"temp": "degC", "salt": FESOM_UNITS["salt"], "hnode": "m", "volo": "m3"}
YEARS = range(1850, 1870)
# Month by month the value is the year, so the mean over a decade has every day of a leap year.
DAYS = np.array([366 if y % 4 == 0 else 365 for y in YEARS])
MEANS = [np.average(np.array(YEARS)[d], weights=DAYS[d]) for d in (slice(10), slice(10, 20))]


@pytest.fixture(scope="module")
def base(tmp_path_factory):
    base = tmp_path_factory.mktemp("decades")
    for year in YEARS:
        for name, units in INPUTS.items():
            write_fesom(base / "outdata", name, units, year=year, value=year)
        for name in ("tx_sur@fesom_tri_mon", "ty_sur@fesom_tri_mon"):
            units = FESOM_UNITS[variable(name).in_file]
            write_fesom(base / "outdata", name, units, year=year, value=year)
    mesh_diag(base / "core3")
    triangle_diag(base / "triangles")
    return base


def described(base, years, select=SELECT) -> RunFile:
    grids = {"core3": "core3", "core3_triangles": "triangles"}
    given = {"directory": "outdata", "years": list(years), "grids": grids}
    return RunFile.load(runfile(base, input=given, select=select))


@pytest.fixture(scope="module")
def written(base):
    return {o.branded: o for o in run(described(base, (1850, 1869)))}


@pytest.mark.parametrize("branded", SELECT)
def test_each_decade_is_one_value(written, branded):
    outcome = written[branded]
    assert outcome.error is None and outcome.path is not None, outcome.error
    # 1864: the decade from 1860 has a day more in its first half, so its middle is 1864-12-31T12
    assert outcome.path.name.endswith("_1855-1864.nc")
    name = branded.split(".")[1]
    factor = {"masscello": 1030.0, "masso": 1030.0}.get(name, 1.0)
    with xr.open_dataset(outcome.path) as ds:
        edges = ds["time_bnds"].values.astype("datetime64[D]").astype(str).tolist()
        assert edges == [["1850-01-01", "1860-01-01"], ["1860-01-01", "1870-01-01"]]
        assert ds.attrs["frequency"] == "dec"
        got = ds[name]
        if name == "volcello":  # each cell has its own area
            ratio = (got[1] / got[0]).values[(got[0] > 0).values]  # not where there is no water
            assert ratio.size
            np.testing.assert_allclose(ratio, MEANS[1] / MEANS[0], rtol=1e-6)
            return
        for step, mean in enumerate(MEANS):
            np.testing.assert_allclose(got[step].values, mean * factor, rtol=1e-6)


@pytest.mark.parametrize("branded", SELECT)
def test_the_official_checker_finds_nothing(written, branded):
    found = findings(written[branded].path, branded.split(".")[1])
    found.pop("[COORD011] Horizontal grid cell count", None)  # six nodes, not CORE3's
    assert found == {}


def test_a_decade_that_isnt_complete_is_refused(base):
    [volo] = [b for b in SELECT if ".volo." in b]
    [outcome] = run(described(base, (1850, 1861), [volo]))
    assert "gap or partial dec): 1860-1869: steps from 1860-01-01" in str(outcome.error)
    d = diagnose(described(base, (1855, 1864), [volo]))  # ten years, but of two decades
    assert not d.ok and "1850-1859" in str(d) and "1860-1869" in str(d)


@pytest.mark.parametrize("last", [1859, 1869])
def test_status_knows_the_decades_of_a_file(base, tmp_path, last):
    [volo] = [b for b in SELECT if ".volo." in b]
    runs = replace(described(base, (1850, last), [volo]), output_root=tmp_path)
    [outcome] = run(runs)
    assert outcome.error is None and outcome.path is not None, outcome.error
    assert years_covered(outcome.path, "dec") == (1850, last)
    [one] = status(runs).outputs
    assert (one.state, one.why) == ("done", ())
    other = replace(runs, years=(1860, 1879))
    [one] = status(other).outputs
    assert one.state == ("out of date" if last == 1869 else "missing")


def test_each_middle_a_decade_can_have():
    for year in range(1850, 2200, 10):
        middle = str(xr.date_range(f"{year}", periods=2, freq="10YS").to_series().mean().year)
        name = f"thetao_{middle}-{middle}.nc"
        assert time_covered(name, "dec") == (str(year), str(year + 9))
        assert time_covered(name, "yr") == (middle, middle)
