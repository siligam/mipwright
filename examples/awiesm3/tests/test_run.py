"""``mipwright run`` with AWI-ESM3's model package on XIOS-like files."""

import errno
import json
import os
from dataclasses import replace
from datetime import UTC, datetime
from importlib.resources import files
from typing import Any, cast

import awiesm3
import netCDF4
import numpy as np
import pytest
import xarray as xr
import yaml
from killed_worker import ONCE, file_killed_at_rsut, plan_killed_at_rsut
from xios_files import (
    CELL_AREA,
    FESOM_UNITS,
    INTERFACES,
    PLEV19,
    mesh_diag,
    nod_area,
    subdaily,
    write,
    write_fesom,
    write_native,
)

from mipwright import fingerprint, provenance, workers
from mipwright import run as run_module
from mipwright.cli import main
from mipwright.diagnose import diagnose
from mipwright.errors import MipwrightError
from mipwright.model import Note
from mipwright.provenance import model_facts
from mipwright.recipe import timemean
from mipwright.run import OutputDone, report, run
from mipwright.runfile import RunFile
from mipwright.stages import Plugins, compile_spec, model_description, needs
from mipwright.status import status

TAS = "atmos.tas.tavg-h2m-hxy-u.mon.glb"
RSUT = "atmos.rsut.tavg-u-hxy-u.mon.glb"
TA = "atmos.ta.tavg-p19-hxy-air.mon.glb"
TASMAX = "atmos.tas.tmax-h2m-hxy-u.day.glb"
TASMIN = "atmos.tas.tmin-h2m-hxy-u.day.glb"
NO_RECIPE = "atmos.sci.tavg-u-hxy-u.mon.glb"  # an output AWI-ESM3 doesn't have
ATMOS = sorted([TAS, RSUT, TA, TASMAX, TASMIN])
IDENTITY = {
    "activity_id": "CMIP",
    "institution_id": "AWI",
    "source_id": "AWI-ESM3-5-2-cc-LR",
    "experiment_id": "esm-hist",
    "variant_label": "r1i1p1f1",
    "license_id": "CC-BY-4.0",
    "parent": {
        "variant_label": "r1i1p1f1",
        "time_units": "days since 1850-01-01",
        "branch_time_in_parent": 1826,
        "branch_time_in_child": 0,
    },
}


def outdata(tmp_path, years=(1850, 1851), skip=()):
    directory = tmp_path / "outdata"
    directory.mkdir()
    for year in years:
        for name, units, kwargs in (
            ("2t", "K", {}),
            ("tisr", "J m-2", {"value": 3600.0 * 400}),
            ("tsr", "J m-2", {"value": 3600.0 * 300}),
            ("t", "K", {"levels": PLEV19}),
            ("sp", "Pa", {"value": 101325.0}),
        ):
            if (name, year) not in skip:
                write(directory, name, units, year=year, **kwargs)
        for name in ("tasmax", "tasmin"):
            if (name, year) not in skip:
                write_native(directory, name, year=year)
    return directory


def runfile(tmp_path, *, rsut="deaccumulate(tisr - tsr)", **changes):
    """A run file and its recipes: AWI-ESM3's, but with ``rsut`` from the two fields on the regular
    grid that the model sums over each hour. AWI-ESM3's own recipe reads it from one file."""
    recipes = yaml.safe_load(files("awiesm3").joinpath("recipes.yaml").read_text())
    (tmp_path / "recipes.yaml").write_text(yaml.safe_dump({**recipes, RSUT: rsut}))
    data = {
        "model": "awiesm3-lr",
        "recipes": "recipes.yaml",
        "identity": IDENTITY,
        "input": {"directory": "outdata", "years": [1850, 1851]},
        "output": {"root": "cmorized", "version": "v20261220"},
        "select": ATMOS,  # the OpenIFS outputs; REcoM needs the mesh (test_reader, Levante)
        **changes,
    }
    path = tmp_path / "run.yaml"
    path.write_text(yaml.safe_dump(data))
    return path


def test_names_that_are_there_twice_are_refused_with_their_lines(tmp_path):
    path = runfile(tmp_path, select=[TAS])
    recipes = tmp_path / "recipes.yaml"
    recipes.write_text(f'{TAS}: "`2t`"\n{RSUT}: tsr\n{TAS}: "`2d`"\n')
    path.write_text(path.read_text() + "model: other\nselct: []\n")
    lines = path.read_text().splitlines()
    first = next(i for i, line in enumerate(lines, 1) if line.startswith("model:"))
    with pytest.raises(MipwrightError) as err:
        RunFile.load(path)
    assert err.value.layer == "edge"
    assert err.value.problems == (
        f"model: there 2 times, on lines {first} and {len(lines) - 1}",
        "selct: unknown key (known: model, recipes, identity, input, output, select, cmip)",
        f"recipes: {recipes}: {TAS}: there 2 times, on lines 1 and 3",
    )


def test_five_outputs_from_files_to_checked_cmip7_files(tmp_path):
    outdata(tmp_path)
    outcomes = run(RunFile.load(runfile(tmp_path)))
    assert [(o.branded, o.error) for o in outcomes] == [
        (RSUT, None),
        (TA, None),
        (TAS, None),
        (TASMAX, None),
        (TASMIN, None),
    ]
    for o in outcomes:
        assert o.path is not None and o.path.is_file()
        daily = o.branded.endswith(".day.glb")
        assert o.path.name.endswith("_18500101-18511231.nc" if daily else "_185001-185112.nc")
        with xr.open_dataset(o.path) as ds:
            assert ds.sizes["time"] == (730 if daily else 24)
    rsut = outcomes[0].path
    assert rsut is not None
    record = json.loads(
        (tmp_path / "cmorized" / "records" / rsut.parent.name / f"{rsut.stem}.json").read_text()
    )
    assert record["recipe"] == "deaccumulate(tisr - tsr)"
    assert record["cmip"] == {
        "era": "cmip7",
        "tables": "DR-1.2.2.6-v1.0.1",
        "vocabulary": "2.5.13",
        "universe": "3.4.16",
        "tested": True,
    }
    assert set(record["code"]) == {"awiesm3", "mipwright"}
    assert all({"version", "source"} <= c.keys() for c in record["code"].values())
    assert record["derived_units"] == "J m-2 s-1"
    assert record["output_units"] == "W m-2"
    assert record["inputs"]["tsr"]["accumulated"] == "1h"
    assert len(record["inputs"]["tisr"]["files"]) == 2
    assert record["inputs"]["tsr"]["stream"] == "oifs_1m_accumulated (its only stream)"
    assert set(record["checks"].values()) <= {"pass", "na"}
    assert "assumed_scale" not in record


def test_outputs_side_by_side_are_the_ones_written_one_by_one(tmp_path, capsys):
    outdata(tmp_path, skip=[("t", 1851)])  # one of the five fails, with its problems
    one = run(RunFile.load(runfile(tmp_path, output={"root": "one", "version": "v20261220"})))
    path = runfile(tmp_path, output={"root": "two", "version": "v20261220"})
    assert main(["run", str(path), "--jobs", "2"]) == 1
    said = capsys.readouterr()
    shown, *notes = said.out.strip().split("\n\nnote: ")
    assert shown == report(one).replace(f"{tmp_path}/one/", f"{tmp_path}/two/")
    assert ["areacella on grid" in n for n in notes] == [True, True]  # the areas (ADR 0064)
    lines = said.err.splitlines()
    assert sorted(line for line in lines if line.startswith("...")) == [
        *(f"... {branded}" for branded in sorted(ATMOS)),
        f"... preparing {len(ATMOS)} outputs",
    ]
    counts = [line.split()[0] for line in lines if line.startswith("[")]
    assert counts == [f"[{n}/{len(ATMOS)}]" for n in range(1, len(ATMOS) + 1)]
    assert len(lines) == 2 * len(ATMOS) + 1
    for o in one:
        if o.path is not None:
            other = tmp_path / "two" / o.path.relative_to(tmp_path / "one")
            with xr.open_dataset(o.path) as a, xr.open_dataset(other) as b:
                own = ("tracking_id", "creation_date")
                for ds in (a, b):
                    ds.attrs = {k: v for k, v in ds.attrs.items() if k not in own}
                xr.testing.assert_identical(a, b)
    assert len(list((tmp_path / "two" / "records").glob("v*/*.json"))) == 4


@pytest.mark.parametrize(
    ("stage", "killed"),
    [("_plan_alone", plan_killed_at_rsut), ("_file_alone", file_killed_at_rsut)],
)
@pytest.mark.usefixtures("temporary_files_here")
def test_a_killed_process_fails_its_output_and_no_other(tmp_path, monkeypatch, stage, killed):
    outdata(tmp_path)
    monkeypatch.setattr(run_module, stage, killed)
    outcomes = run(RunFile.load(runfile(tmp_path, select=[RSUT, TAS, TASMAX])), jobs=2)
    assert [o.branded for o in outcomes] == [RSUT, TAS, TASMAX]
    assert "killed twice" in str(outcomes[0].error)
    assert [o.error for o in outcomes[1:]] == [None, None]


