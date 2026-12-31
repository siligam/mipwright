"""Levels with a formula (ADR 0056) and the edges between them (ADR 0082): the kind for every such
coordinate of CMIP7, and a made-up model that differs from AWI-ESM3 in everything: height instead of
pressure, numbers from the surface upwards, and a field without time."""

from dataclasses import replace
from types import SimpleNamespace
from typing import Any, cast

import numpy as np
import pytest
import xarray as xr
from helpers import canonical_data

from mipwright import canonical
from mipwright.conformance import factor_review, time_review
from mipwright.errors import MipwrightError
from mipwright.finish import check, finish
from mipwright.interactive import Workbench
from mipwright.mip import compile_variable
from mipwright.mips.cmip7.tables import axis_entry, generic_level
from mipwright.model import Geometry, ModelDescription
from mipwright.provenance import model_facts
from mipwright.recipe import parse
from mipwright.recipe.evaluate import evaluate
from mipwright.stages import (
    Plugins,
    _with_term,
    check_time,
    compile_spec,
    find_files,
    finish_output,
    level_terms,
    needs,
    read_inputs,
)

CL = "atmos.cl.tavg-al-hxy-u.mon.glb"
MC = "atmos.mc.tavg-alh-hxy-u.mon.glb"  # at the edges
KINDS = Plugins.installed().kinds
CLAIMS = {name: kind.claims for name, kind in KINDS.items()}
WITH_FORMULA = [n for n in generic_level("alevel") if axis_entry(n).get("formula")]
EDGES = np.array([0.0, 0.2, 0.6, 1.0])


def spec(entry: str):
    return compile_variable(CL, horizontal="regular_xy", kinds=CLAIMS, levels={"alevel": entry})


def levels_of(entry: str) -> dict[str, Any]:
    """Three levels, with every term that the table lists for ``entry``: nominal values rise from
    0.1 to 0.8, and a term on the levels is ten times as much."""
    axis = spec(entry).axis("formula_levels")
    dims, both = canonical.LEVEL, (canonical.LEVEL, canonical.BOUND)
    middle, pairs = (EDGES[:-1] + EDGES[1:]) / 2, np.stack([EDGES[:-1], EDGES[1:]], axis=1)
    attrs = {"units": axis.units or "1", "positive": axis.attrs["positive"], "level_kind": "model"}
    found: dict[str, Any] = {"level": (dims, middle, attrs), "level_bounds": (both, pairs)}
    for term in axis.terms:
        units = {"units": term.units or "1"}
        name = canonical.LEVEL_TERM + term.name
        if term.is_field:
            timed = term.name == "ps"
            shape = (3, 3, 3) if timed else (3, 3)
            on = ("time", "lat", "lon") if timed else ("lat", "lon")
            found[name] = (on, np.arange(np.prod(shape), dtype="f8").reshape(shape), units)
        elif term.on_levels:
            found[name] = (dims, 10 * middle, units)
            found[canonical.LEVEL_TERM_BOUNDS + term.name] = (both, 10 * pairs)
        else:
            found[name] = ((), 100000.0, units)
    return found


def on_levels(entry: str) -> xr.Dataset:
    """Canonical cloud cover: 0, 1 and 2 % on the levels in the order of ``levels_of``."""
    ds = canonical_data()
    x = xr.concat([ds["x"] * 0 + i for i in range(3)], "level").transpose("time", "level", ...)
    ds = ds.assign(x=x.assign_attrs(units="%")).assign(levels_of(entry))
    return ds.set_coords("level")


def finished(ds: xr.Dataset, entry: str) -> xr.Dataset:
    return finish(ds, spec(entry), KINDS).dataset


def test_the_tables_have_five_coordinates_with_a_formula():
    assert WITH_FORMULA == [
        "alternate_hybrid_sigma",
        "hybrid_height",
        "hybrid_sigma_ln_pressure",
        "standard_hybrid_sigma",
        "standard_sigma",
    ]


