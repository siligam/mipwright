from typing import cast

import numpy as np
import pytest
from helpers import canonical_data, native_data

from mipwright import plugins
from mipwright.errors import MipwrightError
from mipwright.finish import check, finish
from mipwright.kinds import AxisKind
from mipwright.mip import compile_variable
from mipwright.region import cells as cells_in

KINDS = {n: cast(AxisKind, k) for n, k in plugins.load("mipwright.kinds").items()}
CLAIMS = {name: kind.claims for name, kind in KINDS.items()}

RSUT = "atmos.rsut.tavg-u-hxy-u.mon"
TASMAX = "atmos.tas.tmax-h2m-hxy-u.day"
INTPBN = "ocnBgchem.intpbn.tavg-u-hxy-sea.mon"


def spec(branded, horizontal="regular_xy"):
    return compile_variable(branded, horizontal=horizontal, kinds=CLAIMS)


def rsut():
    ds = canonical_data()  # lat 60, 0, -60
    ds["x"].attrs = {"units": "W m-2"}
    return ds


def test_the_spec_keeps_the_region():
    assert spec(f"{RSUT}.glb").region == "glb"
    assert spec(f"{INTPBN}.30S-90S", "unstructured_xy").region == "30S-90S"


def test_global_keeps_every_cell():
    out = finish(rsut(), spec(f"{RSUT}.glb"), KINDS)
    assert out.dataset["lat"].values.tolist() == [-60.0, 0.0, 60.0]
    assert {r.name: r.status for r in out.results}["region"] == "na"


def test_a_band_on_a_regular_grid_keeps_its_rows_and_their_full_grid_bounds():
    out = finish(rsut(), spec(f"{RSUT}.30S-90S"), KINDS)
    ds = out.dataset
    assert ds["lat"].values.tolist() == [-60.0]
    # the bound of the full grid, not one stretched to the pole by cutting first
    assert ds["lat_bnds"].values.tolist() == [[-90.0, -30.0]]
    assert ds["rsut"].shape == (3, 1, 3)
    assert {r.name: r.status for r in out.results}["region"] == "pass"
    assert {r.status for r in out.results} <= {"pass", "na"}


def test_a_band_on_a_native_grid_drops_the_cells_north_of_it():
    data = native_data(cells=4)
    shift = np.array([-60.0, 0.0, -60.0, 40.0])  # move each cell, centre and corners
    data = data.assign_coords(lat=data["lat"] + shift)
    data["lat_vertices"] = data["lat_vertices"] + shift[:, None]
    out = finish(data, spec(f"{TASMAX}.30S-90S", "unstructured_xy"), KINDS)
    ds = out.dataset
    assert ds["latitude"].values.tolist() == [-60.0, -60.0]
    assert ds["longitude"].values.tolist() == [225.0, 45.0]  # cells 0 and 2, model order
    assert ds["tas"].values[0].tolist() == [0.0, 2.0]
    assert ds["i"].values.tolist() == [0, 1]  # numbered again over the cells kept
    assert ds["vertices_latitude"].sizes["i"] == 2
    assert {r.status for r in out.results} <= {"pass", "na"}


def test_the_band_includes_its_edge():
    ds = rsut().assign_coords(lat=[60.0, 0.0, -30.0])
    out = finish(ds, spec(f"{RSUT}.30S-90S"), KINDS).dataset
    assert out["lat"].values.tolist() == [-30.0]


def test_no_cell_in_the_band_is_an_error():
    ds = rsut().assign_coords(lat=[60.0, 10.0, -10.0])
    with pytest.raises(MipwrightError, match="no cell has its centre in region '30S-90S'"):
        finish(ds, spec(f"{RSUT}.30S-90S"), KINDS)


def test_check_finds_cells_outside_the_band():
    out = finish(rsut(), spec(f"{RSUT}.glb"), KINDS).dataset
    failed = {r.name: r.messages for r in check(out, spec(f"{RSUT}.30S-90S"), KINDS)}
    assert failed["region"] == ("2 of 3 cell(s) outside 30S-90S",)


@pytest.mark.parametrize(
    ("region", "why"),
    [
        ("nh", "a hemisphere: CMIP7 uses it for sums, one number each"),
        ("sh", "a hemisphere: CMIP7 uses it for sums, one number each"),
        ("ata", "land ice mask"),
        ("grl", "land ice mask"),
        ("30N-90N", "not a CMIP7 region"),
    ],
)
def test_regions_mipwright_cannot_cut_are_refused_by_the_spec(region, why):
    with pytest.raises(MipwrightError, match=why):
        spec(f"{RSUT}.{region}")


def test_a_band_needs_a_plane():
    with pytest.raises(MipwrightError, match="needs a horizontal plane"):
        spec("ocean.mfo.tavg-u-ht-sea.mon.30S-90S")


@pytest.mark.parametrize("region", ["glb", "nh", "sh", "30S-90S", "ata", "grl"])
def test_one_number_can_be_for_any_region(region):
    """Nothing is cut; whether the inputs fit the region, the recipe stage says (ADR 0052)."""
    assert spec(f"seaIce.siarea.tavg-u-hm-u.mon.{region}").region == region


def test_one_number_for_no_region_of_cmip7():
    with pytest.raises(MipwrightError, match="not a CMIP7 region"):
        spec("seaIce.siarea.tavg-u-hm-u.mon.north")


def test_each_cell_is_in_one_hemisphere_when_they_are_added_up():
    lat = np.array([-90.0, -1e-6, 0.0, 1e-6, 90.0])
    north, south = cells_in("nh", lat), cells_in("sh", lat)
    assert north.tolist() == [False, False, False, True, True]
    assert (north ^ south).all()
    assert cells_in("glb", lat).all()
    assert cells_in("30S-90S", lat).tolist() == [True, False, False, False, False]
    with pytest.raises(MipwrightError, match="land ice mask"):
        cells_in("ata", lat)
