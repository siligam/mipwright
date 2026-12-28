"""The MIP profile: which era a process uses, and that the core asks it (ADR 0061)."""

import pytest

from mipwright import mip, versions
from mipwright.cli import main
from mipwright.errors import MipwrightError
from mipwright.runfile import _use_cmip


class OtherEra:
    """As little of an era as these tests need."""

    era = "cmip99"

    def listing(self) -> str:
        return "tables of cmip99"

    def grids(self, cells=None):
        return [("x1", 12, "globe", "twelve cells")]


@pytest.fixture
def two_eras(monkeypatch):
    """CMIP7 and another one are installed, and none is in use yet."""
    eras = {"cmip7": mip.active(), "cmip99": OtherEra()}
    monkeypatch.setattr(mip.plugins, "load", lambda group: eras)
    monkeypatch.setattr(mip._InUse, "profile", None)


def test_cmip7_is_the_default(two_eras):
    assert mip.active().era == "cmip7"


def test_one_era_per_process(two_eras):
    mip.use("cmip7")
    with pytest.raises(MipwrightError, match="one process can't use cmip99 as well"):
        mip.use("cmip99")


def test_an_unknown_era_in_a_run_file_names_the_installed_ones(two_eras):
    assert _use_cmip({"era": "cmip8"}) == [
        "cmip.era: no MIP profile 'cmip8'; installed: cmip7, cmip99"
    ]


def test_the_commands_ask_the_era_in_use(two_eras, capsys):
    mip.use("cmip99")
    assert versions.listing() == "tables of cmip99"
    assert main(["grids"]) == 0
    assert capsys.readouterr().out.startswith("x1")