@pytest.mark.parametrize("entry", WITH_FORMULA)
def test_every_coordinate_with_a_formula_is_written_from_the_table(entry):
    done = finished(on_levels(entry), entry)
    table = axis_entry(entry)
    lev = done["lev"]
    assert lev.attrs["formula"] == table["formula"]
    assert lev.attrs["formula_terms"] == table["z_factors"]
    assert done["lev_bnds"].attrs["formula_terms"] == table["z_bounds_factors"]
    named = [*table["z_factors"].split()[1::2], *table["z_bounds_factors"].split()[1::2]]
    assert [n for n in named if n not in done.variables] == []
    assert not [n for n in done.variables if str(n).startswith("level")]
    falling = table["stored_direction"] == "decreasing"
    assert (np.diff(lev) < 0).all() == falling
    # the values and every term went the same way
    order = [2, 1, 0] if falling else [0, 1, 2]
    assert done["cl"].isel(time=0, lat=0, lon=0).values.tolist() == order
    np.testing.assert_allclose(done["b"] if "b" in done else 10 * lev, 10 * lev)


@pytest.mark.parametrize("entry", ["alternate_hybrid_sigma", "hybrid_height"])
def test_the_order_of_the_model_s_levels_makes_no_difference(entry):
    given = on_levels(entry)
    turned = given.isel(level=slice(None, None, -1))
    xr.testing.assert_identical(finished(given, entry), finished(turned, entry))


def test_float32_levels_and_terms_are_read_as_their_decimals():
    """The surface pressure is a field like the variable: it keeps its type."""
    entry = "alternate_hybrid_sigma"
    given = on_levels(entry)
    single = given.copy()
    for name in levels_of(entry):
        single[name] = given[name].variable.astype("float32")
    want, done = finished(given, entry), finished(single, entry)
    for name in ("lev", "lev_bnds", "ap", "ap_bnds", "b", "b_bnds"):
        np.testing.assert_allclose(done[name], want[name], rtol=1e-15, err_msg=name)
    assert done["ps"].dtype == "float32"


def test_the_types_of_the_levels_and_their_terms_are_checked():
    entry = "alternate_hybrid_sigma"
    done = finished(on_levels(entry), entry)
    for name in ("lev", "ap_bnds"):
        done[name] = done[name].astype("float32")
    [types] = [r for r in check(done, spec(entry), KINDS) if r.name == "coordinates.type"]
    assert types.messages == (
        "lev: stored as float32, expected float64 (the table gives no type)",
        "ap_bnds: stored as float32, expected float64 ('double' in the table)",
    )


def test_the_edges_are_in_the_direction_of_the_levels():
    done = finished(on_levels("alternate_hybrid_sigma"), "alternate_hybrid_sigma")
    np.testing.assert_allclose(done["lev_bnds"], [[1.0, 0.6], [0.6, 0.2], [0.2, 0.0]])
    np.testing.assert_allclose(done["ap_bnds"], [[10.0, 6.0], [6.0, 2.0], [2.0, 0.0]])


def test_the_field_is_written_like_the_variable():
    done = finished(on_levels("alternate_hybrid_sigma"), "alternate_hybrid_sigma")
    ps = done["ps"]
    assert ps.dims == ("time", "lat", "lon") and ps.dtype == "float32"
    assert ps.attrs["standard_name"] == "surface_air_pressure" and ps.attrs["units"] == "Pa"
    assert ps.encoding["_FillValue"] == done["cl"].encoding["_FillValue"]
    # the latitudes were turned, and the field with them
    assert ps.isel(time=0, lon=0).values.tolist() == [6.0 + 1, 3.0 + 1, 0.0 + 1]


def test_terms_get_the_units_of_the_table():
    given = on_levels("alternate_hybrid_sigma")
    for name in ("level_term_ap", "level_term_ps"):
        given[name] = (given[name] / 100).assign_attrs(units="hPa")
    given["level_term_bounds_ap"] = given["level_term_bounds_ap"] / 100
    right = finished(on_levels("alternate_hybrid_sigma"), "alternate_hybrid_sigma")
    done = finished(given, "alternate_hybrid_sigma")
    for name in ("ap", "ap_bnds", "ps"):
        np.testing.assert_allclose(done[name], right[name], rtol=1e-6)


# The edges between the levels (ADR 0082)

AT_EDGES = [n for n in generic_level("alevhalf") if axis_entry(n).get("formula")]


