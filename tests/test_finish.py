from typing import cast

import numpy as np
import pytest
import xarray as xr
from helpers import LEVELS_HPA, canonical_data, native_data, with_categories

from mipwright import plugins
from mipwright.errors import MipwrightError
from mipwright.finish import check, finish
from mipwright.kinds import AxisKind
from mipwright.mip import compile_variable

KINDS = {n: cast(AxisKind, k) for n, k in plugins.load("mipwright.kinds").items()}
CLAIMS = {name: kind.claims for name, kind in KINDS.items()}

TAS = "atmos.tas.tavg-h2m-hxy-u.mon.glb"
RSUT = "atmos.rsut.tavg-u-hxy-u.mon.glb"
TA = "atmos.ta.tavg-p19-hxy-air.mon.glb"
TASMAX = "atmos.tas.tmax-h2m-hxy-u.day.glb"


def spec(branded):
    return compile_variable(branded, horizontal="regular_xy", kinds=CLAIMS)


def result(units="K", levels=None, **attrs):
    ds = canonical_data(levels=levels)
    ds["x"].attrs = {"units": units, **attrs}
    return ds


def test_tas():
    out = finish(result(online_operation="average"), spec(TAS), KINDS).dataset
    tas = out["tas"]
    assert tas.dims == ("time", "lat", "lon")
    assert tas.dtype == np.float32
    assert tas.attrs == {
        "standard_name": "air_temperature",
        "long_name": "Near-Surface Air Temperature",
        "comment": "near-surface (usually, 2 meter) air temperature",
        "units": "K",
        "cell_methods": "area: time: mean",
        "cell_measures": "area: areacella",
    }
    assert tas.encoding == {
        "dtype": "float32",
        "_FillValue": np.float32(1e20),
        "coordinates": "height",
        "missing_value": np.float32(1e20),
    }
    assert sorted(map(str, out.data_vars)) == ["lat_bnds", "lon_bnds", "tas", "time_bnds"]
    assert out.attrs == {}


def test_coordinates_and_bounds_get_no_fill_value_or_coordinates_attribute():
    out = finish(result(), spec(TAS), KINDS).dataset
    for name in ("time", "lat", "lon", "height", "time_bnds", "lat_bnds", "lon_bnds"):
        assert out[name].encoding.get("_FillValue", "unset") is None, name
        assert out[name].encoding.get("coordinates", "unset") is None, name


def test_every_check_ran_and_passed():
    results = finish(result(), spec(TAS), KINDS).results
    assert {r.status for r in results} <= {"pass", "na"}
    assert [r.name for r in results][:2] == ["variable.attrs", "variable.dimensions"]
    assert "scalar.value" in {r.name for r in results}


def test_ta_dimensions_in_cf_order():
    out = finish(result(levels=LEVELS_HPA), spec(TA), KINDS).dataset
    assert out["ta"].dims == ("time", "plev", "lat", "lon")


GPP_LUT = "land.gppLut.tavg-u-hxy-multi.mon.glb"


@pytest.mark.parametrize("make", [canonical_data, native_data])
def test_categories_come_after_the_time(make):
    horizontal = "regular_xy" if make is canonical_data else "unstructured_xy"
    s = compile_variable(GPP_LUT, horizontal=horizontal, kinds=CLAIMS)
    data = with_categories(canonical_data() if make is canonical_data else monthly_cells())
    data["x"].attrs = {"units": "kg m-2 s-1"}
    out = finish(data, s, KINDS).dataset
    cells = ("lat", "lon") if make is canonical_data else ("i",)
    assert out["gppLut"].dims == ("time", "landuse", *cells)
    assert "sector" in out["gppLut"].encoding["coordinates"].split()
    out["gppLut"] = out["gppLut"].transpose(*cells, "time", "landuse")
    [bad] = [r for r in check(out, s, KINDS) if r.status == "fail"]
    assert bad.name == "variable.dimensions"


def monthly_cells():
    """``native_data`` with the time axis of ``canonical_data``."""
    months = canonical_data()
    cells = native_data(days=3).drop_vars(["time", "time_bounds"])
    return cells.assign_coords(time=months["time"]).assign(time_bounds=months["time_bounds"])


