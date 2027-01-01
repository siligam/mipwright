"""The official CMIP7 checker on the ocean's outputs, at the real grid size: 220509 CORE3
nodes with 47 levels (g236) and 426403 triangles (g238), one month.

Writing and checking them all takes minutes, and the tests of one file run one after the other.
So each realm has a test file of its own, which can run beside the others:
``test_official_checker_ocean.py``, ``test_official_checker_biogeochemistry.py`` and
``test_official_checker_sea_ice.py``.
"""

import awiesm3
import xarray as xr
from test_official_checker import KNOWN, KNOWN_IN_A_REGION, findings
from test_run import runfile
from xios_files import (
    CORE3,
    CORE3_NODES,
    CORE3_TRIANGLES,
    FESOM_UNITS,
    mesh_diag,
    triangle_diag,
    triangle_mesh,
    write_basins,
    write_fesom,
)

from mipwright.run import run
from mipwright.runfile import RunFile

type Findings = dict[str, list[str]]
type Sizes = dict[str, int]


def outputs(realm: str) -> list[str]:
    """The realm's outputs that are checked at full size.

    Daily outputs on all 47 levels are left out: one January of one input is 1.3 GB (zooc reads
    three). The daily surface and 2D ones are in. The 3-hourly ones are left out too: a
    January is 0.4 GB, and test_subdaily_full_size.py has other 3-hourly means. Means of one
    year or ten need all of their months: test_ocean_means.py and test_ten_years.py."""
    return sorted(
        k
        for k, recipe in awiesm3.recipes().items()
        if k.startswith(f"{realm}.")
        and ".siconca." not in k  # this and rsds are on the atmosphere's grid
        and ".rsds." not in k
        and not ("-ol-" in k and ".day." in k)
        and ".3hr." not in k
        and ".yr." not in k
        and ".dec." not in k
        and "-hm-" not in k  # one number: test_one_number.py
        and not ("regrid_" in recipe or "@one_degree" in k)  # the waves: test_waves.py
    )


def written_and_checked(base, select: list[str]) -> tuple[dict[str, Findings], dict[str, Sizes]]:
    """Run the outputs for one January: the checker's findings and the sizes, per output.

    The model description's mesh path is on Levante, so the run gets the same description with
    the path of a mesh written here."""
    model = awiesm3.model()
    transports = any("-hyb-" in k for k in select)  # nothing else has layers on the triangles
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
        elif variable.stream == "fesom_tri_mon" and (transports or variable.level_kind is None):
            write_fesom(
                base / "outdata",
                name,
                correction.found if correction else FESOM_UNITS[source],
                nodes=CORE3_TRIANGLES,
                months=1,
                per_ring=640,
                interfaces=CORE3,
            )
    write_basins(mesh_diag(base / "core3", interfaces=CORE3, nodes=CORE3_NODES), CORE3_NODES)
    triangle_diag(base / "triangles", CORE3_TRIANGLES, per_ring=640, interfaces=CORE3)
    write_basins(base / "triangles", triangle_mesh(CORE3_TRIANGLES, 640)[0].size)
    one_month = {
        "directory": "outdata",
        "years": [1850, 1850],
        "months": [1, 1],
        "grids": {"core3": "core3", "core3_triangles": "triangles"},
    }
    path = runfile(base, input=one_month, select=select)
    outcomes = run(RunFile.load(path))
    assert [o.branded for o in outcomes] == select
    failed = {o.branded: o.error for o in outcomes if o.error is not None}
    assert not failed, failed
    sizes = {}
    for o in outcomes:
        with xr.open_dataset(o.path) as ds:
            sizes[o.branded] = {str(name): n for name, n in ds.sizes.items()}
    return {o.branded: findings(o.path, o.branded.split(".")[1]) for o in outcomes}, sizes


def regional(branded: str) -> bool:
    return not branded.endswith(".glb")


def unknown(branded: str, found: Findings) -> Findings:
    """The findings that are not known for this output."""
    known = {**KNOWN, **KNOWN_IN_A_REGION} if regional(branded) else KNOWN
    return {k: v for k, v in found.items() if k not in known}
