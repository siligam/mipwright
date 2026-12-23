"""Which code made a file, for the run record (ADR 0032): a version number stays the same while
the code changes, so the record also has a hash of the source and, where there is one, the git
commit.

>>> of_package("mipwright")["source"][:7]
'sha256:'
"""

import hashlib
import subprocess
from functools import cache
from importlib.util import find_spec
from pathlib import Path


def of_text(text: str) -> str:
    """A short hash of ``text``.

    >>> of_text("t_2m"), of_text("t_2m ")
    ('sha256:28a812faf636e95a', 'sha256:dade028a0b1912c2')
    """
    return "sha256:" + hashlib.sha256(text.encode()).hexdigest()[:16]


@cache
def of_package(name: str) -> dict[str, str]:
    """``source`` (a hash of the package's Python files, by their paths in it) and
    ``commit`` (with ``+changes`` if the files differ from it) of an importable package. What
    can't be found out is left out."""
    found: dict[str, str] = {}
    spec = find_spec(name)
    if spec is None or spec.origin is None:
        return found
    origin = Path(spec.origin)
    files = {origin.name: origin}
    if spec.submodule_search_locations:
        files = {str(p.relative_to(origin.parent)): p for p in origin.parent.rglob("*.py")}
    digest = hashlib.sha256()
    for relative, file in sorted(files.items()):
        content = file.read_bytes()
        digest.update(f"{relative}\0{len(content)}\0".encode() + content)
    found["source"] = "sha256:" + digest.hexdigest()[:16]
    if commit := _commit(origin):
        found["commit"] = commit
    return found


def _commit(origin: Path) -> str | None:
    """The commit of the repository that tracks ``origin``; None without git or without one. An
    installed package can lie inside someone else's repository, which doesn't track it."""

    def git(*args: str) -> str:
        done = subprocess.run(
            ["git", "-C", str(origin.parent), *args],
            capture_output=True,
            text=True,
            timeout=10,
            check=True,
        )
        return done.stdout.strip()

    try:
        git("ls-files", "--error-unmatch", origin.name)
        changed = git("status", "--porcelain", "--", "*.py")
        return git("rev-parse", "--short=12", "HEAD") + ("+changes" if changed else "")
    except OSError, subprocess.SubprocessError:
        return None
