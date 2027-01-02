import dataclasses
from typing import cast

import numpy as np
import pandas as pd
import pytest
import xarray as xr
from helpers import LAND_USE, LEVELS_HPA, canonical_data, native_data, with_categories

from mipwright import plugins
from mipwright.errors import MipwrightError
from mipwright.kinds import AxisKind, bounds_problems
from mipwright.kinds.regular_xy import edges
from mipwright.mip import compile_variable
from mipwright.mips.cmip7 import tables
from mipwright.spec.compile import _axis

KINDS = {n: cast(AxisKind, k) for n, k in plugins.load("mipwright.kinds").items()}
CLAIMS = {name: kind.claims for name, kind in KINDS.items()}


def spec(branded):
    return compile_variable(branded, horizontal="regular_xy", kinds=CLAIMS)


def finish(ds, s):
    for axis in s.axes:
        ds = KINDS[axis.kind].finish(ds, s, axis)
    return ds


def results(ds, s):
    return {
        r.name: r
        for axis in s.axes
        for check in KINDS[axis.kind].checks()
        for r in [check(ds, s, axis)]
    }


def failures(ds, s):
    return {name: r.messages for name, r in results(ds, s).items() if r.status == "fail"}


# Registration and claims


def test_the_kinds_are_registered_and_fit_the_protocol():
    assert sorted(KINDS) == [
        "category",
        "density",
        "depth",
        "formula_levels",
        "latitude",
        "pressure",
        "regular_xy",
        "scalar",
        "sea_pressure",
        "time",
        "unstructured_xy",
    ]
    for name, kind in KINDS.items():
        assert isinstance(kind, AxisKind)
        assert kind.name == name


def test_no_table_axis_is_claimed_twice():
    for name, entry in sorted(tables._table("coordinate")["axis_entry"].items()):
        takers = [k for k, claim in CLAIMS.items() if claim(name, entry)]
        assert len(takers) <= 1, (name, takers)


@pytest.mark.parametrize(
    ("branded", "kinds"),
    [
        ("atmos.tas.tavg-h2m-hxy-u.mon.glb", ["regular_xy", "time", "scalar"]),
        ("atmos.rsut.tavg-u-hxy-u.mon.glb", ["regular_xy", "time"]),
        ("atmos.ta.tavg-p19-hxy-air.mon.glb", ["regular_xy", "pressure", "time"]),
    ],
)
def test_phase_1_variables_compile_with_the_real_kinds(branded, kinds):
    assert [a.kind for a in spec(branded).axes] == kinds


# Finished outputs pass their checks


@pytest.mark.parametrize(
    ("branded", "levels"),
    [
        ("atmos.tas.tavg-h2m-hxy-u.mon.glb", None),
        ("atmos.rsut.tavg-u-hxy-u.mon.glb", None),
        ("atmos.ta.tavg-p19-hxy-air.mon.glb", LEVELS_HPA),
    ],
)
def test_finished_data_passes_every_check(branded, levels):
    s = spec(branded)
    done = finish(canonical_data(levels=levels), s)
    assert failures(done, s) == {}


def test_checks_never_read_the_data(no_reads):
    s = spec("atmos.ta.tavg-p19-hxy-air.mon.glb")
    done = finish(canonical_data(levels=LEVELS_HPA), s)
    done["x"] = xr.Variable(done["x"].dims, no_reads(done["x"].shape), done["x"].attrs)
    assert failures(done, s) == {}


# time


TMAXAVG = "atmos.tas.tmaxavg-h2m-hxy-u.mon.glb"


def test_the_mean_of_daily_maxima_has_climatology_bounds():
    s = spec(TMAXAVG)
    done = finish(canonical_data(), s)
    assert failures(done, s) == {}
    assert done["time"].attrs["climatology"] == "climatology_bnds"
    assert "bounds" not in done["time"].attrs and "time_bnds" not in done
    monthly = finish(canonical_data(), spec("atmos.tas.tavg-h2m-hxy-u.mon.glb"))
    np.testing.assert_array_equal(done["climatology_bnds"], monthly["time_bnds"])
    np.testing.assert_array_equal(done["time"], monthly["time"])


def test_climatology_and_bounds_together_fail_the_check():
    s = spec(TMAXAVG)
    done = finish(canonical_data(), s)
    done["time"].attrs["bounds"] = "climatology_bnds"
    assert "CF allows only one" in failures(done, s)["time.bounds"][0]


def test_ordinary_bounds_are_not_climatology_bounds():
    done = finish(canonical_data(), spec("atmos.tas.tavg-h2m-hxy-u.mon.glb"))
    found = failures(done, spec(TMAXAVG))["time.bounds"]
    assert "climatology attribute is None, expected 'climatology_bnds'" in found[0]


@pytest.mark.parametrize("axis", ["time2", "time3"])
def test_other_climatologies_have_no_kind(axis):
    entry = tables._table("coordinate")["axis_entry"][axis]
    assert [k for k, claim in CLAIMS.items() if claim(axis, entry)] == []


def test_time_is_written_in_days_with_the_model_calendar():
    s = spec("atmos.rsut.tavg-u-hxy-u.mon.glb")
    done = finish(canonical_data(calendar="proleptic_gregorian"), s)
    assert done["time"].encoding == {
        "units": "days since 1850-01-01",
        "calendar": "proleptic_gregorian",
        "dtype": "float64",
    }
    assert done["time"].attrs["bounds"] == "time_bnds"
    assert done["time_bnds"].dims == ("time", "bnds")
    assert "time_bounds" not in done