def test_units_are_converted_from_the_data():
    data = result(units="degC")
    out = finish(data, spec(TAS), KINDS).dataset
    np.testing.assert_allclose(
        out["tas"].sel(lat=60.0, lon=240.0).values,
        data["x"].sel(lat=60.0, lon=-120.0).values + 273.15,
        rtol=1e-6,
    )


def test_rsut_from_a_rate_passes_and_from_an_accumulation_fails():
    assert finish(result(units="J m-2 s-1"), spec(RSUT), KINDS).dataset["rsut"].attrs["units"] == (
        "W m-2"
    )
    with pytest.raises(
        MipwrightError, match=r"\[finish\] rsut: can't convert 'J m-2' .*time division"
    ):
        finish(result(units="J m-2"), spec(RSUT), KINDS)


def test_the_direction_of_a_flux_is_not_written():
    s = spec(RSUT)
    assert s.positive == "up"
    assert "positive" not in finish(result(units="W m-2"), s, KINDS).dataset["rsut"].attrs


def test_input_is_not_changed():
    """Lesson: steps that changed their input in place hid bugs; finishing must not."""
    data = result(levels=LEVELS_HPA)
    before = data.copy(deep=True)
    finish(data, spec(TA), KINDS)
    xr.testing.assert_identical(data, before)
    for name in data.variables:
        assert data[name].encoding == before[name].encoding, name


def test_a_level_the_spec_has_no_axis_for():
    with pytest.raises(MipwrightError) as err:
        finish(result(levels=LEVELS_HPA), spec(TAS), KINDS)
    assert err.value.problems == ("the data has dimension 'level' and the spec no axis for it",)


def test_levels_the_data_does_not_have():
    with pytest.raises(MipwrightError) as err:
        finish(result(), spec(TA), KINDS)
    assert err.value.problems == ("the spec needs dimension 'level' and the data has none",)


def test_the_result_must_be_one_canonical_variable():
    data = result()
    data["y"] = data["x"]
    data = data.rename(lat="latitude")
    with pytest.raises(MipwrightError) as err:
        finish(data, spec(TAS), KINDS)
    assert err.value.layer == "recipe"
    assert "one data variable expected, found 2: x, y" in err.value.problems


def test_an_unregistered_kind_is_a_spec_error():
    s = compile_variable(TAS, horizontal="cells", kinds=CLAIMS)
    with pytest.raises(MipwrightError, match=r"\[spec\] .*no registered kind 'cells'"):
        finish(result(), s, KINDS)


def test_check_finds_dimensions_out_of_order():
    s = spec(TA)
    out = finish(result(levels=LEVELS_HPA), s, KINDS).dataset
    out["ta"] = out["ta"].transpose("lat", "lon", "plev", "time")
    failed = {r.name: r.messages for r in check(out, s, KINDS) if r.status == "fail"}
    assert failed == {
        "variable.dimensions": (
            "dimensions ['lat', 'lon', 'plev', 'time'] are not in the order T, names, Z, Y, X",
        )
    }


def test_check_finds_changed_variable_attributes():
    s = spec(TAS)
    out = finish(result(), s, KINDS).dataset
    out["tas"].attrs["cell_methods"] = "time: mean"
    failed = {r.name: r.messages for r in check(out, s, KINDS) if r.status == "fail"}
    assert failed == {
        "variable.attrs": ("cell_methods is 'time: mean', expected 'area: time: mean'",)
    }


def test_check_finds_a_missing_missing_value():
    """Found by the official checker first (ATTR001); now mipwright's own check catches it."""
    s = spec(TAS)
    out = finish(result(), s, KINDS).dataset
    del out["tas"].encoding["missing_value"]
    failed = {r.name: r.messages for r in check(out, s, KINDS) if r.status == "fail"}
    assert failed == {"variable.attrs": ("missing_value None, expected 1e+20",)}


# the data types of coordinates (ADR 0067)


def type_problems(ds, s):
    return {r.name: r.messages for r in check(ds, s, KINDS)}["coordinates.type"]


@pytest.mark.parametrize("name", ["lat", "lon_bnds", "height"])
def test_a_coordinate_in_another_type_is_found(name):
    s = spec(TAS)
    out = finish(result(), s, KINDS).dataset
    out[name] = out[name].astype("float32")
    assert type_problems(out, s) == (
        f"{name}: stored as float32, expected float64 ('double' in the table)",
    )


