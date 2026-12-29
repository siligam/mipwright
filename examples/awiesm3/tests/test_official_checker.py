"""The official CMIP7 checker (cc-plugin-wcrp) as referee of what ``mipwright run`` writes.

mipwright's own checks say a file is right; this asks the checker CMIP7 data is published with.
The inputs are XIOS-like files on the real grid sizes (192 x 400, g271; 40320 native cells,
g235), so the grid checks see what they would on real output. The ocean's outputs are in
files of their own (``ocean_checker.py``). Every mandatory finding and
warning must be in ``KNOWN`` with the reason it isn't fixed; an entry no file triggers any more
must go. Informational findings are not tracked.
"""

import re

import pytest
from test_run import ATMOS, runfile
from xios_files import PLEV19, write, write_native

from mipwright.mips.cmip7 import vocab
from mipwright.run import run
from mipwright.runfile import RunFile

pytest.importorskip("compliance_checker")
from compliance_checker.suite import CheckSuite

FULL_SIZE = True  # the grids have as many cells as their labels say (conftest.py)
SUITE = "wcrp_cmip7:1.0"
WARNING = 2  # the checker's weights: 3 mandatory, 2 warning, 1 information
G271 = (192, 400)
G235 = {"rows": 160, "per_row": 252}  # 40320 cells, as the real native grid

# Finding names with the variable's name replaced by {var}, each with why it is still there.
KNOWN: dict[str, str] = {}

# Only for outputs of a region other than glb (ADR 0021). The registry has no grid for a model's
# grid cut to a region (its 30S-90S grid, g015, is one cell), so a cut file keeps its model's
# grid label, as AWI's own 30S-90S files do (cut from g122 and labelled g122, checked on Levante
# 2026-12-21). The checker then compares the cut file with the full grid. User's decision.
KNOWN_IN_A_REGION: dict[str, str] = {
    "[COORD011] Horizontal grid cell count": "fewer cells than the full grid the label names",
    "[COORD011] Registered grid region": "the grid label's region is glb",
}


def findings(path, variable: str) -> dict[str, list[str]]:
    """Mandatory findings and warnings of the official checker: name -> messages."""
    suite = CheckSuite()
    suite.load_all_available_checkers()
    results, errors = suite.run_all(suite.load_dataset(str(path)), [SUITE], skip_checks=[])[SUITE]
    assert not errors, errors  # the checker itself broke
    found = {}
    for r in results:
        passed, total = r.value if isinstance(r.value, tuple) else (r.value, True)
        if passed != total and r.weight >= WARNING:
            name = re.sub(rf"'{re.escape(variable)}'", "'{var}'", r.name)
            found[name] = list(r.msgs)
    return found


# The monthly means of daily extremes (ADR 0041).
DAILY_EXTREMES = [
    "atmos.sfcWind.tmaxavg-h10m-hxy-u.mon.glb",
    "atmos.tas.tmaxavg-h2m-hxy-u.mon.glb",
    "atmos.tas.tminavg-h2m-hxy-u.mon.glb",
]


@pytest.fixture(scope="module")
def checked(tmp_path_factory) -> dict[str, dict[str, list[str]]]:
    """Run every output for 1850 once; the checker's findings per output, by table entry
    (``tas_tmax``: tasmax and tasmin are both ``tas``)."""
    vocab.use()  # for the checker too, whatever is active for the account, if anything is
    base = tmp_path_factory.mktemp("checker")
    directory = base / "outdata"
    directory.mkdir()
    for name, units, kwargs in (
        ("2t", "K", {}),
        ("tisr", "J m-2", {"value": 3600.0 * 400}),
        ("tsr", "J m-2", {"value": 3600.0 * 300}),
        ("t", "K", {"levels": PLEV19}),
        ("sp", "Pa", {"value": 101325.0}),
    ):
        write(directory, name, units, year=1850, grid=G271, **kwargs)
    for name in ("tasmax", "tasmin"):
        write_native(directory, name, year=1850, **G235)
    write_native(directory, "sfcWindmax", "m s-1", year=1850, value=12.0, **G235)
    years = {"directory": "outdata", "years": [1850, 1850]}
    select = [*ATMOS, "atmos.sfcWind.tmax-h10m-hxy-u.day.glb", *DAILY_EXTREMES]
    path = runfile(base, input=years, select=select)
    outcomes = run(RunFile.load(path))
    assert [o.error for o in outcomes] == [None] * 9
    return {entry(o.branded): findings(o.path, o.branded.split(".")[1]) for o in outcomes}


def entry(branded: str) -> str:
    """``tas_tmax-h2m-hxy-u`` for ``atmos.tas.tmax-h2m-hxy-u.day.glb``."""
    _realm, variable, branding, *_ = branded.split(".")
    return f"{variable}_{branding}"


@pytest.mark.parametrize(
    "variable",
    [
        "rsut_tavg-u-hxy-u",
        "sfcWind_tmax-h10m-hxy-u",
        "sfcWind_tmaxavg-h10m-hxy-u",
        "ta_tavg-p19-hxy-air",
        "tas_tavg-h2m-hxy-u",
        "tas_tmax-h2m-hxy-u",
        "tas_tmaxavg-h2m-hxy-u",
        "tas_tmin-h2m-hxy-u",
        "tas_tminavg-h2m-hxy-u",
    ],
)
def test_only_known_findings(checked, variable):
    unknown = {k: v for k, v in checked[variable].items() if k not in KNOWN}
    assert not unknown, f"{variable}: the official checker reports new problems: {unknown}"


def test_every_known_finding_still_happens(checked):
    seen = {k for found in checked.values() for k in found}
    assert set(KNOWN) <= seen, f"fixed, remove from KNOWN: {sorted(set(KNOWN) - seen)}"