def test_gregorian_is_written_as_proleptic_gregorian_after_1582():
    """Found by the official checker first (ATTR004, TIME003a): CF deprecates gregorian, CMIP7
    recommends proleptic_gregorian; from 1582-10-15 on the numbers are the same."""
    s = spec("atmos.rsut.tavg-u-hxy-u.mon.glb")
    for calendar in ("gregorian", "standard"):
        done = finish(canonical_data(calendar=calendar), s)
        assert done["time"].encoding["calendar"] == "proleptic_gregorian"
        assert done["time_bnds"].encoding["calendar"] == "proleptic_gregorian"


def test_a_deprecated_calendar_name_fails_the_check():
    s = spec("atmos.rsut.tavg-u-hxy-u.mon.glb")
    done = finish(canonical_data(), s)
    done["time"].encoding["calendar"] = "gregorian"
    assert "time.attrs" in failures(done, s)


@pytest.mark.parametrize("calendar", ["366_day", "all_leap", "utc", "tai"])
def test_calendars_cmor_refuses_fail_the_check(calendar):
    s = spec("atmos.tas.tavg-h2m-hxy-u.mon.glb")
    done = finish(canonical_data(calendar=calendar), s)
    (message,) = failures(done, s)["time.attrs"]
    assert f"calendar '{calendar}' is not one CMIP takes" in message


def test_a_time_off_the_middle_of_its_bounds_fails_the_check():
    s = spec("atmos.tas.tavg-h2m-hxy-u.mon.glb")
    ds = canonical_data()
    encoding = dict(ds["time"].encoding)
    ds = ds.assign_coords(time=ds["time"].values + np.timedelta64(5, "D"))
    ds["time"].encoding = encoding
    found = failures(finish(ds, s), s)
    assert list(found) == ["time.middle"]  # still inside the bounds
    assert "3 time(s) not in the middle of their bounds" in found["time.middle"][0]
    assert "is 5 days off" in found["time.middle"][0]


def test_a_time_off_the_middle_by_rounding_is_fine():
    s = spec("atmos.tas.tavg-h2m-hxy-u.mon.glb")
    ds = canonical_data()
    encoding = dict(ds["time"].encoding)
    ds = ds.assign_coords(time=ds["time"].values + np.timedelta64(500, "ms"))
    ds["time"].encoding = encoding
    assert failures(finish(ds, s), s) == {}


def test_longitude_cells_over_more_than_a_circle_fail_the_check():
    s = spec("atmos.tas.tavg-h2m-hxy-u.mon.glb")
    ds = canonical_data().assign_coords(lon=[0.0, 170.0, 340.0])
    found = failures(finish(ds, s), s)
    assert found == {"regular_xy.bounds": ("lon_bnds: cells span 510 degrees, more than a circle",)}


def test_rounded_longitudes_of_a_full_circle_pass():
    s = spec("atmos.tas.tavg-h2m-hxy-u.mon.glb")
    ds = canonical_data().isel(lon=[0] * 1080)
    ds = ds.assign_coords(lon=(np.arange(1080) / 3).astype("float32"))
    assert failures(finish(ds, s), s) == {}


def test_time_bounds_are_never_made_up():
    s = spec("atmos.rsut.tavg-u-hxy-u.mon.glb")
    with pytest.raises(MipwrightError, match="asks for time bounds and the data has none"):
        finish(canonical_data(bounds=False), s)


def test_time_needs_the_calendar_from_the_reader():
    ds = canonical_data()
    ds["time"].encoding = {}
    with pytest.raises(MipwrightError, match="time has no calendar"):
        finish(ds, spec("atmos.rsut.tavg-u-hxy-u.mon.glb"))


def test_daily_data_is_not_monthly():
    s = spec("atmos.rsut.tavg-u-hxy-u.mon.glb")
    ds = canonical_data()
    days = pd.date_range("1850-01-01", periods=4, freq="D").values
    ds = ds.assign_coords(time=days[:-1] + np.timedelta64(12, "h"))
    ds["time"].encoding = {"calendar": "standard"}
    ds["time_bounds"] = (("time", "bound"), np.stack([days[:-1], days[1:]], axis=1))
    assert "time.frequency" in failures(finish(ds, s), s)


@pytest.mark.parametrize(
    ("stamps", "fits"),
    [
        (["1851-01-01", "1852-01-01"], True),
        (["1851-01-01"], True),
        (["1850-12-31T12:00", "1851-12-31T12:00"], False),
        (["1850-12-31T12:00"], False),
    ],
)
def test_the_state_at_the_end_of_a_year_has_one_stamp_only(stamps, fits):
    """Another one gave the file a name that stands for the year before (ADR 0096)."""
    s = spec("land.cVegLut.tpt-u-hxy-multi.yr.glb")
    time = np.array(stamps, "datetime64[ns]")
    ds = xr.Dataset(coords={"time": time})
    ds["time"].encoding = {"calendar": "standard"}
    axis = s.axis("time")
    ds = KINDS["time"].finish(ds, s, axis)
    [found] = [r for c in KINDS["time"].checks() if (r := c(ds, s, axis)).name == "time.frequency"]
    assert (found.status == "fail") is not fits
    if not fits:
        assert "1850-12-31 12:00:00" in str(found)


