"""Choosing the tables and the vocabulary (ADR 0024). A process has one of each, so what needs
others runs in a process of its own; the others are changed copies of the tested ones."""

import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path

import pytest
import requests

from mipwright import versions
from mipwright.cli import main
from mipwright.errors import MipwrightError
from mipwright.mips.cmip7 import tables, tables_install, vocab
from mipwright.provenance import cmip_versions, untested
from mipwright.runfile import RunFile, _use_cmip

OTHER = "99.0.0"  # knows an institution AWX in place of AWI
OTHER_UNIVERSE = "98.0.0"
OTHER_TABLES = "DR-99.0-v1.0.0"  # calls tas "Other Temperature"
TAS = "tas_tavg-h2m-hxy-u"
BOTH = {"tables": OTHER_TABLES, "vocabulary": OTHER}


def changed_tables() -> dict[str, bytes]:
    """The packaged tables with another long name for tas, as if released as OTHER_TABLES."""
    content = {n: tables.PACKAGED.joinpath(n).read_bytes() for n in tables.table_files()}
    atmos = json.loads(content["CMIP7_atmos.json"])
    atmos["variable_entry"][TAS]["long_name"] = "Other Temperature"
    return content | {"CMIP7_atmos.json": json.dumps(atmos).encode()}


def data_request(version: str = "v99.0") -> bytes:
    """A data request export with one description."""
    record = {"CMIP7 Compound Name": "atmos.tas.x", "Description": " Other\\_text "}
    return json.dumps(
        {
            f"Data Request {version}": {
                "Variables": {
                    "records": {
                        "r1": record,
                        "r2": {**record, "CMIP7 Compound Name": "b", "Description": None},
                    }
                }
            }
        }
    ).encode()


@pytest.fixture
def upstream(monkeypatch) -> dict[str, bytes]:
    """What GitHub answers, by the last part of the address; tests may change it."""
    answers = changed_tables() | {"dreq_release_export.json": data_request()}
    monkeypatch.setattr(tables_install, "_fetch", lambda url, what: answers[url.split("/")[-1]])
    return answers


ANSWERS = """
import json, os, sys
from mipwright.provenance import cmip_versions, untested
from mipwright.mips.cmip7 import tables, vocab
from mipwright.runfile import _use_cmip
assert _use_cmip(json.loads(sys.argv[1])) == []
print("ready", flush=True)
sys.stdin.readline()   # until the other process has chosen too
print(json.dumps({
    "lookup": [n for n in ("AWI", "AWX") if n in vocab.terms("institution")],
    "validation": [
        n for n in ("AWI", "AWX")
        if not any("institution_id" in p for p in vocab.attribute_problems({"institution_id": n}))
    ],
    "versions": cmip_versions(),
    "note": untested(),
    "long_name": tables.variable_entry("atmos", "tas_tavg-h2m-hxy-u")["long_name"],
    "description": tables.description("atmos.tas.x"),
    "folder": os.environ["ESGVOC_DB_DIR"],
    "databases": str(vocab.databases()),
}))
"""


@pytest.fixture(scope="module")
def store(tmp_path_factory) -> Path:
    """An esgvoc folder with the tested vocabulary, another one, and a third as active."""
    root = tmp_path_factory.mktemp("dbs")
    for project, tested, other in (
        ("cmip7", vocab.DB_VERSION, OTHER),
        ("universe", vocab.UNIVERSE_VERSION, OTHER_UNIVERSE),
    ):
        (root / project).mkdir()
        source = vocab.databases() / project / f"{tested}.db"
        (root / project / f"{tested}.db").symlink_to(source.resolve())
        copy = root / project / f"{other}.db"
        shutil.copyfile(source, copy)
        with closing(sqlite3.connect(copy)) as db, db:
            db.execute("UPDATE _esgvoc_metadata SET value = ? WHERE key = 'cv_version'", [other])
            db.execute(
                "UPDATE _esgvoc_metadata SET value = ? WHERE key = 'universe_version'",
                [OTHER_UNIVERSE],
            )
            if project == "cmip7":
                old, new = '"drs_name": "AWI"', '"drs_name": "AWX"'
                db.execute("UPDATE pterms SET specs = replace(specs, ?, ?)", [old, new])
        (root / f"{project}.active.json").write_text('{"active": "1.2.3", "source": "registry"}')
    content = changed_tables() | {
        tables.DESCRIPTIONS: tables_install.descriptions(data_request(), "v99.0")
    }
    tables_install._place(root / "cmip7-tables" / OTHER_TABLES, content)
    (root / "cmip7-tables" / tables.TAG).symlink_to(tables.store() / tables.TAG)
    return root


