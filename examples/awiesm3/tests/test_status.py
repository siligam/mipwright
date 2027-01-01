"""``mipwright status``: what is done, out of date, failed or missing, against what ``run`` does."""

import json
import os
import shutil
import signal
import socket
import subprocess
import sys
from dataclasses import replace
from pathlib import Path
from typing import Any, cast

import pytest
import xarray as xr
import yaml
from test_run import IDENTITY, RSUT, TA, TAS, outdata, runfile
from xios_files import mesh_diag

from mipwright import fingerprint, provenance, stages
from mipwright import history as history_module
from mipwright import run as run_module
from mipwright.cli import main
from mipwright.run import run
from mipwright.runfile import RunFile
from mipwright.status import OutputStatus, RunStatus, status


def states(tmp_path, **changes):
    """Each output's state and why, by its branded name."""
    now = status(RunFile.load(runfile(tmp_path, **changes)))
    return {o.branded: (o.state, o.why) for o in now.outputs}


def test_before_the_first_run_everything_is_missing(tmp_path):
    outdata(tmp_path)
    now = status(RunFile.load(runfile(tmp_path, select=[TAS, RSUT])))
    assert [(o.branded, o.state) for o in now.outputs] == [(TAS, "missing"), (RSUT, "missing")]
    assert not now.ok and now.note is None
    assert not (tmp_path / "cmorized").exists()


def test_done_failed_and_never_asked_for(tmp_path):
    outdata(tmp_path, skip={("tsr", 1851)})
    [written, failed] = run(RunFile.load(runfile(tmp_path, select=[TAS, RSUT])))
    now = status(RunFile.load(runfile(tmp_path, select=[TAS, RSUT, TA])))
    tas, rsut, ta = now.outputs
    assert (tas.state, tas.files, tas.why) == ("done", (written.path,), ())
    assert rsut.state == "failed" and list(rsut.why[1:]) == str(failed.error).splitlines()
    assert ta.state == "missing" and ta.why == ("no run of this file was asked for it",)
    assert str(now).splitlines()[-1].endswith(": 1 of 3 done, 1 failed, 1 missing")


def test_a_failure_is_forgotten_once_the_file_is_there(tmp_path):
    outdata(tmp_path)
    path = runfile(tmp_path, select=[TAS])
    run(RunFile.load(path))
    [again] = run(RunFile.load(path))  # refuses to overwrite
    assert again.error is not None
    assert states(tmp_path, select=[TAS]) == {TAS: ("done", ())}


def test_no_input_is_read(tmp_path, monkeypatch):
    outdata(tmp_path)
    [outcome] = run(RunFile.load(runfile(tmp_path, select=[TAS])))
    opened, real = [], xr.open_dataset

    def noted(file, **kwargs):
        opened.append(file)
        return real(file, **kwargs)

    monkeypatch.setattr(xr, "open_dataset", noted)
    monkeypatch.setattr(stages, "read_inputs", lambda *a: pytest.fail("input was read"))
    states(tmp_path, select=[TAS])
    assert opened == [outcome.path]


def newer_input(tmp_path):
    [file] = (tmp_path / "outdata").rglob("*_2t_1851*.nc")
    later = file.stat().st_mtime + 60
    os.utime(file, (later, later))
    return {}


def older_input(tmp_path):
    [file] = (tmp_path / "outdata").rglob("*_2t_1851*.nc")
    os.utime(file, (file.stat().st_mtime - 86400,) * 2)
    return {}


def another_recipe(tmp_path):
    (tmp_path / "other.yaml").write_text(yaml.safe_dump({TAS: "`2t` * 1.0"}))
    return {"recipes": "other.yaml"}


def another_parent(tmp_path):
    parent = {**cast("dict[str, Any]", IDENTITY["parent"]), "branch_time_in_parent": 0}
    return {"identity": {**IDENTITY, "parent": parent}}


def no_record(tmp_path):
    [record] = (tmp_path / "cmorized" / "records").glob("v*/*.json")
    record.unlink()
    return {}


def damaged(tmp_path):
    [file] = (tmp_path / "cmorized").rglob("*.nc")
    file.write_text("no NetCDF")
    return {}


def no_input(tmp_path):
    [file] = (tmp_path / "outdata").rglob("*_2t_1851*.nc")
    file.unlink()
    return {}


