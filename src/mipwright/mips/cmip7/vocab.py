"""The CMIP7 controlled vocabularies, through esgvoc: the only module that imports it.

A process uses one vocabulary: the one a run file names (``use``), else the one this mipwright
was tested with (``DB_VERSION``). It is reached through a private folder that links to the
installed databases, so the version active for the machine account is neither read nor changed
(ADR 0024). Only ``install`` and ``newest`` use the network. ``ESGVOC_HOME`` moves where the
databases are kept. Terms are looked up by ``drs_name``, the spelling files use (``AWI``,
``esm-hist``); esgvoc's ids are lower case.

>>> single("drs_specs")
'MIP-DRS7'
>>> cell_measures("tas_tavg-h2m-hxy-u")
'area: areacella'
>>> parent("esm-hist")
('CMIP', 'esm-piControl', 'CMIP7')
"""

import json
import os
import re
import sqlite3
from collections.abc import Callable, Generator, Mapping
from contextlib import closing, contextmanager
from functools import cache
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from mipwright.errors import MipwrightError

PROJECT = "cmip7"
UNIVERSE = "universe"
DB_VERSION = "2.5.13"
UNIVERSE_VERSION = "3.4.16"
FIXED_VERSION = re.compile(r"v?\d+\.\d+\.\d+[\w.+-]*")
"""A version that always means the same database, unlike ``latest``."""

_ORIGIN = "origin"  # in the private folder: a file naming the folder its links point into


class _InUse:
    """What this process uses, once chosen; the folder is deleted when the process ends."""

    versions: dict[str, str] | None = None
    folder: TemporaryDirectory[str] | None = None


def install_command(version: str) -> str:
    """The command that installs a vocabulary."""
    return "mipwright versions install" + ("" if version == DB_VERSION else f" {version}")


def databases() -> Path:
    """The folder esgvoc keeps its databases in, also after ``use`` pointed esgvoc elsewhere
    (and in a process started from such a one)."""
    from esgvoc.core.service.user_state import UserState

    folder = UserState.dbs_dir()
    origin = folder / _ORIGIN
    return Path(origin.read_text(encoding="utf-8")) if origin.is_file() else folder


def _database(project: str, version: str) -> Path:
    return databases() / project / f"{version}.db"


def universe_of(version: str) -> str | None:
    """The universe an installed vocabulary was built with; None if it can't be read.

    >>> universe_of(DB_VERSION) == UNIVERSE_VERSION
    True
    """
    path = _database(PROJECT, version)
    if not path.is_file():
        return None
    try:
        with closing(sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True)) as db:
            row = db.execute(
                "SELECT value FROM _esgvoc_metadata WHERE key = 'universe_version'"
            ).fetchone()
    except sqlite3.Error:
        return None
    return row[0] if row else None


def installed() -> dict[str, str | None]:
    """The installed vocabularies, oldest first, each with its universe; None where that
    universe is missing, so the vocabulary can't be used.

    >>> installed()[DB_VERSION] == UNIVERSE_VERSION
    True
    """
    names = [p.stem for p in (databases() / PROJECT).glob("*.db")]
    found: dict[str, str | None] = {}
    for name in sorted((n for n in names if FIXED_VERSION.fullmatch(n)), key=_order):
        universe = universe_of(name)
        present = universe is not None and _database(UNIVERSE, universe).is_file()
        found[name] = universe if present else None
    return found


def _order(version: str) -> tuple[list[int], str]:
    return [int(n) for n in re.findall(r"\d+", version)[:3]], version


def find(version: str) -> str:
    """The universe of ``version``, exactly; refused if either isn't installed, or if this
    process already uses another vocabulary. Chooses nothing."""
    if _InUse.versions is not None and version != (current := _InUse.versions["vocabulary"]):
        raise MipwrightError(
            "spec",
            f"already using {PROJECT} {current}, one process can't use {PROJECT} {version} "
            "as well; run them separately",
        )
    if not _database(PROJECT, version).is_file():
        raise MipwrightError(
            "spec",
            f"{PROJECT} vocabulary {version} is not installed; run: {install_command(version)}",
        )
    universe = universe_of(version)
    if universe is None or not _database(UNIVERSE, universe).is_file():
        raise MipwrightError(
            "spec",
            f"{PROJECT} vocabulary {version} is installed without its universe "
            f"({universe or 'which it does not name'}); run: {install_command(version)}",
        )
    return universe


