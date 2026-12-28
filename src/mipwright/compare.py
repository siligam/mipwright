"""Which outputs differ between two versions, and by how much (ADR 0037).

A version is given by its records folder, ``<root>/records/<version>``: it lists the files, and each
record says how its file was made. Two files are compared if they have the same name. There is no
tolerance: equal means equal, and a person judges the size of a difference.

Files are read piece by piece, so a long run needs no more memory than a short one.
"""

import itertools
import json
import math
import os
import re
from collections import Counter
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Literal, get_args

import numpy as np
import xarray as xr

from mipwright.errors import MipwrightError, reported
from mipwright.provenance import changed_since
from mipwright.summary import Summary

State = Literal["same", "attributes", "different", "only in old", "only in new", "failed"]
STATES: tuple[State, ...] = get_args(State)

OWN = frozenset({"tracking_id", "creation_date"})
"""The global attributes that are never the same in two files."""

_TIME_RANGE = re.compile(r"_(\d+-\d+)$")


@dataclass(frozen=True)
class NumbersDiffer:
    """A variable with other values. ``largest`` is new minus old, at ``where``; None if no value
    that is there in both differs, or if they are text.

    >>> print(NumbersDiffer("tas", 3, 100, "K", largest=-0.5, where="time 1850-01-16 12:00"))
    tas: 3 of 100 values differ (3%), at most by -0.5 K (time 1850-01-16 12:00)
    >>> print(NumbersDiffer("tas", 2, 2, "K", now_missing=2))
    tas: 2 of 2 values differ (100%), 2 now missing
    """

    name: str
    differ: int
    values: int
    units: str = ""
    largest: float | None = None
    where: str = ""
    now_missing: int = 0
    no_longer_missing: int = 0

    def __str__(self) -> str:
        percent = f"{100 * self.differ / self.values:.3g}%"
        parts = [f"{self.name}: {self.differ} of {self.values} values differ ({percent})"]
        if self.largest is not None:
            size = f"at most by {self.largest:.3g} {self.units}".rstrip()
            parts.append(f"{size} ({self.where})" if self.where else size)
        if self.now_missing:
            parts.append(f"{self.now_missing} now missing")
        if self.no_longer_missing:
            parts.append(f"{self.no_longer_missing} no longer missing")
        return ", ".join(parts)

    def as_dict(self) -> dict[str, Any]:
        """As plain data. JSON has no infinite numbers, so they are text there."""
        infinite = self.largest is not None and not math.isfinite(self.largest)
        return asdict(self) | ({"largest": str(self.largest)} if infinite else {})


@dataclass(frozen=True)
class OutputComparison:
    """One file name in the two versions. ``structure``: variables, shapes and types that differ;
    ``made``: what the records say was done differently, for a file that isn't the same."""

    branded: str
    time: str
    state: State
    numbers: tuple[NumbersDiffer, ...] = ()
    structure: tuple[str, ...] = ()
    attributes: tuple[str, ...] = ()
    values: tuple[Summary | None, Summary | None] = (None, None)
    made: tuple[str, ...] = ()
    problems: tuple[str, ...] = ()

    def as_dict(self) -> dict[str, Any]:
        """The same as plain data, JSON-ready."""
        old, new = (s.as_dict() if s else None for s in self.values)
        return {
            "branded": self.branded,
            "time": self.time or None,
            "state": self.state,
            "numbers": [n.as_dict() for n in self.numbers],
            "structure": list(self.structure),
            "attributes": list(self.attributes),
            "values": {"old": old, "new": new},
            "made": list(self.made),
            "problems": list(self.problems),
        }

    def lines(self) -> list[str]:
        """What there is to say below its line in the report."""
        said = [*self.problems, *self.structure, *map(str, self.numbers)]
        old, new = self.values
        if old and new and (self.numbers or self.structure):
            said.append(f"mean: was {old.mean:.6g}, now {new.mean:.6g}")
        said += [f"attribute {a}" for a in self.attributes]
        return said + [f"made with {m}" for m in self.made]


