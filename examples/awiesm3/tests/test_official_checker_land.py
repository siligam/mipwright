"""The official CMIP7 checker on the outputs for land, of LPJ-GUESS and of OpenIFS, and on the area
and the share of land of the atmosphere's cells, with as many cells as the real grids. Those from
daily, 3-hourly and hourly files are in ``test_land_days_and_hours.py``."""

import awiesm3
import pytest
from lpj_files import write_cells, write_lpj
from test_land_days_and_hours import from_days_or_hours
from test_official_checker import G235, KNOWN, findings
from test_run import runfile
from xios_files import (
    CORE3,
    CORE3_NODES,
    MODEL,
    MONTHLY_NATIVE,
    mesh_diag,
    write,
    write_height,
    write_land_share,
    write_native,
    write_soil_types,
)

from mipwright.mips.cmip7 import vocab
from mipwright.run import run
from mipwright.runfile import RunFile

FULL_SIZE = True  # the grid has as many cells as its label says (conftest.py)
DAYS_AND_HOURS = {b for b in awiesm3.recipes() if from_days_or_hours(b)}
LAND = [
    b
    for b in sorted(awiesm3.recipes())
    if b.startswith(("land.", "landIce.")) and b not in DAYS_AND_HOURS
]
AREAS = [b for b in sorted(awiesm3.recipes()) if b.startswith(("atmos.areacella.", "atmos.sftlf."))]


@pytest.fixture(scope="module")
def written(tmp_path_factory):
    vocab.use()
    base = tmp_path_factory.mktemp("land")
    for name, v in MODEL.readable().items():
        if v.reader == "lpj_guess":
            # litter has more in it than its coarse woody debris, for a difference above zero
            number = 1.0 if name in ("cLitterCwd", "nLitterCwd") else 1.5
            one = {"years": [1850]} if v.frequency == "day" else {}  # a row a day: 1 of the 5 years
            where = range(0, 40320, 40)
            write_lpj(base / "outdata", name, where, lambda *_, n=number: n, **one, **G235)
        elif v.mask is not None and v.grid == "oifs_native" and v.frequency == "mon":
            options = {"monthly": True, "operation": "average", "value": 1.5, **G235}
            write_native(base / "outdata", name, MONTHLY_NATIVE[name.partition("@")[0]], **options)
    write_soil_types(base / "outdata", slice(0, 28000), **G235)
    given = {
        "directory": "outdata",
        "years": [1850, 1850],
        "grids": {
            "lpj_guess": str(write_cells(base / "cells.nc", **G235)),
            "core3": str(mesh_diag(base / "core3", interfaces=CORE3, nodes=CORE3_NODES)),
            "lpj_guess_soil": str(base / "outdata"),
            "oifs_height": str(write_height(base / "height.nc", 100.0, **G235)),
            "oifs_land_share": str(write_land_share(base / "share.nc", 0.3, grid=(192, 400))),
            "oifs_regular_cells": str(write(base / "regular", "2t", "K", grid=(192, 400))),
        },
    }
    return {
        o.branded: o for o in run(RunFile.load(runfile(base, select=[*LAND, *AREAS], input=given)))
    }


@pytest.mark.parametrize("branded", [*LAND, *AREAS])
def test_the_checker_finds_nothing(written, branded):
    assert written[branded].error is None
    found = findings(written[branded].path, branded.split(".")[1])
    assert {n: m for n, m in found.items() if n not in KNOWN} == {}
