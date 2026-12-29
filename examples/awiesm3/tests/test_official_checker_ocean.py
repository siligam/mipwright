"""The official CMIP7 checker on the ocean's outputs, at the real grid size: 220509 CORE3
nodes with 47 levels (g236) and 426403 triangles (g238), one month.

A file of its own, so that it runs beside ``test_official_checker.py`` when the tests run in
parallel.
"""

import awiesm3
import pytest
import xarray as xr
from test_official_checker import KNOWN, KNOWN_IN_A_REGION, entry, findings
from test_run import runfile
from xios_files import (
    CORE3,
    CORE3_NODES,
    CORE3_TRIANGLES,
    FESOM_UNITS,
    mesh_diag,
    triangle_diag,
    write_fesom,
)

from mipwright.run import run
from mipwright.runfile import RunFile

FULL_SIZE = True  # the grids have as many cells as their labels say (conftest.py)

# REcoM on CORE3 (g236): the model description's mesh path is on Levante, so the run gets the
# same description with the path of a mesh written here.

# Daily outputs on all 47 levels are left out here: one January of one input is 1.3 GB (zooc
# reads three). The daily surface and 2D ones go through the checker at full size. So are the
# 3-hourly ones: a January is 0.4 GB, and test_subdaily_full_size.py has other 3-hourly means.
RECOM = sorted(
    k
    for k in awiesm3.recipes()
    if k.startswith(("ocnBgchem.", "ocean.", "seaIce."))
    and ".siconca." not in k  # on the atmosphere's grid
    and not ("-ol-" in k and ".day." in k)
    and ".3hr." not in k
    and "-hm-" not in k  # one number: test_one_number.py
)


@pytest.fixture(scope="module")
def checked_recom(tmp_path_factory) -> dict[str, dict[str, list[str]]]:
    base = tmp_path_factory.mktemp("checker-recom")
    model = awiesm3.model()
    for name, variable in sorted(model.readable().items()):
        source = name.partition("@")[0]
        daily_levels = variable.stream == "fesom_day" and variable.level_kind is not None
        correction = variable.units_correction
        if variable.grid == "core3" and (correction or source in FESOM_UNITS) and not daily_levels:
            units = correction.found if correction else FESOM_UNITS[source]
            write_fesom(
                base / "outdata",
                name,
                units,
                nodes=CORE3_NODES,
                months=1,
                days=31,
                interfaces=CORE3,
            )
        elif variable.stream == "fesom_tri_mon":
            write_fesom(
                base / "outdata",
                name,
                FESOM_UNITS[variable.in_file],
                nodes=CORE3_TRIANGLES,
                months=1,
                per_ring=640,
            )
    mesh_diag(base / "core3", interfaces=CORE3, nodes=CORE3_NODES)
    triangle_diag(base / "triangles", CORE3_TRIANGLES, per_ring=640)
    one_month = {
        "directory": "outdata",
        "years": [1850, 1850],
        "months": [1, 1],
        "grids": {"core3": "core3", "core3_triangles": "triangles"},
    }
    path = runfile(base, input=one_month, select=RECOM)  # 12 full-size months: ~2 GB
    outcomes = run(RunFile.load(path))
    assert [(o.branded, o.error) for o in outcomes] == [(b, None) for b in RECOM]
    sizes = {o.branded.split(".")[1]: dict(xr.open_dataset(o.path).sizes) for o in outcomes}
    assert sizes["dissic"] == {"time": 1, "lev": 47, "i": CORE3_NODES, "bnds": 2, "vertices": 16}
    assert sizes["fgco2"] == {"time": 1, "i": CORE3_NODES, "bnds": 2, "vertices": 16}
    assert sizes["tauuo"] == {"time": 1, "i": CORE3_TRIANGLES, "bnds": 2, "vertices": 3}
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
