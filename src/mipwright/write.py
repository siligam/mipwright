"""Writing finished output: identity, global attributes, CMIP7 paths, and a checked, atomic write.

``write`` puts the file under a temporary name next to its final one, reads it back, runs every
check of the spec again plus esgvoc's global-attribute validation on what was written, and only
then renames it. A file that fails is removed and the error lists every problem.

>>> ident = Identity.from_mapping({
...     "activity_id": "CMIP", "institution_id": "AWI", "source_id": "AWI-ESM3-5-2-cc-LR",
...     "experiment_id": "esm-hist", "variant_label": "r1i1p1f1",
...     "license_id": "CC-BY-4.0",
...     "parent": {"variant_label": "r1i1p1f1", "time_units": "days since 1850-01-01",
...                "branch_time_in_parent": 0, "branch_time_in_child": 0},
... })
>>> ident.parent.experiment_id
'esm-piControl'
"""

import errno
import math
import os
import re
import uuid
from collections.abc import Callable, Mapping, Sequence
from contextlib import suppress
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from itertools import pairwise
from math import isfinite
from pathlib import Path
from typing import Any

import dask
import numpy as np
import pandas as pd
import xarray as xr

from mipwright.errors import MipwrightError
from mipwright.finish import check
from mipwright.kinds import AxisKind
from mipwright.spec import VariableSpec, tables, vocab

MIP_ERA = "CMIP7"
TRACKING_PREFIX = "hdl:21.14107/"
COMPLEVEL = 1
MIN_CHUNK_BYTES = 4 * 1024 * 1024
MAX_CHUNKS = 64
"""Chunks per variable that netCDF-4 indexes in one node, before the data (FILE004a)."""
MAX_CHUNK_BYTES = 2**32 - 1
"""The largest chunk netCDF-4 stores, uncompressed."""
MAX_FILE_BYTES = 8 * 10**9
"""An output with more, uncompressed, is written as several files (``split``): in 64 chunks of about
125 MB, which is what a reader unpacks to get one time step (ADR 0040)."""
YEARS_PER_FILE = (100, 50, 20, 10, 5, 2, 1)
# Dates of a written file, read back: numpy's usual nanoseconds end in the year 2262.
_DATES = xr.coders.CFDatetimeCoder(time_unit="us")
_NO_HARD_LINKS = {errno.EPERM, errno.ENOTSUP, errno.EOPNOTSUPP, errno.ENOSYS}
# The vocabulary's pattern, in its parts: an initialization may be a year and month (i196011a).
# ASCII digits only and no line end, because the label is part of the folder and file names.
_VARIANT = re.compile(r"(r[0-9]+)(i(?:[0-9]{6}[abcde]?|[0-9]+))(p[0-9]+)(f[0-9]+)")
_MINUTE = "{:04d}{:02d}{:02d}{:02d}{:02d}"
_TIME_RANGE = {
    "yr": "{:04d}",
    "mon": "{:04d}{:02d}",
    "day": "{:04d}{:02d}{:02d}",
    "6hr": _MINUTE,
    "3hr": _MINUTE,
    "1hr": _MINUTE,
}


_FILE_RANGE = re.compile(r"(?P<output>.+)_(?P<first>\d+)-(?P<last>\d+)\.nc")
"""A file name with its time range: both ends have the same digits for one frequency, so they
compare as text."""


@dataclass(frozen=True)
class Parent:
    """The parent run. ``activity_id``, ``experiment_id`` and ``mip_era`` come from the
    vocabulary (the experiment's parent), the rest from the run file."""

    activity_id: str
    experiment_id: str
    mip_era: str
    source_id: str
    variant_label: str
    time_units: str
    branch_time_in_parent: float
    branch_time_in_child: float