@pytest.mark.parametrize(
    ("change", "said"),
    [
        (newer_input, "_2t_1851-1851.nc: was "),
        (older_input, "_2t_1851-1851.nc: was "),
        (another_recipe, "recipe: was '`2t`', now '`2t` * 1.0'"),
        (another_parent, "branch_time_in_parent: was 1826.0, now 0.0"),
        (no_record, "without a record that can be read"),
        (damaged, "the file can't be read"),
        (no_input, "1 input file(s) missing"),
    ],
)
def test_out_of_date_is_what_missing_refuses(tmp_path, change, said):
    outdata(tmp_path)
    run(RunFile.load(runfile(tmp_path, select=[TAS])))
    changes = change(tmp_path)
    [(state, why)] = states(tmp_path, select=[TAS], **changes).values()
    assert state == "out of date" and any(said in line for line in why)
    [outcome] = run(RunFile.load(runfile(tmp_path, select=[TAS], **changes)), missing=True)
    assert outcome.error is not None and said in str(outcome.error)


def test_other_code_is_out_of_date(tmp_path, monkeypatch):
    outdata(tmp_path)
    run(RunFile.load(runfile(tmp_path, select=[TAS])))
    real = fingerprint.of_package
    monkeypatch.setattr(
        fingerprint, "of_package", lambda name: {**real(name), "source": "sha256:new"}
    )
    [(state, why)] = states(tmp_path, select=[TAS]).values()
    assert state == "out of date"
    assert [line.split(":")[0] for line in why] == ["code.awiesm3.source", "code.mipwright.source"]


def test_a_file_over_other_years(tmp_path):
    outdata(tmp_path)
    one = {"directory": "outdata", "years": [1850, 1850]}
    run(RunFile.load(runfile(tmp_path, select=[TAS], input=one)))
    assert states(tmp_path, select=[TAS], input=one) == {TAS: ("done", ())}
    [(state, why)] = states(tmp_path, select=[TAS]).values()  # 1850 and 1851
    assert state == "out of date" and "over another time than this run, 185001-185112" in why[0]
    later = {"directory": "outdata", "years": [1851, 1851]}
    assert states(tmp_path, select=[TAS], input=later)[TAS][0] == "missing"
    months = {"directory": "outdata", "years": [1850, 1850], "months": [1, 3]}
    assert states(tmp_path, select=[TAS], input=months)[TAS][0] == "out of date"


def test_a_file_that_was_removed_is_missing(tmp_path):
    outdata(tmp_path)
    [outcome] = run(RunFile.load(runfile(tmp_path, select=[TAS])))
    assert outcome.path is not None
    outcome.path.unlink()
    [(state, [why])] = states(tmp_path, select=[TAS]).values()
    assert state == "missing" and why.startswith("it was there at ") and why.endswith("is gone")


def test_a_run_that_was_stopped(tmp_path, monkeypatch):
    outdata(tmp_path)

    def interrupted(*args):
        raise KeyboardInterrupt

    monkeypatch.setattr(run_module, "_one", interrupted)
    with pytest.raises(KeyboardInterrupt):
        run(RunFile.load(runfile(tmp_path, select=[TAS, RSUT])))
    [(state, [why])] = states(tmp_path, select=[TAS]).values()
    assert state == "missing" and why.endswith("while it was writing this")
    [(state, [why])] = states(tmp_path, select=[RSUT]).values()
    assert state == "missing" and why.endswith("was stopped before it")


def killed_run(tmp_path):
    """The history of a run that was killed while it wrote the first of two outputs."""
    outdata(tmp_path)
    script = (
        "import os, signal, sys; from pathlib import Path; from mipwright.run import RunFile, run; "
        "run(RunFile.load(Path(sys.argv[1])), "
        "progress=lambda _: os.kill(os.getpid(), signal.SIGKILL))"
    )
    path = runfile(tmp_path, select=[TAS, RSUT])
    env = {**os.environ, "TMPDIR": str(tmp_path)}  # it can't delete its temporary files, pytest can
    done = subprocess.run([sys.executable, "-c", script, str(path)], check=False, env=env)
    assert done.returncode == -signal.SIGKILL
    [history] = (tmp_path / "cmorized" / "records" / "runs").iterdir()
    return history


def change(history, **changes):
    history.write_text(json.dumps({**json.loads(history.read_text()), **changes}))


