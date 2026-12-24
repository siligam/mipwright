"""The pages that show the whole picture keep up with the code. A new command, module or entry in
the run record is easily written down on its own page only; these tests ask for the other places
too. What no test can see, prose and pictures, is on the list in docs/development/docs.md."""

import ast
import re
from pathlib import Path

import pytest

import mipwright
from mipwright.cli import main
from mipwright.recipe.operations import BUILTIN
from mipwright.run import RunFile

ROOT = Path(__file__).parents[1]
DOCS = ROOT / "docs"
SRC = Path(mipwright.__file__).parent

RUN_FILES = [
    (page.relative_to(DOCS), text)
    for page in sorted(DOCS.rglob("*.md"))
    for text in re.findall(
        r"^```yaml[^\n]*\n(.*?)^```", page.read_text("utf-8"), re.DOTALL | re.MULTILINE
    )
    if re.search(r"^model:", text, re.MULTILINE) and re.search(r"^identity:", text, re.MULTILINE)
]


def modules() -> list[str]:
    """The core's modules as the pages write them: ``run.py``, ``spec/``."""
    files = [p.name for p in SRC.glob("*.py") if not p.name.startswith("__")]
    return sorted(files + [f"{p.parent.name}/" for p in SRC.glob("*/__init__.py")])


def test_every_command_is_in_the_guide_and_the_readme(capsys):
    with pytest.raises(SystemExit):
        main(["--help"])
    found = re.search(r"\{([\w,]+)\}", capsys.readouterr().out)
    assert found
    guide = "".join(p.read_text("utf-8") for p in sorted((DOCS / "using").glob("*.md")))
    readme = (ROOT / "README.md").read_text("utf-8")
    commands = [f"mipwright {c}" for c in found[1].split(",")]
    assert {"guide": [c for c in commands if c not in guide]} == {"guide": []}
    assert {"README": [c for c in commands if c not in readme]} == {"README": []}


def test_every_module_is_in_the_design_and_in_agents_md():
    design = (DOCS / "design.md").read_text("utf-8")
    agents = (ROOT / "AGENTS.md").read_text("utf-8")
    assert {"design.md": [m for m in modules() if f"`{m}`" not in design]} == {"design.md": []}
    assert {"AGENTS.md": [m for m in modules() if f"`src/mipwright/{m}" not in agents]} == {
        "AGENTS.md": []
    }


def test_files_named_in_agents_md_are_there():
    agents = (ROOT / "AGENTS.md").read_text("utf-8")
    named = set(re.findall(r"`((?:src|tests|docs|examples)/[^`\s]+)`", agents))
    assert len(named) > 30
    assert sorted(n for n in named if not list(ROOT.glob(n.rstrip("/")))) == []


def test_there_are_run_files_to_try():
    assert len(RUN_FILES) >= 4


@pytest.mark.parametrize("text", [t for _, t in RUN_FILES], ids=[str(p) for p, _ in RUN_FILES])
def test_run_files_on_the_pages_load(text, tmp_path):
    (tmp_path / "run.yaml").write_text(text)
    recipes = re.search(r"^recipes: (\S+)", text, re.MULTILINE)
    assert recipes
    (tmp_path / recipes[1]).parent.mkdir(parents=True, exist_ok=True)
    (tmp_path / recipes[1]).write_text('atmos.tas.tavg-h2m-hxy-u.mon.glb: "`2t`"\n')
    RunFile.load(tmp_path / "run.yaml")


def record_entries() -> set[str]:
    """The names of a run record's entries, from the code: some are there only in rare runs."""

    def entries(node: ast.expr) -> set[str]:
        if isinstance(node, ast.IfExp):
            return entries(node.body) | entries(node.orelse)
        if not isinstance(node, ast.Dict):
            return set()
        found = set()
        for key, value in zip(node.keys, node.values, strict=True):
            if key is None:  # **{...}
                found |= entries(value)
            elif isinstance(key, ast.Constant):
                found.add(str(key.value))
        return found

    found = set()
    for function in ast.walk(ast.parse((SRC / "run.py").read_text("utf-8"))):
        if not isinstance(function, ast.FunctionDef):
            continue
        for node in ast.walk(function):
            returned = function.name == "planned_record" and isinstance(node, ast.Return)
            assigned = isinstance(node, ast.Assign) and any(
                isinstance(t, ast.Name) and t.id == "record" for t in node.targets
            )
            if (returned or (function.name == "_prepare" and assigned)) and node.value:
                found |= entries(node.value)
    return found


def test_every_record_entry_is_explained():
    entries = record_entries()
    assert {"recipe", "grid_path", "values", "assumed_start"} <= entries
    entries |= {name for name, op in BUILTIN.items() if op.resamples_time}
    page = (DOCS / "using" / "records.md").read_text("utf-8")
    explained = set()
    for cell in re.findall(r"^\| ((?:`\w+`(?:, )?)+) \|", page, re.MULTILINE):
        explained |= set(re.findall(r"`(\w+)`", cell))
    explained |= set(re.findall(r"^\*\*`(\w+)`\*\*", page, re.MULTILINE))
    assert sorted(entries - explained) == []


def test_links_in_pictures_work():
    """A plain ``href`` in an inline SVG stops the site's script, and with it every link after it.
    The build doesn't check where these links go, so this does."""
    for page in sorted(DOCS.rglob("*.md")):
        address = page.parent if page.name == "index.md" else page.with_suffix("")
        for name in re.findall(r'^--8<-- "(.+\.svg)"', page.read_text("utf-8"), re.MULTILINE):
            picture = (DOCS / "assets" / name).read_text("utf-8")
            assert not re.search(r"<a\s+href=", picture), f"{name}: write xlink:href"
            for link in re.findall(r'<a\s+xlink:href="([^"#]+)', picture):
                target = (address / link).resolve()
                assert target.with_suffix(".md").is_file() or (target / "index.md").is_file(), (
                    f"{name} on {page.relative_to(DOCS)}: no page {link}"
                )


def test_every_word_in_the_glossary_is_used():
    glossary = (ROOT / "includes" / "glossary.md").read_text("utf-8")
    words = re.findall(r"^\*\[(.+?)\]: \S", glossary, re.MULTILINE)
    assert len(words) > 10
    pages = "".join(p.read_text("utf-8") for p in sorted(DOCS.rglob("*.md")))
    assert [w for w in words if not re.search(rf"\b{re.escape(w)}\b", pages)] == []