@dataclass(frozen=True)
class Identity:
    """Who made the data and in which run: the same for every file of a run."""

    activity_id: str
    institution_id: str
    source_id: str
    experiment_id: str
    variant_label: str
    license_id: str
    parent: Parent | None = None

    @classmethod
    def from_mapping(cls, data: Mapping[str, Any]) -> Identity:
        """From the run file's ``identity`` section; every problem at once, checked against the
        CMIP7 vocabularies."""
        fields = (
            "activity_id",
            "institution_id",
            "source_id",
            "experiment_id",
            "variant_label",
            "license_id",
        )
        collections = (
            "activity",
            "institution",
            "source",
            "experiment",
            "variant_label",
            "license",
        )
        problems = [
            f"identity.{k}: unknown key"
            for k in sorted(data, key=str)
            if k not in (*fields, "parent", "nominal_resolution")
        ]
        if "nominal_resolution" in data:
            problems.append(
                "identity.nominal_resolution: belongs to each grid; say it in the model "
                "description (grids.<name>.nominal_resolution) and remove it here"
            )
        got: dict[str, str] = {}
        for key, collection in zip(fields, collections, strict=True):
            if key not in data:
                problems.append(f"identity.{key}: missing")
                continue
            got[key] = str(data[key])
            if collection == "variant_label":
                if not _VARIANT.fullmatch(got[key]):
                    problems.append(f"identity.{key}: {got[key]!r} is not r<n>i<n>p<n>f<n>")
            else:
                problems += vocab.check(collection, got[key], f"identity.{key}")
        if "activity_id" in got and "experiment_id" in got:
            activity = vocab.activity(got["experiment_id"])
            known = got["activity_id"] in vocab.terms("activity")
            if known and activity is not None and got["activity_id"] != activity:
                problems.append(
                    f"identity.activity_id: {got['experiment_id']} belongs to {activity}, "
                    f"not {got['activity_id']}"
                )
        parent = None
        expected = vocab.parent(got["experiment_id"]) if "experiment_id" in got else None
        given = data.get("parent")
        experiments = vocab.terms("experiment")
        if expected is not None and not isinstance(given, Mapping):
            problems.append(
                f"identity.parent: {got['experiment_id']} has a parent "
                f"({expected[1]}); describe the branch"
            )
        elif expected is None and given is not None and got.get("experiment_id") in experiments:
            problems.append(
                f"identity.parent: {got['experiment_id']} has no parent in CMIP7; remove it"
            )
        elif expected is not None and isinstance(given, Mapping):
            need = ("variant_label", "time_units", "branch_time_in_parent", "branch_time_in_child")
            problems += [f"identity.parent.{k}: missing" for k in need if k not in given]
            problems += _parent_problems(given, (*need, "source_id"))
            if not problems:
                parent = Parent(
                    activity_id=expected[0],
                    experiment_id=expected[1],
                    mip_era=expected[2],
                    source_id=str(given.get("source_id", got.get("source_id", ""))),
                    variant_label=str(given["variant_label"]),
                    time_units=str(given["time_units"]),
                    branch_time_in_parent=float(given["branch_time_in_parent"]),
                    branch_time_in_child=float(given["branch_time_in_child"]),
                )
        if problems:
            raise MipwrightError("edge", "run identity: problems", tuple(problems))
        return cls(**got, parent=parent)


def _parent_problems(given: Mapping[str, Any], known: Sequence[str]) -> list[str]:
    """What is wrong with the values under ``identity.parent``."""
    where = "identity.parent"
    problems = [f"{where}.{k}: unknown key" for k in sorted(given, key=str) if k not in known]
    if "source_id" in given:
        problems += vocab.check("source", str(given["source_id"]), f"{where}.source_id")
    for key, attribute, like in (
        ("variant_label", "parent_variant_label", "r<n>i<n>p<n>f<n>"),
        ("time_units", "parent_time_units", "like days since 1850-01-01"),
    ):
        if key not in given:
            continue
        value = str(given[key])
        fits = vocab.fits(attribute, value)
        if key == "variant_label":  # the vocabulary's pattern lets a line end through
            fits = fits and _VARIANT.fullmatch(value) is not None
        if not fits:
            problems.append(f"{where}.{key}: {given[key]!r} is not {like}")
    for key in ("branch_time_in_parent", "branch_time_in_child"):
        value = given.get(key, 0)
        if isinstance(value, bool) or not isinstance(value, int | float) or not isfinite(value):
            problems.append(f"{where}.{key}: {value!r} is not a number")
    return problems


@dataclass(frozen=True)
class GridIdentity:
    """What the files say about the grid: its CMIP7 label, the class of its cells' size
    (``100 km``) and, optionally, a description."""

    label: str
    nominal_resolution: str
    description: str | None = None


ONE_CELL = {
    "glb": "g010",
    "nh": "g011",
    "sh": "g012",
    "30S-90S": "g015",
    "grl": "g016",
    "ata": "g017",
}
"""The grids with one cell, by region: the official checker asks for these (ADR 0050)."""