def start(store: Path, cmip: dict[str, str]) -> subprocess.Popen[str]:
    return subprocess.Popen(
        [sys.executable, "-c", ANSWERS, json.dumps(cmip)],
        env={**os.environ, "ESGVOC_DB_DIR": str(store)},
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    )


def test_two_pairs_at_the_same_time(store):
    before = {p: p.read_text() for p in store.glob("*.active.json")}
    with start(store, {}) as tested, start(store, BOTH) as other:
        for process in (tested, other):
            assert process.stdout is not None and process.stdout.readline() == "ready\n"
        a, b = (json.loads(p.communicate("go\n")[0]) for p in (tested, other))
    assert (a["lookup"], a["validation"]) == (["AWI"], ["AWI"])
    assert (b["lookup"], b["validation"]) == (["AWX"], ["AWX"])
    assert (a["versions"]["tested"], a["note"]) == (True, None)
    assert b["versions"] == {
        "era": "cmip7",
        "tables": OTHER_TABLES,
        "vocabulary": OTHER,
        "universe": OTHER_UNIVERSE,
        "tested": False,
    }
    assert f"vocabulary {OTHER} (universe {OTHER_UNIVERSE}) is not the one" in b["note"]
    assert f"tables {OTHER_TABLES} are not the ones" in b["note"]
    assert (a["long_name"], a["description"]) == ("Near-Surface Air Temperature", None)
    assert (b["long_name"], b["description"]) == ("Other Temperature", "Other_text")
    assert a["databases"] == b["databases"] == str(store)
    assert not Path(a["folder"]).exists() and not Path(b["folder"]).exists()
    assert {p: p.read_text() for p in store.glob("*.active.json")} == before
    assert (store / "cmip7" / f"{OTHER}.db").is_file()  # only the links to it are gone


@pytest.fixture
def fresh(monkeypatch, store):
    """This process as if it had chosen nothing yet, looking at ``store``."""
    monkeypatch.setattr(vocab._InUse, "versions", None)
    monkeypatch.setattr(tables._InUse, "tag", None)
    monkeypatch.setattr(tables._InUse, "folder", tables.PACKAGED)
    monkeypatch.setattr(tables._InUse, "descriptions", tables.PACKAGED)
    monkeypatch.setenv("ESGVOC_DB_DIR", str(store))


def test_a_missing_version_is_refused_with_its_command(fresh):
    with pytest.raises(MipwrightError, match=r"run: mipwright versions install 2\.5\.99$"):
        vocab.use("2.5.99")
    assert vocab._InUse.versions is None


def test_a_vocabulary_without_its_universe_is_refused(fresh, monkeypatch, tmp_path):
    source = vocab.databases() / "cmip7" / f"{vocab.DB_VERSION}.db"
    (tmp_path / "cmip7").mkdir()
    (tmp_path / "cmip7" / source.name).symlink_to(source.resolve())
    monkeypatch.setenv("ESGVOC_DB_DIR", str(tmp_path))
    with pytest.raises(MipwrightError, match=r"without its universe \(3\.4\.12\)"):
        vocab.use()
    assert "without its universe; run: mipwright versions install" in versions.listing()


def test_a_run_file_naming_a_missing_version_stops_there(fresh, tmp_path):
    (tmp_path / "recipes.yaml").write_text("{}")
    path = tmp_path / "run.yaml"
    path.write_text("cmip: {vocabulary: 2.5.99}\nidentity: {}\n")
    with pytest.raises(MipwrightError) as err:
        RunFile.load(path)
    assert [p for p in err.value.problems if "cmip" in p] == [
        "cmip.vocabulary: cmip7 vocabulary 2.5.99 is not installed; "
        "run: mipwright versions install 2.5.99"
    ]
    assert not any("identity" in p for p in err.value.problems)  # can't be checked without it


@pytest.mark.parametrize(
    ("cmip", "problem"),
    [
        ({"vocabulary": "latest"}, "cmip.vocabulary: 'latest' is not a fixed version"),
        ({"vocabulary": 2.5}, "cmip.vocabulary: 2.5 is not a fixed version"),
        ({"vocabulary": "../2.5.11"}, "cmip.vocabulary: '../2.5.11' is not a fixed version"),
        ({"tables": "DR-1.3"}, "cmip.tables: 'DR-1.3' is not a fixed version like DR-1.2.2.6"),
        ({"tables": "latest"}, "cmip.tables: 'latest' is not a fixed version"),
        ({"tables": "DR-1.3-v1.0.0"}, f"cmip.tables: already using tables {tables.TAG}"),
        ({"universe": "3.4.12"}, "cmip.universe: unknown key"),
        ("2.5.11", "cmip: '2.5.11', expected a mapping"),
    ],
)
def test_what_cmip_may_not_say(cmip, problem):
    assert _use_cmip(None) == []
    (found,) = _use_cmip(cmip)
    assert found.startswith(problem)


