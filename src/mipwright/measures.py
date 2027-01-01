"""The areas and volumes that the written files name, and that are not there (ADR 0064).

A file doesn't have the area of its cells. It names the variable that has it (``cell_measures``),
and that one is written once for each grid, as an output of its own. Without it, nobody can take a
mean over the globe from the file.
"""

import json
from collections import defaultdict
from collections.abc import Iterable
from pathlib import Path

from mipwright import mip
from mipwright.errors import MipwrightError
from mipwright.model import ModelDescription
from mipwright.run import Outcome
from mipwright.runfile import RunFile
from mipwright.spec import VariableSpec
from mipwright.stages import Needs, Plugins, chosen_model, compile_spec, grid_identity, needs


def named(cell_measures: str | None) -> list[tuple[str, str]]:
    """What a ``cell_measures`` names: each measure and its variable.

    >>> named("area: areacello volume: volcello"), named(None)
    ([('area', 'areacello'), ('volume', 'volcello')], [])
    """
    words = (cell_measures or "").split()
    return [(m.removesuffix(":"), v) for m, v in zip(words[::2], words[1::2], strict=True)]


def missing_measures(
    runfile: RunFile, outcomes: Iterable[Outcome], found: Plugins | None = None
) -> list[str]:
    """A note for each area or volume that a written output of ``outcomes`` names and that has no
    file on its grid, in any version below the run's output root. It says which recipe writes it."""
    found = found or Plugins.installed()
    model = chosen_model(runfile, found)
    naming: dict[tuple[str, str, str], int] = defaultdict(int)
    for o in outcomes:
        if o.error is None:
            need, spec = _asked(runfile, model, found, o.branded)
            for measure, variable in named(spec.cell_measures):
                naming[measure, variable, need.file_grid.label] += 1
    writers = _writers(runfile, model, found, {variable for _, variable, _ in naming})
    notes = []
    for (measure, variable, label), count in naming.items():
        by = writers.get((variable, label), {})
        if any(_is_there(runfile, stem) for stem in by.values()):
            continue
        who = "1 output names" if count == 1 else f"{count} outputs name"
        how = f"written by {' or '.join(by)}" if by else "no recipe writes it"
        notes.append(
            f"{who} {variable} on grid {label} for the {measure} of the cells, "
            f"and there is no such file yet ({how})"
        )
    return notes


def _asked(
    runfile: RunFile, model: ModelDescription, found: Plugins, output: str
) -> tuple[Needs, VariableSpec]:
    need = needs(runfile.recipes, model, found, output)
    return need, compile_spec(found, need)


def _writers(
    runfile: RunFile, model: ModelDescription, found: Plugins, variables: set[str]
) -> dict[tuple[str, str], dict[str, str]]:
    """By variable and grid label: the outputs with a recipe, each with its file's name without
    the time. A recipe that doesn't work writes nothing; its own output says why."""
    writers: dict[tuple[str, str], dict[str, str]] = defaultdict(dict)
    for output in runfile.recipes:
        try:
            if (variable := mip.parse(output).variable) not in variables:
                continue
            need, spec = _asked(runfile, model, found, output)
            path = mip.active().path(  # refuses a grid label that isn't in the vocabulary
                spec,
                runfile.identity,
                grid_identity(need.file_grid, spec),
                time_range=None,
                version=runfile.version,
            )
        except MipwrightError:
            continue
        writers[variable, need.file_grid.label][output] = path.stem
    return writers


def _is_there(runfile: RunFile, stem: str) -> bool:
    """Whether a version has a run record for this file, or for one with a time in its name, and
    the file too."""
    records = runfile.output_root / "records"
    for record in (*records.glob(f"*/{stem}.json"), *records.glob(f"*/{stem}_*.json")):
        try:
            if Path(json.loads(record.read_text(encoding="utf-8"))["output"]).is_file():
                return True
        except OSError, ValueError, KeyError, TypeError:  # a damaged record says nothing
            continue
    return False
