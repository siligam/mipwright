"""``time_change`` in a recipe: each time step less the one before it (ADR 0072)."""

import numpy as np
import pytest
import xarray as xr
from helpers import canonical_data

from mipwright.errors import MipwrightError
from mipwright.recipe import parse
from mipwright.recipe.evaluate import derive_units, evaluate
from mipwright.recipe.operations import BUILTIN, time_change


def stored(values, **attrs) -> xr.Dataset:
    """Months of ``x``: one of ``values`` in every cell."""
    data = canonical_data(months=len(values))
    name = str(next(n for n in data.data_vars if "time" in data[n].dims and "bounds" not in str(n)))
    x = data[name]
    numbers = xr.DataArray(np.array(values, "float32"), dims="time", coords={"time": x["time"]})
    new = xr.zeros_like(x) + numbers
    new.attrs = {**x.attrs, "units": "kg m-2", **attrs}
    return data.drop_vars(name).assign(x=new.transpose(*x.dims))


def change(data, text="time_change(x)"):
    return evaluate(parse(text, {"x"}, BUILTIN), data, BUILTIN, "dx", "mon")


def test_each_step_less_the_one_before_and_the_first_is_missing():
    data = stored([5.0, 7.0, 4.0])
    out = change(data)
    each = out["dx"].stack(cell=[d for d in out["dx"].dims if d != "time"])
    assert np.isnan(each.isel(time=0)).all()
    assert (each.isel(time=1) == 2.0).all() and (each.isel(time=2) == -3.0).all()
    assert out["dx"].attrs["units"] == "kg m-2"
    xr.testing.assert_equal(out["time_bounds"], data["time_bounds"])


def test_a_missing_value_makes_its_step_and_the_next_missing():
    data = stored([1.0, np.nan, 3.0, 4.0])
    gone = np.isnan(change(data)["dx"]).all([d for d in data["x"].dims if d != "time"])
    assert gone.values.tolist() == [True, True, True, False]


def test_it_stays_lazy():
    data = stored([1.0, 2.0, 3.0])
    assert change(data.assign(x=data["x"].chunk(time=1)))["dx"].chunks is not None


def test_a_gap_is_refused_with_its_ends():
    data = stored([1.0, 2.0, 3.0, 4.0]).isel(time=[0, 1, 3])
    with pytest.raises(MipwrightError, match="don't follow each other") as err:
        change(data)
    assert err.value.problems == ("1850-03-01 00:00:00 to 1850-04-01 00:00:00",)


def test_snapshots_are_refused():
    data = stored([1.0, 2.0])
    with pytest.raises(MipwrightError, match="no time bounds; it takes means"):
        change(data.drop_vars("time_bounds"))


def test_data_summed_over_each_step_is_refused():
    with pytest.raises(MipwrightError, match="accumulated over 1h; deaccumulate it first"):
        change(stored([1.0, 2.0], accumulated="1h"))


def test_a_field_without_time_is_refused():
    with pytest.raises(MipwrightError, match="the input has no time steps"):
        time_change(xr.DataArray([1.0, 2.0], dims="cell"))


def test_units():
    recipe = parse("time_change(x)", {"x"}, BUILTIN)
    assert derive_units(recipe, {"x": "K"}, BUILTIN)
    with pytest.raises(MipwrightError) as err:
        derive_units(recipe, {"x": "degC"}, BUILTIN)
    assert "it takes it in K" in err.value.problems[0]


@pytest.mark.parametrize(
    ("text", "said"),
    [
        ("time_mean(time_change(x))", "time_change and time_mean in one recipe"),
        ("time_change(time_mean(x))", "time_change and time_mean in one recipe"),
        ("time_max(x) + time_change(x)", "time_change and time_max in one recipe"),
        ("time_change(x - time_change(x))", "time_change inside time_change"),
    ],
)
def test_with_another_operation_over_time_it_is_refused(text, said):
    with pytest.raises(MipwrightError) as err:
        parse(text, {"x"}, BUILTIN)
    assert len(err.value.problems) == 1 and said in err.value.problems[0]
