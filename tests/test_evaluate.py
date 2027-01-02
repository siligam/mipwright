from typing import cast

import numpy as np
import pytest
import xarray as xr
from helpers import canonical_data, native_data

from mipwright import plugins
from mipwright.errors import MipwrightError
from mipwright.finish import finish
from mipwright.kinds import AxisKind
from mipwright.mip import compile_variable
from mipwright.recipe import Operation, parse
from mipwright.recipe.evaluate import derive_units, evaluate
from mipwright.units import to_cf

OPS = {n: cast(Operation, op) for n, op in plugins.load("mipwright.operations").items()}
KINDS = {n: cast(AxisKind, k) for n, k in plugins.load("mipwright.kinds").items()}
CLAIMS = {name: kind.claims for name, kind in KINDS.items()}


def radiation():
    """Canonical tisr and tsr as OpenIFS writes them: J m-2 summed over each 1 h step."""
    ds = canonical_data().rename(x="tisr")
    ds["tisr"] = ds["tisr"] * 0 + 3600.0 * 400
    ds["tsr"] = ds["tisr"] * 0 + 3600.0 * 300
    for name in ("tisr", "tsr"):
        ds[name].attrs = {"units": "J m-2", "accumulated": "1h"}
    return ds


def run(text, data, name="out", frequency=None):
    recipe = parse(text, {str(v) for v in data.data_vars}, OPS)
    return evaluate(recipe, data, OPS, name, frequency)


def test_the_builtins_are_registered():
    assert sorted(OPS) == [
        "above_surface",
        "across_latitudes",
        "at_depth",
        "at_least",
        "at_pressure",
        "deaccumulate",
        "deepest_layer",
        "depth_integral",
        "depth_mean",
        "direction",
        "global_mean",
        "layer_integrals",
        "layer_mean",
        "overturning",
        "overturning_by_density",
        "region_sum",
        "regrid_direction",
        "regrid_maximum",
        "regrid_mean",
        "relative_humidity",
        "scale",
        "specific_humidity",
        "surface_layer",
        "take_snapshots",
        "through_openings",
        "time_change",
        "time_max",
        "time_mean",
        "time_min",
        "weighted_depth_mean",
        "weighted_time_mean",
        "wind_speed",
        "zonal_mean",
    ]


def test_rsut_from_tisr_and_tsr_to_finished_output():
    result = run("deaccumulate(tisr - tsr)", radiation(), "rsut")
    assert result["rsut"].attrs == {"units": "J m-2 s-1"}
    np.testing.assert_allclose(result["rsut"].values, 100.0)
    assert "time_bounds" in result
    spec = compile_variable(
        "atmos.rsut.tavg-u-hxy-u.mon.glb", horizontal="regular_xy", kinds=CLAIMS
    )
    out = finish(result, spec, KINDS).dataset
    assert out["rsut"].attrs["units"] == "W m-2"
    np.testing.assert_allclose(out["rsut"].values, 100.0)


def test_rsut_without_deaccumulate_fails_at_finishing():
    """Lesson: a forgotten step must fail on units, not give a value 3600 times too big."""
    result = run("tisr - tsr", radiation(), "rsut")
    spec = compile_variable(
        "atmos.rsut.tavg-u-hxy-u.mon.glb", horizontal="regular_xy", kinds=CLAIMS
    )
    with pytest.raises(MipwrightError, match="missing a time division"):
        finish(result, spec, KINDS)


def test_direct_variable_keeps_its_units():
    data = canonical_data().rename(x="2t")
    assert run("`2t`", data, "tas")["tas"].attrs == {"units": "K"}


def test_period_from_the_recipe_overrides():
    result = run('deaccumulate(tsr, period="6h")', radiation())
    np.testing.assert_allclose(result["out"].values, 300.0 / 6)


def test_deaccumulate_needs_an_accumulated_field():
    data = canonical_data().rename(x="tsr")
    data["tsr"].attrs = {"units": "J m-2"}
    with pytest.raises(MipwrightError, match=r"deaccumulate\(tsr\): not accumulated"):
        run("deaccumulate(tsr)", data)


def test_fields_accumulated_over_different_periods_are_not_added():
    data = radiation()
    data["tsr"].attrs["accumulated"] = "6h"
    with pytest.raises(MipwrightError, match="tisr - tsr: accumulated over 1h and 6h"):
        run("deaccumulate(tisr - tsr)", data)


def test_compatible_units_are_converted_before_adding():
    data = radiation()
    data["tisr"].attrs["units"] = "kJ m-2"
    result = run("tisr + tsr", data)
    assert result["out"].attrs["units"] == "kJ m-2"
    np.testing.assert_allclose(result["out"].values, 3600.0 * 400 + 3600.0 * 300 / 1000)


def test_scale_brings_its_units():
    data = canonical_data().rename(x="intpp")
    data["intpp"].attrs = {"units": "mol m-2 s-1"}
    result = run('scale(intpp, factor=12.011, units="g mol-1")', data)
    assert result["out"].attrs["units"] == "g m-2 s-1"
    np.testing.assert_allclose(result["out"].values, data["intpp"].values * 12.011, rtol=1e-6)


def test_unit_problems_are_found_before_any_data():
    recipe = parse(
        'deaccumulate(tisr, period="1 week") + `2t` + scale(tsr, factor="a")',
        {"tisr", "tsr", "2t"},
        OPS,
    )
    with pytest.raises(MipwrightError) as err:
        derive_units(recipe, {"tisr": "J m-2", "tsr": "J m-2", "2t": "bananas"}, OPS)
    assert err.value.problems == (
        "deaccumulate(tisr, period='1 week'): duration '1 week' not understood; "
        "write e.g. 1h, 30min, 3600s, 1d",
        "2t: units 'bananas' not understood ('bananas' is not defined in the unit registry)",
        "scale(tsr, factor='a'): scale factor must be a number, got 'a'",
    )


def test_derived_units_of_a_product():
    recipe = parse("a * b / 2", {"a", "b"}, OPS)
    assert to_cf(derive_units(recipe, {"a": "kg m-3", "b": "m"}, OPS)) == "kg m-2"


def test_a_number_is_not_a_result():
    with pytest.raises(MipwrightError, match="the result is a number"):
        run("1 + 2", radiation())


def test_unary_minus():
    np.testing.assert_allclose(run("-tsr", radiation())["out"].values, -3600.0 * 300)


def test_inputs_are_not_changed():
    data = radiation()
    before = data.copy(deep=True)
    run("deaccumulate(tisr - tsr)", data)
    xr.testing.assert_identical(data, before)


def test_bounds_follow_only_when_their_dimensions_do():
    data = radiation()
    result = run("deaccumulate(tsr)", data)
    assert sorted(map(str, result.data_vars)) == ["out", "time_bounds"]