def edge_spec(entry: str):
    return compile_variable(MC, horizontal="regular_xy", kinds=CLAIMS, levels={"alevhalf": entry})


def on_edges(entry: str) -> xr.Dataset:
    """A canonical mass flux: 0, 1, 2 and 3 at the four edges of the levels of ``levels_of``."""
    given = levels_of(entry.removesuffix("_half"))
    ds = canonical_data()
    x = xr.concat([ds["x"] * 0 + i for i in range(4)], "level").transpose("time", "level", ...)
    ds = ds.assign(x=x.assign_attrs(units="kg m-2 s-1"))
    for name, value in given.items():
        if name == "level":
            ds[name] = (canonical.LEVEL, EDGES, value[2] | {"level_at": "edges"})
        elif canonical.LEVEL not in value[0]:
            ds[name] = value
        elif canonical.BOUND not in value[0]:
            ds[name] = (canonical.LEVEL, 10 * EDGES, value[2])
    return ds.set_coords("level")


def at_edges(ds: xr.Dataset, entry: str) -> xr.Dataset:
    return finish(ds, edge_spec(entry), KINDS).dataset


def test_every_formula_has_its_coordinate_at_the_edges():
    assert [f"{n}_half" for n in WITH_FORMULA] == AT_EDGES


@pytest.mark.parametrize("entry", AT_EDGES)
def test_the_edges_are_written_from_the_table_without_bounds(entry):
    given = on_edges(entry)
    assert canonical.problems(given) == []
    done = at_edges(given, entry)
    table = axis_entry(entry)
    lev = done["lev"]
    assert lev.attrs["formula"] == table["formula"]
    assert lev.attrs["formula_terms"] == table["z_factors"]
    assert "bounds" not in lev.attrs and "level_at" not in lev.attrs
    named = table["z_factors"].split()[1::2]
    assert [n for n in named if n not in done.variables] == []
    of_levels = [n for n in done.variables if "lev" in done[n].dims and str(n).endswith("_bnds")]
    assert of_levels == [] and not [n for n in done.variables if str(n).startswith("level")]
    order = [3, 2, 1, 0] if table["stored_direction"] == "decreasing" else [0, 1, 2, 3]
    assert done["mc"].isel(time=0, lat=0, lon=0).values.tolist() == order
    np.testing.assert_allclose(lev, EDGES[order])
    np.testing.assert_allclose(done["b"] if "b" in done else 10 * lev, 10 * lev)
    assert [r for r in check(done, edge_spec(entry), KINDS) if r.status == "fail"] == []
    turned = given.isel(level=slice(None, None, -1))
    xr.testing.assert_identical(done, at_edges(turned, entry))


def test_the_terms_at_the_edges_have_their_own_entries():
    """Found by the official checker first (COORD004): the coordinates at the edges name the terms
    in the levels, but the table describes ``ap`` and ``b`` at the edges on their own."""
    done = at_edges(on_edges(AT_EDGES[0]), AT_EDGES[0])
    for name in ("ap", "b"):
        assert done[name].attrs["long_name"] == f"vertical coordinate formula term: {name}(k)"
    in_levels = finished(on_levels(WITH_FORMULA[0]), WITH_FORMULA[0])
    assert in_levels["ap"].attrs["long_name"] == "vertical coordinate formula term: ap"
    assert done["ps"].attrs["standard_name"] == in_levels["ps"].attrs["standard_name"]


def test_levels_and_edges_are_not_taken_for_each_other():
    entry = "alternate_hybrid_sigma"
    levels = on_levels(entry)
    levels["x"].attrs["units"] = "kg m-2 s-1"
    with pytest.raises(MipwrightError) as err:
        at_edges(levels, f"{entry}_half")
    assert err.value.problems == (
        "the data is in the levels; alternate_hybrid_sigma_half is for values at the edges "
        "between the levels",
    )
    edges = on_edges(f"{entry}_half")
    edges["x"].attrs["units"] = "%"
    with pytest.raises(MipwrightError) as err:
        finished(edges, entry)
    assert err.value.problems == (
        "the data is at the edges between the levels; alternate_hybrid_sigma is for values in "
        "the levels",
    )


