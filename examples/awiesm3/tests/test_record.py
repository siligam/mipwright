"""``mipwright record``: the run record of a file that may have been copied or renamed."""

import json
import shutil

import netCDF4
import pytest
from test_compare import file_of, two, version
from test_run import TAS, outdata

from mipwright.cli import main
from mipwright.errors import MipwrightError
from mipwright.record import find_record, tracking_id


def record_of(records):
    [path] = records.glob("*.json")
    return path


def without_id(records):
    """As an older mipwright wrote it."""
    path = record_of(records)
    record = json.loads(path.read_text())
    del record["tracking_id"]
    path.write_text(json.dumps(record))


def test_a_renamed_copy_is_found_among_all_versions(tmp_path):
    old, new = two(tmp_path)
    for records in (old, new):
        copy = tmp_path / "elsewhere.nc"
        shutil.copy(file_of(records), copy)
        found = find_record(str(copy), records.parent)
        assert (found.path, found.by_name) == (record_of(records), False)
        assert found.record["branded"] == TAS
        assert find_record(tracking_id(copy), records.parent) == found


def test_the_command_prints_the_record_and_nothing_else(tmp_path, capsys):
    outdata(tmp_path)
    records = version(tmp_path, "v20260101", select=[TAS])
    capsys.readouterr()
    assert main(["record", str(file_of(records)), "--records", str(records.parent)]) == 0
    got = capsys.readouterr()
    assert got.out == record_of(records).read_text()
    assert got.err == f"record: {record_of(records)}\n"


def test_an_older_record_is_found_by_name_and_says_so(tmp_path, capsys):
    outdata(tmp_path)
    records = version(tmp_path, "v20260101", select=[TAS])
    without_id(records)
    file = file_of(records)
    assert find_record(str(file), records.parent).by_name
    capsys.readouterr()
    assert main(["record", str(file), "--records", str(records.parent)]) == 0
    got = capsys.readouterr()
    assert json.loads(got.out)["branded"] == TAS
    assert "only the file name matched" in got.err

    renamed = file.rename(tmp_path / "elsewhere.nc")
    with pytest.raises(MipwrightError, match="1 of 1 records have no ID"):
        find_record(str(renamed), records.parent)


def test_older_records_of_two_versions_need_a_choice(tmp_path):
    old, new = two(tmp_path)
    without_id(old)
    without_id(new)
    with pytest.raises(MipwrightError, match="2 records are for a file named") as err:
        find_record(str(file_of(new)), new.parent)
    assert err.value.problems == (str(record_of(old)), str(record_of(new)))
    assert find_record(str(file_of(new)), new).path == record_of(new)


def test_the_id_counts_more_than_the_name(tmp_path):
    old, new = two(tmp_path)
    without_id(old)
    assert find_record(str(file_of(new)), new.parent).path == record_of(new)


def test_a_file_of_the_same_name_with_another_id_is_not_taken(tmp_path, capsys):
    outdata(tmp_path)
    records = version(tmp_path, "v20260101", select=[TAS])
    file = file_of(records)
    with netCDF4.Dataset(file, "a") as ds:
        ds.tracking_id = "hdl:21.14107/another"
    (records / "damaged.json").write_text("{")
    assert main(["record", str(file), "--records", str(records.parent)]) == 1
    said = capsys.readouterr().err
    assert "has the ID hdl:21.14107/another" in said
    assert f"{record_of_name(records, file)}: for a file of this name, but with another ID" in said
    assert "damaged.json: can't be read" in said


def record_of_name(records, file):
    return records / f"{file.stem}.json"


def test_what_is_no_cmip7_file_or_no_records_folder(tmp_path):
    outdata(tmp_path)
    records = version(tmp_path, "v20260101", select=[TAS])
    plain, text = tmp_path / "plain.nc", tmp_path / "text.nc"
    netCDF4.Dataset(plain, "w").close()
    text.write_text("no netCDF")
    for wanted, message in (
        (plain, "has no tracking_id"),
        (text, "can't be read"),
        (tmp_path / "gone.nc", "is no file"),
    ):
        with pytest.raises(MipwrightError, match=message):
            find_record(str(wanted), records.parent)
    for folder in (records.parent / "runs", records.parents[1], tmp_path / "gone"):
        with pytest.raises(MipwrightError, match="has no records; expected"):
            find_record(str(file_of(records)), folder)
