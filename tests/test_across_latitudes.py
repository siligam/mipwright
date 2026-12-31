"""Transports across latitudes (ADR 0086): the operation on paths written down by hand, and the way
from there to a finished output."""

import numpy as np
import pytest
import xarray as xr
from test_evaluate import CLAIMS, KINDS, OPS

from mipwright import canonical, mip
from mipwright.errors import MipwrightError
from mipwright.finish import finish
from mipwright.mip import compile_variable
from mipwright.recipe import parse
from mipwright.recipe.evaluate import derive_units, evaluate

BASINS = ["atlantic_arctic_ocean", "indian_pacific_ocean", "global_ocean"]
HFBASIN = "ocean.hfbasin.tavg-u-hyb-sea.mon.glb"
RECIPE = "across_latitudes(east, north)"


def paths(**changes):
    """Two latitudes on four cells. At 30 S the path goes through cells 0 and 1 in the first basin
    and cell 2 in the second. At 30 N it goes through cell 3, and the second basin is open there."""
    values = {
        "path_cell": [0, 1, 2, 3],
        "path_row": [0, 0, 0, 1],
        "path_eastward": [0.0, 5.0, 0.0, 0.0],
        "path_northward": [10.0, 10.0, 20.0, 40.0],
        "path_in": [
            [True, False, True],
            [True, False, True],
            [False, True, True],
            [True, True, True],
        ],
        "path_closed": [[True, True, True], [True, False, True]],
    }
    metres = {"units": "m"}
    return xr.Dataset(
        {
            n: (canonical.PATH_PARTS[n], np.array(v), metres if n.endswith("ward") else {})
            for n, v in (values | changes).items()
        },
        coords={
            "path_latitude": [-30.0, 30.0],
            "path_basin": np.array(BASINS, dtype=object),
        },
    )


def flow(chunks=None):
    """Two months of a flow in W m-1: 1 to 4 northward and 2 eastward, twice that in month 2."""
    time = np.array(["1850-01-16T12", "1850-02-15"], dtype="datetime64[ns]")
    edges = np.array(["1850-01-01", "1850-02-01", "1850-03-01"], dtype="datetime64[ns]")
    month = np.array([[1.0], [2.0]])
    ds = xr.Dataset(
        {
            "north": (("time", "cell"), month * [1.0, 2.0, 3.0, 4.0], {"units": "W m-1"}),
            "east": (("time", "cell"), month * [2.0, 2.0, 2.0, 2.0], {"units": "W m-1"}),
            "time_bounds": (("time", "bound"), np.stack([edges[:-1], edges[1:]], axis=1)),
        },
        coords={
            "time": time,
            "lat": ("cell", [-31.0, -30.0, -29.0, 31.0]),
            "lon": ("cell", [0.0, 90.0, 180.0, 270.0]),
        },
    )
    ds["time"].encoding = {"calendar": "standard", "units": "days since 1850-01-01"}
    return ds.chunk(chunks) if chunks else ds


WANT = [[1 * 10 + 2 * 10 + 2 * 5, 4 * 40], [3 * 20, np.nan], [40 + 60, 160]]


def evaluated(data, text=RECIPE):
    return evaluate(parse(text, {"east", "north"}, OPS), data, OPS, "hfbasin")


@pytest.mark.parametrize("chunks", [None, {"time": 1}, {"time": 1, "cell": 3}])
def test_the_flow_times_the_metres_of_each_piece(chunks):
    out = evaluated(flow(chunks).assign(paths()))
    assert canonical.problems(out) == []
    assert set(out.dims) == {"time", "lat", "category", "bound"}
    assert out["category"].values.tolist() == BASINS
    got = out["hfbasin"].transpose("time", "category", "lat")
    assert bool(got.chunks) == bool(chunks)  # lazy data stays lazy
    np.testing.assert_allclose(got.values, [WANT, 2 * np.array(WANT)])
    assert out["hfbasin"].attrs["units"] == "W"


def test_a_missing_flow_is_not_counted_as_0():
    data = flow()
    data["north"][0, 1] = np.nan
    got = evaluated(data.assign(paths()))["hfbasin"].transpose("time", "category", "lat").values
    assert np.isnan(got[0]).tolist() == [[True, False], [False, True], [True, False]]
    np.testing.assert_allclose(got[1], 2 * np.array(WANT))


def test_the_finished_output_has_basins_and_latitudes():
    spec = compile_variable(HFBASIN, horizontal="unstructured_xy", kinds=CLAIMS)
    done = finish(evaluated(flow().assign(paths())), spec, KINDS).dataset
    var = done["hfbasin"]
    assert var.dims == ("time", "basin", "lat")
    assert [n.decode() for n in done["sector"].values] == BASINS
    assert var.encoding["coordinates"] == "sector"
    assert done["lat"].attrs == {
        "standard_name": "latitude",
        "long_name": "Latitude",
        "units": "degrees_north",
        "axis": "Y",
        "bounds": "lat_bnds",
    }
    np.testing.assert_allclose(done["lat_bnds"].values, [[-60, 0], [0, 60]])
    np.testing.assert_allclose(var.values[0], WANT)