@pytest.mark.parametrize("cmip", [None, {}, {"tables": tables.TAG, "vocabulary": vocab.DB_VERSION}])
def test_the_tested_versions_can_be_named_or_left_out(cmip):
    assert _use_cmip(cmip) == []
    assert (cmip_versions()["tested"], untested()) == (True, None)


# the versions commands


def test_listing(fresh, capsys):
    assert main(["versions"]) == 0
    assert capsys.readouterr().out.splitlines() == [
        f"tables      {tables.TAG} (in the package), tested: the default",
        f"tables      {OTHER_TABLES}",
        "vocabulary  2.5.11 (universe 3.4.12), tested: the default",
        f"vocabulary  {OTHER} (universe {OTHER_UNIVERSE})",
    ]


def test_installing_what_is_there_needs_no_network(fresh, monkeypatch, capsys):
    monkeypatch.setattr(vocab, "_registry", lambda what: pytest.fail(what))
    monkeypatch.setattr(tables_install, "_fetch", lambda url, what: pytest.fail(what))
    for args, said in (
        ([], f"tables {tables.TAG} are in the package, their descriptions are installed\n"),
        ([], "vocabulary 2.5.11 (universe 3.4.12) is installed"),
        ([tables.TAG], f"tables {tables.TAG} are in the package"),
        ([OTHER_TABLES], f"tables {OTHER_TABLES} are installed"),
    ):
        assert main(["versions", "install", *args]) == 0
        assert said in capsys.readouterr().out


def test_install_refuses_a_moving_version(capsys):
    assert main(["versions", "install", "latest"]) == 1
    assert "'latest' is neither a vocabulary" in capsys.readouterr().err


def test_offline_the_registry_is_one_clear_error(monkeypatch):
    monkeypatch.setenv("ESGVOC_OFFLINE", "true")
    with pytest.raises(MipwrightError, match="can't look up the newest cmip7 vocabulary: "):
        vocab.newest()


def test_update_writes_the_newest_into_the_run_file(fresh, monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(vocab, "newest", lambda: OTHER)
    monkeypatch.setattr(tables_install, "newest", lambda: OTHER_TABLES)
    path = tmp_path / "run.yaml"
    path.write_bytes(b"model: m  # ours\r\ncmip:\r\n  vocabulary: 2.5.11  # pinned\r\n")
    assert main(["versions", "update", str(path)]) == 0
    said = capsys.readouterr().out
    assert f"now names them (before: tables none, so {tables.TAG}, vocabulary 2.5.11)" in said
    want = (
        f"model: m  # ours\r\ncmip:\r\n  tables: {OTHER_TABLES}\r\n"
        f"  vocabulary: {OTHER}  # pinned\r\n"
    ).encode()
    assert path.read_bytes() == want
    assert main(["versions", "update", str(path)]) == 0
    assert "already names them" in capsys.readouterr().out
    assert path.read_bytes() == want


@pytest.mark.parametrize("module", [vocab, tables_install])
def test_a_failed_install_leaves_the_run_file(fresh, monkeypatch, tmp_path, module):
    def fail(*_):
        raise MipwrightError("spec", "no network")

    monkeypatch.setattr(vocab, "newest", lambda: OTHER)
    monkeypatch.setattr(tables_install, "newest", lambda: OTHER_TABLES)
    monkeypatch.setattr(module, "install", fail)
    path = tmp_path / "run.yaml"
    path.write_text("model: m\n")
    with pytest.raises(MipwrightError, match="no network"):
        versions.update(path)
    assert path.read_text() == "model: m\n"


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ("a: 1", "a: 1\ncmip:\n  vocabulary: 2.6.0\n"),
        ("a: 1\n# end\n", "a: 1\n# end\ncmip:\n  vocabulary: 2.6.0\n"),
        ("cmip:\na: 1\n", "cmip:\n  vocabulary: 2.6.0\na: 1\n"),
        ("cmip: {}\na: 1\n", "cmip: {vocabulary: 2.6.0}\na: 1\n"),
        ("cmip:\n  vocabulary:\na: 1\n", "cmip:\n  vocabulary: 2.6.0\na: 1\n"),
        ("cmip:\n  vocabulary: '2.5.11' # x\n", "cmip:\n  vocabulary: 2.6.0 # x\n"),
        ("cmip:\n    tables: T\n", "cmip:\n    vocabulary: 2.6.0\n    tables: T\n"),
        ("cmip: {tables: T}\n", "cmip: {vocabulary: 2.6.0, tables: T}\n"),
        ("{a: 1, cmip: {vocabulary: 2.5.11}}", "{a: 1, cmip: {vocabulary: 2.6.0}}"),
    ],
)
def test_the_rest_of_the_run_file_stays(before, after):
    assert versions.with_versions(before, {"vocabulary": "2.6.0"}) == after


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ("a: 1\n", "a: 1\ncmip:\n  tables: T\n  vocabulary: V\n"),
        ("cmip: {}\n", "cmip: {tables: T, vocabulary: V}\n"),
        ("cmip:\n  vocabulary: 2\n  tables: 1 # x\n", "cmip:\n  vocabulary: V\n  tables: T # x\n"),
    ],
)
def test_both_versions_are_written(before, after):
    assert versions.with_versions(before, {"tables": "T", "vocabulary": "V"}) == after