def test_a_recipe_that_is_one_input_leaves_the_inputs_attributes_alone():
    # the run record reads the inputs' attributes after evaluating
    data = radiation()
    result = run("tsr", data, "out")
    assert result["out"].attrs == {"units": "J m-2"}
    assert data["tsr"].attrs == {"units": "J m-2", "accumulated": "1h"}


# surface_layer


def ocean(positive="down", depths=(5.0, 15.0, 30.0)):
    """Canonical depth-level data with layer bounds, stored in either direction."""
    ds = canonical_data(levels=list(depths))
    ds["level"].attrs = {"units": "m", "positive": positive, "level_kind": "depth"}
    ds["level_bounds"] = (("level", "bound"), np.array([[0.0, 10.0], [10.0, 20.0], [20.0, 40.0]]))
    return ds


def test_surface_layer_is_the_uppermost_layer_as_it_is():
    ds = ocean()
    out = run("surface_layer(x)", ds)
    assert out["out"].dims == ("time", "lat", "lon")
    np.testing.assert_array_equal(out["out"].values, ds["x"].isel(level=0).values)
    assert "level" not in out.variables and "level_bounds" not in out.variables
    assert out["out"].attrs == {"units": "K"}


def test_surface_layer_finds_the_top_whichever_way_the_levels_are_stored():
    up = ocean(positive="up", depths=(-30.0, -15.0, -5.0))
    np.testing.assert_array_equal(run("surface_layer(x)", up)["out"].values, up["x"].isel(level=2))
    rev = ocean(depths=(30.0, 15.0, 5.0))
    np.testing.assert_array_equal(
        run("surface_layer(x)", rev)["out"].values, rev["x"].isel(level=2)
    )


def test_surface_layer_of_a_sum_is_the_sum_of_the_surface_layers():
    ds = ocean()
    ds["y"] = ds["x"] * 2
    out = run("surface_layer(x + y)", ds)
    np.testing.assert_array_equal(out["out"].values, 3 * ds["x"].isel(level=0).values)


def test_surface_layer_needs_depth_levels():
    with pytest.raises(MipwrightError, match="has no levels"):
        run("surface_layer(x)", canonical_data())
    with pytest.raises(MipwrightError, match="level_kind is 'pressure'"):
        run("surface_layer(x)", canonical_data(levels=[1000, 500]))


def test_surface_dfe_finishes_with_the_surface_coordinate():
    ds = ocean()
    ds["x"].attrs = {"units": "mol m-3"}
    spec = compile_variable(
        "ocnBgchem.dfe.tavg-ols-hxy-sea.mon.glb", horizontal="regular_xy", kinds=CLAIMS
    )
    done = finish(run("surface_layer(x)", ds, name="x"), spec, KINDS).dataset
    assert done["dfe"].dims == ("time", "lat", "lon")
    assert done["dfe"].encoding["coordinates"] == "seasurface"
    assert done["seasurface"].values.item() == b"ocean_surface_layer"


# layer_mean


def on_edges(positive="down", edges=(0.0, 10.0, 20.0, 40.0)):
    """Canonical data at the edges of three layers: 0, 1, 4 and 9 from the first edge on, in
    every cell and step."""
    ds = canonical_data(levels=list(edges))
    ds["level"].attrs = {
        "units": "m",
        "positive": positive,
        "level_kind": "depth",
        "level_at": "edges",
    }
    squares = xr.DataArray(np.arange(4.0) ** 2, dims="level")
    ds["x"] = (ds["x"] * 0 + squares).transpose(*ds["x"].dims).assign_attrs(units="m s-1")
    return ds


def column(ds, name="out"):
    return ds[name].isel(time=0, lat=0, lon=0).values.tolist()


def test_layer_mean_is_the_mean_of_the_two_edges():
    out = run("layer_mean(x)", on_edges())
    assert column(out) == [0.5, 2.5, 6.5]
    assert out["level"].values.tolist() == [5.0, 15.0, 30.0]
    assert out["level"].attrs == {"units": "m", "positive": "down", "level_kind": "depth"}
    assert out["level_bounds"].values.tolist() == [[0.0, 10.0], [10.0, 20.0], [20.0, 40.0]]
    assert out["out"].attrs == {"units": "m s-1"}


def test_a_layer_without_one_of_its_edges_is_missing():
    ds = on_edges()
    ds["x"] = ds["x"].where(ds["level"] < 40)
    got = column(run("layer_mean(x)", ds))
    assert got[:2] == [0.5, 2.5] and np.isnan(got[2])


def test_layer_mean_whichever_way_the_edges_are_stored():
    out = run("layer_mean(x)", on_edges(positive="up", edges=(-40.0, -20.0, -10.0, 0.0)), name="wo")
    assert column(out, "wo") == [0.5, 2.5, 6.5]
    spec = compile_variable(
        "ocean.wo.tavg-ol-hxy-sea.mon.glb",
        horizontal="regular_xy",
        kinds=CLAIMS,
        levels={"olevel": "depth_coord"},
    )
    done = finish(out, spec, KINDS).dataset
    assert done["lev"].values.tolist() == [5.0, 15.0, 30.0]
    assert done["lev_bnds"].values.tolist() == [[0.0, 10.0], [10.0, 20.0], [20.0, 40.0]]
    assert done["wo"].isel(time=0, lat=0, lon=0).values.tolist() == [6.5, 2.5, 0.5]


def test_layer_mean_reads_float32_edges_as_their_decimals():
    ds = on_edges(edges=(0.0, 0.1, 0.3, 0.7))
    ds = ds.assign_coords(level=ds["level"].astype("float32", keep_attrs=True))
    out = run("layer_mean(x)", ds)
    assert out["level_bounds"].values.tolist() == [[0.0, 0.1], [0.1, 0.3], [0.3, 0.7]]
    np.testing.assert_allclose(out["level"], [0.05, 0.2, 0.5], rtol=1e-15)


def test_layer_mean_keeps_the_data_lazy():
    ds = on_edges().chunk(time=1)
    assert run("layer_mean(x)", ds)["out"].chunks is not None


def test_layer_mean_goes_on_in_the_layers():
    assert column(run("2 * layer_mean(x) + layer_mean(x)", on_edges())) == [1.5, 7.5, 19.5]


def test_layer_mean_needs_the_edges_of_layers():
    with pytest.raises(MipwrightError, match="has no levels"):
        run("layer_mean(x)", canonical_data())
    with pytest.raises(MipwrightError, match="in the layers already"):
        run("layer_mean(x)", ocean())
    pressure = on_edges()
    pressure["level"].attrs["level_kind"] = "pressure"
    with pytest.raises(MipwrightError, match="level_kind is 'pressure'"):
        run("layer_mean(x)", pressure)
    with pytest.raises(MipwrightError, match="one edge"):
        run("layer_mean(x)", on_edges().isel(level=[0]))


