"""The ``mipwright`` command."""

import json
import re
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Annotated, Any, Literal, Protocol

from cyclopts import App, CycloptsError, Parameter, Token

from mipwright import __version__, mip
from mipwright.compare import compare as compare_versions
from mipwright.crosscheck import crosscheck as crosscheck_folder
from mipwright.diagnose import diagnose as diagnose_outputs
from mipwright.errors import MipwrightError
from mipwright.explain import explain as explain_output
from mipwright.measures import missing_measures
from mipwright.plugins import GROUPS, load
from mipwright.provenance import untested
from mipwright.record import find_record
from mipwright.run import report
from mipwright.run import run as run_outputs
from mipwright.runfile import RunFile
from mipwright.status import STATES, SeveralStatus
from mipwright.status import status as status_of
from mipwright.versions import install as install_version
from mipwright.versions import listing
from mipwright.versions import update as update_runfile

app = App(
    name="mipwright",
    help="CMORization where models plug in as data and every output is checked against the CMIP "
    "spec.",
    version=f"mipwright {__version__}",
    # no --no-json and no --empty-only; a default is only said where it helps
    default_parameter=Parameter(negative=(), show_default=False),
    result_action="return_value",
)
versions = App(
    name="versions",
    help="List the CMIP7 tables and vocabularies there are, install one, or update a run file.",
)
app.command(versions)


def _jobs(text: str) -> int | Literal["auto"]:
    """``auto``, or a number. One below 1 is refused later."""
    if text == "auto":
        return "auto"
    try:
        return int(text)
    except ValueError:
        raise ValueError(f"{text!r} is not a number or auto") from None


def _bytes(text: str) -> int:
    """An amount of memory as Slurm takes it, but always with its unit.

    >>> _bytes("40G") == 40 * 1024**3, _bytes("1500M") == 1500 * 1024**2
    (True, True)
    """
    if not (match := re.fullmatch(r"([1-9]\d*)([MGT])", text)):
        raise ValueError(f"{text!r} is not an amount of memory, such as 40G")
    return int(match[1]) * 1024 ** ("MGT".index(match[2]) + 2)


def _states(text: str) -> tuple[str, ...]:
    """States of outputs, as ``status`` names them.

    >>> _states("failed,out of date"), _states("out-of-date")
    (('failed', 'out of date'), ('out of date',))
    """
    states = tuple(s.strip().replace("-", " ") for s in text.split(","))
    if unknown := [s for s in states if s not in STATES]:
        raise ValueError(
            f"no state {', '.join(map(repr, unknown))}; there are: {', '.join(STATES)}"
        )
    return states


def _seconds(text: str) -> float:
    """How long to wait: half a second or more.

    >>> _seconds("2"), _seconds("0.5")
    (2.0, 0.5)
    """
    try:
        seconds = float(text)
    except ValueError:
        seconds = 0.0
    if not 0.5 <= seconds < float("inf"):  # nan isn't either
        raise ValueError(f"{text!r} is not a number of seconds, 0.5 or more")
    return seconds


def _by(convert: Callable[[str], Any]) -> Callable[[Any, Sequence[Token]], Any]:
    """``convert`` as Cyclopts calls it, for an option of one word."""
    return lambda _, tokens: convert(tokens[0].value)


type Json = Annotated[bool, Parameter(name="--json", help="The report as JSON.")]
type RunFilePath = Annotated[Path, Parameter(help="The run file (YAML).")]
type Only = Annotated[
    list[str] | None,
    Parameter(
        name="--only",
        metavar="BRANDED",
        help="Only this output (repeatable); default: the run file's select.",
    ),
]


def _memory_needs_jobs(given: Any) -> None:
    if given is not None and given.memory is not None and given.jobs == 1:
        raise ValueError("--memory is for several at a time: give --jobs auto or --jobs N too")


@Parameter(name="*", validator=lambda _, given: _memory_needs_jobs(given))
@dataclass(frozen=True)
class SideBySide:
    """How much to do at a time: the options that run, diagnose and crosscheck share."""

    jobs: Annotated[
        Literal["auto"] | int,
        Parameter(
            metavar="N",
            converter=_by(_jobs),
            n_tokens=1,
            show_choices=False,
            show_default=True,
            help="Do N at a time, each in a process of its own; auto: as many as there are cores "
            "and memory for.",
        ),
    ] = 1
    memory: Annotated[
        int | None,
        Parameter(
            metavar="SIZE",
            converter=_by(_bytes),
            n_tokens=1,
            help="With --jobs: the memory for all of them together, such as 40G; fewer at a time "
            "when they need more; default: with auto, nine tenths of what is free, with a "
            "number, no limit.",
        ),
    ] = None


ONE = SideBySide()