def test_years_of_the_360_day_calendar_pass_the_frequency_check():
    s = dataclasses.replace(spec("atmos.rsut.tavg-u-hxy-u.mon.glb"), frequency="yr")
    edges = xr.date_range("1850-01-01", periods=4, freq="360D", calendar="360_day", use_cftime=True)
    ds = canonical_data(months=3).drop_vars("time_bounds")
    ds = ds.assign_coords(time=edges[:-1] + (edges[1] - edges[0]) / 2)
    ds["time_bounds"] = (("time", "bound"), np.stack([edges[:-1], edges[1:]], axis=1))
    ds["time"].encoding = {"calendar": "360_day"}
    assert failures(finish(ds, s), s) == {}


def test_a_lost_attribute_is_found():
    s = spec("atmos.rsut.tavg-u-hxy-u.mon.glb")
    done = finish(canonical_data(), s)
    del done["time"].attrs["standard_name"]
    assert failures(done, s) == {"time.attrs": ("time: standard_name is None, expected 'time'",)}


# regular_xy


def test_lon_wraps_and_both_axes_sort_with_the_data():
    s = spec("atmos.rsut.tavg-u-hxy-u.mon.glb")
    ds = canonical_data()
    marker = float(ds["x"].sel(lat=60.0, lon=-120.0).isel(time=0))
    done = finish(ds, s)
    assert done["lon"].values.tolist() == [0.0, 120.0, 240.0]
    assert done["lat"].values.tolist() == [-60.0, 0.0, 60.0]
    assert float(done["x"].sel(lat=60.0, lon=240.0).isel(time=0)) == marker
    assert done["lat_bnds"].values.tolist() == [[-90.0, -30.0], [-30.0, 30.0], [30.0, 90.0]]
    assert done["lat"].dtype == np.float64


def test_float32_lat_lon_are_read_as_their_decimals():
    s = spec("atmos.rsut.tavg-u-hxy-u.mon.glb")
    ds = canonical_data()
    ds = ds.assign_coords(
        lat=ds["lat"].astype("float32") + np.float32(0.45),
        lon=ds["lon"].astype("float32") + np.float32(0.45),
    )
    done = finish(ds, s)
    assert done["lat"].values.tolist() == [-59.55, 0.45, 60.45]
    assert done["lon"].values.tolist() == [0.45, 120.45, 240.45]
    assert done["lon_bnds"].values[0].tolist() == [-59.55, 60.45]


def test_a_longitude_just_below_zero_is_zero():
    """-1e-14 % 360 is 360.0 in floating point: the first column would become the last."""
    ds = canonical_data()
    ds = ds.assign_coords(lon=[-1e-14, 120.0, 240.0])
    done = finish(ds, spec("atmos.rsut.tavg-u-hxy-u.mon.glb"))
    assert done["lon"].values.tolist() == [0.0, 120.0, 240.0]
    np.testing.assert_array_equal(
        done["x"].isel(lon=0).sel(lat=60.0), ds["x"].isel(lon=0).sel(lat=60.0)
    )


def test_a_longitude_given_twice_fails_the_check():
    """0 and 360 are the same column: some files repeat it to close the circle."""
    s = spec("atmos.rsut.tavg-u-hxy-u.mon.glb")
    ds = canonical_data().isel(lon=[0, 1, 2, 0]).assign_coords(lon=[0.0, 120.0, 240.0, 360.0])
    assert failures(finish(ds, s), s) == {"regular_xy.values": ("lon: not strictly increasing",)}


def test_latitudes_beyond_the_poles_fail_the_check():
    s = spec("atmos.rsut.tavg-u-hxy-u.mon.glb")
    ds = canonical_data().assign_coords(lat=[95.0, 0.0, -95.0])
    found = failures(finish(ds, s), s)
    assert found["regular_xy.values"] == ("lat: -95 below -90", "lat: 95 above 90")


def test_regular_xy_refuses_a_native_mesh():
    with pytest.raises(
        MipwrightError, match=r"needs dimensions lat and lon; missing \['lat', 'lon'"
    ):
        finish(native_data(), spec("atmos.rsut.tavg-u-hxy-u.mon.glb"))


def test_edges_of_a_single_point_are_refused():
    with pytest.raises(MipwrightError, match="single grid point"):
        edges(np.array([0.0]))


# pressure

P19 = "atmos.ta.tavg-p19-hxy-air.mon.glb"


def test_pressure_levels_in_pa_in_table_order_without_extras():
    s = spec("atmos.ta.tavg-p19-hxy-air.mon.glb")
    done = finish(canonical_data(levels=LEVELS_HPA), s)
    assert done["plev"].values.tolist() == list(s.axis("pressure").values or ())
    assert done["plev"].attrs["units"] == "Pa"
    # the data moved with its level: 1000 hPa is the last canonical level and the first output one
    src = canonical_data(levels=LEVELS_HPA)["x"].sel(level=1000.0)
    np.testing.assert_array_equal(
        done["x"].isel(plev=0).sel(lat=0.0, lon=0.0), src.sel(lat=0.0, lon=0.0)
    )


def test_missing_pressure_levels_are_listed():
    s = spec("atmos.ta.tavg-p19-hxy-air.mon.glb")
    with pytest.raises(
        MipwrightError, match=r"2 requested level\(s\) not in the data \(Pa\): 92500, 100$"
    ):
        finish(canonical_data(levels=[v for v in LEVELS_HPA if v not in (925, 1)]), s)


