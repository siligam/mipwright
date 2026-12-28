"""The run file: what changes with every run, read and checked before anything starts.

A run file (YAML) says what changes with every run::

    model: awiesm3-lr                # a registered model description
    recipes: recipes.yaml            # branded name -> recipe; relative to this file
    identity: {activity_id: CMIP, ...}
    input: {directory: outdata/oifs, years: [1850, 1851]}   # months: [1, 3] optional, see below
    output: {root: cmorized, version: v20261220}   # version: optional, default today
    select: [atmos.tas.tavg-h2m-hxy-u.mon.glb]     # optional, default every recipe
    cmip: {tables: DR-1.2.2.6-v1.0.1, vocabulary: 2.5.11}   # optional, default the tested ones

``input.months`` (default ``[1, 12]``): for a short test run, the input holds the run's first
year from month ``first`` and its last year up to month ``last``. The data must cover that span,
and the years stage cuts it to that span: a file holding more is read, but only the run's time
steps are written.

``input.grids`` (``{core3: /path/to/mesh}``) says where the files of a grid are on this machine, for
a grid built from files of its own; it comes before a ``path`` in the model description (ADR 0027).

``cmip.tables`` and ``cmip.vocabulary`` name the versions of the CMOR tables and the CMIP7
vocabulary, used exactly (ADR 0024); they must be installed (``mipwright versions``). A process
uses one version of each, so run files naming different ones need a process each.
"""

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml

from mipwright import mip, yamltext
from mipwright.errors import MipwrightError
from mipwright.mip import Identity


@dataclass(frozen=True)
class RunFile:
    """A parsed run file; paths are absolute."""

    path: Path
    model: str
    recipes: Mapping[str, str]
    identity: Identity
    input_directory: Path
    years: tuple[int, int]
    output_root: Path
    version: str
    select: tuple[str, ...]
    months: tuple[int, int] = (1, 12)
    grid_paths: Mapping[str, Path] = field(default_factory=dict)

    @classmethod
    def load(cls, path: Path, today: datetime | None = None) -> RunFile:
        """Read and check a run file; every problem at once. Fixes the tables and the
        vocabulary this process uses to the ones the file names."""
        path = Path(path).resolve()
        here = path.parent
        try:
            data, repeated = yamltext.parse(path.read_text(encoding="utf-8"))
        except (OSError, yaml.YAMLError) as err:
            raise MipwrightError("edge", f"{path}: {err}") from err
        if not isinstance(data, Mapping):
            raise MipwrightError("edge", f"{path}: expected a mapping at the top")
        known = ("model", "recipes", "identity", "input", "output", "select", "cmip")
        problems = repeated + [
            f"{k}: unknown key (known: {', '.join(known)})"
            for k in sorted(data, key=str)
            if k not in known
        ]
        problems += [f"{k}: missing" for k in known[:5] if k not in data]
        recipes: dict[str, str] = {}
        if "recipes" in data:
            file = here / str(data["recipes"])
            try:
                loaded, repeated = yamltext.parse(file.read_text(encoding="utf-8"))
            except (OSError, yaml.YAMLError, ValueError) as err:
                problems.append(f"recipes: {file}: {err}")
            else:
                problems += [f"recipes: {file}: {p}" for p in repeated]
                if not isinstance(loaded, Mapping) or not loaded:
                    problems.append(f"recipes: {file}: expected branded names with their recipes")
                else:
                    empty = [k for k, v in loaded.items() if v is None]
                    problems += [f"recipes: {file}: {k}: no recipe after the name" for k in empty]
                    recipes = {str(k): str(v) for k, v in loaded.items()}
        inp = _section(data, "input", ("directory", "years", "months", "grids"), problems)
        out = _section(data, "output", ("root", "version"), problems)
        years = inp.get("years")
        if not (
            isinstance(years, list)
            and len(years) == 2
            and all(_whole(y) for y in years)
            and years[0] <= years[1]
        ):
            problems.append(f"input.years: {years!r}, expected [first, last]")
        months = inp.get("months", [1, 12])
        if not (
            isinstance(months, list)
            and len(months) == 2
            and all(_whole(m) and 1 <= m <= 12 for m in months)
            and not (isinstance(years, list) and years[:1] == years[1:] and months[0] > months[1])
        ):
            problems.append(f"input.months: {months!r}, expected [first, last] in 1-12")
        grids = inp.get("grids", {})
        if not isinstance(grids, Mapping) or not all(
            isinstance(k, str) and isinstance(v, str) and v for k, v in grids.items()
        ):
            problems.append(f"input.grids: {grids!r}, expected a mapping of grid names to paths")
            grids = {}
        for section, key, value in (("input", "directory", inp), ("output", "root", out)):
            if key not in value:
                problems.append(f"{section}.{key}: missing")
            elif not isinstance(value[key], str) or not value[key].strip():
                problems.append(f"{section}.{key}: {value[key]!r}, expected a path")
        version = out.get("version")
        if version is not None and not _is_version(str(version)):
            problems.append(f"output.version: {version!r}, expected v and a date, like v20261222")
        select = tuple(sorted(recipes))
        if "select" in data:  # an empty list is a mistake, not every output
            chosen = data["select"]
            if not isinstance(chosen, list) or not chosen:
                problems.append(
                    f"select: {chosen!r}, expected a list of branded names; leave select out for "
                    "every recipe"
                )
            else:
                select = tuple(dict.fromkeys(map(str, chosen)))
                problems += [f"select: {s!r} is listed twice" for s in _repeated(chosen)]
        problems += [f"select: no recipe for {s!r}" for s in select if recipes and s not in recipes]
        identity = None
        unusable = _use_cmip(data.get("cmip"))
        problems += unusable
        if not isinstance(data.get("identity"), Mapping | None):
            problems.append(f"identity: {data['identity']!r}, expected a mapping")
        elif not unusable:  # the identity is checked against the vocabulary
            try:
                identity = Identity.from_mapping(data.get("identity") or {})
            except MipwrightError as err:
                problems += err.problems or (err.message,)
        if problems or identity is None or not isinstance(years, list):
            raise MipwrightError("edge", f"{path}: problems in the run file", tuple(problems))
        today = today or datetime.now(UTC)
        return cls(
            path=path,
            model=str(data["model"]),
            recipes=recipes,
            identity=identity,
            input_directory=here / str(inp["directory"]),
            years=(years[0], years[1]),
            output_root=here / str(out["root"]),
            version=str(version or today.strftime("v%Y%m%d")),
            select=select,
            months=(months[0], months[1]),
            grid_paths={name: here / where for name, where in sorted(grids.items())},
        )

    @property
    def warnings(self) -> tuple[str, ...]:
        """What is unusual about the run, but can be right: years that the vocabulary doesn't have
        for the experiment (ADR 0070)."""
        experiment = self.identity.experiment_id
        first, last = mip.active().vocabulary.years(experiment)
        if (first is None or first <= self.years[0]) and (last is None or self.years[1] <= last):
            return ()
        ends = (("from", first), ("to", last))
        goes = " ".join(f"{word} {year}" for word, year in ends if year is not None)
        return (
            f"input.years: {list(self.years)}, but {experiment} goes {goes} in the vocabulary. "
            "That can be right, such as for a run that went on for longer; else look at the "
            "identity",
        )


