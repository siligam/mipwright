"""What CMIP asks for in one output, next to what there is to make it from: the current recipe and
the model's variables.

It helps a person write or review a recipe, and never suggests one. A name that looks right can hold
only a part of what CMIP means, so every variable of the model is listed, in the same order for
every output, and none is picked out. Nothing is judged either: whether a recipe works is
``diagnose``'s question. No model output is opened, so units are only known where the model
description says them.
"""

import textwrap
from dataclasses import asdict, dataclass, field
from typing import Any

from mipwright import mip
from mipwright.model import ModelDescription, Note
from mipwright.runfile import RunFile
from mipwright.stages import Plugins, chosen_model

WIDTH = 88
KEEP = "\N{NO-BREAK SPACE}"  # in units, so that no line ends inside them


@dataclass(frozen=True)
class StreamVariables:
    """One stream of the model and every variable in it, sorted, each with the units the model
    description gives it (None: only the files say)."""

    stream: str
    grid: str
    frequency: str
    time_method: str | None
    accumulated: str | None
    time_step: str | None
    variables: dict[str, str | None]


@dataclass(frozen=True)
class ModelSide:
    """What a run file has for an output: its recipe, None if there is none yet, and all that the
    model writes. ``others`` are the recipes for the same output on other grids, by their names with
    ``@``. ``fields`` are the fields of each grid, usable in recipes like variables. ``note`` is
    what the model description adds to CMIP's text, with its reason. ``derived`` are the recipes of
    the derived inputs, by name."""

    run_file: str
    model: str
    recipe: str | None
    others: dict[str, str]
    streams: tuple[StreamVariables, ...]
    fields: dict[str, tuple[str, ...]]
    note: Note | None = None
    derived: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class Explanation:
    """One output as CMIP defines it, and the model's side if a run file was given.

    ``described_as``: without a ``description``, the names under which the data request describes
    the same variable and branding, at another frequency or region.

    >>> zos = explain("ocean.zos.tavg-u-hxy-sea.mon.glb")
    >>> zos.units, zos.cell_methods, zos.positive
    ('m', 'area: mean where sea time: mean', None)
    """

    branded: str
    tables: str
    long_name: str | None
    standard_name: str | None
    units: str
    cell_methods: str | None
    positive: str | None
    dimensions: tuple[str, ...]
    description: str | None
    described_as: tuple[str, ...] = ()
    model: ModelSide | None = None

    def as_dict(self) -> dict[str, Any]:
        """The explanation as plain data, for JSON."""
        return asdict(self)

    def __str__(self) -> str:
        lines = [self.branded, "", f"CMIP asks for (tables {self.tables})"]
        for label, value in (
            ("long name", self.long_name),
            ("standard name", self.standard_name),
            ("units", self.units),
            ("cell methods", self.cell_methods),
            ("positive", self.positive),
            ("dimensions", ", ".join(self.dimensions)),
            ("description", self.description or self._no_description()),
        ):
            lines += _entry(label, value or "-", 15)
        if self.model:
            lines += _model_lines(self.model)
        return "\n".join(lines)

    def _no_description(self) -> str:
        if not self.described_as:
            return "- (the data request has none for this name)"
        return f"- (the data request has one for {', '.join(self.described_as)})"


def explain(branded: str, runfile: RunFile | None = None) -> Explanation:
    """What CMIP asks for in ``branded``; with a run file, by the tables it names, and with its
    recipe and its model's variables. The output needs no recipe."""
    profile = mip.active()
    name = mip.parse(branded)
    entry = profile.entry(name)
    description = entry["comment"] or None
    return Explanation(
        branded=branded,
        tables=profile.versions()["tables"],
        long_name=entry["long_name"] or None,
        standard_name=entry["standard_name"] or None,
        units=entry["units"],
        cell_methods=entry["cell_methods"] or None,
        positive=entry["positive"] or None,
        dimensions=tuple(entry["dimensions"]),
        description=description,
        described_as=() if description else profile.described(name),
        model=_model_side(branded, runfile) if runfile else None,
    )


def _model_side(branded: str, runfile: RunFile) -> ModelSide:
    model = chosen_model(runfile, Plugins.installed())
    return ModelSide(
        run_file=str(runfile.path),
        model=model.name,
        recipe=runfile.recipes.get(branded),
        others={
            other: recipe
            for other, recipe in sorted(runfile.recipes.items())
            if other != branded and mip.split(other)[0] == mip.split(branded)[0]
        },
        streams=_streams(model),
        fields={name: tuple(sorted(g.fields)) for name, g in sorted(model.grids.items())},
        note=model.notes.get(branded),
        derived=dict(sorted(model.derived.items())),
    )


def _streams(model: ModelDescription) -> tuple[StreamVariables, ...]:
    """Every stream, sorted by name, so the order says nothing about the output."""
    return tuple(
        StreamVariables(
            stream=name,
            grid=stream.grid,
            frequency=stream.frequency,
            time_method=stream.time_method,
            accumulated=stream.accumulated,
            time_step=stream.time_step,
            variables={
                key: v.units_correction.units if v.units_correction else v.units
                for key, v in sorted(model.variables.items())
                if name in v.streams
            },
        )
        for name, stream in sorted(model.streams.items())
    )


def _model_lines(side: ModelSide) -> list[str]:
    lines = ["", "Your recipe"]
    if side.recipe or not side.others:
        lines += _entry("", side.recipe or "- (none yet)", 0)
    for name, recipe in side.others.items():
        grid = mip.split(name)[1]
        lines += _entry("", f"{recipe} ({f'@{grid}' if grid else 'without a grid in its name'})", 0)
    if side.note:
        lines += ["", "Note in the file, after the description"]
        lines += _entry("", side.note.text, 0)
        lines += _entry("reason", side.note.reason, 8)
    lines += ["", f"{side.model} has (every variable, not a suggestion)"]
    width = max((len(s.stream) for s in side.streams), default=0) + 2
    for s in side.streams:
        names = ", ".join(
            f"{n} [{u}]".replace(" ", KEEP) if u else n for n, u in s.variables.items()
        )
        facts = [
            s.time_method,
            f"accumulated over {s.accumulated}" if s.accumulated else None,
            f"time step {s.time_step}" if s.time_step else None,
        ]
        said = ", ".join(f for f in facts if f)
        text = (names or "-") + (f" ({said})" if said else "")
        lines += _entry(f"{s.stream:<{width}}{s.frequency}", text, width + 5)
    for grid, fields in side.fields.items():
        if fields:
            lines += _entry(f"{grid:<{width}}grid", ", ".join(fields), width + 5)
    for name, recipe in side.derived.items():
        lines += _entry(f"{name:<{width}}made", recipe, width + 5)
    return lines


def _entry(label: str, text: str, width: int) -> list[str]:
    """``text`` beside its label, wrapped below itself.

    >>> _entry("units", "m", 8)
    ['  units   m']
    """
    lines = textwrap.wrap(
        text,
        WIDTH,
        initial_indent=f"  {label:<{width}}",
        subsequent_indent=" " * (width + 2),
        break_long_words=False,
        break_on_hyphens=False,
    )
    return [line.replace(KEEP, " ") for line in lines]
