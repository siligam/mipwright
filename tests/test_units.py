import json
from importlib import resources

import cf_units
import numpy as np
import pytest
import xarray as xr

from mipwright.errors import MipwrightError
from mipwright.units import Correction, conversion, parse, resolve, scale_assumption, to_cf


@pytest.mark.parametrize(
    ("text", "cf"),
    [
        ("kg m-2 s-1", "kg m-2 s-1"),
        ("W m-2", "W m-2"),
        ("J m-2", "J m-2"),
        ("m s-1", "m s-1"),
        ("m2", "m2"),
        ("K", "K"),
        ("Pa", "Pa"),
        ("1", "1"),
        ("", "1"),
        ("mol m-3", "mol m-3"),
        ("mmol/m3", "mmol m-3"),
        ("degrees_north", "degrees_north"),
        ("degrees_east", "degrees_east"),
        ("1E-03", "1E-03"),
        ("0.001", "1E-03"),
        ("1e-3 kg m-2", "1E-03 kg m-2"),
        ("1E-09", "1E-09"),
        ("2.5 m", "2.5 m"),
        ("W.m-2", "W m-2"),
        ("kg.m-2.s-1", "kg m-2 s-1"),
        ("1.e-3 kg.m-2", "1E-03 kg m-2"),
        ("m1.5", "m1.5"),
        ("micron", "um"),
        ("kg m-2 year-1", "kg m-2 yr-1"),
        ("sverdrup", "sverdrup"),
        ("degree", "degree"),
    ],
)
def test_cf_strings_round_trip(text, cf):
    assert to_cf(parse(text, layer="spec")) == cf


def test_unknown_unit_names_the_variable_and_layer():
    with pytest.raises(MipwrightError) as err:
        parse("kg m-2 bananas-1", layer="model", what="pr")
    assert err.value.layer == "model"
    assert str(err.value).startswith("[model] pr: units 'kg m-2 bananas-1' not understood")


# Scaling factors (CMIP7: so/sos 1E-03, co2 and sossq 1E-06, aod550volso4 1E-09)


def test_salinity_in_grams_per_kilogram_is_1e_03():
    assert conversion("g kg-1", "1E-03", layer="finish").is_identity


def test_mole_fraction_to_ppm():
    assert conversion("mol mol-1", "1E-06", layer="finish").scale == 1e6
    assert conversion("ppm", "1E-06", layer="finish").is_identity


@pytest.mark.parametrize(
    ("text", "worth"),
    [("ppmv", "1E-06"), ("ppb", "1E-09"), ("ppbv", "1E-09"), ("pptv", "1E-12")],
)
def test_parts_per_billion_and_by_volume(text, worth):
    assert conversion(text, worth, layer="finish").is_identity
    assert conversion(to_cf(parse(text, layer="model")), worth, layer="finish").is_identity


@pytest.mark.parametrize("text", ["ppt", "1E-03 ppt", "ppt m-2"])
def test_ppt_has_two_meanings_and_is_refused(text):
    """It was read as a picopint, a volume."""
    with pytest.raises(MipwrightError, match=r"so: units .* parts per thousand for salinity"):
        parse(text, layer="model", what="so")


def table_units() -> list[str]:
    """Every units string in the CMIP7 tables that says a unit CMIP can ask for."""
    found = set()

    def collect(entry):
        if isinstance(entry, dict):
            if isinstance(units := entry.get("units"), str):
                found.add(units)
            for value in entry.values():
                collect(value)

    for file in resources.files("mipwright.mips.cmip7").joinpath("data").iterdir():
        if file.name.endswith(".json"):
            collect(json.loads(file.read_text()))
    # no unit, a date, and a logarithmic unit, which is refused
    return sorted(found - {"", "days since ?", "dBZ"})


@pytest.mark.parametrize("text", table_units())
def test_the_tables_units_are_what_udunits_says(text):
    """CF means UDUNITS, and mipwright reads units with pint. UDUNITS has to read the same in the
    text that ``to_cf`` writes, and a unit has to be worth what UDUNITS says it is in SI."""
    theirs = cf_units.Unit(text)
    assert cf_units.Unit(to_cf(parse(text, layer="spec"))) == theirs
    if "degC" in text:  # another zero than K: test_products_with_a_temperature_...
        return
    # a year has 365.25 days in pint and 365.2422 in UDUNITS
    close = 3e-5 if text == "yr" else 1e-12
    in_si = conversion(text, theirs.definition, layer="spec")
    assert in_si.scale == pytest.approx(1.0, rel=close)


def test_a_factor_goes_through_recipe_arithmetic():
    """sossq is the square of sos: 1E-03 squared must come out as the table's 1E-06."""
    sos = parse("1E-03", layer="recipe")
    assert to_cf(sos * sos) == "1E-06"
    assert conversion(to_cf(sos * sos), "1E-06", layer="finish").is_identity


def test_a_plain_number_is_a_factor_of_that_much():
    """Lesson: '1' is not '1E-03'; a fraction is converted, never relabelled."""
    assert conversion("1", "1E-03", layer="finish").scale == 1000.0


def test_a_factor_must_be_positive():
    with pytest.raises(MipwrightError, match="must be positive"):
        parse("-1E-03", layer="spec", what="so")


