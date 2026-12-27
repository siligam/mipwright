"""The quick start (docs/quickstart.md, examples/quickstart/), followed as a reader would: every
step works, the output shown on the page is what the commands print, and the official checker has
nothing to say about the files."""

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from mipwright.cli import main
from mipwright.mips.cmip7 import vocab

FULL_SIZE = True  # the grids have as many cells as their labels say (conftest.py)
ROOT = Path(__file__).parents[3]
SAMPLE = ROOT / "examples" / "quickstart"
PAGE = (ROOT / "docs" / "quickstart.md").read_text(encoding="utf-8")
RSUT = "atmos.rsut.tavg-u-hxy-u.mon.glb"


def shown() -> dict[str, list[str]]:
    """The page's console blocks: command -> the lines shown below it."""
    blocks = re.findall(r"```console\n\$ (.*?)\n(.*?)```", PAGE, flags=re.DOTALL)
    return {command.removeprefix("uv run "): text.splitlines() for command, text in blocks}


def assert_shown(command: str, printed: str) -> None:
    """Every line the page shows for ``command`` was printed, in that order; ``...`` stands for
    lines left out, or for the start of a path."""
    printed_lines = iter([re.sub(r"/\S*/", ".../", line) for line in printed.splitlines()])
    for line in shown()[command]:
        if line.strip() != "...":
            assert line in printed_lines, f"{command}: not printed (or not in this order): {line}"


@pytest.fixture(scope="module")
def sample(tmp_path_factory) -> Path:
    """The example's own files in a directory of their own, without what a reader has written."""
    directory = tmp_path_factory.mktemp("quickstart")
    for path in sorted(SAMPLE.iterdir()):
        if path.is_file():
            shutil.copy(path, directory)
    return directory


@pytest.fixture
def account(tmp_path) -> dict[str, str]:
    """The environment of a reader who has followed the page: the vocabulary is installed, and the
    page's ``esgvoc use`` has made it active. mipwright's own choice of a vocabulary, which it
    leaves in this process's environment, must not reach the checker: a reader doesn't have it."""
    chosen = {vocab.PROJECT: vocab.DB_VERSION, vocab.UNIVERSE: vocab.UNIVERSE_VERSION}
    use = " ".join(f"{project}@{version}" for project, version in chosen.items())
    assert f"\nuv run esgvoc use {use} " in PAGE
    dbs = tmp_path / "dbs"
    for project, version in chosen.items():  # what the command writes; it needs network itself
        (dbs / project).mkdir(parents=True)
        (dbs / project / f"{version}.db").symlink_to(
            (vocab.databases() / project / f"{version}.db").resolve()
        )
        pointer = json.dumps({"active": version, "source": "registry"})
        (dbs / f"{project}.active.json").write_text(pointer, encoding="utf-8")
    kept = {k: v for k, v in os.environ.items() if k != "ESGVOC_DB_DIR"}
    return {**kept, "ESGVOC_HOME": str(tmp_path)}


def test_the_quick_start(sample, account, monkeypatch, capsys):
    monkeypatch.chdir(sample)

    def python(*args: str) -> str:
        done = subprocess.run([sys.executable, *args], capture_output=True, text=True, env=account)
        assert done.returncode == 0, done.stdout + done.stderr
        return done.stdout

    made = python("make_sample.py")
    assert made.splitlines() == shown()["python make_sample.py"]

    assert main(["diagnose", "run.yaml"]) == 0
    assert_shown("mipwright diagnose run.yaml", capsys.readouterr().out)

    recipes = Path("recipes.yaml").read_text()
    block = '```yaml title="recipes.yaml"\n'
    assert f"{block}{recipes}```" in re.sub(r" # \(\d\)!", "", PAGE)  # without the notes' numbers
    broken = recipes.replace("deaccumulate(tisr - tsr)", "tisr - tsr")
    assert f"{block}{broken.splitlines()[-1]}\n```" in PAGE
    Path("recipes.yaml").write_text(broken)
    assert main(["diagnose", "run.yaml", "--only", RSUT]) == 1
    assert_shown(f"mipwright diagnose run.yaml --only {RSUT}", capsys.readouterr().out)
    Path("recipes.yaml").write_text(recipes)

    assert main(["run", "run.yaml"]) == 0
    assert_shown("mipwright run run.yaml", capsys.readouterr().out)

    assert python("look.py").splitlines() == shown()["python look.py"]

    pytest.importorskip("compliance_checker")
    files = sorted(map(str, Path("cmorized").glob("**/*.nc")))
    checker = Path(sys.executable).parent / "compliance-checker"
    verdict = python(str(checker), "-t", "wcrp_cmip7:1.0", *files)
    assert verdict.count("All tests passed!") == len(files) == 2
    assert main(["run", "run.yaml"]) == 1  # a second run overwrites nothing