def use(version: str = DB_VERSION) -> None:
    """Make ``version`` this process's vocabulary, exactly (``find`` says what is refused).
    esgvoc's validation remembers answers without their version, so a process can't change to
    another one.

    >>> use(DB_VERSION)
    >>> use("2.5.0")
    Traceback (most recent call last):
    ...
    mipwright.errors.MipwrightError: [spec] ...one process can't use cmip7 2.5.0 as well...
    """
    universe = find(version)
    if _InUse.versions is not None:
        return
    chosen = {PROJECT: version, UNIVERSE: universe}
    links = {project: _database(project, v).resolve() for project, v in chosen.items()}
    origin = str(databases())
    folder = TemporaryDirectory(prefix="mipwright-vocabulary-")
    root = Path(folder.name)
    (root / _ORIGIN).write_text(origin, encoding="utf-8")
    for project, v in chosen.items():
        (root / project).mkdir()
        (root / project / f"{v}.db").symlink_to(links[project])
        pointer = json.dumps({"active": v, "source": "registry"})
        (root / f"{project}.active.json").write_text(pointer, encoding="utf-8")
    os.environ["ESGVOC_DB_DIR"] = folder.name
    _InUse.folder = folder
    _InUse.versions = {"vocabulary": version, "universe": universe}


def versions() -> dict[str, str]:
    """The versions in use: the CMIP7 vocabulary's and its universe's.

    >>> versions() == {"vocabulary": DB_VERSION, "universe": UNIVERSE_VERSION}
    True
    """
    if _InUse.versions is None:
        use()
    assert _InUse.versions is not None
    return dict(_InUse.versions)


@cache
def _api() -> Any:
    import esgvoc.api as ev

    version = versions()["vocabulary"]
    try:
        project = ev.get_project(PROJECT)
    except Exception as err:  # esgvoc raises several types: damaged, or needs a newer esgvoc
        raise MipwrightError("spec", f"can't use {PROJECT} vocabulary {version}: {err}") from err
    if project is None or project.version.lstrip("v") != version.lstrip("v"):
        raise MipwrightError(
            "spec", f"the database installed as {PROJECT} {version} doesn't hold that version"
        )
    return ev


@contextmanager
def _registry(what: str) -> Generator[Any]:
    """esgvoc's registry of released databases; its errors as ours."""
    from esgvoc.core.db_fetcher import DBFetcher

    try:
        yield DBFetcher()
    except MipwrightError:
        raise
    except Exception as err:  # network, unknown version, checksum: no common type
        raise MipwrightError("spec", f"{what}: {err}") from err


def newest() -> str:
    """The newest released vocabulary that the installed esgvoc can read (network)."""
    with _registry(f"can't look up the newest {PROJECT} vocabulary") as registry:
        return registry.get_snapshot(PROJECT, "latest").version


def install(version: str = DB_VERSION, progress: Callable[[str], None] = lambda _: None) -> str:
    """Install a vocabulary and the universe it was built with, whatever of the two is missing
    (network); returns the universe's version. The account's active version stays as it is."""
    if universe_of(version) is None:
        _download(PROJECT, version, progress)
    universe = universe_of(version)
    if universe is None or not FIXED_VERSION.fullmatch(universe):
        raise MipwrightError(
            "spec", f"{PROJECT} vocabulary {version} names no fixed universe ({universe})"
        )
    if not _database(UNIVERSE, universe).is_file():
        _download(UNIVERSE, universe, progress)
    return universe


def _download(project: str, version: str, progress: Callable[[str], None]) -> None:
    with _registry(f"can't install {project} {version}") as registry:
        snapshot = registry.get_snapshot(project, version)
        readable, why = registry.check_compatibility(snapshot)
        if not readable:
            raise MipwrightError("spec", why)
        progress(f"downloading {project} {version}")
        registry.download_db(snapshot, _database(project, version), show_progress=False)


@cache
def terms(collection: str) -> Mapping[str, Any]:
    """A collection's terms by ``drs_name`` (or id, for terms without one)."""
    found = _api().get_all_terms_in_collection(PROJECT, collection)
    return {getattr(t, "drs_name", None) or t.id: t for t in found}


def single(collection: str) -> str:
    """The one term of a one-term collection (``drs_specs``, ``data_specs_version``)."""
    (name,) = terms(collection)
    return name


def check(collection: str, value: str, field: str) -> list[str]:
    """A problem if ``value`` is not a term of ``collection``."""
    if value in terms(collection):
        return []
    return [f"{field}: {value!r} is not a CMIP7 {collection}"]


def grids(cells: int | None = None) -> list[tuple[str, int | None, str, str]]:
    """The registered grids, or those with ``cells`` cells: label, cells, region, description.

    >>> [(label, cells) for label, cells, _region, _description in grids(76800)][:1]
    [('g271', 76800)]
    >>> grids(1234567)
    []
    """
    found = []
    for label, term in sorted(terms("grid_label").items()):
        count = getattr(term, "n_cells", None)
        if cells is None or count == cells:
            region = getattr(getattr(term, "region", None), "drs_name", None) or "-"
            found.append((label, count, region, term.description))
    return found