@dataclass(frozen=True)
class Comparison:
    """Two versions, one entry per file name in either.

    >>> outputs = (
    ...     OutputComparison("a", "1850-1851", "same"),
    ...     OutputComparison("b", "", "attributes", attributes=("title: was 'x', now 'y'",)),
    ... )
    >>> print(Comparison("old/records/v1", "new/records/v2", outputs))
    old: old/records/v1
    new: new/records/v2
    1 of 2 the same, 1 attributes
    same         a  1850-1851
    attributes   b
      attribute title: was 'x', now 'y'
    """

    old: str
    new: str
    outputs: tuple[OutputComparison, ...]

    @property
    def ok(self) -> bool:
        """Whether every output is the same in both."""
        return all(o.state == "same" for o in self.outputs)

    def as_dict(self) -> dict[str, Any]:
        """The same report as plain data, JSON-ready."""
        return {
            "old": self.old,
            "new": self.new,
            "ok": self.ok,
            "outputs": [o.as_dict() for o in self.outputs],
        }

    def __str__(self) -> str:
        count = Counter(o.state for o in self.outputs)
        others = [f"{count[s]} {s}" for s in STATES[1:] if count[s]]
        same = f"{count['same']} of {len(self.outputs)} the same"
        lines = [f"old: {self.old}", f"new: {self.new}", ", ".join([same, *others])]
        for o in self.outputs:
            lines.append(f"{o.state:<11}  {o.branded}  {o.time}".rstrip())
            lines += [f"  {line}" for line in o.lines()]
        return "\n".join(lines)


def compare(
    old: Path,
    new: Path,
    only: Sequence[str] | None = None,
    progress: Callable[[str], None] = lambda _: None,
) -> Comparison:
    """Every file of two versions, each given by its records folder; writes nothing. ``only``:
    these branded names, on every grid or with ``@`` and the name of one."""
    old, new = (Path(os.path.abspath(folder)) for folder in (old, new))
    if old == new:
        raise MipwrightError("edge", f"{old} is given twice; compare needs two versions")
    before, after = _records(old), _records(new)
    records = {stem: after.get(stem) or before.get(stem) or {} for stem in before | after}
    asked = {stem: _names(stem, record) for stem, record in records.items()}
    grids = Counter(name for name, full in set(asked.values()) if full != name)
    if only:
        if unknown := sorted(set(only) - {n for both in asked.values() for n in both}):
            raise MipwrightError("edge", f"--only: in neither version: {', '.join(unknown)}")
        asked = {stem: both for stem, both in asked.items() if set(both) & set(only)}
    names = {stem: full if grids[name] > 1 else name for stem, (name, full) in asked.items()}
    outputs = []
    for stem, branded in sorted(names.items(), key=lambda item: (item[1], item[0])):
        time = found[1] if (found := _TIME_RANGE.search(stem)) else ""
        if stem not in after or stem not in before:
            state: State = "only in new" if stem in after else "only in old"
            outputs.append(OutputComparison(branded, time, state))
            continue
        progress(branded)
        try:
            files = _file(old, stem, before[stem]), _file(new, stem, after[stem])
            outputs.append(_one(branded, time, files, (before[stem], after[stem])))
        except Exception as err:  # the other outputs can still be compared
            outputs.append(OutputComparison(branded, time, "failed", problems=_problems(err)))
    return Comparison(str(old), str(new), tuple(outputs))


def _names(stem: str, record: Mapping[str, Any]) -> tuple[str, str]:
    """The output's branded name, alone and with its grid. Records before version 0.7.0
    don't say the grid."""
    name = str(record.get("branded", stem))
    return name, f"{name}@{record['grid']}" if "grid" in record else name


def _problems(err: Exception) -> tuple[str, ...]:
    if isinstance(err, OSError | RuntimeError):  # netCDF4 raises both for a damaged file
        return (f"can't be read: {err}",)
    return tuple(str(reported(err)).splitlines())


def _records(folder: Path) -> dict[str, dict[str, Any]]:
    """The records in ``folder`` by the name of their file; an empty one where it can't be read."""
    files = sorted(folder.glob("*.json"))
    if folder.parent.name != "records" or folder.name == "runs" or not files:
        raise MipwrightError(
            "edge",
            f"{folder} has no records of a version; expected <output root>/records/<version>",
        )
    found = {}
    for file in files:
        try:
            record = json.loads(file.read_text(encoding="utf-8"))
        except OSError, ValueError:
            record = None
        found[file.stem] = record if isinstance(record, dict) else {}
    return found


