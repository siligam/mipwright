"""The mean, minimum and maximum that ``run`` shows of each output (ADR 0035)."""

import json
import math
from itertools import pairwise

import dask
import numpy as np
import pytest
import xarray as xr
from helpers import LEVELS_HPA
from test_write import GRID, KINDS, finished, ident

from mipwright.kinds.unstructured_xy import mesh
from mipwright.summary import Summary, Watch, polygon_area, weights
from mipwright.write import write

RSUT = "atmos.rsut.tavg-u-hxy-u.mon.glb"
TA = "atmos.ta.tavg-p19-hxy-air.mon.glb"


def seen(ds, name="x"):
    watch = Watch(ds, name)
    xr.testing.assert_identical(watch(ds[name]).compute(), ds[name].compute())
    return watch.summary()


def assert_summary(found, mean, *others):
    assert found == Summary(found.mean, *others)
    assert found.mean == pytest.approx(mean)


def bands(values):
    """Values on (time, lat, lon): four bands of latitude, two halves of longitude."""
    edges = np.array([-90.0, -30.0, 0.0, 30.0, 90.0])
    return xr.Dataset(
        {
            "x": (("time", "lat", "lon"), np.asarray(values, "float32")),
            "lat_bnds": (("lat", "bnds"), np.stack([edges[:-1], edges[1:]], 1)),
            "lon_bnds": (("lon", "bnds"), [[0.0, 180.0], [180.0, 360.0]]),
        },
        coords={
            "lat": (
                "lat",
                (edges[1:] + edges[:-1]) / 2,
                {"standard_name": "latitude", "bounds": "lat_bnds"},
            ),
            "lon": ("lon", [90.0, 270.0], {"standard_name": "longitude", "bounds": "lon_bnds"}),
        },
    )


def test_missing_values_dont_count():
    values = np.ones((2, 4, 2))
    values[0, 0] = np.nan  # a quarter of the sphere, in one of two steps
    values[1, 1] = -6
    assert_summary(seen(bands(values)), 0.0, -6.0, 1.0, ("area",))


LAND = "area: mean where land time: mean"


@pytest.mark.parametrize(
    ("cell_methods", "missing", "found"),
    [
        (LAND, False, "land"),
        (LAND, True, None),
        ("area: mean where sea_ice over sea time: mean", False, "sea"),
        ("area: time: mean", False, None),
        ("area: mean where air time: mean", False, None),  # nothing below the ground: can be right
    ],
)
@pytest.mark.parametrize("chunks", [None, {"time": 1, "lat": 2}])
def test_values_everywhere_in_an_output_for_a_part_of_the_globe(
    cell_methods, missing, found, chunks
):
    values = np.zeros((2, 4, 2))
    if missing:
        values[1, 3, 1] = np.nan  # one cell in one step will do
    ds = bands(values)
    ds["x"].attrs["cell_methods"] = cell_methods
    summary = seen(ds if chunks is None else ds.chunk(chunks))
    assert summary.unmasked == found
    assert Summary.from_record(json.loads(json.dumps(summary.as_dict()))) == summary


def test_a_grid_that_leaves_out_a_part_of_the_globe_needs_no_missing_value():
    ds = bands(np.zeros((2, 4, 2))).isel(lat=slice(1, None))  # as an ocean's mesh leaves out land
    ds["x"].attrs["cell_methods"] = "area: mean where sea time: mean"
    assert seen(ds).unmasked is None


def test_a_step_with_nothing_and_a_file_with_nothing():
    values = np.full((2, 4, 2), np.nan)
    assert seen(bands(values)) is None
    values[1] = 3
    assert_summary(seen(bands(values)), 3.0, 3.0, 3.0, ("area",))


def test_infinite_values_are_shown_and_the_record_stays_json():
    values = np.ones((1, 4, 2))
    values[0, 0, 0], values[0, 1, 0] = np.inf, -np.inf
    summary = seen(bands(values))
    assert summary is not None and math.isnan(summary.mean) and summary.maximum == math.inf
    text = json.dumps(summary.as_dict(), allow_nan=False)
    again = Summary.from_record(json.loads(text))
    assert again is not None and again.minimum == -math.inf


@pytest.mark.parametrize("given", [None, "x", {}, {"mean": 1}, {"mean": "x", "weights": []}])
def test_a_record_without_values(given):
    assert Summary.from_record(given) is None


@pytest.mark.parametrize("chunks", [{"time": 2}, {"time": 1, "lat": 3}, {"lon": 1}])
def test_chunks_make_no_difference(chunks):
    ds = bands(np.random.default_rng(1).normal(size=(5, 4, 2)))
    ds["x"][0, 2] = np.nan
    whole, parts = seen(ds), seen(ds.chunk(chunks))
    assert whole is not None and parts is not None
    assert parts.mean == pytest.approx(whole.mean)
    assert (parts.minimum, parts.maximum) == (whole.minimum, whole.maximum)