def _section(
    data: Mapping[str, Any], name: str, known: Sequence[str], problems: list[str]
) -> Mapping[str, Any]:
    """A section of the run file; not a mapping, or keys it doesn't have, are problems."""
    section = data.get(name)
    if section is None:
        return {}
    if not isinstance(section, Mapping):
        problems.append(f"{name}: {section!r}, expected a mapping ({', '.join(known)})")
        return {}
    problems += [
        f"{name}.{k}: unknown key (known: {', '.join(known)})"
        for k in sorted(section, key=str)
        if k not in known
    ]
    return section


def _whole(value: Any) -> bool:
    """Whether a run file's value is a whole number; YAML's true is one for Python."""
    return isinstance(value, int) and not isinstance(value, bool)


def _is_version(text: str) -> bool:
    """Whether ``text`` is v and a date, in ASCII digits: it names a folder.

    >>> _is_version("v20261222"), _is_version("v20261322"), _is_version("20261222")
    (True, False, False)
    >>> _is_version("v\N{ARABIC-INDIC DIGIT TWO}0261222"), _is_version("v20261222\\n")
    (False, False)
    """
    if not re.fullmatch(r"v[0-9]{8}", text):
        return False
    try:
        datetime.strptime(text, "v%Y%m%d")
    except ValueError:
        return False
    return True


def _repeated(names: Sequence[Any]) -> list[str]:
    """What is in ``names`` more than once, sorted."""
    return sorted({str(n) for n in names if names.count(n) > 1})


def _use_cmip(cmip: Any) -> list[str]:
    """Use the era and the versions a run file's ``cmip`` names, or the tested ones; the problems
    if that can't be done, and then nothing is chosen."""
    cmip = {} if cmip is None else cmip
    if not isinstance(cmip, Mapping):
        return [f"cmip: {cmip!r}, expected a mapping (era, tables, vocabulary)"]
    try:
        profile = mip.use(str(cmip.get("era", mip.DEFAULT)))
    except MipwrightError as err:
        return [f"cmip.era: {err.message}"]
    return profile.choose({k: v for k, v in cmip.items() if k != "era"})


def records_folder(runfile: RunFile) -> Path:
    """By version, as the files are: another version of an output has the same file name."""
    return runfile.output_root / "records" / runfile.version
