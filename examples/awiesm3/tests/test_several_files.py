"""A long run as several files (ADR 0040), with a limit so low that a few years are long."""

import json
import os
from dataclasses import replace
from datetime import datetime
from pathlib import Path

import pytest
import xarray as xr
from killed_worker import FAILS, LIMIT, plan_small_files, write_small_file
from test_run import TA, TAS, TASMAX, outdata, runfile

from mipwright import provenance
from mipwright import run as run_module
from mipwright import status as status_module
from mipwright import write as write_module
from mipwright.cli import main
from mipwright.diagnose import diagnose
from mipwright.errors import MipwrightError
from mipwright.run import report, run
from mipwright.runfile import RunFile
from mipwright.status import status

YEARS = (1849, 1850, 1851, 1852)


@pytest.fixture
def two_years(monkeypatch):
    """The size of two years of monthly ``tas`` is what one file may have."""

    def limit(tmp_path):
        outdata(tmp_path, years=YEARS)
        with xr.open_dataset(next((tmp_path / "outdata").rglob("*_2t_1850*.nc"))) as ds:
            cells = ds["2t"].size // 12
        monkeypatch.setattr(write_module, "MAX_FILE_BYTES", 24 * cells * 4)

    return limit


def load(tmp_path, select=(TAS,), years=(1849, 1852)):
    inp = {"directory": "outdata", "years": list(years)}
    return RunFile.load(runfile(tmp_path, select=list(select), input=inp))


def times(outcome):
    return [f.path.stem.rpartition("_")[2] for f in outcome.files]


def test_the_files_together_are_the_one_file(tmp_path, two_years, monkeypatch):
    two_years(tmp_path)
    [several] = run(load(tmp_path))
    assert several.error is None
    assert times(several) == ["184901-184912", "185001-185112", "185201-185212"]
    monkeypatch.undo()
    whole = load(tmp_path)
    [one] = run(replace(whole, version="v20261221"))
    assert one.path is not None
    with xr.open_dataset(one.path) as ds:
        joined = xr.concat(
            [xr.load_dataset(f.path) for f in several.files], "time", data_vars="minimal"
        )
        xr.testing.assert_equal(joined, ds)
    records = tmp_path / "cmorized" / "records" / "v20261220"
    said = [json.loads((records / f"{f.path.stem}.json").read_text()) for f in several.files]
    names = [f.path.name for f in several.files]
    assert all(record["output_files"] == names for record in said)
    assert [record["output"] for record in said] == [str(f.path) for f in several.files]
    ids = [record["tracking_id"] for record in said]
    assert ids == [xr.open_dataset(f.path).attrs["tracking_id"] for f in several.files]
    assert len(set(ids)) == len(ids)
    assert len({record["started"] for record in said}) == 1  # the inputs were opened then
    assert [r["values"] for r in said] == [f.summary and f.summary.as_dict() for f in several.files]


def test_the_files_have_the_same_chunks(tmp_path, two_years, monkeypatch):
    """Two years in one file and one in the others, which alone would have a chunk of 1 step."""
    two_years(tmp_path)
    monkeypatch.setattr(write_module, "MIN_CHUNK_BYTES", 1)
    monkeypatch.setattr(write_module, "MAX_CHUNKS", 12)
    [outcome] = run(load(tmp_path))
    assert outcome.error is None
    sizes = []
    for file in outcome.files:
        with xr.open_dataset(file.path) as ds:
            sizes.append((ds.sizes["time"], ds["tas"].encoding["chunksizes"][0]))
    assert sizes == [(12, 2), (24, 2), (12, 2)]


def test_a_single_year_is_not_split(tmp_path, monkeypatch):
    outdata(tmp_path)
    monkeypatch.setattr(write_module, "MAX_FILE_BYTES", 1)
    [daily] = run(load(tmp_path, [TASMAX], (1850, 1851)))
    assert times(daily) == ["18500101-18501231", "18510101-18511231"]


def failing_after(monkeypatch, n):
    """The disk is full after ``n`` files."""
    real, written = run_module.write, []

    def write(*args, **kwargs):
        if len(written) == n:
            raise OSError(28, "No space left on device")
        written.append(real(*args, **kwargs))
        return written[-1]

    monkeypatch.setattr(run_module, "write", write)