class Report(Protocol):
    """What a command found: text to read, or plain data."""

    def as_dict(self) -> dict[str, Any]: ...


def _show(found: Report, as_json: bool) -> None:
    print(json.dumps(found.as_dict(), indent=2) if as_json else found)


def _say(line: object) -> None:
    print(f"... {line}", file=sys.stderr)


def _quiet(_: object) -> None:
    pass


def _selected(path: Path, only: list[str] | None) -> RunFile:
    """The run file, its select replaced by ``--only`` when given."""
    runfile = RunFile.load(path)
    if only:
        unknown = sorted(set(only) - set(runfile.recipes))
        if unknown:
            raise MipwrightError("edge", f"--only: no recipe for {', '.join(unknown)}")
        runfile = replace(runfile, select=tuple(dict.fromkeys(only)))
    return runfile


def _files_and_part(given: Sequence[str]) -> tuple[list[Path], str]:
    """The run files, and the part of a name if the last one is that.

    >>> _files_and_part(["b1/run.yaml", "b2/run.yaml", "tas"])
    ([PosixPath('b1/run.yaml'), PosixPath('b2/run.yaml')], 'tas')
    >>> _files_and_part(["run.yaml"])
    ([PosixPath('run.yaml')], '')
    """
    *files, last = dict.fromkeys(given)
    if not files or Path(last).suffix in (".yaml", ".yml") or Path(last).is_file():
        return [*map(Path, files), Path(last)], ""
    return [*map(Path, files)], last


@app.command
def plugins() -> int:
    """List installed plugins by group."""
    for group in GROUPS:
        print(f"{group}: {', '.join(sorted(load(group))) or '-'}")
    return 0


@app.command
def explain(branded: str, runfile: Path | None = None, /, *, as_json: Json = False) -> int:
    """What CMIP asks for in one output, next to its recipe and the model's variables.

    Args:
        branded: The output's branded name.
        runfile: A run file (YAML), for its recipe, model and tables; default: only CMIP's side.
    """
    _show(explain_output(branded, RunFile.load(runfile) if runfile else None), as_json)
    return 0


@app.command
def run(
    runfile: RunFilePath,
    /,
    *,
    only: Only = None,
    missing: bool = False,
    several: SideBySide = ONE,
) -> int:
    """Write the outputs a run file selects.

    Args:
        missing: Keep outputs that are there already, if this run would make them the same way,
            and write the others.
    """
    chosen = _selected(runfile, only)
    if note := untested():
        print(f"note: {note}", file=sys.stderr)
    outcomes = run_outputs(
        chosen,
        progress=_say,
        finished=lambda one: print(one, file=sys.stderr),
        jobs=several.jobs,
        memory=several.memory,
        missing=missing,
    )
    print(report(outcomes))
    for note in missing_measures(chosen, outcomes):
        print(f"\nnote: {note}")
    for warning in chosen.warnings:
        print(f"\nwarning: {warning}")
    return 0 if all(o.error is None for o in outcomes) else 1


@app.command
def diagnose(
    runfile: RunFilePath,
    /,
    *,
    only: Only = None,
    several: SideBySide = ONE,
    as_json: Json = False,
) -> int:
    """Check every stage of every selected output against the input; writes nothing."""
    found = diagnose_outputs(
        _selected(runfile, only),
        progress=_quiet if as_json else _say,
        jobs=several.jobs,
        memory=several.memory,
    )
    _show(found, as_json)
    return 0 if found.ok else 1


@app.command
def status(
    first: Annotated[str, Parameter(name="RUNFILE")],
    /,
    *more: Annotated[str, Parameter(name="RUNFILE|NAME")],
    only: Only = None,
    state: Annotated[
        tuple[str, ...],
        Parameter(converter=_by(_states), n_tokens=1, metavar="STATES"),
    ] = (),
    every: Annotated[bool, Parameter(name="--all")] = False,
    as_json: Json = False,
) -> int:
    """Which outputs of a run file are done, running, out of date, failed or missing.

    Args:
        first: The run file (YAML).
        more: More run files, such as b*/run.yaml. With a part of a name after them, such as tas
            or ocean., list the outputs that have it, with the size of their files and the time
            these took.
        state: List the outputs in these states, separated by commas: done, running, out of date,
            failed, missing.
        every: List every output.
    """
    files, part = _files_and_part([first, *more])
    each = tuple(status_of(_selected(file, only)) for file in files)
    now = each[0] if len(each) == 1 else SeveralStatus(each)
    if part and not now.chosen(part):
        raise MipwrightError("edge", f"no selected output has {part!r} in its name")
    if as_json:
        print(json.dumps(now.as_dict(part, state), indent=2))
    else:
        print(now.listing(part, state) if every or part or state else now)
    return 0 if now.ok else 1


