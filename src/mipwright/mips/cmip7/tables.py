"""The CMIP7 CMOR tables and the data request's descriptions.

A process uses one version of them: the one a run file names (``use``), else the one in the
package, which this mipwright was tested with (``TAG``; ``mips/cmip7/data/``, sources and checksums
in its README). Others are installed next to the vocabularies by ``mips/cmip7/tables_install.py``
and read only if they are still what was installed (ADR 0024). The descriptions are always
installed, those for the packaged tables too: the data request states no licence, so mipwright
doesn't pass them on.

>>> TAG
'DR-1.2.2.6-v1.0.1'
>>> variable_entry("atmos", "tas_tavg-h2m-hxy-u")["out_name"]
'tas'
>>> axis_entry("plev19")["out_name"]
'plev'
>>> realms()
('aerosol', 'atmos', 'atmosChem', 'land', 'landIce', 'ocean', 'ocnBgchem', 'seaIce')
>>> generic_level("olevel")
('depth_coord', 'ocean_sigma', 'ocean_sigma_z')
>>> description("ocnBgchem.pp.tavg-ol-hxy-sea.mon.glb")
'total primary (organic carbon) production by phytoplankton'
"""

import difflib
import hashlib
import json
import re
from functools import cache
from importlib.resources import files
from importlib.resources.abc import Traversable
from pathlib import Path
from typing import Any

from mipwright.errors import MipwrightError
from mipwright.mips.cmip7 import vocab

TAG = "DR-1.2.2.6-v1.0.1"
FIXED_TAG = re.compile(r"DR-(\d+(?:\.\d+)+)-v\d+(?:\.\d+)+")
"""A release of the tables; the group is the data request they were made from."""

PACKAGED = files(__package__ or "mipwright.mips.cmip7").joinpath("data")
DESCRIPTIONS = "dreq_descriptions.json"
DESCRIPTIONS_SHA256 = "2be7c526d1d6d0a525daae72f9e4957d311a420cc34450f3f0980fc3114b57a9"
"""The descriptions for ``TAG``, as ``tables_install.descriptions`` makes them."""
CHECKSUMS = "checksums.json"  # in an installed folder: file name -> sha256

Entry = dict[str, Any]


class _InUse:
    """What this process uses, once chosen."""

    tag: str | None = None
    folder: Traversable = PACKAGED
    descriptions: Traversable = PACKAGED  # the folder they are in, always an installed one


def install_command(tag: str) -> str:
    """The command that installs a version of the tables; for the tested one, whose tables are
    in the package, its descriptions."""
    return "mipwright versions install" + ("" if tag == TAG else f" {tag}")


def store() -> Path:
    """The folder installed tables are kept in, one folder per tag."""
    return vocab.databases() / "cmip7-tables"


@cache
def table_files() -> tuple[str, ...]:
    """The tables' file names, sorted. The package decides which realms mipwright reads.

    >>> table_files()[:2]
    ('CMIP7_aerosol.json', 'CMIP7_atmos.json')
    """
    names = (p.name for p in PACKAGED.iterdir())
    return tuple(sorted(n for n in names if n.startswith("CMIP7_") and n.endswith(".json")))


def damage(folder: Path) -> str | None:
    """What is wrong with an installed folder: a file missing or not as it was installed. The
    folder for ``TAG`` needs only the descriptions, the ones mipwright was tested with."""
    if folder.name == TAG:
        known = {DESCRIPTIONS: DESCRIPTIONS_SHA256}
    else:
        try:
            known = dict(json.loads((folder / CHECKSUMS).read_text(encoding="utf-8")))
        except OSError, ValueError, TypeError:
            return f"no readable {CHECKSUMS}"
    for name in (DESCRIPTIONS,) if folder.name == TAG else (*table_files(), DESCRIPTIONS):
        try:
            data = (folder / name).read_bytes()
        except OSError:
            return f"{name} is missing"
        if hashlib.sha256(data).hexdigest() != known.get(name):
            return f"{name} is not as it was installed"
    return None


def installed() -> dict[str, str | None]:
    """The installed tables, oldest first, each with what is wrong with them (None: usable)."""
    names = [p.name for p in store().glob("DR-*") if FIXED_TAG.fullmatch(p.name)]
    return {name: damage(store() / name) for name in sorted(names, key=order)}


def order(tag: str) -> list[int]:
    """Sorts tags by their numbers.

    >>> max("DR-1.2.2.9-v1.0.0", "DR-1.2.2.10-v1.0.0", key=order)
    'DR-1.2.2.10-v1.0.0'
    """
    return [int(n) for n in re.findall(r"\d+", tag)]


