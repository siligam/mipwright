"""The official CMIP7 checker on LPJ-GUESS's outputs, with as many cells as the real grid."""

import awiesm3
import pytest
from lpj_files import write_cells, write_lpj
from test_official_checker import G235, KNOWN, findings
from test_run import runfile
from xios_files import MODEL

from mipwright.run import run
from mipwright.runfile import RunFile
from mipwright.spec import vocab

FULL_SIZE = True  # the grid has as many cells as its label says (conftest.py)
LAND = [b for b in sorted(awiesm3.recipes()) if b.startswith("land.")]


@pytest.fixture(scope="module")
def written(tmp_path_factory):
    vocab.use()
    base = tmp_path_factory.mktemp("land")
    for name, v in MODEL.readable().items():
        if v.reader == "lpj_guess":
            write_lpj(base / "outdata", name, range(0, 40320, 40), lambda y, m, c: 1.5, **G235)
    given = {
        "directory": "outdata",
        "years": [1850, 1850],
        "grids": {"lpj_guess": str(write_cells(base / "cells.nc", **G235))},
    }
    return {o.branded: o for o in run(RunFile.load(runfile(base, select=LAND, input=given)))}


@pytest.mark.parametrize("branded", LAND)
def test_the_checker_finds_nothing(written, branded):
    assert written[branded].error is None
    found = findings(written[branded].path, branded.split(".")[1])
    assert {n: m for n, m in found.items() if n not in KNOWN} == {}
