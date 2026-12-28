"""A mass fraction is not written as a mole fraction, though both have units of 1 (ADR 0071)."""

from types import SimpleNamespace
from typing import cast

import pytest
import xarray as xr

from mipwright.errors import MipwrightError
from mipwright.recipe import parse
from mipwright.spec import VariableSpec
from mipwright.stages import Needs, Plugins, check_units

FOUND = Plugins.installed()
MOLE = "mole_fraction_of_carbon_dioxide_in_air"
MASS = "mass_fraction_of_carbon_dioxide_tracer_in_air"


def check(text, units, wanted, standard_name):
    need = cast(Needs, SimpleNamespace(recipe=parse(text, {"co2", "sp"}, FOUND.operations)))
    data = xr.Dataset(
        {"co2": ("cell", [6e-4], {"units": units}), "sp": ("cell", [1e5], {"units": "Pa"})}
    )
    spec = SimpleNamespace(units=wanted, standard_name=standard_name, out_name="co2")
    return check_units(FOUND, need, data, cast(VariableSpec, spec))[1]


@pytest.mark.parametrize("text", ["co2", "time_mean(co2)", "above_surface(co2, sp)"])
@pytest.mark.parametrize("wanted", ["mol mol-1", "1E-06"])
def test_a_mass_fraction_is_refused_where_cmip_wants_moles(text, wanted):
    with pytest.raises(MipwrightError) as err:
        check(text, "kg*kg-1", wanted, MOLE)
    assert err.value.layer == "recipe"
    assert "co2 is a mass fraction (kg*kg-1): multiply by the molar masses, air / gas" in str(
        err.value
    )


def test_a_mole_fraction_is_refused_where_cmip_wants_mass():
    with pytest.raises(MipwrightError, match=r"asks for a mass fraction.*\n.*gas / air"):
        check("co2", "umol mol-1", "kg kg-1", MASS)


@pytest.mark.parametrize(
    "text",
    ["co2 * 28.9644 / 44.0095", "0.66 * time_mean(co2)", 'scale(co2, factor=0.66, units="1")'],
)
def test_a_factor_in_the_recipe_is_enough(text):
    assert check(text, "kg kg-1", "mol mol-1", MOLE).scale == 1.0


def test_the_same_kind_of_fraction_is_converted():
    assert check("co2", "umol mol-1", "mol mol-1", MOLE).scale == 1e-6
    assert check("co2", "g kg-1", "kg kg-1", MASS).scale == 1e-3


def test_units_that_dont_say_which_fraction_pass():
    assert check("co2", "1", "mol mol-1", MOLE).scale == 1.0
    assert check("co2", "kg kg-1", "1", "specific_humidity").scale == 1.0