@pytest.mark.parametrize("extra", [(1.01, 0.99), (0.99, 1.01)])
def test_the_nearest_of_several_close_levels_is_taken(extra):
    """The table's tolerance is 1 Pa: levels at 99, 100 and 101 Pa are all close to 100 Pa."""
    ds = canonical_data(levels=[extra[0], *LEVELS_HPA, extra[1]])
    done = finish(ds, spec(P19))
    np.testing.assert_array_equal(
        done["x"].sel(plev=100.0, lat=0.0, lon=0.0), ds["x"].sel(level=1.0, lat=0.0, lon=0.0)
    )


def test_two_levels_as_close_as_each_other_are_refused():
    levels = [v for v in LEVELS_HPA if v not in (925, 1)]
    with pytest.raises(MipwrightError) as err:
        finish(canonical_data(levels=[*levels, 0.995, 1.005]), spec(P19))
    assert err.value.message.endswith(
        "1 requested level(s) not in the data (Pa): 92500; "
        "1 requested level(s) with two equally close in the data (Pa): 100"
    )


def test_a_level_without_a_value_is_no_level():
    levels = [v if v != 925 else np.nan for v in LEVELS_HPA]
    with pytest.raises(MipwrightError, match=r"not in the data \(Pa\): 92500$"):
        finish(canonical_data(levels=levels), spec(P19))


def test_levels_of_another_kind_are_refused():
    ds = canonical_data(levels=LEVELS_HPA)
    ds["level"].attrs["level_kind"] = "height"
    with pytest.raises(MipwrightError, match="level_kind is 'height'"):
        finish(ds, spec("atmos.ta.tavg-p19-hxy-air.mon.glb"))


def test_reversed_levels_fail_the_check():
    s = spec("atmos.ta.tavg-p19-hxy-air.mon.glb")
    done = finish(canonical_data(levels=LEVELS_HPA), s)
    done = done.isel(plev=slice(None, None, -1))
    assert "pressure.values" in failures(done, s)


# scalar


def test_height_is_a_scalar_coordinate():
    s = spec("atmos.tas.tavg-h2m-hxy-u.mon.glb")
    done = finish(canonical_data(), s)
    assert done["height"].ndim == 0
    assert float(done["height"]) == 2.0
    assert done["height"].attrs == {
        "standard_name": "height",
        "long_name": "height",
        "units": "m",
        "axis": "Z",
        "positive": "up",
    }


def test_wrong_scalar_value_fails_the_check():
    s = spec("atmos.tas.tavg-h2m-hxy-u.mon.glb")
    done = finish(canonical_data(), s)
    done = done.assign_coords(height=done["height"].copy(data=10.0))
    assert failures(done, s) == {"scalar.value": ("height: 10, expected 2",)}


DFE_SURFACE = "ocnBgchem.dfe.tavg-ols-hxy-sea.mon.glb"


def test_a_height_dimension_is_no_scalar():
    ds = canonical_data().expand_dims(height=[2.0])
    with pytest.raises(MipwrightError, match="'height' is a dimension, the table wants a scalar"):
        finish(ds, spec("atmos.tas.tavg-h2m-hxy-u.mon.glb"))


def test_ocean_surface_is_a_character_scalar():
    s = spec(DFE_SURFACE)
    assert s.axis("scalar").value == "ocean_surface_layer"
    done = finish(canonical_data(), s)
    assert done["seasurface"].ndim == 0
    assert done["seasurface"].values.item() == b"ocean_surface_layer"
    assert done["seasurface"].attrs == {"long_name": "Ocean surface coordinate"}
    assert done["seasurface"].encoding == {"dtype": "S1", "char_dim_name": "strlen"}
    assert failures(done, s) == {}


def test_wrong_character_value_fails_the_check():
    s = spec(DFE_SURFACE)
    done = finish(canonical_data(), s)
    done = done.assign_coords(seasurface=done["seasurface"].copy(data=np.bytes_(b"sea_floor")))
    assert failures(done, s) == {
        "scalar.value": ("seasurface: 'sea_floor', expected 'ocean_surface_layer'",)
    }


def test_every_ocean_surface_output_compiles():
    entries = tables._table("ocnBgchem")["variable_entry"]
    surface = {
        f"ocnBgchem.{n.replace('_', '.', 1)}"
        for n, e in entries.items()
        if "osurf" in e["dimensions"]
    }
    outputs = sorted(c for c in tables._descriptions() if ".".join(c.split(".")[:3]) in surface)
    assert len(surface) == 32 and len(outputs) >= 32
    for branded in outputs:
        assert spec(branded).axis("scalar").value == "ocean_surface_layer", branded


# unstructured_xy

TASMAX = "atmos.tas.tmax-h2m-hxy-u.day.glb"


def native_spec(branded=TASMAX):
    return compile_variable(branded, horizontal="unstructured_xy", kinds=CLAIMS)


def test_tasmax_compiles_with_one_horizontal_axis():
    assert [a.kind for a in native_spec().axes] == ["unstructured_xy", "time", "scalar"]


