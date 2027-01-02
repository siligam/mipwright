import pickle
from dataclasses import replace
from pathlib import Path
from typing import Any, cast

import pytest
import xarray as xr

from mipwright.errors import MipwrightError
from mipwright.model import Fill, ModelDescription, Note, same_in_every_file

FESOM: dict[str, Any] = {
    "name": "awiesm3-recom",
    "calendar": "proleptic_gregorian",
    "reader": "fesom",
    "grids": {
        "core2": {
            "provider": "fesom_mesh",
            "layout": "unstructured",
            "label": "gn",
            "nominal_resolution": "100 km",
            "path": "mesh",
            "levels": {"olevel": "depth_coord"},
        }
    },
    "streams": {
        "mon": {"grid": "core2", "files": "{variable}.fesom.{year}.nc", "frequency": "mon"},
    },
    "variables": {
        "chl": {"streams": ["mon"], "level_kind": "depth"},
        "fgco2": {"streams": ["mon"], "variable": "CO2f", "units": "mmol m-2 d-1"},
    },
}

DAILY = {
    **FESOM,
    "streams": {
        **FESOM["streams"],
        "day": {
            "grid": "core2",
            "files": "{variable}_day.fesom.{year}.nc",
            "frequency": "day",
            "time_method": "mean",
        },
    },
    "variables": {"NPPn": {"streams": ["mon", "day"]}, "chl": {"streams": ["mon"]}},
}


def problems(data: dict[str, Any]) -> tuple[str, ...]:
    with pytest.raises(MipwrightError) as err:
        ModelDescription.from_mapping(data)
    assert err.value.layer == "model"
    return err.value.problems


def test_a_model_is_data():
    model = ModelDescription.from_mapping(FESOM)
    assert sorted(model.variables) == ["chl", "fgco2"]
    assert model.variables["chl"].level_kind == "depth"
    assert model.streams["mon"].frequency == "mon"
    assert model.grids["core2"].path == "mesh"
    assert dict(model.grids["core2"].levels) == {"olevel": "depth_coord"}


def test_a_variable_in_a_stream_has_the_facts_of_both():
    fgco2 = ModelDescription.from_mapping(FESOM).resolve("fgco2", "mon")
    assert (fgco2.name, fgco2.in_file, fgco2.files) == ("fgco2", "CO2f", "CO2f.fesom.{year}.nc")
    assert (fgco2.grid, fgco2.units, fgco2.stream, fgco2.frequency) == (
        "core2",
        "mmol m-2 d-1",
        "mon",
        "mon",
    )


def test_one_stream_serves_every_output():
    model = ModelDescription.from_mapping(FESOM)
    assert model.choose_stream("chl", "day") == ("mon", "its only stream")


def test_the_output_frequency_chooses_among_streams():
    model = ModelDescription.from_mapping(DAILY)
    day = model.resolve("NPPn", "day")
    assert (day.stream, day.files, day.time_method) == ("day", "NPPn_day.fesom.{year}.nc", "mean")
    assert model.choose_stream("NPPn", "mon") == ("mon", "the output's frequency")


def test_a_recipe_names_the_stream_where_the_frequency_cant_choose():
    model = ModelDescription.from_mapping(DAILY)
    assert model.inputs() == ["NPPn", "NPPn@day", "NPPn@mon", "chl", "chl@mon"]
    named = model.resolve("NPPn@day", "mon")
    assert (named.name, named.in_file, named.stream) == ("NPPn@day", "NPPn", "day")
    assert model.choose_stream("NPPn@day", "mon")[1] == "named in the recipe"
    with pytest.raises(MipwrightError, match=r"none at the output's frequency yr.*`NPPn@mon`"):
        model.choose_stream("NPPn", "yr")
    with pytest.raises(MipwrightError, match=r"NPPn is not in stream 'week'"):
        model.choose_stream("NPPn@week", "mon")


def test_readable_lists_each_variable_in_each_stream():
    readable = ModelDescription.from_mapping(DAILY).readable()
    assert sorted(readable) == ["NPPn@day", "NPPn@mon", "chl"]
    assert readable["NPPn@mon"].files == "NPPn.fesom.{year}.nc"


