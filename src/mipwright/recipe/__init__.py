"""Recipes: the science, written as one expression over a model's variables.

A recipe says how to compute one output from canonical inputs, and nothing else: no renaming, no
bounds, no attributes (finishing does those from the spec). A direct variable is just the model
name. Names that aren't Python identifiers are written in backticks.

>>> ops = {"deaccumulate": None, "integrate": None}
>>> parse("`2t`", inputs={"2t"}, operations=ops).inputs
('2t',)
>>> r = parse("phyn + phyd + phyc_cocco", inputs={"phyn", "phyd", "phyc_cocco"}, operations=ops)
>>> r.inputs
('phyc_cocco', 'phyd', 'phyn')
>>> parse("integrat(level, pp) * 12.01", inputs={"pp"}, operations=ops)
Traceback (most recent call last):
...
mipwright.errors.MipwrightError: [recipe] 'integrat(level, pp) * 12.01': 2 problems
  - no operation 'integrat'; did you mean 'integrate'?
  - no input 'level'; inputs: pp

Units are not written in a recipe: they are worked out from the inputs' units through each
operation (``recipe.evaluate.derive_units``), and finishing converts to the spec's units or
refuses.
"""

import ast
import copy
import difflib
import inspect
import re
from collections.abc import Callable, Collection, Iterable, Mapping
from dataclasses import dataclass
from typing import Any

import xarray as xr

from mipwright.errors import MipwrightError
from mipwright.units import Unit

OperationFunction = Callable[..., xr.DataArray]
UnitsFunction = Callable[..., Unit]
"""How an operation changes units: the inputs' units (positional) and the call's keywords in,
the result's units out. Raises ``MipwrightError`` for units it can't take."""

_BACKTICK = re.compile(r"`([^`]+)`")
_ARITHMETIC = (ast.Add, ast.Sub, ast.Mult, ast.Div)


@dataclass(frozen=True)
class Operation:
    """A named function of canonical data arrays, usable in recipes. Registered under
    ``mipwright.operations``. ``function`` must keep data lazy and do no I/O; ``units`` says
    what it does to units, so a recipe's units are known before any data is read. Each array it
    gets has its ``units`` attribute set, also when it is the result of an expression.

    An operation that ``resamples_time`` (``time_mean``) makes a new time axis: evaluate works
    out its periods from the input's time bounds and the output's frequency first, passes them
    as the last positional argument, and gives the result the periods' time bounds (ADR 0017).
    ``time_method`` is what it makes of each period (``time_max``: ``maximum``); only an output
    whose last ``time:`` method is the same can use it (ADR 0039). One that makes ``point`` values
    (``take_snapshots``) picks time steps by their times, and its result has no bounds (ADR 0094).

    An operation that needs the ``step_before`` (``time_change``) takes each time step together with
    the one before it. The run reads one step more at its start, and leaves it out of the result
    (ADR 0072).

    In a ``weighted`` one (``weighted_time_mean``) the second argument is a weight for each time
    step of the first. A step of weight 0 doesn't count, also if the first has no value there, so
    the first can be missing outside a mask that changes (ADR 0076).

    One that needs the ``layer_bounds`` (``weighted_depth_mean``) gets those of the input's levels
    as the last positional argument, ``level`` by ``bound``; a recipe is refused without them
    (ADR 0080).

    One that ``follows_paths`` (``across_latitudes``, ``overturning``) gets the grid's paths as the
    last positional argument, a dataset with the variables in ``canonical.PATH_PARTS``. Its result
    is on the paths' latitudes and basins, not on the grid (ADR 0086). A grid can also say where the
    basins are open to each other (``OPENING_PARTS``) and where its cells are (``CELL_PARTS``); they
    are in the same dataset, for ``through_openings`` and ``overturning_by_density`` (ADR 0090).

    One that works ``over_region`` (``region_sum``) gets the cells of the output's region as the
    last positional argument: true or false for each, on the horizontal dimension of their
    latitude (ADR 0091).

    One that ``moves_cells`` (``regrid_mean``) takes values from the cells of their grid to those of
    the grid that the model description names for it (``moves_to``). It gets which cells go where as
    the last positional argument, a dataset with the variables in ``canonical.MOVE_PARTS``, and its
    result is on the other grid. If a recipe has one, every input has to be inside one (ADR 0098).

    An operation that is not ``linear`` (``wind_speed``) gives something else on means than the
    mean of what it gives on single steps, so averaging comes last. A run warns where a recipe or
    its inputs do it the other way round (``non_linear_uses``, ADR 0030)."""

    name: str
    function: OperationFunction
    units: UnitsFunction
    description: str
    resamples_time: bool = False
    step_before: bool = False
    linear: bool = True
    time_method: str = "mean"
    weighted: bool = False
    layer_bounds: bool = False
    follows_paths: bool = False
    over_region: bool = False
    moves_cells: bool = False


