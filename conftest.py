"""``--part 2/3``: a part of the test files, so that CI can run them on several machines."""

from collections.abc import Sequence
from pathlib import Path

import pytest


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption(
        "--part",
        metavar="N/M",
        help="run part N of M: every M-th test file by name, so the parts together are all tests",
    )


def files_of(part: str, files: Sequence[Path]) -> set[Path]:
    """The files of ``part``. Each file is in one part only, and no file is in none."""
    number, _, parts = part.partition("/")
    if not (number.isdecimal() and parts.isdecimal() and 1 <= int(number) <= int(parts)):
        raise pytest.UsageError(f"--part {part}: give it as N/M, such as 2/3")
    return set(sorted(set(files))[int(number) - 1 :: int(parts)])


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    if not (part := config.getoption("--part")):
        return
    chosen = files_of(part, [item.path for item in items])
    config.hook.pytest_deselected(items=[item for item in items if item.path not in chosen])
    items[:] = [item for item in items if item.path in chosen]