def test_a_fact_in_the_wrong_place_is_refused_and_placed():
    bad = {
        **FESOM,
        "streams": {"mon": {**FESOM["streams"]["mon"], "units": "K"}},
        "variables": {"chl": {"streams": ["mon"], "grid": "core2", "time_method": "mean"}},
    }
    assert problems(bad) == (
        "streams.mon.units: a variable fact; it belongs on each variable in the stream",
        "variables.chl.grid: a stream fact; it belongs on the variable's stream",
        "variables.chl.time_method: a stream fact; it belongs on the variable's stream",
    )


def test_streams_are_checked():
    bad = {
        **FESOM,
        "streams": {
            "mon": {"grid": "core3", "files": "x", "frequency": "monthly", "time_method": "avg"},
        },
        "variables": {"chl": {"streams": ["mon", "week"]}, "no3": {"streams": []}},
    }
    assert problems(bad) == (
        "streams.mon.frequency: 'monthly', one of 1hr, 3hr, 6hr, day, mon, yr, dec",
        "streams.mon.time_method: 'avg', one of mean, point, maximum, minimum, sum",
        "streams.mon.grid: 'core3' is not in grids (grids: core2)",
        "variables.chl.streams: 'week' not in streams (streams: mon)",
        "variables.no3.streams: expected a list of stream names",
    )


def test_the_categories_of_a_stream_reach_its_variables():
    names = {"crp": "crops", "pst": "pastures"}
    data = {**FESOM, "streams": {"mon": {**FESOM["streams"]["mon"], "categories": names}}}
    assert dict(ModelDescription.from_mapping(data).resolve("chl", "mon").categories) == names
    assert not ModelDescription.from_mapping(FESOM).resolve("chl", "mon").categories


def test_a_variable_can_be_the_key_of_a_cache_and_go_to_another_process():
    names = {"crp": "crops", "pst": "pastures"}
    stream = {**FESOM["streams"]["mon"], "categories": names, "level_terms": {"ps": "chl"}}
    model = ModelDescription.from_mapping({**FESOM, "streams": {"mon": stream}})
    chl, again = model.resolve("chl", "mon"), model.resolve("chl", "mon")
    assert chl == again and {chl: 1}[again] == 1
    assert pickle.loads(pickle.dumps(chl)) == chl
    assert replace(chl, categories={}) != chl
    # the order of the description is kept: a reader may go by it
    assert list(chl.categories) == ["crp", "pst"]


@pytest.mark.parametrize(
    ("categories", "said"),
    [
        (["crops"], ": expected a mapping of the model's names to CMIP's"),
        ({}, ": expected a mapping of the model's names to CMIP's"),
        ({"NO": None}, ".NO: expected two names, got 'NO' and None; put them in quotes"),
        ({"crp": "crops", "pst": "crops"}, ": 'crops' is there twice"),
    ],
)
def test_categories_are_two_names_each(categories, said):
    bad = {**FESOM, "streams": {"mon": {**FESOM["streams"]["mon"], "categories": categories}}}
    assert problems(bad) == (f"streams.mon.categories{said}",)


def test_two_variables_of_one_name_in_one_stream_are_refused():
    bad = {
        **FESOM,
        "variables": {"chl": {"streams": ["mon"]}, "x": {"streams": ["mon"], "variable": "chl"}},
    }
    assert problems(bad) == ("streams.mon: chl, x are all 'chl' in its files",)


def test_grid_levels_must_map_names_to_names():
    grid = {
        "provider": "fesom_mesh",
        "layout": "unstructured",
        "label": "gn",
        "nominal_resolution": "100 km",
        "levels": ["olevel"],
    }
    assert problems({**FESOM, "grids": {"core2": grid}}) == (
        "grids.core2.levels: expected a mapping of names to names",
    )


def test_grid_fields_are_recipe_inputs():
    grids = {"core2": {**FESOM["grids"]["core2"], "fields": ["cell_area", "level_area"]}}
    model = ModelDescription.from_mapping({**FESOM, "grids": grids})
    assert model.grids["core2"].fields == ("cell_area", "level_area")
    names = ["cell_area", "chl", "chl@mon", "fgco2", "fgco2@mon", "level_area"]
    assert model.inputs() == names
    assert model.field_grid("cell_area") is model.grids["core2"]
    assert model.field_grid("chl") is None


