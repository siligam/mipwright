"""The official CMIP7 checker (cc-plugin-wcrp) as referee of what ``mipwright run`` writes.

mipwright's own checks say a file is right; this asks the checker CMIP7 data is published with.
The inputs are XIOS-like files on the real grid sizes (192 x 400, g271; 40320 native cells,
g235; 220509 CORE3 nodes with 47 levels, g236, one month), so the grid checks see what they
would on real output. Every mandatory finding and
warning must be in ``KNOWN`` with the reason it isn't fixed; an entry no file triggers any more
must go. Informational findings are not tracked.
"""

import re

import awiesm3
import pytest
import xarray as xr
import yaml
from test_run import ATMOS, runfile
from xios_files import CORE3, CORE3_NODES, PLEV19, mesh_diag, write, write_fesom, write_native

from mipwright.run import RunFile, run
from mipwright.spec import vocab

pytest.importorskip("compliance_checker")
from compliance_checker.suite import CheckSuite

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


# The monthly means of daily extremes (ADR 0041), not in the example's recipes yet.
DAILY_EXTREMES = {
    "atmos.sfcWind.tmaxavg-h10m-hxy-u.mon.glb": "time_mean(sfcWindmax)",
    "atmos.tas.tmaxavg-h2m-hxy-u.mon.glb": "time_mean(tasmax)",
    "atmos.tas.tminavg-h2m-hxy-u.mon.glb": "time_mean(tasmin)",
}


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
    recipes = base / "recipes.yaml"
    recipes.write_text(yaml.safe_dump(yaml.safe_load(recipes.read_text()) | DAILY_EXTREMES))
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


# REcoM on CORE3 (g236): the model description's mesh path is on Levante, so the run gets the
# same description with the path of a mesh written here.

# Daily outputs on all 47 levels are left out here: one January of one input is 1.3 GB (zooc
# reads three). The daily surface and 2D ones go through the checker at full size.
RECOM = sorted(
    k
    for k in awiesm3.recipes()
    if k.startswith(("ocnBgchem.", "ocean.")) and not ("-ol-" in k and ".day." in k)
)


# The files' units of the CORE3 inputs that need no correction.
FILE_UNITS = {"hnode": "m"}


@pytest.fixture(scope="module")
def checked_recom(tmp_path_factory) -> dict[str, dict[str, list[str]]]:
    base = tmp_path_factory.mktemp("checker-recom")
    model = awiesm3.model()
    for name, variable in sorted(model.readable().items()):
        daily_levels = variable.stream == "fesom_day" and variable.level_kind is not None
        correction = variable.units_correction
        if variable.grid == "core3" and (correction or name in FILE_UNITS) and not daily_levels:
            units = correction.found if correction else FILE_UNITS[name]
            write_fesom(
                base / "outdata",
                name,
                units,
                nodes=CORE3_NODES,
                months=1,
                days=31,
                interfaces=CORE3,
            )
    mesh_diag(base / "core3", interfaces=CORE3, nodes=CORE3_NODES)
    one_month = {
        "directory": "outdata",
        "years": [1850, 1850],
        "months": [1, 1],
        "grids": {"core3": "core3"},
    }
    path = runfile(base, input=one_month, select=RECOM)  # 12 full-size months: ~2 GB
    outcomes = run(RunFile.load(path))
    assert [(o.branded, o.error) for o in outcomes] == [(b, None) for b in RECOM]
    sizes = {o.branded.split(".")[1]: dict(xr.open_dataset(o.path).sizes) for o in outcomes}
    assert sizes["dissic"] == {"time": 1, "lev": 47, "i": CORE3_NODES, "bnds": 2, "vertices": 16}
    assert sizes["fgco2"] == {"time": 1, "i": CORE3_NODES, "bnds": 2, "vertices": 16}
    return {o.branded: findings(o.path, o.branded.split(".")[1]) for o in outcomes}


def regional(branded: str) -> bool:
    return not branded.endswith(".glb")


@pytest.mark.parametrize("branded", RECOM, ids=entry)
def test_recom_only_known_findings(checked_recom, branded):
    known = {**KNOWN, **KNOWN_IN_A_REGION} if regional(branded) else KNOWN
    unknown = {k: v for k, v in checked_recom[branded].items() if k not in known}
    assert not unknown, f"{branded}: the official checker reports new problems: {unknown}"


def test_every_known_regional_finding_still_happens(checked_recom):
    seen = {k for b, found in checked_recom.items() if regional(b) for k in found}
    assert set(KNOWN_IN_A_REGION) <= seen, (
        f"fixed, remove from KNOWN_IN_A_REGION: {sorted(set(KNOWN_IN_A_REGION) - seen)}"
    )
