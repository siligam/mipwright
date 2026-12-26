"""Fixtures of the AWI-ESM3 tests."""

import pytest
from small_grids import allow


@pytest.fixture(scope="module", autouse=True)
def small_grids(request):
    """Tests may use small grids, except in a module that says ``FULL_SIZE = True``."""
    if getattr(request.module, "FULL_SIZE", False):
        yield
        return
    with pytest.MonkeyPatch.context() as patch:
        allow(patch)
        yield