def test_a_field_name_must_say_one_thing():
    core2 = {**FESOM["grids"]["core2"], "fields": ["cell_area", "chl"]}
    grids = {"core2": core2, "core3": {**core2, "fields": ["cell_area"]}}
    assert problems({**FESOM, "grids": grids}) == (
        "grids.core2, core3.fields: 'cell_area' is on 2 grids; recipes can't tell which",
        "variables.chl: also a field of grid 'core2'; recipes can't tell which",
    )


def test_every_problem_at_once():
    bad = {
        **FESOM,
        "grids": {
            "core2": {
                "provider": "fesom_mesh",
                "layout": "triangles",
                "label": "gn",
                "nominal_resolution": "100 km",
            }
        },
        "variables": {"chl": {"stream": ["mon"]}, "no3": "oops"},
    }
    assert list(problems(bad)) == [
        "grids.core2.layout: 'triangles', one of ('regular', 'unstructured')",
        "variables.no3: expected a mapping",
        "variables.chl.streams: missing",
        "variables.chl.stream: unknown key"
        " (known: at_end_of_step, level_kind, mask, missing_at_floor, missing_means,"
        " one_number_for, outside, streams, units, units_correction, variable)",
    ]


def test_one_number_is_for_a_region_of_cmip7():
    number = {**FESOM, "variables": {"ice": {"streams": ["mon"], "one_number_for": "nh"}}}
    assert ModelDescription.from_mapping(number).resolve("ice", "mon").one_number_for == "nh"
    number["variables"]["ice"]["one_number_for"] = "north"
    assert problems(number) == (
        "variables.ice.one_number_for: 'north', one of glb, 30S-90S, nh, sh, ata, grl",
    )


def test_the_name_in_the_file_may_differ_from_the_key():
    model = ModelDescription.from_mapping(FESOM)
    assert model.variables["fgco2"].in_file == "CO2f"
    assert model.variables["chl"].in_file == "chl"
    bad = {**FESOM, "variables": {"x": {"streams": ["mon"], "variable": ""}}}
    assert problems(bad) == ("variables.x.variable: expected a non-empty string",)


def test_descriptions_are_frozen():
    model = ModelDescription.from_mapping(FESOM)
    with pytest.raises(TypeError):
        model.variables["x"] = model.variables["chl"]  # ty: ignore[invalid-assignment]


def test_from_yaml(tmp_path):
    path = tmp_path / "model.yaml"
    path.write_text("name: m\ncalendar: standard\nreader: r\nvariables: {}\n")
    assert ModelDescription.from_yaml(path).name == "m"


def test_from_yaml_names_the_file_on_errors(tmp_path):
    path = tmp_path / "model.yaml"
    path.write_text("- just\n- a list\n")
    with pytest.raises(
        MipwrightError, match=r"\[model\] .*model.yaml: expected a mapping at the top"
    ):
        ModelDescription.from_yaml(path)


def test_a_name_that_is_there_twice_is_listed_with_the_other_problems(tmp_path):
    path = tmp_path / "model.yaml"
    path.write_text(
        "name: m\ncalendar: standard\nreadr: r\nvariables:\n"
        "  sst: {streams: [mon]}\n  sst: {streams: [day], streams: [mon]}\n"
    )
    with pytest.raises(MipwrightError) as err:
        ModelDescription.from_yaml(path)
    assert err.value.problems[:2] == (
        "variables.sst: there 2 times, on lines 5 and 6",
        "variables.sst.streams: there 2 times, on lines 6 and 6",
    )
    assert any(p.startswith("readr: unknown key") for p in err.value.problems)


DIC_FIX = {"found": "[mmol/m3]", "units": "mmol m-3", "reason": "REcoM puts units in brackets"}


def test_a_units_correction_is_a_reviewed_fact():
    data = {**FESOM, "variables": {"DIC": {"streams": ["mon"], "units_correction": DIC_FIX}}}
    fix = ModelDescription.from_mapping(data).resolve("DIC", "mon").units_correction
    assert fix is not None
    assert (fix.found, fix.units, fix.reason) == (
        "[mmol/m3]",
        "mmol m-3",
        "REcoM puts units in brackets",
    )


