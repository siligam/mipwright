from importlib.metadata import Distribution, EntryPoint

import pytest

from mipwright import plugins
from mipwright.errors import MipwrightError


def finder(*eps: EntryPoint):
    return lambda group: [ep for ep in eps if ep.group == group]


def ep(name: str, value: str, group: str = "mipwright.operations") -> EntryPoint:
    return EntryPoint(name=name, value=value, group=group)


def test_load_sorted_by_name():
    found = plugins.load(
        "mipwright.operations", finder(ep("b", "math:sqrt"), ep("a", "math:floor"))
    )
    assert list(found) == ["a", "b"]


def test_same_name_twice_is_an_error():
    with pytest.raises(MipwrightError) as err:
        plugins.load(
            "mipwright.operations", finder(ep("sum", "math:fsum"), ep("sum", "builtins:sum"))
        )
    assert err.value.layer == "plugin"
    assert err.value.problems[0].startswith("sum: builtins:sum (from ?), math:fsum (from ?)")


def test_broken_plugins_reported_together():
    with pytest.raises(MipwrightError) as err:
        plugins.load(
            "mipwright.kinds",
            finder(
                ep("x", "nosuchmodule:thing", "mipwright.kinds"),
                ep("y", "math:nosuchthing", "mipwright.kinds"),
            ),
        )
    assert [p.split(" ")[0] for p in err.value.problems] == ["x", "y"]


def test_unknown_group():
    with pytest.raises(MipwrightError, match="unknown group"):
        plugins.load("mipwright.steps")


def test_installed_packages_are_listed_once(monkeypatch):
    asked = []
    monkeypatch.setattr(plugins, "entry_points", lambda group: asked.append(group) or ())
    plugins._installed.cache_clear()
    try:
        for _ in range(3):
            plugins.packages("mipwright.kinds", ["time"])
    finally:
        plugins._installed.cache_clear()
    assert asked == ["mipwright.kinds"]


def test_the_version_of_a_package_is_read_once(monkeypatch):
    """Each output asks for it, and ``status`` for all outputs."""
    read = []
    version = Distribution.version.fget
    monkeypatch.setattr(Distribution, "version", property(lambda d: read.append(d) or version(d)))
    plugins._version.cache_clear()
    first = plugins.packages("mipwright.kinds", ["time", "depth"])
    assert plugins.packages("mipwright.kinds", ["time", "depth"]) == first
    assert len(read) == 1