def test_a_term_that_is_missing_at_the_edges_is_named():
    entry = "alternate_hybrid_sigma_half"
    with pytest.raises(MipwrightError) as err:
        at_edges(on_edges(entry).drop_vars("level_term_b"), entry)
    assert err.value.problems == ("no level_term_b",)


def test_terms_at_the_edges_have_no_bounds():
    pairs = (("level", "bound"), np.zeros((4, 2)))
    ds = on_edges("alternate_hybrid_sigma_half").assign(level_term_bounds_b=pairs)
    assert canonical.problems(ds) == [
        "level is at the edges of the layers, and edges have no level_term_bounds_b"
    ]


def without(*names):
    return lambda ds: ds.drop_vars(names)


def changed(**attrs):
    def change(ds):
        ds["level"].attrs |= attrs
        return ds

    return change


@pytest.mark.parametrize(
    ("change", "said"),
    [
        (without("level_term_ps"), "no level_term_ps"),
        (
            without("level_term_bounds_b"),
            "no level_term_bounds_b; the grid provider must give it",
        ),
        (without("level_bounds"), "no level_bounds; the grid provider must give it"),
        (changed(level_kind="pressure"), "the data's level_kind is 'pressure', not 'model'"),
        (
            changed(positive="up"),
            "level: positive is 'up'; alternate_hybrid_sigma is positive 'down'",
        ),
        (
            lambda ds: ds.assign_coords(level=ds["level"].copy(data=[0.1, 0.8, 0.4])),
            "level: the values neither increase nor decrease all the way",
        ),
        (
            lambda ds: ds.assign(level_term_p0=((), 1e5, {"units": "Pa"})),
            "level_term_p0: alternate_hybrid_sigma has no such term",
        ),
        (
            lambda ds: ds.assign(level_term_b=((), 1.0, {"units": "1"})),
            "level_term_b: dimensions []; it needs one value for each level",
        ),
    ],
)
def test_nothing_is_made_up_or_ignored(change, said):
    with pytest.raises(MipwrightError, match="needs levels with p = ap") as err:
        finished(change(on_levels("alternate_hybrid_sigma")), "alternate_hybrid_sigma")
    assert err.value.problems == (said,)


def test_the_canonical_form_checks_the_terms():
    ds = on_levels("alternate_hybrid_sigma")
    assert canonical.problems(ds) == []
    assert canonical.data_variables(ds) == ["x"]
    wrong = ds.drop_vars("level_term_ap").assign(level_term_b=("level", [1.0, 2.0, 3.0]))
    assert canonical.problems(wrong) == [
        "level_term_b has no units",
        "level_term_bounds_ap without level_term_ap",
    ]
    flat = xr.Dataset({"x": ((), 1.0, {"units": "1"}), "level_term_b": ((), 1.0)})
    assert canonical.problems(flat) == ["level_term_b without a level dimension"]


def failed(ds: xr.Dataset) -> dict[str, tuple[str, ...]]:
    results = check(ds, spec("alternate_hybrid_sigma"), KINDS)
    return {r.name: r.messages for r in results if r.status == "fail"}


@pytest.mark.parametrize("name", ["p0", "a", "a_bnds"])
def test_a_term_with_missing_values_fails(name):
    entry = "standard_hybrid_sigma"
    done = finished(on_levels(entry), entry)
    lost = done.assign({name: done[name].where(False)})
    lost[name].attrs = done[name].attrs
    [terms] = [r for r in check(lost, spec(entry), KINDS) if r.name == "formula_levels.terms"]
    assert terms.messages == (f"{name}: {done[name].size} missing value(s)",)


@pytest.mark.parametrize("coordinate", [False, True])
@pytest.mark.parametrize("entry", ["standard_hybrid_sigma", "standard_sigma"])
def test_a_result_without_levels_has_no_terms(entry, coordinate):
    """``p0`` and ``ptop`` are one number, so their dimensions fit every result."""
    ds = on_levels(entry).drop_vars("level_term_ps")
    ds = ds.set_coords(canonical.support(ds)) if coordinate else ds
    installed = Plugins.installed().operations
    lowest = replace(installed["surface_layer"], function=lambda x: x.isel(level=0, drop=True))
    operations = {**installed, "lowest": lowest}
    flat = evaluate(parse("lowest(x)", ["x"], operations), ds, operations, "clt")
    assert not [n for n in flat.variables if str(n).startswith("level")]
    clt = "atmos.clt.tavg-u-hxy-u.mon.glb"
    asked = compile_variable(clt, horizontal="regular_xy", kinds=CLAIMS)
    assert "clt" in finish(flat, asked, KINDS).dataset
    layered = evaluate(parse("x", ["x"], operations), ds, operations, "cl")
    assert canonical.level_terms(layered) == canonical.level_terms(ds)


