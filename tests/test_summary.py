"""The mean, minimum and maximum that ``run`` shows of each output (ADR 0035)."""

import json
import math
from itertools import pairwise

import dask
import numpy as np
import pytest
import xarray as xr
from helpers import LEVELS_HPA, canonical_data
from test_write import GRID, KINDS, finished, ident

from mipwright.errors import MipwrightError
from mipwright.finish import finish
from mipwright.kinds.unstructured_xy import mesh
from mipwright.summary import Steps, Summary, Watch, cell_area, polygon_area, weights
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
    found = seen(bands(values))
    assert_summary(found, 3.0, 3.0, 3.0, ("area",))


def dated(values):
    """``bands`` with a day for each step, as dates."""
    ds = bands(values)
    days = np.arange(ds.sizes["time"]) * np.timedelta64(1, "D") + np.datetime64("1990-03-16T12:00")
    return ds.assign_coords(time=("time", days.astype("datetime64[s]"), {"standard_name": "time"}))


CHUNKS = [None, {"time": 1}, {"time": 2, "lat": 2}, {"lon": 1}]


def in_chunks(ds, chunks):
    return ds if chunks is None else ds.chunk(chunks)


@pytest.mark.parametrize("chunks", CHUNKS)
def test_time_steps_without_a_value_are_counted(chunks):
    values = np.ones((5, 4, 2))
    values[1] = values[3] = np.nan
    values[2, :2] = np.nan  # some chunks have nothing in this step, but others do
    found = seen(in_chunks(dated(values), chunks))
    assert (found.empty, found.infinite) == (Steps(2, 5, "1990-03-17 12:00"), None)
    assert Summary.from_record(json.loads(json.dumps(found.as_dict()))) == found


@pytest.mark.parametrize("chunks", CHUNKS)
@pytest.mark.parametrize("sign", [1, -1])
def test_time_steps_with_infinite_values_are_counted(chunks, sign):
    values = np.ones((5, 4, 2))
    values[2, 3, 1] = sign * np.inf
    values[4] = sign * np.inf  # nothing else in this one
    found = seen(in_chunks(dated(values), chunks))
    assert (found.empty, found.infinite) == (None, Steps(2, 5, "1990-03-18 12:00"))


@pytest.mark.parametrize("chunks", [None, {"time": 2}])
def test_one_number_for_each_step(chunks):
    """As for the area of the sea ice of a hemisphere."""
    ds = dated(np.ones((5, 4, 2))).isel(lat=0, lon=0, drop=True)
    ds["x"][:] = [1.0, np.nan, 2.0, np.inf, np.nan]
    found = seen(in_chunks(ds, chunks))
    assert found.empty == Steps(2, 5, "1990-03-17 12:00")
    assert found.infinite == Steps(1, 5, "1990-03-19 12:00")


def test_the_first_step_has_a_date_when_times_are_numbers():
    values = np.ones((3, 4, 2))
    values[1] = np.nan
    ds = bands(values)
    units = {"standard_name": "time", "units": "days since 1850-01-01", "calendar": "noleap"}
    ds = ds.assign_coords(time=("time", [0.5, 59.5, 60.5], units))  # no February 29th
    assert seen(ds).empty == Steps(1, 3, "1850-03-01 12:00")


def test_levels_of_a_field_without_time_are_no_time_steps():
    """Under the deepest cell a level of the ocean's volumes can have no value."""
    ds = bands(np.ones((3, 4, 2))).rename(time="lev")
    ds["x"][2] = np.nan
    ds = ds.assign_coords(lev=("lev", [5.0, 25.0, 60.0], {"axis": "Z"}))
    assert (seen(ds).empty, seen(ds).infinite) == (None, None)
    ds["x"][0, 0, 0] = np.inf
    assert seen(ds).infinite == Steps(1, 1)


@pytest.mark.parametrize("chunks", CHUNKS)
def test_no_value_at_all_is_a_problem(chunks):
    ds = in_chunks(dated(np.full((3, 4, 2), np.nan)), chunks)
    watch = Watch(ds, "x")
    watch(ds["x"]).compute()
    assert watch.problems() == ["values: every value is missing"]
    ds["x"] = in_chunks(dated(np.where(np.arange(24).reshape(3, 4, 2) == 23, 1, np.nan)), chunks)[
        "x"
    ]
    watch = Watch(ds, "x")
    watch(ds["x"]).compute()  # one value in the whole file is enough
    assert watch.problems() == []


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
    # sums over each layer already, and the lowest one's bounds are deeper than any sea (ADR 0100)
    ds["lev"].attrs["standard_name"] = "sea_water_pressure_due_to_sea_water"
    assert seen(ds) == Summary(3.0, 1.0, 5.0)
    del ds["lev"].attrs["bounds"], ds["lev"].attrs["standard_name"]
    assert seen(ds) == Summary(3.0, 1.0, 5.0)


def test_without_bounds_every_value_counts_the_same():
    ds = bands(np.ones((1, 4, 2)))
    del ds["lon"].attrs["bounds"]
    size, by = weights(ds, "x", cell_area(ds, ds["x"]))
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


def on_a_mesh():
    data = mesh(cells=6)
    return xr.Dataset(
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


def test_the_unstructured_kinds_output_has_areas():
    assert_summary(seen(on_a_mesh()), 2.5, 0.0, 5.0, ("area",))


def test_the_areas_of_a_mesh_are_worked_out_once(monkeypatch):
    """They are the weights, and they say whether the cells cover the globe."""
    calls = []

    def counted(lat, lon):
        calls.append(lat.shape)
        return polygon_area(lat, lon)

    monkeypatch.setattr("mipwright.summary.polygon_area", counted)
    ds = on_a_mesh()
    ds["x"].attrs["cell_methods"] = "area: mean where land time: mean"
    assert_summary(seen(ds), 2.5, 0.0, 5.0, ("area",))
    assert len(calls) == 1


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


@pytest.mark.parametrize("lazy", [False, True])
def test_a_file_without_a_value_is_not_written(tmp_path, lazy):
    spec, ds = finished(RSUT)
    ds[spec.out_name] = ds[spec.out_name].where(False)
    ds = ds.chunk({"time": 5}) if lazy else ds
    watch = Watch(ds, spec.out_name)
    with pytest.raises(MipwrightError, match="every value is missing"):
        write(
            ds,
            spec,
            ident(),
            GRID,
            KINDS,
            root=tmp_path,
            version="v20261223",
            watch=watch,
            refuse=watch.problems,
        )
    assert [p for p in tmp_path.rglob("*") if p.is_file()] == []


def test_a_number_too_large_for_the_file_is_infinite(tmp_path):
    """1e300 fits in the model's float64, not in the file's float32."""
    spec = finished(RSUT)[0]
    data = canonical_data(months=12)
    data["x"] = data["x"].astype("float64")
    data["x"].attrs = {"units": "W m-2"}
    data["x"][2, 0, 0] = 1e300
    with np.errstate(over="ignore"):
        ds = finish(data, spec, KINDS).dataset
        found = seen(ds, spec.out_name)
    assert found.infinite is not None and (found.infinite.count, found.infinite.of) == (1, 12)
    assert found.infinite.first is not None and "-03-" in found.infinite.first