# at_depth


@pytest.mark.parametrize(
    ("depth", "want"), [(20, 4.0), (15, 2.5), (12.5, 1.75), (0, 0.0), (40, 9.0), (39, 8.75)]
)
def test_at_depth_is_linear_between_two_levels_and_exact_on_one(depth, want):
    out = run(f"at_depth(x, depth={depth})", on_edges())
    assert out["out"].dims == ("time", "lat", "lon")
    assert out["out"].isel(time=0, lat=0, lon=0).item() == want
    assert "level" not in out.variables and "level_bounds" not in out.variables
    assert out["out"].attrs == {"units": "m s-1"}


def test_at_depth_in_the_layers_goes_by_their_mid_points():
    ds = ocean()
    want = ds["x"].isel(level=0).values * 0.75 + ds["x"].isel(level=1).values * 0.25
    np.testing.assert_allclose(run("at_depth(x, depth=7.5)", ds)["out"].values, want, rtol=1e-12)


def test_at_depth_whichever_way_the_levels_are_stored():
    up = on_edges(positive="up", edges=(-40.0, -20.0, -10.0, 0.0))  # 0 at 40 m, 1 at 20 m
    assert run("at_depth(x, depth=30)", up)["out"].isel(time=0, lat=0, lon=0).item() == 0.5
    down = on_edges(edges=(40.0, 20.0, 10.0, 0.0))
    assert run("at_depth(x, depth=30)", down)["out"].isel(time=0, lat=0, lon=0).item() == 0.5


def test_at_depth_reads_float32_levels_as_their_decimals_and_other_units():
    ds = on_edges(edges=(0.0, 0.1, 0.3, 0.7))
    ds = ds.assign_coords(level=ds["level"].astype("float32", keep_attrs=True))
    assert run("at_depth(x, depth=0.3)", ds)["out"].isel(time=0, lat=0, lon=0).item() == 4.0
    ds["level"].attrs["units"] = "km"
    assert run("at_depth(x, depth=300)", ds)["out"].isel(time=0, lat=0, lon=0).item() == 4.0


def test_at_depth_is_missing_only_where_a_level_it_needs_is():
    ds = on_edges()
    ds["x"] = ds["x"].where(ds["level"] < 40)
    assert run("at_depth(x, depth=30)", ds)["out"].isnull().all()
    assert not run("at_depth(x, depth=20)", ds)["out"].isnull().any()


def test_at_depth_keeps_the_data_lazy():
    assert run("at_depth(x, depth=15)", on_edges().chunk(time=1))["out"].chunks is not None


@pytest.mark.parametrize("depth", ["41", "1000"])
def test_at_depth_makes_nothing_up_outside_the_levels(depth):
    with pytest.raises(MipwrightError, match="levels go from 0 to 40 m, and nothing is made up"):
        run(f"at_depth(x, depth={depth})", on_edges())
    with pytest.raises(MipwrightError, match="levels go from 5 to 30 m"):
        run("at_depth(x, depth=2)", ocean())


def test_at_depth_needs_depth_levels_and_a_number():
    with pytest.raises(MipwrightError, match="has no levels"):
        run("at_depth(x, depth=10)", canonical_data())
    with pytest.raises(MipwrightError, match="level_kind is 'pressure'"):
        run("at_depth(x, depth=700)", canonical_data(levels=[1000, 500]))
    with pytest.raises(MipwrightError, match="depth is a number of metres, not '100 m'"):
        run('at_depth(x, depth="100 m")', on_edges())
    with pytest.raises(MipwrightError, match="takes 1 input, got 2"):
        run("at_depth(x, 100)", on_edges())
    with pytest.raises(MipwrightError, match="needs depth="):
        run("at_depth(x)", on_edges())


# at_pressure


def on_pressures(units="hPa", levels=(1000.0, 700.0, 500.0), dtype="float32"):
    """x is the pressure of its level in hPa, in every cell and step."""
    ds = canonical_data(levels=[1000, 700, 500])
    profile = xr.DataArray(np.array([1000.0, 700.0, 500.0], "float32"), dims="level")
    ds["x"] = (ds["x"] * 0 + profile).transpose(*ds["x"].dims).assign_attrs(ds["x"].attrs)
    level = xr.DataArray(np.array(levels, dtype), dims="level", attrs=ds["level"].attrs)
    return ds.assign_coords(level=level.assign_attrs(units=units))


@pytest.mark.parametrize(
    "data",
    [
        on_pressures(),
        on_pressures("Pa", (1e5, 7e4, 5e4), "float64"),
        on_pressures("bar", (1.0, 0.7, 0.5)),  # 0.7 isn't exact in float32
        on_pressures().isel(level=slice(None, None, -1)),
    ],
    ids=["hPa", "Pa", "bar", "other order"],
)
def test_at_pressure_takes_that_level_as_it_is(data):
    out = run("at_pressure(x, pressure=70000)", data)
    assert out["out"].dims == ("time", "lat", "lon")
    assert np.unique(out["out"].values).tolist() == [700.0]
    assert "level" not in out.variables
    assert out["out"].attrs["units"] == data["x"].attrs["units"]


def test_at_pressure_refuses_a_pressure_between_the_levels():
    with pytest.raises(MipwrightError) as err:
        run("at_pressure(x, pressure=60000)", on_pressures())
    assert str(err.value) == (
        "[recipe] at_pressure(x, pressure=60000): the input has no level at that pressure, and "
        "nothing is interpolated; its levels in Pa: 100000, 70000, 50000"
    )
    with pytest.raises(MipwrightError, match="has 2 levels at that pressure"):
        run("at_pressure(x, pressure=70000)", on_pressures(levels=(700.0, 700.0, 500.0)))


def test_at_pressure_needs_pressure_levels_and_a_number():
    with pytest.raises(MipwrightError, match="has no levels"):
        run("at_pressure(x, pressure=70000)", canonical_data())
    with pytest.raises(MipwrightError, match="level_kind is 'depth'"):
        run("at_pressure(x, pressure=70000)", ocean())
    with pytest.raises(MipwrightError, match="pressure is a number of Pa, not '700 hPa'"):
        run('at_pressure(x, pressure="700 hPa")', on_pressures())
    with pytest.raises(MipwrightError, match="needs pressure="):
        run("at_pressure(x)", on_pressures())


def test_at_pressure_keeps_the_data_lazy():
    out = run("at_pressure(x, pressure=50000)", on_pressures().chunk(time=1))
    assert out["out"].chunks is not None


# deepest_layer, depth_mean, depth_integral


def water(x=(1.0, 4.0, 9.0), h=(10.0, 10.0, 20.0)):
    """Three layers down to 40 m, with the same values in every cell and step."""
    ds = ocean()
    for name, values, units in (("x", x, "degC"), ("h", h, "m")):
        profile = xr.DataArray(np.array(values, "float32"), dims="level")
        ds[name] = (ds["x"] * 0 + profile).transpose(*ds["x"].dims).assign_attrs(units=units)
    return ds