def test_a_time_mean_leaves_out_a_term_with_the_steps_of_the_input():
    """xarray put the steps of both beside each other, and most of the result was missing."""
    ds = on_levels("standard_hybrid_sigma")
    yearly = {
        "time": ("time", [np.datetime64("1850-01-16"), np.datetime64("1850-07-16")]),
        "level_term_ps": ds["level_term_ps"].isel(time=slice(2)).drop_vars("time"),
        "x": ds["x"].isel(time=slice(2)).drop_vars("time"),
    }
    edges = np.array(["1850-01-01", "1850-07-01", "1851-01-01"], dtype="datetime64[ns]")
    ds = ds.drop_vars(["time", "time_bounds", "x", "level_term_ps"]).assign(yearly)
    ds["time_bounds"] = (("time", "bound"), np.stack([edges[:-1], edges[1:]], axis=1))
    ds["time"].encoding = {"calendar": "standard"}
    operations = Plugins.installed().operations
    out = evaluate(parse("time_mean(x)", ["x"], operations), ds, operations, "cl", "yr")
    assert out.sizes["time"] == 1 and out["cl"].notnull().all()
    assert "level_term_ps" not in out and "level_term_b" in out
    [said] = finished_problems(out)
    assert said.startswith("no level_term_ps")
    kept = evaluate(parse("x", ["x"], operations), ds, operations, "cl", "mon")
    assert "level_term_ps" in kept


def finished_problems(ds: xr.Dataset) -> tuple[str, ...]:
    with pytest.raises(MipwrightError) as err:
        finished(ds, "standard_hybrid_sigma")
    return err.value.problems


def test_a_field_has_time_steps_only_where_the_table_has():
    """One surface pressure for all months passed, and so did a new terrain for each."""
    ds = on_levels("standard_hybrid_sigma")
    ds["level_term_ps"] = ds["level_term_ps"].isel(time=0, drop=True)
    assert finished_problems(ds) == (
        "level_term_ps: dimensions ['lat', 'lon']; it needs one value for each cell and time step",
    )
    ds = on_levels("hybrid_height")
    steps = ds["level_term_orog"].expand_dims(time=ds.sizes["time"]).variable
    with pytest.raises(MipwrightError) as err:
        finished(ds.assign(level_term_orog=steps), "hybrid_height")
    assert err.value.problems == (
        "level_term_orog: dimensions ['lat', 'lon', 'time']; it needs one value for each cell, "
        "the same at all times",
    )


def test_the_checks_find_terms_in_another_order_than_the_levels():
    done = finished(on_levels("alternate_hybrid_sigma"), "alternate_hybrid_sigma")
    assert failed(done) == {}
    turned = done.assign(b=("lev", done["b"].values[::-1].copy(), done["b"].attrs))
    assert failed(turned) == {"formula_levels.terms": ("b: 2 value(s) outside their bounds",)}
    assert failed(done.drop_vars("ps")) == {"formula_levels.terms": ("no variable 'ps'",)}
    upside_down = failed(done.isel(lev=slice(None, None, -1)))
    assert upside_down["formula_levels.values"] == ("lev: not strictly decreasing",)


def test_the_checks_never_read_the_field(no_reads):
    ds = on_levels("alternate_hybrid_sigma")
    ds["level_term_ps"] = ds["level_term_ps"].copy(data=no_reads(ds["level_term_ps"].shape))
    assert canonical.problems(ds) == []
    done = finished(on_levels("alternate_hybrid_sigma"), "alternate_hybrid_sigma")
    for name in ("cl", "ps"):
        done[name] = xr.Variable(done[name].dims, no_reads(done[name].shape), done[name].attrs)
    assert "formula_levels.terms" not in failed(done)


