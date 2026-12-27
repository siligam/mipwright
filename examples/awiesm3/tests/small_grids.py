"""Most tests write a few cells under the labels of AWI-ESM3's real grids, which a run refuses
(ADR 0049). This turns that check off, also in the worker processes of a run."""

import pytest

from mipwright import workers
from mipwright.mips.cmip7 import vocab

_use_versions = workers._use_versions


def _any_number(label: str) -> None:
    """Every label as if registered without a number of cells."""


def _worker(era: str, versions: dict[str, str]) -> None:
    _use_versions(era, versions)
    pytest.MonkeyPatch().setattr(vocab, "cells", _any_number)  # until the process ends


def allow(patch: pytest.MonkeyPatch) -> None:
    """Accept any number of cells for a label, here and in every worker process."""
    patch.setattr(vocab, "cells", _any_number)
    patch.setattr(workers, "_use_versions", _worker)
