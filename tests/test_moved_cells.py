"""Values moved to the cells of another grid (ADR 0098): the operations on moves written down by
hand, and the stages around them."""

import numpy as np
import pytest
import xarray as xr
from test_evaluate import OPS

from mipwright import canonical, stages
from mipwright.errors import MipwrightError
from mipwright.model import Geometry, ModelDescription
from mipwright.recipe import parse
from mipwright.recipe.evaluate import derive_units, evaluate
from mipwright.recipe.operations import BUILTIN
from mipwright.units import to_cf

LAT, LON = [-45.0, 45.0], [0.0, 120.0, 240.0]
WEIGHTS = [1.0, 3.0, 1.0, 1.0, 2.0]


def moves(**changes):
    """Four cells to two rows of three. The first cell of the south gets cells 0 and 1, the second
    cell 1, the third nothing. In the north, the first gets cell 2 and the last cell 3."""
    parts = {
        "move_cell": [0, 1, 1, 2, 3],
        "move_row": [0, 0, 0, 1, 1],
        "move_column": [0, 0, 1, 0, 2],
        "move_weight": WEIGHTS,
    } | changes
    return xr.Dataset(
        {n: ("move_piece", np.array(v)) for n, v in parts.items()},
        coords={"move_lat": LAT, "move_lon": LON},
    )


def field(values, units="m", chunks=None, name="x"):
    """Two months, the second with twice the values."""
    edges = np.array(["1850-01-01", "1850-02-01", "1850-03-01"], dtype="datetime64[ns]")
    ds = xr.Dataset(
        {
            name: (("time", "cell"), np.array([values, np.array(values) * 2.0]), {"units": units}),
            "time_bounds": (("time", "bound"), np.stack([edges[:-1], edges[1:]], axis=1)),
            "lat_vertices": (("cell", "vertex"), np.zeros((4, 4))),
            "lon_vertices": (("cell", "vertex"), np.zeros((4, 4))),
        },
        coords={
            "time": edges[:-1] + np.timedelta64(15, "D"),
            "lat": ("cell", [-46.0, -44.0, 45.0, 46.0]),
            "lon": ("cell", [0.0, 60.0, 0.0, 240.0]),
        },
    )
    return ds.chunk(chunks) if chunks else ds


def beside(data, given):
    """``data`` with the moves: ``assign`` alone leaves out coordinates that no variable has."""
    return data.assign(given).assign_coords({n: c.variable for n, c in given.coords.items()})


def evaluated(data, text="regrid_mean(x)", given=None):
    given = moves() if given is None else given
    return evaluate(parse(text, set(data.data_vars), OPS), beside(data, given), OPS, "swh")


NONE = np.nan


@pytest.mark.parametrize("chunks", [None, {"time": 1}, {"time": 1, "cell": 3}])
@pytest.mark.parametrize(
    ("text", "want"),
    [
        ("regrid_mean(x)", [[(1 + 3 * 5) / 4, 5, NONE], [3, NONE, 7]]),
        ("regrid_maximum(x)", [[5, 5, NONE], [3, NONE, 7]]),
    ],
)
def test_each_cell_gets_the_values_that_go_to_it(chunks, text, want):
    out = evaluated(field([1.0, 5.0, 3.0, 7.0], chunks=chunks), text)
    assert canonical.problems(out) == []
    assert canonical.layout(out) == "regular"
    assert out["lat"].values.tolist() == LAT
    assert out["lon"].values.tolist() == LON
    assert set(out.data_vars) == {"swh", "time_bounds"}  # no corners of the cells it came from
    got = out["swh"].transpose("time", "lat", "lon")
    assert bool(got.chunks) == bool(chunks)
    np.testing.assert_allclose(got.values, [want, 2 * np.array(want)])
    assert out["swh"].attrs["units"] == "m"


