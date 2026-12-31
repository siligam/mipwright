"""The overturning in classes of density (ADR 0090): the two operations on cells, openings and
classes written down by hand, and the way from there to a finished output."""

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
from mipwright.recipe.operations import overturning_by_density

MSFTM = "ocean.msftm.tavg-rho-hyb-sea.mon.glb"
OPENINGS = "through_openings(east, north, thick)"
RECIPE = "overturning_by_density(into, openings)"
NAN = np.nan
SIGMA = {"units": "kg m-3", "positive": "down", "level_kind": "sigma2"}
CLASSES = [0.0, 30.0, 36.0]
BOUNDS = [[0.0, 15.0], [15.0, 33.0], [33.0, 36.0]]
MONTH = np.array([1.0, 2.0])
INTO = np.array([[5.0, 5, 1, 2], [5, 5, 6, 12], [5, 5, 10, 20]])
"""What flows into four cells in three classes. The first two are south of both latitudes."""
THICK = np.array([[9.0, 1, 9, 9], [9, 3, 9, 9], [9, 0, 9, 9]])


def grid(**changes):
    """``paths()``, and water that flows through cell 1 from the second basin into the first, north
    of 30 S and south of 30 N. Cell 2 is north of 30 S, in the second basin; cell 3 is north of
    both latitudes, in the first."""
    parts = canonical.OPENING_PARTS | canonical.CELL_PARTS
    values = {
        "opening_cell": [1, 1],
        "opening_row": [0, 0],
        "opening_basin": [0, 1],
        "opening_eastward": [0.0, 0.0],
        "opening_northward": [4.0, -4.0],
        "cell_row": [-1, -1, 0, 1],
        "cell_in": [
            [True, False, True],
            [False, True, True],
            [False, True, True],
            [True, False, True],
        ],
    }
    metres = {"units": "m"}
    return paths().assign(
        {
            n: (parts[n], np.array(v), metres if n.endswith("ward") else {})
            for n, v in (values | changes).items()
        }
    )


def classes(chunks=None):
    """Two months, everything that flows twice as strong in the second."""
    base = flow()
    dims = ("time", "level", "cell")
    ds = base.drop_vars(["north", "east"]).assign(
        into=(dims, MONTH[:, None, None] * INTO, {"units": "m3 s-1"}),
        thick=(dims, np.stack([THICK, THICK]), {"units": "m"}),
        north=(dims[::2], MONTH[:, None] * [7.0, 2, 7, 7], {"units": "m2 s-1"}),
        east=(dims[::2], MONTH[:, None] * [7.0, 7, 7, 7], {"units": "m2 s-1"}),
        level_bounds=(("level", "bound"), np.array(BOUNDS)),
    )
    ds = ds.assign_coords(level=("level", CLASSES, SIGMA))
    ds["time"].encoding = base["time"].encoding
    return ds.chunk(chunks) if chunks else ds


# By hand. 2 m2 s-1 times 4 m go through the opening: 8 m3 s-1, a quarter of it in the first class
# and three quarters in the second.
THROUGH = np.array([[2.0, 6, 0], [-2, -6, 0], [0, 0, 0]])
# At 30 S 0, 6 and 20 go north in the first basin, 3, 12 and 10 in the second, 3, 18 and 30 in all.
# At 30 N it is what flows into cell 3. A class counts at its own value, with all denser ones.
WANT = np.array(
    [
        [[-26, -34], [-26, -32], [-20, -20]],
        [[-25, NAN], [-22, NAN], [-10, NAN]],
        [[-51, -34], [-48, -32], [-30, -20]],
    ]
)


def openings(data):
    out = evaluate(parse(OPENINGS, {"east", "north", "thick"}, OPS), data, OPS, "openings")
    return out["openings"]


def evaluated(data, text=RECIPE):
    """The inflow's own grid says where its cells are, and nothing about paths."""
    data = data.assign(openings=openings(data))
    data = data.drop_vars([*canonical.PATH_PARTS, *canonical.OPENING_PARTS])
    return evaluate(parse(text, {"into", "openings"}, OPS), data, OPS, "msftm")


def values(data):
    return evaluated(data)["msftm"].transpose("time", "category", "level", "lat").values


def test_what_flows_through_an_opening_goes_to_the_classes_by_their_thickness():
    got = openings(classes().assign(grid()))
    assert got.attrs["units"] == "m3 s-1"
    got = got.transpose("time", "path_basin", "level", "path_latitude").values
    np.testing.assert_allclose(got[..., 0], MONTH[:, None, None] * THROUGH)
    np.testing.assert_allclose(got[..., 1], [[[0] * 3, [NAN] * 3, [0] * 3]] * 2)  # south of 30 N


@pytest.mark.parametrize("chunks", [None, {"time": 1}, {"time": 1, "level": 2, "cell": 3}])
def test_from_the_densest_water_to_each_class(chunks):
    out = evaluated(classes(chunks).assign(grid()))
    assert canonical.problems(out) == []
    assert out["category"].values.tolist() == BASINS
    assert out["msftm"].attrs["units"] == "m3 s-1"
    assert bool(out["msftm"].chunks) == bool(chunks)  # lazy data stays lazy
    got = out["msftm"].transpose("time", "category", "level", "lat").values
    np.testing.assert_allclose(got, [WANT, 2 * WANT])


def test_the_lightest_class_is_minus_the_net_flow():
    data = classes().assign(grid())
    into = data["into"].sum("level").values
    np.testing.assert_allclose(values(data)[:, 2, 0, 0], -(into[:, 2] + into[:, 3]))


def test_whichever_way_the_classes_are_stored():
    data = classes().assign(grid())
    np.testing.assert_allclose(values(data.isel(level=[2, 1, 0]))[:, :, ::-1], values(data))


