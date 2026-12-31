"""``zonal_mean``: the mean around each circle of latitude (ADR 0093), against sums done by hand."""

import numpy as np
import pytest
import xarray as xr

from mipwright import canonical
from mipwright.errors import MipwrightError
from mipwright.finish import finish
from mipwright.mip import compile_variable
from mipwright.recipe import parse
from mipwright.recipe.evaluate import evaluate
from mipwright.recipe.operations import BUILTIN as OPS
from mipwright.stages import Plugins

KINDS = Plugins.installed().kinds
CLAIMS = {name: kind.claims for name, kind in KINDS.items()}
FLUX = "aerosol.vt100.tavg-100hPa-hy-air.mon.glb"
LAT = [60.0, 0.0, -60.0]  # from north to south, as some models write
V = [[1.0, 3.0, -1.0, 5.0], [2.0, 2.0, 2.0, 2.0], [0.0, 4.0, 0.0, 4.0]]
T = [[210.0, 230.0, 200.0, 240.0], [200.0, 210.0, 220.0, 230.0], [190.0, 200.0, 210.0, 200.0]]


def fields(chunks=None, lon=(0.0, 90.0, 180.0, 270.0)):
    """Two months at 100 hPa; the second has twice the wind."""
    edges = np.array(["1850-01-01", "1850-02-01", "1850-03-01"], dtype="datetime64[ns]")
    twice = np.array([1.0, 2.0])[:, None, None]
    dims = ("time", "lat", "lon")
    ds = xr.Dataset(
        {
            "v": (dims, twice * V, {"units": "m s-1"}),
            "t": (dims, np.stack([T, T]), {"units": "K"}),
            "time_bounds": (("time", "bound"), np.stack([edges[:-1], edges[1:]], axis=1)),
        },
        coords={"time": edges[:-1] + np.diff(edges) // 2, "lat": LAT, "lon": list(lon)},
    )
    ds["time"].encoding = {"calendar": "standard", "units": "days since 1850-01-01"}
    return ds.chunk(chunks) if chunks else ds


def evaluated(data, text="zonal_mean(v)", name="va"):
    return evaluate(parse(text, {"v", "t"}, OPS), data, OPS, name)


@pytest.mark.parametrize("chunks", [None, {"time": 1}, {"time": 1, "lon": 3}])
def test_the_mean_of_each_row(chunks):
    out = evaluated(fields(chunks))
    assert canonical.problems(out) == []
    assert out["va"].dims == ("time", "lat")
    assert bool(out["va"].chunks) == bool(chunks)  # lazy data stays lazy
    np.testing.assert_allclose(out["va"].values, [[2, 2, 2], [4, 4, 4]])
    assert out["va"].attrs["units"] == "m s-1"


@pytest.mark.parametrize("chunks", [None, {"time": 1, "lon": 3}])
def test_a_missing_value_is_left_out_and_a_row_without_any_is_missing(chunks):
    data = fields()
    data["v"][0, 0, 3] = np.nan  # leaves 1, 3 and -1
    data["v"][0, 1] = np.nan
    got = evaluated(data.chunk(chunks) if chunks else data)["va"].values
    np.testing.assert_allclose(got, [[1, np.nan, 2], [4, 4, 4]])


def test_the_eddy_flux_finishes_from_south_to_north():
    """The mean of the product less the product of the means: 0 where the wind is even."""
    recipe = "zonal_mean(v * t) - zonal_mean(v) * zonal_mean(t)"
    spec = compile_variable(FLUX, horizontal="regular_xy", kinds=CLAIMS)
    done = finish(evaluated(fields(), recipe, spec.out_name), spec, KINDS).dataset
    var = done[spec.out_name]
    assert var.dims == ("time", "lat")
    assert done["lat"].values.tolist() == [-60, 0, 60]
    north = (210 + 690 - 200 + 1200) / 4 - 2 * 220
    south = (800 + 800) / 4 - 2 * 200
    np.testing.assert_allclose(var.values, [[south, 0, north], [2 * south, 0, 2 * north]])
    assert var.attrs["units"] == "K m s-1"


def test_longitudes_can_begin_anywhere_and_be_rounded():
    for lon in ((-180.0, -90.0, 0.0, 90.0), (270.0, 180.0, 90.0, 0.0), (0.45, 90.4, 180.5, 270.4)):
        np.testing.assert_allclose(evaluated(fields(lon=lon))["va"].values[0], [2, 2, 2])


@pytest.mark.parametrize(
    "lon",
    [
        (0.0, 10.0, 20.0, 30.0),  # a region
        (0.0, 90.0, 180.0, 300.0),
        (0.0, 120.0, 240.0, 360.0),  # the first column is there twice
    ],
)
def test_other_longitudes_are_refused(lon):
    with pytest.raises(MipwrightError, match="don't go once around the globe") as err:
        evaluated(fields(lon=lon))
    assert err.value.layer == "recipe"


def test_what_has_no_rows_is_refused():
    cells = fields().stack(cell=("lat", "lon")).reset_index("cell").transpose("time", "cell", ...)
    with pytest.raises(MipwrightError, match="list of cells, which have no rows"):
        evaluated(cells)
    with pytest.raises(MipwrightError, match="no latitudes and longitudes"):
        evaluated(fields(), "zonal_mean(zonal_mean(v))")
