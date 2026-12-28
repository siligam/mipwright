"""The layers depend in one direction only (docs/design.md); an import against it fails here."""

import ast
from pathlib import Path

import pytest

SRC = Path(__file__).parents[1] / "src" / "mipwright"

# module (or package) -> the mipwright modules it may import
ALLOWED: dict[str, set[str]] = {
    "errors": set(),
    "findings": set(),
    "yamltext": set(),
    "units": {"errors"},
    "timemethod": {"errors"},
    "fingerprint": set(),
    "history": set(),
    "resources": set(),
    "schedule": set(),
    "summary": set(),
    "canonical": {"errors"},
    "region": {"errors", "findings"},
    "spec": {"errors", "findings", "region", "units"},
    "mip": {"errors", "plugins", "spec"},
    "mips": {"errors", "mip", "spec"},  # one package per era; nothing imports them
    "model": {"errors", "canonical", "region", "timemethod", "units", "yamltext"},
    "recipe": {"errors", "canonical", "units"},
    "kinds": {"errors", "findings", "canonical", "spec", "units"},
    "finish": {"errors", "findings", "canonical", "region", "spec", "kinds", "units"},
    "write": {"errors", "finish", "kinds", "mip", "spec"},
    "plugins": {"errors"},
    "runfile": {"errors", "mip", "yamltext"},
    "stages": {
        "mip",
        "canonical",
        "errors",
        "finish",
        "kinds",
        "model",
        "plugins",
        "recipe",
        "region",
        "runfile",
        "spec",
        "timemethod",
        "units",
        "write",
    },
    "provenance": {
        "mip",
        "__init__",
        "errors",
        "fingerprint",
        "model",
        "plugins",
        "runfile",
        "spec",
        "stages",
    },
    "workers": {"errors", "mip", "resources", "stages"},
    "run": {
        "__init__",
        "errors",
        "history",
        "model",
        "provenance",
        "resources",
        "runfile",
        "schedule",
        "spec",
        "stages",
        "summary",
        "timemethod",
        "units",
        "workers",
        "write",
    },
    "diagnose": {
        "mip",
        "canonical",
        "errors",
        "finish",
        "provenance",
        "runfile",
        "schedule",
        "spec",
        "stages",
        "timemethod",
        "units",
        "workers",
        "write",
    },
    "explain": {"mip", "model", "runfile", "stages"},
    "interactive": {"canonical", "errors", "finish", "mip", "recipe", "spec", "stages"},
    "status": {"errors", "history", "mip", "provenance", "runfile", "stages", "write"},
    "measures": {"errors", "mip", "model", "run", "runfile", "spec", "stages"},
    "compare": {"errors", "provenance", "summary"},
    "crosscheck": {"compare", "errors", "schedule", "workers"},
    "record": {"errors"},
    "conformance": {
        "canonical",
        "errors",
        "findings",
        "mip",
        "model",
        "stages",
        "timemethod",
        "units",
    },
    "versions": {"errors", "mip", "yamltext"},
    "cli": {
        "mip",
        "__init__",
        "compare",
        "crosscheck",
        "diagnose",
        "errors",
        "explain",
        "measures",
        "plugins",
        "provenance",
        "record",
        "run",
        "runfile",
        "spec",
        "status",
        "versions",
        "watch",
    },
    "watch": {"errors", "history", "status"},
    "__init__": {"errors"},
    "__main__": {"cli"},
}


def _layer(path: Path) -> str:
    return path.relative_to(SRC).parts[0].removesuffix(".py")


def _imports(path: Path) -> set[str]:
    found = set()
    for node in ast.walk(ast.parse(path.read_text())):
        names = []
        if isinstance(node, ast.Import):
            names = [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module == "mipwright":
            # "from mipwright import canonical" imports the module, not the package's __init__
            names = [
                f"mipwright.{a.name}" if _is_module(a.name) else "mipwright" for a in node.names
            ]
        elif isinstance(node, ast.ImportFrom) and node.module:
            names = [node.module]
        for name in names:
            if name == "mipwright":
                found.add("__init__")
            elif name.startswith("mipwright."):
                found.add(name.split(".")[1])
    return found


def _is_module(name: str) -> bool:
    return (SRC / f"{name}.py").is_file() or (SRC / name / "__init__.py").is_file()


MODULES = sorted(SRC.rglob("*.py"))


def test_every_module_has_a_layer():
    assert sorted({_layer(p) for p in MODULES} - ALLOWED.keys()) == []


@pytest.mark.parametrize("path", MODULES, ids=lambda p: str(p.relative_to(SRC)))
def test_imports_follow_the_layers(path):
    layer = _layer(path)
    assert _imports(path) - ALLOWED[layer] - {layer} == set()


def test_recipes_dont_know_the_spec():
    """Recipes are science on canonical data; what CMIP wants is finishing's business."""
    assert "spec" not in ALLOWED["recipe"]
    assert "kinds" not in ALLOWED["recipe"]


def test_core_names_no_mip_era():
    """What one era decides is in its profile, found through its entry point (ADR 0061)."""
    assert {_layer(p) for p in MODULES if "mips" in _imports(p)} <= {"mips"}
