"""The ``mipwright`` command."""

import argparse
import json
import re
import sys
from dataclasses import replace
from pathlib import Path
from typing import Literal

from mipwright import __version__
from mipwright.compare import compare
from mipwright.crosscheck import crosscheck
from mipwright.diagnose import diagnose
from mipwright.errors import MipwrightError
from mipwright.explain import explain
from mipwright.plugins import GROUPS, load
from mipwright.record import find_record
from mipwright.run import RunFile, report, run, untested
from mipwright.spec import vocab
from mipwright.status import STATES, SeveralStatus, status
from mipwright.versions import install, listing, update


def _selected(path: Path, only: list[str] | None) -> RunFile:
    """The run file, its select replaced by ``--only`` when given."""
    runfile = RunFile.load(path)
    if only:
        unknown = sorted(set(only) - set(runfile.recipes))
        if unknown:
            raise MipwrightError("edge", f"--only: no recipe for {', '.join(unknown)}")
        runfile = replace(runfile, select=tuple(dict.fromkeys(only)))
    return runfile


def _jobs(text: str) -> int | Literal["auto"]:
    """``auto``, or a number. One below 1 is refused later."""
    if text == "auto":
        return "auto"
    try:
        return int(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"{text!r} is not a number or auto") from None


def _bytes(text: str) -> int:
    """An amount of memory as Slurm takes it, but always with its unit.

    >>> _bytes("40G") == 40 * 1024**3, _bytes("1500M") == 1500 * 1024**2
    (True, True)
    """
    if not (match := re.fullmatch(r"([1-9]\d*)([MGT])", text)):
        raise argparse.ArgumentTypeError(f"{text!r} is not an amount of memory, such as 40G")
    return int(match[1]) * 1024 ** ("MGT".index(match[2]) + 2)


def _files_and_part(given: list[str]) -> tuple[list[Path], str]:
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


def _states(text: str) -> tuple[str, ...]:
    """States of outputs, as ``status`` names them.

    >>> _states("failed,out of date"), _states("out-of-date")
    (('failed', 'out of date'), ('out of date',))
    """
    states = tuple(s.strip().replace("-", " ") for s in text.split(","))
    if unknown := [s for s in states if s not in STATES]:
        raise argparse.ArgumentTypeError(
            f"no state {', '.join(map(repr, unknown))}; there are: {', '.join(STATES)}"
        )
    return states


