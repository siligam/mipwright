"""CI runs the tests in parts (``conftest.py``). Together they have to be all tests."""

import importlib.util
import re
from itertools import chain
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).parents[1]
CI = yaml.safe_load((ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8"))


def files_of(part, files):
    found = importlib.util.spec_from_file_location("root_conftest", ROOT / "conftest.py")
    assert found is not None and found.loader is not None
    module = importlib.util.module_from_spec(found)
    found.loader.exec_module(module)
    return module.files_of(part, files)


@pytest.mark.parametrize("count", [1, 2, 3, 10, 11])
def test_every_file_is_in_one_part(count):
    files = [Path(f"test_{n}.py") for n in range(10)]
    parts = [files_of(f"{n}/{count}", files * 2) for n in range(1, count + 1)]
    assert sorted(chain.from_iterable(parts)) == files


@pytest.mark.parametrize("part", ["0/3", "4/3", "2", "a/b", "1/0", "-1/3", "/3"])
def test_a_part_that_doesnt_exist_is_refused(part):
    with pytest.raises(pytest.UsageError, match="such as 2/3"):
        files_of(part, [Path("test_a.py")])


def test_ci_runs_every_part():
    """With a part left out of the list, CI would be green without its tests."""
    job = CI["jobs"]["tests"]
    parts = job["strategy"]["matrix"]["part"]
    [command] = [s["run"] for s in job["steps"] if "pytest" in s.get("run", "")]
    found = re.search(r"--part \$\{\{ matrix\.part \}\}/(\d+)", command)
    assert found is not None
    assert parts == list(range(1, int(found[1]) + 1))


def test_the_check_that_main_requires_waits_for_all_others():
    """GitHub takes a job that was skipped for a good one, so this one always runs."""
    required = CI["jobs"]["checks"]
    assert required["name"] == "Lint, types and tests"
    assert set(required["needs"]) == set(CI["jobs"]) - {"checks"}
    assert required["if"] == "always()"
    results = " ".join(["success"] * len(required["needs"]))
    assert f"= '{results}'" in required["steps"][0]["run"]
