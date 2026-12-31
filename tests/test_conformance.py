"""The conformance kit: each reader check fails on the mistake it is for, and names it."""

from collections.abc import Callable, Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pytest
import xarray as xr

from mipwright.conformance import (
    READER_CHECKS,
    _fixes_sign,
    check_model,
    check_reader,
    definition_review,
    factor_review,
    failures,
    sign_review,
    time_review,
)
from mipwright.errors import MipwrightError
from mipwright.model import Geometry, ModelDescription, ModelVariable, Note
from mipwright.stages import Plugins

MODEL = ModelDescription.from_mapping(
    {
        "name": "toy",
        "calendar": "standard",
        "reader": "toy",
        "grids": {
            "g": {
                "provider": "in_file",
                "layout": "regular",
                "label": "gn",
                "nominal_resolution": "100 km",
            }
        },
        "streams": {
            "1m": {"grid": "g", "files": "t_{year}.nc", "frequency": "mon", "accumulated": "1h"}
        },
        "variables": {"t": {"streams": ["1m"]}},
    }
)


def monthly(year: int = 1990, months: int = 12) -> xr.Dataset:
    """A canonical, lazy dataset: monthly means with bounds, as a good reader returns it."""
    edges = pd.date_range(f"{year}-01-01", periods=months + 1, freq="MS").values
    bounds = np.stack([edges[:-1], edges[1:]], axis=1)
    ds = xr.Dataset(
        {
            "t": (
                ("time", "lat", "lon"),
                np.zeros((months, 2, 3)),
                {"units": "K", "accumulated": "1h"},
            ),
            "time_bounds": (("time", "bound"), bounds),
        },
        coords={
            "time": edges[:-1] + (edges[1:] - edges[:-1]) / 2,
            "lat": [-45.0, 45.0],
            "lon": [0.0, 120.0, 240.0],
        },
    )
    return ds.assign(t=ds["t"].chunk({"time": 1}))


class Toy:
    """A reader returning whatever ``make`` builds for the year of the first file."""

    name = "toy"

    def __init__(self, make: Callable[[int], xr.Dataset]) -> None:
        self.make = make

    def read(
        self, files: Sequence[Path], variables: Sequence[ModelVariable], geometry: Geometry
    ) -> xr.Dataset:
        return self.make(int(files[0].stem.split("_")[1]))


def run(tmp_path: Path, make: Callable[[int], xr.Dataset], years=(1990,), model=MODEL) -> list[str]:
    for year in years:
        (tmp_path / f"t_{year}.nc").touch()
    found = replace(Plugins.installed(), readers={"toy": Toy(make)})
    return failures(check_reader(model, tmp_path, years, found=found))


def sampled(method: str) -> ModelDescription:
    """MODEL with ``t``'s stream declared ``time_method: method``."""
    return replace(MODEL, streams={"1m": replace(MODEL.streams["1m"], time_method=method)})


def test_a_good_reader_passes_every_check(tmp_path):
    assert run(tmp_path, monthly, years=(1990, 1991)) == []


def test_missing_files_are_named_and_later_checks_dont_apply(tmp_path):
    found = replace(Plugins.installed(), readers={"toy": Toy(monthly)})
    results = check_reader(MODEL, tmp_path, [1990], found=found)
    assert failures(results) == [f"files_found: t 1990: missing {tmp_path / 't_1990.nc'}"]
    assert {r.name: r.status for r in results}["lazy"] == "na"
    assert [r.name for r in results] == list(READER_CHECKS)


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        (lambda ds: ds.load(), "lazy: t 1990: t is loaded into memory"),
        (
            lambda ds: ds.assign(t=ds["t"].assign_attrs(units="Kelvinish")),
            "units: t 1990: t: [model]",
        ),
        (
            lambda ds: ds.assign(t=ds["t"].assign_attrs(units_source="declared")),
            "units: t 1990: t: units from the declared without a units_note",
        ),
        (
            lambda ds: ds.assign(t=ds["t"].assign_attrs(accumulated=None)),
            "model_facts: t 1990: t: the description says accumulated '1h', the data has None",
        ),
        (
            lambda ds: ds.isel(time=[0, 2, 1]),
            "time_order: t 1990: time stamps don't strictly increase",
        ),
        (lambda ds: ds.isel(time=[0, 2]), "time_bounds: t 1990: gap or overlap between step 0"),
        (lambda ds: ds.assign_coords(lat=[-100.0, 100.0]), "coordinates: t 1990: lat spans -100"),
        (
            lambda ds: ds.assign_coords(lat=np.radians(ds["lat"]), lon=np.radians(ds["lon"])),
            "canonical: t 1990: lat spans -0.785 to 0.785 and lon 0 to 4.19: radians?",
        ),
        (lambda ds: ds.rename(lat="latitude"), "canonical: t 1990: dimension 'latitude'"),
    ],
)
def test_each_check_catches_its_mistake(tmp_path, change, expected):
    lines = run(tmp_path, lambda year: change(monthly(year)))
    assert any(line.startswith(expected) for line in lines), lines