def test_a_run_that_was_killed_on_this_computer(tmp_path):
    history = killed_run(tmp_path)
    said = json.loads(history.read_text())
    assert said["host"] == socket.gethostname() and said["ended"] is None
    now = status(RunFile.load(runfile(tmp_path, select=[TAS, RSUT])))
    tas, rsut = now.outputs
    assert tas.state == "failed" and "was killed while it was writing this" in tas.why[0]
    assert rsut.state == "missing" and rsut.why[0].endswith("was killed before it")
    assert now.last_run is not None and now.last_run.killed
    assert str(now.last_run).endswith("and was killed")


def test_a_killed_run_does_not_hide_what_was_said_before(tmp_path):
    killed = json.loads(killed_run(tmp_path).read_text())
    runs = tmp_path / "cmorized" / "records" / "runs"

    def before(entry):
        said = {TAS: entry, RSUT: {"at": "2020-01-01T00:00:00Z", **entry}}
        times = {"started": "2020-01-01T00:00:00Z", "ended": "2020-01-01T00:01:00Z"}
        (runs / "0.json").write_text(json.dumps({**killed, **times, "outputs": said}))
        return states(tmp_path, select=[RSUT])[RSUT]

    later = f"the run started at {killed['started']} was killed before it"
    failed = before({"status": "failed", "error": "no input"})
    assert failed == ("failed", ("at 2020-01-01T00:00:00Z:", "no input", later))
    gone = "it was there at 2020-01-01T00:00:00Z, and is gone"
    assert before({"status": "written"}) == ("missing", (gone, later))
    assert before({"status": "not reached"}) == ("missing", (later,))


def test_a_run_on_another_computer_may_have_been_killed(tmp_path):
    history = killed_run(tmp_path)
    change(history, host="l40012", pid=4711, slurm_job="123")
    now = status(RunFile.load(runfile(tmp_path, select=[TAS, RSUT])))
    tas, rsut = now.outputs
    look = "; look for Slurm job 123, process 4711 on l40012"
    assert tas.state == "running" and tas.why[0].endswith("unless the run was killed since" + look)
    assert rsut.state == "missing" and rsut.why[0].endswith("is still going, or it was killed")
    assert str(now.last_run).endswith("and not ended, or it was killed" + look)
    # a history of an older version has none of it
    old = {"host", "pid", "pid_started", "slurm_job"}
    content = {k: v for k, v in json.loads(history.read_text()).items() if k not in old}
    history.write_text(json.dumps(content))
    [(state, [why])] = states(tmp_path, select=[TAS]).values()
    assert state == "running" and why.endswith("unless the run was killed since")


def test_a_process_with_the_same_number_is_not_the_run(tmp_path):
    history = killed_run(tmp_path)
    me = history_module._process(os.getpid())
    if me is None:
        pytest.skip("this system doesn't say when a process was started")
    boot, space, started = me.split()

    def state(process):
        change(history, pid=os.getpid(), pid_started=process)
        return states(tmp_path, select=[TAS])[TAS][0]

    assert state(me) == "running"
    assert state(f"{boot} {space} {int(started) - 1}") == "failed"
    assert state(f"another-boot {space} {started}") == "failed"
    assert state(f"{boot} pid:[1] {started}") == "running"  # in a container, it can't be said
    assert state(None) == "running"


def test_a_run_that_ends_while_status_looks_was_not_killed(tmp_path, monkeypatch):
    history = killed_run(tmp_path)

    def ends(_):
        change(history, ended="2099-01-01T00:00:00Z")
        return True

    monkeypatch.setattr(history_module, "_killed", ends)
    now = status(RunFile.load(runfile(tmp_path, select=[TAS])))
    assert now.last_run is not None and now.last_run.killed is False


def test_while_a_run_is_going(tmp_path):
    outdata(tmp_path)
    seen = []

    def look(_):
        now = status(RunFile.load(runfile(tmp_path, select=[TAS, RSUT])))
        seen.append([o.state for o in now.outputs])
        assert not any("killed" in line for o in now.outputs for line in o.why)
        assert not now.ok or seen[-1] == ["done", "done"]

    run(RunFile.load(runfile(tmp_path, select=[TAS, RSUT])), progress=look, finished=look)
    assert seen == [
        ["running", "missing"],
        ["done", "missing"],
        ["done", "running"],
        ["done", "done"],
    ]


