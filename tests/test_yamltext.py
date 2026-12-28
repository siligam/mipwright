"""A name that is there twice in a YAML file is found, at any depth."""

import pytest
import yaml

from mipwright.yamltext import parse


def test_every_repeated_name_is_found_with_its_lines():
    text = "a: 1\nb:\n  c: 1\n  c: 2\n  c: 3\nd:\n  - {e: 1, f: 2}\n  - e: 1\n    e: 2\na: 4\n"
    data, problems = parse(text)
    assert data == yaml.safe_load(text)
    assert problems == [
        "a: there 2 times, on lines 1 and 10",
        "b.c: there 3 times, on lines 3, 4 and 5",
        "d.1.e: there 2 times, on lines 8 and 9",
    ]


def test_quotes_make_no_other_name():
    assert parse("a: 1\n'a': 2\n")[1] == ["a: there 2 times, on lines 1 and 2"]


def test_an_anchor_is_looked_at_once():
    assert parse("x: &x {k: 1, k: 2}\ny: *x\nz: {<<: *x, k: 3}\n")[1] == [
        "x.k: there 2 times, on lines 1 and 1"
    ]


def test_an_empty_text_and_a_mistake_are_as_in_pyyaml():
    assert parse("# nothing\n") == (None, [])
    with pytest.raises(yaml.YAMLError):
        parse("a: [1\n")
