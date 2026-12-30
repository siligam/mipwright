"""Kind ``density``: the model's own classes of potential density in the ocean (``rho``).

The table's axis is the potential density referenced to 2000 dbar, in kg m-3. The canonical
``level`` is sigma-2 (``level_kind: sigma2``), which is that density less 1000 kg m-3, so 1000 is
added. Classes with another reference pressure are refused: no number turns one into the other. As
for ``depth``, all the data's classes are kept, and their bounds come from the reader or the grid
(ADR 0090).
"""

import xarray as xr

from mipwright.kinds.depth import Layers


class Density(Layers):
    """The ``density`` kind: table axes on potential density referenced to 2000 dbar."""

    name = "density"
    standard_name = "sea_water_potential_density"
    out_names = ("rho",)
    level_kind = "sigma2"
    offset = 1000.0

    def sign(self, level: xr.DataArray) -> float:
        """Denser water is a larger number, whichever way the data says its levels go."""
        return 1.0


KIND = Density()
