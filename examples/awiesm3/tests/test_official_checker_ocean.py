"""The official CMIP7 checker on the ocean's physical outputs.

At the real grid size, one month: ``ocean_checker.py``.
"""

import pytest
from ocean_checker import outputs, unknown, written_and_checked
from test_official_checker import entry
from xios_files import CORE3_TRIANGLES

FULL_SIZE = True  # the grids have as many cells as their labels say (conftest.py)
SELECT = outputs("ocean")


@pytest.fixture(scope="module")
def checked(tmp_path_factory) -> dict[str, dict[str, list[str]]]:
    found, sizes = written_and_checked(tmp_path_factory.mktemp("checker"), SELECT)
    [tauuo] = [s for b, s in sizes.items() if b.split(".")[1] == "tauuo"]
    assert tauuo == {"time": 1, "i": CORE3_TRIANGLES, "bnds": 2, "vertices": 3}
    return found


@pytest.mark.parametrize("branded", SELECT, ids=entry)
def test_recom_only_known_findings(checked, branded):
    new = unknown(branded, checked[branded])
    assert not new, f"{branded}: the official checker reports new problems: {new}"
