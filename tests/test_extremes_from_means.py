"""Maxima and minima made from means: where each is a single time step of the model (ADR 0058), and
where CMIP asks for the highest mean itself (ADR 0057)."""

import re
from types import SimpleNamespace
from typing import cast

import numpy as np
import pandas as pd
import pytest
import xarray as xr

from mipwright.errors import MipwrightError
from mipwright.mips.cmip7.profile import EXTREMES_OF_MEANS
from mipwright.mips.cmip7.tables import _table, realms
from mipwright.model import ModelVariable
from mipwright.recipe import parse
from mipwright.spec import VariableSpec
from mipwright.stages import Needs, Plugins, check_time

FOUND = Plugins.installed()
PR = "atmos.pr.tmax-u-hxy-u.day.glb"
HURS = "atmos.hurs.tmax-h2m-hxy-u.day.glb"


def spec(branded, method="maximum", of=None):
    return VariableSpec(
        name=branded,
        out_name=branded.split(".")[1],
        units="1",
        standard_name=None,
        cell_methods=f"area: mean time: {method}",
        frequency="day",
        axes=(),
        extreme_of_means=of,
    )


def day(freq, method="mean"):
    """One day in steps of ``freq``."""
    edges = pd.date_range("1850-01-01", "1850-01-02", freq=freq).values
    x = ("time", np.arange(len(edges) - 1.0), {"units": "1", "time_method": method})
    bounds = (("time", "bound"), np.stack([edges[:-1], edges[1:]], axis=1))
    return xr.Dataset(
        {"x": x, "time_bounds": bounds},
        coords={"time": edges[:-1] + (edges[1:] - edges[:-1]) / 2},
    )


def timing(want, data, time_step=None, text="time_max(x)"):
    variable = ModelVariable("x", "g", "x.nc", stream="s", time_step=time_step)
    recipe = parse(text, {"x"}, FOUND.operations)
    need = SimpleNamespace(branded=want.name, recipe=recipe, derived={}, variables=(variable,))
    return check_time(FOUND, cast(Needs, need), data, want)


@pytest.mark.parametrize(("freq", "step"), [("1h", "1h"), ("30min", "30min"), ("10min", "600s")])
def test_means_over_one_step_of_the_model_make_an_extreme(freq, step):
    for method, op in (("maximum", "time_max"), ("minimum", "time_min")):
        found = timing(spec(HURS, method), day(freq), step, f"{op}(x)")
        assert found.from_means == (
            f"x: each mean is a single time step of the model (time_step {step}), so it is the "
            "value of that step",
        )


@pytest.mark.parametrize("step", [None, "10min", "30min"])
def test_other_means_dont(step):
    with pytest.raises(MipwrightError, match="unless each mean is a single time step"):
        timing(spec(HURS), day("1h"), step)


def test_values_over_less_than_a_step_are_an_error():
    with pytest.raises(MipwrightError, match="less than one time step of the model") as err:
        timing(spec(HURS), day("30min"), "1h")
    assert err.value.problems == ("x: stream s has time_step 1h, and values over 30 minutes",)


def test_snapshots_dont_become_an_extreme_by_a_time_step():
    data = day("1h", "point").drop_vars("time_bounds")
    with pytest.raises(MipwrightError, match="fix time_method") as err:
        timing(spec(HURS), data, "1h")
    assert err.value.problems == ("x: point (file)",)


@pytest.mark.parametrize("step", [None, "10min", "1h"])
def test_the_highest_hourly_mean_whatever_the_models_step(step):
    found = timing(spec(PR, of="1h"), day("1h"), step)
    assert found.from_means == ("x: means over 1h; this output is the maximum of means over 1h",)


@pytest.mark.parametrize(("freq", "said"), [("3h", "3 hours"), ("10min", "10 minutes")])
def test_the_highest_hourly_mean_needs_hourly_means(freq, said):
    """Also where each is a single step: the highest rate of 10 minutes is another number."""
    with pytest.raises(MipwrightError, match="maximum of means over 1h") as err:
        timing(spec(PR, of="1h"), day(freq), "10min")
    assert err.value.problems == (f"x: {said}",)


def test_maxima_pass_and_the_open_question_is_noted():
    found = timing(spec(PR, of="1h"), day("1h", "maximum"))
    assert found.from_means == (
        "x: the file doesn't say what each maximum is of; this output is the maximum of means "
        "over 1h",
    )
    assert timing(spec(HURS), day("1h", "maximum")).from_means == ()


def test_a_mean_of_means_is_as_before():
    assert timing(spec(HURS, "mean"), day("1h"), "1h", "time_mean(x)").from_means == ()


def test_the_list_has_every_table_entry_that_is_an_extreme_of_hourly_means():
    """By their long names, which the list doesn't read. A new release of the tables may add one."""
    found = {
        name
        for realm in realms()
        for name, entry in _table(realm)["variable_entry"].items()
        if re.search("time: (maximum|minimum)", entry["cell_methods"])
        and "hourly" in entry["long_name"].lower()
    }
    assert found == set(EXTREMES_OF_MEANS)