def test_missing_goes_on_after_the_last_file(tmp_path, two_years, monkeypatch):
    two_years(tmp_path)
    with monkeypatch.context() as patch:
        failing_after(patch, 1)
        [failed] = run(load(tmp_path))
    assert failed.error is not None and times(failed) == ["184901-184912"]
    assert report([failed]).endswith("1 of its files is there; run --missing writes the rest")
    [now] = status(load(tmp_path)).outputs
    assert now.state == "failed" and now.files == (failed.files[0].path,)
    assert now.why[0].startswith("1 of 3 files are there, not tas_")
    assert now.why[0].endswith("_185001-185112.nc and 1 more")
    assert "No space left" in " ".join(now.why)

    [rest] = run(load(tmp_path), missing=True)
    assert rest.error is None and [f.kept for f in rest.files] == [True, False, False]
    assert not rest.kept and " -> 3 files (1 kept), " in report([rest])
    [now] = status(load(tmp_path)).outputs
    assert (now.state, now.why) == ("done", ())
    [again] = run(load(tmp_path), missing=True)
    assert again.kept


@pytest.fixture
def small_files(tmp_path, two_years, monkeypatch):
    """The limit of ``two_years``, in the worker processes too."""
    two_years(tmp_path)
    monkeypatch.setenv(LIMIT, str(write_module.MAX_FILE_BYTES))
    monkeypatch.setattr(run_module, "_plan_alone", plan_small_files)
    monkeypatch.setattr(run_module, "_file_alone", write_small_file)


def test_files_side_by_side_are_the_ones_written_one_by_one(tmp_path, small_files):
    one = run(load(tmp_path, (TAS, TASMAX)))
    said = []
    two = run(
        replace(load(tmp_path, (TAS, TASMAX)), version="v20261221"), finished=said.append, jobs=3
    )
    assert [o.error for o in (*one, *two)] == [None] * 4
    assert [times(o) for o in two] == [times(o) for o in one] and len(two[0].files) == 3
    assert sorted(o.done for o in said) == [1, 2]
    for a, b in zip(one, two, strict=True):
        assert (a.units, a.warnings) == (b.units, b.warnings)
        for old, new in zip(a.files, b.files, strict=True):
            assert old.summary == new.summary
            with xr.open_dataset(old.path) as x, xr.open_dataset(new.path) as y:
                xr.testing.assert_equal(x, y)
            [was, now] = (
                json.loads((tmp_path / f"cmorized/records/{v}/{f.path.stem}.json").read_text())
                for v, f in (("v20261220", old), ("v20261221", new))
            )
            assert was["output_files"] == now["output_files"]
            assert provenance.changed_since(was, now) == []
    [again, _] = run(load(tmp_path, (TAS, TASMAX)), missing=True, jobs=2)
    assert again.kept
    assert {o.state for o in status(load(tmp_path, (TAS, TASMAX))).outputs} == {"done"}


def test_a_file_that_fails_leaves_those_written_beside_it(tmp_path, small_files, monkeypatch):
    with monkeypatch.context() as patch:
        patch.setenv(FAILS, "185001-185112")
        [failed, other] = run(load(tmp_path, (TAS, TA)), jobs=3)
    assert "can't write it" in str(failed.error) and other.error is None
    assert set(times(failed)) <= {"184901-184912", "185201-185212"}
    there = set(times(failed))
    [rest] = run(load(tmp_path), missing=True, jobs=2)
    assert rest.error is None
    assert {t for t, f in zip(times(rest), rest.files, strict=True) if f.kept} == there
    assert times(rest) == ["184901-184912", "185001-185112", "185201-185212"]


def test_every_file_that_failed_is_named(tmp_path):
    first, second = Path("a_1850.nc"), Path("a_1851.nc")
    plan = run_module.Planned({first: 1, second: 1, Path("a_1852.nc"): 1}, {}, {}, (), "K")
    errors = {
        second: MipwrightError("edge", "disk full"),
        first: MipwrightError("edge", "no", ("because",)),
    }
    outcome = run_module._together("a", plan, {}, errors)
    assert outcome.error is not None and outcome.files == ()
    assert outcome.error.message == "2 files failed"
    assert outcome.error.problems == ("a_1850.nc: no", "a_1850.nc: because", "a_1851.nc: disk full")


def test_nothing_is_written_when_one_of_the_names_is_taken(tmp_path, two_years):
    two_years(tmp_path)
    [last] = run(load(tmp_path, years=(1852, 1852)))
    [refused] = run(load(tmp_path))
    assert refused.error is not None and "refusing to overwrite" in str(refused.error)
    assert refused.files == ()
    assert [*(tmp_path / "cmorized").rglob("*.nc")] == [last.path]
    [now] = status(load(tmp_path)).outputs
    assert now.state == "out of date" and "over another time than this run" in now.why[0]