def test_a_year_short_of_december_is_not_covered(tmp_path):
    lines = run(tmp_path, lambda year: monthly(year, months=11))
    assert lines == ["year_covered: t 1990: ends 1990-12-01, before 1991-01-01"]


def test_data_without_a_time_step_covers_no_year(tmp_path):
    lines = run(tmp_path, lambda year: monthly(year).isel(time=slice(0)))
    assert lines == ["year_covered: t 1990: no time steps"]


def test_units_said_to_be_the_files_need_no_note(tmp_path):
    def said(source):
        def make(year):
            ds = monthly(year)
            ds["t"].attrs["units_source"] = source
            return ds

        return make

    assert run(tmp_path, said("file")) == []
    [line] = run(tmp_path, said("declared"))
    assert "units from the declared without a units_note" in line


def test_a_time_outside_its_bounds(tmp_path):
    def late(year: int) -> xr.Dataset:
        ds = monthly(year)
        return ds.assign_coords(time=ds["time_bounds"].values[:, 1] + np.timedelta64(1, "D"))

    lines = run(tmp_path, late)
    assert lines[0].startswith("time_bounds: t 1990: step 0 (1990-02-02) is outside its bounds")


def test_without_bounds_every_step_needs_a_stamp(tmp_path):
    lines = run(
        tmp_path,
        lambda year: monthly(year).drop_vars("time_bounds").isel(time=slice(0, 10)),
        model=sampled("point"),
    )
    assert lines == [
        "year_covered: t 1990: ends 1990-10-16T12:00, more than one step before 1991-01-01"
    ]


def test_means_need_bounds_and_instantaneous_values_have_none(tmp_path):
    unbounded = run(tmp_path, lambda year: monthly(year).drop_vars("time_bounds"))
    assert unbounded == [
        "time_bounds: t 1990: sampled over intervals but has no time bounds; the reader must give "
        "them (or the description say time_method point)"
    ]
    bounded = run(tmp_path, monthly, model=sampled("point"))
    assert bounded == ["time_bounds: t 1990: instantaneous (time_method point) but has time bounds"]


def test_a_time_method_the_file_says_must_agree_with_the_description(tmp_path):
    def says(year: int) -> xr.Dataset:
        ds = monthly(year)
        return ds.assign(t=ds["t"].assign_attrs(time_method="maximum"))

    assert run(tmp_path, says, model=sampled("maximum")) == []
    assert run(tmp_path, says, model=sampled("mean")) == [
        "model_facts: t 1990: t: the description says time_method 'mean', the file 'maximum'"
    ]


def test_a_calendar_the_file_says_must_agree_with_the_description(tmp_path):
    def noleap(year: int) -> xr.Dataset:
        ds = monthly(year)
        ds["time"].encoding["calendar"] = "noleap"
        return ds

    assert run(tmp_path, noleap, model=replace(MODEL, calendar="365_day")) == []
    assert run(tmp_path, noleap) == [
        "model_facts: t 1990: the model description says calendar 'standard', the files 'noleap'"
    ]


def test_check_model_names_what_is_not_registered():
    model = replace(MODEL, reader="nope")
    results = check_model(model, {"atmos.tas.tavg-h2m-hxy-u.mon.glb": "t", "x.y": "t"})
    lines = failures(results)
    assert lines[0].startswith("reader_registered: no reader 'nope' registered")
    assert any(line.startswith("recipes: x.y:") for line in lines)


def test_check_model_wants_a_grid_provider_with_its_own_name():
    class Other:
        name = "other"

        def geometry(self, grid, sample):
            raise NotImplementedError

    for provider, said in ((Other(), "a Other named 'other'"), (object(), "a object named None")):
        grids: dict[str, Any] = {"in_file": provider}
        lines = failures(check_model(MODEL, {}, replace(Plugins.installed(), grids=grids)))
        assert f"grid_providers_registered: grid g: provider 'in_file' is {said}; " in "".join(
            lines
        )


