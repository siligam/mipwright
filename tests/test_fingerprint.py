"""Which code made a file (ADR 0032): the hash follows the source, the commit the repository."""

import subprocess
import sys

import pytest

from mipwright import fingerprint


@pytest.fixture
def package(tmp_path, monkeypatch):
    """A small importable package, and a function that looks at it afresh."""
    folder = tmp_path / "somemodel"
    folder.mkdir()
    (folder / "__init__.py").write_text("")
    (folder / "reader.py").write_text("SIGN = 1\n")
    (folder / "recipes.yaml").write_text("a: b\n")
    monkeypatch.syspath_prepend(tmp_path)

    def look():
        fingerprint.of_package.cache_clear()
        sys.modules.pop("somemodel", None)
        return fingerprint.of_package("somemodel")

    yield folder, look
    fingerprint.of_package.cache_clear()


def test_the_source_hash_changes_with_the_code_only(package):
    folder, look = package
    before = look()
    assert set(before) == {"source"}  # not installed, not in a repository
    (folder / "recipes.yaml").write_text("a: c\n")  # each record has its recipe already
    (folder / "__pycache__").mkdir(exist_ok=True)
    assert look() == before
    (folder / "reader.py").write_text("SIGN = -1\n")
    assert look()["source"] != before["source"]


def test_moving_code_to_another_file_is_a_change(package):
    folder, look = package
    before = look()
    (folder / "reader.py").rename(folder / "readers.py")
    assert look() != before


def test_the_commit_and_whether_the_code_differs_from_it(package):
    folder, look = package

    def git(*args):
        who = ("-c", "user.name=t", "-c", "user.email=t@example.org", "-c", "commit.gpgsign=false")
        subprocess.run(["git", "-C", str(folder), *who, *args], check=True, capture_output=True)

    git("init", "-q")
    assert "commit" not in look()  # a repository that doesn't track it
    git("add", ".")
    git("commit", "-q", "--no-verify", "-m", "first")
    commit = look()["commit"]
    assert len(commit) == 12
    (folder / "recipes.yaml").write_text("a: c\n")
    assert look()["commit"] == commit
    (folder / "reader.py").write_text("SIGN = -1\n")
    assert look()["commit"] == commit + "+changes"


def test_without_git_there_is_no_commit(package, monkeypatch):
    _folder, look = package
    monkeypatch.setenv("PATH", "")
    assert set(look()) == {"source"}


def test_an_unknown_package_has_nothing():
    assert fingerprint.of_package("nosuchpackage") == {}