def test_a_units_correction_needs_all_three_parts():
    fix = {"found": "[mmol/m3]", "units": ""}
    data = {**FESOM, "variables": {"DIC": {"streams": ["mon"], "units_correction": fix}}}
    assert problems(data) == (
        "variables.DIC.units_correction.reason: missing",
        "variables.DIC.units_correction.units: expected a non-empty string",
    )


def test_missing_means_needs_a_number_and_a_reason():
    ok = {"streams": ["mon"], "missing_means": {"value": 0, "reason": "ice-free"}}
    model = ModelDescription.from_mapping({**FESOM, "variables": {"a_ice": ok}})
    assert model.variables["a_ice"].missing_means == Fill(0.0, "ice-free")
    bad = {"streams": ["mon"], "missing_means": {"value": "zero", "reason": " "}}
    assert problems({**FESOM, "variables": {"a_ice": bad}}) == (
        "variables.a_ice.missing_means.value: expected a number, got 'zero'",
        "variables.a_ice.missing_means.reason: expected a non-empty string",
    )


def test_missing_at_floor_needs_a_reason_and_depth_levels():
    floor = {"streams": ["mon"], "missing_at_floor": {"reason": "the model writes 0\n there"}}
    good = {**floor, "level_kind": "depth"}
    model = ModelDescription.from_mapping({**FESOM, "variables": {"expC": good}})
    assert model.resolve("expC", "mon").missing_at_floor == "the model writes 0 there"
    assert problems({**FESOM, "variables": {"expC": floor}}) == (
        "variables.expC.missing_at_floor: needs level_kind: depth",
    )
    for wrong, said in (
        ("yes", "missing_at_floor: expected a mapping with reason"),
        ({}, "missing_at_floor.reason: missing"),
        ({"reason": " "}, "missing_at_floor.reason: expected a non-empty string"),
    ):
        bad = {**good, "missing_at_floor": wrong}
        assert problems({**FESOM, "variables": {"expC": bad}}) == (f"variables.expC.{said}",)
    both = {**good, "missing_means": {"value": 0, "reason": "none"}}
    assert problems({**FESOM, "variables": {"expC": both}}) == (
        "variables.expC.missing_at_floor: missing_means would fill the floor in again",
    )


def test_at_end_of_step_needs_a_reason_and_steps_of_hours():
    stream = {**FESOM["streams"]["mon"], "frequency": "3hr"}
    hours = {**FESOM, "streams": {**FESOM["streams"], "hours": stream}}
    fact = {"streams": ["hours"], "at_end_of_step": {"reason": "CMIP7 wants it so"}}
    model = ModelDescription.from_mapping({**hours, "variables": {"high": fact}})
    assert model.resolve("high", "3hr").at_end_of_step == "CMIP7 wants it so"
    assert problems({**hours, "variables": {"high": {**fact, "streams": ["mon"]}}}) == (
        "variables.high.at_end_of_step: only for steps of some hours, and stream mon is mon",
    )
    assert problems({**hours, "variables": {"high": {**fact, "at_end_of_step": {}}}}) == (
        "variables.high.at_end_of_step.reason: missing",
    )


def test_facts_that_yaml_reads_as_numbers_are_reported():
    """``units: 1`` without quotes ended in an AttributeError when the file was read."""
    data = {
        **FESOM,
        "streams": {"mon": {**FESOM["streams"]["mon"], "accumulated": 1}},
        "variables": {"a_ice": {"streams": ["mon"], "units": 1, "level_kind": None}},
    }
    assert problems(data) == (
        "streams.mon.accumulated: expected text, got 1, which YAML reads as no text; "
        "put it in quotes",
        "variables.a_ice.units: expected text, got 1, which YAML reads as no text; "
        "put it in quotes",
        "variables.a_ice.level_kind: expected text, got nothing; put it in quotes",
    )


def test_a_name_yaml_reads_as_false_is_reported():
    data = {**FESOM, "variables": {**FESOM["variables"], False: {"streams": ["mon"]}}}
    assert problems(data) == (
        "variables: the name False is not text; put it in quotes (YAML reads NO and ON as false "
        "and true)",
    )
    assert problems(cast(Any, {**FESOM, False: 1}))[0].startswith("False: unknown key")


