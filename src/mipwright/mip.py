"""The MIP profile: the only place that knows the MIP era (CMIP7, and one day CMIP8; ADR 0061).

Everything an era decides is behind ``MipProfile``: what an output is called and what is asked for
in it, which experiments and models there are, how files are named and what they say about
themselves.
The core asks the profile in use (``active``). A profile is a plugin, registered by its era's name
under the entry point group ``mipwright.mips``. A process uses one, because a run file is for
one era.

>>> active().era
'cmip7'
>>> active().parse("atmos.tas.tavg-h2m-hxy-u.mon.glb").variable
'tas'
"""

import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from math import isfinite
from pathlib import Path
from typing import Any, Protocol

from mipwright import plugins
from mipwright.errors import MipwrightError
from mipwright.spec import OutputName, TableSet, VariableSpec
from mipwright.spec.compile import Claim, compile_entry

DEFAULT = "cmip7"
"""The era of a run file that doesn't say (``cmip.era``)."""
# An initialization may be a year and month (i196011a). ASCII digits only and no line end, because
# the label is part of the folder and file names.
VARIANT = re.compile(r"(r[0-9]+)(i(?:[0-9]{6}[abcde]?|[0-9]+))(p[0-9]+)(f[0-9]+)")


class Vocabulary(Protocol):
    """What an era's vocabulary has to answer. ``mips.cmip7.vocab`` does it with esgvoc."""

    def terms(self, collection: str) -> Mapping[str, Any]: ...
    def check(self, collection: str, value: str, field: str) -> list[str]: ...
    def activity(self, experiment: str) -> str | None: ...
    def parent(self, experiment: str) -> tuple[str, str, str] | None: ...
    def years(self, experiment: str) -> tuple[int | None, int | None]: ...
    def fits(self, name: str, value: str) -> bool: ...


class MipProfile(Protocol):
    """What an era provides."""

    era: str
    vocabulary: Vocabulary
    tables: TableSet
    tracking_prefix: str

    def parse(self, output: str) -> OutputName:
        """An output's name taken apart; a ``[spec]`` error if it isn't one."""
        ...

    def entry(self, name: OutputName) -> Mapping[str, Any]:
        """The table's entry for an output, in CMOR's words, with ``dimensions`` as a list."""
        ...

    def described(self, name: OutputName) -> tuple[str, ...]:
        """Without a description: the outputs of the same variable that have one."""
        ...

    def identity(self, data: Mapping[str, Any]) -> Identity: ...
    def cells(self, label: str) -> int | None:
        """How many cells the grid label is registered with, if the era says it."""
        ...

    def grids(self, cells: int | None = None) -> list[tuple[str, int | None, str, str]]:
        """The registered grids, or those with that many cells: label, cells,
        region and description."""
        ...

    def output_label(self, output: str, label: str) -> str:
        """The label of the grid that ``output`` is on when it is made on the grid ``label``."""
        ...

    def global_attributes(
        self,
        spec: VariableSpec,
        identity: Identity,
        grid: GridIdentity,
        *,
        tracking_id: str,
        creation_date: datetime,
    ) -> dict[str, str | float]: ...
    def path(
        self,
        spec: VariableSpec,
        identity: Identity,
        grid: GridIdentity,
        *,
        time_range: str | None,
        version: str,
    ) -> Path: ...
    def attribute_problems(self, attrs: Mapping[str, Any]) -> list[str]: ...

    def choose(self, versions: Mapping[str, Any]) -> list[str]:
        """Use the versions of tables and vocabulary a run file names; the problems, if any."""
        ...

    def chosen(self) -> dict[str, str]:
        """What ``choose`` needs in another process to use the same versions."""
        ...

    def versions(self) -> dict[str, str]:
        """The versions in use, for the run record."""
        ...

    def tested(self) -> dict[str, str]:
        """Those this profile was tested with."""
        ...

    def listing(self) -> str:
        """The versions that are installed, for ``mipwright versions``."""
        ...

    def install(self, version: str | None, progress: Callable[[str], None]) -> str:
        """Install a version (network), or the tested ones; says what is there now."""
        ...

    def newest(self) -> dict[str, str]:
        """The newest versions (network), by their keys in a run file's ``cmip``."""
        ...


