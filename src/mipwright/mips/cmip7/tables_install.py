"""Installing another release of the CMIP7 tables next to the vocabularies, or the descriptions
for the packaged one (ADR 0024). Only ``install`` and ``newest`` use the network, and only the
``versions`` commands call them.

The tables leave every variable's ``comment`` empty, so the descriptions are made here too, from
the data request the release was made from. Tables that don't have the layout of the packaged
ones are refused: mipwright would misread them.
"""

import hashlib
import json
from collections import defaultdict
from collections.abc import Callable, Mapping
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

import requests

from mipwright.errors import MipwrightError
from mipwright.mips.cmip7 import tables

_TABLES = "https://raw.githubusercontent.com/WCRP-CMIP/cmip7-cmor-tables/{tag}/tables/{name}"
_TAGS = "https://api.github.com/repos/WCRP-CMIP/cmip7-cmor-tables/tags?per_page=100&page={page}"
_REQUEST = (
    "https://raw.githubusercontent.com/CMIP-Data-Request/CMIP7_DReq_Content/{version}"
    "/airtable_export/dreq_release_export.json"
)
# what is read from a table's header
_HEADER = ("Conventions", "int_missing_value", "missing_value", "product")


def _fetch(url: str, what: str) -> bytes:
    try:
        response = requests.get(url, timeout=60)
        response.raise_for_status()
        return response.content
    except requests.RequestException as err:
        raise MipwrightError("spec", f"can't download {what}: {err}") from err


def newest() -> str:
    """The newest released tables (network)."""
    what = "the list of the tables' releases"
    names: list[str] = []
    page = 1
    while True:
        try:
            found = [str(t["name"]) for t in json.loads(_fetch(_TAGS.format(page=page), what))]
        except (ValueError, TypeError, KeyError) as err:
            raise MipwrightError("spec", f"can't read {what}: {err!r}") from err
        names += found
        if len(found) < 100:
            break
        page += 1
    released = [n for n in names if tables.FIXED_TAG.fullmatch(n)]
    if not released:
        raise MipwrightError("spec", f"no release in {what}")
    return max(released, key=tables.order)


def install(tag: str, progress: Callable[[str], None] = lambda _: None) -> None:
    """Install the tables ``tag`` with their descriptions, unless they are there and intact
    (network). The packaged tables only need their descriptions. All of it or nothing: a failed
    installation leaves what was there."""
    release = tables.FIXED_TAG.fullmatch(tag)
    if release is None:
        raise MipwrightError("spec", f"{tag!r} is not a release of the tables like {tables.TAG}")
    folder = tables.store() / tag
    if folder.is_dir() and tables.damage(folder) is None:
        return
    content: dict[str, bytes] = {}
    if tag != tables.TAG:
        progress(f"downloading tables {tag}")
        for name in tables.table_files():
            content[name] = _fetch(_TABLES.format(tag=tag, name=name), f"{name} of tables {tag}")
    problems = [p for name, raw in content.items() for p in layout_problems(name, raw)]
    if problems:
        raise MipwrightError(
            "spec", f"tables {tag} have a layout this mipwright can't read", tuple(problems)
        )
    version = f"v{release[1]}"
    progress(f"downloading data request {version} (about 30 MB), for the descriptions")
    raw = _fetch(_REQUEST.format(version=version), f"data request {version}")
    made = content[tables.DESCRIPTIONS] = descriptions(raw, version)
    found = hashlib.sha256(made).hexdigest()
    if tag == tables.TAG and found != tables.DESCRIPTIONS_SHA256:
        raise MipwrightError(
            "spec",
            f"the descriptions of data request {version} are not the ones this mipwright was "
            f"tested with (sha256 {found}, expected {tables.DESCRIPTIONS_SHA256})",
        )
    try:
        _place(folder, content)
    except OSError as err:
        raise MipwrightError("spec", f"can't install tables {tag}: {err}") from err