@dataclass(frozen=True)
class Recipe:
    """A parsed recipe. ``tree`` is the expression with backtick names replaced by ``names``'s
    keys; ``inputs`` and ``operations`` are what it uses, sorted."""

    text: str
    tree: ast.Expression
    names: Mapping[str, str]
    inputs: tuple[str, ...]
    operations: tuple[str, ...]


def parse(
    text: str,
    inputs: Collection[str],
    operations: Mapping[str, Any],
    fields: Collection[str] = (),
) -> Recipe:
    """Parse and check a recipe against the model's variables and the known operations.

    Every unknown name, unknown operation and unsupported piece of syntax is reported at once.
    Allowed: names, numbers, ``+ - * /``, unary minus, parentheses, calls of operations with
    positional names or expressions and keyword numbers or strings.
    ``fields``: the inputs that are the grid's own and have no time axis. Only they may stand beside
    an operation over time (ADR 0083).
    """
    names: dict[str, str] = {}

    def quote(match: re.Match[str]) -> str:
        key = f"_v{len(names)}"
        names[key] = match.group(1)
        return key

    try:
        tree = ast.parse(_BACKTICK.sub(quote, text).strip(), mode="eval")
    except SyntaxError as err:
        raise MipwrightError("recipe", f"{text!r}: not an expression ({err.msg})") from err
    problems: list[str] = []
    used_inputs: set[str] = set()
    used_ops: set[str] = set()
    _walk(tree.body, names, inputs, operations, used_inputs, used_ops, problems)
    problems += _one_time_axis(tree.body, names, operations, fields)
    problems += _one_grid(tree.body, names, operations)
    if problems:
        unique = list(dict.fromkeys(problems))
        n = len(unique)
        raise MipwrightError("recipe", f"{text!r}: {n} problem{'s' * (n != 1)}", tuple(unique))
    return Recipe(text, tree, names, tuple(sorted(used_inputs)), tuple(sorted(used_ops)))


def _walk(
    node: ast.expr,
    names: Mapping[str, str],
    inputs: Collection[str],
    operations: Mapping[str, Any],
    used_inputs: set[str],
    used_ops: set[str],
    problems: list[str],
) -> None:
    def walk(child: ast.expr) -> None:
        _walk(child, names, inputs, operations, used_inputs, used_ops, problems)

    match node:
        case ast.Name(id=key):
            name = names.get(key, key)
            if name in inputs:
                used_inputs.add(name)
            else:
                problems.append(f"no input {name!r}; {_hint(name, inputs, 'inputs')}")
        case ast.Constant(value=int() | float() as number) if not isinstance(number, bool):
            pass
        case ast.BinOp(op=op, left=left, right=right) if isinstance(op, _ARITHMETIC):
            walk(left)
            walk(right)
        case ast.UnaryOp(op=ast.USub(), operand=operand):
            walk(operand)
        case ast.Call(func=ast.Name(id=func), args=args, keywords=keywords):
            if func in operations:
                used_ops.add(func)
                problems += _call(func, operations[func], len(args), [k.arg for k in keywords])
            else:
                problems.append(f"no operation {func!r}; {_hint(func, operations, 'operations')}")
            for arg in args:
                walk(arg)
            for kw in keywords:
                value = kw.value.value if isinstance(kw.value, ast.Constant) else None
                if isinstance(value, bool) or not isinstance(value, int | float | str):
                    problems.append(f"{func}({kw.arg}=...): keyword values must be numbers or text")
        case _:
            problems.append(f"not allowed in a recipe: {_source(node, names)!r}")