def test_a_cell_without_a_value_does_not_count():
    got = evaluated(field([1.0, NONE, 3.0, 7.0]))["swh"].values[0]
    np.testing.assert_array_equal(got, [[1, NONE, NONE], [3, NONE, 7]])
    highest = evaluated(field([1.0, NONE, 3.0, 7.0]), "regrid_maximum(x)")["swh"].values[0]
    np.testing.assert_array_equal(highest, got)


def test_an_infinite_value_is_not_hidden():
    assert np.isinf(evaluated(field([1.0, np.inf, 3.0, 7.0]))["swh"].values[0, 0, 0])


def test_the_order_of_the_pieces_does_not_matter():
    turned = moves().isel(move_piece=[4, 2, 0, 3, 1])
    data = field([1.0, 5.0, 3.0, 7.0])
    xr.testing.assert_allclose(evaluated(data), evaluated(data, given=turned))


def test_levels_stay():
    data = field([1.0, 5.0, 3.0, 7.0]).drop_vars("time_bounds")
    level = xr.DataArray(
        [85000.0, 50000.0],
        dims="level",
        attrs={"units": "Pa", "positive": "down", "level_kind": "pressure"},
    )
    data["x"] = (data["x"] * xr.DataArray([1.0, 10.0], dims="level")).assign_attrs(units="m")
    got = evaluated(data.assign_coords(level=level))["swh"].transpose("time", "level", "lat", "lon")
    np.testing.assert_allclose(got.values[0, :, 0, 0], [4, 40])


@pytest.mark.parametrize(
    ("first", "second", "want"),
    [
        (350.0, 10.0, 0.0),
        (80.0, 100.0, 90.0),
        (0.0, 180.0, NONE),  # they cancel out
        (NONE, 200.0, 200.0),
        (350.0, NONE, 350.0),
    ],
)
def test_a_direction_goes_the_short_way_around(first, second, want):
    data = field([first, second, 360.0, 90.0], "degree").isel(time=[0])
    even = moves(move_weight=[1.0] * 5)
    got = evaluated(data, "regrid_direction(x)", even)["swh"].values[0]
    here = got[0, 0]
    assert np.isnan(here) if np.isnan(want) else abs((here - want + 180) % 360 - 180) < 1e-9
    assert np.nanmax(got.astype("float32")) < 360
    assert got[1, 0] == 0.0  # 360 is 0


def test_a_direction_by_its_weights():
    got = evaluated(field([0.0, 90.0, 0.0, 0.0], "degree"), "regrid_direction(x)")["swh"]
    assert got.values[0, 0, 0] == pytest.approx(np.rad2deg(np.arctan2(3, 1)))


def test_the_direction_of_a_mean_sine_and_cosine():
    angle = np.deg2rad([0.0, 90.0, 225.0, 359.0])
    data = field(0.5 * np.sin(angle), "1", name="s").isel(time=[0])
    data["c"] = data["s"].copy(data=[0.5 * np.cos(angle)])
    recipe = parse("direction(s, c)", {"s", "c"}, OPS)
    assert to_cf(derive_units(recipe, {"s": "1", "c": "1"}, OPS)) == "degree"
    got = evaluate(recipe, data, OPS, "wdir")["wdir"]
    np.testing.assert_allclose(got.values[0], [0, 90, 225, 359], atol=1e-9)
    nothing = data.assign(s=data["s"] * 0, c=data["c"] * 0)
    for n in "sc":
        nothing[n].attrs["units"] = "1"
    assert np.isnan(evaluate(recipe, nothing, OPS, "wdir")["wdir"].values).all()


@pytest.mark.parametrize(
    ("text", "units", "message"),
    [
        ("regrid_direction(x)", "m", "regrid_direction takes degrees, not 'm'"),
        ("direction(x, x)", "degree", "takes a sine and a cosine, not 'degree'"),
    ],
)
def test_wrong_units_are_refused(text, units, message):
    with pytest.raises(MipwrightError) as err:
        derive_units(parse(text, {"x"}, OPS), {"x": units}, OPS)
    assert message in str(err.value)


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("regrid_mean(a) + b", "b: outside regrid_mean, on the grid it comes from"),
        ("regrid_mean(regrid_mean(a))", "regrid_mean inside regrid_mean: the cells are moved once"),
        ("regrid_mean(a, b)", "regrid_mean: takes 1 input, got 2"),
    ],
)
def test_recipes_that_mix_two_grids_are_refused(text, message):
    with pytest.raises(MipwrightError) as err:
        parse(text, {"a", "b"}, BUILTIN)
    assert message in str(err.value)
    assert parse("regrid_mean(a) + 2 * regrid_mean(b)", {"a", "b"}, BUILTIN).inputs == ("a", "b")