def test_a_note_for_an_output_without_a_recipe_is_found():
    tas = "atmos.tas.tavg-h2m-hxy-u.mon.glb"
    note = Note("x", "y")
    model = replace(MODEL, notes={tas: note, tas.replace("glb", "gbl"): note})
    lines = failures(check_model(model, {tas: "t"}))
    assert [n for n in lines if n.startswith("notes")] == [
        "notes: atmos.tas.tavg-h2m-hxy-u.mon.gbl: no recipe for it"
    ]


# definition_review: every recipe beside CMIP's description


def definitions(recipes: dict[str, str]) -> list[str]:
    found = replace(Plugins.installed(), readers={"toy": Toy(monthly)})
    return definition_review(MODEL, recipes, found=found)


def test_outputs_with_the_same_words_and_recipe_share_an_entry():
    recipes = {
        "atmos.tas.tmaxavg-h2m-hxy-u.mon.glb": "time_mean(t)",
        "atmos.tas.tmaxavg-h2m-hxy-u.mon.30S-90S": "time_mean(t)",
        "atmos.tas.tavg-h2m-hxy-u.mon.glb": "t",
        "atmos.ts.tavg-u-hxy-u.mon.glb": "t",
    }
    tas, ts = definitions(recipes)
    assert tas.splitlines() == [
        "atmos.tas",
        "  tavg-h2m-hxy-u.mon.glb",
        "    CMIP    Near-Surface Air Temperature: near-surface (usually, 2 meter) air",
        "            temperature",
        "    recipe  t",
        "  tmaxavg-h2m-hxy-u.mon.30S-90S, tmaxavg-h2m-hxy-u.mon.glb",
        "    CMIP    Daily Maximum Near-Surface Air Temperature: monthly mean of the",
        "            daily-maximum near-surface air temperature.",
        "    recipe  time_mean(t)",
    ]
    assert ts.startswith("atmos.ts\n")


def test_outputs_with_the_same_words_but_another_recipe_are_apart():
    recipes = {
        "atmos.tas.tmaxavg-h2m-hxy-u.mon.glb": "time_mean(t)",
        "atmos.tas.tmaxavg-h2m-hxy-u.mon.30S-90S": "t",
    }
    (tas,) = definitions(recipes)
    assert tas.count("    recipe  ") == 2


def test_an_output_cmip_does_not_describe_stays_on_the_list(monkeypatch):
    monkeypatch.setattr("mipwright.mips.cmip7.tables.description", lambda compound: None)
    (tas,) = definitions({"atmos.tas.tavg-h2m-hxy-u.mon.glb": "t"})
    assert "Near-Surface Air Temperature: (CMIP has no description)" in tas


def test_the_note_is_between_the_description_and_the_recipe():
    """An output with a note doesn't share an entry with one that has none."""
    glb, south = (f"atmos.tas.tavg-h2m-hxy-u.mon.{region}" for region in ("glb", "30S-90S"))
    found = replace(Plugins.installed(), readers={"toy": Toy(monthly)})
    model = replace(MODEL, notes={glb: Note("Over ice too.", "y")})
    (tas,) = definition_review(model, {glb: "t", south: "t"}, found=found)
    assert "    note    Over ice too.\n    recipe  t" in tas
    assert tas.count("    CMIP") == 2 and tas.count("    note") == 1


def test_a_recipe_that_does_not_compile_is_left_to_check_model():
    recipes = {"x.y": "t", "atmos.tas.tavg-h2m-hxy-u.mon.glb": "nope"}
    (ts,) = definitions(recipes | {"atmos.ts.tavg-u-hxy-u.mon.glb": "t"})
    assert ts.startswith("atmos.ts\n")


def test_the_same_words_spaced_differently_are_the_same(monkeypatch):
    spaced = {"glb": "a mean.  Of t", "30S-90S": "a mean. Of t"}
    monkeypatch.setattr(
        "mipwright.mips.cmip7.tables.description", lambda compound: spaced[compound.split(".")[-1]]
    )
    name = "atmos.tas.tavg-h2m-hxy-u.mon"
    (tas,) = definitions({f"{name}.glb": "t", f"{name}.30S-90S": "t"})
    assert tas.count("    CMIP    Near-Surface Air Temperature: a mean. Of t") == 1


# sign_review: the outputs whose sign CMIP fixes


def test_signs_from_the_table_and_from_the_name():
    found = replace(Plugins.installed(), readers={"toy": Toy(monthly)})
    recipes = {
        "atmos.hfss.tavg-u-hxy-u.mon.glb": "-t",
        "atmos.pr.tavg-u-hxy-u.mon.glb": "t",
        "atmos.tas.tavg-h2m-hxy-u.mon.glb": "t",
        "ocean.friver.tavg-u-hxy-sea.mon.glb": "t",
        "ocean.mlotstsq.tavg-u-hxy-sea.mon.glb": "t * t",
    }
    assert sign_review(MODEL, recipes, found=found) == [
        "atmos.hfss.tavg-u-hxy-u.mon.glb: positive up: -t",
        "atmos.pr.tavg-u-hxy-u.mon.glb: precipitation_flux: t",
        "ocean.friver.tavg-u-hxy-sea.mon.glb: water_flux_into_sea_water_from_rivers: t",
    ]