class _InUse:
    profile: MipProfile | None = None


def use(era: str) -> MipProfile:
    """Make ``era`` this process's profile."""
    known = plugins.load("mipwright.mips")
    if era not in known:
        raise MipwrightError("plugin", f"no MIP profile {era!r}; installed: {', '.join(known)}")
    if _InUse.profile is not None and _InUse.profile.era != era:
        raise MipwrightError(
            "spec",
            f"already using {_InUse.profile.era}, one process can't use {era} as well; "
            "run them separately",
        )
    _InUse.profile = known[era]  # ty: ignore[invalid-assignment]
    return active()


def active() -> MipProfile:
    """The profile in use."""
    return _InUse.profile or use(DEFAULT)


def split(output: str) -> tuple[str, str | None]:
    """An output's branded name, and the name of its grid if ``@`` and one follow it (ADR 0063).

    >>> split("ocean.areacello.ti-u-hxy-u.fx.glb@triangles")
    ('ocean.areacello.ti-u-hxy-u.fx.glb', 'triangles')
    >>> split("ocean.areacello.ti-u-hxy-u.fx.glb")
    ('ocean.areacello.ti-u-hxy-u.fx.glb', None)
    """
    name, at, grid = output.partition("@")
    return name, grid if at else None


def parse(output: str) -> OutputName:
    """An output's branded name taken apart by the era in use, with or without a grid behind it."""
    return active().parse(split(output)[0])


def compile_variable(
    output: str,
    *,
    horizontal: str,
    kinds: Mapping[str, Claim],
    levels: Mapping[str, str] | None = None,
) -> VariableSpec:
    """What the era in use asks for in ``output``. ``horizontal``: the kind of the horizontal plane
    on the output grid. ``kinds``: each kind's claim on table axes. ``levels``: the coordinate entry
    for each generic level on that grid (``{"olevel": "depth_coord"}``)."""
    profile = active()
    name = parse(output)
    return compile_entry(
        name, profile.entry(name), profile.tables, horizontal=horizontal, kinds=kinds, levels=levels
    )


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
        """From the run file's ``identity`` section, checked by the profile in use."""
        return active().identity(data)


@dataclass(frozen=True)
class GridIdentity:
    """What the files say about the grid: its label, the class of its cells' size
    (``100 km``) and, optionally, a description."""

    label: str
    nominal_resolution: str
    description: str | None = None


def read_identity(data: Mapping[str, Any], vocab: Vocabulary, era: str) -> Identity:
    """From the run file's ``identity`` section; every problem at once, checked against the
    era's vocabulary."""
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
            if not VARIANT.fullmatch(got[key]):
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
            f"identity.parent: {got['experiment_id']} has no parent in {era}; remove it"
        )
    elif expected is not None and isinstance(given, Mapping):
        need = ("variant_label", "time_units", "branch_time_in_parent", "branch_time_in_child")
        problems += [f"identity.parent.{k}: missing" for k in need if k not in given]
        problems += _parent_problems(given, vocab, (*need, "source_id"))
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
    return Identity(**got, parent=parent)


def _parent_problems(
    given: Mapping[str, Any], vocab: Vocabulary, known: Sequence[str]
) -> list[str]:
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
            fits = fits and VARIANT.fullmatch(value) is not None
        if not fits:
            problems.append(f"{where}.{key}: {given[key]!r} is not {like}")
    for key in ("branch_time_in_parent", "branch_time_in_child"):
        value = given.get(key, 0)
        if isinstance(value, bool) or not isinstance(value, int | float) or not isfinite(value):
            problems.append(f"{where}.{key}: {value!r} is not a number")
    return problems