def test_a_layout_it_cant_edit_is_refused():
    with pytest.raises(MipwrightError, match=r"write it yourself: cmip: \{vocabulary: 2\.6\.0\}"):
        versions.with_versions("{a: 1}", {"vocabulary": "2.6.0"})


# installing tables


@pytest.fixture
def empty(fresh, monkeypatch, tmp_path) -> Path:
    """A store with nothing in it; the folder ``OTHER_TABLES`` would go to."""
    monkeypatch.setenv("ESGVOC_DB_DIR", str(tmp_path))
    return tmp_path / "cmip7-tables" / OTHER_TABLES


def test_missing_tables_are_refused_with_their_command(empty):
    with pytest.raises(MipwrightError, match=rf"run: mipwright versions install {OTHER_TABLES}$"):
        tables.use(OTHER_TABLES)
    assert tables._InUse.tag is None


def test_without_the_descriptions_nothing_runs(empty):
    """The data request states no licence, so the package has the tables but not these."""
    assert not tables.PACKAGED.joinpath(tables.DESCRIPTIONS).is_file()
    with pytest.raises(MipwrightError, match=r"is missing\); run: mipwright versions install$"):
        tables.use()
    assert tables._InUse.tag is None
    assert "without its descriptions; run: mipwright versions install\n" in versions.listing()


def test_installing_the_descriptions_for_the_packaged_tables(empty, upstream, monkeypatch):
    export = data_request("v1.2.2.6")
    upstream.clear()  # the tables themselves are not downloaded
    upstream["dreq_release_export.json"] = export
    with pytest.raises(MipwrightError, match=r"not the ones .* tested with \(sha256 \w{64}, exp"):
        versions.install(tables.TAG)
    assert not empty.parent.exists()
    made = hashlib.sha256(tables_install.descriptions(export, "v1.2.2.6")).hexdigest()
    monkeypatch.setattr(tables, "DESCRIPTIONS_SHA256", made)
    versions.install(tables.TAG)
    tables.use()
    assert tables._read(tables.DESCRIPTIONS)["descriptions"] == {"atmos.tas.x": "Other_text"}
    with open(empty.parent / tables.TAG / tables.DESCRIPTIONS, "a") as file:
        file.write("\n")
    with pytest.raises(MipwrightError, match="is not as it was installed"):
        tables.find(tables.TAG)


def test_when_one_version_is_missing_neither_is_chosen(fresh):
    (problem,) = _use_cmip({"tables": OTHER_TABLES, "vocabulary": "2.5.99"})
    assert "vocabulary 2.5.99 is not installed" in problem
    assert (tables._InUse.tag, vocab._InUse.versions) == (None, None)


def test_installing_tables(empty, upstream):
    assert versions.install(OTHER_TABLES) == f"tables {OTHER_TABLES} are installed"
    names = {*tables.table_files(), tables.DESCRIPTIONS, tables.CHECKSUMS}
    assert {p.name for p in empty.iterdir()} == names
    assert (empty / "CMIP7_atmos.json").read_bytes() == upstream["CMIP7_atmos.json"]
    made = json.loads((empty / tables.DESCRIPTIONS).read_text())
    assert made["descriptions"] == {"atmos.tas.x": "Other_text"}  # cleaned, empty ones left out
    assert made["Header"]["version"] == "Data Request v99.0"
    assert [p.name for p in empty.parent.iterdir()] == [OTHER_TABLES]  # nothing left behind


