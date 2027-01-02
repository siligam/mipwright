"""How a file was made: what the run record says about it, and whether one that is there can stay.

``planned_record`` is the part of the record that is known before a file is opened; ``run`` adds
what the stages found. ``changed_since`` compares two records, and ``keep`` decides with it whether
``run --missing`` leaves a file as it is and whether ``status`` calls it done (ADRs 0032, 0033,
0036, 0048).
"""

import json
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import asdict, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from mipwright import __version__, fingerprint, mip, plugins
from mipwright.errors import MipwrightError
from mipwright.model import ModelDescription
from mipwright.runfile import RunFile
from mipwright.stages import Needs, Plugins, files_read, grid_files


def cmip_versions() -> dict[str, str | bool]:
    """The versions of what CMIP asks for, for the run record (ADR 0024): the tables' tag, the
    vocabulary and universe versions, and whether this mipwright was tested with them.

    >>> cmip_versions()["tables"]
    'DR-1.2.2.6-v1.0.1'
    """
    profile = mip.active()
    used = profile.versions()
    return {"era": profile.era, **used, "tested": used == profile.tested()}


def untested() -> str | None:
    """What to say when the versions in use aren't the ones this mipwright was tested with."""
    used, tested = mip.active().versions(), mip.active().tested()
    notes = []
    if used["tables"] != tested["tables"]:
        notes.append(
            f"tables {used['tables']} are not the ones this mipwright was tested with, "
            f"{tested['tables']}"
        )
    rest = ("vocabulary", "universe")
    if any(used.get(k) != tested.get(k) for k in rest):
        notes.append(
            f"vocabulary {used['vocabulary']} (universe {used['universe']}) is not the one this "
            f"mipwright was tested with, {tested['vocabulary']} (universe {tested['universe']})"
        )
    return "; ".join(notes) or None


def code_used(registered: str, found: Plugins, need: Needs) -> dict[str, dict[str, str]]:
    """For the run record: the packages whose code makes this output, each with its version, a
    hash of its source and its commit (ADR 0032). ``registered`` is the model's name in the run
    file."""
    used = {
        "mipwright.models": [registered],
        "mipwright.readers": tuple(sorted({r for p in need.parts for r in p.readers})),
        "mipwright.grids": sorted({g.provider for p in need.parts for g in (p.grid, p.file_grid)}),
        "mipwright.kinds": found.kinds,
        "mipwright.operations": sorted({o for p in need.parts for o in p.recipe.operations}),
    }
    return packages_used(used)


def packages_used(used: Mapping[str, Iterable[str]]) -> dict[str, dict[str, str]]:
    """mipwright and the packages of the plugins ``used``, by group."""
    versions = {"mipwright": __version__}
    for group, names in used.items():
        versions |= plugins.packages(group, names)
    return {
        name: {"version": version, **fingerprint.of_package(name)}
        for name, version in sorted(versions.items())
    }


def model_facts(model: ModelDescription, need: Needs) -> str:
    """For the run record: a hash of what the model description says about this output's inputs.
    A change to another variable or to a mask that isn't used leaves it as it is. Where the grid's
    files are is no such fact."""
    facts = [
        (
            p.variables,
            p.fields,
            replace(p.grid, path=None, masks={name: p.grid.masks[name] for name in p.masks}),
            *([replace(p.moved_to, path=None, masks={})] if p.moved_to else []),
        )
        for p in need.parts
    ]
    return fingerprint.of_text(repr((model.calendar, facts)))


def changed_since(old: Mapping[str, Any], new: Mapping[str, Any]) -> list[str]:
    """How the record this run would write differs from the one that is there, as far as it says
    how the file was made. The same source under another commit is no difference.

    >>> changed_since({"recipe": "-thb_t", "written": "1"}, {"recipe": "thb_t", "written": "2"})
    ["recipe: was '-thb_t', now 'thb_t'"]
    >>> changed_since({}, {"model_facts": "sha256:1"})
    ['model_facts: not in the old record']
    """
    then, now = (_how_made(json.loads(json.dumps(record))) for record in (old, new))
    problems = []
    for key in sorted(then.keys() | now.keys()):
        if key not in then:
            problems.append(f"{key}: not in the old record")
        elif key not in now:
            problems.append(f"{key}: was {then[key]!r}, now nothing")
        elif isinstance(then[key], list) and isinstance(now[key], list) and then[key] != now[key]:
            gone = [v for v in then[key] if v not in now[key]]
            new_ones = [v for v in now[key] if v not in then[key]]
            problems.append(
                f"{key}: another list, {len(gone)} no longer there and {len(new_ones)} new"
                + (f", such as {(new_ones or gone)[0]}" if gone or new_ones else "")
            )
        elif then[key] != now[key]:
            problems.append(f"{key}: was {then[key]!r}, now {now[key]!r}")
    if "input_files" in old and "input_files" in new:
        problems += _files_changed(old, new)
    return problems