def _file(folder: Path, stem: str, record: Mapping[str, Any]) -> Path:
    """The file of a record, below the output root that ``folder`` is in. The record has the path
    it was written to: if the root was copied since, that is another file."""
    written = record.get("output")
    if not isinstance(written, str):
        raise MipwrightError("edge", f"{folder / stem}.json is no record that can be read")
    parts = Path(written).parts
    for start in range(1, len(parts)):
        if (file := folder.parent.parent.joinpath(*parts[start:])).is_file():
            return file
    raise MipwrightError("edge", f"{folder / stem}.json is there, but its file is gone")


def _one(
    branded: str,
    time: str,
    files: tuple[Path, Path],
    records: tuple[Mapping[str, Any], Mapping[str, Any]],
) -> OutputComparison:
    # As stored: a decoded file hides its fill value and its time units.
    opened = [xr.open_dataset(f, engine="netcdf4", decode_cf=False, cache=False) for f in files]
    with opened[0] as old, opened[1] as new:
        attributes = _changed(old.attrs, new.attrs, "", OWN)
        structure: list[str] = []
        numbers = []
        for name in sorted(map(str, old.variables.keys() | new.variables.keys())):
            if name not in new.variables or name not in old.variables:
                structure.append(f"{name}: only in the {'new' if name in new else 'old'} file")
                continue
            attributes += _changed(old[name].attrs, new[name].attrs, f"{name}:")
            if other := _other_structure(old[name], new[name]):
                structure += [f"{name}: {line}" for line in other]
            elif (differ := _numbers(old, new, name)) is not None:
                numbers.append(differ)
    if not (attributes or structure or numbers):
        return OutputComparison(branded, time, "same")
    before, after = (Summary.from_record(r.get("values")) for r in records)
    return OutputComparison(
        branded,
        time,
        "different" if structure or numbers else "attributes",
        numbers=tuple(numbers),
        structure=tuple(structure),
        attributes=tuple(attributes),
        values=(before, after),
        made=tuple(changed_since(*records)),
    )


def _changed(
    old: Mapping[Any, Any], new: Mapping[Any, Any], prefix: str, skip: frozenset[str] = frozenset()
) -> list[str]:
    """The attributes that differ, in value or in type."""
    found = []
    for name in sorted((old.keys() | new.keys()) - skip):
        if name not in new:
            found.append(f"{prefix}{name}: was {_plain(old[name])!r}, now nothing")
        elif name not in old:
            found.append(f"{prefix}{name}: was nothing, now {_plain(new[name])!r}")
        elif not _equal(old[name], new[name]):
            was, now = _plain(old[name]), _plain(new[name])
            if repr(was) == repr(now):  # 1.0 in single and in double precision
                was, now = (
                    f"{v} ({np.asarray(o[name]).dtype})" for v, o in ((was, old), (now, new))
                )
            found.append(f"{prefix}{name}: was {was!r}, now {now!r}")
    return found


def _plain(value: Any) -> Any:
    return value.tolist() if isinstance(value, np.ndarray | np.generic) else value


def _equal(old: Any, new: Any) -> bool:
    a, b = np.asarray(old), np.asarray(new)
    if a.dtype.kind in "fiu" or b.dtype.kind in "fiu":
        return a.dtype == b.dtype and np.array_equal(a, b, equal_nan=a.dtype.kind == "f")
    return np.array_equal(a, b)


def _other_structure(old: xr.DataArray, new: xr.DataArray) -> list[str]:
    """What keeps two variables from being compared value by value."""
    found = []
    if (was := dict(old.sizes)) != (now := dict(new.sizes)) or old.dims != new.dims:
        found.append(f"dimensions were {_shape(was)}, now {_shape(now)}")
    if old.dtype != new.dtype:
        found.append(f"type was {old.dtype}, now {new.dtype}")
    return found


def _shape(sizes: Mapping[Any, int]) -> str:
    return f"({', '.join(f'{d}: {n}' for d, n in sizes.items())})"


