"""YAML as mipwright reads it: a name that is there twice is found (ADR 0065).

YAML forbids it, but PyYAML keeps the last one and says nothing, so the first recipe or variable
of that name would be lost.
"""

from typing import Any

import yaml

_MERGE = "tag:yaml.org,2002:merge"  # "<<", which takes in the keys of another mapping


def parse(text: str) -> tuple[Any, list[str]]:
    """The data in ``text``, and a problem for each name that one mapping has more than once, in
    the order of the file. The data has the last of them. Raises ``yaml.YAMLError`` as PyYAML does.

    >>> parse("tas: 2t\\npr: tp\\ntas: skt\\n")
    ({'tas': 'skt', 'pr': 'tp'}, ['tas: there 2 times, on lines 1 and 3'])

    The same name in another mapping is another name, and a key may replace one from ``<<``:

    >>> parse("a: &a {units: K}\\nb: {<<: *a, units: m}\\n")
    ({'a': {'units': 'K'}, 'b': {'units': 'm'}}, [])
    """
    loader = yaml.SafeLoader(text)
    try:
        top = loader.get_single_node()
        if top is None:
            return None, []
        problems = _repeated(top, "", set())  # before "<<" is resolved, which changes the nodes
        return loader.construct_document(top), problems
    finally:
        loader.dispose()


def _repeated(node: yaml.Node, where: str, seen: set[int]) -> list[str]:
    """The problems in ``node`` and below it; ``where`` is the way to it. A node with an anchor
    is looked at once, however often it is used."""
    if id(node) in seen:
        return []
    seen.add(id(node))
    if isinstance(node, yaml.SequenceNode):
        items = enumerate(node.value)
        return [p for i, item in items for p in _repeated(item, f"{where}{i}.", seen)]
    if not isinstance(node, yaml.MappingNode):
        return []
    lines: dict[tuple[str, str], list[int]] = {}
    below: list[str] = []
    for key, value in node.value:
        if isinstance(key, yaml.ScalarNode):
            if key.tag != _MERGE:
                lines.setdefault((key.tag, key.value), []).append(key.start_mark.line + 1)
            below += _repeated(value, f"{where}{key.value}.", seen)
    here = [
        f"{where}{name}: there {len(at)} times, on lines "
        f"{', '.join(map(str, at[:-1]))} and {at[-1]}"
        for (_, name), at in lines.items()
        if len(at) > 1
    ]
    return here + below