def cells(label: str) -> int | None:
    """The number of cells a grid label is registered with; None if it isn't a term, or is
    registered without one.

    >>> cells("g271"), cells("g013"), cells("nothing")
    (76800, None, None)
    """
    return getattr(terms("grid_label").get(label), "n_cells", None)


ICE_SHEET_CELLS = "area: areacellg"
LEFT_TO_THE_MODEL = "--"
"""How a term begins that names no variable: ``--MODEL``, where each model has other cells."""


def cell_measures(entry: str) -> str | None:
    """A variable's ``cell_measures`` (``area: areacella``); the CMOR tables leave it empty.

    Ice sheet variables list two to choose from, the cells of the atmosphere's grid
    (``areacella``) and of an ice sheet model's own (``areacellg``). A file can name only one. It is
    the atmosphere's: outputs on an ice sheet model's grid are for Antarctica or Greenland, which
    mipwright can't cut out yet.

    For some, such as the velocity of sea ice, CMIP leaves it to the model (``--MODEL``). That is no
    value for a file, so these have none.

    >>> cell_measures("siu_tavg-u-hxy-si")
    >>> cell_measures("acabf_tavg-u-hxy-is"), cell_measures("thetao_tavg-ol-hxy-sea")
    ('area: areacella', 'area: areacello volume: volcello')
    """
    term = terms("branded_variable").get(entry)
    measures = list(getattr(term, "cell_measures", None) or ())
    if "area: areacella" in measures and ICE_SHEET_CELLS in measures:
        measures.remove(ICE_SHEET_CELLS)
    return " ".join(m for m in measures if not m.startswith(LEFT_TO_THE_MODEL)) or None


def activity(experiment: str) -> str | None:
    """The activity an experiment belongs to, as files spell it; None if it isn't a term.

    >>> activity("esm-hist"), activity("1pctCO2-bgc"), activity("nothing")
    ('CMIP', 'C4MIP', None)
    """
    term = terms("experiment").get(experiment)
    if term is None:
        return None
    return next((name for name, a in terms("activity").items() if a.id == term.activity), None)


def parent(experiment: str) -> tuple[str, str, str] | None:
    """Activity, experiment and MIP era of an experiment's parent, as files spell them."""
    term = terms("experiment").get(experiment)
    if term is None or not getattr(term, "parent_experiment", None):
        return None
    return (
        term.parent_activity.drs_name,
        term.parent_experiment.drs_name,
        term.parent_mip_era.drs_name,
    )


def years(experiment: str) -> tuple[int | None, int | None]:
    """The first and the last year of an experiment; None where the vocabulary sets none.

    >>> years("esm-hist"), years("G7-1p5K-SAI"), years("piControl")
    ((1850, 2021), (2035, None), (None, None))
    """
    term = terms("experiment").get(experiment)
    ends = (getattr(term, f"{end}_timestamp", None) for end in ("start", "end"))
    first, last = (None if t is None else t.year for t in ends)
    return first, last


def drs(kind: str, mapping: Mapping[str, str]) -> str:
    """A directory or file name (``kind``) from its DRS parts, by esgvoc's generator. It is
    remembered: esgvoc asks its database for every part, and ``watch`` needs the same names at
    each look."""
    return _drs(kind, tuple(sorted(mapping.items())))


@cache
def _drs(kind: str, parts: tuple[tuple[str, str], ...]) -> str:
    report = getattr(_generator(), f"generate_{kind}_from_mapping")(dict(parts))
    if report.errors:
        raise MipwrightError("edge", f"{kind}: " + "; ".join(str(e) for e in report.errors))
    return report.generated_drs_expression


@cache
def _generator() -> Any:
    """esgvoc's generator of names. It reads the project's naming rules when it is made."""
    from esgvoc.apps.drs.generator import DrsGenerator

    _api()
    return DrsGenerator(PROJECT)


def fits(name: str, value: str) -> bool:
    """Whether ``value`` is one the vocabulary allows for the global attribute ``name``, also
    where that is a pattern.

    >>> fits("variant_label", "r1i196011ap1f1"), fits("parent_time_units", "hours since 1850-01-01")
    (True, False)
    """
    from esgvoc.apps.ncattvalid import GAValidator

    _api()
    return all(e.name != name for e in GAValidator(PROJECT).validate({name: value}).errors)


def attribute_problems(attrs: Mapping[str, Any]) -> list[str]:
    """esgvoc's verdict on a file's global attributes, one line per problem."""
    from esgvoc.apps.ncattvalid import GAValidator

    _api()
    report = GAValidator(PROJECT).validate(dict(attrs))
    return [f"{name}: missing" for name in report.missing] + [str(e) for e in report.errors]
