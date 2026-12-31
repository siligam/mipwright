"""``scripts/move_versions.py``: what it replaces, and what it says about a new release."""

import importlib.util
from pathlib import Path

PATH = Path(__file__).parents[1] / "scripts" / "move_versions.py"
spec = importlib.util.spec_from_file_location("move_versions", PATH)
assert spec is not None and spec.loader is not None
move_versions = importlib.util.module_from_spec(spec)
spec.loader.exec_module(move_versions)


def test_only_the_whole_version_is_replaced():
    new = {"9.5.1": "9.6.0", "DR-9.2-v1.0": "DR-9.3-v1.0"}
    text = r"9.5.1, r'9\.5\.1', ...9.5.1. but 9.5.11, 19.5.1, 1.9.5.1, 9.5.1.4; DR-9.2-v1.0"
    want = r"9.6.0, r'9\.6\.0', ...9.6.0. but 9.5.11, 19.5.1, 1.9.5.1, 9.5.1.4; DR-9.3-v1.0"
    assert move_versions.replaced(text, new) == want


def test_what_is_different_is_said_with_the_recipes_it_touches():
    old = {"a": {"units": "K"}, "b": {"units": "1"}, "same": {"units": "m"}}
    new = {"a": {"units": "K", "type": "integer"}, "c": {}, "same": {"units": "m"}}
    assert move_versions.differences(old, new, frozenset({"a", "same"})) == [
        '- changed: `a` **(AWI-ESM3 has a recipe)**: type: null → "integer"',
        "- removed: `b`",
        "- added: `c`",
    ]