@app.command
def watch(
    runfile: RunFilePath,
    /,
    *more: Annotated[Path, Parameter(name="MORE")],
    only: Only = None,
    every: Annotated[
        float,
        Parameter(converter=_by(_seconds), n_tokens=1, metavar="SECONDS", show_default=True),
    ] = 5.0,
) -> int:
    """The status on a full screen that keeps itself up to date, while a run goes on.

    Needs mipwright's extra tui, which brings Textual.

    Args:
        more: More run files, such as b*/run.yaml.
        every: How long to wait before looking again.
    """
    try:
        from mipwright.watch import Watch
    except ModuleNotFoundError as err:
        if (err.name or "").split(".")[0] != "textual":
            raise
        raise MipwrightError(
            "edge", "watch needs Textual: install mipwright with its extra, mipwright[tui]"
        ) from None
    files = tuple(dict.fromkeys((runfile, *more)))
    for file in files:  # a mistake in one is said here, not on the full screen
        _selected(file, only)
    if not (sys.stdin.isatty() and sys.stderr.isatty()):  # it would never end, in a job say
        raise MipwrightError("edge", "watch needs a terminal; mipwright status works without one")
    screen = Watch(lambda: [status_of(_selected(file, only)) for file in files], every)
    screen.run()
    return screen.return_code or 0


@app.command
def compare(
    old: Path,
    new: Path,
    /,
    *,
    only: Annotated[
        list[str] | None,
        Parameter(
            metavar="BRANDED",
            help="Only this output (repeatable); default: every output of the two versions.",
        ),
    ] = None,
    as_json: Json = False,
) -> int:
    """Which outputs differ between two versions, and by how much.

    Args:
        old: The old version's records: OUTPUT_ROOT/records/VERSION.
        new: The new version's records: OUTPUT_ROOT/records/VERSION.
    """
    found = compare_versions(old, new, only=only, progress=_quiet if as_json else _say)
    _show(found, as_json)
    return 0 if found.ok else 1


@app.command
def crosscheck(folder: Path, /, *, several: SideBySide = ONE, as_json: Json = False) -> int:
    """Whether related outputs fit together, such as a monthly mean and its daily values.

    Args:
        folder: A folder with CMIP7 files, in it or below it, from any tool.
    """
    found = crosscheck_folder(
        folder,
        progress=_quiet if as_json else _say,
        jobs=several.jobs,
        memory=several.memory,
    )
    _show(found, as_json)
    return 0 if found.ok else 1


@app.command
def record(file: str, /, *, records: Annotated[Path, Parameter(metavar="FOLDER")]) -> int:
    """The run record of a file, even if the file was copied or renamed.

    Args:
        file: The file, or its tracking_id (hdl:...).
        records: Where to look: OUTPUT_ROOT/records, or one version in it.
    """
    found = find_record(file, records)
    print(f"record: {found.path}", file=sys.stderr)
    if found.by_name:
        print(
            "note: this record has no ID, only the file name matched; it may be the record "
            "of another file with this name",
            file=sys.stderr,
        )
    print(json.dumps(found.record, indent=2))
    return 0


@app.command
def grids(*, cells: Annotated[int | None, Parameter(metavar="N")] = None) -> int:
    """List the grid labels CMIP7 has registered.

    Args:
        cells: Only grids with N cells (a regular grid: latitudes times longitudes).
    """
    profile = mip.active()
    if not (found := profile.grids(cells)):
        print(
            f"no grid with {cells} cells in {profile.era.upper()} vocabulary "
            f"{profile.versions()['vocabulary']}; a newer one may have it (mipwright versions "
            "update), else it has to be registered",
            file=sys.stderr,
        )
        return 1
    for label, size, region, description in found:
        print(f"{label}  {size if size is not None else '-':>9}  {region:<9}  {description}")
    return 0


@versions.default
def versions_list() -> int:
    """List the CMIP7 tables and vocabularies there are."""
    print(listing())
    return 0


@versions.command
def install(version: str | None = None, /) -> int:
    """Install a vocabulary (2.5.12) or tables (DR-1.2.2.5-v1.0.2).

    Args:
        version: Default: the vocabulary this mipwright was tested with, and the descriptions for
            the tables in the package.
    """
    print(install_version(version, progress=_say))
    return 0


@versions.command
def update(runfile: RunFilePath, /) -> int:
    """Install the newest of both and write their numbers into a run file."""
    print(update_runfile(runfile, progress=_say))
    return 0


def main(argv: list[str] | None = None) -> int:
    """The ``mipwright`` command; returns its exit status (0: nothing failed, 2: it was not
    called right)."""
    try:
        return app(argv, exit_on_error=False) or 0  # None after --help and --version
    except CycloptsError:  # already said
        raise SystemExit(2) from None
    except MipwrightError as err:
        print(err, file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