@pytest.mark.parametrize("fields", [None, "cell_area", [1]])
def test_grid_fields_must_be_a_list_of_names(fields):
    grid = {**FESOM["grids"]["core2"], "fields": fields}
    data = {**FESOM, "grids": {"core2": grid}}
    assert problems(data) == ("grids.core2.fields: expected a list of names",)


def test_a_grid_without_a_label_but_with_a_path_is_reported():
    grid = {k: v for k, v in FESOM["grids"]["core2"].items() if k != "label"}
    assert problems({**FESOM, "grids": {"core2": grid}}) == ("grids.core2.label: missing",)


def test_a_duration_or_level_kind_that_doesnt_exist_is_the_descriptions_problem():
    """They loaded, and failed later as a recipe's or a reader's mistake."""
    mon = {**FESOM["streams"]["mon"], "accumulated": "1hr"}
    chl = {**FESOM["variables"]["chl"], "level_kind": "presure"}
    data = {**FESOM, "streams": {"mon": mon}, "variables": {"chl": chl}}
    duration, kind = problems(data)
    assert duration.startswith("streams.mon.accumulated: duration '1hr' not understood")
    assert kind == (
        "variables.chl.level_kind: 'presure', one of pressure, depth, height, model, sigma2"
    )
    mon = {**FESOM["streams"]["mon"], "time_step": "15 minutes"}
    (step,) = problems({**FESOM, "streams": {"mon": mon}})
    assert step.startswith("streams.mon.time_step: duration '15 minutes' not understood")


def test_units_nobody_can_read_are_the_descriptions_problem():
    """They loaded, and failed only when a file was read."""
    right = {"found": "mg", "units": "[mg/m3]", "reason": "why"}
    chl = {**FESOM["variables"]["chl"], "units": "no_such_unit", "units_correction": right}
    unit, corrected = problems({**FESOM, "variables": {"chl": chl}})
    assert unit.startswith("variables.chl.units: units 'no_such_unit'")
    assert corrected.startswith("variables.chl.units_correction.units: units '[mg/m3]' are not CF")


# files of several years


def piece(units="W m-2", method="mean", lat=(0.0, 1.0)):
    attrs = {"units": units} | ({"time_method": method} if method else {})
    return xr.Dataset({"rsds": ("cell", [1.0, 2.0], attrs)}, coords={"lat": ("cell", list(lat))})


def years(*pieces):
    return [(Path(f"{1850 + i}.nc"), ds) for i, ds in enumerate(pieces)]


def test_files_that_agree_can_spell_their_units_differently():
    same_in_every_file("rsds", years(piece(), piece("J m-2 s-1"), piece("W/m2")))


def test_every_difference_between_the_files_is_listed():
    found = years(piece(), piece("kW m-2", None, (1.0, 0.0)), piece("kW m-2"))
    with pytest.raises(MipwrightError) as err:
        same_in_every_file("rsds", found)
    assert err.value.problems == (
        "units: W m-2 in 1850.nc; kW m-2 in 1851.nc and 1 more",
        "time_method: mean in 1850.nc and 1 more; none in 1851.nc",
        "lat: other values in 1851.nc than in 1850.nc",
    )


def test_a_missing_centre_in_every_file_is_no_difference():
    same_in_every_file("rsds", years(*[piece(lat=(0.0, float("nan")))] * 2))


SST = "ocean.tos.tavg-u-hxy-sea.mon.glb"


def test_a_note_is_one_line_however_the_file_breaks_it():
    said = {"text": "Melting is\n  negative. ", "reason": "the paper,\nappendix E"}
    model = ModelDescription.from_mapping({**FESOM, "notes": {SST: said}})
    assert dict(model.notes) == {SST: Note("Melting is negative.", "the paper, appendix E")}
    assert dict(ModelDescription.from_mapping(FESOM).notes) == {}


def test_a_note_needs_a_text_and_a_reason():
    notes = {"a": {"text": "x"}, "b": {"text": " ", "reason": 1}, "c": "x", "d": {"note": "x"}}
    assert problems({**FESOM, "notes": notes}) == (
        "notes.c: expected a mapping",
        "notes.a.reason: missing",
        "notes.b.text: expected a non-empty string",
        "notes.b.reason: expected a non-empty string",
        "notes.d.text: missing",
        "notes.d.reason: missing",
        "notes.d.note: unknown key (known: reason, text)",
    )