def test_checks_catch_a_wrong_latitude():
    spec = compile_variable(HFBASIN, horizontal="unstructured_xy", kinds=CLAIMS)
    done = finish(evaluated(flow().assign(paths())), spec, KINDS).dataset
    axis, kind = spec.axis("latitude"), KINDS["latitude"]

    def failed(ds):
        results = [c(ds, spec, axis) for c in kind.checks()]
        return " ".join(m for r in results if r.status == "fail" for m in r.messages)

    assert failed(done) == ""
    assert "not strictly increasing" in failed(done.isel(lat=[1, 0]))
    assert "no bounds variable" in failed(done.drop_vars("lat_bnds"))
    assert "no variable 'lat'" in failed(done.drop_vars("lat"))
    assert "not within 90" in failed(done.assign_coords(lat=done["lat"] * 4))
    with pytest.raises(MipwrightError, match="needs latitudes"):
        kind.finish(xr.Dataset(), spec, axis)


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda ds: ds, "comes without paths across the latitudes"),
        (lambda ds: ds.assign(paths(path_cell=[0, 1, 2, 4])), r"cells 0 to 4, and there are 4"),
        (lambda ds: ds.assign(paths(path_cell=[-1, 1, 2, 3])), "cells -1 to 3"),
        (lambda ds: ds.assign(paths(path_row=[0, 0, 0, 2])), "latitudes 0 to 2"),
        (
            lambda ds: ds.assign(paths()).assign(north=ds["north"].isel(time=0, drop=True)),
            "the two flows differ in shape",
        ),
        (
            lambda ds: ds.assign(paths()).assign(north=ds["north"].isel(cell=0, drop=True)),
            "northward flow has no cells",
        ),
    ],
)
def test_what_does_not_fit_is_refused(change, message):
    with pytest.raises(MipwrightError, match=message):
        evaluated(change(flow()))


def test_a_flow_with_levels_is_refused():
    level = xr.DataArray(
        [5.0], dims="level", attrs={"units": "m", "positive": "down", "level_kind": "depth"}
    )
    data = flow().assign(paths())
    data["east"] = data["east"].expand_dims(level=[5.0])
    data["level"] = level
    with pytest.raises(MipwrightError, match="depth_integral sums them up first"):
        evaluated(data)


@pytest.mark.parametrize("periods", [("1h", "3h"), ("1h", None), (None, "3h")])
def test_flows_summed_over_different_periods_are_refused(periods):
    """The result kept the eastward flow's period, so the other part was divided by a wrong one."""
    data = flow().assign(paths())
    for name, period in zip(("east", "north"), periods, strict=True):
        data[name].attrs = {"units": "J m-1"} | ({"accumulated": period} if period else {})
    said = " and ".join(p or "nothing" for p in periods)
    with pytest.raises(MipwrightError, match=f"the two flows are accumulated over {said}"):
        evaluated(data, f"deaccumulate({RECIPE})")


def test_flows_summed_over_the_same_period_become_a_rate():
    data = flow().assign(paths())
    for name in ("east", "north"):
        data[name].attrs = {"units": "J m-1", "accumulated": "1h"}
    got = evaluated(data, f"deaccumulate({RECIPE})")["hfbasin"].transpose("time", "category", "lat")
    np.testing.assert_allclose(got[0].values, np.array(WANT) / 3600)


def test_a_grid_that_only_says_where_its_cells_are_makes_no_paths():
    """It was a KeyError: the cells have no latitude of a path."""
    cells = xr.Dataset(
        {
            "cell_row": ("cell", [-1, 0, 0, 1]),
            "cell_in": (("cell", "path_basin"), np.ones((4, 3), dtype=bool)),
        },
        coords={"path_basin": np.array(BASINS, dtype=object)},
    )
    with pytest.raises(MipwrightError, match="cells without the coordinate path_latitude"):
        evaluated(flow().assign(cells))
    cells = cells.assign_coords(path_latitude=[-30.0, 30.0])
    with pytest.raises(MipwrightError, match="gives no paths across the latitudes"):
        evaluated(flow().assign(cells).assign_coords(cells.coords))


def test_flows_in_different_units_are_refused_before_any_value():
    recipe = parse(RECIPE, {"east", "north"}, OPS)
    with pytest.raises(MipwrightError, match="eastward flow is in 'W m-1', the northward in 'kW m"):
        derive_units(recipe, {"east": "W m-1", "north": "kW m-1"}, OPS)


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda ds: ds.drop_vars("path_closed"), "paths without path_closed"),
        (lambda ds: ds.drop_vars("path_basin"), "'path_basin' has no coordinate"),
        (lambda ds: ds.assign(path_in=ds["path_in"].T), "path_in has dimensions"),
        (
            lambda ds: ds.assign(path_eastward=ds["path_eastward"].assign_attrs(units="km")),
            "path_eastward needs units m, has 'km'",
        ),
    ],
)
def test_paths_that_are_not_canonical(change, message):
    assert message in " ".join(canonical.problems(flow().assign(change(paths()))))


def test_only_a_transport_gets_a_label_of_its_own():
    label = mip.active().output_label
    assert label(HFBASIN, "g238") == "g262"
    assert label("ocean.tauuo.tavg-u-hxy-sea.mon.glb", "g238") == "g238"
    assert label("ocean.thetaoga.tavg-u-hm-sea.mon.glb", "g238") == "g010"


def test_the_kind_is_asked_only_for_a_latitude_alone():
    plane = compile_variable(
        "ocean.tauuo.tavg-u-hxy-sea.mon.glb", horizontal="regular_xy", kinds=CLAIMS
    )
    assert "latitude" not in {a.kind for a in plane.axes}
    assert plane.axis("regular_xy").parts[0].out_name == "lat"
