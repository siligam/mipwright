"""How a model variable was sampled in time, and whether that fits the output (ADR 0015).

The method is the word CF puts after ``time:`` in ``cell_methods``: ``mean``, ``point`` (an
instantaneous value), ``maximum``, ``minimum`` or ``sum``. A file may say it (XIOS writes
``online_operation``; its reader puts the method in the canonical attribute ``time_method``);
where it can't (ICON's output looks the same for means and snapshots), the model description
says it (``time_method: point``). Neither saying it, the method is assumed ``mean``, in the
open: like a bare ``1`` for units (ADR 0014), an assumption is shown, not refused.

An output's method is its first ``time:`` word, the innermost one: ``time: maximum within days
time: mean over days`` needs maxima. Each input with a time axis must have it.

>>> resolve("zos", None, "point")
Method(method='point', source='declared')
>>> resolve("tas", None, None)
Method(method='mean', source='assumed')
>>> output_method("area: mean time: maximum within days time: mean over days")
'maximum'
>>> output_method("area: mean where sea") is None
True
"""

import re
from collections.abc import Collection
from dataclasses import dataclass

from mipwright.errors import MipwrightError

METHODS = ("mean", "point", "maximum", "minimum", "sum")
ATTR = "time_method"
"""The canonical data variable attribute a reader sets when the file says the method."""
ASSUMED = "mean"

_TIME_WORD = re.compile(r"\btime: (\w+)")
_WITHIN_DAYS = re.compile(r"\btime: (\w+) within days time: \w+ over days")


@dataclass(frozen=True)
class Method:
    """A variable's time method and where it came from: ``file``, ``declared`` (the model
    description), ``assumed``, or ``derived`` (from what the input is made from)."""

    method: str
    source: str


def check(method: str, where: str) -> list[str]:
    """Problems with a method name (empty when it is one of ``METHODS``)."""
    if method in METHODS:
        return []
    return [f"{where}: {method!r}, one of {', '.join(METHODS)}"]


def resolve(name: str, found: str | None, declared: str | None) -> Method:
    """The method of ``name``: what the file says (``found``), else the description
    (``declared``), else assumed ``mean``. File and description disagreeing is an error: one of
    them is wrong, and only a person can say which.

    >>> resolve("tasmax", "maximum", "maximum")
    Method(method='maximum', source='file')
    >>> resolve("tasmax", "maximum", "mean")
    Traceback (most recent call last):
    ...
    mipwright.errors.MipwrightError: [model] tasmax: the file says time method 'maximum', ...
    """
    for value, what in ((found, "the file"), (declared, "the model description")):
        problems = check(value, f"{name}: {what} says time method") if value else []
        if problems:
            raise MipwrightError("model", problems[0])
    if found and declared and found != declared:
        raise MipwrightError(
            "model",
            f"{name}: the file says time method {found!r}, the model description {declared!r}",
        )
    if found:
        return Method(found, "file")
    if declared:
        return Method(declared, "declared")
    return Method(ASSUMED, "assumed")


def output_method(cell_methods: str) -> str | None:
    """The first ``time:`` method in ``cell_methods``; None when it has none (fixed fields)."""
    match = _TIME_WORD.search(cell_methods)
    return match.group(1) if match else None


def last_method(cell_methods: str) -> str | None:
    """The last ``time:`` method in ``cell_methods``, the outermost one: what an operation over time
    has to make for this output. A mean of maxima is not the maximum over a longer period, and
    an instantaneous value is only picked from others. None when it has none (fixed fields).

    >>> last_method("area: time: mean")
    'mean'
    >>> last_method("area: mean time: maximum within days time: mean over days")
    'mean'
    >>> last_method("area: mean time: maximum")
    'maximum'
    """
    return (_TIME_WORD.findall(cell_methods) or [None])[-1]


def of_daily_values(cell_methods: str) -> str | None:
    """The daily value an output is made of (``maximum`` for the mean of daily maxima), None for an
    output that isn't made of daily values.

    >>> of_daily_values("area: mean time: maximum within days time: mean over days")
    'maximum'
    >>> of_daily_values("area: mean time: maximum") is None
    True
    """
    match = _WITHIN_DAYS.search(cell_methods)
    return match.group(1) if match else None


def assumption(name: str, method: Method) -> str:
    """Why ``name``'s method is only assumed, or ``""``.

    >>> assumption("t_2m", Method("mean", "assumed"))
    "t_2m: neither the file nor the model description says how it was sampled; read as 'mean'"
    """
    if method.source != "assumed":
        return ""
    return (
        f"{name}: neither the file nor the model description says how it was sampled; "
        f"read as {method.method!r}"
    )


def fits(
    branded: str, methods: dict[str, Method], cell_methods: str, as_good: Collection[str] = ()
) -> None:
    """Every input's method is the output's, or an error naming each one that isn't. Inputs
    without a time axis are left out of ``methods`` by the caller. ``as_good``: means that are as
    good as the maxima or minima the output needs (``stages.means_for_extremes``).

    >>> fits("ocean.zos.tavg-u-hxy-sea.mon.glb", {"zos": Method("point", "declared")},
    ...      "area: mean where sea time: mean")
    Traceback (most recent call last):
    ...
    mipwright.errors.MipwrightError: [model] ocean.zos.tavg-u-hxy-sea.mon.glb: the output is ...
    """
    want = output_method(cell_methods)
    if want is None:
        return
    unfit = {n: m for n, m in sorted(methods.items()) if m.method != want and n not in as_good}
    wrong = [f"{name}: {m.method} ({m.source})" for name, m in unfit.items()]
    if wrong:
        only_means = {m.method for m in unfit.values()} == {"mean"}
        hint = (
            f"the {want} of some means is not the true one, unless each mean is a single time step "
            "of the model: then say so with time_step on the stream (ADR 0058)"
            if only_means and want in ("maximum", "minimum")
            else "if the method is wrong, fix time_method in the model description"
            if want != "mean" or all(m.method != "point" for m in methods.values())
            else "a mean is not made from instantaneous samples (ADR 0022): have the model "
            "write means, or use the output's point (tpt) version if the data request has one"
        )
        raise MipwrightError(
            "model",
            f"{branded}: the output is a time {want} ({cell_methods!r}); inputs sampled "
            f"otherwise can't make it ({hint})",
            tuple(wrong),
        )
