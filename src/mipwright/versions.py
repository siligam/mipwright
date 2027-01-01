"""The ``mipwright versions`` commands: which tables and vocabularies are installed, installing one,
and moving a run file to the newest (ADR 0024). The MIP profile knows where they come from; the run
file is edited here. Nothing else in mipwright uses the network.
"""

from collections.abc import Callable, Mapping
from pathlib import Path
from shutil import copymode
from typing import Any

import yaml

from mipwright import mip, yamltext
from mipwright.errors import MipwrightError

Progress = Callable[[str], None]


def listing() -> str:
    """The tables and vocabularies there are, and which ones a run file that names none gets."""
    return mip.active().listing()


def install(version: str | None = None, progress: Progress = lambda _: None) -> str:
    """Install ``version``, or without it what a run file that names none needs. Says what is there
    now."""
    return mip.active().install(version, progress)


def update(path: Path, progress: Progress = lambda _: None) -> str:
    """Install the newest tables and vocabulary and write their numbers into the run file at
    ``path``."""
    try:
        with open(path, encoding="utf-8", newline="") as file:  # keep its line ends
            text = file.read()
    except (OSError, UnicodeDecodeError) as err:
        raise MipwrightError("edge", f"{path}: {err}") from err
    before = _load(text, path).get("cmip") or {}
    profile = mip.use(str(before.get("era", mip.DEFAULT)))
    new = profile.newest()
    changed = with_versions(text, new, path)  # refused before anything is downloaded
    done = [profile.install(version, progress) for version in new.values()]
    if {k: before.get(k) for k in new} == new:
        return "\n".join([*done, f"{path} already names them"])
    _replace_text(path, changed)
    tested = profile.tested()
    was = ", ".join(f"{k} {before.get(k) or f'none, so {tested[k]}'}" for k in new)
    return "\n".join([*done, f"{path} now names them (before: {was})"])


def _replace_text(path: Path, text: str) -> None:
    """Write ``text`` to a file beside ``path`` and put it in its place, so the run file is whole
    whatever happens in between. A link stays one."""
    target = path.resolve()
    new = target.with_name(f".{target.name}.new")
    try:
        with open(new, "w", encoding="utf-8", newline="") as file:
            file.write(text)
        copymode(target, new)
        new.replace(target)
    except OSError as err:
        new.unlink(missing_ok=True)
        raise MipwrightError("edge", f"{path}: can't write it: {err}") from err


def _load(text: str, path: Path) -> dict[Any, Any]:
    try:
        data, repeated = yamltext.parse(text)
    except yaml.YAMLError as err:
        raise MipwrightError("edge", f"{path}: {err}") from err
    if not isinstance(data, dict):
        raise MipwrightError("edge", f"{path}: expected a mapping at the top")
    if repeated:
        raise MipwrightError("edge", f"{path}: problems in the run file", tuple(repeated))
    if not isinstance(data.get("cmip"), dict | None):
        raise MipwrightError("edge", f"{path}: cmip: expected a mapping (era, tables, vocabulary)")
    return data


def with_versions(text: str, new: Mapping[str, str], path: Path = Path("run.yaml")) -> str:
    """A run file's text with ``cmip.tables`` and ``cmip.vocabulary`` set as ``new`` says;
    everything else, comments too, stays.

    >>> old = "model: m  # ours\\ncmip:\\n  vocabulary: 2.5.13  # old"
    >>> print(with_versions(old, {"vocabulary": "2.5.12"}))
    model: m  # ours
    cmip:
      vocabulary: 2.5.12  # old
    """
    want = _load(text, path)
    want["cmip"] = {**(want.get("cmip") or {}), **new}
    try:
        changed = text
        for key, version in reversed(list(new.items())):  # each goes in on top
            changed = _edited(changed, key, version)
        same = yaml.safe_load(changed) == want
    except yaml.YAMLError:
        same = False
    if not same:
        lines = ", ".join(f"{k}: {v}" for k, v in new.items())
        raise MipwrightError(
            "edge",
            f"{path}: can't change this layout safely; write it yourself: cmip: {{{lines}}}",
        )
    return changed


def _edited(text: str, key: str, version: str) -> str:
    """One edit, at the places the YAML parser reports; ``with_versions`` checks the result."""
    end = "\r\n" if "\r\n" in text else "\n"
    top: Any = yaml.compose(text, Loader=yaml.SafeLoader)
    cmip = _value(top, "cmip")
    if cmip is None:
        gap = "" if text.endswith("\n") else end
        return f"{text}{gap}cmip:{end}  {key}: {version}{end}"
    if not isinstance(cmip, yaml.MappingNode):  # "cmip:" with nothing in it
        at = cmip.start_mark.index
        return f"{text[:at]}{end}  {key}: {version}{text[cmip.end_mark.index :]}"
    old = _value(cmip, key)
    if old is not None:
        gap = "" if text[old.start_mark.index - 1].isspace() else " "  # "tables:" and no value
        return f"{text[: old.start_mark.index]}{gap}{version}{text[old.end_mark.index :]}"
    if not cmip.value:  # "cmip: {}"
        return (
            f"{text[: cmip.start_mark.index]}{{{key}: {version}}}" + (text[cmip.end_mark.index :])
        )
    first = cmip.value[0][0].start_mark
    then = ", " if cmip.flow_style else end + " " * first.column
    return f"{text[: first.index]}{key}: {version}{then}{text[first.index :]}"


def _value(node: Any, key: str) -> Any:
    return next((v for k, v in node.value if k.value == key), None)
