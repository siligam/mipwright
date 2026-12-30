"""The overturning (ADR 0087): the operation on paths and layers written down by hand, and the way
from there to a finished output."""

import numpy as np
import pytest
from test_across_latitudes import BASINS, flow, paths
from test_evaluate import CLAIMS, KINDS, OPS

from mipwright import canonical
from mipwright.errors import MipwrightError
from mipwright.finish import finish
from mipwright.mip import compile_variable
from mipwright.recipe import parse
from mipwright.recipe.evaluate import derive_units, evaluate

MSFTM = "ocean.msftm.tavg-ol-hyb-sea.mon.glb"
RECIPE = "overturning(east, north, thick)"
EDGES = np.array([0.0, 10.0, 30.0, 60.0])
NAN = np.nan
THICK = np.array([[10.0, 10, 10, 10], [20, 20, 20, 20], [30, NAN, 30, NAN]])
"""Three layers in four cells. Cells 1 and 3 end above the deepest layer."""
NORTH = np.array([[3.0, 1, 1, 1], [0, 1, 0, 1], [-1, NAN, 0, NAN]])


def layered(chunks=None):
    """Two months of a flow in m s-1, twice as strong in the second. Nothing flows eastward."""
    base = flow()
    month = np.array([1.0, 2.0])[:, None, None]
    dims = ("time", "level", "cell")
    level = {"units": "m", "positive": "down", "level_kind": "depth"}
    ds = base.drop_vars(["north", "east"]).assign(
        north=(dims, month * NORTH, {"units": "m s-1"}),
        east=(dims, month * NORTH * 0, {"units": "m s-1"}),
        thick=(dims[1:], THICK, {"units": "m"}),
        level_bounds=(("level", "bound"), np.stack([EDGES[:-1], EDGES[1:]], axis=1)),
    )
    ds = ds.assign_coords(level=("level", (EDGES[:-1] + EDGES[1:]) / 2, level))
    ds["time"].encoding = base["time"].encoding
    return ds.chunk(chunks) if chunks else ds


# By hand, with the metres of ``paths``: at 30 S cells 0 and 1 (10 m each) in the first basin and
# cell 2 (20 m) in the second. The layers carry 400, 200 and -300 in the first, 200, 0 and 0 in the
# second. At 30 N there is cell 3 (40 m) alone, with 400 and 800, and no water in the deepest layer.
FIRST = [-(-300 + 200 + 400 / 2), -(-300 + 200 / 2), -(-300 / 2)]
SECOND = [-(200 / 2), 0, 0]
WANT = np.array(
    [
        [[FIRST[0], -(800 + 400 / 2)], [FIRST[1], -(800 / 2)], [FIRST[2], NAN]],
        [[SECOND[0], NAN], [SECOND[1], NAN], [SECOND[2], NAN]],
        [[FIRST[0] - 100, -1000], [FIRST[1], -400], [FIRST[2], NAN]],
    ]
)


def evaluated(data, text=RECIPE):
    return evaluate(parse(text, {"east", "north", "thick"}, OPS), data, OPS, "msftm")


def values(data):
    return evaluated(data)["msftm"].transpose("time", "category", "level", "lat").values


@pytest.mark.parametrize("chunks", [None, {"time": 1}, {"time": 1, "level": 2, "cell": 3}])
def test_from_the_sea_floor_to_the_middle_of_each_layer(chunks):
    out = evaluated(layered(chunks).assign(paths()))
    assert canonical.problems(out) == []
    assert out["category"].values.tolist() == BASINS
    assert out["msftm"].attrs["units"] == "m3 s-1"
    assert bool(out["msftm"].chunks) == bool(chunks)  # lazy data stays lazy
    got = out["msftm"].transpose("time", "category", "level", "lat").values
    np.testing.assert_allclose(got, [WANT, 2 * WANT])


def test_whichever_way_the_levels_are_stored():
    data = layered().assign(paths())
    np.testing.assert_allclose(values(data.isel(level=[2, 1, 0]))[:, :, ::-1], values(data))


def test_what_goes_north_above_and_south_below_is_positive_and_closes():
    data = layered().assign(paths(path_closed=np.ones((2, 3), bool)))
    data["north"][:] = np.array([3.0, 0.0, -1.0])[None, :, None]  # 3 x 10 m north, 1 x 30 m south
    data["east"][:] = 0.0
    data["thick"] = data["thick"].fillna(30.0)
    got = values(data)[0, 2, :, 0]
    np.testing.assert_allclose(got, [40 * 15, 40 * 30, 40 * 15])  # 0 at the surface and the floor


def test_near_the_surface_it_is_minus_the_net_flow():
    data = layered().assign(paths())
    net = evaluated(
        data, "across_latitudes(depth_integral(east, thick), depth_integral(north, thick))"
    )
    net = net["msftm"].transpose("time", "category", "lat").values
    uppermost = np.array([[400, 400], [200, NAN], [600, 400]])  # what the first layer carries
    np.testing.assert_allclose(values(data)[0, :, 0], uppermost / 2 - net[0])


def test_water_without_a_value_is_noticed_from_there_upward():
    data = layered().assign(paths())
    data["north"][0, 1, 0] = NAN  # the second layer of a cell on the first path
    got = values(data)
    assert np.isnan(got[0, 0, :, 0]).tolist() == [True, True, False]
    np.testing.assert_allclose(got[0, 1], WANT[1])
    np.testing.assert_allclose(got[1], 2 * WANT)


def test_the_finished_output_has_depths_basins_and_latitudes():
    spec = compile_variable(
        MSFTM, horizontal="unstructured_xy", kinds=CLAIMS, levels={"olevel": "depth_coord"}
    )
    recipe = 'scale(overturning(east, north, thick), factor=1030, units="kg m-3")'
    done = finish(evaluated(layered().assign(paths()), recipe), spec, KINDS).dataset
    var = done["msftm"]
    assert var.dims == ("time", "basin", "lev", "lat")
    assert var.attrs["units"] == "kg s-1"
    assert [n.decode() for n in done["sector"].values] == BASINS
    np.testing.assert_allclose(done["lev_bnds"].values, np.stack([EDGES[:-1], EDGES[1:]], axis=1))
    np.testing.assert_allclose(var.values[0], 1030 * WANT, rtol=1e-6)


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda ds: ds, "comes without paths across the latitudes"),
        (lambda ds: ds.assign(paths(path_cell=[0, 1, 2, 4])), "cells 0 to 4, and there are 4"),
        (
            lambda ds: ds.assign(paths()).assign(north=ds["north"].isel(level=0, drop=True)),
            "the two flows differ in shape",
        ),
        (
            lambda ds: ds.assign(paths()).assign(thick=ds["thick"].isel(level=0, drop=True)),
            "the thickness has no levels",
        ),
        (
            lambda ds: ds.drop_vars("level_bounds").assign(paths()).isel(level=0, drop=True),
            "the input has no levels",
        ),
    ],
)
def test_what_does_not_fit_is_refused(change, message):
    with pytest.raises(MipwrightError, match=message):
        evaluated(change(layered()))


def test_units_that_do_not_fit_are_refused_before_any_value():
    recipe = parse(RECIPE, {"east", "north", "thick"}, OPS)
    flows = {"east": "m s-1", "north": "m s-1"}
    with pytest.raises(MipwrightError, match="the northward in 'km s-1'"):
        derive_units(recipe, flows | {"north": "km s-1", "thick": "m"}, OPS)
    with pytest.raises(MipwrightError, match="not a length"):
        derive_units(recipe, flows | {"thick": "m2"}, OPS)
