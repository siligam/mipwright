"""Extension points: everything pluggable is found through entry points, built-ins included.

Groups and what an entry point in each must load:

- ``mipwright.mips``: a ``MipProfile`` (what one MIP era decides);
- ``mipwright.models``: a ``ModelDescription`` (or a function returning one);
- ``mipwright.readers``: a ``Reader``;
- ``mipwright.grids``: a ``GridProvider``;
- ``mipwright.kinds``: an ``AxisKind``;
- ``mipwright.operations``: an ``Operation``.

The entry point's name is the name used in model files and recipes. Two distributions that
register the same name in one group are an error naming both, never a silent override.
"""

from collections.abc import Callable, Iterable
from functools import cache
from importlib.metadata import Distribution, EntryPoint, entry_points

from mipwright.errors import MipwrightError

GROUPS = (
    "mipwright.mips",
    "mipwright.models",
    "mipwright.readers",
    "mipwright.grids",
    "mipwright.kinds",
    "mipwright.operations",
)

Finder = Callable[[str], Iterable[EntryPoint]]


@cache
def _installed(group: str) -> tuple[EntryPoint, ...]:
    """Looked up once per process: it reads the entry points of every installed package, and each
    output asks several times."""
    return tuple(entry_points(group=group))


def load(group: str, find: Finder = _installed) -> dict[str, object]:
    """Every plugin in ``group`` by name, sorted. ``find`` is for tests."""
    if group not in GROUPS:
        raise MipwrightError("plugin", f"unknown group {group!r}; groups: {', '.join(GROUPS)}")
    by_name: dict[str, list[EntryPoint]] = {}
    for ep in find(group):
        by_name.setdefault(ep.name, []).append(ep)
    clashes = [
        f"{name}: " + ", ".join(sorted(_origin(ep) for ep in eps))
        for name, eps in sorted(by_name.items())
        if len(eps) > 1
    ]
    if clashes:
        raise MipwrightError("plugin", f"{group}: one name, several plugins", tuple(clashes))
    loaded: dict[str, object] = {}
    problems: list[str] = []
    for name, (ep,) in sorted(by_name.items()):
        try:
            loaded[name] = ep.load()
        except Exception as err:  # a broken plugin is reported with the others, by name
            problems.append(f"{name} ({ep.value}): {type(err).__name__}: {err}")
    if problems:
        raise MipwrightError("plugin", f"{group}: plugins that don't load", tuple(problems))
    return loaded


def packages(group: str, names: Iterable[str], find: Finder = _installed) -> dict[str, str]:
    """The Python packages the plugins ``names`` of ``group`` come from, each with the version of
    the distribution that brings it.

    >>> list(packages("mipwright.kinds", ["time", "nosuch"]))
    ['mipwright']
    """
    wanted = set(names)
    return {
        ep.module.split(".")[0]: _version(ep.dist) if ep.dist is not None else "?"
        for ep in find(group)
        if ep.name in wanted
    }


@cache
def _version(dist: Distribution) -> str:
    """Looked up once per process, like ``_installed``: it reads a file of the distribution."""
    return dist.version


def _origin(ep: EntryPoint) -> str:
    dist = ep.dist.name if ep.dist is not None else "?"
    return f"{ep.value} (from {dist})"
