"""OpenIFS writes 0 over the sea for what only land has. Its soil type says where that is, from a
file to the finished output, its record and ``diagnose``."""

import json
import os
from dataclasses import replace

import awiesm3
import numpy as np
import pytest
import xarray as xr
from test_run import runfile
from xios_files import native, variable, write_native

from mipwright import stages
from mipwright.diagnose import diagnose
from mipwright.errors import MipwrightError
from mipwright.interactive import Workbench
from mipwright.run import run
from mipwright.runfile import RunFile

MRRO = "land.mrro.tavg-u-hxy-lnd.mon.glb"
SEA = [0, 5, 31]  # of 32 cells


@pytest.fixture
def land(tmp_path, monkeypatch):
    """A run file for ``mrro``. evspsbl stands in for the runoff: AWI-ESM3 has no recipe for it."""
    model = awiesm3.model()
    evspsbl = replace(model.variables["evspsbl"], mask="land")
    changed = replace(model, variables={**model.variables, "evspsbl": evspsbl})
    monkeypatch.setattr(stages, "model_description", lambda found, name: changed)
    out = tmp_path / "outdata"
    monthly = {"monthly": True, "operation": "average"}
    write_native(out, "evspsbl", "kg m-2 s-1", value=0.0, **monthly)
    soil = native("slt", "1", value=2.0, **monthly)
    soil["slt"][:, SEA] = 0.0
    soil.to_netcdf(out / variable("slt").files.format(year=1850), engine="netcdf4")
    path = runfile(tmp_path, select=[MRRO], input={"directory": "outdata", "years": [1850, 1850]})
    (tmp_path / "recipes.yaml").write_text(f"{MRRO}: evspsbl\n")
    return RunFile.load(path)


def test_the_sea_is_missing_in_the_file_and_the_record_says_why(land, tmp_path):
    [outcome] = run(land)
    assert outcome.error is None and outcome.path is not None
    assert outcome.summary is not None and outcome.summary.unmasked is None
    with xr.open_dataset(outcome.path) as ds:
        missing = np.isnan(ds["mrro"].values)
        assert missing.shape == (12, 32)
        assert (missing == np.isin(np.arange(32), SEA)).all()
    [path] = (tmp_path / "cmorized" / "records").rglob(f"{outcome.path.stem}.json")
    record = json.loads(path.read_text())
    assert record["inputs"]["evspsbl"]["mask"] == "land: slt > 0, 29 of 32 cells"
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
    bench = Workbench("awiesm3-lr", {MRRO: "evspsbl"})
    with pytest.raises(MipwrightError, match=r"have a mask \(land\), which is made from files"):
        bench.read(MRRO)
