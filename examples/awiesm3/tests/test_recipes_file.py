"""The recipes as the package gives them to its tests."""

import awiesm3
import pytest

from mipwright.errors import MipwrightError


def test_a_recipe_that_is_there_twice_is_refused(tmp_path, monkeypatch):
    """A run reads the file itself; the package's own function has to notice it as well."""
    (tmp_path / "recipes.yaml").write_text("tas: 2t\npr: tp\ntas: skt\n")
    monkeypatch.setattr(awiesm3, "_HERE", tmp_path)
    with pytest.raises(MipwrightError, match=r"\[recipe\] recipes.yaml") as err:
        awiesm3.recipes()
    assert err.value.problems == ("tas: there 2 times, on lines 1 and 3",)