def main(argv: list[str] | None = None) -> int:
    """The ``mipwright`` command; returns its exit status (0: nothing failed)."""
    parser = argparse.ArgumentParser(prog="mipwright", description=__doc__)
    parser.add_argument("--version", action="version", version=f"mipwright {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("plugins", help="list installed plugins by group")
    explain_cmd = sub.add_parser(
        "explain",
        help="what CMIP asks for in one output, next to its recipe and the model's variables",
    )
    explain_cmd.add_argument("branded", metavar="BRANDED", help="the output's branded name")
    explain_cmd.add_argument(
        "runfile",
        type=Path,
        nargs="?",
        help="a run file (YAML), for its recipe, model and tables; default: only CMIP's side",
    )
    run_cmd = sub.add_parser("run", help="write the outputs a run file selects")
    diagnose_cmd = sub.add_parser(
        "diagnose", help="every stage of every selected output against the input; writes nothing"
    )
    status_cmd = sub.add_parser(
        "status",
        help="which outputs of a run file are done, running, out of date, failed or missing",
    )
    compare_cmd = sub.add_parser(
        "compare", help="which outputs differ between two versions, and by how much"
    )
    for which in ("old", "new"):
        compare_cmd.add_argument(
            which, type=Path, help=f"the {which} version's records: <output root>/records/<version>"
        )
    compare_cmd.add_argument(
        "--only",
        action="append",
        metavar="BRANDED",
        help="only this output (repeatable); default: every output of the two versions",
    )
    crosscheck_cmd = sub.add_parser(
        "crosscheck",
        help="whether related outputs fit together, such as a monthly mean and its daily values",
    )
    crosscheck_cmd.add_argument(
        "folder", type=Path, help="a folder with CMIP7 files, in it or below it, from any tool"
    )
    record_cmd = sub.add_parser(
        "record", help="the run record of a file, even if the file was copied or renamed"
    )
    record_cmd.add_argument("wanted", metavar="FILE", help="the file, or its tracking_id (hdl:...)")
    record_cmd.add_argument(
        "--records",
        type=Path,
        required=True,
        metavar="FOLDER",
        help="where to look: <output root>/records, or one version in it",
    )
    for cmd in (explain_cmd, diagnose_cmd, status_cmd, compare_cmd, crosscheck_cmd):
        cmd.add_argument("--json", action="store_true", help="the report as JSON")
    for cmd in (run_cmd, diagnose_cmd, status_cmd):
        if cmd is not status_cmd:
            cmd.add_argument("runfile", type=Path, help="the run file (YAML)")
        cmd.add_argument(
            "--only",
            action="append",
            metavar="BRANDED",
            help="only this output (repeatable); default: the run file's select",
        )
    status_cmd.add_argument(
        "given",
        nargs="+",
        metavar=("RUNFILE", "RUNFILE|NAME"),
        help="the run file (YAML), or several, such as b*/run.yaml; with a part of a name after "
        "them, such as tas or ocean., list the outputs that have it, with the size of their files "
        "and the time these took",
    )
    status_cmd.add_argument(
        "--state",
        type=_states,
        default=(),
        metavar="STATES",
        help=f"list the outputs in these states, separated by commas: {', '.join(STATES)}",
    )
    status_cmd.add_argument("--all", action="store_true", help="list every output")
    for cmd, what in (
        (run_cmd, "write N files at a time, each in a process of its own, the largest first"),
        (diagnose_cmd, "diagnose N outputs at a time, each in a process of its own"),
        (crosscheck_cmd, "compare N pairs at a time, each in a process of its own"),
    ):
        cmd.add_argument(
            "--jobs",
            type=_jobs,
            default=1,
            metavar="N",
            help=f"{what}; auto: as many as there are cores and memory for; default: 1",
        )
        cmd.add_argument(
            "--memory",
            type=_bytes,
            metavar="SIZE",
            help="with --jobs: the memory for all of them together, such as 40G; fewer at a time "
            "when they need more; default: with auto, nine tenths of what is free, with a number, "
            "no limit",
        )
    run_cmd.add_argument(
        "--missing",
        action="store_true",
        help="keep outputs that are there already, if this run would make them the same way, and "
        "write the others",
    )
    versions_cmd = sub.add_parser(
        "versions",
        help="list the CMIP7 tables and vocabularies there are, install one, or update a run file",
    )
    actions = versions_cmd.add_subparsers(dest="action")
    install_cmd = actions.add_parser(
        "install", help="install a vocabulary (2.5.12) or tables (DR-1.2.2.5-v1.0.2)"
    )
    install_cmd.add_argument(
        "version",
        nargs="?",
        help="default: the vocabulary this mipwright was tested with, and the descriptions for "
        "the tables in the package",
    )
    update_cmd = actions.add_parser(
        "update", help="install the newest of both and write their numbers into a run file"
    )
    update_cmd.add_argument("runfile", type=Path, help="the run file (YAML)")
    grids_cmd = sub.add_parser("grids", help="list the grid labels CMIP7 has registered")
    grids_cmd.add_argument(
        "--cells",
        type=int,
        metavar="N",
        help="only grids with N cells (a regular grid: latitudes times longitudes)",
    )
    args = parser.parse_args(argv)
    for name, cmd in (
        ("run", run_cmd),
        ("diagnose", diagnose_cmd),
        ("crosscheck", crosscheck_cmd),
    ):
        if args.command == name and args.memory is not None and args.jobs == 1:
            cmd.error("--memory is for several at a time: give --jobs auto or --jobs N too")
    try:
        if args.command == "plugins":
            for group in GROUPS:
                names = sorted(load(group))
                print(f"{group}: {', '.join(names) or '-'}")
        elif args.command == "explain":
            told = explain(args.branded, RunFile.load(args.runfile) if args.runfile else None)
            print(json.dumps(told.as_dict(), indent=2) if args.json else told)
        elif args.command == "diagnose":
            progress = (
                (lambda _: None) if args.json else (lambda b: print(f"... {b}", file=sys.stderr))
            )
            diagnosis = diagnose(
                _selected(args.runfile, args.only),
                progress=progress,
                jobs=args.jobs,
                memory=args.memory,
            )
            print(json.dumps(diagnosis.as_dict(), indent=2) if args.json else diagnosis)
            return 0 if diagnosis.ok else 1
        elif args.command == "status":
            files, part = _files_and_part(args.given)
            each = tuple(status(_selected(file, args.only)) for file in files)
            now = each[0] if len(each) == 1 else SeveralStatus(each)
            if part and not now.chosen(part):
                raise MipwrightError("edge", f"no selected output has {part!r} in its name")
            if args.json:
                print(json.dumps(now.as_dict(part, args.state), indent=2))
            elif args.all or part or args.state:
                print(now.listing(part, args.state))
            else:
                print(now)
            return 0 if now.ok else 1
        elif args.command == "compare":
            compared = compare(
                args.old,
                args.new,
                only=args.only,
                progress=(lambda _: None)
                if args.json
                else (lambda b: print(f"... {b}", file=sys.stderr)),
            )
            print(json.dumps(compared.as_dict(), indent=2) if args.json else compared)
            return 0 if compared.ok else 1
        elif args.command == "crosscheck":
            checked = crosscheck(
                args.folder,
                progress=(lambda _: None)
                if args.json
                else (lambda b: print(f"... {b}", file=sys.stderr)),
                jobs=args.jobs,
                memory=args.memory,
            )
            print(json.dumps(checked.as_dict(), indent=2) if args.json else checked)
            return 0 if checked.ok else 1
        elif args.command == "record":
            found = find_record(args.wanted, args.records)
            print(f"record: {found.path}", file=sys.stderr)
            if found.by_name:
                print(
                    "note: this record has no ID, only the file name matched; it may be the record "
                    "of another file with this name",
                    file=sys.stderr,
                )
            print(json.dumps(found.record, indent=2))
        elif args.command == "run":
            runfile = _selected(args.runfile, args.only)
            if note := untested():
                print(f"note: {note}", file=sys.stderr)
            outcomes = run(
                runfile,
                progress=lambda b: print(f"... {b}", file=sys.stderr),
                finished=lambda one: print(one, file=sys.stderr),
                jobs=args.jobs,
                memory=args.memory,
                missing=args.missing,
            )
            print(report(outcomes))
            return 0 if all(o.error is None for o in outcomes) else 1
        elif args.command == "grids":
            version = vocab.versions()["vocabulary"]
            if not (grids := vocab.grids(args.cells)):
                print(
                    f"no grid with {args.cells} cells in CMIP7 vocabulary {version}; a newer one "
                    "may have it (mipwright versions update), else it has to be registered",
                    file=sys.stderr,
                )
                return 1
            for label, cells, region, description in grids:
                print(
                    f"{label}  {cells if cells is not None else '-':>9}  {region:<9}  {description}"
                )
        elif args.command == "versions":

            def say(line: str) -> None:
                print(f"... {line}", file=sys.stderr)

            if args.action == "install":
                print(install(args.version, progress=say))
            elif args.action == "update":
                print(update(args.runfile, progress=say))
            else:
                print(listing())
    except MipwrightError as err:
        print(err, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
