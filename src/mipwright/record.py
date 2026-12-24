"""The run record of a file, found by the file's ``tracking_id``.

A file that was copied or renamed keeps its ID, and its record has the same one. Records written
before mipwright kept the ID have none. They can only be found by the file's name, which other
versions of the output have too, so such a match says what it is.
"""

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import xarray as xr

from mipwright.errors import MipwrightError

ID_START = "hdl:"
"""How every ``tracking_id`` begins; anything else is the path of a file."""


@dataclass(frozen=True)
class Found:
    """A record, the file it is in, and whether only the name of the output file matched."""

    path: Path
    record: dict[str, Any]
    by_name: bool = False


def find_record(wanted: str, folder: Path) -> Found:
    """The record of ``wanted``, a file or a ``tracking_id``, in ``folder``: ``<root>/records``
    with every version, or the folder of one version. Raises if none or more than one fits."""
    file = None if wanted.startswith(ID_START) else Path(wanted)
    own = wanted if file is None else tracking_id(file)
    records, damaged = _records(folder)
    if same := [Found(path, r) for path, r in records.items() if r.get("tracking_id") == own]:
        return _only(same, f"have the ID {own}")
    unnamed = [path for path, r in records.items() if "tracking_id" not in r]
    named = [path for path in records if file is not None and path.stem == file.stem]
    if old := [Found(path, records[path], by_name=True) for path in named if path in unnamed]:
        return _only(old, f"are for a file named {old[0].path.stem}.nc and have no ID")
    problems = [f"{path}: for a file of this name, but with another ID" for path in named]
    if unnamed:
        problems.append(
            f"{len(unnamed)} of {len(records)} records have no ID, because an older mipwright "
            "wrote them; they are only found by a file with its original name"
        )
    problems += [f"{path}: can't be read" for path in damaged]
    raise MipwrightError("edge", f"no record in {folder} has the ID {own}", tuple(problems))


def tracking_id(file: Path) -> str:
    """The ID in the global attributes of ``file``."""
    if not file.is_file():
        raise MipwrightError("edge", f"{file} is no file, and no ID ({ID_START}...) either")
    try:
        with xr.open_dataset(file, engine="netcdf4", decode_cf=False) as ds:
            own = ds.attrs.get("tracking_id")
    except (OSError, RuntimeError) as err:  # netCDF4 raises both for a damaged file
        raise MipwrightError("edge", f"{file} can't be read: {err}") from err
    if not isinstance(own, str) or not own:
        raise MipwrightError("edge", f"{file} has no tracking_id, so it is no CMIP7 file")
    return own


def _records(folder: Path) -> tuple[dict[Path, dict[str, Any]], list[Path]]:
    """Every record in ``folder`` and one level below by its path, and those that can't be read.
    The history of runs is there too, but has no records of files."""
    files = [
        path
        for path in sorted([*folder.glob("*.json"), *folder.glob("*/*.json")])
        if path.parent.name != "runs"
    ]
    if not files:
        raise MipwrightError("edge", f"{folder} has no records; expected <output root>/records")
    records, damaged = {}, []
    for path in files:
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
        except OSError, ValueError:
            record = None
        if isinstance(record, dict):
            records[path] = record
        else:
            damaged.append(path)
    return records, damaged


def _only(found: list[Found], what: str) -> Found:
    if len(found) == 1:
        return found[0]
    raise MipwrightError(
        "edge",
        f"{len(found)} records {what}; choose one version with --records <root>/records/<version>",
        tuple(str(one.path) for one in found),
    )
