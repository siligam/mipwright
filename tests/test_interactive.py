"""``ds.mip`` without a model: what it finds, what it refuses, and that it reads no values."""

import numpy as np
import pytest
import xarray as xr
from helpers import canonical_data, native_data

from mipwright.errors import MipwrightError
from mipwright.interactive import Report, Workbench

TAS = "atmos.tas.tavg-h2m-hxy-u.mon.glb"
THETAO = "ocean.thetao.tavg-ol-hxy-sea.mon.glb"


def depths(**changed) -> xr.Dataset:
    """Monthly data on two ocean layers."""
    ds = canonical_data(levels=[5, 20])
    attrs = {"units": "m", "positive": "down", "level_kind": "depth", **changed}
    ds = ds.assign_coords(level=("level", [5.0, 20.0], attrs))
    ds["x"].attrs["units"] = "degC"
    return ds.assign(level_bounds=(("level", "bound"), [[0.0, 10.0], [10.0, 30.0]]))


def test_a_model_s_own_output_is_native():
    native = canonical_data().rename(lat="latitude", time="t")
    report = native.mip.check(TAS)
    assert report.form == "native" and not report.ok
    assert any("'latitude' is not canonical" in p for p in report.problems)
    assert report.next is not None and "Workbench.read" in report.next


def test_canonical_then_cmip():
    ds = canonical_data()
    report = ds.mip.check(TAS)
    assert (report.form, report.problems, report.ok) == ("canonical", (), False)
    out = ds.mip.view(TAS)
    assert set(ds.data_vars) == {"x", "time_bounds"}  # the dataset itself is left alone
    assert out["tas"].attrs["standard_name"] == "air_temperature"
    assert out.mip.check(TAS).ok


@pytest.mark.parametrize("data", [canonical_data, native_data])
def test_the_layout_is_seen_from_the_dataset(data):
    ds = data()
    name = TAS if data is canonical_data else "atmos.tas.tavg-h2m-hxy-u.day.glb"
    assert ds.mip.view(name).mip.check(name).ok


def test_no_values_are_read(no_reads):
    ds = canonical_data()
    lazy = no_reads(ds["x"].shape)
    ds["x"] = (ds["x"].dims, xr.Variable(ds["x"].dims, lazy).data, ds["x"].attrs)
    assert ds.mip.check(TAS).problems == ()
    assert ds.mip.view(TAS).mip.check(TAS).ok


def test_a_view_of_native_output_is_refused():
    with pytest.raises(MipwrightError, match=r"\[canonical\] .*not in the canonical form"):
        canonical_data().rename(lat="latitude").mip.view(TAS)


def test_what_is_wrong_is_said():
    ds = canonical_data()
    assert ds.assign(y=ds["x"]).mip.check(TAS).problems == ("several variables: x, y",)
    wrong = ds.assign(x=ds["x"].assign_attrs(units="Pa")).mip.check(TAS)
    assert wrong.form == "canonical" and "can't convert 'Pa' to 'K'" in wrong.problems[0]
    out = ds.mip.view(TAS)
    changed = out.assign(tas=out["tas"].assign_attrs(units="degC")).mip.check(TAS)
    assert changed.form == "cmip" and not changed.ok
    assert changed.problems == ("variable.attrs: units is 'degC', expected 'K'",)


def test_missing_units_are_the_only_problem():
    """Also when the variable has CMIP's name already, as after a calculation by hand."""
    ds = canonical_data().rename(x="tas")
    ds["tas"].attrs = {}
    report = ds.mip.check(TAS)
    assert (report.form, report.problems) == ("canonical", ("tas: no units",))


def test_depth_levels_need_no_model():
    out = depths().mip.view(THETAO)
    assert list(out["lev"].values) == [5, 20] and out.mip.check(THETAO).ok
    [said] = depths(level_kind="pressure").mip.check(THETAO).problems
    assert said.startswith("needs depth levels")
    [said] = depths().drop_vars("level_bounds").mip.check(THETAO).problems
    assert "no level_bounds" in said
    [said] = depths().isel(level=0, drop=True).drop_vars("level_bounds").mip.check(THETAO).problems
    assert said == "the spec needs dimension 'level' and the data has none"


def test_the_values_are_not_checked_and_it_says_so():
    ds = canonical_data()
    report = ds.assign(x=-ds["x"]).mip.check(TAS)
    assert report.problems == () and np.all(ds["x"].values[1:] > 0)
    assert "not checked: the values, " in str(report)


@pytest.mark.parametrize("name", ["tas", "atmos.nope.tavg-h2m-hxy-u.mon.glb"])
def test_an_unknown_output_is_an_error(name):
    with pytest.raises(MipwrightError, match=r"^\[spec\]"):
        canonical_data().mip.check(name)


def test_only_the_cmip_form_can_be_ok():
    assert Report(TAS, "cmip").ok
    assert not Report(TAS, "canonical").ok and not Report(TAS, "cmip", ("x",)).ok


def test_an_unknown_model_is_an_error():
    with pytest.raises(MipwrightError, match="no model 'nope'"):
        Workbench("nope", {})
