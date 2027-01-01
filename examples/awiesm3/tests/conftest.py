"""Fixtures of the AWI-ESM3 tests."""

import tempfile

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


@pytest.fixture
def temporary_files_here(tmp_path, monkeypatch):
    """The processes a test starts keep their temporary files in its ``tmp_path``. For tests that
    kill them: a killed process can't delete its own, and pytest deletes these."""
    tempfile.gettempdir()  # remembered from here on, so this process keeps the usual folder
    monkeypatch.setenv("TMPDIR", str(tmp_path))