def test_native_finish_writes_the_cmor_unstructured_layout():
    s = native_spec()
    done = finish(native_data(), s)
    assert done["x"].dims == ("time", "i")
    assert done["i"].values.tolist() == [0, 1, 2, 3]
    assert done["i"].attrs == {"long_name": "cell index along first dimension", "units": "1"}
    assert done["latitude"].dims == done["longitude"].dims == ("i",)
    assert done["vertices_latitude"].dims == ("i", "vertices")
    assert done["longitude"].attrs == {
        "standard_name": "longitude",
        "long_name": "longitude",
        "units": "degrees_east",
        "bounds": "vertices_longitude",
    }
    assert done["longitude"].values.tolist() == [225.0, 315.0, 45.0, 135.0]  # wrapped, not sorted
    assert not {"lat", "lon", "cell", "lat_vertices", "lon_vertices"} & set(done.variables)
    assert failures(done, s) == {}


def test_native_cell_order_is_kept():
    s = native_spec()
    ds = native_data()
    done = finish(ds, s)
    assert done["x"].values.tolist() == ds["x"].values.tolist()


def test_native_float32_coordinates_are_read_as_their_decimals():
    s = native_spec()
    ds = native_data()
    ds = ds.assign_coords(lat=ds["lat"].astype("float32") + np.float32(0.45))
    done = finish(ds, s)
    assert done["latitude"].dtype == np.float64
    assert done["latitude"].values.tolist() == [0.45] * 4


def test_native_corners_are_never_made_up():
    with pytest.raises(MipwrightError, match="the reader must provide them"):
        finish(native_data(vertices=False), native_spec())


def test_native_checks_find_a_centre_outside_its_cell_and_an_axis_attribute():
    s = native_spec()
    done = finish(native_data(), s)
    done["latitude"].values[0] = 40.0
    done["longitude"].attrs["axis"] = "X"
    found = failures(done, s)
    assert found["unstructured_xy.vertices"] == (
        "latitude: 1 centre(s) outside their cell's corners",
    )
    assert found["unstructured_xy.attrs"] == (
        "longitude: has an axis attribute, but it is auxiliary",
    )


def test_native_latitudes_beyond_the_poles_fail_the_check():
    s = native_spec()
    ds = native_data()
    shift = np.array([95.0, -95.0, 0.0, 0.0])
    ds = ds.assign_coords(lat=("cell", shift))
    ds["lat_vertices"] = ds["lat_vertices"] + xr.DataArray(shift, dims="cell")
    assert failures(finish(ds, s), s) == {
        "unstructured_xy.values": ("latitude: -95 below -90", "latitude: 95 above 90"),
        "unstructured_xy.vertices": ("vertices_latitude: values beyond +-90",),
    }


def test_native_cells_need_three_corners():
    s = native_spec()
    found = failures(finish(native_data().isel(vertex=[0, 1]), s), s)
    assert found == {
        "unstructured_xy.vertices": tuple(
            f"vertices_{name}: dimensions ('i', 'vertices') (4, 2), expected (i, >=3)"
            for name in ("latitude", "longitude")
        )
    }


def test_a_lost_or_shuffled_cell_index_fails_the_check():
    s = native_spec()
    done = finish(native_data(), s)
    for changed in (done.drop_vars("i"), done.assign_coords(i=("i", [1, 0, 2, 3]))):
        assert failures(changed, s)["unstructured_xy.values"] == ("i: not the index 0 .. n-1",)


def test_unstructured_xy_lists_everything_a_regular_grid_lacks():
    with pytest.raises(MipwrightError) as refused:
        finish(canonical_data(), native_spec())
    assert refused.value.problems == (
        "no dimension 'cell'",
        "lat: dimensions ('lat',), expected ('cell',)",
        "lon: dimensions ('lon',), expected ('cell',)",
        "no 'lat_vertices': cell corners can't be inferred, the reader must provide them",
        "no 'lon_vertices': cell corners can't be inferred, the reader must provide them",
    )


def test_native_corners_in_the_wrong_order_of_dimensions_are_refused():
    ds = native_data()
    ds["lat_vertices"] = ds["lat_vertices"].T
    with pytest.raises(MipwrightError, match=r"expected \('cell', 'vertex'\)"):
        finish(ds, native_spec())


def test_native_checks_never_read_the_data(no_reads):
    s = native_spec()
    done = finish(native_data(), s)
    done["x"] = xr.Variable(done["x"].dims, no_reads(done["x"].shape), done["x"].attrs)
    assert failures(done, s) == {}


def test_native_cells_across_0e_keep_their_shape():
    """Found on the real g235 grid (Levante, Phase 2): corners wrapped one by one into [0, 360)
    gave a cell at 0 E corners 9 and 351, a cell 342 degrees wide."""
    s = native_spec()
    ds = native_data()
    ds = ds.assign_coords(lon=("cell", [0.0, 90.0, 180.0, 270.0]))
    ds["lon_vertices"] = (("cell", "vertex"), [[9.0, 9.0, 351.0, 351.0]] + [[0.0] * 4] * 3)
    ds["lon_vertices"].values[1:] = ds["lon"].values[1:, None] + [-45.0, 45.0, 45.0, -45.0]
    done = finish(ds, s)
    assert done["vertices_longitude"].values[0].tolist() == [9.0, 9.0, -9.0, -9.0]
    assert done["vertices_longitude"].values[3].tolist() == [225.0, 315.0, 315.0, 225.0]
    assert failures(done, s) == {}
    done["vertices_longitude"].values[0, 2] = 351.0
    assert failures(done, s) == {
        "unstructured_xy.vertices": (
            "vertices_longitude: 1 cell(s) with a corner over 180 deg away",
        )
    }


