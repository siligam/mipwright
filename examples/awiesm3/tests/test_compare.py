"""``mipwright compare``: which files of two versions differ, and by how much."""

import json
import os
import shutil

import netCDF4
import numpy as np
import pytest
import yaml
from test_run import RSUT, TA, TAS, outdata, runfile

from mipwright.cli import main
from mipwright.compare import compare
from mipwright.errors import MipwrightError
from mipwright.run import run
from mipwright.runfile import RunFile


def version(tmp_path, name, root="cmorized", **changes):
    """Run into this version; its records folder."""
    output = {"root": root, "version": name}
    outcomes = run(RunFile.load(runfile(tmp_path, output=output, **changes)))
    assert [o.error for o in outcomes] == [None] * len(outcomes)
    return tmp_path / root / "records" / name


def two(tmp_path, **changes):
    """One output, written the same way in two versions."""
    outdata(tmp_path)
    one = version(tmp_path, "v20260101", select=[TAS], **changes)
    return one, version(tmp_path, "v20260102", select=[TAS], **changes)


def file_of(records):
    [file] = records.parents[1].rglob(f"{records.name}/*.nc")
    return file


def only(old, new):
    [output] = compare(old, new).outputs
    return output


def test_the_same_run_twice_is_the_same(tmp_path):
    old, new = two(tmp_path)
    found = compare(old, new)
    assert found.ok
    [output] = found.outputs
    assert (output.branded, output.time, output.state) == (TAS, "185001-185112", "same")
    assert output.lines() == []


def test_another_recipe_and_by_how_much(tmp_path):
    outdata(tmp_path)
    old = version(tmp_path, "v20260101", select=[TAS])
    (tmp_path / "other.yaml").write_text(yaml.safe_dump({TAS: "`2t` * 1.5"}))
    new = version(tmp_path, "v20260102", select=[TAS], recipes="other.yaml")
    with netCDF4.Dataset(file_of(old)) as ds:
        values = ds["tas"][:]
    output = only(old, new)
    assert output.state == "different" and output.structure == () and output.attributes == ()
    [tas] = output.numbers
    assert (tas.name, tas.differ, tas.values, tas.units) == ("tas", values.size, values.size, "K")
    assert tas.largest == pytest.approx(0.5 * float(values.max()), rel=1e-6)
    assert output.values[0] is not None and output.values[1] is not None
    assert output.values[1].mean == pytest.approx(1.5 * output.values[0].mean, rel=1e-6)
    assert output.made == ("recipe: was '`2t`', now '`2t` * 1.5'",)


@pytest.mark.parametrize("known", [True, False])
def test_an_input_that_was_corrected_is_named(tmp_path, known):
    """Unless one of the records is from before they had the state of the inputs (ADR 0048)."""
    outdata(tmp_path)
    old = version(tmp_path, "v20260101", select=[TAS])
    [file] = (tmp_path / "outdata").rglob("*_2t_1851*.nc")
    date = file.stat().st_mtime - 3600
    with netCDF4.Dataset(file, "a") as ds:
        ds["2t"][0] += 1.0
    os.utime(file, (date, date))
    new = version(tmp_path, "v20260102", select=[TAS])
    if not known:
        [record] = old.glob("*.json")
        content = json.loads(record.read_text())
        del content["input_files"]
        record.write_text(json.dumps(content))
    output = only(old, new)
    assert output.state == "different"
    assert [line.split(": was ")[0] for line in output.made] == ([str(file)] if known else [])


def test_one_value_is_found_with_its_place(tmp_path):
    old, new = two(tmp_path)
    with netCDF4.Dataset(file_of(new), "a") as ds:
        ds["tas"][14, 1, 2] += 2.0
        lat, lon = ds["lat"][1], ds["lon"][2]
    [tas] = only(old, new).numbers
    assert (tas.differ, tas.largest) == (1, 2.0)
    assert tas.where == f"time 1851-03-16 12:00, lat {lat:g}, lon {lon:g}"


def test_the_place_in_a_file_of_several_chunks(tmp_path):
    old, new = two(tmp_path)
    for records, change in ((old, 0.0), (new, -3.0)):
        file = file_of(records)
        with netCDF4.Dataset(file) as ds:
            ds.set_auto_mask(False)
            values, dims = ds["tas"][:], ds["tas"].dimensions
            attrs = {k: ds["tas"].getncattr(k) for k in ds["tas"].ncattrs()}
            coords = {n: ds[n][:] for n in dims}
            units = ds["time"].units, ds["time"].calendar
        values[20, 1, 1] += change
        with netCDF4.Dataset(file, "w") as ds:
            for dim in dims:
                ds.createDimension(dim, len(coords[dim]))
                ds.createVariable(dim, "f8", (dim,))[:] = coords[dim]
            ds["time"].units, ds["time"].calendar = units
            fill = attrs.pop("_FillValue")
            var = ds.createVariable("tas", "f4", dims, chunksizes=(7, 1, 2), fill_value=fill)
            var.setncatts(attrs)
            var[:] = values
    [tas] = only(old, new).numbers
    assert (tas.differ, tas.largest) == (1, -3.0)
    assert tas.where.startswith("time 1851-09-16 00:00, ")