def test_psu_points_to_a_correction():
    with pytest.raises(MipwrightError, match="practical salinity is 1E-03 in CF"):
        parse("psu", layer="model", what="so")


def test_conversion_factors():
    assert conversion("hPa", "Pa", layer="finish").scale == 100.0
    assert conversion("mg m-3", "kg m-3", layer="finish").scale == 1e-6
    c = conversion("degC", "K", layer="finish")
    assert (c.scale, c.offset) == (1.0, 273.15)


def test_identity_conversion_returns_the_same_object():
    data = xr.DataArray(np.arange(3.0))
    assert conversion("K", "K", layer="finish").apply(data) is data


def test_conversion_of_values():
    data = xr.DataArray([0.0, 1.0])
    out = conversion("mmol m-3", "mol m-3", layer="finish").apply(data)
    np.testing.assert_allclose(out, [0.0, 0.001])


def test_accumulated_field_where_a_rate_is_wanted():
    """Lesson: an accumulation left undivided must fail as units, not pass with a wrong value."""
    with pytest.raises(MipwrightError, match="missing a time division"):
        conversion("J m-2", "W m-2", layer="finish", what="rsut")


def test_incompatible_units_without_hint():
    with pytest.raises(MipwrightError) as err:
        conversion("K", "Pa", layer="finish", what="tas")
    assert str(err.value) == "[finish] tas: can't convert 'K' to 'Pa'"


# Where a variable's units come from (lesson: a helpful default that overwrites hides wrong data)


def test_file_units_win_when_present():
    assert resolve("2t", "K", declared="K").source == "file"


def test_declared_units_only_fill_a_gap():
    r = resolve("tisr", "", declared="J m-2")
    assert (r.units, r.source) == ("J m-2", "declared")


def test_declared_never_overwrites_the_file():
    """An earlier pipeline wrote K onto a file in degC; here that is an error."""
    with pytest.raises(MipwrightError, match="write a correction"):
        resolve("2t", "degC", declared="K")


def test_declared_and_file_may_be_spelled_differently():
    assert resolve("x", "W/m2", declared="W m-2").units == "W/m2"
    assert resolve("so", "g/kg", declared="1E-03").units == "g/kg"


def test_declared_and_file_in_different_magnitudes_disagree():
    with pytest.raises(MipwrightError, match="write a correction"):
        resolve("sp", "hPa", declared="Pa")


def test_correction_replaces_with_reason():
    fix = Correction("mmolC/m2/d", "mmol m-3 d-1", "NPPn3D is a 3D rate; the attribute is wrong")
    r = resolve("NPPn3D", "mmolC/m2/d", correction=fix)
    assert (r.units, r.source, r.note) == ("mmol m-3 d-1", "corrected", fix.reason)


def test_stale_correction_is_an_error():
    fix = Correction("[mmol/m3]", "umol m-3", "DFe is in umol")
    with pytest.raises(MipwrightError, match="still needed"):
        resolve("DFe", "umol m-3", correction=fix)


def test_no_units_anywhere():
    with pytest.raises(MipwrightError, match="no units in the file or the model description"):
        resolve("x", None)


# Units that name no scale (lesson: '1' says dimensionless, not which scale)


def test_a_dimensionless_declaration_refines_a_bare_one():
    r = resolve("so", "1", declared="g kg-1")
    assert (r.units, r.source) == ("g kg-1", "refined")
    assert conversion(r.units, "1E-03", layer="finish").is_identity


def test_declaring_one_confirms_a_plain_fraction():
    assert resolve("sic", "1", declared="1").source == "refined"


def test_a_refinement_cant_give_a_bare_one_dimensions():
    with pytest.raises(MipwrightError, match="write a correction"):
        resolve("so", "1", declared="K")


def test_only_a_bare_one_from_the_file_is_an_assumption():
    assert scale_assumption("so", "1") == "so: '1' names no scale; read as a plain fraction"
    assert scale_assumption("so", "") == "so: '1' names no scale; read as a plain fraction"
    assert scale_assumption("so", "1E-03") == ""
    assert scale_assumption("clt", "%") == ""
    assert scale_assumption("so", "1", source="declared") == ""


@pytest.mark.parametrize(
    ("source", "target"),
    [("K2", "degC2"), ("degC2", "K2"), ("K kg m-2", "degC kg m-2")],
)
def test_products_with_a_temperature_dont_change_its_zero(source, target):
    """The conversion was scale 1, offset 0: every value wrong, and no error."""
    with pytest.raises(MipwrightError, match="different zeros"):
        conversion(source, target, layer="finish")
    assert conversion(target, target, layer="finish").is_identity


def test_per_degree_is_the_same_for_k_and_degc():
    assert conversion("W m-2 degC-1", "W m-2 K-1", layer="finish").is_identity
    assert conversion("degC", "K", layer="finish").offset == pytest.approx(273.15)


@pytest.mark.parametrize("text", ["degC", "degC2", "degC kg m-2"])
def test_degc_keeps_its_cf_name_in_a_product(text):
    assert to_cf(parse(text, layer="spec")) == text


@pytest.mark.parametrize("text", ["degree_C", "degrees_C", "degree_Celsius", "Celsius", "celsius"])
def test_other_spellings_of_degc(text):
    assert conversion(text, "K", layer="model").offset == pytest.approx(273.15)