def _call(name: str, op: Any, args: int, keywords: list[str | None]) -> list[str]:
    """What is wrong with a call by the operation's own signature: too few or too many inputs, a
    keyword it doesn't have or one that is missing.

    >>> from mipwright.recipe.operations import BUILTIN
    >>> _call("time_mean", BUILTIN["time_mean"], 2, [])
    ['time_mean: takes 1 input, got 2']
    >>> _call("deaccumulate", BUILTIN["deaccumulate"], 1, ["perod"])
    ["deaccumulate: no 'perod'; did you mean 'period'?"]
    >>> _call("at_depth", BUILTIN["at_depth"], 1, [])
    ['at_depth: needs depth=...']
    """
    if not isinstance(op, Operation):
        return []
    parameters = list(inspect.signature(op.function).parameters.values())
    several = any(p.kind is p.VAR_POSITIONAL for p in parameters)
    anything = any(p.kind is p.VAR_KEYWORD for p in parameters)
    named = [p for p in parameters if p.kind not in (p.VAR_POSITIONAL, p.VAR_KEYWORD)]
    positional = [p for p in named if p.kind is not p.KEYWORD_ONLY]
    # what evaluate gives is not an input: the periods, the bounds, the paths, the region's cells
    given = op.resamples_time + op.layer_bounds + op.follows_paths + op.over_region
    if given := given + op.moves_cells:
        positional = positional[:-given]
        named = [p for p in named if p in positional or p.kind is p.KEYWORD_ONLY]
    problems = []
    options = [p.name for p in named if p.kind is not p.POSITIONAL_ONLY]
    for key in keywords:
        if key is not None and key not in options and not anything:
            known = [p.name for p in named if p.default is not p.empty]
            hint = _hint(key, known, "options") if known else "it has no options"
            problems.append(f"{name}: no {key!r}; {hint}")
    problems += [
        f"{name}: needs {p.name}=..."
        for p in named
        if p.kind is p.KEYWORD_ONLY and p.default is p.empty and p.name not in keywords
    ]
    # an option is given by its name, so it is not counted as an input
    needed = [p for p in positional if p.default is p.empty and p.name not in keywords]
    most = [p for p in positional if not isinstance(p.default, str | int | float | None)]
    most = [p for p in most if p.name not in keywords]
    if args < len(needed) or (args > len(most) and not several):
        n = len(needed)
        problems.append(f"{name}: takes {n} input{'s' * (n != 1)}, got {args}")
    return problems


def _one_time_axis(
    node: ast.expr,
    names: Mapping[str, str],
    operations: Mapping[str, Any],
    fields: Collection[str] = (),
) -> list[str]:
    """With an operation that resamples time (``time_mean``), every input with a time axis must be
    inside one, and none inside another: arithmetic on a resampled and a raw time axis would line up
    unequal axes and lose data without a word. The grid's ``fields`` have no time axis (ADR 0083).
    An operation that needs the ``step_before`` (``time_change``) goes with none of these, and not
    inside itself.

    >>> from mipwright.recipe.operations import BUILTIN
    >>> parse("time_mean(a) + b", {"a", "b"}, BUILTIN)
    Traceback (most recent call last):
    ...
    mipwright.errors.MipwrightError: [recipe] 'time_mean(a) + b': 1 problem
      - b: outside time_mean, on the input's time axis; put every input inside time_mean
    >>> parse("time_mean(a) + b", {"a", "b"}, BUILTIN, fields={"b"}).inputs
    ('a', 'b')
    """

    def called(call: ast.AST, what: str) -> str | None:
        """The operation called here, if it is one that ``what`` is true for."""
        if not (isinstance(call, ast.Call) and isinstance(call.func, ast.Name)):
            return None
        return call.func.id if getattr(operations.get(call.func.id), what, False) else None

    found: list[str] = []
    outside: list[str] = []
    problems: list[str] = []

    def visit(n: ast.AST, inside: str | None) -> None:
        op = called(n, "resamples_time")
        if op:
            found.append(op)
            if inside:
                problems.append(f"{op} inside {inside}: one operation over time at a time")
            inside = op
        if isinstance(n, ast.Name) and not inside:
            outside.append(names.get(n.id, n.id))
        for child in ast.iter_child_nodes(n):
            if isinstance(n, ast.Call) and child is n.func:
                continue
            visit(child, inside)

    visit(node, None)
    changes = [(n, op) for n in ast.walk(node) if (op := called(n, "step_before"))]
    for n, op in changes:
        within = [c for c in ast.walk(n) if c is not n]
        problems += [
            f"{inner} inside {op}: it would need two steps before"
            for c in within
            if (inner := called(c, "step_before"))
        ]
        if found:
            problems.append(f"{op} and {found[0]} in one recipe: not possible yet")
    if found and not changes:
        op = found[0]
        problems += [
            f"{name}: outside {op}, on the input's time axis; put every input inside {op}"
            for name in sorted(set(outside) - set(fields))
        ]
    return problems