def test_a_native_longitude_just_below_zero_is_zero():
    ds = native_data()
    ds = ds.assign_coords(lon=("cell", [-1e-14, 90.0, 180.0, 270.0]))
    ds["lon_vertices"] = ("cell", "vertex"), ds["lon"].values[:, None] + [-45.0, 45.0, 45.0, -45.0]
    done = finish(ds, native_spec())
    assert done["longitude"].values[0] == 0.0
    np.testing.assert_allclose(done["vertices_longitude"].values[0], [-45.0, 45.0, 45.0, -45.0])


# depth

DISSIC = "ocnBgchem.dissic.tavg-ol-hxy-sea.mon.glb"
INTERFACES = [0.0, 5.0, 10.0, 20.0]


def ocean_spec(branded=DISSIC):
    return compile_variable(
        branded, horizontal="unstructured_xy", kinds=CLAIMS, levels={"olevel": "depth_coord"}
    )


def ocean_data(bounds=True, positive="down", units="m"):
    """FESOM-like canonical data: (time, cell, level), level mid-points positive down."""
    ds = native_data()
    starts = np.array(["1850-01-01", "1850-02-01", "1850-03-01", "1850-04-01"], "datetime64[ns]")
    ds = ds.assign_coords(time=starts[:-1] + (starts[1:] - starts[:-1]) / 2)
    ds["time_bounds"] = (("time", "bound"), np.stack([starts[:-1], starts[1:]], axis=1))
    ds["time"].encoding = {"calendar": "standard"}
    edges = np.array(INTERFACES)
    mid = (edges[:-1] + edges[1:]) / 2
    sign = -1.0 if positive == "up" else 1.0
    scale = 100.0 if units == "cm" else 1.0
    x = np.arange(3 * 4 * 3, dtype="float32").reshape(3, 4, 3)
    ds["x"] = (("time", "cell", "level"), x, {"units": "mol m-3"})
    ds = ds.assign_coords(
        level=(
            "level",
            sign * scale * mid,
            {"units": units, "positive": positive, "level_kind": "depth"},
        )
    )
    if bounds:
        edges = np.stack([INTERFACES[:-1], INTERFACES[1:]], axis=1)
        ds["level_bounds"] = (("level", "bound"), sign * scale * edges)
    return ds


def test_ocean_spec_takes_depth_for_olevel():
    s = ocean_spec()
    assert [a.kind for a in s.axes] == ["unstructured_xy", "depth", "time"]


def test_depth_takes_the_layers_of_the_soil():
    s = compile_variable(
        "land.tsl.tavg-sl-hxy-lnd.mon.glb", horizontal="unstructured_xy", kinds=CLAIMS
    )
    assert s.axis("depth").table_axis == "sdepth"
    ds = ocean_data().rename(x="tsl")
    ds["tsl"].attrs["units"] = "K"
    done = finish(ds, s)
    assert done["depth"].values.tolist() == [2.5, 7.5, 15.0]
    assert done["depth_bnds"].values.tolist() == [[0.0, 5.0], [5.0, 10.0], [10.0, 20.0]]
    assert done["depth"].attrs["bounds"] == "depth_bnds" and "lev" not in done
    assert failures(done, s) == {}


def test_depth_levels_and_bounds_from_the_data():
    s = ocean_spec()
    done = finish(ocean_data(), s)
    assert done["lev"].values.tolist() == [2.5, 7.5, 15.0]
    assert done["lev_bnds"].values.tolist() == [[0.0, 5.0], [5.0, 10.0], [10.0, 20.0]]
    assert done["lev"].attrs["positive"] == "down"
    assert done["lev"].attrs["bounds"] == "lev_bnds"
    assert "level_bounds" not in done
    assert failures(done, s) == {}


def test_depth_positive_up_in_cm_is_turned_down_in_m_with_the_data():
    s = ocean_spec()
    ds = ocean_data(positive="up", units="cm")
    done = finish(ds, s)
    assert done["lev"].values.tolist() == [2.5, 7.5, 15.0]
    assert done["lev_bnds"].values.tolist() == [[0.0, 5.0], [5.0, 10.0], [10.0, 20.0]]
    top = done["x"].sel(lev=2.5).isel(time=0).values.tolist()
    assert top == ds["x"].isel(level=0, time=0).values.tolist()
    assert failures(done, s) == {}


@pytest.mark.parametrize(("units", "scale"), [("m", 1), ("cm", 100)])
def test_float32_depths_are_read_as_their_decimals(units, scale):
    """Before the units are converted: a product of float32 numbers has other decimals."""
    s = ocean_spec()
    ds = ocean_data(units=units)
    level = np.array([0.45, 1.35, 2.7]) * scale
    edges = np.array([[0.0, 0.9], [0.9, 1.8], [1.8, 3.6]]) * scale
    ds = ds.assign_coords(level=ds["level"].copy(data=level.astype("float32")))
    ds["level_bounds"] = (("level", "bound"), edges.astype("float32"))
    done = finish(ds, s)
    np.testing.assert_allclose(done["lev"], [0.45, 1.35, 2.7], rtol=1e-15)
    np.testing.assert_allclose(done["lev_bnds"], [[0.0, 0.9], [0.9, 1.8], [1.8, 3.6]], rtol=1e-15)


def test_depth_bounds_are_never_made_up():
    with pytest.raises(MipwrightError, match="grid provider"):
        finish(ocean_data(bounds=False), ocean_spec())


