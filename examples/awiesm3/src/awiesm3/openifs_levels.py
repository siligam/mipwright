"""The ``openifs_levels`` grid provider: the model levels of OpenIFS.

The files on model levels number them from the top, 1 to 91, and say nothing else. What each level
is stands in a table that comes with the model's input, ``vtable_L91``: the coefficients A (in Pa)
and B at the edges of the levels, from the top of the atmosphere to the surface, in a Fortran
namelist::

    &NAMVV1
      DVALH(0:)=0., 2.000040, ...
      DVBH(0:)=0., 0., ...
    /

The pressure is ``A + B * ps`` at an edge, and that of a level is the mean of its two edges. The
grid's ``path``, given in the run file, says where the table is.
"""

import re
from pathlib import Path

import numpy as np
import xarray as xr

from mipwright import canonical
from mipwright.errors import MipwrightError
from mipwright.model import Geometry, Grid

REFERENCE = 100000.0
"""Pa. A level's nominal value is its pressure over this one, where the surface has this one."""
_LIST = r"^\s*{name}\(0:\)\s*=(.*?)(?=^\s*[A-Z]\w*(?:\(0:\))?\s*=|^\s*/)"


def edges(text: str, name: str) -> np.ndarray:
    """The numbers of one list in the table.

    >>> edges("&NAMVV1\\n DVALH(0:)=0.,\\n 2.5D0,\\n DVBH(0:)=0., 1.\\n/", "DVALH").tolist()
    [0.0, 2.5]
    """
    found = re.search(_LIST.format(name=name), text, flags=re.DOTALL | re.MULTILINE)
    if found is None:
        raise ValueError(f"no {name}(0:)")
    words = re.split(r"[\s,]+", found[1].strip().strip(","))
    return np.array([float(w.upper().replace("D", "E")) for w in words])


def geometry(a: np.ndarray, b: np.ndarray) -> xr.Dataset:
    """The levels between edges with coefficients ``a`` (Pa) and ``b``, top first, as canonical
    coordinates.

    >>> levels = geometry(np.array([0.0, 2000.0, 0.0]), np.array([0.0, 0.5, 1.0]))
    >>> levels["level"].values.tolist(), levels["level_term_ap"].values.tolist()
    ([0.26, 0.76], [1000.0, 1000.0])
    """
    if a.shape != b.shape or a.size < 2:
        raise ValueError(f"{a.size} coefficients A and {b.size} B, expected as many of both")
    pressure = a + b * REFERENCE
    if not np.all(np.diff(pressure) > 0):
        raise ValueError("the pressure doesn't rise from edge to edge; expected the top first")
    nominal = {"units": "1", "positive": "down", "level_kind": "model"}

    def both(edge: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        return (edge[:-1] + edge[1:]) / 2, np.stack([edge[:-1], edge[1:]], axis=1)

    coords = {}
    for name, edge, units in (("ap", a, "Pa"), ("b", b, "1")):
        middle, pairs = both(edge)
        coords[canonical.LEVEL_TERM + name] = (canonical.LEVEL, middle, {"units": units})
        coords[canonical.LEVEL_TERM_BOUNDS + name] = ((canonical.LEVEL, canonical.BOUND), pairs)
    middle, pairs = both(pressure / REFERENCE)
    coords[canonical.LEVEL] = (canonical.LEVEL, middle, nominal)
    coords[canonical.LEVEL_BOUNDS] = ((canonical.LEVEL, canonical.BOUND), pairs)
    return xr.Dataset(coords=coords)


class OpenifsLevels:
    """Registered as ``openifs_levels`` under ``mipwright.grids``."""

    name = "openifs_levels"

    def geometry(self, grid: Grid, sample: xr.Dataset | None) -> Geometry:
        """The levels in the table at the grid's ``path``. The cells are in the model's files."""
        if not grid.path:
            raise MipwrightError(
                "edge",
                f"grid {grid.name!r}: the run file doesn't say where the levels' coefficients are; "
                f"add input.grids: {{{grid.name}: <OpenIFS's vtable_L91>}}",
            )
        try:
            text = Path(grid.path).read_text(encoding="utf-8")
            coords = geometry(edges(text, "DVALH"), edges(text, "DVBH"))
        except (OSError, ValueError) as err:
            raise MipwrightError(
                "model", f"grid {grid.name!r}: can't read {grid.path}: {err}"
            ) from err
        return Geometry(layout=grid.layout, coords=coords)


OPENIFS_LEVELS = OpenifsLevels()