def test_values_that_went_missing_and_came_back(tmp_path):
    old, new = two(tmp_path)
    for records, step in ((old, 0), (new, 1)):
        with netCDF4.Dataset(file_of(records), "a") as ds:
            ds["tas"][step, 0, 0] = np.ma.masked
            ds["tas"][5, 0, 0] = np.ma.masked  # in both
    [tas] = only(old, new).numbers
    assert (tas.differ, tas.now_missing, tas.no_longer_missing) == (2, 1, 1)
    assert tas.largest is None and tas.where == ""


def test_attributes_alone(tmp_path):
    old, new = two(tmp_path)
    with netCDF4.Dataset(file_of(new), "a") as ds:
        ds.title = "another"
        ds["tas"].comment = "new"
        ds["lat"].delncattr("units")
    output = only(old, new)
    assert output.state == "attributes" and output.numbers == ()
    names = [line.split(": ")[0] for line in output.attributes]
    assert names == ["title", "lat:units", "tas:comment"]
    assert not compare(old, new).ok


def test_another_variable_type_and_shape(tmp_path):
    old, new = two(tmp_path)
    with netCDF4.Dataset(file_of(new), "a") as ds:
        ds.renameVariable("lat_bnds", "lat_bounds")
        ds.renameDimension("lon", "x")
    output = only(old, new)
    assert output.state == "different"
    assert "lat_bnds: only in the old file" in output.structure
    assert "lat_bounds: only in the new file" in output.structure
    assert any(
        line.startswith("tas: dimensions were (time: 24, lat: ") for line in output.structure
    )


def test_outputs_in_one_version_only(tmp_path):
    outdata(tmp_path)
    old = version(tmp_path, "v20260101", select=[TAS, RSUT])
    one = {"directory": "outdata", "years": [1850, 1850]}
    new = version(tmp_path, "v20260102", select=[TAS], input=one)
    found = compare(old, new)
    assert [(o.branded, o.time, o.state) for o in found.outputs] == [
        (RSUT, "185001-185112", "only in old"),
        (TAS, "185001-185012", "only in new"),
        (TAS, "185001-185112", "only in old"),
    ]
    assert not found.ok


def test_a_copy_is_compared_and_not_the_original(tmp_path):
    outdata(tmp_path)
    old = version(tmp_path, "v20260101", select=[TAS])
    shutil.copytree(tmp_path / "cmorized", tmp_path / "copy")
    new = tmp_path / "copy" / "records" / "v20260101"
    assert only(old, new).state == "same"
    with netCDF4.Dataset(file_of(new), "a") as ds:
        ds["tas"][0, 0, 0] += 1.0
    assert only(old, new).state == "different"
    file_of(new).unlink()
    output = only(old, new)
    assert output.state == "failed" and "its file is gone" in output.problems[0]


def test_what_cant_be_read_stops_no_other_output(tmp_path):
    outdata(tmp_path)
    old = version(tmp_path, "v20260101", select=[TAS, RSUT, TA])
    new = version(tmp_path, "v20260102", select=[TAS, RSUT, TA])
    [rsut] = new.parents[1].rglob(f"{new.name}/rsut_*.nc")
    rsut.write_text("no NetCDF")
    [record] = new.glob("ta_*.json")
    record.write_text("{")
    states = {o.branded: (o.state, " ".join(o.problems)) for o in compare(old, new).outputs}
    assert states[TAS] == ("same", "")
    assert states[RSUT][0] == "failed" and "can't be read" in states[RSUT][1]
    assert states[TA][0] == "failed" and "no record that can be read" in states[TA][1]


def test_folders_that_are_no_version(tmp_path):
    outdata(tmp_path)
    old = version(tmp_path, "v20260101", select=[TAS])
    for wrong in (tmp_path / "cmorized", old.parent / "runs", old.parent / "v20270101"):
        with pytest.raises(MipwrightError, match="no records of a version"):
            compare(old, wrong)
    with pytest.raises(MipwrightError, match="given twice"):
        compare(old, old.parent / "runs" / ".." / old.name)


def test_the_command_line(tmp_path, capsys):
    outdata(tmp_path)
    old, new = (version(tmp_path, v, select=[TAS, RSUT]) for v in ("v20260101", "v20260102"))
    assert main(["compare", str(old), str(new)]) == 0
    said = capsys.readouterr()
    assert said.out.splitlines()[:3] == [f"old: {old}", f"new: {new}", "2 of 2 the same"]
    assert said.err.split() == ["...", RSUT, "...", TAS]
    [file] = new.parents[1].rglob(f"{new.name}/tas_*.nc")
    with netCDF4.Dataset(file, "a") as ds:
        ds["tas"][0, 0, 0] = np.inf
    assert main(["compare", str(old), str(new), "--only", RSUT]) == 0
    capsys.readouterr()
    assert main(["compare", str(old), str(new), "--only", TAS, "--json"]) == 1
    said = json.loads(capsys.readouterr().out)
    assert not said["ok"] and said["outputs"][0]["numbers"][0]["largest"] == "inf"
    assert main(["compare", str(old), str(new), "--only", "nothing"]) == 1
    assert "in neither version: nothing" in capsys.readouterr().err