def _place(folder: Path, content: Mapping[str, bytes]) -> None:
    """Write the files and their checksums beside ``folder``, then put them in its place."""
    checksums = {name: hashlib.sha256(raw).hexdigest() for name, raw in sorted(content.items())}
    folder.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=folder.parent, prefix=".installing-") as scratch:
        new = Path(scratch) / "new"
        new.mkdir()
        for name, raw in content.items():
            (new / name).write_bytes(raw)
        text = json.dumps(checksums, indent=1) + "\n"
        (new / tables.CHECKSUMS).write_text(text, encoding="utf-8")
        if folder.exists():  # damaged
            folder.rename(Path(scratch) / "old")
        new.rename(folder)


def descriptions(raw: bytes, version: str) -> bytes:
    """``dreq_descriptions.json`` from a data request's release export: each output's
    description by its CMIP7 compound name, the rest of the 30 MB left out."""
    try:
        ((name, content),) = json.loads(raw).items()
        found = {
            r["CMIP7 Compound Name"]: _clean(r.get("Description") or "")
            for r in content["Variables"]["records"].values()
        }
    except (ValueError, TypeError, KeyError, AttributeError) as err:
        raise MipwrightError(
            "spec", f"data request {version} has a layout this mipwright can't read: {err!r}"
        ) from err
    if name != f"Data Request {version}":
        raise MipwrightError("spec", f"the export of data request {version} says it is {name!r}")
    data = {
        "Header": {
            "source": "CMIP-Data-Request/CMIP7_DReq_Content"
            " airtable_export/dreq_release_export.json",
            "version": name,
            "source_sha256": hashlib.sha256(raw).hexdigest(),
        },
        "descriptions": {k: text for k, text in sorted(found.items()) if text},
    }
    return (json.dumps(data, indent=1, ensure_ascii=False) + "\n").encode()


def _clean(text: str) -> str:
    """Strip the surrounding whitespace and the Markdown escapes (only ``\\_`` and ``\\*``
    occur); nothing else."""
    return text.strip().replace("\\_", "_").replace("\\*", "*")


def layout_problems(name: str, raw: bytes) -> list[str]:
    """How a table differs from the layout of the packaged one: every entry must have the fields
    that all packaged entries have, holding the same kinds of value. More fields are fine."""
    sections = {"CMIP7_coordinate.json": "axis_entry", "CMIP7_formula_terms.json": "formula_entry"}
    section = sections.get(name, "variable_entry")
    packaged = json.loads(tables.PACKAGED.joinpath(name).read_text(encoding="utf-8"))
    try:
        table = json.loads(raw)
    except ValueError as err:
        return [f"{name}: not JSON: {err}"]
    entries = table.get(section) if isinstance(table, dict) else None
    if not isinstance(entries, dict) or not entries:
        return [f"{name}: no {section}"]
    header = table.get("Header")
    if not isinstance(header, dict):
        return [f"{name}: no Header"]
    problems = [
        f"{name}: Header has no {field!r}"
        for field in _HEADER
        if field in packaged["Header"] and not isinstance(header.get(field), str)
    ]
    wrong: dict[str, list[str]] = defaultdict(list)
    fields = _fields(packaged[section])
    for key, entry in sorted(entries.items()):
        if not isinstance(entry, dict):
            wrong["not a mapping"].append(key)
            continue
        for field, kinds in fields.items():
            if field not in entry:
                wrong[f"no {field!r}"].append(key)
            elif (kind := _kind(entry[field])) not in kinds:
                wrong[f"{field!r} is a {kind}, not a {' or '.join(sorted(kinds))}"].append(key)
    for what, keys in wrong.items():
        more = f" and {len(keys) - 1} more" if len(keys) > 1 else ""
        problems.append(f"{name}: {what} ({keys[0]}{more})")
    return problems


def _fields(entries: Mapping[str, Mapping[str, Any]]) -> dict[str, set[str]]:
    """The fields every entry has, sorted, and the kinds of value found in each."""
    common = set.intersection(*(set(e) for e in entries.values()))
    return {f: {_kind(e[f]) for e in entries.values()} for f in sorted(common)}


def _kind(value: Any) -> str:
    """``str``, or ``list of str`` with what it holds.

    >>> _kind("K"), _kind(["time", "height2m"]), _kind([])
    ('str', 'list of str', 'list of str')
    """
    if not isinstance(value, list):
        return type(value).__name__
    return f"list of {'/'.join(sorted({type(v).__name__ for v in value})) or 'str'}"
