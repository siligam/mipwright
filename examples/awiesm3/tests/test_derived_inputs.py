"""A whole run with an input that another recipe makes on another grid (ADR 0089)."""

import json
from dataclasses import replace

import awiesm3
import numpy as np
import xarray as xr
from test_run import RSUT, outdata, runfile
from xios_files import write_native

from mipwright.diagnose import diagnose
from mipwright.explain import explain
from mipwright.recipe.operations import Operation
from mipwright.run import run
from mipwright.runfile import RunFile
from mipwright.stages import Plugins

RECIPE = "deaccumulate(tisr - tsr) - lower"
"""400 - 300 W m-2, less the mean of ``rlut`` on OpenIFS's own grid."""


def plugins(derived: str) -> Plugins:
    found = Plugins.installed()
    over_cells = Operation("over_cells", lambda x: x.mean("cell"), lambda x: x, "of all cells")
    model = replace(awiesm3.model(), derived={"lower": derived})
    return replace(
        found,
        models={"awiesm3-lr": model},
        operations={**found.operations, "over_cells": over_cells},
    )


def made(tmp_path, derived="over_cells(rlut)"):
    given = RunFile.load(runfile(tmp_path, rsut=RECIPE, select=[RSUT]))
    return given, plugins(derived)


def files(tmp_path):
    directory = outdata(tmp_path)
    for year in (1850, 1851):
        write_native(
            directory, "rlut", "W m-2", year=year, monthly=True, operation="average", value=30.0
        )


def test_run_reads_it_from_its_own_files_and_records_it(tmp_path):
    files(tmp_path)
    given, found = made(tmp_path)
    [outcome] = run(given, found)
    assert outcome.error is None and outcome.path is not None
    lower = xr.open_dataset(tmp_path / "outdata/oifs/atmos_mon_rlut_1850-1850.nc")["rlut"]
    with xr.open_dataset(outcome.path) as ds:
        got = ds["rsut"].isel(time=slice(0, 12)).mean(["lat", "lon"]).values
    np.testing.assert_allclose(got, 100 - lower.mean(lower.dims[1:]).values, rtol=1e-5)
    records = tmp_path / "cmorized" / "records" / outcome.path.parent.name
    record = json.loads((records / f"{outcome.path.stem}.json").read_text())
    assert record["derived_inputs"] == {"lower": "over_cells(rlut)"}
    assert len(record["inputs"]["rlut"]["files"]) == 2
    assert record["inputs"]["rlut"]["units"] == "W m-2"
    assert record["time_method"]["lower"] == "mean (derived)"
    assert any("rlut" in name for name in record["input_files"])


def test_another_recipe_for_it_makes_the_file_out_of_date(tmp_path):
    files(tmp_path)
    given, found = made(tmp_path)
    run(given, found)
    [kept] = run(given, found, missing=True)
    assert kept.error is None and kept.files[0].kept
    other = plugins("scale(over_cells(rlut), factor=2)")
    [again] = run(given, other, missing=True)
    assert "derived_inputs" in str(again.error) or not again.files[0].kept


def test_a_missing_file_of_it_is_named(tmp_path):
    outdata(tmp_path)
    given, found = made(tmp_path)
    [outcome] = run(given, found)
    assert "atmos_mon_rlut_1850-1850.nc" in str(outcome.error)


def test_diagnose_and_explain_show_it(tmp_path):
    files(tmp_path)
    given, found = made(tmp_path)
    [said] = diagnose(given, found=found).outputs
    notes = [n for stage in said.stages for n in stage.notes]
    assert (
        "derived input lower, over_cells(rlut): rlut: stream oifs_mon (the output's frequency)"
        in notes
    )
    assert all(stage.status == "ok" for stage in said.stages)
    assert "over_cells" not in str(explain(RSUT, given))  # AWI-ESM3's own description has none