def one(text, ds):
    """The value that ``text`` gives in every cell and step."""
    values = np.unique(run(text, ds)["out"].values)
    assert values.size == 1
    return values.item()


def upside_down(ds):
    """The same water with its levels as heights below 0."""
    up = ds.assign_coords(level=-ds["level"])
    up["level"].attrs = ds["level"].attrs | {"positive": "up"}
    up["level_bounds"] = -ds["level_bounds"].drop_vars("level")
    return up


def test_the_deepest_layer_is_the_one_above_the_sea_floor_of_each_cell():
    ds = water()
    ds["x"][{"lat": 0, "lon": 0, "level": 2}] = np.nan
    ds["x"][{"lat": 0, "lon": 1, "level": slice(1, None)}] = np.nan
    ds["x"][{"lat": 1, "lon": 0}] = np.nan  # land
    ds["x"][{"lat": 1, "lon": 1, "level": 0}] = np.nan  # under an ice shelf
    for data in (ds, ds.isel(level=slice(None, None, -1)), upside_down(ds)):
        out = run("deepest_layer(x)", data)["out"]
        assert out.dims == ("time", "lat", "lon") and out.attrs == {"units": "degC"}
        got = [out[0, 0, 0], out[0, 0, 1], out[0, 1, 0], out[0, 1, 1]]
        np.testing.assert_array_equal(got, [4, 1, np.nan, 9])
        assert out.dtype == "float32"
    assert run("deepest_layer(x)", ds.chunk(time=1))["out"].chunks is not None


def test_a_mean_over_the_depth_counts_each_layer_by_its_thickness():
    assert one("depth_mean(x, h)", water()) == (1 * 10 + 4 * 10 + 9 * 20) / 40
    assert one("depth_mean(x, h, depth=40)", water()) == (1 * 10 + 4 * 10 + 9 * 20) / 40
    assert one("depth_mean(x, h, depth=20)", water()) == (1 * 10 + 4 * 10) / 20


def test_a_layer_that_the_depth_cuts_counts_by_its_part_above():
    assert one("depth_mean(x, h, depth=25)", water()) == (1 * 10 + 4 * 10 + 9 * 5) / 25
    assert one("depth_mean(x, h, depth=5)", water()) == 1
    # a layer from 20 to 40 m that is 10 m thick now: a quarter of it is above 25 m
    thin = water(h=(10, 10, 10))
    assert one("depth_mean(x, h, depth=25)", thin) == (1 * 10 + 4 * 10 + 9 * 2.5) / 22.5


def test_the_sum_over_the_depth_has_the_units_of_the_product():
    out = run("depth_integral(x, h)", water())
    assert out["out"].attrs == {"units": "degC m"} and out["out"].dims == ("time", "lat", "lon")
    assert one("depth_integral(x, h)", water()) == 1 * 10 + 4 * 10 + 9 * 20


@pytest.mark.parametrize("dry", [(10, 10, 0), (10, 10, np.nan)])
def test_a_column_that_ends_earlier_has_the_water_it_has(dry):
    ds = water((1, 4, np.nan), dry)
    assert one("depth_mean(x, h)", ds) == one("depth_mean(x, h, depth=30)", ds) == 2.5
    assert one("depth_integral(x, h)", ds) == 50


@pytest.mark.parametrize("name", ["x", "h"])
@pytest.mark.parametrize("text", ["depth_mean(x, h)", "depth_integral(x, h)"])
def test_a_layer_with_only_one_of_the_two_makes_the_column_missing(name, text):
    ds = water()
    ds[name] = ds[name].where(ds["level"] != 30)
    assert np.isnan(one(text, ds))
    assert one("depth_mean(x, h, depth=20)", ds) == 2.5  # not needed there


def test_a_column_without_water_or_with_a_thickness_below_0_is_missing():
    nothing = water((np.nan,) * 3, (np.nan,) * 3)
    for text in ("depth_mean(x, h)", "depth_integral(x, h)", "deepest_layer(x)"):
        assert np.isnan(one(text, nothing))
    assert np.isnan(one("depth_integral(x, h)", water(h=(10, -1, 20))))


def test_over_the_depth_whichever_way_the_levels_are_stored():
    for ds in (water().isel(level=slice(None, None, -1)), upside_down(water())):
        assert one("depth_mean(x, h, depth=25)", ds) == (1 * 10 + 4 * 10 + 9 * 5) / 25
        assert one("depth_integral(x, h)", ds) == 230


def test_over_the_depth_reads_float32_bounds_in_other_units_and_stays_lazy():
    ds = water()
    ds["level_bounds"] = (ds["level_bounds"] / 1000).astype("float32")
    ds["level"].attrs["units"] = "km"
    assert one("depth_mean(x, h, depth=20)", ds) == 2.5
    ds["h"] = ds["h"].isel(time=0, lat=0, lon=0, drop=True)  # one thickness for all
    for text in ("depth_mean(x, h, depth=20)", "depth_integral(x, h)"):
        assert run(text, ds.chunk(time=1))["out"].chunks is not None


def in_layers(text, ds):
    """The value of each layer that ``text`` gives in every cell and step."""
    out = run(text, ds)["out"]
    assert out.dims == ds["x"].dims
    assert bool(((out == out[0, :, 0, 0]) | out.isnull()).all())
    return out[0, :, 0, 0].values.tolist()


def test_the_sums_in_layers_cut_the_models_layers():
    got = in_layers('layer_integrals(x, h, edges="5 25")', water())
    assert got == [1 * 5, 1 * 5 + 4 * 10 + 9 * 5, 9 * 15]
    assert sum(got) == one("depth_integral(x, h)", water())
    out = run('layer_integrals(x, h, edges="5 25")', water())
    assert out["out"].attrs == {"units": "degC m"}
    assert out["level"].values.tolist() == [0, 5, 25]
    assert out["level"].attrs == {"units": "m", "positive": "down", "level_kind": "water_column"}
    assert "level_bounds" not in out


def test_the_sums_in_layers_count_from_the_top_of_the_water():
    """A higher surface makes the first layer thicker; under an ice shelf the water begins below."""
    high = water(h=(12, 10, 20))
    assert in_layers('layer_integrals(x, h, edges="20")', high) == [12 + 4 * 8, 4 * 2 + 9 * 20]
    shelf = water((np.nan, 4, 9), (np.nan, 10, 20))
    assert in_layers('layer_integrals(x, h, edges="20")', shelf) == [4 * 10 + 9 * 10, 9 * 10]


