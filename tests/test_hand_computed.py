"""Grid cells and times against numbers worked out by hand or from another source, not by this
code: what each expected value comes from is written next to it."""

from typing import cast

import numpy as np
import pytest
import xarray as xr
from helpers import canonical_data

from mipwright import plugins
from mipwright.errors import MipwrightError
from mipwright.finish import finish
from mipwright.kinds import AxisKind
from mipwright.kinds.regular_xy import edges
from mipwright.kinds.unstructured_xy import around
from mipwright.mip import compile_variable

KINDS = {n: cast(AxisKind, k) for n, k in plugins.load("mipwright.kinds").items()}
CLAIMS = {name: kind.claims for name, kind in KINDS.items()}
TAS = compile_variable("atmos.tas.tavg-h2m-hxy-u.mon.glb", horizontal="regular_xy", kinds=CLAIMS)


def on_grid(lat=None, lon=None):
    """The finished output of data on these centres."""
    ds = canonical_data()
    if lat is not None:
        ds = ds.isel(lat=[0] * len(lat)).assign_coords(lat=lat)
    if lon is not None:
        ds = ds.isel(lon=[0] * len(lon)).assign_coords(lon=lon)
    return finish(ds, TAS, KINDS).dataset


# Latitude rows


def test_the_two_rows_of_the_smallest_gaussian_grid_are_the_hemispheres():
    """Its latitudes are asin(+-1/sqrt(3)) = +-35.26 degrees."""
    assert on_grid(lat=[35.2643897, -35.2643897])["lat_bnds"].values.tolist() == [
        [-90.0, 0.0],
        [0.0, 90.0],
    ]


@pytest.mark.parametrize("rows", [32, 192])
def test_the_rows_of_a_gaussian_grid_cover_the_sphere(rows):
    """A row's share of the sphere is half the difference of the sines of its edges, and close to
    half its Gaussian weight. The outer rows used to stop short of the poles."""
    sines, weights = np.polynomial.legendre.leggauss(rows)
    bounds = on_grid(lat=np.degrees(np.arcsin(sines)))["lat_bnds"].values
    share = np.diff(np.sin(np.radians(bounds)), axis=1).ravel() / 2
    assert share.sum() == pytest.approx(1.0, abs=1e-14)
    np.testing.assert_allclose(share[1:-1], weights[1:-1] / 2, rtol=2e-3)


@pytest.mark.parametrize(
    ("lat", "first", "last"),
    [
        ([-89.5, -88.5, -87.5], -90.0, -87.0),  # half a row from the pole
        ([-90.0, -89.0, -88.0], -90.0, -87.5),  # a row on the pole is half a row
        ([-89.0, -88.0, -87.0], -89.5, -86.5),  # the row on the pole was left out
        ([87.0, 88.0, 89.0], 86.5, 89.5),
        ([-89.67, -89.33, -89.0], -89.84, -88.835),  # the same at 1/3 degree, to two decimals
        ([89.0, 89.33, 89.67], 88.835, 89.84),
        ([40.0, 50.0, 60.0], 35.0, 65.0),  # a region
    ],
)
def test_only_a_row_next_to_a_pole_reaches_it(lat, first, last):
    cells = edges(np.array(lat), -90, 90)
    assert (cells[0, 0], cells[-1, 1]) == pytest.approx((first, last), abs=1e-9)


# Longitudes


def test_a_region_across_0_e_is_refused():
    """In 0 .. 360 its columns 5 and 350 become neighbours, and got cells 175 degrees wide that
    add up to exactly one circle."""
    with pytest.raises(MipwrightError, match="1 check") as err:
        on_grid(lon=[350.0, 355.0, 0.0, 5.0])
    assert "a region across 0 E, whose 345 degree gap" in str(err.value)


def test_a_region_away_from_0_e_keeps_its_cells():
    assert on_grid(lon=[-20.0, -15.0, -10.0])["lon_bnds"].values.tolist() == [
        [337.5, 342.5],
        [342.5, 347.5],
        [347.5, 352.5],
    ]


def test_corners_stay_with_their_centre_at_the_date_line_and_at_0_e():
    corners = np.array([[179.0, -179.0, -179.0, 179.0], [359.0, 1.0, 1.0, 359.0]])
    assert around(corners, np.array([180.0, 359.5])).tolist() == [
        [179.0, 181.0, 181.0, 179.0],
        [359.0, 361.0, 361.0, 359.0],
    ]


# Times


@pytest.mark.parametrize(
    ("calendar", "start", "days"),
    [
        ("noleap", 1095.0, 31),  # 3 x 365
        ("proleptic_gregorian", 1096.0, 31),  # and 1852 is a leap year
        ("360_day", 1080.0, 30),  # 3 x 360
    ],
)
def test_the_numbers_in_the_file_for_january_1853(tmp_path, calendar, start, days):
    edge = xr.date_range("1853-01-01", periods=2, freq="MS", calendar=calendar, use_cftime=True)
    ds = canonical_data(months=1, bounds=False)
    ds = ds.assign_coords(time=[edge[0] + (edge[1] - edge[0]) / 2])
    ds["time_bounds"] = (("time", "bound"), np.array([[edge[0], edge[1]]]))
    ds["time"].encoding = {"calendar": calendar}
    finish(ds, TAS, KINDS).dataset.to_netcdf(tmp_path / "tas.nc")
    with xr.open_dataset(tmp_path / "tas.nc", decode_times=False) as raw:
        assert raw["time"].attrs["units"] == "days since 1850-01-01"
        assert raw["time_bnds"].values.tolist() == [[start, start + days]]
        assert raw["time"].values.tolist() == [start + days / 2]