def test_depth_refuses_pressure_levels():
    ds = ocean_data()
    ds["level"].attrs["level_kind"] = "pressure"
    with pytest.raises(MipwrightError, match="level_kind is 'pressure'"):
        finish(ds, ocean_spec())


def test_depth_refuses_the_edges_of_layers():
    ds = ocean_data(bounds=False)
    ds["level"].attrs["level_at"] = "edges"
    with pytest.raises(MipwrightError, match="use layer_mean in the recipe"):
        finish(ds, ocean_spec())


def test_depth_checks_find_gaps_and_negative_depths():
    s = ocean_spec()
    done = finish(ocean_data(), s)
    done["lev_bnds"].values[1, 0] = 6.0
    done["lev_bnds"].values[0, 0] = -1.0
    assert failures(done, s) == {
        "depth.values": ("lev_bnds: -1 below 0.0",),
        "depth.bounds": ("lev_bnds: cells don't touch (upper bound != next lower bound)",),
    }


def test_depth_refuses_data_without_levels():
    ds = ocean_data(bounds=False).isel(level=0, drop=True)
    with pytest.raises(MipwrightError, match="needs depth levels; the data has none"):
        finish(ds, ocean_spec())


def test_depth_checks_find_a_repeated_and_a_far_too_deep_level():
    s = ocean_spec()
    ds = ocean_data()
    ds = ds.assign_coords(level=("level", [2.5, 2.5, 20000.0], ds["level"].attrs))
    assert failures(finish(ds, s), s)["depth.values"] == (
        "lev: not strictly increasing",
        "lev: 20000 above 12000.0",
    )


def test_a_cell_around_the_pole_reaches_beyond_its_corners():
    """A cell around the pole: its centre is nearer the pole than every corner (CORE3 node
    96790 at 89.96 N); a centre beyond the corners elsewhere is still found."""
    s = native_spec()
    ds = native_data()
    ring = np.array([0.0, 90.0, 180.0, 270.0])
    lat_v, lon_v = ds["lat_vertices"].values.copy(), ds["lon_vertices"].values.copy()
    lat_v[0], lon_v[0] = 89.8, ring
    ds = ds.assign_coords(
        lat=ds["lat"].copy(data=np.r_[89.96, ds["lat"].values[1:]]),
        lon=ds["lon"].copy(data=np.r_[-4.0, ds["lon"].values[1:]]),
        lat_vertices=ds["lat_vertices"].copy(data=lat_v),
        lon_vertices=ds["lon_vertices"].copy(data=lon_v),
    )
    assert failures(finish(ds, s), s) == {}
    lat_v[0], lon_v[0] = 89.8, [0.0, 10.0, 20.0, 10.0]  # no turn: not around the pole
    ds = ds.assign_coords(
        lat_vertices=ds["lat_vertices"].copy(data=lat_v),
        lon_vertices=ds["lon_vertices"].copy(data=lon_v),
    )
    assert failures(finish(ds, s), s) == {
        "unstructured_xy.vertices": ("latitude: 1 centre(s) outside their cell's corners",)
    }


def axis_with_bounds(values, edges):
    ds = xr.Dataset({"t_bnds": (("t", "bnds"), edges)}, coords={"t": values})
    ds["t"].attrs["bounds"] = "t_bnds"
    return ds


@pytest.mark.parametrize("years", [1, 12])
def test_a_missing_hour_is_found_however_long_the_run(years):
    """The tolerance was relative to the seconds since the start: a gap of an hour passed after
    11 years of hourly data."""
    starts = pd.date_range("1850-01-01", periods=years * 365 * 24, freq="h").values
    keep = np.delete(np.arange(len(starts)), len(starts) - 10)
    ds = axis_with_bounds(
        starts[keep] + np.timedelta64(30, "m"),
        np.stack([starts[keep], starts[keep] + np.timedelta64(1, "h")], axis=1),
    )
    assert bounds_problems(ds, "t", "t_bnds") == [
        "t_bnds: cells don't touch (upper bound != next lower bound)"
    ]


@pytest.mark.parametrize(
    ("seconds", "fits"), [(0, True), (1, True), (-1, True), (2, False), (-2, False), (21600, False)]
)
def test_months_touch_to_the_second(seconds, fits):
    """The tolerance was 1 % of the month: a gap or an overlap of 6 hours passed."""
    s = spec("atmos.tas.tavg-h2m-hxy-u.mon.glb")
    ds = finish(canonical_data(), s)
    later = np.arange(ds.sizes["time"]) * np.timedelta64(seconds, "s")
    moved = ds.assign_coords(time=ds["time"].copy(data=ds["time"].values + later))
    moved["time_bnds"] = (("time", "bnds"), ds["time_bnds"].values + later[:, None])
    assert failures(moved, s) == (
        {}
        if fits
        else {"time.bounds": ("time_bnds: cells don't touch (upper bound != next lower bound)",)}
    )