def test_a_cell_or_an_opening_without_a_value_is_noticed():
    data = classes().assign(grid())
    data["into"][0, 1, 3] = NAN  # the second class, north of both latitudes in the first basin
    got = values(data)
    assert np.isnan(got[0, 0]).tolist() == [[True, True], [True, True], [False, False]]
    np.testing.assert_allclose(got[0, 1], WANT[1])
    data = classes().assign(grid())
    data["thick"][0, :, 1] = 0.0  # a flow, but no water in any class
    got = values(data)
    assert np.isnan(got[0, :2, :, 0]).all()
    np.testing.assert_allclose(got[0, 2], WANT[2])


def test_the_finished_output_has_densities_basins_and_latitudes():
    spec = compile_variable(MSFTM, horizontal="unstructured_xy", kinds=CLAIMS)
    assert [a.kind for a in spec.axes] == ["latitude", "density", "category", "time"]
    recipe = f'scale({RECIPE}, factor=1030, units="kg m-3")'
    done = finish(evaluated(classes().assign(grid()), recipe), spec, KINDS).dataset
    var, rho = done["msftm"], done["rho"]
    assert var.dims == ("time", "basin", "rho", "lat")
    assert var.attrs["units"] == "kg s-1"
    assert rho.values.tolist() == [1000.0, 1030.0, 1036.0]
    assert done["rho_bnds"].values.tolist() == [[1000, 1015], [1015, 1033], [1033, 1036]]
    assert rho.attrs["standard_name"] == "sea_water_potential_density"
    assert (rho.attrs["units"], rho.attrs["positive"]) == ("kg m-3", "down")
    np.testing.assert_allclose(var.values[0], 1030 * WANT, rtol=1e-6)
    checks = KINDS["density"].checks()
    assert [c.name for c in checks] == ["density.attrs", "density.values", "density.bounds"]
    found = [c(done, spec, spec.axis("density")) for c in checks]
    assert [problem for result in found for problem in result.messages] == []


def test_depths_are_no_densities():
    spec = compile_variable(MSFTM, horizontal="unstructured_xy", kinds=CLAIMS)
    out = evaluated(classes().assign(grid()), f'scale({RECIPE}, factor=1030, units="kg m-3")')
    out["level"].attrs["level_kind"] = "depth"
    with pytest.raises(MipwrightError, match="needs density levels; the data's level_kind is 'de"):
        finish(out, spec, KINDS)


def depths(ds):
    level = ds["level"].assign_attrs(level_kind="depth")
    return ds.assign_coords(level=level)


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda ds: ds.assign(paths()), "gives no openings between the basins .*opening_cell"),
        (lambda ds: ds.assign(grid(opening_cell=[1, 4])), "opening_cell goes from 1 to 4, and the"),
        (lambda ds: ds.assign(grid(opening_row=[0, 2])), "opening_row goes from 0 to 2, and the"),
        (lambda ds: depths(ds.assign(grid())), r"thick needs classes of density \(sigma2\); its"),
        (
            lambda ds: ds.assign(grid()).assign(north=ds["into"], east=ds["into"]),
            "the eastward flow has levels; depth_integral",
        ),
        (
            lambda ds: ds.assign(grid()).assign(thick=ds["thick"].isel(time=0, drop=True)),
            "the thickness has another shape",
        ),
    ],
)
def test_openings_that_do_not_fit_are_refused(change, message):
    with pytest.raises(MipwrightError, match=message):
        openings(change(classes()))


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (
            lambda ds: ds.drop_vars(list(canonical.CELL_PARTS)),
            r"gives no place of its cells \(Geometry.paths: cell_row, cell_in\)",
        ),
        (lambda ds: ds.assign(grid(cell_row=[-1, -1, 0, 2])), "latitudes -1 to 2; there are 4"),
        (lambda ds: ds.assign(openings=ds["into"]), "no path_basin, path_latitude; through_op"),
        (lambda ds: ds.assign(into=ds["into"].isel(level=0, drop=True)), "it has no levels"),
    ],
)
def test_an_inflow_that_does_not_fit_is_refused(change, message):
    data = classes().assign(grid())
    data = change(data.assign(openings=openings(data)))
    with pytest.raises(MipwrightError, match=message):
        evaluate(parse(RECIPE, {"into", "openings"}, OPS), data, OPS, "msftm")


def test_an_inflow_and_openings_summed_over_different_periods_are_refused():
    data = classes().assign(grid())
    data = data.assign(openings=openings(data))
    data["into"].attrs["accumulated"] = "1h"
    with pytest.raises(MipwrightError, match="the openings are accumulated over 1h and nothing"):
        evaluate(parse(RECIPE, {"into", "openings"}, OPS), data, OPS, "msftm")


def test_openings_at_other_latitudes_are_refused():
    """One dataset has one set of latitudes, so the operation is called by itself."""
    data = classes().assign(grid())
    other = grid().assign_coords(path_latitude=[-30.0, 31.0])
    with pytest.raises(MipwrightError, match="another path_latitude than the grid"):
        overturning_by_density(data["into"], openings(data), other)


def test_units_that_do_not_fit_are_refused_before_any_value():
    recipe = parse(RECIPE, {"into", "openings"}, OPS)
    with pytest.raises(MipwrightError, match="the openings in 'm2 s-1'"):
        derive_units(recipe, {"into": "m3 s-1", "openings": "m2 s-1"}, OPS)
    recipe = parse(OPENINGS, {"east", "north", "thick"}, OPS)
    with pytest.raises(MipwrightError, match="not a length"):
        derive_units(recipe, {"east": "m2 s-1", "north": "m2 s-1", "thick": "m2"}, OPS)