def test_the_accessor_knows_the_coordinate_by_its_terms():
    for entry in WITH_FORMULA:
        ds = on_levels(entry)
        view = ds.mip.view(CL)
        assert view["lev"].attrs["formula"] == axis_entry(entry)["formula"]
        assert ds.mip.check(CL).form == "canonical"
        assert ds.mip.check(CL).ok is False and view.mip.check(CL).ok


def test_the_accessor_reports_levels_it_can_t_tell_apart():
    """It raised an error, although a report is what it is for."""
    ds = on_levels("standard_hybrid_sigma").drop_vars("level_term_ps")
    report = ds.mip.check(CL)
    assert report.form == "canonical" and not report.ok
    [said] = report.problems
    assert (
        said.startswith("axis 'alevel': can't tell which of ") and "standard_hybrid_sigma" in said
    )
    assert said.endswith("the levels have the terms a, b, p0")
    bare = ds.drop_vars([n for n in ds.variables if str(n).startswith("level_term")])
    assert "no formula that the table has" in bare.mip.check(CL).problems[0]
    native = bare.rename(lat="latitude").mip.check(CL)
    assert native.form == "native" and native.next is not None
    assert any("'latitude' is not canonical" in p for p in native.problems)
    done = on_levels("standard_hybrid_sigma").mip.view(CL)
    del done["lev"].attrs["formula"]
    assert done.mip.check(CL).form == "cmip" and not done.mip.check(CL).ok
    with pytest.raises(MipwrightError, match="alevel"):
        ds.mip.view(CL)


# A model with height levels, from its description to the finished output


class HeightReader:
    """Reads made-up data: a variable on levels counted upwards, and the terrain."""

    name = "heights"

    def __init__(self, shift: float = 0.0) -> None:
        self.shift = shift
        self.read_files: list[list[str]] = []

    def files(self, variable, directory, year):
        return [directory / variable.name]

    def read(self, files, variables, geometry):
        self.read_files.append([f.name for f in files])
        [v] = variables
        ds = canonical_data(months=12)
        if v.name == "terrain":
            ds = ds.assign_coords(lat=ds["lat"] + self.shift)
            field = ds["x"].isel(time=0, drop=True).assign_attrs(units="m")
            return field.to_dataset(name=v.name).chunk()
        x = xr.concat([ds["x"] * 0 + i for i in range(3)], "level").transpose("time", "level", ...)
        ds = ds.assign(x=x.assign_attrs(units="%")).rename(x=v.name)
        ds = ds.assign_coords(level=geometry.coords["level"].variable)
        names = [n for n in canonical.support(geometry.coords) if n.startswith("level_")]
        return ds.assign({n: geometry.coords[n].variable for n in names}).chunk()


class HeightGrid:
    name = "heights"

    def geometry(self, grid, sample):
        both = (canonical.LEVEL, canonical.BOUND)
        height = np.array([0.0, 500.0, 5000.0, 40000.0])
        b = np.array([1.0, 0.9, 0.3, 0.0])
        attrs = {"units": "m", "positive": "up", "level_kind": "model"}
        coords = {
            "level": ("level", (height[:-1] + height[1:]) / 2, attrs),
            "level_bounds": (both, np.stack([height[:-1], height[1:]], axis=1)),
            "level_term_b": ("level", (b[:-1] + b[1:]) / 2, {"units": "1"}),
            "level_term_bounds_b": (both, np.stack([b[:-1], b[1:]], axis=1)),
        }
        return Geometry(grid.layout, xr.Dataset(coords=coords))


def heights(
    terms: Any = None, entry: str = "hybrid_height", terrain_in: str = "fixed"
) -> ModelDescription:
    grid = {"layout": "regular", "label": "gn", "nominal_resolution": "100 km"}
    stream = {"frequency": "mon", "files": "{variable}"}
    terms = {"orog": "terrain"} if terms is None else terms
    return ModelDescription.from_mapping(
        {
            "name": "heights",
            "calendar": "standard",
            "reader": "heights",
            "grids": {
                "flat": {**grid, "provider": "in_file"},
                "levels": {**grid, "provider": "heights", "levels": {"alevel": entry}},
            },
            "streams": {
                "fixed": {**stream, "grid": "flat"},
                "ml": {**stream, "grid": "levels", **({"level_terms": terms} if terms else {})},
            },
            "variables": {
                "terrain": {"streams": [terrain_in]},
                "cloud": {"streams": ["ml"], "level_kind": "model"},
            },
        }
    )