def test_a_history_nobody_can_read_and_one_of_another_run_file_say_nothing(tmp_path):
    outdata(tmp_path, skip={("tsr", 1851)})
    run(RunFile.load(runfile(tmp_path, select=[RSUT])))
    runs = tmp_path / "cmorized" / "records" / "runs"
    [history] = runs.iterdir()
    (runs / "20991231T000000Z-0.json").write_text("{")
    (runs / "20991231T000000Z-1.json").write_text("[]")
    assert states(tmp_path, select=[RSUT])[RSUT][0] == "failed"
    history.write_text(json.dumps({**json.loads(history.read_text()), "run_file": "/other.yaml"}))
    assert states(tmp_path, select=[RSUT])[RSUT][0] == "missing"


def test_a_recipe_that_cant_run_has_a_status_too(tmp_path):
    outdata(tmp_path)
    (tmp_path / "other.yaml").write_text(yaml.safe_dump({TAS: "nothing_like_it", RSUT: "tisr"}))
    said = states(tmp_path, select=[TAS, RSUT], recipes="other.yaml")
    assert said[TAS][0] == "failed" and said[TAS][1][0] == "a run would stop at once:"
    assert said[RSUT][0] == "missing"


def test_fixed_fields_and_a_changed_mesh(tmp_path):
    mesh = mesh_diag(tmp_path / "core3")
    area = "ocean.areacello.ti-u-hxy-u.fx.glb"
    (tmp_path / "outdata").mkdir()
    inp = {"directory": "outdata", "years": [1850, 1851], "grids": {"core3": str(mesh)}}
    [outcome] = run(RunFile.load(runfile(tmp_path, select=[area], input=inp)))
    assert outcome.error is None
    assert states(tmp_path, select=[area], input=inp) == {area: ("done", ())}
    file = mesh / "mesh.nc"
    os.utime(file, (file.stat().st_mtime - 60,) * 2)
    [(state, [why])] = states(tmp_path, select=[area], input=inp).values()
    assert state == "out of date" and why.startswith(str(file))


def test_what_status_leaves_out_of_a_record_follows_from_the_rest(tmp_path):
    """A new entry in the record needs a decision: is it known before the files are opened?"""
    outdata(tmp_path)
    run(RunFile.load(runfile(tmp_path, select=[RSUT])))
    [file] = (tmp_path / "cmorized" / "records").glob("v*/*.json")
    record = json.loads(file.read_text())
    left_out = record.keys() - provenance._planned_part(record).keys()
    assert left_out == {
        # not how it was made
        *("run_file", "output", "tracking_id", "values", "started", "written"),
        *("derived_units", "output_units", "conversion"),  # from the files' and tables' units
        *("time_method", "checks"),  # from the files and the code
    }


def test_the_default_version_is_today_and_says_where_the_others_are(tmp_path):
    outdata(tmp_path)
    rf = RunFile.load(runfile(tmp_path, select=[TAS]))
    run(rf)
    now = status(replace(rf, version="v20270101"))
    assert now.outputs[0].state == "missing"
    assert now.note is not None and "as v20270101 yet, but as v20261220" in now.note


def test_the_command_line(tmp_path, capsys):
    outdata(tmp_path)
    path = str(runfile(tmp_path, select=[TAS, RSUT]))
    assert main(["run", path, "--only", TAS]) == 0
    capsys.readouterr()
    assert main(["status", path]) == 1
    lines = capsys.readouterr().out.splitlines()
    assert [line.split() for line in lines[:2]] == [["done", "missing"], ["atmos", "mon", "1", "1"]]
    assert TAS not in "".join(lines) and f"  {RSUT}" in lines
    assert lines[-1] == f"{path}, v20261220: 1 of 2 done, 1 missing"
    assert lines[-2].startswith("last run: 1 output, ")
    assert main(["status", path, "--only", TAS, "--json"]) == 0
    said = json.loads(capsys.readouterr().out)
    assert said["ok"] and [o["state"] for o in said["outputs"]] == ["done"]
    shutil.rmtree(tmp_path / "cmorized")
    assert main(["status", path, "--only", TAS]) == 1


