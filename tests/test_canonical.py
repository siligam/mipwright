import numpy as np
import pytest
import xarray as xr

from mipwright import canonical
from mipwright.errors import MipwrightError


def regular(**attrs) -> xr.Dataset:
    return xr.Dataset(
        {"2t": (("time", "lat", "lon"), np.zeros((2, 2, 3), "float32"), {"units": "K", **attrs})},
        coords={"time": [0, 1], "lat": [-45.0, 45.0], "lon": [0.0, 120.0, 240.0]},
    )


def unstructured() -> xr.Dataset:
    return xr.Dataset(
        {"tasmax": (("time", "cell"), np.zeros((1, 4)), {"units": "K"})},
        coords={
            "time": [0],
            "lat": ("cell", np.linspace(-60, 60, 4)),
            "lon": ("cell", np.linspace(0, 270, 4)),
            "lat_vertices": (("cell", "vertex"), np.zeros((4, 4))),
            "lon_vertices": (("cell", "vertex"), np.zeros((4, 4))),
        },
    )


def ocean() -> xr.Dataset:
    ds = unstructured().rename(tasmax="chl").expand_dims(level=[5.0, 15.0])
    ds = ds.transpose("time", "level", "cell", ...)
    ds["level"].attrs = {"units": "m", "positive": "down", "level_kind": "depth"}
    ds["chl"].attrs = {"units": "mg m-3"}
    return ds


@pytest.mark.parametrize("make", [regular, unstructured, ocean])
def test_canonical_datasets_have_no_problems(make):
    assert canonical.problems(make()) == []


def test_levels_at_the_edges_of_layers():
    ds = ocean()
    ds["level"].attrs["level_at"] = "edges"
    assert canonical.problems(ds) == [] and canonical.on_edges(ds)
    ds["level_bounds"] = (("level", "bound"), np.zeros((2, 2)))
    assert canonical.problems(ds) == [
        "level is at the edges of the layers, and edges have no level_bounds"
    ]


def test_levels_are_at_edges_or_nothing_is_said():
    ds = ocean()
    ds["level"].attrs["level_at"] = "middle"
    assert canonical.problems(ds) == [
        "level has level_at 'middle'; it is 'edges', or not there for layers"
    ]
    assert not canonical.on_edges(ds)


def with_names(names) -> xr.Dataset:
    return regular().expand_dims(category=len(names)).assign_coords(category=names)


def test_categories_have_names():
    assert canonical.problems(with_names(["crops", "urban"])) == []


@pytest.mark.parametrize(
    ("names", "said"),
    [
        ([1, 2], "category needs a name for each category, has 1, 2"),
        (["crops", ""], "category needs a name for each category, has ''"),
        (["crops", "crops"], "category has 'crops' more than once"),
    ],
)
def test_categories_without_a_name_of_their_own(names, said):
    assert canonical.problems(with_names(names)) == [said]


def test_categories_without_a_coordinate():
    [found] = canonical.problems(with_names(["crops", "urban"]).drop_vars("category"))
    assert found == "dimension 'category' has no coordinate (the names of the categories)"


def test_layouts():
    assert canonical.layout(regular()) == "regular"
    assert canonical.layout(unstructured()) == "unstructured"
    assert canonical.layout(regular().isel(lat=0, lon=0, drop=True)) is None


def test_model_names_are_reported():
    ds = regular().rename(time="time_counter")
    found = canonical.problems(ds)
    assert any("'time_counter' is not canonical" in p for p in found)
    assert any("2t: dimensions time_counter are not canonical" in p for p in found)


def test_both_layouts_at_once_is_a_problem():
    ds = xr.Dataset(
        {"x": (("cell", "lat"), np.zeros((4, 1)), {"units": "K"})}, coords={"lat": [0.0]}
    )
    assert any("both 'cell' and 'lat'" in p for p in canonical.problems(ds))


@pytest.mark.parametrize("dtype", ["float64", "float32"])
@pytest.mark.parametrize("make", [regular, unstructured])
def test_a_global_grid_in_radians_is_a_problem(make, dtype):
    ds = make()
    turned = {n: ds[n].copy(data=np.radians(ds[n].values).astype(dtype)) for n in ("lat", "lon")}
    [found] = canonical.problems(ds.assign_coords(turned))
    assert "radians? (a global grid in degrees spans more)" in found


def test_radians_from_pole_to_pole_around_the_globe_are_noticed_in_float32():
    ds = unstructured()
    ds["lat"] = "cell", np.linspace(-np.pi / 2, np.pi / 2, 4, dtype="float32")
    ds["lon"] = "cell", np.linspace(-np.pi, np.pi, 4, dtype="float32")
    assert len(canonical.problems(ds)) == 1


def test_a_small_region_in_degrees_and_missing_centres_are_not_radians():
    ds = regular()
    assert canonical.problems(ds.assign_coords(lat=[0.0, 1.0], lon=[10.0, 11.0, 12.0])) == []
    assert canonical.problems(ds.assign_coords(lat=[np.nan] * 2)) == []


def test_level_needs_kind_and_direction():
    ds = ocean()
    ds["level"].attrs = {"units": "m"}
    found = canonical.problems(ds)
    assert "level needs positive 'up' or 'down', has None" in found
    assert any(p.startswith("level needs level_kind") for p in found)


def test_missing_units_and_all_problems_at_once():
    ds = regular().rename(lat="y")
    ds["2t"].attrs = {}
    with pytest.raises(MipwrightError) as err:
        canonical.require(ds, "reader 'xios'")
    assert err.value.layer == "canonical"
    assert "2t: no units" in err.value.problems
    assert len(err.value.problems) >= 3


def test_problems_never_read_the_data(no_reads):
    ds = regular()
    lazy = xr.Dataset(
        {"2t": xr.Variable(("time", "lat", "lon"), no_reads((2, 2, 3)), {"units": "K"})},
        coords=ds.coords,
    )
    assert canonical.problems(lazy) == []


def test_standard_and_proleptic_gregorian_differ_before_1582():
    time = np.array(["1582-10-20"], dtype="datetime64[s]")
    bounds = np.array([["1582-10-01", "1582-11-01"]], dtype="datetime64[s]")
    ds = xr.Dataset(coords={"time": time})
    ds["time"].encoding["calendar"] = "standard"
    assert canonical.calendar_problem(ds, "proleptic_gregorian") is None
    early = ds.assign(time_bounds=(("time", "bound"), bounds))
    assert canonical.calendar_problem(early, "proleptic_gregorian") == (
        "the model description says calendar 'proleptic_gregorian', the files 'standard'"
    )


def test_without_time_or_calendar_there_is_nothing_to_compare():
    assert canonical.calendar_problem(xr.Dataset(), "noleap") is None
    assert canonical.calendar_problem(xr.Dataset(coords={"time": [0]}), "noleap") is None


def test_level_bounds_need_their_level():
    ds = ocean()
    bounds = np.array([[0.0, 10.0], [10.0, 30.0]])
    ds["level_bounds"] = (("level", "bound"), bounds)
    assert canonical.problems(ds) == []
    ds["level_bounds"] = (("bound", "level"), bounds)
    assert canonical.problems(ds) == [
        "level_bounds has dimensions ('bound', 'level'), expected (level, bound)"
    ]
    surface = ds.isel(level=0, drop=True)
    assert "level_bounds without a level dimension" in canonical.problems(surface)