def output_label(spec: VariableSpec, label: str) -> str:
    """The grid label of an output made on the grid ``label``: the same, unless the output is one
    number for its region (``hm`` in its branded name), which has a label of its own (ADR 0050)."""
    parts = _parts(spec)
    return ONE_CELL.get(parts["region"], label) if parts["horizontal"] == "hm" else label


def time_range(ds: xr.Dataset, frequency: str) -> str | None:
    """``185001-185112`` for monthly data, ``18500101-18500131`` daily, ``1850-1851`` yearly,
    ``185001010030-185001312330`` for 1hr, 3hr and 6hr: the first and last time stamp, to the
    nearest minute. None for fixed fields (``fx``, no time), whose file names have no time range."""
    if "time" not in ds.dims:
        if frequency != "fx":
            raise MipwrightError("edge", f"no time in the data, but frequency {frequency!r}")
        return None
    if frequency not in _TIME_RANGE:
        raise MipwrightError("edge", f"no file time range for frequency {frequency!r}")
    values = _named_times(ds["time"][[0, -1]], frequency).values
    ends = (pd.Timestamp(t) if isinstance(t, np.datetime64) else t for t in values)
    fmt = _TIME_RANGE[frequency]
    return "-".join(fmt.format(t.year, t.month, t.day, t.hour, t.minute) for t in ends)


def _named_times(time: xr.DataArray, frequency: str) -> xr.DataArray:
    """The time stamps as file names give them. The names of the finer frequencies cut at the
    minute, so half a minute more rounds."""
    if _TIME_RANGE[frequency] != _MINUTE:
        return time
    numpys = np.issubdtype(time.dtype, np.datetime64)
    half: Any = np.timedelta64(30, "s") if numpys else timedelta(seconds=30)
    return time.copy(data=time.values + half)


def split(ds: xr.Dataset, name: str, frequency: str) -> list[xr.Dataset]:
    """The finished ``ds`` in the pieces that become a file each (ADR 0040): whole if variable
    ``name`` has at most ``MAX_FILE_BYTES``, else in the longest blocks of ``YEARS_PER_FILE`` that
    do. Blocks are cut where the calendar has them, 1850-1859 and 1860-1869, so the first and the
    last can be shorter. A single year stays whole, whatever its size. Raises if a piece can't be
    written (``time_range``, ``chunks``)."""
    pieces = [ds]
    time_range(ds, frequency)  # a frequency without file names is refused here
    var = ds[name]
    if "time" in ds.dims and var.size * var.dtype.itemsize > MAX_FILE_BYTES:
        step = var.size // ds.sizes["time"] * var.dtype.itemsize
        years = _named_times(ds["time"], frequency).dt.year.values
        pieces = [ds.isel(time=slice(*ends)) for ends in pairwise(_cuts(years, step))]
    for piece in pieces:
        chunks(piece[name].shape, var.dtype.itemsize)
    return pieces