def find(tag: str) -> Traversable:
    """The folder with the tables ``tag``, exactly; refused if they aren't installed as
    released, or if this process already uses others. Chooses nothing."""
    if _InUse.tag not in (None, tag):
        raise MipwrightError(
            "spec",
            f"already using tables {_InUse.tag}, one process can't use {tag} as well; "
            "run them separately",
        )
    folder = store() / tag
    if tag == TAG:
        if wrong := damage(folder):
            raise MipwrightError(
                "spec",
                f"the descriptions for tables {tag} can't be used ({wrong}); "
                f"run: {install_command(tag)}",
            )
        return PACKAGED
    if not folder.is_dir():
        raise MipwrightError("spec", f"tables {tag} are not installed; run: {install_command(tag)}")
    if wrong := damage(folder):
        raise MipwrightError(
            "spec", f"the installed tables {tag} are damaged ({wrong}); run: {install_command(tag)}"
        )
    return folder


def use(tag: str = TAG) -> None:
    """Make ``tag`` this process's tables."""
    _InUse.folder = find(tag)
    _InUse.descriptions = store() / tag
    _InUse.tag = tag


def version() -> str:
    """The tag of the tables in use.

    >>> version() == TAG
    True
    """
    if _InUse.tag is None:
        use()
    assert _InUse.tag is not None
    return _InUse.tag


def _read(name: str) -> dict[str, Any]:
    version()  # chosen from here on
    folder = _InUse.descriptions if name == DESCRIPTIONS else _InUse.folder
    return json.loads(folder.joinpath(name).read_text(encoding="utf-8"))


@cache
def _table(name: str) -> dict[str, Any]:
    return _read(f"CMIP7_{name}.json")


@cache
def realms() -> tuple[str, ...]:
    """The variable tables, sorted (those of coordinates and formula terms are no realms)."""
    names = (n.removeprefix("CMIP7_").removesuffix(".json") for n in table_files())
    return tuple(n for n in names if n not in ("coordinate", "formula_terms"))


def header(realm: str) -> Entry:
    """A table's header (``missing_value``, ``Conventions``, ``table_date``...)."""
    return _table(_realm(realm))["Header"]


def variable_entry(realm: str, entry: str) -> Entry:
    """One variable entry, e.g. ``("atmos", "tas_tavg-h2m-hxy-u")``; a ``[spec]`` error with
    the closest names when there is none."""
    entries = _table(_realm(realm))["variable_entry"]
    if entry not in entries:
        raise MipwrightError(
            "spec", f"no variable {entry!r} in table {realm!r}; {_close(entry, entries)}"
        )
    return entries[entry]


def axis_entry(name: str) -> Entry:
    """One axis of the coordinate table, e.g. ``"plev19"``."""
    entries = _table("coordinate")["axis_entry"]
    if name not in entries:
        raise MipwrightError(
            "spec", f"no axis {name!r} in the coordinate table; {_close(name, entries)}"
        )
    return entries[name]


def formula_term(name: str, on: str = "") -> Entry:
    """One term of a vertical coordinate's formula, or its bounds. ``on``: the generic level the
    coordinate is for. At the edges (``alevhalf``) some terms have an entry of their own, with the
    same name in the file, but the coordinates name the one in the levels.

    >>> formula_term("ap")["units"], formula_term("ps")["standard_name"]
    ('Pa', 'surface_air_pressure')
    >>> formula_term("ap", "alevhalf")["long_name"]
    'vertical coordinate formula term: ap(k)'
    """
    entries = _table("formula_terms")["formula_entry"]
    if name not in entries:
        raise MipwrightError(
            "spec", f"no term {name!r} in the table of formula terms; {_close(name, entries)}"
        )
    found = entries[name]
    if not on or found["dimensions"] == on:
        return found
    there = [e for _, e in sorted(entries.items()) if e["dimensions"] == on]
    return next((e for e in there if e["out_name"] == found["out_name"]), found)


def generic_level(name: str) -> tuple[str, ...]:
    """The coordinate entries a generic level name (``olevel``, ``alevel``) stands for, sorted;
    empty when ``name`` is not one. The model's vertical coordinate decides which applies."""
    entries = _table("coordinate")["axis_entry"]
    return tuple(sorted(k for k, v in entries.items() if v.get("generic_level_name") == name))


@cache
def _descriptions() -> dict[str, str]:
    return _read(DESCRIPTIONS)["descriptions"]


def description(compound: str) -> str | None:
    """The data request's description of an output (CMIP7 compound name), or None. The tables
    leave ``comment`` empty; this is the text that goes there."""
    return _descriptions().get(compound)


def described(variable: str) -> tuple[str, ...]:
    """The outputs of a variable (``realm.name.branding``) that have a description, sorted.

    >>> described("ocnBgchem.phyc.tavg-ol-hxy-sea")
    ('ocnBgchem.phyc.tavg-ol-hxy-sea.mon.glb',)
    """
    return tuple(sorted(n for n in _descriptions() if n.startswith(f"{variable}.")))


def _realm(realm: str) -> str:
    if realm not in realms():
        raise MipwrightError(
            "spec",
            f"no vendored table {realm!r}; vendored: {', '.join(realms())} "
            "(mips/cmip7/data/README.md)",
        )
    return realm


def _close(name: str, known: Any) -> str:
    close = difflib.get_close_matches(name, sorted(known), n=3)
    return f"closest: {', '.join(close)}" if close else "nothing close"