def test_the_command_line_lists_what_is_asked_for(tmp_path, capsys):
    outdata(tmp_path)
    [written] = run(RunFile.load(runfile(tmp_path, select=[TAS])))
    assert written.path is not None
    path = str(runfile(tmp_path, select=[TAS, RSUT]))

    def listed(*args):
        assert main(["status", path, *args]) == 1  # of the whole run file, whatever is shown
        return capsys.readouterr().out.splitlines()

    [tas, _, shown, _, total] = listed("tas")
    assert tas.startswith(f"done         {TAS}  ") and tas.endswith(" s")
    assert shown == "1 of 2 outputs shown"
    assert total == f"{path}, v20261220: 1 of 2 done, 1 missing"
    assert listed("--state", "missing,failed")[0] == f"missing      {RSUT}"
    assert [line.split()[0] for line in listed("--all")[:2]] == ["done", "missing"]
    assert listed("tas", "--state", "failed")[0] == "0 of 2 outputs shown"
    said = json.loads("\n".join(listed("tas", "--json")))
    assert said["counts"]["missing"] == 1 and not said["ok"]
    [one] = said["outputs"]
    assert one["size"] == written.path.stat().st_size and one["seconds"] >= 0
    assert said["last_run"]["outputs"] == 1 and said["last_run"]["ended"]
    assert main(["status", path, "nosuch"]) == 1
    assert "no selected output has 'nosuch' in its name" in capsys.readouterr().err
    with pytest.raises(SystemExit):
        main(["status", path, "--state", "lost"])


def test_the_time_is_still_known_after_a_run_that_kept_the_file(tmp_path):
    outdata(tmp_path)
    rf = RunFile.load(runfile(tmp_path, select=[TAS]))
    run(rf)
    [before] = status(rf).outputs
    run(rf, missing=True)
    [after] = status(rf).outputs
    assert before.seconds is not None and after.seconds == before.seconds
    for history in (tmp_path / "cmorized" / "records" / "runs").iterdir():
        history.unlink()
    now = status(rf)
    assert now.outputs[0].seconds is None and now.outputs[0].size and now.last_run is None


def test_a_reason_many_outputs_share_is_said_once():
    def failed(i):
        name = f"ocean.v{i}.tavg-u-hxy-sea.day.glb"
        why = (f"at 2026-12-24T10:00:0{i}Z:", f"[model] {name}: no input")
        return OutputStatus(name, "failed", why=why)

    other = OutputStatus("atmos.a.tavg-u-hxy-u.mon.glb", "failed", why=("another",))
    text = str(RunStatus("run.yaml", "v1", (*map(failed, range(7)), other)))
    assert text.count("[model] no input") == 1 and text.count("another") == 1
    assert "    at 2026-12-24T10:00:00Z to 2026-12-24T10:00:06Z:" in text
    assert "  and 3 more" in text and "failed (8)" in text
    assert text.index("atmos  mon") < text.index("ocean  day")


def test_several_run_files_have_a_line_each(tmp_path, capsys):
    paths = []
    for name, select in (("b1", [TAS]), ("b2", [TAS, RSUT])):
        (tmp_path / name).mkdir()
        outdata(tmp_path / name)
        paths.append(str(runfile(tmp_path / name, select=select)))
    run(RunFile.load(Path(paths[0])))

    def said(*args):
        code = main(["status", *args])
        return code, capsys.readouterr().out

    code, text = said(*paths)
    lines = text.splitlines()
    assert code == 1 and lines[0].split() == ["done", "missing"]
    assert [line.split() for line in lines[1:3]] == [[paths[0], "1", "."], [paths[1], ".", "2"]]
    assert f"{paths[1]}: missing (2)" in lines and f"{paths[0]}: " not in text
    assert lines[-1] == "2 run files: 1 of 3 done, 2 missing"
    code, text = said(*paths, "tas", "--state", "done")
    assert f"done         {TAS}" in text and RSUT not in text
    assert text.splitlines()[-1] == "2 run files: 1 of 3 done, 2 missing"
    code, text = said(*paths, "--json")
    now = json.loads(text)
    assert code == 1 and not now["ok"] and now["counts"]["missing"] == 2
    assert [one["ok"] for one in now["run_files"]] == [True, False]
    assert said(paths[0], paths[0])[0] == 0  # the same one twice is one
    assert main(["status", *paths, "nosuch.yaml"]) == 1
    assert "nosuch.yaml" in capsys.readouterr().err