def _numbers(old: xr.Dataset, new: xr.Dataset, name: str) -> NumbersDiffer | None:
    """The values of one variable that differ; None if none does. Missing in both is equal."""
    differ = gone = back = 0
    largest: float | None = None
    place: tuple[int, ...] = ()
    fills = _fills(old[name]), _fills(new[name])
    for block in _blocks(old[name]):
        a, b = (np.asarray(ds.variables[name][block].values) for ds in (old, new))
        if fills[0] == fills[1] and np.array_equal(a, b):
            continue
        # one step at a time: a chunk can have gigabytes, and what follows needs several copies
        steps = range(len(a)) if a.ndim > 1 else [slice(None)]
        for step in steps:
            x, y = np.atleast_1d(a[step] if a.ndim else a), np.atleast_1d(b[step] if b.ndim else b)
            no_x, no_y = _missing(x, fills[0]), _missing(y, fills[1])
            other = (x != y) & ~(no_x & no_y) | (no_x != no_y)
            if not other.any():
                continue
            differ += int(other.sum())
            gone += int((no_y & ~no_x).sum())
            back += int((no_x & ~no_y).sum())
            both = other & ~no_x & ~no_y
            if x.dtype.kind not in "fiu" or not both.any():
                continue
            by = y[both].astype("float64") - x[both].astype("float64")
            most = int(np.argmax(np.abs(by)))
            if largest is None or abs(by[most]) > abs(largest):
                largest = float(by[most])
                inner = tuple(int(i[most]) for i in np.nonzero(both))
                at = (step, *inner) if isinstance(step, int) else inner
                place = tuple(s.start + i for s, i in zip(block, at, strict=False))
    if not differ:
        return None
    where = named_place(new, name, place) if largest is not None else ""
    units = str(new[name].attrs.get("units", ""))
    return NumbersDiffer(name, differ, old[name].size, units, largest, where, gone, back)


def _fills(var: xr.DataArray) -> tuple[Any, ...]:
    """The values that stand for a missing one, NaN aside."""
    given = (var.attrs.get(key) for key in ("_FillValue", "missing_value"))
    found = {v for g in given if g is not None for v in np.atleast_1d(g).tolist()}
    return tuple(sorted(v for v in found if v == v))


def _missing(values: np.ndarray, fills: tuple[Any, ...]) -> np.ndarray:
    if values.dtype.kind not in "fiu":
        return np.zeros(values.shape, dtype=bool)
    missing = np.isnan(values)
    for fill in fills:
        missing |= values == values.dtype.type(fill)
    return missing


def _blocks(var: xr.DataArray) -> Iterator[tuple[slice, ...]]:
    """The variable's chunks in the file, so that none is read and unpacked twice."""
    sizes = var.encoding.get("chunksizes") or var.shape
    along = (
        [slice(i, min(i + n, size)) for i in range(0, size, n)]
        for size, n in zip(var.shape, sizes, strict=True)
    )
    return itertools.product(*along)


def names_along(ds: xr.Dataset, dim: str) -> list[str]:
    """The names a file has for the places along a dimension without numbers, such as land use
    types; none for any other dimension."""
    if dim in ds.variables:
        return []
    for name in sorted(map(str, ds.variables)):
        text = ds[name]
        if text.dtype.kind == "S" and text.dims[:1] == (dim,):
            rows = text.values.reshape(text.sizes[dim], -1)
            return [b"".join(r.tolist()).decode("ascii", "replace").strip("\0 ") for r in rows]
    return []


def named_place(ds: xr.Dataset, name: str, place: tuple[int, ...]) -> str:
    """A place in a variable by its coordinates, else by its number along the dimension."""
    said = []
    for dim, i in zip(ds[name].dims, place, strict=False):
        value: Any = i
        if dim in ds.variables and ds[dim].dtype.kind in "fiu":
            value = f"{ds[dim].values[i]:g}"
            if " since " in str(ds[dim].attrs.get("units", "")):
                one = xr.decode_cf(ds[[dim]].isel({dim: [i]}), decode_coords=False)
                value = one[dim].dt.strftime("%Y-%m-%d %H:%M").item()
        elif names := names_along(ds, str(dim)):
            value = names[i]
        said.append(f"{dim} {value}")
    return ", ".join(said)