def test_the_sums_in_layers_whichever_way_the_levels_are_stored_and_lazily():
    for ds in (water().isel(level=slice(None, None, -1)), upside_down(water())):
        assert in_layers('layer_integrals(x, h, edges="5 25")', ds) == [5, 90, 135]
    lazy = run('layer_integrals(x, h, edges="5 25")', water().chunk(time=1))["out"]
    assert lazy.chunks is not None


def test_the_sums_in_layers_are_missing_where_there_is_no_water():
    shallow = water((1, 4, np.nan), (10, 10.000001, np.nan))  # rounding makes no layer
    np.testing.assert_allclose(
        in_layers('layer_integrals(x, h, edges="10 20")', shallow), [10, 40, np.nan], rtol=1e-6
    )
    hole = water()
    hole["x"] = hole["x"].where(hole["level"] != 15)  # a thickness and no value
    np.testing.assert_array_equal(
        in_layers('layer_integrals(x, h, edges="10 20")', hole), [10, np.nan, 180]
    )
    unknown = water(h=(10, np.nan, 20))  # nobody knows where the water below it is
    np.testing.assert_array_equal(
        in_layers('layer_integrals(x, h, edges="10 20")', unknown), [np.nan] * 3
    )


def test_the_sums_in_layers_of_a_thickness_in_other_units():
    ds = water(h=(1000, 1000, 2000))
    ds["h"].attrs["units"] = "cm"
    assert in_layers('layer_integrals(x, h, edges="5 25")', ds) == [500, 9000, 13500]
    out = run('layer_integrals(x, h, edges="5 25")', ds)["out"]
    assert out.attrs == {"units": "degC cm"}


def test_the_sums_in_layers_from_values_at_the_edges():
    ds = water().drop_vars("level_bounds")
    ds["level"].attrs["level_at"] = "edges"  # three edges, at 5, 15 and 30 m: two layers
    for edges, sums in {"5": [12.5, 12.5 + 97.5], "5 10 12": [12.5, 12.5, 13.0, 84.5]}.items():
        text = f'layer_integrals(layer_mean(x), layer_mean(h), edges="{edges}")'
        assert in_layers(text, ds) == sums
        assert "level_bounds" not in run(text, ds)


def test_the_sums_in_layers_dont_go_with_the_models_own_layers():
    for text in (
        'x * layer_integrals(x, h, edges="20")',
        'layer_integrals(x, h, edges="20") - x * h',
    ):
        with pytest.raises(MipwrightError, match="different levels: depth and water_column"):
            run(text, water())


@pytest.mark.parametrize("edges", ['"20 10"', '"10 10"', '"0 10"', '""', '"10 m"', "10", '"nan"'])
def test_the_sums_in_layers_refuse_edges_that_are_none(edges):
    with pytest.raises(MipwrightError, match="edges are the depths in metres"):
        run(f"layer_integrals(x, h, edges={edges})", water())


def test_over_the_depth_refuses_what_it_cannot_do():
    for text, message in {
        "depth_mean(x, h, depth=50)": "go from 0 to 40 m, not to 50",
        "depth_mean(x, h, depth=0)": "go from 0 to 40 m, not to 0",
        'depth_mean(x, h, depth="20 m")': "depth is a number of metres",
        "depth_mean(x, x)": "in 'degC', not a length",
        "depth_integral(x, x)": "in 'degC', not a length",
        "depth_mean(x)": "takes 2 inputs, got 1",
        "depth_integral(x, h, depth=20)": "no 'depth'",
    }.items():
        with pytest.raises(MipwrightError, match=message):
            run(text, water())
    edges = on_edges()
    edges["h"] = edges["x"].assign_attrs(units="m")
    flat = water()
    flat["h"] = flat["h"].isel(level=0, drop=True)
    pressure = canonical_data(levels=[1000, 500])
    pressure["h"] = pressure["x"].assign_attrs(units="m")
    for text in ("deepest_layer(x)", "depth_integral(x, h)"):
        with pytest.raises(MipwrightError, match="at the edges of the layers, not in them"):
            run(text, edges)
        with pytest.raises(MipwrightError, match="level_kind is 'pressure'"):
            run(text, pressure)
    with pytest.raises(MipwrightError, match="has no levels"):
        run("deepest_layer(x)", canonical_data())
    with pytest.raises(MipwrightError, match="the thickness has no levels"):
        run("depth_integral(x, h)", flat)
    with pytest.raises(MipwrightError, match="begin at 10 m, not at the surface"):
        run("depth_mean(x, h, depth=20)", water().isel(level=[1, 2]))


# weighted_depth_mean

DEPTH_MEAN = "weighted_depth_mean(x, w, h, depth={})"


def upper_ocean(x=(1.0, 4.0, 9.0), w=(3.0, 1.0, 5.0), h=(10.0, 10.0, 20.0)):
    """Three layers down to 40 m, with the same values in every cell and step."""
    ds = ocean()
    for name, values, units in (("x", x, "1"), ("w", w, "mmol m-3"), ("h", h, "m")):
        profile = xr.DataArray(np.array(values, "float32"), dims="level")
        ds[name] = (ds["x"] * 0 + profile).transpose(*ds["x"].dims).assign_attrs(units=units)
    return ds


def depth_mean(ds, depth=20):
    out = run(DEPTH_MEAN.format(depth), ds)
    values = np.unique(out["out"].values)  # the same in every cell and step
    assert values.size == 1
    return values.item()


def test_a_weighted_mean_down_to_an_edge():
    assert depth_mean(upper_ocean()) == (1 * 3 + 4 * 1) / 4
    assert depth_mean(upper_ocean(), 10) == 1.0
    assert depth_mean(upper_ocean(), 40) == (1 * 30 + 4 * 10 + 9 * 100) / 140
    out = run(DEPTH_MEAN.format(20), upper_ocean())
    assert out["out"].dims == ("time", "lat", "lon")
    assert out["out"].attrs == {"units": "1"}
    assert "level" not in out.variables and "level_bounds" not in out.variables


def test_a_thicker_layer_counts_more():
    assert depth_mean(upper_ocean(w=(1, 1, 1), h=(10, 30, 20))) == (1 * 10 + 4 * 30) / 40


def test_a_weight_below_0_counts_as_0():
    assert depth_mean(upper_ocean(w=(3, -2, 5))) == 1.0
    assert depth_mean(upper_ocean(w=(-3, 2, 5))) == 4.0


@pytest.mark.parametrize("w", [(0, 0, 5), (-1, 0, 5), (-1, -2, 5)])
def test_a_column_without_any_weight_is_missing(w):
    assert np.isnan(depth_mean(upper_ocean(w=w)))


def test_a_column_that_ends_above_the_depth_has_the_mean_of_its_water():
    nan = np.nan
    assert depth_mean(upper_ocean((1, 4, nan), (3, 1, nan), (10, 10, nan)), 40) == 7 / 4
    assert depth_mean(upper_ocean((1, 4, 9), (3, 1, 5), (10, 10, 0)), 40) == 7 / 4
    assert np.isnan(depth_mean(upper_ocean((nan,) * 3, (nan,) * 3, (nan,) * 3)))