@pytest.mark.parametrize(
    ("given", "message"),
    [
        (xr.Dataset(), "comes without the cells of another grid"),
        (moves(move_cell=[0, 1, 1, 2, 4]), "move_cell goes from 0 to 4, and there are 4 cells"),
        (moves(move_row=[0, 0, 0, 1, 2]), "move_row goes from 0 to 2, and there are 2 latitudes"),
        (moves(move_weight=[1.0, 0.0, 1.0, 1.0, 1.0]), "weights above 0"),
    ],
)
def test_moves_that_do_not_fit_are_refused(given, message):
    with pytest.raises(MipwrightError) as err:
        evaluated(field([1.0, 5.0, 3.0, 7.0]), given=given)
    assert message in str(err.value)


def test_moves_that_are_not_whole_are_not_canonical():
    data = beside(field([1.0, 5.0, 3.0, 7.0]), moves())
    assert canonical.problems(data) == []
    assert canonical.problems(data.drop_vars("move_weight")) == ["moves without move_weight"]
    assert "moves without the coordinate move_lat" in canonical.problems(data.drop_vars("move_lat"))


GRIDS = {
    "waves": {
        "provider": "cells",
        "layout": "unstructured",
        "nominal_resolution": "100 km",
        "moves_to": "degrees",
    },
    "degrees": {
        "provider": "degrees",
        "layout": "regular",
        "label": "g150",
        "nominal_resolution": "100 km",
    },
}


def model(**changes):
    grids = {n: {**g, **changes.get(n, {})} for n, g in GRIDS.items()}
    return ModelDescription.from_mapping(
        {
            "name": "m",
            "calendar": "standard",
            "reader": "r",
            "grids": grids,
            "streams": {"s": {"grid": "waves", "files": "{variable}.nc", "frequency": "mon"}},
            "variables": {"x": {"streams": ["s"], "units": "m"}},
        }
    )


def test_a_grid_without_a_label_names_the_one_to_move_to():
    assert model().grids["waves"].label == ""
    assert model().grids["waves"].moves_to == "degrees"


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"waves": {"moves_to": "nowhere"}}, "'nowhere' is not in grids"),
        ({"waves": {"layout": "regular"}}, "from an unstructured grid to a regular one only"),
        ({"degrees": {"provider": "in_file"}}, "needs a provider that knows them"),
        ({"waves": {"moves_to": 1}}, "expected text"),
    ],
)
def test_a_grid_that_can_not_be_moved_to_is_refused(changes, message):
    with pytest.raises(MipwrightError) as err:
        model(**changes)
    assert message in str(err.value)


def test_a_label_is_still_needed_without_a_grid_to_move_to():
    grids = {"g": {k: v for k, v in GRIDS["waves"].items() if k != "moves_to"}}
    with pytest.raises(MipwrightError, match=r"grids.g.label: missing"):
        ModelDescription.from_mapping(
            {"name": "m", "calendar": "standard", "reader": "r", "grids": grids}
        )


OUTPUT = "ocean.swh.tavg-u-hxy-sea.mon.glb"


class Cells:
    name = "cells"

    def __init__(self, size=(180, 360), moves=True, takes_path=False):
        self.size, self.with_moves, self.takes_path = size, moves, takes_path

    def geometry(self, grid, sample):
        nlat, nlon = self.size
        if grid.layout == "regular":
            step = 180 / nlat
            lat = -90 + step / 2 + step * np.arange(nlat)
            lon = 360 / nlon * np.arange(nlon)
            return Geometry(grid.layout, xr.Dataset(coords={"lat": lat, "lon": lon}))
        return Geometry(grid.layout, xr.Dataset(), moves=self.to if self.with_moves else None)

    def to(self, data, target):
        assert data.sizes["cell"] == 4
        assert target.sizes["lon"] == self.size[1]
        return moves()