@pytest.mark.parametrize(
    ("stage", "killed"),
    [("_plan_alone", plan_killed_at_rsut), ("_file_alone", file_killed_at_rsut)],
)
@pytest.mark.usefixtures("temporary_files_here")
def test_what_a_killed_process_did_is_done_again(tmp_path, monkeypatch, stage, killed):
    outdata(tmp_path)
    monkeypatch.setattr(run_module, stage, killed)
    monkeypatch.setenv(ONCE, str(tmp_path / "killed"))
    said: list[str] = []
    outcomes = run(
        RunFile.load(runfile(tmp_path, select=[RSUT, TAS])), progress=said.append, jobs=2
    )
    assert [o.error for o in outcomes] == [None, None] and (tmp_path / "killed").exists()
    [line] = [one for one in said if "was killed" in one]
    assert "rsut" in line and line.endswith("tried once more at the end, alone")
    assert said.count(RSUT) == 1  # begun once, though started twice


@pytest.mark.parametrize(
    ("cores", "free", "given", "jobs", "line"),
    [
        (128, 235, None, 128, "128 jobs: 128 cores and 211.5 GB of memory to use"),
        (4, 10, None, 4, "4 jobs: 4 cores and 9.0 GB of memory to use"),
        (128, 10, None, 5, "5 jobs: 128 cores and 9.0 GB of memory to use"),
        (128, 235, 40, 25, "25 jobs: 128 cores and 40.0 GB of memory to use"),
        (1, 1, None, 1, "1 job: 1 core and 0.9 GB of memory to use"),
    ],
)
def test_as_many_jobs_as_cores_and_memory_allow(monkeypatch, cores, free, given, jobs, line):
    monkeypatch.setattr(workers, "cores", lambda: cores)
    monkeypatch.setattr(workers, "free_memory", lambda: free * 2**30)
    memory = given and given * 2**30
    chosen = workers.automatic(memory)
    assert (chosen[0], chosen[2]) == (jobs, line)
    assert chosen[1] == (memory or free * 2**30 * 9 // 10)


def test_auto_needs_to_know_the_memory(monkeypatch):
    monkeypatch.setattr(workers, "free_memory", lambda: None)
    with pytest.raises(MipwrightError, match="auto needs the free memory"):
        workers.automatic()
    assert workers.automatic(2**40)[0] >= 1


def test_the_command_chooses_the_number_and_says_so(tmp_path, monkeypatch, capsys):
    outdata(tmp_path)
    monkeypatch.setattr(workers, "cores", lambda: 2)
    path = runfile(tmp_path, select=[RSUT, TAS])
    assert main(["run", str(path), "--jobs", "auto", "--memory", "8G"]) == 0
    first = capsys.readouterr().err.splitlines()[0]
    assert first == "... 2 jobs: 2 cores and 8.0 GB of memory to use"
    [history] = histories(tmp_path)
    assert (history["jobs"], history["memory"]) == (2, 8 * 2**30)


def test_with_little_memory_the_files_are_the_same(tmp_path):
    outdata(tmp_path)
    rf = RunFile.load(runfile(tmp_path, select=[RSUT, TAS]))
    outcomes = run(rf, jobs=2, memory=1)  # each needs more, so each runs alone
    assert [o.error for o in outcomes] == [None, None]


def test_jobs_that_make_no_sense_are_refused(tmp_path):
    outdata(tmp_path)
    runs = RunFile.load(runfile(tmp_path))
    with pytest.raises(MipwrightError, match="jobs: 0, expected 1 or more"):
        run(runs, jobs=0)
    with pytest.raises(MipwrightError, match="memory: 0 bytes, expected 1 or more"):
        run(runs, jobs=2, memory=0)
    with pytest.raises(MipwrightError, match="plugins given by the caller"):
        run(runs, Plugins.installed(), jobs=2)


def test_one_failing_output_does_not_stop_the_others(tmp_path):
    outdata(tmp_path, skip={("tsr", 1851)})
    outcomes = run(RunFile.load(runfile(tmp_path)))
    status = {o.branded: o.error is None for o in outcomes}
    assert status == {RSUT: False, TA: True, TAS: True, TASMAX: True, TASMIN: True}
    text = report(outcomes)
    assert text.startswith(f"FAIL {RSUT}")
    assert "1 input file(s) missing" in text and "atm_remapped_1m_tsr_1851-1851.nc" in text


def test_the_spec_needs_no_file(tmp_path):
    rf = RunFile.load(runfile(tmp_path))  # no outdata at all
    found = Plugins.installed()
    model = model_description(found.models[rf.model], rf.model)
    spec = compile_spec(found, needs(rf.recipes, model, found, TAS))
    assert spec.out_name == "tas" and spec.units == "K"


def test_data_on_another_layout_than_the_grid_says(tmp_path):
    outdata(tmp_path)
    found = Plugins.installed()
    model = model_description(found.models["awiesm3-lr"], "awiesm3-lr")
    remapped = replace(model.grids["oifs_remapped"], layout="unstructured")
    wrong = replace(model, grids={**model.grids, "oifs_remapped": remapped})
    found = replace(found, models={**found.models, "awiesm3-lr": wrong})
    (outcome,) = run(RunFile.load(runfile(tmp_path, select=[TAS])), found)
    assert outcome.error is not None and outcome.error.layer == "model"
    assert "grid 'oifs_remapped' is unstructured, the data read is regular" in str(outcome.error)


def test_cli_run_with_only(tmp_path, capsys):
    outdata(tmp_path, years=(1850,))
    path = runfile(tmp_path, input={"directory": "outdata", "years": [1850, 1850]})
    assert main(["run", str(path), "--only", TAS]) == 0
    out = capsys.readouterr().out
    assert out.startswith(f"ok   {TAS} -> ")
    assert main(["run", str(path), "--only", NO_RECIPE]) == 1
    assert f"--only: no recipe for {NO_RECIPE}" in capsys.readouterr().err


def test_run_file_problems_all_at_once(tmp_path):
    path = runfile(
        tmp_path,
        input={"directory": "outdata", "years": [1851, 1850]},
        select=[NO_RECIPE],
        identity={**IDENTITY, "source_id": "NOPE"},
        colour="blue",
    )
    with pytest.raises(MipwrightError) as err:
        RunFile.load(path)
    assert err.value.problems == (
        "colour: unknown key (known: model, recipes, identity, input, output, select, cmip)",
        "input.years: [1851, 1850], expected [first, last]",
        f"select: no recipe for '{NO_RECIPE}'",
        "identity.source_id: 'NOPE' is not a CMIP7 source",
    )


def test_a_run_file_wants_numbers_and_a_real_date(tmp_path):
    given = {"directory": "outdata", "years": [False, True], "months": [True, 12]}
    out = {"root": "cmorized", "version": "v20261322"}
    with pytest.raises(MipwrightError) as err:
        RunFile.load(runfile(tmp_path, input=given, output=out))
    assert err.value.problems == (
        "input.years: [False, True], expected [first, last]",
        "input.months: [True, 12], expected [first, last] in 1-12",
        "output.version: 'v20261322', expected v and a date, like v20261222",
    )


@pytest.mark.parametrize(
    ("activity", "experiment", "years", "goes"),
    [
        ("CMIP", "esm-hist", [1849, 1851], "from 1850 to 2021"),
        ("CMIP", "esm-hist", [2021, 2022], "from 1850 to 2021"),
        ("CMIP", "esm-hist", [2500, 2500], "from 1850 to 2021"),
        ("CMIP", "esm-hist", [1850, 2021], None),
        (
            "FireMIP",
            "esm-hist-nofireaer",
            [1700, 2022],
            "to 2021",
        ),  # the vocabulary sets only its end
        ("FireMIP", "esm-hist-nofireaer", [1700, 2021], None),
        ("CMIP", "esm-piControl", [1, 3000], None),
    ],
)
def test_years_beyond_the_experiment_get_a_warning(tmp_path, activity, experiment, years, goes):
    given = {"directory": "outdata", "years": years}
    identity = {**IDENTITY, "activity_id": activity, "experiment_id": experiment}
    warnings = RunFile.load(runfile(tmp_path, input=given, identity=identity)).warnings
    if goes is None:
        assert warnings == ()
    else:
        [warning] = warnings
        assert f"input.years: {years}, but {experiment} goes {goes} in the vocabulary." in warning


def test_a_run_beyond_its_experiment_is_written_and_says_so(tmp_path, capsys):
    outdata(tmp_path, years=(2021, 2022))
    path = runfile(tmp_path, select=[TAS], input={"directory": "outdata", "years": [2021, 2022]})
    [warning] = RunFile.load(path).warnings
    assert main(["diagnose", str(path)]) == 0
    assert f"\nwarning: {warning}\n" in capsys.readouterr().out
    assert main(["run", str(path)]) == 0
    assert capsys.readouterr().out.endswith(f"\nwarning: {warning}\n")
    [file] = (tmp_path / "cmorized" / "records").rglob("tas*_202101-202212.json")
    record = json.loads(file.read_text())
    assert record["run_file_warnings"] == [warning]
    # a file from before the warning stays: it would be written in the same way
    del record["run_file_warnings"]
    file.write_text(json.dumps(record))
    [kept] = run(RunFile.load(path), missing=True)
    assert kept.error is None and kept.kept


def test_version_defaults_to_today(tmp_path):

    path = runfile(tmp_path, output={"root": "cmorized"})
    loaded = RunFile.load(path, today=datetime(2027, 1, 15, tzinfo=UTC))
    assert loaded.version == "v20270115"


def test_fixed_fields_come_from_the_mesh_alone(tmp_path):
    mesh = mesh_diag(tmp_path / "core3")
    model = awiesm3.model()
    grids = {**model.grids, "core3": replace(model.grids["core3"], path=str(mesh))}
    found = replace(Plugins.installed(), models={"awiesm3-lr": replace(model, grids=grids)})
    fixed = ["ocean.areacello.ti-u-hxy-u.fx.glb", "ocean.volcello.ti-ol-hxy-sea.fx.glb"]
    outcomes = run(RunFile.load(runfile(tmp_path, select=fixed)), found)  # no input files at all
    assert [o.error for o in outcomes] == [None, None]
    paths = [o.path for o in outcomes if o.path is not None]
    area, volume = (xr.open_dataset(p) for p in paths)
    assert paths[0].name.endswith("_r1i1p1f1.nc")  # no time range
    assert "time" not in area.dims and "lev" not in area.dims
    np.testing.assert_allclose(area["areacello"].values, CELL_AREA * np.arange(1, 7))
    expected = nod_area(len(INTERFACES), 6)[:-1] * np.diff(INTERFACES)[:, None]
    expected[expected == 0] = np.nan
    np.testing.assert_allclose(volume["volcello"].values, expected)
    assert np.isnan(volume["volcello"].values[0, 1])  # under the ice shelf
    record = json.loads(
        (
            tmp_path / "cmorized" / "records" / paths[1].parent.name / f"{paths[1].stem}.json"
        ).read_text()
    )
    assert record["inputs"]["level_area"] == {"grid": "core3", "path": str(mesh), "units": "m2"}


def test_thickness_and_mass_come_from_the_mesh(tmp_path):
    mesh = mesh_diag(tmp_path / "core3")
    model = awiesm3.model()
    grids = {**model.grids, "core3": replace(model.grids["core3"], path=str(mesh))}
    found = replace(Plugins.installed(), models={"awiesm3-lr": replace(model, grids=grids)})
    fixed = ["ocean.thkcello.ti-ol-hxy-sea.fx.glb", "ocean.masscello.ti-ol-hxy-sea.fx.glb"]
    outcomes = run(RunFile.load(runfile(tmp_path, select=fixed)), found)
    assert [o.error for o in outcomes] == [None, None]
    thickness, mass = (xr.open_dataset(o.path) for o in outcomes)
    wet = nod_area(len(INTERFACES), 6)[:-1] > 0
    expected = np.where(wet, np.diff(INTERFACES)[:, None], np.nan)
    np.testing.assert_allclose(thickness["thkcello"].values, expected)
    assert np.isnan(thickness["thkcello"].values[0, 1])  # under the ice shelf, as volcello
    assert thickness["thkcello"].attrs["units"] == "m"
    np.testing.assert_allclose(mass["masscello"].values, 1030 * expected)
    assert mass["masscello"].attrs["units"] == "kg m-2"


def cmorized(tmp_path):
    """The written files with their time stamps on disk."""
    return {p.name: p.stat().st_mtime_ns for p in (tmp_path / "cmorized").rglob("*.nc")}


@pytest.mark.parametrize("jobs", [1, 2])
def test_missing_writes_what_is_missing_and_keeps_the_rest(tmp_path, jobs):
    outdata(tmp_path, skip={("tsr", 1851)})
    rf = RunFile.load(runfile(tmp_path, select=[TAS, RSUT]))
    first = {o.branded: o for o in run(rf)}
    assert first[TAS].error is None and first[RSUT].error is not None
    before = cmorized(tmp_path)

    write(tmp_path / "outdata", "tsr", "J m-2", year=1851, value=3600.0 * 300)
    again = {o.branded: o for o in run(rf, jobs=jobs, missing=True)}
    assert all(o.error is None for o in again.values())
    assert again[TAS].kept and again[TAS].path == first[TAS].path
    assert not again[RSUT].kept and again[RSUT].path is not None
    assert cmorized(tmp_path).items() >= before.items()
    lines = report(list(again.values())).splitlines()
    assert {line[:4] for line in lines[:2]} == {"kept", "ok  "}
    # the kept file's numbers come from its record
    assert again[TAS].summary == first[TAS].summary is not None
    assert [line.split()[0] for line in lines[4:]] == [TAS, RSUT]


def test_the_numbers_of_each_output_are_shown_and_recorded(tmp_path):
    outdata(tmp_path)
    [outcome] = run(RunFile.load(runfile(tmp_path, select=[RSUT])))
    assert outcome.summary is not None and outcome.path is not None
    assert outcome.summary.mean == pytest.approx(100.0)  # 400 in, 300 stay
    [header, row] = report([outcome]).splitlines()[2:]
    assert header.split() == ["mean", "minimum", "maximum"]
    assert row.split() == [RSUT, "100", "100", "100", "W", "m-2,", "positive", "up"]
    records = tmp_path / "cmorized" / "records" / "v20261220"
    record = json.loads((records / f"{outcome.path.stem}.json").read_text())
    assert record["values"] == outcome.summary.as_dict()


def test_an_output_for_land_with_values_everywhere_gets_a_warning(tmp_path):
    # OpenIFS writes its land variables with 0 over the sea. evspsbl, a flux of water with values
    # everywhere, stands in for a runoff without a mask.
    mrro = "land.mrro.tavg-u-hxy-lnd.mon.glb"
    write_native(
        tmp_path / "outdata", "evspsbl", "kg m-2 s-1", monthly=True, value=0.0, operation="average"
    )
    path = runfile(tmp_path, select=[mrro], input={"directory": "outdata", "years": [1850, 1850]})
    (tmp_path / "recipes.yaml").write_text(f"{mrro}: evspsbl\n")
    rf = RunFile.load(path)
    [first] = run(rf)
    assert first.error is None and first.summary is not None
    assert first.summary.unmasked == "land"
    said = f"{mrro}:\nwarning: CMIP wants values only where there is land, but every cell"
    assert said in report([first])
    [again] = run(rf, missing=True)  # from its record
    assert again.kept and said in report([again])


def damaged(tmp_path, change):
    """Two outputs, the input of the first changed by ``change``."""
    outdata(tmp_path)
    for file in (tmp_path / "outdata").rglob("*2t*1850*.nc"):
        with xr.open_dataset(file, decode_times=False) as ds:
            ds = ds.load()
        change(ds["2t"])
        ds.to_netcdf(file)
    path = runfile(
        tmp_path, select=[TAS, RSUT], input={"directory": "outdata", "years": [1850, 1850]}
    )
    return RunFile.load(path)


@pytest.mark.parametrize("jobs", [1, 2])
def test_an_output_without_a_value_fails_and_leaves_nothing(tmp_path, jobs):
    def nothing(var):
        var[:] = np.nan

    tas, rsut = run(damaged(tmp_path, nothing), jobs=jobs)
    assert tas.error is not None and "every value is missing" in str(tas.error)
    assert rsut.error is None
    files = [p for p in (tmp_path / "cmorized").rglob("*") if p.is_file() and "tas_" in p.name]
    assert files == []  # no output, no temporary file, no record


def test_a_step_without_a_value_gets_a_warning(tmp_path):
    def one_empty(var):
        var[1] = np.nan

    rf = damaged(tmp_path, one_empty)
    [first, _] = run(rf)
    assert first.error is None and first.summary is not None and first.summary.empty is not None
    said = f"{TAS}:\nwarning: 1 of 12 time steps has no value, the first is 1850-02-"
    assert said in report([first])
    [again, _] = run(rf, missing=True)  # from its record
    assert again.kept and said in report([again])


def test_an_old_file_without_a_value_is_not_kept(tmp_path):
    outdata(tmp_path)
    rf = RunFile.load(runfile(tmp_path, select=[TAS]))
    [first] = run(rf)
    assert first.path is not None
    file = tmp_path / "cmorized" / "records" / "v20261220" / f"{first.path.stem}.json"
    file.write_text(json.dumps({**json.loads(file.read_text()), "values": None}))
    [now] = status(rf).outputs
    assert now.state == "out of date" and "every value in the file is missing" in " ".join(now.why)
    [again] = run(rf, missing=True)
    assert "every value in the file is missing" in str(again.error)


def test_a_file_from_before_the_numbers_is_kept(tmp_path):
    outdata(tmp_path)
    rf = RunFile.load(runfile(tmp_path, select=[TAS]))
    [first] = run(rf)
    assert first.path is not None
    file = tmp_path / "cmorized" / "records" / "v20261220" / f"{first.path.stem}.json"
    record = json.loads(file.read_text())
    del record["values"]
    file.write_text(json.dumps(record))
    [again] = run(rf, missing=True)
    assert again.kept and again.summary is None
    assert report([again]) == f"kept {TAS} -> {again.path}"


def test_a_file_from_before_its_id_was_recorded_is_kept(tmp_path):
    outdata(tmp_path)
    rf = RunFile.load(runfile(tmp_path, select=[TAS]))
    [first] = run(rf)
    assert first.path is not None
    file = tmp_path / "cmorized" / "records" / "v20261220" / f"{first.path.stem}.json"
    record = json.loads(file.read_text())
    del record["tracking_id"]
    file.write_text(json.dumps(record))
    assert [o.state for o in status(rf).outputs] == ["done"]
    [again] = run(rf, missing=True)
    assert again.kept


def histories(tmp_path):
    """The history of every run, oldest first."""
    files = (tmp_path / "cmorized" / "records" / "runs").iterdir()
    return sorted((json.loads(f.read_text()) for f in files), key=lambda h: len(h["outputs"]))


@pytest.mark.parametrize("jobs", [1, 2])
def test_the_history_has_every_output_of_a_run_with_its_failure(tmp_path, jobs):
    outdata(tmp_path, skip={("tsr", 1851)})
    [written, failed] = run(RunFile.load(runfile(tmp_path, select=[TAS, RSUT])), jobs=jobs)
    [history] = histories(tmp_path)
    assert history["ended"] >= history["started"]
    assert set(history["code"]) == {"awiesm3", "mipwright"}
    assert (history["version"], history["years"], history["jobs"]) == (
        "v20261220",
        [1850, 1851],
        jobs,
    )
    outputs = history["outputs"]
    assert list(outputs) == [TAS, RSUT]
    assert (outputs[TAS]["status"], outputs[TAS]["files"]) == ("written", [str(written.path)])
    assert (outputs[RSUT]["status"], outputs[RSUT]["error"]) == ("failed", str(failed.error))
    [(name, effort)] = outputs[TAS]["effort"].items()
    assert name == written.files[0].path.name and "effort" not in outputs[RSUT]
    assert effort["read"] >= effort["size"] > 0 and effort["seconds"] >= 0
    assert effort["peak_memory"] is None or effort["peak_memory"] > 10e6


def test_each_run_has_a_history_of_its_own(tmp_path):
    outdata(tmp_path)
    run(RunFile.load(runfile(tmp_path, select=[TAS])))
    run(RunFile.load(runfile(tmp_path, select=[TAS, RSUT])), missing=True)
    first, second = histories(tmp_path)
    assert [o["status"] for o in first["outputs"].values()] == ["written"]
    assert [o["status"] for o in second["outputs"].values()] == ["kept", "written"]


def test_an_interrupted_run_says_what_it_did_not_reach(tmp_path, monkeypatch):
    outdata(tmp_path)
    real = run_module._one

    def interrupted(runfile, model, found, branded, missing, there):
        if branded == RSUT:
            raise KeyboardInterrupt
        return real(runfile, model, found, branded, missing, there)

    monkeypatch.setattr(run_module, "_one", interrupted)
    with pytest.raises(KeyboardInterrupt):
        run(RunFile.load(runfile(tmp_path, select=[TAS, RSUT, TA])))
    [history] = histories(tmp_path)
    assert [o["status"] for o in history["outputs"].values()] == [
        "written",
        "running",
        "not reached",
    ]
    assert history["ended"] is not None


@pytest.mark.parametrize("jobs", [1, 2])
def test_each_output_is_told_when_it_starts_and_when_it_is_finished(tmp_path, jobs):
    outdata(tmp_path, skip={("tsr", 1851)})
    said: list[Any] = []
    rf = RunFile.load(runfile(tmp_path, select=[TAS, RSUT, TA]))
    outcomes = run(rf, progress=said.append, finished=said.append, jobs=jobs)
    done = [one for one in said if isinstance(one, OutputDone)]
    names = [one for one in said if isinstance(one, str) and not one.startswith("preparing ")]
    assert sorted(names) == sorted([TAS, RSUT, TA])
    assert [(one.done, one.total) for one in done] == [(1, 3), (2, 3), (3, 3)]
    assert {one.outcome.branded: one.outcome for one in done} == {o.branded: o for o in outcomes}
    for one in done:
        assert said.index(one.outcome.branded) < said.index(one) and one.seconds > 0
    [failed] = [str(one) for one in done if one.outcome.error]
    assert failed.startswith("[") and f"/3] FAIL {RSUT}  " in failed
    assert failed.endswith(" s  [model] 1 input file(s) missing")


def test_the_history_says_which_output_is_running(tmp_path):
    outdata(tmp_path)
    seen = []

    def look(_):
        [history] = histories(tmp_path)
        seen.append([o["status"] for o in history["outputs"].values()])

    run(RunFile.load(runfile(tmp_path, select=[TAS, RSUT])), progress=look, finished=look)
    assert seen == [
        ["running", "not reached"],
        ["written", "not reached"],
        ["written", "running"],
        ["written", "written"],
    ]


def test_a_history_that_cant_be_written_stops_nothing(tmp_path):
    outdata(tmp_path)
    (tmp_path / "cmorized" / "records").mkdir(parents=True)
    (tmp_path / "cmorized" / "records" / "runs").write_text("a file where the folder should be")
    said: list[str] = []
    [outcome] = run(RunFile.load(runfile(tmp_path, select=[TAS])), progress=said.append)
    assert outcome.error is None
    assert len([line for line in said if line.startswith("no history of this run: ")]) == 1


def written_once(tmp_path):
    """A run file whose output is written, and what ``run(..., missing=True)`` then finds wrong."""
    outdata(tmp_path)
    [outcome] = run(RunFile.load(runfile(tmp_path, select=[TAS])))
    assert outcome.error is None

    def again(found=None, **changes):
        before = cmorized(tmp_path)
        rf = RunFile.load(runfile(tmp_path, select=[TAS], **changes))
        [outcome] = run(rf, found, missing=True)
        assert cmorized(tmp_path) == before
        return outcome.error.problems if outcome.error else ()

    return again


def test_missing_refuses_a_file_made_from_another_recipe(tmp_path):
    again = written_once(tmp_path)
    (tmp_path / "other.yaml").write_text(yaml.safe_dump({TAS: "`2t` * 1.0"}))
    assert again() == ()
    assert again(recipes="other.yaml") == ("recipe: was '`2t`', now '`2t` * 1.0'",)


def test_missing_says_shortly_that_the_input_files_are_others():
    old = {"inputs": {"2t": {"files": ["a_1850.nc", "a_1851.nc"]}}}
    new = {"inputs": {"2t": {"files": ["b_1850.nc", "a_1851.nc"]}}}
    assert provenance.changed_since(old, new) == [
        "inputs.2t.files: another list, 1 no longer there and 1 new, such as b_1850.nc"
    ]


def test_missing_refuses_a_file_made_by_other_code(tmp_path, monkeypatch):
    again = written_once(tmp_path)
    real = fingerprint.of_package

    def another_commit(name):
        return {**real(name), "commit": "0123456789ab"}

    def corrected(name):
        return {**real(name), **({"source": "sha256:new"} if name == "awiesm3" else {})}

    monkeypatch.setattr(fingerprint, "of_package", another_commit)
    assert again() == ()  # the same source
    monkeypatch.setattr(fingerprint, "of_package", corrected)
    [problem] = again()
    assert problem.startswith("code.awiesm3.source: was 'sha256:")


def test_missing_refuses_a_file_when_the_model_description_changed(tmp_path):
    again = written_once(tmp_path)
    found = Plugins.installed()
    model = model_description(found.models["awiesm3-lr"], "awiesm3-lr")
    grid = replace(model.grids["oifs_remapped"], nominal_resolution="250 km")
    changed = replace(model, grids={**model.grids, "oifs_remapped": grid})
    problems = again(replace(found, models={**found.models, "awiesm3-lr": changed}))
    assert [p.split(":")[0] for p in problems] == ["model_facts", "nominal_resolution"]


def test_missing_refuses_a_file_without_the_note_there_is_now(tmp_path):
    again = written_once(tmp_path)
    found = Plugins.installed()
    model = model_description(found.models["awiesm3-lr"], "awiesm3-lr")
    changed = replace(model, notes={**model.notes, TAS: Note("Cold.", "seen")})
    noted = replace(found, models={**found.models, "awiesm3-lr": changed})
    assert again(noted) == (
        "note.reason: not in the old record",
        "note.text: not in the old record",
    )


def test_missing_refuses_a_file_with_another_identity(tmp_path):
    again = written_once(tmp_path)
    parent = {**cast("dict[str, Any]", IDENTITY["parent"]), "branch_time_in_parent": 0}
    assert again(identity={**IDENTITY, "parent": parent}) == (
        "branch_time_in_parent: was 1826.0, now 0.0",
    )


def said(file):
    """How a message gives the state of ``file``: its size and its date."""
    [state] = provenance.input_state([file]).values()
    return f"{state['size']} bytes of {state['modified']}"


@pytest.mark.parametrize("seconds", [60, -86400])
def test_missing_refuses_a_file_whose_input_has_another_date(tmp_path, seconds):
    """An older date too: ``rsync -a`` and ``cp -p`` keep the date of what they copy (ADR 0048)."""
    again = written_once(tmp_path)
    [file] = (tmp_path / "outdata").rglob("*_2t_1851*.nc")
    was, date = said(file), file.stat().st_mtime
    os.utime(file, (date + seconds,) * 2)
    assert again() == (f"{file}: was {was}, now {said(file)}",)
    os.utime(file, (date, date))
    assert again() == ()


def test_missing_refuses_a_file_whose_input_has_another_size(tmp_path):
    again = written_once(tmp_path)
    [file] = (tmp_path / "outdata").rglob("*_2t_1851*.nc")
    was, date = said(file), file.stat().st_mtime
    with netCDF4.Dataset(file, "a") as ds:
        ds.comment = "corrected " * 1000
    os.utime(file, (date, date))
    assert again() == (f"{file}: was {was}, now {said(file)}",)


def test_reading_an_input_doesnt_change_it(tmp_path):
    again = written_once(tmp_path)
    [file] = (tmp_path / "outdata").rglob("*_2t_1851*.nc")
    xr.load_dataset(file)
    os.utime(file, (file.stat().st_atime + 60, file.stat().st_mtime))  # only read later
    assert again() == ()


def test_missing_refuses_a_file_whose_input_changed_while_it_was_made(tmp_path, monkeypatch):
    """The record has what was there before the first file was opened."""
    outdata(tmp_path)
    [file] = (tmp_path / "outdata").rglob("*_2t_1851*.nc")
    was, real = said(file), run_module.read_inputs

    def replaced(*args):
        data = real(*args)
        os.utime(file, (file.stat().st_mtime - 60,) * 2)
        return data

    rf = RunFile.load(runfile(tmp_path, select=[TAS]))
    with monkeypatch.context() as m:
        m.setattr(run_module, "read_inputs", replaced)
        [outcome] = run(rf)
    assert outcome.error is None
    [again] = run(rf, missing=True)
    assert again.error is not None
    assert again.error.problems == (f"{file}: was {was}, now {said(file)}",)


def test_a_file_that_a_grid_provider_names_can_come_later(tmp_path):
    """One that isn't there can be in the provider's list, such as a mask (ADR 0101)."""
    mask = tmp_path / "masks" / "mask.nc"

    def record():
        return {"grid_files": {"mesh": [str(mask)]}, "input_files": provenance.input_state([mask])}

    before = record()
    mask.parent.mkdir()
    mask.touch()
    assert provenance.changed_since(before, record()) == [f"{mask}: new among the grid's files"]


def test_a_record_without_the_input_files_state_is_refused(tmp_path):
    again = written_once(tmp_path)
    [record] = (tmp_path / "cmorized" / "records").glob("v*/*.json")
    content = json.loads(record.read_text())
    del content["input_files"]
    record.write_text(json.dumps(content))
    assert again() == ("input_files: not in the old record",)


def test_a_changed_file_in_a_mesh_folder_is_noticed(tmp_path):
    mesh = mesh_diag(tmp_path / "core3")

    def record():
        return {"grid_files": {"mesh": [str(mesh)]}, "input_files": provenance.input_state([mesh])}

    before = record()
    file = min(p for p in mesh.iterdir() if p.is_file())
    was = said(file)
    os.utime(file, (file.stat().st_mtime - 120,) * 2)
    (mesh / "another.nc").touch()
    (mesh / "a_folder").mkdir()  # only the files directly in it count
    assert provenance.changed_since(before, record()) == sorted(
        [
            f"{file}: was {was}, now {said(file)}",
            f"{mesh / 'another.nc'}: new among the grid's files",
        ]
    )
    file.unlink()
    (mesh / "another.nc").unlink()
    assert provenance.changed_since(before, record()) == [f"{file}: no longer there"]


@pytest.mark.parametrize("content", [None, "{", "[]", '{"recipe": "`2t`"}'])
def test_missing_refuses_a_file_without_a_record_it_can_read(tmp_path, content):
    outdata(tmp_path)
    rf = RunFile.load(runfile(tmp_path, select=[TAS]))
    run(rf)
    [record] = (tmp_path / "cmorized" / "records").glob("v*/*.json")
    record.unlink() if content is None else record.write_text(content)
    [outcome] = run(rf, missing=True)
    assert outcome.error is not None
    assert "without a record that can be read" in outcome.error.message


def test_the_command_line_ends_well_when_nothing_is_missing(tmp_path, capsys):
    outdata(tmp_path)
    path = str(runfile(tmp_path, select=[TAS]))
    assert main(["run", path]) == 0
    assert main(["run", path]) == 1
    assert main(["run", path, "--missing"]) == 0
    assert f"\nkept {TAS} -> " in capsys.readouterr().out


def test_model_facts_change_only_for_the_outputs_they_are_about():
    found = Plugins.installed()
    before = model_description(found.models["awiesm3-lr"], "awiesm3-lr")
    changed = replace(before.variables["2t"], units="degC")
    after = replace(before, variables={**before.variables, "2t": changed})
    recipes = {TAS: "`2t`", RSUT: "deaccumulate(tisr - tsr)"}

    def facts(model, branded):
        return model_facts(model, needs(recipes, model, found, branded))

    assert facts(before, TAS) != facts(after, TAS)
    assert facts(before, RSUT) == facts(after, RSUT)
    moved = {n: replace(g, path="/elsewhere") for n, g in before.grids.items()}
    assert facts(before, TAS) == facts(replace(before, grids=moved), TAS)


def test_the_record_keeps_a_scale_that_was_assumed(tmp_path):
    directory = outdata(tmp_path)
    for year in (1850, 1851):
        write(directory, "2t", "1", year=year, value=0.5)
    clt = "atmos.clt.tavg-u-hxy-u.mon.glb"
    runfile(tmp_path, select=[clt])
    recipes = tmp_path / "recipes.yaml"
    recipes.write_text(yaml.safe_dump({**yaml.safe_load(recipes.read_text()), clt: "`2t`"}))
    [outcome] = run(RunFile.load(tmp_path / "run.yaml"))
    assert outcome.error is None and outcome.path is not None
    record = json.loads(
        (
            tmp_path
            / "cmorized"
            / "records"
            / outcome.path.parent.name
            / f"{outcome.path.stem}.json"
        ).read_text()
    )
    assert record["conversion"] == {"scale": 100.0, "offset": 0.0}
    assert record["assumed_scale"] == ["2t: '1' names no scale; read as a plain fraction"]


def test_the_record_says_how_each_input_was_sampled(tmp_path):
    outdata(tmp_path)
    [outcome] = run(RunFile.load(runfile(tmp_path, select=[TASMAX])))
    assert outcome.error is None and outcome.path is not None
    record = json.loads(
        (
            tmp_path
            / "cmorized"
            / "records"
            / outcome.path.parent.name
            / f"{outcome.path.stem}.json"
        ).read_text()
    )
    assert record["time_method"] == {"tasmax": "maximum (file)"}
    assert "assumed_time_method" not in record


def test_a_mean_cant_make_a_daily_maximum(tmp_path):
    # the daily maximum output needs maxima; the 2 m mean has the right units and grid
    directory = outdata(tmp_path)
    for year in (1850, 1851):
        write_native(directory, "tasmax", year=year, operation="average")
    [outcome] = run(RunFile.load(runfile(tmp_path, select=[TASMAX])))
    assert outcome.error is not None
    assert "the output is a time maximum" in str(outcome.error)
    assert outcome.error.problems == ("tasmax: mean (file)",)


@pytest.mark.parametrize(
    ("recipe", "daily", "message"),
    [
        ("tasmax", "maximum", "take the maximum in the recipe: time_max(tasmax)"),
        ("time_mean(tasmax)", "maximum", "time_mean can't make it; use time_max"),
        ("time_max(tasmax)", "average", "unless each mean is a single time step"),
        (
            "tasmax",
            "average",
            "inputs sampled otherwise can't make it",
        ),  # no advice that fails next
    ],
)
def test_only_the_maximum_of_daily_maxima_is_a_monthly_maximum(tmp_path, recipe, daily, message):
    # for the mean, the input's method and units and the time axis all fit: only this check sees it
    monthly = "atmos.tas.tmax-h2m-hxy-u.mon.glb"
    directory = outdata(tmp_path)
    for year in (1850, 1851):
        write_native(directory, "tasmax", year=year, operation=daily)
    runfile(tmp_path, select=[monthly])
    recipes = tmp_path / "recipes.yaml"
    recipes.write_text(yaml.safe_dump({**yaml.safe_load(recipes.read_text()), monthly: recipe}))
    [outcome] = run(RunFile.load(tmp_path / "run.yaml"))
    assert outcome.path is None and outcome.error is not None
    assert message in str(outcome.error)


def test_the_monthly_maximum_of_the_hourly_gusts(tmp_path):
    monthly = "atmos.wsg.tmax-h10m-hxy-u.mon.glb"
    path = write_native(outdata(tmp_path), "wsg10", "m s-1", month=None, **subdaily("oifs_1h_gust"))
    with netCDF4.Dataset(path, "a") as ds:
        gusts = np.random.default_rng(3).gamma(4, 3, ds["wsg10"].shape).astype("float32")
        ds["wsg10"][:] = gusts
    given = {"directory": "outdata", "years": [1850, 1850]}
    runfile(tmp_path, select=[monthly], input=given)
    [outcome] = run(RunFile.load(tmp_path / "run.yaml"))
    assert outcome.error is None and outcome.path is not None
    with xr.open_dataset(outcome.path) as ds:
        wsg = ds["wsg"]
        assert ds.sizes["time"] == 12 and wsg.attrs["cell_methods"] == "area: mean time: maximum"
        np.testing.assert_array_equal(wsg.values[0].ravel(), gusts[: 31 * 24].max(axis=0))
        np.testing.assert_array_equal(wsg.values[-1].ravel(), gusts[-31 * 24 :].max(axis=0))
    folder = tmp_path / "cmorized" / "records" / outcome.path.parent.name
    record = json.loads((folder / f"{outcome.path.stem}.json").read_text())
    assert record["time_max"] == {
        "to": "mon",
        "periods": 12,
        "input_steps": 8760,
        "from": "1850-01-01",
        "until": "1851-01-01",
    }
    assert "time_mean" not in record


@pytest.mark.parametrize(
    ("variable", "name", "sign"), [("tasmax", "tmaxavg", 1), ("tasmin", "tminavg", -1)]
)
def test_the_monthly_mean_of_daily_extremes(tmp_path, variable, name, sign):
    monthly = f"atmos.tas.{name}-h2m-hxy-u.mon.glb"
    path = write_native(outdata(tmp_path), variable, year=1850)
    with netCDF4.Dataset(path, "a") as ds:
        daily = 280 + sign * np.random.default_rng(4).gamma(4, 3, ds[variable].shape)
        ds[variable][:] = daily = daily.astype("float32")
    given = {"directory": "outdata", "years": [1850, 1850]}
    runfile(tmp_path, select=[monthly], input=given)
    (tmp_path / "recipes.yaml").write_text(f"{monthly}: time_mean({variable})\n")
    [outcome] = run(RunFile.load(tmp_path / "run.yaml"))
    assert outcome.error is None and outcome.path is not None
    with xr.open_dataset(outcome.path, decode_times=False) as ds:
        word = "maximum" if sign == 1 else "minimum"
        assert (
            ds["tas"].attrs["cell_methods"]
            == f"area: mean time: {word} within days time: mean over days"
        )
        january = daily[:31].astype("float64").mean(axis=0)
        np.testing.assert_allclose(ds["tas"].values[0].ravel(), january, rtol=1e-6)
        assert ds["time"].attrs["climatology"] == "climatology_bnds"
        assert "bounds" not in ds["time"].attrs
        assert ds["climatology_bnds"].values[:2].tolist() == [[0, 31], [31, 59]]
        assert ds["time"].values[:2].tolist() == [15.5, 45]


@pytest.mark.parametrize("recipe", ["time_mean(wsg10)", "wsg10"])
def test_the_mean_of_hourly_maxima_is_not_the_mean_of_daily_maxima(tmp_path, recipe):
    # units, input method and time axis all fit, and the values would be too low
    monthly = "atmos.sfcWind.tmaxavg-h10m-hxy-u.mon.glb"
    write_native(outdata(tmp_path), "wsg10", "m s-1", month=None, **subdaily("oifs_1h_gust"))
    given = {"directory": "outdata", "years": [1850, 1850]}
    runfile(tmp_path, select=[monthly], input=given)
    (tmp_path / "recipes.yaml").write_text(f"{monthly}: {recipe}\n")
    [outcome] = run(RunFile.load(tmp_path / "run.yaml"))
    assert outcome.path is None and outcome.error is not None
    assert "made of the maximum of each day" in str(outcome.error)
    assert "read a daily stream of time method maximum" in str(outcome.error)


def test_daily_maxima_are_not_yet_their_monthly_mean(tmp_path):
    monthly = "atmos.tas.tmaxavg-h2m-hxy-u.mon.glb"
    outdata(tmp_path)
    runfile(tmp_path, select=[monthly])
    (tmp_path / "recipes.yaml").write_text(f"{monthly}: tasmax\n")
    [outcome] = run(RunFile.load(tmp_path / "run.yaml"))
    assert "average it in the recipe: time_mean(tasmax)" in str(outcome.error)


def test_point_inputs_with_time_bounds_were_read_as_means(tmp_path):
    # XIOS says instant, but each step's bounds are a day apart: the file contradicts itself
    directory = outdata(tmp_path)
    for year in (1850, 1851):
        path = write_native(directory, "tasmax", year=year, operation="average")
        with netCDF4.Dataset(path, "a") as ds:
            ds["tasmax"].online_operation = "instant"
    [outcome] = run(RunFile.load(runfile(tmp_path, select=[TASMAX])))
    assert outcome.error is not None
    assert "point (instantaneous) inputs with time bounds" in str(outcome.error)


SICONC = "seaIce.siconc.tavg-u-hxy-u.day.glb"


def test_siconc_fills_ice_free_water_with_zero_and_writes_percent(tmp_path):
    # a_ice is written only where there is ice; the description says missing means 0
    mesh = mesh_diag(tmp_path / "core3")
    model = awiesm3.model()
    grids = {**model.grids, "core3": replace(model.grids["core3"], path=str(mesh))}
    found = replace(Plugins.installed(), models={"awiesm3-lr": replace(model, grids=grids)})
    directory = tmp_path / "outdata"
    for year in (1850, 1851):
        write_fesom(directory, "a_ice", "1", year=year, daily=True, value=0.25, missing=[2, 3, 4])
    [outcome] = run(RunFile.load(runfile(tmp_path, select=[SICONC])), found)
    assert outcome.error is None and outcome.path is not None
    with xr.open_dataset(outcome.path) as ds:
        assert ds.sizes["time"] == 730
        np.testing.assert_allclose(ds["siconc"].values[0], [25, 25, 0, 0, 0, 25])
        assert ds["siconc"].attrs["units"] == "%"
    record = json.loads(
        (
            tmp_path
            / "cmorized"
            / "records"
            / outcome.path.parent.name
            / f"{outcome.path.stem}.json"
        ).read_text()
    )
    assert record["inputs"]["a_ice"]["missing_means"] == "0.0"
    assert record["inputs"]["a_ice"]["missing_note"].startswith("FESOM writes a_ice only")


SICONC_MON = "seaIce.siconc.tavg-u-hxy-u.mon.glb"


def test_monthly_siconc_is_the_mean_of_the_daily_fraction(tmp_path):
    mesh = mesh_diag(tmp_path / "core3")
    model = awiesm3.model()
    grids = {**model.grids, "core3": replace(model.grids["core3"], path=str(mesh))}
    found = replace(Plugins.installed(), models={"awiesm3-lr": replace(model, grids=grids)})
    directory = tmp_path / "outdata"
    for year in (1850, 1851):
        write_fesom(directory, "a_ice", "1", year=year, daily=True, value=0.25, missing=[2, 3, 4])
    [outcome] = run(RunFile.load(runfile(tmp_path, select=[SICONC_MON])), found)
    assert outcome.error is None and outcome.path is not None
    cftime = xr.coders.CFDatetimeCoder(use_cftime=True)
    with xr.open_dataset(outcome.path, decode_times=cftime) as ds:
        assert ds.sizes["time"] == 24
        np.testing.assert_allclose(ds["siconc"].values[0], [25, 25, 0, 0, 0, 25])
        assert str(ds["time_bnds"].values[1, 0]) == "1850-02-01 00:00:00"
        assert ds["siconc"].attrs["cell_methods"] == "area: time: mean"
    record = json.loads(
        (
            tmp_path
            / "cmorized"
            / "records"
            / outcome.path.parent.name
            / f"{outcome.path.stem}.json"
        ).read_text()
    )
    assert record["time_mean"] == {
        "to": "mon",
        "periods": 24,
        "input_steps": 730,
        "from": "1850-01-01",
        "until": "1852-01-01",
    }


def test_monthly_thickness_and_mass_come_from_hnode(tmp_path):
    mesh = mesh_diag(tmp_path / "core3")
    model = awiesm3.model()
    grids = {**model.grids, "core3": replace(model.grids["core3"], path=str(mesh))}
    found = replace(Plugins.installed(), models={"awiesm3-lr": replace(model, grids=grids)})
    directory = tmp_path / "outdata"
    for year in (1850, 1851):
        write_fesom(directory, "hnode", "m", year=year, value=5.0, missing=[1])
    monthly = ["ocean.thkcello.tavg-ol-hxy-sea.mon.glb", "ocean.masscello.tavg-ol-hxy-sea.mon.glb"]
    outcomes = run(RunFile.load(runfile(tmp_path, select=monthly)), found)
    assert [o.error for o in outcomes] == [None, None]
    thickness, mass = (xr.open_dataset(o.path) for o in outcomes)
    assert thickness.sizes["time"] == 24
    assert thickness["thkcello"].attrs["units"] == "m"
    np.testing.assert_allclose(mass["masscello"].values, 1030 * thickness["thkcello"].values)
    assert mass["masscello"].attrs["units"] == "kg m-2"
    assert np.isnan(thickness["thkcello"].values[0, :, 1]).all()  # a missing node stays missing


def test_zos_with_the_global_mean_taken_out_by_the_mesh_cell_area(tmp_path):
    """A recipe with a model variable and a grid field, daily and as a monthly mean."""
    mesh = mesh_diag(tmp_path / "core3")
    height = np.array([0.5, 1.0, -0.5, 0.25, 2.0, -1.0])
    for year in (1850, 1851):
        write_fesom(tmp_path / "outdata", "ssh", "m", year=year, value=height, missing=[4])
    select = ["ocean.zos.tavg-u-hxy-sea.day.glb", "ocean.zos.tavg-u-hxy-sea.mon.glb"]
    outcomes = run(with_grids(tmp_path, {"core3": str(mesh)}, select))
    assert [o.error for o in outcomes] == [None, None]
    area = np.arange(1.0, 7)  # cell n is n + 1 times as large
    area[4] = 0  # a cavity: no value, so not in the mean either
    want = height - np.average(height, weights=area)
    want[4] = np.nan
    for outcome, steps in zip(outcomes, (730, 24), strict=True):
        with xr.open_dataset(outcome.path) as ds:
            assert ds["zos"].dims[0] == "time" and ds.sizes["time"] == steps
            np.testing.assert_allclose(ds["zos"].values, np.tile(want, (steps, 1)), rtol=1e-6)


def test_monthly_ocean_from_daily_values(tmp_path):
    """Squares are taken day by day, so they hold the variance within the month; the mixed layer
    depth turns positive."""
    mesh = mesh_diag(tmp_path / "core3")
    day = np.arange(365)[:, None]
    base = np.array([0.5, 1.0, -0.5, 0.25, 2.0, -1.0])
    given = {
        "sst": 10 + day % 7 + base,
        "sss": 34 + (day % 5) / 10 + base,
        "ssh": day % 3 + base,
        "MLD4": -(50 + day % 11 + base),
    }
    directory = tmp_path / "outdata"
    for name, value in given.items():
        write_fesom(directory, name, FESOM_UNITS[name], value=value, missing=[4])
    names = ("tos", "tossq", "sos", "sossq", "zossq", "mlotst", "mlotstsq")
    select = [f"ocean.{n}.tavg-u-hxy-sea.mon.glb" for n in names]
    one_year = {"directory": "outdata", "years": [1850, 1850], "grids": {"core3": str(mesh)}}
    outcomes = run(RunFile.load(runfile(tmp_path, input=one_year, select=select)))
    assert [o.error for o in outcomes] == [None] * len(names)
    area = np.array([1.0, 2, 3, 4, 0, 6])  # the cavity has no value, so it isn't in the mean
    height = given["ssh"] - np.average(given["ssh"], weights=area, axis=1)[:, None]
    daily = {
        "tos": given["sst"],
        "tossq": given["sst"] ** 2,
        "sos": given["sss"],
        "sossq": given["sss"] ** 2,
        "zossq": height**2,
        "mlotst": -given["MLD4"],
        "mlotstsq": given["MLD4"] ** 2,
    }
    for name, outcome in zip(names, outcomes, strict=True):
        with xr.open_dataset(outcome.path) as ds:
            assert ds.sizes["time"] == 12
            want = daily[name][31:59].mean(axis=0)
            want[4] = np.nan
            np.testing.assert_allclose(ds[name].values[1], want, rtol=1e-6, err_msg=name)


@pytest.mark.parametrize(("frequency", "steps"), [("mon", 12), ("day", 365)])
def test_vertical_velocity_from_the_edges_of_the_layers(tmp_path, frequency, steps):
    """One column per node: 0, 1, 4, 9, 16 from the surface down. Node 1 ends at the third edge, so
    it has two layers."""
    mesh = mesh_diag(tmp_path / "core3")
    value = np.tile(np.arange(5.0) ** 2, (steps, 6, 1))
    value[:, 1, 3:] = np.nan
    name = f"w_sea@fesom_{frequency}"
    write_fesom(tmp_path / "outdata", name, FESOM_UNITS["w_sea"], value=value)
    wo = f"ocean.wo.tavg-ol-hxy-sea.{frequency}.glb"
    one_year = {"directory": "outdata", "years": [1850, 1850], "grids": {"core3": str(mesh)}}
    (outcome,) = run(RunFile.load(runfile(tmp_path, input=one_year, select=[wo])))
    assert outcome.error is None
    with xr.open_dataset(outcome.path) as ds:
        column = ds["wo"].transpose("time", "i", "lev").values
        np.testing.assert_allclose(column[0, 0], [0.5, 2.5, 6.5, 12.5])
        np.testing.assert_allclose(column[-1, 1], [0.5, 2.5, np.nan, np.nan])
        assert len(column) == steps
        assert ds["lev"].values.tolist() == [2.5, 7.5, 15.0, 25.0]
        assert ds["lev_bnds"].values.tolist() == [[0, 5], [5, 10], [10, 20], [20, 30]]


def test_the_mass_that_moves_upward_goes_through_the_water_only(tmp_path):
    """The flow and the area are multiplied at the edges. At the sea floor the mesh has no area
    left, so nothing flows through it. Node 1 is under an ice shelf."""
    mesh = mesh_diag(tmp_path / "core3")
    area = nod_area(len(INTERFACES), 6)
    wet = area[:-1] > 0  # the layers with water, and there the edges on either side of them
    there = np.vstack([wet, np.zeros(6, bool)]) | np.vstack([np.zeros(6, bool), wet])
    flow = {"w_sea": 2e-6, "bolus_w": -5e-7}
    for name, value in flow.items():
        field = np.where(there, value, np.nan).T[None] * np.arange(1.0, 13.0)[:, None, None]
        write_fesom(tmp_path / "outdata", name, FESOM_UNITS[name], value=field)
    wmo = "ocean.wmo.tavg-ol-hxy-sea.mon.glb"
    one_year = {"directory": "outdata", "years": [1850, 1850], "grids": {"core3": str(mesh)}}
    (outcome,) = run(RunFile.load(runfile(tmp_path, input=one_year, select=[wmo])))
    assert outcome.error is None
    want = 1030 * 1.5e-6 * (area[:-1] + area[1:]) / 2
    want[~wet] = np.nan
    with xr.open_dataset(outcome.path) as ds:
        assert ds["wmo"].attrs["units"] == "kg s-1"
        got = ds["wmo"].transpose("time", "lev", "i").values
        np.testing.assert_allclose(got[0], want, rtol=1e-6)
        np.testing.assert_allclose(got[11], 12 * want, rtol=1e-6)
    assert np.isnan(want[0]).tolist() == [False, True, False, False, False, False]


def test_a_field_at_the_edges_does_not_go_with_data_in_the_layers(tmp_path):
    mesh = mesh_diag(tmp_path / "core3")
    write_fesom(tmp_path / "outdata", "hnode", "m")
    write_fesom(tmp_path / "outdata", "sst", "degC")
    volume, surface = "ocean.volcello.tavg-ol-hxy-sea.mon.glb", "ocean.tos.tavg-u-hxy-sea.day.glb"
    recipes = tmp_path / "edges.yaml"
    recipes.write_text(f"{volume}: edge_area * hnode\n{surface}: sst * edge_area\n")
    one_year = {"directory": "outdata", "years": [1850, 1850], "grids": {"core3": str(mesh)}}
    path = runfile(tmp_path, input=one_year, select=[volume, surface], recipes=str(recipes))
    for branded, where in ((volume, "in the layers"), (surface, "without levels")):
        (error,) = [str(o.error) for o in run(RunFile.load(path)) if o.branded == branded]
        assert f"edge_area: is at the edges of the layers, and the data is {where}" in error


def with_grids(tmp_path, grids, select=(SICONC,)):
    given = {"directory": "outdata", "years": [1850, 1851], "grids": grids}
    return RunFile.load(runfile(tmp_path, select=list(select), input=given))


def test_the_run_file_says_where_the_mesh_is(tmp_path):
    (tmp_path / "meshes").mkdir()
    mesh = mesh_diag(tmp_path / "meshes" / "core3")
    for year in (1850, 1851):
        write_fesom(tmp_path / "outdata", "a_ice", "1", year=year, daily=True, value=0.25)
    [outcome] = run(with_grids(tmp_path, {"core3": "meshes/core3"}))  # relative to the run file
    assert outcome.error is None and outcome.path is not None
    record = json.loads(
        (
            tmp_path
            / "cmorized"
            / "records"
            / outcome.path.parent.name
            / f"{outcome.path.stem}.json"
        ).read_text()
    )
    assert record["grid_path"] == str(mesh)


def test_without_the_mesh_only_its_outputs_are_refused(tmp_path):
    outdata(tmp_path)
    for year in (1850, 1851):
        write_fesom(tmp_path / "outdata", "a_ice", "1", year=year, daily=True, value=0.25)
    ice, tas = run(RunFile.load(runfile(tmp_path, select=[SICONC, TAS])))
    assert tas.error is None
    assert str(ice.error) == (
        "[edge] grid 'core3': the run file doesn't say where the mesh is; "
        "add input.grids: {core3: <folder with fesom.mesh.diag.nc>}"
    )


@pytest.mark.parametrize("command", [run, diagnose])
def test_a_path_for_a_grid_that_takes_none_is_refused(tmp_path, command):
    with pytest.raises(MipwrightError) as err:
        command(with_grids(tmp_path, {"core2": "x", "oifs_remapped": "y"}))
    assert err.value.layer == "edge"
    assert [p.split(":")[0] for p in err.value.problems] == [
        "input.grids.core2",
        "input.grids.oifs_remapped",
    ]
    assert err.value.problems[0].endswith(
        "(such grids: core3, core3_triangles, lpj_guess, lpj_guess_soil, oifs_cfc12, oifs_ch4, "
        "oifs_co2, oifs_edges, oifs_gas_climatology, oifs_gas_levels, oifs_height, "
        "oifs_land_share, oifs_levels, oifs_n2o, oifs_regular_cells)"
    )


@pytest.mark.parametrize("grids", [["core3"], {"core3": None}, {"core3": ""}, "core3"])
def test_grids_is_a_mapping_of_names_to_paths(tmp_path, grids):
    with pytest.raises(MipwrightError, match=r"input\.grids: .*, expected a mapping of grid names"):
        with_grids(tmp_path, grids)


def test_a_new_version_keeps_the_record_of_the_old_one(tmp_path):
    outdata(tmp_path)
    records = []
    for version in ("v20261220", "v20261221"):
        output = {"root": "cmorized", "version": version}
        [outcome] = run(RunFile.load(runfile(tmp_path, select=[TAS], output=output)))
        assert outcome.error is None and outcome.path is not None
        records.append(tmp_path / "cmorized" / "records" / version / f"{outcome.path.stem}.json")
    assert [
        version in json.loads(r.read_text())["output"]
        for r, version in zip(records, ("v20261220", "v20261221"), strict=True)
    ] == [True, True]


def broken_reader(error):
    """The installed plugins with a reader that raises ``error`` for ``2t`` only."""
    found = Plugins.installed()
    reader = cast(Any, found.readers["xios"])

    class Broken:
        name = "xios"

        def files(self, variable, directory, year):
            return reader.files(variable, directory, year)

        def read(self, files, variables, geometry):
            if any(v.name == "2t" for v in variables):
                raise error
            return reader.read(files, variables, geometry)

    return replace(found, readers={**found.readers, "xios": Broken()})


@pytest.mark.parametrize(
    ("error", "said"),
    [
        (OSError("NetCDF: HDF error"), "[model] OSError: NetCDF: HDF error"),
        (KeyError("lat"), "[plugin] unexpected KeyError: 'lat'"),
    ],
)
def test_one_outputs_crash_does_not_stop_the_others(tmp_path, error, said):
    outdata(tmp_path)
    found = broken_reader(error)
    runs = RunFile.load(runfile(tmp_path, select=[TAS, RSUT]))
    outcomes = {o.branded: o for o in run(runs, found)}
    assert outcomes[RSUT].error is None
    assert str(outcomes[TAS].error).startswith(said)
    d = diagnose(runs, found)
    assert d[TAS]["read"].status == "failed" and d[TAS]["read"].problems[0] == said
    assert d[RSUT]["read"].status == "ok"


def test_no_output_is_published_when_its_record_cant_be_written(tmp_path, monkeypatch):
    outdata(tmp_path)
    monkeypatch.setattr("mipwright.provenance.cmip_versions", lambda: {"tables": np.float32(1)})
    [outcome] = run(RunFile.load(runfile(tmp_path, select=[TAS])))
    assert "not JSON serializable" in str(outcome.error)
    assert not list((tmp_path / "cmorized").rglob("*.nc"))


def test_a_grid_fields_numpy_attributes_go_into_the_record(tmp_path):
    mesh = mesh_diag(tmp_path / "core3")
    model = awiesm3.model()
    provider = Plugins.installed().grids["fesom_mesh"]

    class WithNumbers:
        name = "fesom_mesh"

        def geometry(self, grid, sample):
            made = provider.geometry(grid, sample)
            made.fields["cell_area"].attrs["earth_radius"] = np.float32(6371000)
            return made

    grids = {**model.grids, "core3": replace(model.grids["core3"], path=str(mesh))}
    found = Plugins.installed()
    found = replace(
        found,
        models={"awiesm3-lr": replace(model, grids=grids)},
        grids={**found.grids, "fesom_mesh": WithNumbers()},
    )
    area = "ocean.areacello.ti-u-hxy-u.fx.glb"
    [outcome] = run(RunFile.load(runfile(tmp_path, select=[area])), found)
    assert outcome.error is None and outcome.path is not None


def load_problems(tmp_path, **changes):
    with pytest.raises(MipwrightError) as err:
        RunFile.load(runfile(tmp_path, **changes))
    return err.value.problems


@pytest.mark.parametrize("select", [[], None, TAS])
def test_select_is_a_list_with_something_in_it(tmp_path, select):
    """An empty list ran every recipe."""
    assert load_problems(tmp_path, select=select) == (
        f"select: {select!r}, expected a list of branded names; leave select out for every recipe",
    )


def test_an_output_selected_twice(tmp_path, capsys):
    assert load_problems(tmp_path, select=[TAS, RSUT, TAS]) == (f"select: {TAS!r} is listed twice",)
    outdata(tmp_path)
    assert main(["run", str(runfile(tmp_path)), "--only", TAS, "--only", TAS]) == 0
    assert capsys.readouterr().out.count("ok  ") == 1


def test_unknown_keys_and_blank_paths_in_input_and_output(tmp_path):
    problems = load_problems(
        tmp_path,
        input={"directory": "outdata", "years": [1850, 1851], "month": [3, 5]},
        output={"root": None, "versoin": "v20261220", "version": "2026"},
    )
    assert problems == (
        "input.month: unknown key (known: directory, years, months, grids)",
        "output.versoin: unknown key (known: root, version)",
        "output.root: None, expected a path",
        "output.version: '2026', expected v and a date, like v20261222",
    )


def test_sections_that_are_not_mappings(tmp_path):
    problems = load_problems(tmp_path, input="outdata", identity="AWI")
    assert problems[0] == "input: 'outdata', expected a mapping (directory, years, months, grids)"
    assert "identity: 'AWI', expected a mapping" in problems


@pytest.mark.parametrize(
    ("text", "said"),
    [("", "expected branded names with their recipes"), (f"{TAS}:\n", "no recipe after the name")],
)
def test_a_recipes_file_with_nothing_in_it(tmp_path, text, said):
    path = runfile(tmp_path, select=[TAS])
    (tmp_path / "recipes.yaml").write_text(text)
    with pytest.raises(MipwrightError) as err:
        RunFile.load(path)
    assert len(err.value.problems) == 1 and err.value.problems[0].endswith(said)


def test_an_output_whose_record_cant_be_written_is_removed(tmp_path, monkeypatch):
    """It stayed without a record, and the next run refused to overwrite it."""
    outdata(tmp_path)
    runs = RunFile.load(runfile(tmp_path, select=[TAS]))
    real = os.replace

    def full(source, target):
        if str(target).endswith(".json"):
            raise OSError(errno.ENOSPC, "No space left on device")
        real(source, target)

    with monkeypatch.context() as m:
        m.setattr("mipwright.run.os.replace", full)
        [outcome] = run(runs)
    assert str(outcome.error).startswith("[edge] can't write the run record, so tas_")
    assert [p for p in (tmp_path / "cmorized").rglob("*") if p.is_file()] == []
    [again] = run(runs)
    assert again.error is None and again.path is not None and again.path.is_file()


def test_the_output_periods_are_worked_out_once(tmp_path, monkeypatch):
    mesh_diag(tmp_path / "core3")
    for year in (1850, 1851):
        write_fesom(tmp_path / "outdata", "a_ice", "1", year=year, daily=True, value=0.25)
    calls = []
    real = timemean.periods
    monkeypatch.setattr("mipwright.recipe.evaluate.periods", lambda *a: calls.append(a) or real(*a))
    given = {"directory": "outdata", "years": [1850, 1851], "grids": {"core3": "core3"}}
    [outcome] = run(RunFile.load(runfile(tmp_path, select=[SICONC_MON], input=given)))
    assert outcome.error is None and len(calls) == 1