@pytest.mark.parametrize(
    ("name", "fixed"),
    [
        ("sea_water_x_velocity", True),
        ("sea_surface_wave_from_direction", True),
        ("tendency_of_sea_ice_amount_due_to_basal_melting", True),
        ("sea_floor_depth_below_geoid", True),
        ("root_depth", True),
        (
            "integral_wrt_depth_of_sea_water_practical_salinity_expressed_as_salt_mass_content",
            False,
        ),
        ("atmosphere_optical_thickness_due_to_convective_cloud", False),
        ("square_of_sea_surface_height_above_geoid", False),
        (None, False),
    ],
)
def test_which_names_fix_a_sign(name, fixed):
    assert _fixes_sign(name) is fixed


# factor_review: dimensionless inputs whose scale is only assumed

TAS = {"atmos.tas.tavg-h2m-hxy-u.mon.glb": "t"}


def review(tmp_path: Path, units: str, model: ModelDescription = MODEL, **attrs) -> list[str]:
    (tmp_path / "t_1990.nc").touch()
    make = lambda year: (ds := monthly(year)).assign(t=ds["t"].assign_attrs(units=units, **attrs))  # noqa: E731
    found = replace(Plugins.installed(), readers={"toy": Toy(make)})
    return factor_review(model, TAS, tmp_path, 1990, found=found)


def test_a_bare_one_from_the_file_is_listed_with_its_recipe(tmp_path):
    assert review(tmp_path, "1") == [
        "atmos.tas.tavg-h2m-hxy-u.mon.glb: t: '1' names no scale; read as a plain fraction: t"
    ]


def test_units_that_name_a_scale_are_not_listed(tmp_path):
    assert review(tmp_path, "g kg-1") == []
    assert review(tmp_path, "K") == []


def test_a_refinement_in_the_description_takes_it_off_the_list(tmp_path):
    assert review(tmp_path, "g kg-1", units_source="refined", units_note="file says '1'") == []


def test_inputs_that_cant_be_read_are_left_to_check_reader(tmp_path):
    found = replace(Plugins.installed(), readers={"toy": Toy(monthly)})
    assert factor_review(MODEL, TAS, tmp_path, 1990, found=found) == []


# time_review: inputs whose time method is only assumed


def timed(tmp_path: Path, model: ModelDescription = MODEL, **attrs) -> list[str]:
    (tmp_path / "t_1990.nc").touch()
    make = lambda year: (ds := monthly(year)).assign(t=ds["t"].assign_attrs(**attrs))  # noqa: E731
    found = replace(Plugins.installed(), readers={"toy": Toy(make)})
    return time_review(model, TAS, tmp_path, 1990, found=found)


def test_a_method_nobody_states_is_listed_with_its_recipe(tmp_path):
    assert timed(tmp_path) == [
        "atmos.tas.tavg-h2m-hxy-u.mon.glb: t: neither the file nor the model description says "
        "how it was sampled; read as 'mean': t"
    ]


def test_a_method_from_the_file_or_the_description_is_not_listed(tmp_path):
    assert timed(tmp_path, time_method="mean") == []
    assert timed(tmp_path, model=sampled("mean")) == []


def test_a_reader_that_crashes_is_a_result_not_an_exception(tmp_path):
    def crash(year):
        raise KeyError("lat")

    [failure] = run(tmp_path, crash)
    assert failure.startswith("read: t 1990: [plugin] unexpected KeyError: 'lat'")


def stamped(times):
    """A reader's snapshots at ``times``."""
    ds = monthly(1990).drop_vars("time_bounds").isel(time=[0] * len(times))
    return lambda year: ds.assign_coords(time=np.array(times, "datetime64[ns]"))


def snapshots(frequency: str) -> ModelDescription:
    stream = replace(MODEL.streams["1m"], time_method="point", frequency=frequency)
    return replace(MODEL, streams={"1m": stream})


@pytest.mark.parametrize("stamp", ["1990-01-01", "1990-07-01", "1991-01-01"])
def test_a_yearly_snapshot_covers_its_year(tmp_path, stamp):
    """Every frequency had to have a stamp in all twelve months."""
    assert run(tmp_path, stamped([stamp]), model=snapshots("yr")) == []


