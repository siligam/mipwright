"""The official CMIP7 checker on the outputs of the sea ice.

At the real grid size, one month: ``ocean_checker.py``.
"""

import pytest
from ocean_checker import outputs, unknown, written_and_checked
from test_official_checker import entry
from xios_files import CORE3_NODES

FULL_SIZE = True  # the grids have as many cells as their labels say (conftest.py)
SELECT = outputs("seaIce")


@pytest.fixture(scope="module")
def checked(tmp_path_factory) -> dict[str, dict[str, list[str]]]:
    found, sizes = written_and_checked(tmp_path_factory.mktemp("checker"), SELECT)
    assert all(s["i"] == CORE3_NODES for s in sizes.values()), sizes
    return found


@pytest.mark.parametrize("branded", SELECT, ids=entry)
def test_recom_only_known_findings(checked, branded):
    new = unknown(branded, checked[branded])
    assert not new, f"{branded}: the official checker reports new problems: {new}"
