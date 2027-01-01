"""Write docs/data/outputs.json, which the page "Explore an output" shows.

    uv run python scripts/docs_outputs.py

It asks mipwright what it would do for every output that AWI-ESM3's plugin has a recipe for. It
reads no model output. The file is made each time the site is built and isn't in the repository,
so it is never older than the code.
"""

import json
import re
import sys
from pathlib import Path
from typing import Any

from awiesm3 import recipes

from mipwright.stages import Needs, Plugins, compile_spec, model_description, needs

MODEL = "awiesm3-lr"
TARGET = Path(__file__).resolve().parents[1] / "docs" / "data" / "outputs.json"


def everything() -> dict[str, Any]:
    """All outputs, and the streams, grids, kinds and operations they name."""
    found = Plugins.installed()
    model = model_description(found.models[MODEL], MODEL)
    written = recipes()
    return {
        "outputs": {name: output(needs(written, model, found, name), found) for name in written},
        "streams": {
            name: {"files": str(stream.files), "frequency": stream.frequency}
            for name, stream in model.streams.items()
        },
        "grids": {
            name: {
                "description": grid.description,
                "label": grid.label,
                "provider": grid.provider,
            }
            for name, grid in model.grids.items()
        },
        "kinds": {name: summary(kind) for name, kind in found.kinds.items()},
        "operations": anchors(),
    }


def output(need: Needs, found: Plugins) -> dict[str, Any]:
    """What the stages before any data is read say about one output."""
    spec = compile_spec(found, need)
    return {
        "title": spec.long_name,
        "units": spec.units,
        "cell_methods": spec.cell_methods,
        "axes": [[axis.table_axis or axis.kind, axis.kind] for axis in spec.axes],
        **made(need),
        "first": first(need),
    }


def made(need: Needs) -> dict[str, Any]:
    """What something is made from."""
    return {
        "recipe": need.recipe.text,
        "grid": need.grid.name,
        "fields": list(need.fields),
        "operations": list(dict.fromkeys(need.recipe.operations)),
        "inputs": [[v.name.split("@")[0], v.stream, v.reader] for v in need.variables],
    }


def first(need: Needs) -> dict[str, Any]:
    """What has to be there before the recipe, by name, each after what it needs in turn: inputs
    with a recipe of their own, masks with their limits, and terms of the levels' formula."""
    found: dict[str, Any] = {}
    for part in need.taken:
        for name, mask in part.masks.items():
            limits = part.grid.masks[name]
            found |= first(mask)
            found[name] = {"as": "mask", "above": limits.above, "below": limits.below, **made(mask)}
    for role, parts in (("input", need.derived), ("term", need.terms)):
        for name, part in parts.items():
            found |= first(part)
            found[name] = {"as": role, **made(part)}
    return found


def summary(kind: object) -> str:
    """The first sentence of a kind's module, without the kind's name."""
    text = " ".join((sys.modules[type(kind).__module__].__doc__ or "").split())
    match = re.match(r"Kind ``\w+``: (.+?)\.(?:\s|$)", text)
    if match is None:
        raise ValueError(f"{type(kind).__module__}: its docstring doesn't begin with its kind")
    return match[1].replace("``", "`")


def anchors() -> dict[str, str]:
    """Where the reference explains each operation: the anchor of its heading."""
    page = (TARGET.parents[1] / "reference" / "recipes.md").read_text("utf-8")
    return {
        name: re.sub(r"\s+", "-", re.sub(r"[^\w\s-]", "", name + rest).lower())
        for name, rest in re.findall(r"^### `(\w+)(\(.*\))`$", page, re.MULTILINE)
    }


if __name__ == "__main__":
    TARGET.parent.mkdir(exist_ok=True)
    data = everything()
    TARGET.write_text(json.dumps(data, separators=(",", ":"), ensure_ascii=False), "utf-8")
    print(f"{TARGET.name}: {len(data['outputs'])} outputs, {TARGET.stat().st_size // 1024} KB")