def _how_made(record: Mapping[str, Any]) -> dict[str, Any]:
    """The record without what differs from run to run, its sections as ``inputs.2t.units``. The
    state of the input files is compared by ``_files_changed``."""
    flat: dict[str, Any] = {}

    def add(prefix: str, value: Any) -> None:
        if isinstance(value, dict):
            for key, inner in value.items():
                add(f"{prefix}.{key}" if prefix else key, inner)
        else:
            flat[prefix] = value

    own = {
        *("run_file", "run_file_warnings", "output", "tracking_id"),
        *("values", "started", "written", "input_files"),
    }
    add("", {k: v for k, v in record.items() if k not in own})
    return {k: v for k, v in flat.items() if not (k.startswith("code.") and k.endswith(".commit"))}


def input_state(paths: Iterable[Path]) -> dict[str, dict[str, Any]]:
    """The size and the modification time, to the second, of each file (ADR 0048); of a folder (a
    mesh), of the files in it. What isn't there is left out: whoever opens it says so."""
    state = {}
    for given in paths:
        for file in sorted(given.iterdir()) if given.is_dir() else [given]:
            if file.is_file():
                stat = file.stat()
                modified = datetime.fromtimestamp(int(stat.st_mtime), UTC)
                state[str(file)] = {
                    "size": stat.st_size,
                    "modified": modified.strftime("%Y-%m-%dT%H:%M:%SZ"),
                }
    return state


def _files_changed(then: Mapping[str, Any], now: Mapping[str, Any]) -> list[str]:
    """The input files of two records that aren't the same any more, by ``input_state``. A file
    that only one of them has counts if a grid is read from it or from its folder, in both records
    (``grid_files``): ``inputs`` lists the others, and another path is a difference by itself.

    >>> old = {"input_files": {"a.nc": {"size": 5, "modified": "2026-12-20T10:15:00Z"}}}
    >>> new = {"input_files": {"a.nc": {"size": 5, "modified": "2026-12-01T08:00:00Z"}}}
    >>> _files_changed(old, new)
    ['a.nc: was 5 bytes of 2026-12-20T10:15:00Z, now 5 bytes of 2026-12-01T08:00:00Z']
    """
    old, new = then["input_files"], now["input_files"]
    was_read, is_read = (dict(record.get("grid_files", {})) for record in (then, now))
    of_grids = {Path(p) for g in was_read.keys() & is_read.keys() for p in was_read[g]}
    of_grids &= {Path(p) for paths in is_read.values() for p in paths}
    problems = []
    for file in sorted(old.keys() | new.keys()):
        if file in old and file in new:
            if old[file] != new[file]:
                was, is_now = (
                    f"{s['size']} bytes of {s['modified']}" for s in (old[file], new[file])
                )
                problems.append(f"{file}: was {was}, now {is_now}")
        elif of_grids & {Path(file), Path(file).parent}:
            how = "new among the grid's files" if file in new else "no longer there"
            problems.append(f"{file}: {how}")
    return problems


def keep(
    target: Path,
    record_file: Path,
    record: Mapping[str, Any],
    changed: Callable[[], list[str]],
    own_files: Callable[[], Mapping[str, Sequence[Path]]],
    *,
    planned: bool = False,
) -> dict[str, Any]:
    """The record of ``target``, which is there, if it can stay: raises with everything that has
    changed since (ADR 0033). ``changed`` compares the file's own attributes. ``own_files`` finds
    the inputs of the target's years, for a target from a shorter run (ADR 0042). ``planned``: the
    ``record`` is ``planned_record``'s, so only what that says is compared."""
    try:
        old = json.loads(record_file.read_text(encoding="utf-8"))
        if not isinstance(old, dict) or "inputs" not in old:
            raise ValueError("not a record")
        then = _planned_part(old) if planned else old
        if later := _added_since(then, record):
            own = {str(f) for files in own_files().values() for f in files}
            if not own & later:
                record = _as_shorter_run(then, record)
        problems = changed_since(then, record)
        if "input_files" not in old:
            problems.append("input_files: not in the old record")
        if "values" in old and old["values"] is None:  # before ADR 0069 such a file was written
            problems.append("values: every value in the file is missing")
    except (OSError, ValueError, KeyError, TypeError) as err:
        raise MipwrightError(
            "edge",
            f"{target} is there without a record that can be read, so nobody can say how it was "
            f"made; remove it, or write a new version ({type(err).__name__}: {err})",
        ) from err
    try:
        problems += changed()
    except (OSError, ValueError) as err:
        problems.append(f"the file can't be read: {err}")
    if problems:
        raise MipwrightError(
            "edge",
            f"{target} is there, but this run would make it differently; write a new version, "
            "or remove the file",
            tuple(problems),
        )
    return old