@pytest.mark.parametrize(
    ("branded", "name", "value", "bounds"),
    [
        ("ocean.thetao.tavg-d300m-hxy-sea.mon.glb", "depth", 150.0, [0.0, 300.0]),
        ("atmos.clcalipso.tavg-560hPa-hxy-air.mon.glb", "plev", 56000.0, [68000.0, 44000.0]),
    ],
)
def test_a_layer_is_written_with_the_tables_bounds(branded, name, value, bounds):
    s = spec(branded)
    done = finish(canonical_data(), s)
    assert done[name].item() == value
    assert done[name].attrs["bounds"] == f"{name}_bnds"
    assert done[f"{name}_bnds"].dims == ("bnds",)
    assert done[f"{name}_bnds"].values.tolist() == bounds
    assert failures(done, s) == {}
    missing = done.drop_vars(f"{name}_bnds")
    assert failures(missing, s) == {"scalar.value": (f"{name}_bnds: None, expected {bounds}",)}
    done[f"{name}_bnds"].values[1] = 1.0
    assert "scalar.value" in failures(done, s)


def test_every_scalar_that_must_have_bounds_gets_them_from_the_table():
    entries = tables._table("coordinate")["axis_entry"]
    layers = {n for n, e in entries.items() if e["value"] and e["must_have_bounds"] == "yes"}
    assert len(layers) == 10
    for name in layers:
        axis = _axis(tables, name, entries[name], kind="scalar")
        assert axis.bounds_values is not None, name
        assert min(axis.bounds_values) <= float(cast(float, axis.value)) <= max(axis.bounds_values)


@pytest.mark.parametrize("name", ["lat", "lon", "lat_vertices", "lon_vertices"])
def test_a_cell_without_a_centre_or_corner_fails(name):
    s = native_spec()
    ds = native_data()
    values = ds[name].values.copy()
    values[1] = np.nan
    ds[name] = ds[name].copy(data=values)
    assert any("missing value" in m for ms in failures(finish(ds, s), s).values() for m in ms)


def test_bounds_with_missing_values_fail():
    ds = axis_with_bounds([1.0, 2.0], [[0.5, 1.5], [1.5, np.nan]])
    assert bounds_problems(ds, "t", "t_bnds") == ["t: 1 missing value(s) in it or its bounds"]


def test_a_character_axis_keeps_the_text_it_requests():
    """Turning the basins into numbers was a ValueError for a kind that takes the axis."""
    axis = _axis(tables, "basin", tables._table("coordinate")["axis_entry"]["basin"], kind="basin")
    assert axis.values is not None and all(isinstance(v, str) for v in axis.values)


# category


GPP_LUT = "land.gppLut.tavg-u-hxy-multi.mon.glb"
COVER = "land.landCoverFrac.tavg-u-hxy-u.mon.glb"


def test_categories_are_written_in_the_tables_order_with_their_data():
    s = spec(GPP_LUT)
    names = ["urban", "crops", "primary_and_secondary_land", "pastures"]
    data = with_categories(canonical_data(), names)
    done = finish(data, s)
    assert failures(done, s) == {}
    assert [n.decode() for n in done["sector"].values] == list(LAND_USE)
    assert done["sector"].dims == ("landuse",) and "landuse" not in done.variables
    assert done["sector"].attrs == {"standard_name": "area_type", "long_name": "Land use type"}
    assert done["sector"].encoding == {"dtype": "S1", "char_dim_name": "strlen"}
    first = done["x"].isel(time=0, lat=0, lon=0).values - canonical_data()["x"].values.min()
    urban_first = [100 * names.index(n) for n in LAND_USE]
    np.testing.assert_array_equal(first - first.min(), urban_first)


def test_categories_the_table_doesnt_list_keep_the_models_names_and_order():
    s = spec(COVER)
    done = finish(with_categories(canonical_data(), ["trees", "bare", "grass"]), s)
    assert failures(done, s) == {}
    assert done["sector"].values.tolist() == [b"trees", b"bare", b"grass"]
    assert done["sector"].dims == ("type",)


def test_missing_and_unknown_categories_are_listed():
    data = with_categories(canonical_data(), ["pastures", "crops", "psl", "Städte"])
    with pytest.raises(MipwrightError) as err:
        finish(data, spec(GPP_LUT))
    assert err.value.problems == (
        "the data has no 'primary_and_secondary_land'",
        "the data has no 'urban'",
        "the table has no 'psl'",
        "the table has no 'Städte'",
        "'Städte' is not plain ASCII",
    )


def test_data_without_categories_is_refused():
    with pytest.raises(MipwrightError, match=r"needs categories \(landuse\); the data has none"):
        KINDS["category"].finish(canonical_data(), spec(GPP_LUT), spec(GPP_LUT).axis("category"))


@pytest.mark.parametrize(
    ("change", "said"),
    [
        (lambda ds: ds.drop_vars("sector"), "no variable 'sector'"),
        (lambda ds: ds.isel(landuse=[1, 0, 2, 3]), "expected primary_and_secondary_land, past"),
        (lambda ds: ds.isel(landuse=[0, 0, 2, 3]), "a name is empty or there twice"),
        (lambda ds: ds.assign_coords(landuse=range(4)), "landuse: a variable of its own"),
        (lambda ds: ds.assign_coords(sector=("landuse", range(4))), "expected text on (landuse,)"),
    ],
)
def test_wrong_categories_fail_the_check(change, said):
    s = spec(GPP_LUT)
    done = finish(with_categories(canonical_data()), s)
    assert any(said in m for m in failures(change(done), s)["category.names"])


def test_basins_are_categories_and_lines_are_not():
    """Lines across a strait stand where other outputs have their cells."""
    entries = tables._table("coordinate")["axis_entry"]
    claimed = [n for n, e in sorted(entries.items()) if CLAIMS["category"](n, e)]
    assert claimed == ["basin", "landuse", "modelvegtype", "soilpools", "vegtype"]
