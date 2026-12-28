"""Which CMIP7 tables and vocabularies are installed, and installing one (ADR 0024)."""

from collections.abc import Callable

from mipwright.errors import MipwrightError
from mipwright.mips.cmip7 import tables, tables_install, vocab

Progress = Callable[[str], None]


def listing() -> str:
    """The tables and vocabularies there are, and which ones a run file that names none gets.

    >>> print(listing())
    tables      ...DR-1.2.2.6-v1.0.1 (in the package), tested: the default...
    vocabulary  ...2.5.11 (universe 3.4.12), tested: the default...
    """
    found_tables = {tables.TAG: tables.damage(tables.store() / tables.TAG), **tables.installed()}
    lines = []
    for tag in sorted(found_tables, key=tables.order):
        line = f"tables      {tag}"
        if tag == tables.TAG:
            line += " (in the package), tested: the default"
            if found_tables[tag]:
                line += f", without its descriptions; run: {tables.install_command(tag)}"
        elif wrong := found_tables[tag]:
            line += f" damaged ({wrong}); run: {tables.install_command(tag)}"
        lines.append(line)
    found = vocab.installed()
    for version, universe in found.items():
        line = f"vocabulary  {version} "
        line += (
            f"(universe {universe})"
            if universe
            else f"without its universe; run: {vocab.install_command(version)}"
        )
        lines.append(line + (", tested: the default" if version == vocab.DB_VERSION else ""))
    if vocab.DB_VERSION not in found:
        lines.append(
            f"vocabulary  {vocab.DB_VERSION}, tested: the default, is not installed; "
            f"run: {vocab.install_command(vocab.DB_VERSION)}"
        )
    return "\n".join(lines)


def install(version: str | None = None, progress: Progress = lambda _: None) -> str:
    """Install ``version``: tables (``DR-...``) with their descriptions, or a vocabulary with its
    universe. Without it, what a run file that names no version needs: the tested vocabulary and
    the descriptions for the packaged tables. Says what is there now."""
    if version is None:
        return "\n".join(install(v, progress) for v in (tables.TAG, vocab.DB_VERSION))
    if tables.FIXED_TAG.fullmatch(version):
        tables_install.install(version, progress)
        if version == tables.TAG:
            return f"tables {version} are in the package, their descriptions are installed"
        return f"tables {version} are installed"
    if not vocab.FIXED_VERSION.fullmatch(version):
        raise MipwrightError(
            "edge",
            f"versions install: {version!r} is neither a vocabulary like {vocab.DB_VERSION} "
            f"nor tables like {tables.TAG}",
        )
    universe = vocab.install(version, progress)
    return f"vocabulary {version} (universe {universe}) is installed"


def newest() -> dict[str, str]:
    """The newest released tables and vocabulary, as a run file names them (network)."""
    return {"tables": tables_install.newest(), "vocabulary": vocab.newest()}