def _one_grid(node: ast.expr, names: Mapping[str, str], operations: Mapping[str, Any]) -> list[str]:
    """With an operation that ``moves_cells`` (``regrid_mean``), every input must be inside one, and
    none inside another: what was moved is on other cells than what was not (ADR 0098).

    >>> from mipwright.recipe.operations import BUILTIN
    >>> parse("regrid_mean(a) + b", {"a", "b"}, BUILTIN)
    Traceback (most recent call last):
    ...
    mipwright.errors.MipwrightError: [recipe] 'regrid_mean(a) + b': 1 problem
      - b: outside regrid_mean, on the grid it comes from; put every input inside regrid_mean
    """
    found: list[str] = []
    outside: list[str] = []
    problems: list[str] = []

    def visit(n: ast.AST, inside: str | None) -> None:
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name):
            op = n.func.id
            if getattr(operations.get(op), "moves_cells", False):
                found.append(op)
                if inside:
                    problems.append(f"{op} inside {inside}: the cells are moved once")
                inside = op
            for arg in n.args:
                visit(arg, inside)
            return
        if isinstance(n, ast.Name) and not inside:
            outside.append(names.get(n.id, n.id))
        for child in ast.iter_child_nodes(n):
            visit(child, inside)

    visit(node, None)
    if found:
        problems += [
            f"{name}: outside {found[0]}, on the grid it comes from; put every input inside "
            f"{found[0]}"
            for name in sorted(set(outside))
        ]
    return problems


def apart(recipe: Recipe, operations: Mapping[str, Any]) -> tuple[Recipe, tuple[str, ...]]:
    """A recipe with operations over time in two steps: the text of each such call, and ``recipe``
    with the calls' results as its inputs, under these texts (ADR 0097).

    >>> from mipwright.recipe.operations import BUILTIN
    >>> r = parse("time_mean(a) - 2 * time_mean(`b@x`)", {"a", "b@x"}, BUILTIN)
    >>> rest, calls = apart(r, BUILTIN)
    >>> calls
    ('time_mean(a)', 'time_mean(`b@x`)')
    >>> rest.inputs, rest.operations
    (('time_mean(`b@x`)', 'time_mean(a)'), ())
    """
    calls: dict[str, str] = {}  # the text of each, and the name it has in the tree

    class Results(ast.NodeTransformer):
        def visit_Call(self, node: ast.Call) -> ast.AST:
            func = node.func.id if isinstance(node.func, ast.Name) else ""
            if getattr(operations.get(func), "resamples_time", False):
                key = calls.setdefault(_source(node, recipe.names), f"_r{len(calls)}")
                return ast.copy_location(ast.Name(key, ast.Load()), node)
            node.args = [self.visit(arg) for arg in node.args]
            return node

    tree = Results().visit(copy.deepcopy(recipe.tree))
    names = {**recipe.names, **{key: text for text, key in calls.items()}}
    functions = [n.func for n in ast.walk(tree) if isinstance(n, ast.Call)]
    called = {f.id for f in functions if isinstance(f, ast.Name)}
    used = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)} - called
    inputs = tuple(sorted(names.get(n, n) for n in used))
    return Recipe(recipe.text, tree, names, inputs, tuple(sorted(called))), tuple(calls)


