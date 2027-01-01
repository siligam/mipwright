"""``mipwright diagnose`` with AWI-ESM3's model package on XIOS-like files: every stage of every
output in one pass, nothing written. Some are lessons from an earlier pipeline."""

import json
from dataclasses import replace
from pathlib import Path

import pytest
import xarray as xr
import yaml
from killed_worker import ONCE, diagnosis_killed_at_rsut
from test_run import ATMOS, RSUT, SICONC_MON, TA, TAS, TASMAX, outdata, runfile
from xios_files import mesh_diag, write, write_fesom

from mipwright import diagnose as diagnose_module
from mipwright import write as write_module
from mipwright.cli import main
from mipwright.diagnose import diagnose
from mipwright.errors import MipwrightError
from mipwright.run import run
from mipwright.runfile import RunFile
from mipwright.stages import Plugins, model_description

STAGES = ["recipe", "spec", "identity", "files", "read", "years", "time", "units", "finish"]


def statuses(diagnosis, branded):
    return {s.name: s.status for s in diagnosis[branded].stages}


def with_model(change):
    """The installed plugins with AWI-ESM3's description changed by ``change``."""
    found = Plugins.installed()
    model = change(model_description(found.models["awiesm3-lr"], "awiesm3-lr"))
    return replace(found, models={**found.models, "awiesm3-lr": model})


def with_recipe(tmp_path, branded, text):
    path = tmp_path / "recipes.yaml"
    recipes = yaml.safe_load(path.read_text())
    path.write_text(yaml.safe_dump({**recipes, branded: text}))


def test_a_good_run_file_passes_every_stage_and_writes_nothing(tmp_path):
    outdata(tmp_path)
    d = diagnose(RunFile.load(runfile(tmp_path)))
    assert d.ok and [o.branded for o in d.outputs] == ATMOS
    assert [s.name for s in d[TAS].stages] == STAGES
    assert not (tmp_path / "cmorized").exists()
    notes = d[TAS]["finish"].notes
    assert notes[0].startswith(f"would write {tmp_path / 'cmorized'}/MIP-DRS7/")
    assert notes[0].endswith("_185001-185112.nc")
    assert "time: 24 steps" in "\n".join(d[TAS]["read"].notes)


def test_problems_in_several_outputs_and_stages_in_one_pass(tmp_path):
    outdata(tmp_path, skip={("tsr", 1851)})
    runfile(tmp_path)
    with_recipe(tmp_path, TA, "tt")  # no such input
    d = diagnose(RunFile.load(tmp_path / "run.yaml"))
    assert not d.ok
    assert statuses(d, TA) == {"recipe": "failed"} | {s: "skipped" for s in STAGES[1:]}
    assert "tt" in d[TA]["recipe"].problems[0]
    # a missing file: the spec and identity still checked, the read and later stages wait
    assert statuses(d, RSUT) == {
        "recipe": "ok",
        "spec": "ok",
        "identity": "ok",
        "files": "failed",
        "read": "skipped",
        "years": "skipped",
        "time": "skipped",
        "units": "skipped",
        "finish": "skipped",
    }
    assert d[RSUT]["files"].problems[1].endswith("atm_remapped_1m_tsr_1851-1851.nc")
    assert d[TAS].ok


def test_a_grid_label_cmip7_doesnt_know_fails_identity_without_a_file(tmp_path):
    # Phase 5: the writer refuses an unregistered grid label; diagnose says so up front
    def relabel(model):
        grid = replace(model.grids["oifs_remapped"], label="g999")
        return replace(model, grids={**model.grids, "oifs_remapped": grid})

    d = diagnose(RunFile.load(runfile(tmp_path, select=[TAS])), with_model(relabel))
    assert statuses(d, TAS)["identity"] == "failed"
    assert "g999" in "\n".join(d[TAS]["identity"].problems)
    assert d[TAS]["files"].status == "failed"  # no outdata: reported alongside


def test_units_that_dont_convert_stop_before_computing(tmp_path):
    outdata(tmp_path)
    runfile(tmp_path, select=[TAS])
    with_recipe(tmp_path, TAS, "tisr")  # J m-2 for a temperature
    d = diagnose(RunFile.load(tmp_path / "run.yaml"))
    assert d[TAS]["units"].status == "failed"
    assert d[TAS]["units"].problems[0].startswith("[recipe] tas: can't convert 'J m-2' to 'K'")
    assert d[TAS]["finish"].status == "skipped"
    assert d[TAS]["finish"].notes == ("needs the units stage",)