def plugins(model: ModelDescription, reader: HeightReader) -> Plugins:
    has = Plugins.installed()
    return replace(
        has,
        models={"heights": model},
        readers={"heights": reader},
        grids={**has.grids, "heights": HeightGrid()},
    )


def made(
    tmp_path,
    reader: HeightReader,
    model: ModelDescription | None = None,
    branded: str = CL,
    recipe: str = "cloud",
) -> xr.Dataset:
    model = model or heights()
    found = plugins(model, reader)
    for name in ("cloud", "terrain"):
        (tmp_path / name).touch()
    runs = cast(Any, SimpleNamespace(years=(1850, 1850), months=(1, 12), input_directory=tmp_path))
    need = needs({branded: recipe}, model, found, branded)
    asked = compile_spec(found, need)
    files = find_files(runs, found, need)
    data = read_inputs(model, found, need, files)
    timing = check_time(found, need, data, asked)
    terms = level_terms(runs, model, found, need, files, asked)
    return finish_output(runs, found, need, data, asked, timing, terms).dataset


@pytest.fixture
def any_cells(monkeypatch):
    monkeypatch.setattr("mipwright.mips.cmip7.vocab.cells", lambda label: None)


def test_a_model_on_height_levels_needs_nothing_new_in_the_core(tmp_path, any_cells):
    reader = HeightReader()
    done = made(tmp_path, reader)
    assert reader.read_files == [["cloud"], ["terrain"]]  # each by itself
    assert done["lev"].values.tolist() == [250.0, 2750.0, 22500.0]
    assert done["lev"].attrs["formula_terms"] == "a: lev b: b orog: orog"
    assert done["lev"].attrs["positive"] == "up"
    assert done["orog"].dims == ("lat", "lon")  # no time
    assert done["cl"].isel(time=0, lat=0, lon=0).values.tolist() == [0.0, 1.0, 2.0]


CLT = "atmos.clt.tavg-u-hxy-u.mon.glb"


class FlatCloud(HeightReader):
    """Also has the cloud cover of the whole column, beside the variables on levels."""

    def read(self, files, variables, geometry):
        [v] = variables
        if v.name != "terrain":
            return super().read(files, variables, geometry)
        self.read_files.append([f.name for f in files])
        ds = canonical_data(months=12)
        return ds.assign(x=ds["x"].assign_attrs(units="%")).rename(x=v.name).chunk()


def test_the_field_may_be_in_the_same_stream(tmp_path, any_cells):
    reader = HeightReader()
    done = made(tmp_path, reader, heights(terrain_in="ml"))
    assert reader.read_files == [["cloud"], ["terrain"]]
    xr.testing.assert_identical(done, made(tmp_path, HeightReader()))


def test_an_output_without_levels_leaves_the_terms_of_its_stream_alone(tmp_path, any_cells):
    reader = FlatCloud()
    model = heights({"orog": "nobody"}, terrain_in="ml")  # not even looked at
    done = made(tmp_path, reader, model, CLT, "terrain")
    assert reader.read_files == [["terrain"]]
    assert done["clt"].dims == ("time", "lat", "lon")
    assert "lev" not in done.variables and "orog" not in done.variables


def test_a_variable_on_levels_doesnt_become_an_output_without(tmp_path, any_cells):
    with pytest.raises(MipwrightError, match="level"):
        made(tmp_path, HeightReader(), branded=CLT)


def test_a_field_with_levels_is_refused_also_if_the_model_doesnt_say_so(tmp_path, any_cells):
    class Deep(HeightReader):
        def read(self, files, variables, geometry):
            ds = super().read(files, variables, geometry)
            if "terrain" in ds:
                ds["terrain"] = ds["terrain"].expand_dims(level=3)
                names = [n for n in canonical.support(geometry.coords) if n.startswith("level_")]
                both = {n: geometry.coords[n].variable for n in ("level", *names)}
                ds = ds.assign_coords(level=both.pop("level")).assign(both)
            return ds

    with pytest.raises(MipwrightError, match="level term orog: terrain: has levels itself"):
        made(tmp_path, Deep(), heights(terrain_in="ml"))


