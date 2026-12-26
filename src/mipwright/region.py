"""Regions: the last part of a branded name says where the output covers (ADR 0021).

``glb`` is the whole grid. A latitude band keeps the cells whose centre latitude is in the band
and drops the rest (AWI's own files do the same for 30S-90S): the file holds only the region,
not the whole grid with missing values outside it. The cut is made after the axis kinds have
finished the plane, so a regular grid's latitude bounds are those of the full grid (cut first,
the edge row's bound would stretch to the pole). It works on the finished plane's 1-D
``latitude`` coordinate, whichever dimension it is on (``lat`` or ``i``). A cell index (``i``,
0 .. n-1) is numbered again from 0 over the cells kept, as CMOR numbers a cut file's cells.

Regions that need more than a band are refused when the spec is compiled, so ``diagnose`` names
them before anything is read: ``ata`` and ``grl`` need a model's mask, and ``nh``/``sh`` label
hemisphere sums in CMIP7 (``siarean``), which are reductions, not cuts.

An output that is one number for its region (``hm`` in its branded name) has no cells to cut. It can
be for any region, if the model wrote that number itself (ADR 0052); the recipe stage checks that.

>>> band("30S-90S")
(-90.0, -30.0)
>>> band("glb") is None
True
"""

import numpy as np
import xarray as xr

from mipwright.errors import MipwrightError
from mipwright.findings import CheckResult

GLOBAL = "glb"
BANDS = {"30S-90S": (-90.0, -30.0)}
"""Latitude bands as (south, north), both ends included."""
NOT_YET = {
    "nh": "a hemisphere: CMIP7 uses it for hemisphere sums, which mipwright doesn't compute yet",
    "sh": "a hemisphere: CMIP7 uses it for hemisphere sums, which mipwright doesn't compute yet",
    "ata": "Antarctica needs a model's land ice mask, which mipwright has no place for yet",
    "grl": "Greenland needs a model's land ice mask, which mipwright has no place for yet",
}
"""CMIP7 regions (esgvoc ``region``) mipwright can't cut out of a field, and why."""
REGIONS = (GLOBAL, *BANDS, *NOT_YET)
"""CMIP7's regions."""
CHECK = "region"


def is_one_number(branded: str) -> bool:
    """Whether the output is one number for its whole region: ``hm`` in its branded name.

    >>> is_one_number("seaIce.siarea.tavg-u-hm-u.mon.nh"), is_one_number("out")
    (True, False)
    """
    parts = branded.split(".")
    return len(parts) == 5 and parts[2].split("-")[2:3] == ["hm"]


def problem(region: str, *, has_plane: bool, one_number: bool = False) -> str | None:
    """Why ``region`` can't be written for an output, or None if it can. ``has_plane``: the
    output has a horizontal plane to cut (not a scalar or a zonal mean). ``one_number``: it is a
    single number for the region (``is_one_number``), so nothing is cut.

    >>> problem("sh", has_plane=True)
    "region 'sh' is a hemisphere: CMIP7 uses it for hemisphere sums, which mipwright doesn't ..."
    """
    if region == GLOBAL or (one_number and region in REGIONS):
        return None
    if region in NOT_YET:
        return f"region {region!r} is {NOT_YET[region]}"
    if region not in BANDS:
        known = ", ".join(REGIONS)
        return f"region {region!r} is not a CMIP7 region ({known})"
    if not has_plane:
        return f"region {region!r} needs a horizontal plane to cut; this output has none"
    return None


def band(region: str) -> tuple[float, float] | None:
    """The (south, north) latitudes of a band region; None for ``glb``."""
    if region == GLOBAL:
        return None
    if region not in BANDS:
        raise MipwrightError("spec", problem(region, has_plane=True) or region)
    return BANDS[region]


def cut(ds: xr.Dataset, region: str, *, what: str) -> xr.Dataset:
    """``ds`` with only the cells whose centre latitude is in ``region``; unchanged for ``glb``.

    ``what`` names the output in errors. No cell in the band is an error: an empty file says
    nothing.
    """
    limits = band(region)
    if limits is None:
        return ds
    lat = _latitude(ds, what=what)
    inside = _inside(np.asarray(lat.values, dtype="float64"), limits)
    if not inside.any():
        raise MipwrightError("finish", f"{what}: no cell has its centre in region {region!r}")
    dim = lat.dims[0]
    out = ds.isel({dim: np.flatnonzero(inside)})
    if dim != lat.name and dim in ds.coords and _is_index(ds[dim]):
        numbers = np.arange(out.sizes[dim], dtype=ds[dim].dtype)
        index = xr.Variable((dim,), numbers, ds[dim].attrs, dict(ds[dim].encoding))
        out = out.assign_coords({dim: index})
    return out


def check(ds: xr.Dataset, region: str) -> CheckResult:
    """Every cell centre is in ``region``: for a file read back, nothing outside was kept."""
    limits = band(region)
    if limits is None:
        return CheckResult.not_applicable(CHECK, "global")
    try:
        lat = _latitude(ds, what=CHECK)
    except MipwrightError as err:
        return CheckResult.failed(CHECK, err.message)
    values = np.asarray(lat.values, dtype="float64")
    outside = int((~_inside(values, limits)).sum())
    if outside:
        return CheckResult.failed(CHECK, f"{outside} of {values.size} cell(s) outside {region}")
    return CheckResult.ok(CHECK)


def _inside(lat: np.ndarray, limits: tuple[float, float]) -> np.ndarray:
    south, north = limits
    return (lat >= south) & (lat <= north)


def _is_index(coord: xr.DataArray) -> bool:
    return np.array_equal(np.asarray(coord.values), np.arange(coord.size))


def _latitude(ds: xr.Dataset, *, what: str) -> xr.DataArray:
    """The finished plane's latitude: the one coordinate with standard name ``latitude``,
    1-D (``lat(lat)`` on a regular grid, ``latitude(i)`` on a native one)."""
    found = [ds[n] for n in ds.coords if ds[n].attrs.get("standard_name") == "latitude"]
    if len(found) != 1:
        raise MipwrightError(
            "finish", f"{what}: a region needs one latitude coordinate, found {len(found)}"
        )
    (lat,) = found
    if lat.ndim != 1:
        raise MipwrightError(
            "finish", f"{what}: a region needs a 1-D latitude, got dimensions {lat.dims}"
        )
    return lat