def test_each_input_is_summarised_with_its_units(tmp_path):
    outdata(tmp_path)
    d = diagnose(RunFile.load(runfile(tmp_path, select=[RSUT])))
    assert d[RSUT]["recipe"].notes == (
        "tisr: stream oifs_1m_accumulated (its only stream)",
        "tsr: stream oifs_1m_accumulated (its only stream)",
    )
    reads = "\n".join(d[RSUT]["read"].notes)
    assert "tisr:" in reads and "units J m-2" in reads


def test_years_read_that_the_run_leaves_out_are_noted(tmp_path):
    outdata(tmp_path)

    def one_file(model):  # a pattern without {year}: every run year reads the 1850 file
        stream = replace(model.streams["oifs_1m"], files="oifs/atm_remapped_1m_2t_1850-1850.nc")
        return replace(model, streams={**model.streams, "oifs_1m": stream})

    rf = RunFile.load(
        runfile(tmp_path, select=[TAS], input={"directory": "outdata", "years": [1851, 1851]})
    )
    d = diagnose(rf, with_model(one_file))
    assert any(
        "the files hold 1850-1850; input.years takes 1851-1851" in n for n in d[TAS]["read"].notes
    )
    # and none of the run's year is there: the years stage fails, the others still run
    assert d[TAS]["years"].problems[1:] == ("ends 1851-01-01, before 1852-01-01",)
    assert d[TAS]["finish"].status == "ok"


def test_an_output_file_that_exists_is_noted(tmp_path):
    outdata(tmp_path)
    rf = RunFile.load(runfile(tmp_path, select=[TAS]))
    target = diagnose(rf)[TAS]["finish"].notes[0].removeprefix("would write ")
    Path(target).parent.mkdir(parents=True)
    Path(target).touch()
    assert "that file exists: run refuses to overwrite it" in diagnose(rf)[TAS]["finish"].notes


def test_a_file_with_some_of_the_same_years_is_noted(tmp_path):
    outdata(tmp_path)
    one = runfile(tmp_path, select=[TAS], input={"directory": "outdata", "years": [1850, 1850]})
    [outcome] = run(RunFile.load(one))
    assert outcome.path is not None
    both = RunFile.load(runfile(tmp_path, select=[TAS]))
    noted = diagnose(both)[TAS]["finish"].notes
    assert any(n.startswith(f"{outcome.path.name} has some of the same time") for n in noted)
    [refused] = run(both)
    assert refused.error is not None and refused.error.problems == (outcome.path.name,)


def test_the_report_as_data_says_what_the_text_says(tmp_path):
    outdata(tmp_path, skip={("tsr", 1851)})
    d = diagnose(RunFile.load(runfile(tmp_path)))
    data = json.loads(json.dumps(d.as_dict()))
    text = str(d)
    assert data["ok"] is False and data["not_checked"]
    for out in data["outputs"]:
        assert f"{'ok  ' if out['ok'] else 'FAIL'} {out['branded']}" in text
        for stage in out["stages"]:
            assert all(p in text for p in stage["problems"])
            assert all(f"note: {n}" in text for n in stage["notes"])


def test_command_line(tmp_path, capsys):
    outdata(tmp_path, skip={("tsr", 1851)})
    path = runfile(tmp_path)
    assert main(["diagnose", str(path), "--only", TAS]) == 0
    out = capsys.readouterr().out
    assert out.startswith("diagnose ") and f"ok   {TAS}" in out and RSUT not in out
    assert main(["diagnose", str(path)]) == 1
    assert f"FAIL {RSUT}" in capsys.readouterr().out
    assert not (tmp_path / "cmorized").exists()


def test_command_line_json(tmp_path, capsys):
    outdata(tmp_path)
    assert main(["diagnose", str(runfile(tmp_path)), "--only", TAS, "--json"]) == 0
    captured = capsys.readouterr()
    data = json.loads(captured.out)
    assert data["ok"] is True and [o["branded"] for o in data["outputs"]] == [TAS]
    assert captured.err == ""  # no progress lines with --json
    [outcome] = run(RunFile.load(runfile(tmp_path, select=[TAS])))
    assert data["outputs"][0]["would_write"] == [str(f.path) for f in outcome.files]


