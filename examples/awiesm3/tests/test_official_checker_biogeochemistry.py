"""The official CMIP7 checker on the outputs of the ocean's biogeochemistry (REcoM).

At the real grid size, one month: ``ocean_checker.py``.
"""

import pytest
from ocean_checker import outputs, regional, unknown, written_and_checked
from test_official_checker import KNOWN_IN_A_REGION, entry
from xios_files import CORE3_NODES

FULL_SIZE = True  # the grids have as many cells as their labels say (conftest.py)
SELECT = outputs("ocnBgchem")


@pytest.fixture(scope="module")
def checked(tmp_path_factory) -> dict[str, dict[str, list[str]]]:
    found, sizes = written_and_checked(tmp_path_factory.mktemp("checker"), SELECT)
    # The last one of a variable, if it has several (monthly and daily, or a region).
    by_variable = {b.split(".")[1]: s for b, s in sizes.items()}
    nodes = {"time": 1, "i": CORE3_NODES, "bnds": 2, "vertices": 16}
    assert by_variable["dissic"] == {**nodes, "lev": 47}
    assert by_variable["fgco2"] == nodes
    return found


@pytest.mark.parametrize("branded", SELECT, ids=entry)
def test_recom_only_known_findings(checked, branded):
    new = unknown(branded, checked[branded])
    assert not new, f"{branded}: the official checker reports new problems: {new}"


def test_every_known_regional_finding_still_happens(checked):
    seen = {k for b, found in checked.items() if regional(b) for k in found}
    assert set(KNOWN_IN_A_REGION) <= seen, (
        f"fixed, remove from KNOWN_IN_A_REGION: {sorted(set(KNOWN_IN_A_REGION) - seen)}"
    )