@pytest.mark.parametrize("name", ["x", "w", "h"])
def test_one_input_missing_in_the_water_makes_the_column_missing(name):
    ds = upper_ocean()
    ds[name] = ds[name].where(ds["level"] != 15)
    assert np.isnan(depth_mean(ds))
    assert depth_mean(ds, 10) == 1.0  # not needed there


def test_a_weighted_depth_mean_whichever_way_the_levels_are_stored():
    ds = upper_ocean()
    assert depth_mean(ds.isel(level=slice(None, None, -1))) == 7 / 4
    up = ds.assign_coords(level=-ds["level"])
    up["level"].attrs = ds["level"].attrs | {"positive": "up"}
    up["level_bounds"] = -ds["level_bounds"].drop_vars("level")
    assert depth_mean(up) == 7 / 4


def test_a_weighted_depth_mean_reads_float32_bounds_and_other_units():
    ds = upper_ocean()
    ds["level_bounds"] = (ds["level_bounds"] / 1000).astype("float32")
    ds["level"].attrs["units"] = "km"
    assert depth_mean(ds) == 7 / 4


def test_a_weighted_depth_mean_takes_one_thickness_for_all_and_stays_lazy():
    ds = upper_ocean()
    ds["h"] = ds["h"].isel(time=0, lat=0, lon=0, drop=True)
    assert depth_mean(ds) == 7 / 4
    assert run(DEPTH_MEAN.format(20), ds.chunk(time=1))["out"].chunks is not None


def test_no_layer_is_cut_in_two():
    with pytest.raises(MipwrightError, match="nearest edges are at 20 and 40 m"):
        depth_mean(upper_ocean(), 30)
    with pytest.raises(MipwrightError, match="100 m is not an edge"):
        depth_mean(upper_ocean(), 100)
    with pytest.raises(MipwrightError, match="begin at 10 m, not at the surface"):
        depth_mean(upper_ocean().isel(level=[1, 2]), 20)


def test_a_weighted_depth_mean_needs_layers_with_bounds():
    with pytest.raises(MipwrightError, match="has no level_bounds"):
        depth_mean(upper_ocean().drop_vars("level_bounds"))
    edges = on_edges()
    edges["h"] = edges["x"].assign_attrs(units="m")
    with pytest.raises(MipwrightError, match="at the edges of the layers, not in them"):
        run("weighted_depth_mean(x, x, h, depth=20)", edges)
    pressure = upper_ocean()
    pressure["level"].attrs |= {"units": "hPa", "level_kind": "pressure"}
    with pytest.raises(MipwrightError, match="level_kind is 'pressure'"):
        depth_mean(pressure)
    flat = upper_ocean()
    flat["w"] = flat["w"].isel(level=0, drop=True)
    with pytest.raises(MipwrightError, match="the weight has no levels"):
        depth_mean(flat)


def test_a_weighted_depth_mean_refuses_a_forgotten_or_wrong_input():
    ds = upper_ocean()
    with pytest.raises(MipwrightError, match="takes 3 inputs, got 2"):
        run("weighted_depth_mean(x, w, depth=20)", ds)
    with pytest.raises(MipwrightError, match="needs depth="):
        run("weighted_depth_mean(x, w, h)", ds)
    with pytest.raises(MipwrightError, match="in 'mmol m-3', not a length"):
        run("weighted_depth_mean(x, h, w, depth=20)", ds)
    with pytest.raises(MipwrightError, match="depth is a number of metres"):
        run('weighted_depth_mean(x, w, h, depth="20 m")', ds)
    one = upper_ocean()
    one["x"] = one["x"].isel(time=0, drop=True)
    with pytest.raises(MipwrightError, match="the weight has a dimension the field doesn't: time"):
        run(DEPTH_MEAN.format(20), one)


def test_edges_and_layers_are_not_combined():
    """xarray would keep the depths both have: none, and the result would be empty."""
    with pytest.raises(MipwrightError, match="one side is at the edges of the layers"):
        run("x * layer_mean(x)", on_edges())


def test_surface_layer_is_not_the_uppermost_edge():
    with pytest.raises(MipwrightError, match="at the edges of the layers, not in them"):
        run("surface_layer(x)", on_edges())


# above_surface


def mountains(units="Pa", factor=1.0):
    """Canonical data at 925 and 500 hPa, with a surface pressure of 850 hPa (a mountain) at the
    first latitude, exactly 925 hPa at the second, and 1000 hPa at the third."""
    ds = canonical_data(levels=[925, 500])
    rows = np.array([85000.0, 92500.0, 100000.0], "float32") * factor
    pressure = np.broadcast_to(rows[None, :, None], (3, 3, 3))
    ds["sp"] = (("time", "lat", "lon"), pressure.copy(), {"units": units})
    return ds


@pytest.mark.parametrize(("units", "factor"), [("Pa", 1.0), ("hPa", 0.01)])
def test_above_surface_drops_only_what_is_below_the_ground(units, factor):
    ds = mountains(units, factor)
    out = run("above_surface(x, sp)", ds)["out"]
    assert out.dims == ds["x"].dims and out.dtype == ds["x"].dtype
    assert out.attrs == {"units": "K"}
    want = ds["x"].values.copy()
    want[:, 0, 0] = np.nan  # 925 hPa over the mountain; a level at the surface itself stays
    np.testing.assert_array_equal(out.values, want)


def test_above_surface_follows_the_surface_pressure_in_time():
    ds = mountains()
    ds["sp"][1] = 100000.0
    out = run("above_surface(x, sp)", ds)["out"]
    assert out.isel(level=0, lat=0).isnull().all("lon").values.tolist() == [True, False, True]


def test_above_surface_is_missing_where_the_surface_pressure_is():
    ds = mountains()
    ds["sp"][0, 2, 0] = np.nan
    out = run("above_surface(x, sp)", ds)["out"]
    assert out[0, :, 2, 0].isnull().all() and out[0, :, 2, 1].notnull().all()


def test_above_surface_stays_lazy():
    ds = mountains().chunk(time=1)
    assert run("above_surface(x, sp)", ds)["out"].chunks is not None


def test_an_operation_gets_the_units_of_an_expression():
    """hPa times a number with units is Pa: the array has to say so, not its left side's hPa."""
    ds = mountains("hPa", 0.01)
    text = 'above_surface(x, scale(sp, factor=100, units="Pa hPa-1"))'
    np.testing.assert_array_equal(
        run(text, ds)["out"].values, run("above_surface(x, sp)", ds)["out"].values
    )