class Files:
    name = "r"

    def read(self, files, variables, geometry):
        return field([1.0, 5.0, 3.0, 7.0])


def read(recipe="regrid_mean(x)", provider=None, **changes):
    provider = provider or Cells()
    found = stages.Plugins(
        models={},
        readers={"r": Files()},
        grids={"cells": provider, "degrees": provider},
        kinds={},
        operations=BUILTIN,
    )
    m = model(**changes)
    need = stages.needs({OUTPUT: recipe}, m, found, OUTPUT)
    return need, stages.read_inputs(m, found, need, {"x": []})


def test_the_stages_put_the_other_grid_beside_the_data():
    need, data = read()
    assert (need.grid.name, need.file_grid.name) == ("waves", "degrees")
    assert (data.sizes["move_lat"], data.sizes["move_lon"]) == (180, 360)
    out = evaluate(need.recipe, data, BUILTIN, "swh")["swh"]
    assert dict(out.sizes) == {"time": 2, "lat": 180, "lon": 360}
    np.testing.assert_allclose(out.values[0, 0, 0], 4)


@pytest.mark.parametrize(
    ("given", "message"),
    [
        ({"recipe": "x"}, "has no registered label, so nothing can be written on it; move the"),
        ({"provider": Cells(size=(90, 180))}, "has 16200 cells (90 x 180) in the data"),
        ({"provider": Cells(takes_path=True)}, "has to know them without one (takes_path = False)"),
        ({"provider": Cells(moves=False)}, "doesn't say how the values of grid 'waves' go to"),
        (
            {"waves": {"label": "g235", "moves_to": None}},
            "regrid_mean moves the values to another grid, and grid 'waves' names none",
        ),
    ],
)
def test_what_can_not_be_moved_is_refused(given, message):
    given = {k: v for k, v in given.items()}
    if "waves" in given:  # a grid of its own, without the other one
        m = model(waves={"label": "g235"})
        grid = m.grids["waves"]
        object.__setattr__(grid, "moves_to", None)
        found = stages.Plugins({}, {"r": Files()}, {"cells": Cells()}, {}, BUILTIN)
        with pytest.raises(MipwrightError) as err:
            stages.needs({OUTPUT: "regrid_mean(x)"}, m, found, OUTPUT)
    else:
        with pytest.raises(MipwrightError) as err:
            read(**given)
    assert message in str(err.value)


def test_the_name_behind_the_at_sign_is_the_grid_it_is_written_on():
    found = stages.Plugins({}, {"r": Files()}, {"cells": Cells()}, {}, BUILTIN)
    name = f"{OUTPUT}@degrees"
    assert stages.needs({name: "regrid_mean(x)"}, model(), found, name).file_grid.label == "g150"
    name = f"{OUTPUT}@waves"
    with pytest.raises(MipwrightError, match=r"moved to grid 'degrees', but its name says 'waves'"):
        stages.needs({name: "regrid_mean(x)"}, model(), found, name)


def test_a_derived_input_stays_on_its_cells():
    data = {
        "name": "m",
        "calendar": "standard",
        "reader": "r",
        "grids": GRIDS,
        "streams": {"s": {"grid": "waves", "files": "{variable}.nc", "frequency": "mon"}},
        "variables": {"x": {"streams": ["s"], "units": "m"}},
        "derived": {"d": {"recipe": "regrid_mean(x)"}},
    }
    found = stages.Plugins({}, {"r": Files()}, {"cells": Cells()}, {}, BUILTIN)
    with pytest.raises(MipwrightError, match="a derived input stays on the cells"):
        stages.needs({OUTPUT: "x + d"}, ModelDescription.from_mapping(data), found, OUTPUT)