def outside_region_sums(recipe: Recipe, operations: Mapping[str, Any]) -> tuple[str, ...]:
    """The inputs that are used outside an operation ``over_region``, sorted: their cells are not
    those of the output's region.

    >>> from mipwright.recipe.operations import BUILTIN
    >>> r = parse("region_sum(ice, area) / global_mean(ice, area)", {"ice", "area"}, BUILTIN)
    >>> outside_region_sums(r, BUILTIN)
    ('area', 'ice')
    >>> r = parse("time_mean(region_sum(ice, area))", {"ice", "area"}, BUILTIN)
    >>> outside_region_sums(r, BUILTIN)
    ()
    """
    found: set[str] = set()

    def visit(node: ast.AST) -> None:
        if isinstance(node, ast.Name):
            found.add(recipe.names.get(node.id, node.id))
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            if not getattr(operations.get(node.func.id), "over_region", False):
                for arg in node.args:
                    visit(arg)
        else:
            for child in ast.iter_child_nodes(node):
                visit(child)

    visit(recipe.tree.body)
    return tuple(sorted(found))


@dataclass(frozen=True)
class NonLinearUse:
    """One call of an operation that is not linear: every input under it, and those that a
    ``time_mean`` (or another operation over time) inside it takes first. Both sorted."""

    operation: str
    inputs: tuple[str, ...]
    averaged: tuple[str, ...]


def non_linear_uses(recipe: Recipe, operations: Mapping[str, Any]) -> tuple[NonLinearUse, ...]:
    """Every call in ``recipe`` of an operation that is not linear, outermost first (ADR 0030).

    >>> from mipwright.recipe.operations import BUILTIN
    >>> for text in ("time_mean(wind_speed(u, v))", "wind_speed(time_mean(u), time_mean(v))"):
    ...     print(non_linear_uses(parse(text, {"u", "v"}, BUILTIN), BUILTIN))
    (NonLinearUse(operation='wind_speed', inputs=('u', 'v'), averaged=()),)
    (NonLinearUse(operation='wind_speed', inputs=('u', 'v'), averaged=('u', 'v')),)
    """

    def called(node: ast.AST) -> str:
        return (
            node.func.id if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) else ""
        )

    def inputs(nodes: Iterable[ast.AST]) -> set[str]:
        """The inputs under ``nodes``; the names of operations are not inputs."""
        names = {n.id for node in nodes for n in ast.walk(node) if isinstance(n, ast.Name)}
        return {recipe.names.get(n, n) for n in names} & set(recipe.inputs)

    def averages(node: ast.AST) -> bool:
        op = operations.get(called(node))
        # picking snapshots changes no value, so it can come before or after
        return getattr(op, "resamples_time", False) and getattr(op, "time_method", "") != "point"

    uses = []
    for node in ast.walk(recipe.tree):
        if isinstance(node, ast.Call) and not getattr(operations.get(called(node)), "linear", True):
            means = [n for arg in node.args for n in ast.walk(arg) if averages(n)]
            uses.append(
                NonLinearUse(
                    called(node), tuple(sorted(inputs(node.args))), tuple(sorted(inputs(means)))
                )
            )
    return tuple(dict.fromkeys(uses))


def _source(node: ast.expr, names: Mapping[str, str]) -> str:
    """``node`` as the recipe wrote it, backtick names back in place of their keys.

    >>> parse("`2t` ** 2", inputs={"2t"}, operations={})
    Traceback (most recent call last):
    ...
    mipwright.errors.MipwrightError: [recipe] '`2t` ** 2': 1 problem
      - not allowed in a recipe: '`2t` ** 2'
    """
    text = ast.unparse(node)
    for key, name in names.items():
        text = re.sub(rf"\b{key}\b", f"`{name}`", text)
    return text


def _hint(name: str, known: Collection[str], what: str) -> str:
    """A close match among ``known``, case aside (``nppd`` finds ``NPPd``); else all of them.

    >>> _hint("nppd", ["NPPd", "NPPn", "DIC"], "inputs")
    "did you mean 'NPPd'?"
    """
    by_lower = {k.lower(): k for k in sorted(known)}
    close = difflib.get_close_matches(name.lower(), list(by_lower), n=1)
    if close:
        return f"did you mean {by_lower[close[0]]!r}?"
    return f"{what}: {', '.join(sorted(known)) or 'none'}"
