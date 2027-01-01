"""The reference pages (docs/reference/) against the code: what the code takes is written down,
what is written down is still taken, and the examples on the pages load. Also the counts on the
status page and its picture, and the list of decisions.

The pages are written by hand, so nothing else would notice a new key missing from them."""

import ast
import inspect
import re
from collections import Counter
from collections.abc import Mapping
from dataclasses import fields
from pathlib import Path
from typing import Any

import pytest
import yaml
from helpers import commands

from mipwright import canonical, conformance, model, timemethod
from mipwright.cli import app, main
from mipwright.errors import LAYERS, MipwrightError
from mipwright.kinds import AxisKind
from mipwright.mip import Identity, Parent, compile_variable
from mipwright.mips.cmip7 import tables
from mipwright.model import Fill, Geometry, Grid, Mask, ModelDescription, Note
from mipwright.plugins import GROUPS
from mipwright.recipe import Operation, parse
from mipwright.recipe.operations import BUILTIN
from mipwright.runfile import RunFile
from mipwright.spec.compile import Claim
from mipwright.stages import Plugins
from mipwright.units import Correction
from mipwright.write import _TIME_RANGE

PAGES = Path(__file__).parents[1] / "docs" / "reference"
AWIESM3_RECIPES = PAGES.parents[1] / "examples/awiesm3/src/awiesm3/recipes.yaml"

# Each RunFile field and the run file key it is read from. A new field fails the test below
# until it has its key here, and the key its row on the page.
RUN_KEYS = {
    "model": "model",
    "recipes": "recipes",
    "identity": "identity",
    "input_directory": "directory",
    "years": "years",
    "output_root": "root",
    "version": "version",
    "select": "select",
    "months": "months",
    "grid_paths": "grids",
}
SECTIONS = {"input", "output", "cmip", "era", "tables", "vocabulary"}


def page(name: str) -> str:
    return (PAGES / f"{name}.md").read_text(encoding="utf-8")


def keys(text: str) -> set[str]:
    """The names in the first column of a page's tables: ``| `path` | ...``."""
    cells = re.findall(r"^\| ((?:`[^`]+`(?:, )?)+) \|", text, flags=re.MULTILINE)
    return {name for cell in cells for name in re.findall(r"`([^`]+)`", cell)}


def words(text: str) -> set[str]:
    """Every word inside backticks."""
    return {w for code in re.findall(r"`([^`\n]+)`", text) for w in re.findall(r"[\w.-]+", code)}


def example(name: str) -> str:
    """The page's first YAML block."""
    found = re.search(r"```yaml[^\n]*\n(.*?)```", page(name), flags=re.DOTALL)
    assert found, f"{name}.md has no YAML example"
    return found.group(1)


def names(cls: Any) -> set[str]:
    """A dataclass's fields."""
    return {f.name for f in fields(cls)}


def test_run_file_keys(tmp_path):
    assert names(RunFile) - {"path"} == set(RUN_KEYS)
    (tmp_path / "run.yaml").write_text("nosuchkey: 1\n")
    with pytest.raises(MipwrightError) as err:
        RunFile.load(tmp_path / "run.yaml")
    known = re.search(r"nosuchkey: unknown key \(known: (.*)\)", str(err.value))
    assert known
    taken = set(known.group(1).split(", ")) | set(RUN_KEYS.values()) | SECTIONS
    taken |= names(Identity) | (names(Parent) - {"activity_id", "experiment_id", "mip_era"})
    assert keys(page("run-file")) == taken


def test_run_file_example_loads(tmp_path):
    (tmp_path / "run.yaml").write_text(example("run-file"))
    (tmp_path / "recipes.yaml").write_text(example("recipes"))
    assert len(RunFile.load(tmp_path / "run.yaml").select) == 5