def test_monthly_snapshots_at_the_end_of_the_month_cover_the_year(tmp_path):
    ends = pd.date_range("1990-02-01", "1991-01-01", freq="MS").values
    assert run(tmp_path, stamped(ends), model=snapshots("mon")) == []


def test_a_missing_day_without_bounds_is_found(tmp_path):
    days = np.delete(pd.date_range("1990-01-01", "1990-12-31", freq="D").values, 100)
    assert run(tmp_path, stamped(days), model=snapshots("day")) == [
        "year_covered: t 1990: no stamp between 1990-04-10 and 1990-04-12, more than one step apart"
    ]


def test_data_without_a_horizontal_dimension_is_not_the_grids(tmp_path):
    lines = run(tmp_path, lambda year: monthly(year).isel(lat=0, lon=0, drop=True))
    assert lines == ["canonical: t 1990: no horizontal dimension, the grid's layout is regular"]


def test_one_number_for_a_region_has_no_cells(tmp_path):
    number = replace(MODEL.variables["t"], one_number_for="glb")
    model = replace(MODEL, variables={"t": number})
    alone = lambda year: monthly(year).isel(lat=0, lon=0, drop=True)  # noqa: E731
    assert run(tmp_path, alone, model=model) == []
    lines = run(tmp_path, monthly, model=model)
    assert lines == ["canonical: t 1990: layout regular, but one_number_for says glb"]


@pytest.mark.parametrize("region", [None, "glb"])
def test_latitudes_alone_are_not_what_a_reader_gives(tmp_path, region):
    """Only a recipe's result can be a value for each latitude. A zonal mean passed as one number
    for a region."""
    variable = replace(MODEL.variables["t"], one_number_for=region)
    model = replace(MODEL, variables={"t": variable})
    lines = run(tmp_path, lambda year: monthly(year).isel(lon=0, drop=True), model=model)
    assert lines == [
        "canonical: t 1990: dimension lat without lon; only a recipe can make values for latitudes"
    ]


def test_time_bounds_the_wrong_way_round_are_a_result_not_an_exception(tmp_path):
    found = run(tmp_path, lambda y: monthly(y).transpose("bound", ...))
    assert any(f.startswith("canonical: t 1990: time_bounds has dimensions") for f in found)
    assert any(f.startswith("time_bounds: t 1990: dimensions ('bound', 'time')") for f in found)


def test_data_the_checks_cant_read_is_a_result_not_an_exception(tmp_path):
    found = run(tmp_path, lambda y: "not a dataset")  # ty: ignore[invalid-argument-type]
    assert [f.split(":")[0] for f in found] == ["canonical"]
    assert "the checks stopped" in found[0]


def statuses(tmp_path: Path, make: Callable[[int], xr.Dataset]) -> dict[str, str]:
    (tmp_path / "t_1990.nc").touch()
    found = replace(Plugins.installed(), readers={"toy": Toy(make)})
    return {r.name: r.status for r in check_reader(MODEL, tmp_path, [1990], found=found)}


def test_a_check_that_did_not_run_does_not_pass(tmp_path):
    def turned(year):
        return monthly(year, months=11).transpose("bound", ...)

    def unsorted(year):
        return turned(year).isel(time=[1, 0, *range(2, 11)])

    assert statuses(tmp_path, turned)["time_order"] == "pass"
    assert statuses(tmp_path, turned)["year_covered"] == "na"
    assert statuses(tmp_path, unsorted)["time_order"] == "fail"
    stopped = statuses(tmp_path, lambda y: "not a dataset")  # ty: ignore[invalid-argument-type]
    assert [n for n, s in stopped.items() if s == "pass"] == ["files_found", "read"]
    assert [n for n, s in stopped.items() if s == "fail"] == ["canonical"]


def test_a_review_leaves_out_an_input_whatever_its_reader_raises(tmp_path):
    def crash(year):
        raise ValueError("a mistake in the reader")

    (tmp_path / "t_1990.nc").touch()
    found = replace(Plugins.installed(), readers={"toy": Toy(crash)})
    assert factor_review(MODEL, TAS, tmp_path, 1990, found=found) == []


def test_a_reader_that_is_not_registered_is_named(tmp_path):
    model = replace(MODEL, reader="nope")
    for call in (
        lambda: check_reader(model, tmp_path, [1990]),
        lambda: factor_review(model, TAS, tmp_path, 1990),
    ):
        with pytest.raises(MipwrightError, match="no reader 'nope' registered") as err:
            call()
        assert err.value.layer == "plugin"
