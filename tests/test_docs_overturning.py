"""The numbers on "The overturning, with small numbers" are what mipwright makes of them."""

import re
from pathlib import Path

import numpy as np
import xarray as xr

from mipwright import canonical
from mipwright.recipe.operations import overturning_by_density

PAGE = Path(__file__).parents[1] / "docs" / "concepts" / "overturning.md"


def tables() -> list[np.ndarray]:
    """The numbers in the page's tables, without the names of the rows."""
    found = re.findall(r"(?:^\|.*\n)+", PAGE.read_text("utf-8"), re.MULTILINE)
    rows = [[line.strip("|").split("|")[1:] for line in t.splitlines()[2:]] for t in found]
    return [np.array([[float(x.replace("−", "-")) for x in r] for r in table]) for table in rows]


def test_the_result_on_the_page_is_what_the_operation_gives():
    given, result = tables()
    bands, strait = given[:, :-1], given[:, -1]
    np.testing.assert_array_equal(bands.sum(axis=0), 0)  # the page says so
    number = bands.shape[1]
    place = xr.Dataset(
        {
            "cell_row": (canonical.CELL, np.arange(number)),
            "cell_in": ((canonical.CELL, canonical.PATH_BASIN), np.ones((number, 1), bool)),
        },
        coords={
            canonical.PATH_LATITUDE: [0.0, 20.0, 40.0, 60.0],
            canonical.PATH_BASIN: ["a basin"],
        },
    )
    units = {"units": "m3 s-1"}
    density = {
        canonical.LEVEL: xr.Variable(
            canonical.LEVEL, [30.0, 35.0, 37.0], {"units": "kg m-3", "level_kind": "sigma2"}
        )
    }
    inflow = xr.DataArray(bands, density, (canonical.LEVEL, canonical.CELL), attrs=units)
    through = np.repeat(strait[:, None, None], number, axis=2)  # the strait is north of them all
    dims = (canonical.LEVEL, canonical.PATH_BASIN, canonical.PATH_LATITUDE)
    openings = xr.DataArray(through, density | dict(place.coords), dims, attrs=units)
    got = overturning_by_density(inflow, openings, place)
    got = got.squeeze(canonical.CATEGORY).transpose(canonical.LEVEL, canonical.LAT)
    np.testing.assert_allclose(got.values, result)

    closed = overturning_by_density(inflow, openings * 0, place).squeeze(canonical.CATEGORY)
    closed = closed.transpose(canonical.LEVEL, canonical.LAT).values
    np.testing.assert_allclose(closed[0], 0)  # without the strait, only the light row changes
    np.testing.assert_allclose(closed[1:], result[1:])