def test_no_files_to_write_when_a_stage_failed(tmp_path):
    outdata(tmp_path, skip={("tsr", 1851)})
    d = diagnose(RunFile.load(runfile(tmp_path, select=[RSUT])))
    assert d.as_dict()["outputs"][0]["would_write"] == []
    longer = {"directory": "outdata", "years": [1850, 1851], "months": [1, 11]}
    assert diagnose(RunFile.load(runfile(tmp_path, select=[TAS], input=longer)))[TAS].would_write
    [file] = (tmp_path / "outdata").rglob("*_2t_1851*.nc")
    with xr.open_dataset(file) as ds:
        short = ds.isel(time_counter=slice(0, 6)).load()
    file.unlink()
    short.to_netcdf(file)
    d = diagnose(RunFile.load(runfile(tmp_path, select=[TAS])))
    assert (d[TAS]["years"].status, d[TAS]["finish"].status) == ("failed", "ok")
    assert d[TAS].would_write == ()


def test_command_line_unknown_only(tmp_path, capsys):
    assert main(["diagnose", str(runfile(tmp_path)), "--only", "atmos.nope"]) == 1
    assert "--only: no recipe for atmos.nope" in capsys.readouterr().err


CLT = "atmos.clt.tavg-u-hxy-u.mon.glb"


def bare_2t(tmp_path):
    """Files whose 2t says only '1', and a cloud cover recipe on it (the table wants %)."""
    directory = outdata(tmp_path)
    for year in (1850, 1851):
        write(directory, "2t", "1", year=year, value=0.5)
    runfile(tmp_path, select=[CLT])
    with_recipe(tmp_path, CLT, "`2t`")


def test_a_scale_the_units_dont_name_is_noted_as_assumed(tmp_path):
    bare_2t(tmp_path)
    d = diagnose(RunFile.load(tmp_path / "run.yaml"))
    assert d[CLT].ok
    assert d[CLT]["units"].notes == (
        "recipe gives 1; converted by scale 100.0, offset 0.0",
        "assumed scale: 2t: '1' names no scale; read as a plain fraction",
    )


def test_a_dimensionless_declaration_settles_the_scale(tmp_path):
    bare_2t(tmp_path)

    def percent(model):
        return replace(
            model, variables={**model.variables, "2t": replace(model.variables["2t"], units="%")}
        )

    d = diagnose(RunFile.load(tmp_path / "run.yaml"), with_model(percent))
    assert d[CLT]["units"].notes == ("recipe gives %",)
    assert "units % (refined: file says '1', which names no scale)" in "\n".join(
        d[CLT]["read"].notes
    )


def test_a_time_method_conflict_fails_time_and_units_still_run(tmp_path):
    # the description contradicts the file: time fails, units is still checked, finish waits
    def contradict(model):
        minmax = replace(model.streams["oifs_day_minmax"], time_method="mean")
        return replace(model, streams={**model.streams, "oifs_day_minmax": minmax})

    outdata(tmp_path)
    runfile(tmp_path, select=[TASMAX])
    d = diagnose(RunFile.load(tmp_path / "run.yaml"), found=with_model(contradict))
    assert statuses(d, TASMAX) == {s: "ok" for s in STAGES[:6]} | {
        "time": "failed",
        "units": "ok",
        "finish": "skipped",
    }
    assert "the file says time method 'maximum'" in d[TASMAX]["time"].problems[0]


def test_diagnose_shows_each_inputs_steps_and_time_method(tmp_path):
    outdata(tmp_path)
    d = diagnose(RunFile.load(runfile(tmp_path, select=[TASMAX, RSUT])))
    assert d[TASMAX]["time"].notes == (
        "tasmax: steps day (stream oifs_day_minmax, time bounds)",
        "tasmax: maximum (file)",
    )
    assert d[RSUT]["time"].notes == (
        "tisr: steps mon (stream oifs_1m_accumulated, time bounds)",
        "tsr: steps mon (stream oifs_1m_accumulated, time bounds)",
        "tisr: mean (file)",
        "tsr: mean (file)",
    )


def test_diagnose_shows_the_time_mean(tmp_path):
    mesh_diag(tmp_path / "core3")
    for year in (1850, 1851):
        write_fesom(tmp_path / "outdata", "a_ice", "1", year=year, daily=True, value=0.25)
    given = {"directory": "outdata", "years": [1850, 1851], "grids": {"core3": "core3"}}
    d = diagnose(RunFile.load(runfile(tmp_path, select=[SICONC_MON], input=given)))
    assert d[SICONC_MON]["time"].notes[-1] == (
        "time_mean: 24 mon periods from 730 input steps, 1850-01-01 until 1852-01-01"
    )
    assert d[SICONC_MON].ok


