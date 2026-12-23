"""The hourly outputs on a small grid, and the daily and monthly ones averaged from hourly files.

A file of its own, so that it runs beside ``test_subdaily.py`` when the tests run in parallel.
"""

from pathlib import Path

import pytest
from test_subdaily import OTHERS, check_small, write_small


@pytest.fixture(scope="module")
def small(tmp_path_factory) -> dict[str, Path]:
    return write_small(tmp_path_factory.mktemp("small-others"), OTHERS)


@pytest.mark.parametrize("branded", OTHERS)
def test_every_recipe(small, branded):
    check_small(small[branded], branded)