def test_a_chunk_computed_twice_counts_once():
    ds = bands(np.arange(40).reshape(5, 4, 2)).chunk({"time": 2})
    watch = Watch(ds, "x")
    looked = watch(ds["x"])
    looked[:2].compute()
    looked.compute()
    assert watch.summary() == seen(ds)


def test_levels_count_by_their_thickness():
    ds = xr.Dataset(
        {"x": ("lev", [1.0, 5.0]), "lev_bnds": (("lev", "bnds"), [[0.0, 10.0], [10.0, 40.0]])},
        coords={"lev": ("lev", [5.0, 25.0], {"axis": "Z", "bounds": "lev_bnds"})},
    )
    assert seen(ds) == Summary(4.0, 1.0, 5.0, ("thickness",))
    del ds["lev"].attrs["bounds"]
    assert seen(ds) == Summary(3.0, 1.0, 5.0)


def test_without_bounds_every_value_counts_the_same():
    ds = bands(np.ones((1, 4, 2)))
    del ds["lon"].attrs["bounds"]
    size, by = weights(ds, "x")
    assert by == () and size.shape == (1, 1, 1)


def test_polygons_fill_the_sphere():
    """Bands of quads and a cap around each pole, corners repeated as padding."""
    lon = np.arange(0.0, 360.0, 30.0)
    rings = np.arange(-80.0, 81.0, 20.0)
    lat_v, lon_v = [], []
    for south, north in pairwise(rings):
        for west in lon:
            lat_v.append([south, south, north, north] + [north] * 8)
            lon_v.append([west, west + 30, west + 30, west] + [west - 360] * 8)
    for cap in (-80.0, 80.0):
        lat_v.append([cap] * 12)
        lon_v.append(list(lon))
    area = polygon_area(np.array(lat_v), np.array(lon_v))
    assert area.min() > 0
    assert area.sum() == pytest.approx(4 * np.pi)
    # the other way around, and starting at another corner
    np.testing.assert_allclose(
        polygon_area(np.array(lat_v)[:, ::-1], np.array(lon_v)[:, ::-1]), area
    )
    np.testing.assert_allclose(
        polygon_area(np.roll(lat_v, 3, axis=1), np.roll(lon_v, 3, axis=1)), area
    )


def test_a_cell_that_ends_at_the_pole():
    wedge = polygon_area(
        np.array([[60.0, 60.0, 90.0, 90.0]]), np.array([[350.0, 10.0, 10.0, 350.0]])
    )
    narrow = 2 * np.pi * (1 - np.sin(np.deg2rad(60))) * 20 / 360
    assert wedge[0] == pytest.approx(narrow, rel=0.05)  # great circles, not the parallel


def test_the_unstructured_kinds_output_has_areas():
    data = mesh(cells=6)
    finished_like = xr.Dataset(
        {
            "x": ("i", np.arange(6.0)),
            "vertices_latitude": (("i", "vertices"), data["lat_vertices"].values),
            "vertices_longitude": (("i", "vertices"), data["lon_vertices"].values),
        },
        coords={
            f"{n}itude": (
                "i",
                data[short].values,
                {"standard_name": f"{n}itude", "bounds": f"vertices_{n}itude"},
            )
            for n, short in (("lat", "lat"), ("long", "lon"))
        },
    )
    assert_summary(seen(finished_like), 2.5, 0.0, 5.0, ("area",))


@pytest.mark.parametrize(("branded", "levels"), [(RSUT, None), (TA, LEVELS_HPA)])
@pytest.mark.parametrize("lazy", [False, True])
def test_the_numbers_are_the_written_files(tmp_path, branded, levels, lazy):
    spec, ds = finished(branded, levels)
    if lazy:
        ds = ds.chunk({"time": 5})
    watch = Watch(ds, spec.out_name)
    file = write(ds, spec, ident(), GRID, KINDS, root=tmp_path, version="v20261223", watch=watch)
    summary = watch.summary()
    assert summary is not None and summary.weights == ("area",)
    with xr.open_dataset(file) as back:
        var = back[spec.out_name].astype("float64")
        lat, lon = back["lat_bnds"].values, back["lon_bnds"].values
        rows = np.diff(np.sin(np.deg2rad(lat)), axis=1)
        area = xr.DataArray(rows * np.diff(lon, axis=1).T, dims=("lat", "lon"))
        assert summary.mean == pytest.approx(float(var.weighted(area).mean()), rel=1e-9)
        assert (summary.minimum, summary.maximum) == (float(var.min()), float(var.max()))


def test_the_input_is_computed_once(tmp_path):
    spec, ds = finished(RSUT)
    calls = []

    def count(block):
        calls.append(block.shape)
        return block

    lazy = ds[spec.out_name].chunk({"time": 4})
    data = lazy.data.map_blocks(count, dtype=lazy.dtype, meta=lazy.data._meta)
    ds[spec.out_name] = lazy.copy(data=data)
    watch = Watch(ds, spec.out_name)
    with dask.config.set(scheduler="synchronous"):
        write(ds, spec, ident(), GRID, KINDS, root=tmp_path, version="v20261223", watch=watch)
    assert len(calls) == 3
    assert watch.summary() is not None
