"""Runoff, soil water and snow from OpenIFS, which writes 0 over the sea for them. Its soil
type says where that is, from a file to the finished output, its record and ``diagnose``."""

import json
import os

import numpy as np
import pytest
import xarray as xr
from test_run import runfile
from xios_files import MONTHLY_NATIVE, variable, write_native, write_soil_types

from mipwright.diagnose import diagnose
from mipwright.errors import MipwrightError
from mipwright.interactive import Workbench
from mipwright.run import run
from mipwright.runfile import RunFile

MRRO = "land.mrro.tavg-u-hxy-lnd.mon.glb"
OUTPUTS = {  # and a number for each, to tell them apart
    MRRO: 0.0,  # as in a desert
    "land.mrros.tavg-u-hxy-lnd.mon.glb": 1e-5,
    "land.mrso.tavg-u-hxy-lnd.mon.glb": 700.0,
    "landIce.snw.tavg-u-hxy-lnd.mon.glb": 40.0,
}
SEA = [0, 5, 31]  # of 32 cells


@pytest.fixture
def land(tmp_path):
    """A run file for ``mrro``, and the files for all four."""
    out = tmp_path / "outdata"
    for branded, value in OUTPUTS.items():
        name = branded.split(".")[1]
        options = {"monthly": True, "operation": "average", "value": value}
        write_native(out, name, MONTHLY_NATIVE[name], **options)
    write_soil_types(out, SEA)
    return run_file(tmp_path, [MRRO])


def run_file(base, select):
    given = {"directory": "outdata", "years": [1850, 1850]}
    return RunFile.load(runfile(base, select=select, input=given))


def test_each_output_has_its_numbers_on_land_and_none_over_the_sea(land, tmp_path):
    outcomes = run(run_file(tmp_path, list(OUTPUTS)))
    assert {o.branded: o.error for o in outcomes} == dict.fromkeys(OUTPUTS)
    for o in outcomes:
        assert o.warnings == () and o.summary is not None and o.summary.unmasked is None
        assert o.path is not None
        with xr.open_dataset(o.path) as ds:
            x = ds[o.branded.split(".")[1]].values
            assert x.shape == (12, 32)
            assert (np.isnan(x) == np.isin(np.arange(32), SEA)).all()
            assert x[~np.isnan(x)] == pytest.approx(OUTPUTS[o.branded])


def test_the_record_says_how_the_mask_was_made(land, tmp_path):
    [outcome] = run(land)
    assert outcome.path is not None
    [path] = (tmp_path / "cmorized" / "records").rglob(f"{outcome.path.stem}.json")
    record = json.loads(path.read_text())
    assert record["inputs"]["mrro"]["mask"] == "land: slt > 0, 29 of 32 cells"
    [file] = record["inputs"]["slt"]["files"]
    assert file in record["input_files"]


def test_another_mask_file_makes_the_output_out_of_date(land):
    [first] = run(land)
    assert first.error is None
    [again] = run(land, missing=True)
    assert again.kept
    file = land.input_directory / variable("slt").files.format(year=1850)
    os.utime(file, (0, 0))
    [changed] = run(land, missing=True)
    assert "slt" in str(changed.error)


def test_diagnose_shows_the_mask(land):
    notes = {s.name: s.notes for s in diagnose(land)[MRRO].stages}
    assert "mask land, slt > 0: slt: stream oifs_mon_static (its only stream)" in notes["recipe"]
    assert any(n.endswith("; mask land: slt > 0, 29 of 32 cells") for n in notes["read"])


def test_the_workbench_says_that_it_can_not(land):
    bench = Workbench("awiesm3-lr", {MRRO: "mrro"})
    with pytest.raises(MipwrightError, match=r"have a mask \(land\), which is made from files"):
        bench.read(MRRO)