def test_an_input_changed_between_two_files_is_noticed(tmp_path, two_years, monkeypatch):
    """All inputs are opened before the first file, so every file counts from then."""
    two_years(tmp_path)
    [first, *_] = run(load(tmp_path))[0].files
    record = tmp_path / "cmorized" / "records" / "v20261220" / f"{first.path.stem}.json"
    [file] = (tmp_path / "outdata").rglob("*_2t_1852*.nc")
    assert str(file) in json.loads(record.read_text())["input_files"]
    os.utime(file, (file.stat().st_mtime - 60,) * 2)
    [again] = run(load(tmp_path), missing=True)
    assert again.error is not None and f"{file}: was " in str(again.error)
    [now] = status(load(tmp_path)).outputs
    assert now.state == "out of date"
    assert sum(line.endswith(".nc:") for line in now.why) == 3  # each file says it


def new_years_arrive(tmp_path, *years):
    """The model wrote the files of ``years`` after the shorter run."""
    later = datetime.now().timestamp() + 60
    for year in years:
        for file in (tmp_path / "outdata").rglob(f"*{year}*.nc"):
            os.utime(file, (later, later))


@pytest.mark.parametrize("output", [TAS, "atmos.tas.tmaxavg-h2m-hxy-u.mon.glb"])
@pytest.mark.parametrize(
    ("before", "kept"),
    [
        ((1849, 1851), [True, True, False]),  # was several files
        ((1850, 1851), [False, True, False]),  # was one file, and the run now starts earlier too
    ],
)
def test_a_longer_run_keeps_the_files_of_the_shorter_one(tmp_path, two_years, before, kept, output):
    two_years(tmp_path)
    [short] = run(load(tmp_path, [output], before))
    assert short.error is None
    written = {f.path: f.path.stat().st_mtime_ns for f in short.files}
    new_years_arrive(tmp_path, *({*YEARS} - {*range(before[0], before[1] + 1)}))
    [long] = run(load(tmp_path, [output]), missing=True)
    assert long.error is None
    assert times(long) == ["184901-184912", "185001-185112", "185201-185212"]
    assert [f.kept for f in long.files] == kept
    assert {f: f.stat().st_mtime_ns for f in written} == written
    # the values are those of a run that wrote them all
    [whole] = run(replace(load(tmp_path, [output]), version="v20261221"))
    for one, other in zip(long.files, whole.files, strict=True):
        xr.testing.assert_equal(xr.load_dataset(one.path), xr.load_dataset(other.path))


def test_status_of_a_run_that_was_made_longer(tmp_path, two_years):
    two_years(tmp_path)
    run(load(tmp_path, years=(1849, 1851)))
    [now] = status(load(tmp_path)).outputs  # which files stay is known only after reading
    assert now.state == "out of date" and "over another time than this run" in now.why[0]
    new_years_arrive(tmp_path, 1852)
    [long] = run(load(tmp_path), missing=True)
    record = tmp_path / "cmorized" / "records" / "v20261220" / f"{long.files[2].path.stem}.json"
    said = json.loads(record.read_text())
    said["started"] = "2100-01-01T00:00:00Z"  # after the new year's files, dated a minute ahead
    record.write_text(json.dumps(said))
    [now] = status(load(tmp_path)).outputs
    assert (now.state, len(now.files), now.why) == ("done", 3, ())


def test_status_of_files_written_by_separate_runs(tmp_path, two_years):
    """Each run lists only its own file, and ``run --missing`` over all the years keeps them."""
    two_years(tmp_path)
    for years in ((1849, 1849), (1850, 1851), (1852, 1852)):
        [part] = run(load(tmp_path, years=years))
        assert part.error is None
    [now] = status(load(tmp_path)).outputs
    assert (now.state, len(now.files), now.why) == ("done", 3, ())
    [whole] = run(load(tmp_path), missing=True)
    assert whole.kept and tuple(f.path for f in whole.files) == now.files


def test_status_of_separate_runs_with_years_or_months_left_out(tmp_path, two_years):
    two_years(tmp_path)
    for years in ((1849, 1849), (1852, 1852)):
        run(load(tmp_path, years=years))
    [now] = status(load(tmp_path)).outputs
    assert now.state == "out of date" and "over another time than this run" in now.why[0]
    half = {"directory": "outdata", "years": [1850, 1850], "months": [1, 6]}
    run(RunFile.load(runfile(tmp_path, select=[TAS], input=half)))
    run(load(tmp_path, years=(1851, 1851)))
    [now] = status(load(tmp_path)).outputs
    assert now.state == "out of date" and len(now.files) == 4