def test_model_description_keys():
    text = page("model-description")
    taken = {"name", "calendar", "reader", "grids", "streams", "variables", "notes"}
    taken |= {"derived", "recipe"}
    taken |= (names(Grid) - {"name"}) | {*model.STREAM_FACTS, *model.VARIABLE_FACTS}
    assert keys(text) == taken | names(Correction) | names(Fill) | names(Mask) | names(Note)
    values = {*model.LAYOUTS, *model.FREQUENCIES, *timemethod.METHODS, *canonical.LEVEL_KINDS}
    assert values - words(text) == set()


def test_model_description_example_loads():
    described = ModelDescription.from_mapping(yaml.safe_load(example("model-description")))
    assert described.inputs() == ["sst", "sst@ocean_mon"]


def test_operations():
    text = page("recipes")
    headings = dict(re.findall(r"^### `(\w+)\((.*)\)`$", text, flags=re.MULTILINE))
    assert set(headings) == set(BUILTIN)
    for name, op in BUILTIN.items():
        parameters = [
            p.name if p.default is p.empty else f"{p.name}={p.default!r}"
            for p in inspect.signature(op.function).parameters.values()
        ]
        # evaluate passes the periods, the bounds, the paths, the region's cells and the moves
        given = ["periods"] * op.resamples_time + ["bounds"] * op.layer_bounds
        given += ["paths"] * op.follows_paths + ["inside"] * op.over_region
        given += ["moves"] * op.moves_cells
        parameters = [p for p in parameters if p not in given]
        assert headings[name].replace('"', "'") == ", ".join(parameters)


def test_recipe_examples_parse():
    variables = {"2t", "tisr", "tsr", "NPPn", "NPPd", "DFe", "a_ice"}
    for text in yaml.safe_load(example("recipes")).values():
        assert parse(text, variables, BUILTIN).inputs


def test_canonical_names():
    text = page("canonical-form")
    needed = {*canonical.DIMS, *canonical.SUPPORT, *canonical.LEVEL_KINDS, *timemethod.METHODS}
    needed |= {canonical.ACCUMULATED, timemethod.ATTR, "units", "positive", "level_kind"}
    assert needed - words(text) == set()


def test_cli_commands_and_options(capsys):
    def usage(*command: str) -> str:
        assert main([*command, "--help"]) == 0
        return capsys.readouterr().out

    text = page("cli")
    options = set(re.findall(r"--\w+", usage()))
    for command in commands(app):
        assert f"`mipwright {command}" in text
        options |= set(re.findall(r"--\w+", usage(command)))
        for action in commands(app[command]):
            assert f"`mipwright {command} {action}" in text
            options |= set(re.findall(r"--\w+", usage(command, action)))
    assert {k.split()[0] for k in keys(text) if k.startswith("--")} == options


def test_python_interfaces_and_kit():
    text = page("python")
    taken = {*GROUPS, *names(Operation), *names(Geometry), *conformance.READER_CHECKS}
    empty = ModelDescription(name="m", calendar="noleap", reader="none")
    taken |= {r.name for r in conformance.check_model(empty, {})}
    for protocol in (model.Reader, model.FileFinder, model.GridProvider, AxisKind):
        assert protocol.__name__ in words(text)
        taken |= {n for n in vars(protocol) if not n.startswith("_")}
        taken |= set(protocol.__annotations__)
    taken |= {
        n
        for n, f in inspect.getmembers(conformance, inspect.isfunction)
        if f.__module__ == "mipwright.conformance" and not n.startswith("_")
    }
    assert taken - words(text) == set()
    assert set(LAYERS) - words(text) == set()


