"""Move mipwright to other versions of the CMIP7 tables and the vocabulary.

    uv run python scripts/move_versions.py                       # the newest of both
    uv run python scripts/move_versions.py --vocabulary 2.5.12

It installs them, replaces the packaged tables, and writes the new numbers and checksums into every
file that names the old ones. Decisions and the changelog stay, they are history. Then it says as
Markdown what is different, and which of the changed outputs AWI-ESM3's recipes make. It commits
nothing: run the tests next, and read the diff.
"""

import argparse
import hashlib
import json
import re
import sqlite3
import subprocess
from collections.abc import Mapping
from contextlib import closing
from pathlib import Path
from typing import Any

import yaml

from mipwright.mips.cmip7 import tables, vocab
from mipwright.mips.cmip7 import versions as cmip7

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "src/mipwright/mips/cmip7/data"
RECIPES = ROOT / "examples/awiesm3/src/awiesm3/recipes.yaml"
HISTORY = ("docs/adr/", "CHANGELOG.md", "uv.lock", "src/mipwright/mips/cmip7/data/CMIP7_")

Entries = Mapping[str, Mapping[str, Any]]


def replaced(text: str, new: Mapping[str, str]) -> str:
    """``text`` with each old version as the new one, also where a pattern has it (``2\\.5``)."""
    for old, now in new.items():
        for one, two in ((old, now), (re.escape(old), re.escape(now))):
            text = re.sub(
                rf"(?<!\w)(?<!\d\.){re.escape(one)}(?!\w|\.\d)", lambda _, two=two: two, text
            )
    return text


def differences(old: Entries, new: Entries, ours: frozenset[str] = frozenset()) -> list[str]:
    """What is added, removed and changed, a line each; ``ours`` are marked."""
    lines = []
    for name in sorted(old.keys() | new.keys()):
        mark = " **(AWI-ESM3 has a recipe)**" if name in ours else ""
        if name not in old:
            lines.append(f"- added: `{name}`{mark}")
        elif name not in new:
            lines.append(f"- removed: `{name}`{mark}")
        else:
            before, after = old[name], new[name]
            fields = [
                f for f in sorted(before.keys() | after.keys()) if before.get(f) != after.get(f)
            ]
            if fields:
                what = "; ".join(change(f, before.get(f), after.get(f)) for f in fields)
                lines.append(f"- changed: `{name}`{mark}: {what}")
    return lines


def change(field: str, old: Any, new: Any) -> str:
    """How a field changed; a long one is only named."""
    before, after = (json.dumps(value, ensure_ascii=False) for value in (old, new))
    if max(len(before), len(after)) > 200:
        return f"{field} is different"
    return f"{field}: {before} → {after}"


def table_date(folder: Path) -> str:
    """The day the tables were made."""
    header = json.loads((folder / "CMIP7_atmos.json").read_bytes())["Header"]
    return str(header["table_date"])[:10]


def outputs(folder: Path) -> dict[str, dict[str, Any]]:
    """The entries of all realms' tables in ``folder``, as ``atmos.tas_tavg-h2m-hxy-u``."""
    found = {}
    for name in tables.table_files():
        table = json.loads((folder / name).read_bytes())
        realm = name.removeprefix("CMIP7_").removesuffix(".json")
        found |= {f"{realm}.{k}": v for k, v in table.get("variable_entry", {}).items()}
    return found


def coordinates(folder: Path) -> dict[str, dict[str, Any]]:
    return json.loads((folder / "CMIP7_coordinate.json").read_bytes())["axis_entry"]


def described(folder: Path) -> dict[str, dict[str, str]]:
    given = json.loads((folder / tables.DESCRIPTIONS).read_bytes())["descriptions"]
    return {name: {"description": text} for name, text in given.items()}


def terms(version: str) -> dict[str, dict[str, Any]]:
    """Every term of an installed vocabulary, as ``source/awi-esm3-5-2-cc-lr``."""
    path = vocab.databases() / vocab.PROJECT / f"{version}.db"
    with closing(sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True)) as db:
        rows = db.execute(
            "SELECT c.id, t.id, t.specs FROM pterms t JOIN pcollections c ON t.collection_pk = c.pk"
        ).fetchall()
    return {f"{collection}/{term}": json.loads(specs) for collection, term, specs in rows}


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def new_tables(tag: str) -> tuple[dict[str, str], list[str]]:
    """Put the tables ``tag`` into the package: what to replace in the texts, and what differs."""
    before, after = tables.store() / tables.TAG, tables.store() / tag
    recipes = yaml.safe_load(RECIPES.read_text(encoding="utf-8"))
    names = [name.split("@")[0].split(".") for name in recipes]
    ours = frozenset(f"{realm}.{variable}_{brand}" for realm, variable, brand, *_ in names)
    parts = {
        "Outputs in the tables": differences(outputs(DATA), outputs(after), ours),
        "Coordinates": differences(coordinates(DATA), coordinates(after)),
        "Descriptions": differences(
            described(before), described(after), frozenset(".".join(n) for n in names)
        ),
    }
    request, now = (t.removeprefix("DR-").split("-v")[0] for t in (tables.TAG, tag))
    new = {
        tables.TAG: tag,
        f"DR-{request}": f"DR-{now}",
        f"v{request}": f"v{now}",
        tables.DESCRIPTIONS_SHA256: sha256(after / tables.DESCRIPTIONS),
    }
    readme = DATA / "README.md"
    text = readme.read_text(encoding="utf-8")
    dated = text.replace(f"dated {table_date(DATA)}", f"dated {table_date(after)}")
    readme.write_text(dated, encoding="utf-8")
    for name in tables.table_files():
        new[sha256(DATA / name)] = sha256(after / name)
        (DATA / name).write_bytes((after / name).read_bytes())
    lines = [
        f"\n### {title}\n\n" + ("\n".join(p) or "No difference.") for title, p in parts.items()
    ]
    return new, lines


def main() -> None:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    parser.add_argument("--tables", help="such as DR-1.2.2.6-v1.0.1; default: the newest")
    parser.add_argument("--vocabulary", help="such as 2.5.12; default: the newest")
    asked = parser.parse_args()
    newest = cmip7.newest()
    tag = asked.tables or newest["tables"]
    version = asked.vocabulary or newest["vocabulary"]
    for one in (tables.TAG, vocab.DB_VERSION, tag, version):
        cmip7.install(one)
    universe = vocab.universe_of(version) or ""
    print("## Versions\n")
    print(f"- tables: {tables.TAG} → {tag}")
    print(f"- vocabulary: {vocab.DB_VERSION} → {version}")
    print(f"- universe: {vocab.UNIVERSE_VERSION} → {universe}")
    new = {vocab.DB_VERSION: version, vocab.UNIVERSE_VERSION: universe}
    if tag != tables.TAG:
        more, lines = new_tables(tag)
        new |= more
        print("\n".join(lines))
    if version != vocab.DB_VERSION:
        print("\n### Vocabulary\n")
        found = differences(terms(vocab.DB_VERSION), terms(version))
        print("\n".join(found) or "No difference.")
    listed = subprocess.run(
        ["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True
    )
    for name in listed.stdout.splitlines():
        path = ROOT / name
        if name.startswith(HISTORY) or path.suffix not in {".md", ".py", ".yml", ".yaml", ".toml"}:
            continue
        old = path.read_text(encoding="utf-8")
        if (text := replaced(old, new)) != old:
            path.write_text(text, encoding="utf-8")


if __name__ == "__main__":
    main()