def test_a_grid_label_that_cant_be_used_leaves_the_rest_of_the_diagnosis(tmp_path):
    """The file name in the finish notes raised, and the whole diagnosis was lost."""
    outdata(tmp_path)

    def relabel(model):
        return replace(model, grids={n: replace(g, label="G 1") for n, g in model.grids.items()})

    d = diagnose(RunFile.load(runfile(tmp_path, select=[TAS])), with_model(relabel))
    problems = "\n".join(d[TAS]["identity"].problems)  # the file name's and the attributes'
    assert "directory:" in problems and "name='grid_label'" in problems
    assert statuses(d, TAS)["finish"] == "ok"
    assert d[TAS]["finish"].notes[0].startswith("can't say more: [edge]")


def test_an_output_whose_file_cant_be_named_fails_its_finish_stage(tmp_path, monkeypatch):
    """As with ocean outputs every ten years: diagnose said ok, and run failed."""
    outdata(tmp_path)
    runs = RunFile.load(runfile(tmp_path, select=[TAS]))
    monkeypatch.delitem(write_module._TIME_RANGE, "mon")
    d = diagnose(runs)
    assert not d.ok and d[TAS]["finish"].status == "failed"
    assert d[TAS]["finish"].problems == ("[edge] no file time range for frequency 'mon'",)


def test_a_run_too_long_for_one_file_fails_its_finish_stage(tmp_path, monkeypatch):
    outdata(tmp_path)
    runs = RunFile.load(runfile(tmp_path, select=[TAS]))
    monkeypatch.setattr(write_module, "MAX_CHUNK_BYTES", 1000)
    d = diagnose(runs)
    assert not d.ok and "24 time steps are too many" in d[TAS]["finish"].problems[0]
    (outcome,) = run(runs)
    assert outcome.error is not None and "with input.months" in str(outcome.error)
    assert not list((tmp_path / "cmorized").rglob("*.nc*"))


def test_several_at_a_time_give_the_same_report(tmp_path):
    outdata(tmp_path, skip={("tsr", 1851)})
    runfile(tmp_path)
    with_recipe(tmp_path, TA, "tt")  # no such input
    rf = RunFile.load(tmp_path / "run.yaml")
    said: list[str] = []
    two = diagnose(rf, progress=said.append, jobs=2)
    assert not two.ok and two == diagnose(rf)
    assert said == list(rf.select)
    assert not (tmp_path / "cmorized").exists()


@pytest.mark.usefixtures("temporary_files_here")
def test_a_killed_process_fails_its_output_and_no_other(tmp_path, monkeypatch):
    outdata(tmp_path)
    monkeypatch.setattr(diagnose_module, "_one_alone", diagnosis_killed_at_rsut)
    d = diagnose(RunFile.load(runfile(tmp_path, select=[RSUT, TAS])), jobs=2)
    assert [(o.branded, o.ok) for o in d.outputs] == [(RSUT, False), (TAS, True)]
    [stage] = d[RSUT].stages
    assert (stage.name, stage.status, d[RSUT].would_write) == ("process", "failed", ())
    assert "killed twice" in stage.problems[0] and ".tmp" not in stage.problems[0]


@pytest.mark.usefixtures("temporary_files_here")
def test_an_output_whose_process_was_killed_is_diagnosed_again(tmp_path, monkeypatch):
    outdata(tmp_path)
    monkeypatch.setattr(diagnose_module, "_one_alone", diagnosis_killed_at_rsut)
    monkeypatch.setenv(ONCE, str(tmp_path / "killed"))
    said: list[str] = []
    rf = RunFile.load(runfile(tmp_path, select=[RSUT, TAS]))
    assert diagnose(rf, progress=said.append, jobs=2).ok and (tmp_path / "killed").exists()
    [line] = [one for one in said if "was killed" in one]
    assert "rsut" in line and said.count(RSUT) == 1


def test_command_line_several_at_a_time(tmp_path, capsys):
    outdata(tmp_path)
    path = str(runfile(tmp_path, select=[RSUT, TAS]))
    assert main(["diagnose", path, "--jobs", "auto", "--memory", "2G"]) == 0
    first = capsys.readouterr().err.splitlines()[0]
    assert first.startswith("... 1 job: ") and first.endswith(" 2.0 GB of memory to use")
    assert main(["diagnose", path, "--json", "--jobs", "2"]) == 0
    captured = capsys.readouterr()
    assert [o["branded"] for o in json.loads(captured.out)["outputs"]] == [RSUT, TAS]
    assert captured.err == ""


def test_jobs_that_make_no_sense_are_refused(tmp_path):
    rf = RunFile.load(runfile(tmp_path))
    with pytest.raises(MipwrightError, match="jobs: 0, expected 1 or more"):
        diagnose(rf, jobs=0)
    with pytest.raises(MipwrightError, match="plugins given by the caller"):
        diagnose(rf, Plugins.installed(), jobs=2)