def test_what_the_example_plugin_uses_is_on_the_page():
    """The page says that everything else is internal, and people start from the example."""
    known = words(page("python"))
    used = set()
    for file in sorted((PAGES.parents[1] / "examples" / "awiesm3" / "src").rglob("*.py")):
        tree = ast.parse(file.read_text(encoding="utf-8"))
        modules = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                used |= {a.name for a in node.names if a.name.split(".")[0] == "mipwright"}
            elif isinstance(node, ast.ImportFrom) and node.module == "mipwright":
                modules |= {a.asname or a.name for a in node.names}
                used |= {f"mipwright.{a.name}" for a in node.names}
            elif isinstance(node, ast.ImportFrom) and (node.module or "").startswith("mipwright."):
                used |= {str(node.module), *(a.name for a in node.names)}
        used |= {
            node.attr
            for node in ast.walk(tree)
            if isinstance(node, ast.Attribute)
            and isinstance(node.value, ast.Name)
            and node.value.id in modules
        }
    assert {"mipwright.canonical", "TIME", "resolve"} <= used
    known |= {name.removesuffix(".from_yaml") for name in known}
    assert used - known == set()


def missing(branded: str, kinds: Mapping[str, Claim]) -> str:
    """What stands between mipwright and an output of the data request; "" for nothing."""
    for horizontal in ("regular_xy", "unstructured_xy"):
        try:
            levels = {
                "olevel": "depth_coord",
                "alevel": "alternate_hybrid_sigma",
                "alevhalf": "alternate_hybrid_sigma_half",
            }
            compile_variable(branded, horizontal=horizontal, kinds=kinds, levels=levels)
        except MipwrightError as err:
            if "no vendored table" in err.message:
                return "table"
            return "axis or region"
    frequency = branded.split(".")[3]
    return "" if frequency in {*_TIME_RANGE, "fx"} else "frequency"


def test_status_counts():
    """The numbers on the status page: every output of the data request, compiled."""
    kinds = {name: kind.claims for name, kind in Plugins.installed().kinds.items()}
    outputs = sorted(tables._descriptions())
    found = Counter(missing(b, kinds) for b in outputs)
    status = (PAGES.parent / "status.md").read_text(encoding="utf-8")
    assert f"has {len(outputs)} outputs. For {found['']} of them" in status
    describe = status.split("## What it can describe")[1]
    rows = [int(n) for n in re.findall(r"^\| (\d+) \| \*\*", describe, flags=re.MULTILINE)]
    parts = [n for k in ("table", "axis or region", "frequency") if (n := found[k])]
    assert rows == parts
    picture = (PAGES.parent / "assets" / "i17-coverage.svg").read_text(encoding="utf-8")
    drawn = re.findall(r'<text class="h"[^>]*>(\d+)</text>', picture)
    assert [int(n) for n in drawn] == [found[""], *parts]


def test_status_evidence_adds_up():
    """The table of what was written against AWI-ESM3's recipes, and the totals above it."""
    status = (PAGES.parent / "status.md").read_text(encoding="utf-8")
    section = status.split("## What it has written")[1].split("## What it can describe")[0]
    written = sum(int(n) for n in re.findall(r"^\| (\d+) ", section, flags=re.MULTILINE))
    recipes = yaml.safe_load(AWIESM3_RECIPES.read_text(encoding="utf-8"))
    assert written == len(recipes)
    kinds = {name: kind.claims for name, kind in Plugins.installed().kinds.items()}
    names = {b.split("@")[0] for b in recipes}  # an output on another grid is the same variable
    assert [b for b in names if b not in tables._descriptions() or missing(b, kinds)] == []
    levels = status.split("## How far each output has been tried")[1].split("## What it has")[0]
    counted = [int(n) for n in re.findall(r"^\| (\d+)", levels, flags=re.MULTILINE)]
    described = int(re.findall(r"For (\d+) of them", status)[0])
    assert counted == [described, written]


def test_every_decision_is_listed_in_order():
    page = (PAGES.parent / "development" / "decisions.md").read_text(encoding="utf-8")
    listed = re.findall(r"\.\./adr/([\w-]+\.md)", page)
    assert sorted(listed) == sorted(p.name for p in (PAGES.parent / "adr").glob("*.md"))
    for topic in page.split("\n## ")[1:]:
        records = re.findall(r"\.\./adr/([\w-]+\.md)", topic)
        assert records == sorted(records), f"not in order under {topic.splitlines()[0]}"