def test_above_surface_refuses_what_it_cant_compare():
    ds = mountains()
    with pytest.raises(MipwrightError, match="1 problem") as err:
        run("above_surface(sp, x)", ds)
    assert "the surface pressure is in 'K', not a pressure" in str(err.value.problems)
    with pytest.raises(MipwrightError, match="has no levels"):
        run("above_surface(sp, sp)", ds)
    with pytest.raises(MipwrightError, match="needs dimensions time, lat, lon, has lat, lon"):
        run("above_surface(x, sp)", ds.assign(sp=ds["sp"].isel(time=0, drop=True)))
    ocean_levels = ocean().assign(sp=ds["sp"])
    with pytest.raises(MipwrightError, match="level_kind is 'depth'"):
        run("above_surface(x, sp)", ocean_levels)


# global_mean


ZERO_MEAN = "x - global_mean(x, cell_area)"


def sea_level(cells=8):
    """Canonical sea surface height in m on a native grid, with cells of different sizes. Land is
    missing in every step, one more cell only in the second."""
    ds = native_data(cells=cells)
    ds["x"].attrs = {"units": "m"}
    ds["x"][:, 1] = np.nan
    ds["x"][1, 3] = np.nan
    ds["cell_area"] = ("cell", 1e9 * (1.0 + np.arange(cells)), {"units": "m2"})
    return ds


def test_global_mean_counts_each_cell_by_its_area_where_there_are_values():
    ds = sea_level()
    out = run("global_mean(x, cell_area)", ds)["out"]
    assert out.dims == ("time",) and out.attrs == {"units": "m"}
    values, area = ds["x"].values, ds["cell_area"].values
    want = [np.average(v[~np.isnan(v)], weights=area[~np.isnan(v)]) for v in values]
    np.testing.assert_allclose(out.values, want, rtol=1e-12)


def test_the_global_mean_taken_out_leaves_zero_in_every_step():
    ds = sea_level()
    out = run(ZERO_MEAN, ds)["out"]
    assert out.dims == ("time", "cell")
    np.testing.assert_array_equal(out.isnull(), ds["x"].isnull())
    left = (out * ds["cell_area"]).sum("cell") / ds["cell_area"].sum()
    np.testing.assert_allclose(left.values, 0.0, atol=1e-12)
    # only a constant went: differences between cells are as they were
    np.testing.assert_allclose((out - out[:, 0]).values, (ds["x"] - ds["x"][:, 0]).values)


def test_global_mean_on_a_regular_grid_and_on_each_level():
    ds = ocean()
    ds["cell_area"] = (
        ("lat", "lon"),
        np.array([[1.0] * 3, [2.0] * 3, [1.0] * 3]),
        {"units": "km2"},
    )
    out = run("global_mean(x, cell_area)", ds)["out"]
    assert out.dims == ("time", "level")
    want = np.average(ds["x"].values, axis=(2, 3), weights=ds["cell_area"].values)
    np.testing.assert_allclose(out.values, want)


def test_the_global_mean_is_taken_out_of_each_step_before_the_average():
    ds = native_data(cells=8, days=31)
    ds["x"].attrs = {"units": "m"}
    ds["cell_area"] = ("cell", 1e9 * (1.0 + np.arange(8)), {"units": "m2"})
    out = run(f"time_mean({ZERO_MEAN})", ds, frequency="mon")["out"]
    assert out.dims == ("time", "cell") and out.sizes["time"] == 1
    want = run(ZERO_MEAN, ds)["out"].mean("time")
    np.testing.assert_allclose(out.values[0], want.values, atol=1e-12)


def test_global_mean_is_missing_when_a_cell_has_a_value_but_no_area():
    ds = sea_level()
    ds["cell_area"][1] = np.nan  # land: no value there, so its area doesn't matter
    assert run("global_mean(x, cell_area)", ds)["out"].notnull().all()
    ds["cell_area"][2] = np.nan
    assert run("global_mean(x, cell_area)", ds)["out"].isnull().all()


def test_global_mean_of_a_step_without_values_is_missing():
    ds = sea_level()
    ds["x"][2] = np.nan
    assert run("global_mean(x, cell_area)", ds)["out"].isnull().values.tolist() == [
        False,
        False,
        True,
    ]


def test_global_mean_stays_lazy():
    ds = sea_level().chunk(time=1)
    lazy = run(ZERO_MEAN, ds)["out"]
    assert lazy.chunks is not None
    np.testing.assert_array_equal(lazy.values, run(ZERO_MEAN, sea_level())["out"].values)


def test_global_mean_refuses_what_it_cant_weight():
    ds = sea_level()
    with pytest.raises(MipwrightError, match="1 problem") as err:
        run("global_mean(cell_area, x)", ds)
    assert "the area is in 'm', not an area" in str(err.value.problems)
    ds["one"] = ("time", np.ones(3), {"units": "m2"})
    with pytest.raises(MipwrightError, match="the area needs dimensions cell, has time"):
        run("global_mean(x, one)", ds)
    with pytest.raises(MipwrightError, match="the input has no horizontal dimension"):
        run("global_mean(one, cell_area)", ds)


# region_sum, at_least


def sum_over(inside, text, ds, frequency=None):
    cells = xr.DataArray(np.asarray(inside), dims="cell")
    recipe = parse(text, {str(v) for v in ds.data_vars}, OPS)
    return evaluate(recipe, ds, OPS, "out", frequency, inside=cells)["out"]


HALF = np.arange(8) < 4


def test_region_sum_adds_up_the_cells_of_the_region_that_have_a_value():
    ds = sea_level()
    out = sum_over(HALF, "region_sum(x, cell_area)", ds)
    assert out.dims == ("time",) and out.attrs == {"units": "m3"}
    values, area = ds["x"].values, ds["cell_area"].values
    np.testing.assert_allclose(out.values, np.nansum((values * area)[:, HALF], axis=1), rtol=1e-12)
    rest = sum_over(~HALF, "region_sum(x, cell_area)", ds)
    whole = sum_over(HALF | ~HALF, "region_sum(x, cell_area)", ds)
    np.testing.assert_allclose((out + rest).values, whole.values, rtol=1e-12)


def test_region_sum_is_missing_without_an_area_or_without_any_value():
    ds = sea_level()
    ds["cell_area"][6] = np.nan  # a cell of the other half: it doesn't matter here
    assert sum_over(HALF, "region_sum(x, cell_area)", ds).notnull().all()
    assert sum_over(~HALF, "region_sum(x, cell_area)", ds).isnull().all()
    ds["x"][2, :4] = np.nan
    out = sum_over(HALF, "region_sum(x, cell_area)", ds)
    assert out.isnull().values.tolist() == [False, False, True]


def test_region_sum_needs_no_area_where_the_value_is_0():
    ds = sea_level()
    ds["cell_area"][2] = np.nan
    ds["x"][:, 2] = 0.0
    out = sum_over(HALF, "region_sum(x, cell_area)", ds)
    want = (ds["x"] * ds["cell_area"])[:, :4].sum("cell")
    np.testing.assert_allclose(out.values, want.values, rtol=1e-12)