@pytest.mark.parametrize("name", ["time", "time_bnds"])
def test_a_times_type_is_the_one_it_is_written_in(name):
    s = spec(TAS)
    out = finish(result(), s, KINDS).dataset
    assert type_problems(out, s) == ()
    out[name].encoding["dtype"] = "int64"
    assert type_problems(out, s) == (
        f"{name}: stored as int64, expected float64 ('double' in the table)",
    )


def test_text_must_be_stored_as_characters():
    s = spec("ocnBgchem.dfe.tavg-ols-hxy-sea.mon.glb")
    out = finish(result(units="mol m-3"), s, KINDS).dataset
    assert type_problems(out, s) == ()
    out["seasurface"] = ((), 0.0)
    assert type_problems(out, s) == (
        "seasurface: stored as float64, expected text ('character' in the table)",
    )


@pytest.mark.parametrize("name", ["latitude", "vertices_longitude"])
def test_the_types_on_a_native_grid_are_checked_too(name):
    s = compile_variable(TASMAX, horizontal="unstructured_xy", kinds=CLAIMS)
    out = finish(native_data(), s, KINDS).dataset
    out[name] = out[name].astype("float32")
    assert type_problems(out, s) == (
        f"{name}: stored as float32, expected float64 ('double' in the table)",
    )


# native grid (ADR 0009)


def test_tasmax_on_a_native_grid_keeps_its_corners_and_lists_its_coordinates():
    s = compile_variable(TASMAX, horizontal="unstructured_xy", kinds=CLAIMS)
    out = finish(native_data(), s, KINDS)
    tas = out.dataset["tas"]
    assert tas.dims == ("time", "i")
    assert tas.encoding["coordinates"] == "height latitude longitude"
    assert out.dataset["vertices_latitude"].dims == ("i", "vertices")
    assert {r.status for r in out.results} <= {"pass", "na"}


def test_regular_outputs_list_only_their_scalars():
    assert finish(result(), spec(TAS), KINDS).dataset["tas"].encoding["coordinates"] == "height"
    assert (
        finish(result("W m-2"), spec(RSUT), KINDS).dataset["rsut"].encoding["coordinates"] is None
    )


def test_a_support_variable_no_kind_used_is_an_error():
    ds = result("W m-2")
    ds["lat_vertices"] = (("lat", "vertex"), np.zeros((3, 4)))
    with pytest.raises(
        MipwrightError, match=r"no axis kind \(regular_xy, time\) used lat_vertices"
    ):
        finish(ds, spec(RSUT), KINDS)


def test_a_layers_bounds_get_no_fill_value():
    out = finish(result(units="degC"), spec("ocean.thetao.tavg-d300m-hxy-sea.mon.glb"), KINDS)
    assert out.dataset["depth_bnds"].encoding == {"_FillValue": None, "coordinates": None}
    assert out.dataset["thetao"].encoding["coordinates"] == "depth"


BASIN = "ocean.basin.ti-u-hxy-u.fx.glb"


def basins(dtype):
    ds = result("1").isel(time=0, drop=True)
    ds = ds.drop_vars([v for v in ds.variables if str(v).startswith("time")])
    ds["x"] = xr.full_like(ds["x"], 3, dtype=dtype)
    return ds


def test_an_output_of_numbers_with_a_meaning():
    out = finish(basins("int64"), spec(BASIN), KINDS).dataset["basin"]
    assert out.dtype == np.int32 and out.encoding["dtype"] == "int32"
    assert out.encoding["_FillValue"] == out.encoding["missing_value"] == -999
    assert out.attrs["flag_values"].tolist() == list(range(11))
    assert out.attrs["flag_values"].dtype == np.int32
    assert out.attrs["flag_meanings"].split()[3] == "pacific_ocean"


def test_whole_numbers_are_not_made_by_rounding():
    with pytest.raises(MipwrightError, match="the table wants whole numbers, and the recipe gives"):
        finish(basins("float32"), spec(BASIN), KINDS)


def test_other_flags_in_the_file_are_found():
    wanted = spec(BASIN)
    ds = finish(basins("int32"), wanted, KINDS).dataset
    ds["basin"].attrs["flag_values"] = np.arange(1, 12, dtype="int32")
    [failed] = [r for r in check(ds, wanted, KINDS) if r.status == "fail"]
    assert failed.name == "variable.attrs" and "flag_values" in failed.messages[0]