def _added_since(then: Mapping[str, Any], now: Mapping[str, Any]) -> set[str]:
    """The input files a longer run has more than the record ``then``; empty if any input is
    another one or lost a file, since that is no longer run.

    >>> short, long = ({"inputs": {"x": {"files": f}}} for f in (["1850"], ["1850", "1851"]))
    >>> _added_since(short, long), _added_since(long, short)
    ({'1851'}, set())
    """
    old, new = (
        {n: set(dict(said).get("files", ())) for n, said in dict(record.get("inputs", {})).items()}
        for record in (then, now)
    )
    if old.keys() != new.keys() or any(not old[name] <= new[name] for name in old):
        return set()
    return {file for name in old for file in new[name] - old[name]}


def _as_shorter_run(then: Mapping[str, Any], now: Mapping[str, Any]) -> dict[str, Any]:
    """The record ``now`` with what only says how long the run is as in ``then``: the input files,
    the names of the output's files, whether the run's first step had one before it
    (``no_step_before``), and the span of a ``time_mean`` (``over_time_summary``)."""
    inputs = {
        name: {**said, **({"files": then["inputs"][name]["files"]} if "files" in said else {})}
        for name, said in now["inputs"].items()
    }
    of_the_run = ("output_files", "no_step_before")
    same = {k: v for k, v in now.items() if k not in of_the_run}
    same |= {k: then[k] for k in of_the_run if k in then}
    for key, said in now.items():
        if isinstance(said, dict) and "input_steps" in said and isinstance(then.get(key), dict):
            span = ("periods", "input_steps", "from", "until")
            same[key] = {**said, **{k: v for k, v in then[key].items() if k in span}}
    return {**same, "inputs": inputs}


_PLANNED = (
    *("mipwright", "cmip", "code", "model_facts", "model", "branded", "grid", "recipe"),
    "moved_to",
    *("level_terms", "derived_inputs", "note", "grid_path", "grid_files", "input_files"),
)

_PLANNED_INPUT = ("stream", "files", "grid", "path")


def _planned_part(record: Mapping[str, Any]) -> dict[str, Any]:
    """What ``planned_record`` says, of a whole ``record``.

    >>> _planned_part({"recipe": "x", "values": None, "inputs": {"x": {"files": [], "units": "K"}}})
    {'recipe': 'x', 'inputs': {'x': {'files': []}}}
    """
    inputs = {
        name: {k: v for k, v in dict(said).items() if k in _PLANNED_INPUT}
        for name, said in dict(record["inputs"]).items()
    }
    return {**{k: v for k, v in record.items() if k in _PLANNED}, "inputs": inputs}


def planned_record(
    runfile: RunFile,
    model: ModelDescription,
    found: Plugins,
    need: Needs,
    by_variable: Mapping[str, list[Path]],
) -> dict[str, Any]:
    """The part of an output's record that is known before a file is opened. What is left out
    follows from it and from what is in the files (ADR 0036)."""
    grid = need.grid
    terms = {name: part.recipe.text for name, part in need.terms.items()}
    of_grids = {name: [str(f) for f in files] for name, files in grid_files(found, need).items()}
    derived = {name: part.recipe.text for p in need.written for name, part in p.derived.items()}
    return {
        "mipwright": __version__,
        "cmip": cmip_versions(),
        "code": code_used(runfile.model, found, need),
        "model_facts": model_facts(model, need),
        "run_file": str(runfile.path),
        **({"run_file_warnings": list(runfile.warnings)} if runfile.warnings else {}),
        "model": model.name,
        "output": "",  # once it is written
        "branded": mip.split(need.branded)[0],
        "grid": need.grid.name,
        **({"moved_to": need.moved_to.name} if need.moved_to else {}),
        "recipe": need.recipe.text,
        **({"level_terms": terms} if terms else {}),
        **({"derived_inputs": derived} if derived else {}),
        **({"note": asdict(need.note)} if need.note else {}),
        "inputs": {
            **{
                v.name: {
                    "stream": p.streams[v.name],
                    "files": [str(f) for f in by_variable[v.name]],
                }
                for p in need.parts
                for v in p.variables
            },
            **{
                f: {"grid": p.grid.name, "path": str(p.grid.path)}
                for p in need.parts
                for f in p.fields
            },
        },
        **({"grid_path": str(grid.path)} if grid.path else {}),
        **({"grid_files": of_grids} if of_grids else {}),
        "input_files": input_state(files_read(found, need, by_variable)),
    }