def test_changed_tables_are_refused_and_installing_repairs_them(empty, upstream):
    versions.install(OTHER_TABLES)
    with open(empty / "CMIP7_ocean.json", "a") as file:
        file.write("\n")
    with pytest.raises(MipwrightError, match=r"damaged \(CMIP7_ocean.json is not as it was inst"):
        tables.find(OTHER_TABLES)
    assert f"{OTHER_TABLES} damaged (CMIP7_ocean.json" in versions.listing()
    versions.install(OTHER_TABLES)
    assert tables.damage(empty) is None
    (empty / "CMIP7_ocean.json").unlink()
    assert tables.damage(empty) == "CMIP7_ocean.json is missing"
    (empty / tables.CHECKSUMS).write_text("[1]")
    assert tables.damage(empty) == "no readable checksums.json"


def test_a_layout_it_cant_read_is_refused_and_not_installed(empty, upstream):
    atmos = json.loads(upstream["CMIP7_atmos.json"])
    del atmos["variable_entry"][TAS]["units"]
    atmos["variable_entry"][TAS]["dimensions"] = "longitude latitude time"
    del atmos["Header"]["product"]
    upstream["CMIP7_atmos.json"] = json.dumps(atmos).encode()
    upstream["CMIP7_ocean.json"] = b'{"variables": {}}'
    upstream["CMIP7_seaIce.json"] = b"<html>"
    with pytest.raises(MipwrightError, match="have a layout this mipwright can't read") as err:
        versions.install(OTHER_TABLES)
    header, dimensions, units, ocean, ice = err.value.problems
    assert header == "CMIP7_atmos.json: Header has no 'product'"
    assert dimensions == f"CMIP7_atmos.json: 'dimensions' is a str, not a list of str ({TAS})"
    assert units == f"CMIP7_atmos.json: no 'units' ({TAS})"
    assert ocean == "CMIP7_ocean.json: no variable_entry"
    assert ice.startswith("CMIP7_seaIce.json: not JSON")
    assert not empty.parent.exists()


@pytest.mark.parametrize(
    ("export", "message"),
    [
        (b'{"Data Request v99.0": {"Opportunity": {}}}', "has a layout this mipwright can't read"),
        (data_request("v98.0"), "the export of data request v99.0 says it is 'Data Request v98.0'"),
    ],
)
def test_a_wrong_data_request_is_refused(empty, upstream, export, message):
    upstream["dreq_release_export.json"] = export
    with pytest.raises(MipwrightError, match=message):
        versions.install(OTHER_TABLES)
    assert not empty.parent.exists()


def test_the_newest_tables_are_found_by_number_over_all_pages(monkeypatch):
    pages = {
        "1": ["DR-1.2.2.9-v1.0.0", "DR-9.9-draft", *["v0"] * 98],
        "2": ["DR-1.2.2.10-v1.0.0", "DR-1.2.2.10-v1.0.0rc1"],
    }
    monkeypatch.setattr(
        tables_install,
        "_fetch",
        lambda url, what: json.dumps([{"name": n} for n in pages[url[-1]]]).encode(),
    )
    assert tables_install.newest() == "DR-1.2.2.10-v1.0.0"


def test_no_network_is_one_clear_error(monkeypatch):
    def fail(*_, **__):
        raise requests.ConnectionError("no route")

    monkeypatch.setattr(requests, "get", fail)
    with pytest.raises(MipwrightError, match="can't download the list of the tables' releases: no"):
        tables_install.newest()


def test_the_packaged_tables_have_the_layout():
    for name in tables.table_files():
        assert (
            tables_install.layout_problems(name, tables.PACKAGED.joinpath(name).read_bytes()) == []
        )


def test_a_run_file_with_a_name_twice_is_not_changed():
    text = "model: m\ncmip: {tables: a}\ncmip: {tables: b}\n"
    with pytest.raises(MipwrightError, match="cmip: there 2 times, on lines 2 and 3"):
        versions.with_versions(text, {"tables": "c"})


def test_a_run_file_that_cant_be_written_is_left_whole(tmp_path):
    path = tmp_path / "run.yaml"
    path.write_text("model: x\n")
    link = tmp_path / "link.yaml"
    link.symlink_to(path)
    versions._replace_text(link, "model: y\n")
    assert link.is_symlink() and path.read_text() == "model: y\n"
    tmp_path.chmod(0o500)
    try:
        with pytest.raises(MipwrightError, match="can't write it"):
            versions._replace_text(path, "model: z\n")
    finally:
        tmp_path.chmod(0o700)
    assert path.read_text() == "model: y\n"
    assert sorted(p.name for p in tmp_path.iterdir()) == ["link.yaml", "run.yaml"]