def test_a_field_on_other_cells_is_refused(tmp_path, any_cells):
    with pytest.raises(MipwrightError, match="not on the output's times and cells") as err:
        made(tmp_path, HeightReader(shift=0.5))
    assert err.value.problems == ("lat: up to 0.5 degrees off the output's cells",)


def test_a_field_with_other_times_is_refused():
    result, term = canonical_data(), canonical_data()
    later = term.assign_coords(time=term["time"] + np.timedelta64(1, "D"))
    later = later.assign(time_bounds=term["time_bounds"] + np.timedelta64(1, "D"))
    with pytest.raises(MipwrightError, match="not on the output's times and cells") as err:
        _with_term(result, "x", later, CL)
    assert err.value.problems[0].startswith("time: step 1 is ")
    with pytest.raises(MipwrightError) as err:
        _with_term(result, "x", term.isel(time=slice(2)), CL)
    assert err.value.problems == ("time: 2, the output has 3",)


@pytest.mark.parametrize(
    ("terms", "problems"),
    [
        ({}, ("no recipe for orog; it belongs on the stream: level_terms: {orog: ...}",)),
        (
            {"orog": "terrain", "ps": "terrain"},
            ("ps: the output's levels have no such field",),
        ),
    ],
)
def test_the_stream_gives_the_fields_of_the_formula_and_no_others(terms, problems):
    model = heights(terms)
    found = plugins(model, HeightReader())
    with pytest.raises(MipwrightError, match="level_terms don't fit the formula") as err:
        compile_spec(found, needs({CL: "cloud"}, model, found, CL))
    assert err.value.problems == problems


def test_errors_in_a_term_s_recipe_name_the_term():
    model = heights({"orog": "mountains"})
    with pytest.raises(MipwrightError, match="level term orog: "):
        needs({CL: "cloud"}, model, plugins(model, HeightReader()), CL)
    model = heights({"orog": "cloud"})
    with pytest.raises(MipwrightError, match="level term orog: cloud: is on levels with a form"):
        needs({CL: "cloud"}, model, plugins(model, HeightReader()), CL)


def test_level_terms_are_a_mapping_of_recipes():
    with pytest.raises(MipwrightError) as err:
        heights(["terrain"])
    assert err.value.problems == ("streams.ml.level_terms: expected a recipe for each term",)


def test_another_recipe_for_a_term_is_another_fact():
    one, two = heights(), heights({"orog": "2 * terrain"})
    facts = [
        model_facts(m, needs({CL: "cloud"}, m, plugins(m, HeightReader()), CL)) for m in (one, two)
    ]
    assert facts[0] != facts[1]


def test_workbench_says_what_it_can_t_do(monkeypatch, tmp_path):
    model = heights()
    found = plugins(model, HeightReader())
    monkeypatch.setattr(Plugins, "installed", classmethod(lambda cls: found))
    with pytest.raises(MipwrightError, match="its levels need orog as well"):
        Workbench("heights", {CL: "cloud"}).read(CL, [tmp_path])


def test_the_reviews_see_what_a_level_term_is_made_from(tmp_path):
    """Both lists were empty, while the run took the terrain as it is."""

    class Unsaid(HeightReader):
        def read(self, files, variables, geometry):
            ds = super().read(files, variables, geometry)
            if "terrain" in ds:
                terrain = ds["terrain"].expand_dims(time=12).assign_attrs(units="1")
                ds = ds.assign(terrain=terrain)
            else:
                ds["cloud"].attrs["time_method"] = "mean"
            return ds

    model = heights()
    found = plugins(model, Unsaid())
    for name in ("cloud", "terrain"):
        (tmp_path / name).touch()
    [scale] = factor_review(model, {CL: "cloud"}, tmp_path, 1850, found)
    assert scale.startswith(f"{CL}: terrain: '1' names no scale")
    [method] = time_review(model, {CL: "cloud"}, tmp_path, 1850, found)
    assert method.startswith(f"{CL}: terrain: neither the file nor the model description")