def _cuts(years: np.ndarray, step: int) -> list[int]:
    """Where ``split`` cuts an output with a time step of ``step`` bytes in each of ``years``: the
    index each file starts at, and the end.

    >>> _cuts(np.array([1858, 1859, 1860]), MAX_FILE_BYTES // 3), _cuts(np.array([1859, 1860]), 1)
    ([0, 3], [0, 2])
    >>> _cuts(np.array([1858, 1859, 1860]), MAX_FILE_BYTES // 2)
    [0, 2, 3]
    """
    cuts = [0, len(years)]
    if len(years) * step > MAX_FILE_BYTES:
        for block in YEARS_PER_FILE:
            cuts = [0, *(np.flatnonzero(np.diff(years // block)) + 1).tolist(), len(years)]
            if max(np.diff(cuts)) * step <= MAX_FILE_BYTES:
                break
    return cuts


def cut_as_one_run(files: Sequence[Path], name: str, frequency: str) -> bool:
    """Whether one run over the time of all ``files``, in the order of time, would write variable
    ``name`` to files with the same time steps. Opens them, but reads only their time."""
    years, ends, step = [], [0], 0
    for file in files:
        with xr.open_dataset(
            file, engine="netcdf4", decode_times=_DATES, mask_and_scale=False
        ) as ds:
            var = ds[name]
            step = var.size // ds.sizes["time"] * var.dtype.itemsize
            years.append(_named_times(ds["time"], frequency).dt.year.values)
        ends.append(ends[-1] + len(years[-1]))
    return _cuts(np.concatenate(years), step) == ends


def _parts(spec: VariableSpec) -> dict[str, str]:
    """The pieces of a branded name:
    ``realm.variable.temporal-vertical-horizontal-area.frequency.region``."""
    realm, _out, branding, _frequency, region = spec.name.split(".")
    temporal, vertical, horizontal, area = branding.split("-")
    return {
        "realm": realm,
        "branding": branding,
        "temporal": temporal,
        "vertical": vertical,
        "horizontal": horizontal,
        "area": area,
        "region": region,
    }


def global_attributes(
    spec: VariableSpec,
    identity: Identity,
    grid: GridIdentity,
    *,
    tracking_id: str,
    creation_date: datetime,
) -> dict[str, str | float]:
    """The global attributes of one output file."""
    parts = _parts(spec)
    match = _VARIANT.fullmatch(identity.variant_label)
    assert match is not None  # Identity checked it
    r, i, p, f = match.groups()
    header = tables.header(parts["realm"])
    attrs: dict[str, str | float] = {
        "Conventions": header["Conventions"],
        "activity_id": identity.activity_id,
        "area_label": parts["area"],
        "branded_variable": f"{spec.out_name}_{parts['branding']}",
        "branding_suffix": parts["branding"],
        "creation_date": creation_date.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "data_specs_version": vocab.single("data_specs_version"),
        "drs_specs": vocab.single("drs_specs"),
        "experiment_id": identity.experiment_id,
        "forcing_index": f,
        "frequency": spec.frequency,
        "grid_label": grid.label,
        "horizontal_label": parts["horizontal"],
        "initialization_index": i,
        "institution_id": identity.institution_id,
        "license_id": identity.license_id,
        "mip_era": MIP_ERA,
        "nominal_resolution": grid.nominal_resolution,
        "physics_index": p,
        "product": header["product"],
        "realization_index": r,
        "realm": spec.realm or parts["realm"],
        "region": parts["region"],
        "source_id": identity.source_id,
        "temporal_label": parts["temporal"],
        "tracking_id": tracking_id,
        "variable_id": spec.out_name,
        "variant_label": identity.variant_label,
        "vertical_label": parts["vertical"],
    }
    if identity.parent is not None:
        p_ = identity.parent
        attrs |= {
            "branch_time_in_child": p_.branch_time_in_child,
            "branch_time_in_parent": p_.branch_time_in_parent,
            "parent_activity_id": p_.activity_id,
            "parent_experiment_id": p_.experiment_id,
            "parent_mip_era": p_.mip_era,
            "parent_source_id": p_.source_id,
            "parent_time_units": p_.time_units,
            "parent_variant_label": p_.variant_label,
        }
    if grid.description:
        attrs["grid"] = grid.description
    if spec.cell_measures:
        # CF: variables named in cell_measures that are not in this file (areacella is
        # published once per grid, not with every variable).
        attrs["external_variables"] = " ".join(spec.cell_measures.split()[1::2])
    return attrs


def path(
    spec: VariableSpec,
    identity: Identity,
    grid: GridIdentity,
    *,
    time_range: str | None,
    version: str,
) -> Path:
    """Directory and file name by the CMIP7 DRS; ``version`` like ``v20261220``."""
    parts = _parts(spec)
    mapping = {
        "drs_specs": vocab.single("drs_specs"),
        "mip_era": MIP_ERA,
        "activity": identity.activity_id,
        "institution": identity.institution_id,
        "source": identity.source_id,
        "experiment": identity.experiment_id,
        "variant_label": identity.variant_label,
        "region": parts["region"],
        "frequency": spec.frequency,
        "variable": spec.out_name,
        "branding_suffix": parts["branding"],
        "grid_label": grid.label,
        "directory_date": version,
    }
    directory = vocab.drs("directory", mapping)
    name = vocab.drs("file_name", mapping | ({"time_range": time_range} if time_range else {}))
    return Path(directory) / name


def chunks(shape: tuple[int, ...], itemsize: int) -> tuple[int, ...]:
    """Whole time steps per chunk, at least ``MIN_CHUNK_BYTES`` uncompressed (or all of them),
    and at most ``MAX_CHUNKS`` chunks.

    CMIP7's internal packing rules (official checker): a chunk of at least 4 MiB (FILE004d), and
    the chunk index before the data (FILE004a). netCDF-4's index node holds 64 chunks; the 65th
    adds a node after data already written, so more chunks fragment the index (365 daily steps of
    CORE3 siconc in chunks of 5: 73 chunks, FILE004a failed; Levante 2026-12-20). Netcdf's
    default chunking with compression also made writes slow (Levante 2026-12-14).

    So chunks grow with a long run. One past ``MAX_CHUNK_BYTES`` is refused here, before anything
    is computed: netCDF would only say "Bad chunk sizes".

    >>> chunks((24, 192, 400), 4)  # 300 KB per step
    (14, 192, 400)
    >>> chunks((12, 192, 400), 4)  # fewer steps than a chunk needs: one chunk
    (12, 192, 400)
    >>> chunks((365, 220509), 4)  # 882 KB per step: 5 steps would make 73 chunks
    (6, 220509)
    >>> chunks((8760, 47, 220509), 4)  # a year of hours, 41 MB per step
    Traceback (most recent call last):
    ...
    mipwright.errors.MipwrightError: [edge] 8760 time steps are too many for one file: ...
    """
    step = math.prod(shape[1:]) * itemsize
    if step > MAX_CHUNK_BYTES:
        raise MipwrightError(
            "edge",
            f"one time step has {step / 1e9:.1f} GB, and netCDF stores at most "
            f"{MAX_CHUNK_BYTES / 1e9:.1f} GB in one piece; mipwright keeps a time step in one "
            "piece, so it can't write this output",
        )
    steps = max(1, math.ceil(MIN_CHUNK_BYTES / step), math.ceil(shape[0] / MAX_CHUNKS))
    if steps * step > MAX_CHUNK_BYTES:
        raise MipwrightError(
            "edge",
            f"{shape[0]} time steps are too many for one file: in at most {MAX_CHUNKS} chunks, "
            f"each would be {steps * step / 1e9:.1f} GB, and netCDF stores at most "
            f"{MAX_CHUNK_BYTES / 1e9:.1f} GB; at most {MAX_CHUNK_BYTES // step * MAX_CHUNKS} steps "
            "fit. A year is not split over files: write it in parts, with input.months in "
            "several run files",
        )
    return (min(shape[0], steps), *shape[1:])


def new_tracking_id() -> str:
    """An ID for one file, as CMIP7 wants it: a Handle nobody else has."""
    return TRACKING_PREFIX + str(uuid.uuid4())


def write(
    ds: xr.Dataset,
    spec: VariableSpec,
    identity: Identity,
    grid: GridIdentity,
    kinds: Mapping[str, AxisKind],
    *,
    root: Path,
    version: str,
    overwrite: bool = False,
    now: datetime | None = None,
    tracking_id: str | None = None,
    watch: Callable[[xr.DataArray], xr.DataArray] | None = None,
) -> Path:
    """Write finished ``ds`` under ``root``; returns the file's path. Checked after writing.
    ``tracking_id``: the file's ID, for a caller that keeps it (default: a new one).
    ``watch`` gets the variable as it goes into the file and gives it back unchanged
    (``mipwright.summary``)."""
    target = Path(root) / path(
        spec, identity, grid, time_range=time_range(ds, spec.frequency), version=version
    )
    require_free(target, overwrite=overwrite)
    if wrong := vocab.check("nominal_resolution", grid.nominal_resolution, f"grid {grid.label}"):
        raise MipwrightError("edge", wrong[0])  # before anything is computed
    out = ds.copy()
    out.attrs = global_attributes(
        spec,
        identity,
        grid,
        tracking_id=tracking_id or new_tracking_id(),
        creation_date=now or datetime.now(UTC),
    )
    var = out[spec.out_name]
    var.encoding |= {
        "zlib": True,
        "complevel": COMPLEVEL,
        "shuffle": True,
        "chunksizes": chunks(var.shape, var.dtype.itemsize),
    }
    if var.chunks is not None:  # dask: write each file chunk once, in one piece
        out[spec.out_name] = var.chunk(dict(zip(var.dims, var.encoding["chunksizes"], strict=True)))
    for term in spec.term_fields:  # a second variable in chunks would break FILE004a (_to_netcdf)
        out[term.out_name].encoding["contiguous"] = True
    if watch is not None:
        out[spec.out_name] = watch(out[spec.out_name])
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
    except OSError as err:
        raise MipwrightError("edge", f"can't make the output folder: {err}") from err
    temporary = target.with_name(f".{target.name}.{uuid.uuid4().hex}.tmp")
    placed = False
    try:
        _to_netcdf(out, spec.out_name, temporary)
        problems = file_problems(temporary, spec, kinds)
        if problems:
            raise MipwrightError(
                "edge", f"{target.name}: the written file fails its checks", tuple(problems)
            )
        if found := overlapping(target):  # another run may have written one since the first look
            raise _overlaps(target, found)
        _place(temporary, target, overwrite=overwrite)
        placed = True
        _discard(temporary)
    except BaseException as err:  # an interrupt too: the caller gets no path to keep a record of
        if placed:
            target.unlink(missing_ok=True)
        _discard(temporary)
        if not isinstance(err, OSError | RuntimeError):
            raise
        if (failed := _write_error(err, temporary, target)) is None:
            raise
        raise failed from err
    return target


def _discard(temporary: Path) -> None:
    """Remove the temporary file if it can be: a hidden file left behind is no reason to fail an
    output that is in place, or to hide why one failed."""
    with suppress(OSError):
        temporary.unlink(missing_ok=True)


def require_free(target: Path, *, overwrite: bool = False) -> None:
    """Refuse a ``target`` that is there, or whose time other files of the output have."""
    if target.exists() and not overwrite:
        raise _exists(target)
    if found := overlapping(target):
        raise _overlaps(target, found)


def _exists(target: Path) -> MipwrightError:
    return MipwrightError("edge", f"{target} exists; refusing to overwrite it")


def changed_attributes(
    file: Path, spec: VariableSpec, identity: Identity, grid: GridIdentity
) -> list[str]:
    """What the written ``file`` says about itself that ``write`` would now say otherwise, apart
    from its own id and date."""
    now = global_attributes(
        spec, identity, grid, tracking_id=TRACKING_PREFIX, creation_date=datetime.now(UTC)
    )
    with xr.open_dataset(file, engine="netcdf4", decode_times=False) as ds:
        then = {k: v.item() if isinstance(v, np.generic) else v for k, v in ds.attrs.items()}
        return [
            f"{name}: was {then.get(name)!r}, now {now.get(name)!r}"
            for name in sorted((now.keys() | then.keys()) - {"tracking_id", "creation_date"})
            if name not in now or name not in then or now[name] != then[name]
        ]


def overlapping(target: Path) -> list[Path]:
    """The files of the same output next to ``target`` that have some of its time range under
    another name: 185001-185112 is part of 185001-186012. Names say it, so none is opened."""
    if (own := _FILE_RANGE.fullmatch(target.name)) is None or not target.parent.is_dir():
        return []  # a fixed field has no time range
    found = []
    for file in sorted(target.parent.iterdir()):
        other = _FILE_RANGE.fullmatch(file.name)
        if (
            other is not None
            and file.name != target.name
            and other["output"] == own["output"]
            and other["first"] <= own["last"]
            and own["first"] <= other["last"]
        ):
            found.append(file)
    return found


def time_ranges(unranged: Path) -> dict[Path, tuple[str, str]]:
    """The files there are of one output, each with the time range in its name. ``unranged``: the
    output's ``path`` with no ``time_range``."""
    if not unranged.parent.is_dir():
        return {}
    return {
        file: (named["first"], named["last"])
        for file in sorted(unranged.parent.iterdir())
        if (named := _FILE_RANGE.fullmatch(file.name)) and named["output"] == unranged.stem
    }


def years_in_name(file: Path) -> tuple[int, int] | None:
    """The first and the last year in a file's name; None for a fixed field.

    >>> years_in_name(Path("tas_tavg-h2m-hxy-u_mon_glb_g1_M_hist_r1i1p1f1_185001-185912.nc"))
    (1850, 1859)
    """
    named = _FILE_RANGE.fullmatch(file.name)
    return (int(named["first"][:4]), int(named["last"][:4])) if named else None


def _overlaps(target: Path, found: Sequence[Path]) -> MipwrightError:
    return MipwrightError(
        "edge",
        f"{target} covers time that other files of this output already have; remove them, or "
        "write a new version",
        tuple(file.name for file in found),
    )


def _place(temporary: Path, target: Path, *, overwrite: bool) -> None:
    """Give the checked file its name in one step. Without ``overwrite`` this fails when the name
    is taken: another run may have written the same output since the first look."""
    if overwrite:
        os.replace(temporary, target)
        return
    try:
        os.link(temporary, target)
    except FileExistsError:
        raise _exists(target) from None
    except OSError as err:
        if err.errno not in _NO_HARD_LINKS:
            raise
        try:  # a file system without hard links: take the name first, then fill it
            target.touch(exist_ok=False)
        except FileExistsError:
            raise _exists(target) from None
        try:
            os.replace(temporary, target)
        except BaseException:  # an empty file must not keep the name
            target.unlink(missing_ok=True)
            raise


def _write_error(err: Exception, temporary: Path, target: Path) -> MipwrightError | None:
    """What a failed write means, or None when it is not the output's. Lazy inputs are read while
    the output is written, and netCDF says ``HDF error`` for a full disk and for a damaged input
    alike, so that one names both."""
    if isinstance(err, OSError):
        named = {
            os.path.abspath(os.fsdecode(f))
            for f in (err.filename, err.filename2)
            if isinstance(f, str | bytes)
        }
        ours = {os.path.abspath(f) for f in (temporary, target)}  # xarray opens it without ".."
        if named & ours or err.errno in (errno.ENOSPC, errno.EDQUOT):
            return MipwrightError("edge", f"can't write {target}: {err}")
        if named:
            return None
    if not str(err).startswith("NetCDF: ") and "[Errno -" not in str(err):
        return None
    return MipwrightError(
        "edge",
        f"can't write {target}: {err}; either the output can't be stored (disk full, quota?) or "
        "an input file is damaged",
    )


def _to_netcdf(ds: xr.Dataset, name: str, file: Path) -> None:
    """Write ``ds``; a dask variable ``name`` goes first, on its own.

    xarray writes dask data after every other variable. By then HDF5 has freed space early in
    the file, and a chunk that compresses well (a field of missing values) lands there, before
    the variable's chunk index: the official checker's FILE004a (consolidated metadata) fails.
    Writing the data first leaves no such space. No other variable may have chunks: its index
    would come after this one's data. So a field in the formula of the levels (``ps``) is stored
    in one piece, uncompressed (ADR 0056).

    dask computes one chunk at a time (synchronous scheduler): netCDF writes are serialised by a
    lock anyway, and with threads every chunk is computed at once and waits for the lock. On
    Levante 10 years of CORE3 dissic peaked at 16.7 GB with threads, 1.3 GB synchronous, in the
    same time (2026-12-20).
    """
    if ds[name].chunks is None:
        ds.to_netcdf(file, engine="netcdf4", format="NETCDF4")
        return
    alone = ds[[name]].drop_vars(list(ds[[name]].coords))
    alone.attrs = {}
    with dask.config.set(scheduler="synchronous"):
        alone.to_netcdf(file, engine="netcdf4", format="NETCDF4")
        # The rest as plain variables: else xarray lists the coordinates in a global attribute
        # (the data variable has its own ``coordinates`` already).
        rest = ds.drop_vars(name).reset_coords()
        rest.to_netcdf(file, mode="a", engine="netcdf4", format="NETCDF4")


def file_problems(file: Path, spec: VariableSpec, kinds: Mapping[str, AxisKind]) -> list[str]:
    """Every check of ``spec`` and esgvoc's attribute validation on a written file."""
    with xr.open_dataset(file, engine="netcdf4", decode_times=_DATES) as ds:
        found = [
            f"{r.name}: {m}"
            for r in check(ds, spec, kinds)
            if r.status == "fail"
            for m in r.messages
        ]
        var = ds[spec.out_name]
        sizes = tuple(var.encoding.get("chunksizes") or ())
        if sizes and sizes != var.shape and math.prod(sizes) * var.dtype.itemsize < MIN_CHUNK_BYTES:
            found.append(
                f"file.chunks: {spec.out_name} chunks {sizes} are under {MIN_CHUNK_BYTES} B "
                "and not the whole variable"
            )
        found += [f"global attributes: {p}" for p in vocab.attribute_problems(ds.attrs)]
    return found