def test_status_of_separate_runs_when_a_file_is_damaged(tmp_path, two_years):
    two_years(tmp_path)
    for years in ((1849, 1849), (1850, 1851), (1852, 1852)):
        [part] = run(load(tmp_path, years=years))
    part.files[0].path.write_text("no NetCDF")
    [now] = status(load(tmp_path)).outputs
    assert now.state == "out of date"
    assert any("the file can't be read" in line for line in now.why)


def test_status_of_separate_runs_that_one_run_would_cut_elsewhere(tmp_path, two_years):
    """1850 and 1851 fit into one file, so the two that are there are in the way."""
    two_years(tmp_path)
    for year in (1850, 1851):
        run(load(tmp_path, years=(year, year)))
    [now] = status(load(tmp_path, years=(1850, 1851))).outputs
    assert now.state == "out of date"
    [refused] = run(load(tmp_path, years=(1850, 1851)), missing=True)
    assert refused.error is not None and "covers time that other files" in str(refused.error)


def test_a_longer_run_refuses_a_file_that_would_be_different(tmp_path, two_years):
    two_years(tmp_path)
    run(load(tmp_path, years=(1849, 1851)))
    [file] = (tmp_path / "outdata").rglob("*_2t_1850*.nc")
    os.utime(file, (file.stat().st_mtime - 60,) * 2)
    [long] = run(load(tmp_path), missing=True)
    assert long.error is not None
    [problem] = long.error.problems
    assert problem.startswith(f"{file}: was ")


def test_a_file_made_without_an_input_of_its_own_years_is_refused(tmp_path, two_years):
    """A file the reader now finds for these years may hold a step that was missing before."""
    two_years(tmp_path)
    [_, second] = run(load(tmp_path, years=(1849, 1851)))[0].files
    record = tmp_path / "cmorized" / "records" / "v20261220" / f"{second.path.stem}.json"
    said = json.loads(record.read_text())
    [files] = [said["inputs"][name]["files"] for name in said["inputs"]]
    files.pop()
    record.write_text(json.dumps(said))
    [long] = run(load(tmp_path), missing=True)
    assert long.error is not None and "another list, 0 no longer there and 2 new" in str(long.error)


def test_a_last_file_that_would_now_be_longer_is_in_the_way(tmp_path, two_years):
    two_years(tmp_path)
    [short] = run(load(tmp_path, years=(1851, 1852)))
    [long] = run(load(tmp_path), missing=True)
    assert long.error is not None and "covers time that other files" in str(long.error)
    assert long.error.problems == (short.files[0].path.name,)


def test_a_file_that_was_removed(tmp_path, two_years):
    two_years(tmp_path)
    [outcome] = run(load(tmp_path))
    outcome.files[0].path.unlink()
    [now] = status(load(tmp_path)).outputs
    assert now.state == "missing" and now.why[0].startswith("2 of 3 files are there, not tas_")
    [again] = run(load(tmp_path), missing=True)
    assert [f.kept for f in again.files] == [False, True, True]


def test_status_looks_for_the_inputs_once(tmp_path, two_years, monkeypatch):
    two_years(tmp_path)
    run(load(tmp_path))
    looked, real = [], status_module.find_files
    monkeypatch.setattr(status_module, "find_files", lambda *args: looked.append(1) or real(*args))
    assert status(load(tmp_path)).ok and len(looked) == 1


def test_diagnose_names_the_files(tmp_path, two_years):
    two_years(tmp_path)
    output = diagnose(load(tmp_path))[TAS]
    finish = output["finish"]
    [note] = [n for n in finish.notes if n.startswith("would write")]
    assert note.startswith("would write 3 files, ") and note.endswith("_185201-185212.nc")
    [outcome] = run(load(tmp_path))
    assert output.would_write == tuple(f.path for f in outcome.files)
    notes = diagnose(load(tmp_path))[TAS]["finish"].notes
    assert sum("exists: run refuses to overwrite it" in n for n in notes) == 3


def test_the_values_of_each_file_are_shown(tmp_path, two_years, capsys):
    two_years(tmp_path)
    path = load(tmp_path, [TAS, TA]).path
    assert main(["run", str(path)]) == 0
    out = capsys.readouterr().out
    assert f"ok   {TAS} -> 3 files, " in out
    assert f"\n{TAS} 184901-184912 " in out
    assert out.count(f"\n{TA} ") == 4  # more levels: a file for each year