def test_region_sum_stays_lazy_and_goes_inside_a_time_mean():
    ds = native_data(cells=8, days=31)
    ds["cell_area"] = ("cell", 1e9 * (1.0 + np.arange(8)), {"units": "m2"})
    lazy = sum_over(HALF, "region_sum(x, cell_area)", ds.chunk(time=7))
    assert lazy.chunks is not None
    mean = sum_over(HALF, "time_mean(region_sum(x, cell_area))", ds, "mon")
    np.testing.assert_allclose(mean.values, [lazy.values.mean()])


def test_region_sum_needs_an_area_and_a_region():
    ds = sea_level()
    with pytest.raises(MipwrightError) as err:
        run("region_sum(cell_area, x)", ds)
    assert "the area is in 'm', not an area" in str(err.value.problems)
    with pytest.raises(MipwrightError, match="no output region here to go by"):
        run("region_sum(x, cell_area)", ds)


@pytest.mark.parametrize("kind", ["float32", "float64"])
def test_at_least_counts_the_limit_itself_and_converts_it(kind):
    """0.15 in the file and 15 % in the recipe are the same limit, whatever the precision."""
    ds = native_data(cells=4)
    ds["x"] = ds["x"].astype(kind)
    ds["x"][:] = np.array([0.1499, 0.15, 1.0, np.nan], kind)
    ds["x"].attrs = {"units": "1"}
    out = run('at_least(x, limit=15, units="%")', ds)["out"]
    assert out.attrs == {"units": "1"}
    np.testing.assert_array_equal(out.values[0], [0.0, 1.0, 1.0, np.nan])


def test_at_least_refuses_other_units_and_needs_its_limit():
    ds = sea_level()
    with pytest.raises(MipwrightError, match="1 problem"):
        run('at_least(x, limit=15, units="%")', ds)
    with pytest.raises(MipwrightError) as err:
        run("at_least(x)", ds)
    assert err.value.problems == ("at_least: needs limit=...",)


def test_zos_for_a_band_loses_the_mean_of_the_whole_ocean():
    """CMIP7 wants zero for the global mean, also of the output for 30S-90S; the cut comes last."""
    ds = canonical_data()  # lat 60, 0, -60
    ds["x"].attrs = {"units": "m"}
    ds["cell_area"] = (("lat", "lon"), np.array([[1.0] * 3, [2.0] * 3, [1.0] * 3]), {"units": "m2"})
    done = {}
    for region in ("glb", "30S-90S"):
        spec = compile_variable(
            f"ocean.zos.tavg-u-hxy-sea.mon.{region}", horizontal="regular_xy", kinds=CLAIMS
        )
        done[region] = finish(run(ZERO_MEAN, ds, name="x"), spec, KINDS).dataset["zos"]
    weights = xr.DataArray([1.0, 2.0, 1.0], dims="lat")
    np.testing.assert_allclose(done["glb"].weighted(weights).mean(("lat", "lon")), 0.0, atol=1e-5)
    np.testing.assert_array_equal(done["30S-90S"].values, done["glb"].values[:, :1])
    assert done["30S-90S"].min() > 0


def test_a_number_is_added_in_the_fields_units():
    """1 is 100 %: 30 % minus 1 gave 29 %."""
    data = canonical_data().rename(x="clt")
    data["clt"] = data["clt"] * 0 + 30.0
    data["clt"].attrs = {"units": "%"}
    result = run("clt - 1", data)
    np.testing.assert_allclose(result["out"].values, -70.0)
    assert result["out"].attrs["units"] == "%"
    np.testing.assert_allclose(run("1 - clt", data)["out"].values, 0.7)


@pytest.mark.parametrize(("text", "verb"), [("a - b", "subtract"), ("a + b", "add")])
def test_temperatures_in_degc_are_not_added_or_subtracted(text, verb):
    """20 degC minus 10 degC was labelled 10 degC, and became 283.15 K in the file."""
    recipe = parse(text, {"a", "b"}, OPS)
    with pytest.raises(MipwrightError) as err:
        derive_units(recipe, {"a": "degC", "b": "K"}, OPS)
    assert f"can't {verb} temperatures in 'degC' and 'K'" in str(err.value)
    assert to_cf(derive_units(recipe, {"a": "K", "b": "K"}, OPS)) == "K"


def test_a_ratio_of_two_sums_is_no_longer_a_sum():
    """It kept ``accumulated``, so a deaccumulate or a time mean of it went wrong."""
    result = run("time_mean(tsr / tisr)", radiation(), frequency="mon")
    np.testing.assert_allclose(result["out"].values, 0.75)
    with pytest.raises(MipwrightError, match="not accumulated"):
        run("deaccumulate(tsr / tisr)", radiation())


def test_a_product_with_a_sum_is_still_a_sum_on_either_side():
    data = radiation()
    data["area"] = data["tsr"].copy().assign_attrs(units="m2") * 0 + 2.0
    data["area"].attrs = {"units": "m2"}
    for text in ("deaccumulate(area * tsr)", "deaccumulate(tsr * area)"):
        np.testing.assert_allclose(run(text, data)["out"].values, 600.0)


@pytest.mark.parametrize("text", ["tsr * tisr", "area / tsr"])
def test_sums_that_cant_be_combined_are_refused(text):
    data = radiation()
    data["area"] = data["tsr"].copy()
    data["area"].attrs = {"units": "m2"}
    with pytest.raises(MipwrightError, match="deaccumulate it first"):
        run(text, data)


def test_units_problems_name_the_right_one_of_many_inputs():
    """The eleventh input's key starts like the second's."""
    names = [f"{i}v" for i in range(12)]
    recipe = parse(" + ".join(f"`{n}`" for n in names), set(names), OPS)
    units = dict.fromkeys(names, "K") | {"11v": "m"}
    with pytest.raises(MipwrightError) as err:
        derive_units(recipe, units, OPS)
    assert err.value.problems[0].split(":")[0].endswith("`10v` + `11v`")


def test_0_divided_by_0_is_missing_and_any_other_number_infinite():
    """Warnings are errors here, so 0/0 would fail with numpy's."""
    ds = canonical_data()
    ds["x"][:] = 6.0
    ds["y"], ds["none"] = ds["x"] * 0 + 3, ds["x"] * 0
    for name in ("y", "none"):
        ds[name].attrs["units"] = "K"
    ds = ds.chunk(time=1)
    assert (run("x / y", ds)["out"].values == 2).all()
    assert np.isnan(run("none / none", ds)["out"].values).all()
    with pytest.warns(RuntimeWarning, match="divide by zero"):
        assert np.isinf(run("x / none", ds)["out"].values).all()
