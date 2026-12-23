"""Time methods: how an input was sampled in time, against what the output asks (ADR 0015)."""

import pytest

from mipwright.errors import MipwrightError
from mipwright.model import ModelDescription
from mipwright.timemethod import Method, assumption, fits, output_method, resolve

ZOS = "ocean.zos.tavg-u-hxy-sea.mon.glb"


@pytest.mark.parametrize(
    ("cell_methods", "want"),
    [
        ("area: time: mean", "mean"),
        ("area: mean time: point", "point"),
        ("area: mean where crops time: maximum", "maximum"),
        ("area: mean time: minimum within days time: mean over days", "minimum"),
        ("area: mean time: mean within years time: mean over years", "mean"),
        ("area: mean where sea", None),
        ("", None),
    ],
)
def test_the_output_method_is_the_first_time_word(cell_methods, want):
    assert output_method(cell_methods) == want


def test_the_file_wins_the_description_fills_neither_is_assumed_mean():
    assert resolve("tasmax", "maximum", None) == Method("maximum", "file")
    assert resolve("tasmax", "maximum", "maximum") == Method("maximum", "file")
    assert resolve("zos", None, "point") == Method("point", "declared")
    assert resolve("t_2m", None, None) == Method("mean", "assumed")


def test_file_and_description_disagreeing_is_an_error_not_a_choice():
    with pytest.raises(MipwrightError, match=r"the file says time method 'point'.*'mean'"):
        resolve("zos", "point", "mean")


def test_an_unknown_method_from_a_reader_is_refused():
    with pytest.raises(MipwrightError, match="'average', one of mean, point"):
        resolve("x", "average", None)


def test_only_an_assumed_method_is_an_assumption():
    assert assumption("t_2m", Method("mean", "assumed")).startswith("t_2m: neither the file")
    assert assumption("zos", Method("point", "declared")) == ""


def test_every_input_must_have_the_output_method_and_each_wrong_one_is_named():
    methods = {
        "a": Method("mean", "file"),
        "b": Method("point", "declared"),
        "c": Method("mean", "assumed"),
    }
    with pytest.raises(MipwrightError) as err:
        fits(ZOS, methods, "area: mean where sea time: mean")
    assert err.value.problems == ("b: point (declared)",)
    fits(ZOS, {"a": Method("mean", "file")}, "area: mean where sea time: mean")


def test_an_output_without_a_time_method_takes_anything():
    fits("ocean.areacello.ti-u-hxy-u.fx.glb", {"a": Method("point", "file")}, "area: sum")


def test_the_description_checks_the_method_name():
    with pytest.raises(MipwrightError) as err:
        ModelDescription.from_mapping(
            {
                "name": "x",
                "calendar": "gregorian",
                "reader": "r",
                "grids": {
                    "g": {
                        "provider": "in_file",
                        "layout": "regular",
                        "label": "g1",
                        "nominal_resolution": "100 km",
                    }
                },
                "streams": {
                    "s": {
                        "grid": "g",
                        "files": "z.nc",
                        "frequency": "mon",
                        "time_method": "instant",
                    }
                },
                "variables": {"zos": {"streams": ["s"]}},
            }
        )
    assert err.value.problems == (
        "streams.s.time_method: 'instant', one of mean, point, maximum, minimum, sum",
    )


def test_point_into_a_mean_says_what_to_do_instead():
    # ADR 0022: no means from instantaneous samples; the error names the ways out
    with pytest.raises(MipwrightError, match=r"ADR 0022.*write means.*tpt"):
        fits(
            "ocean.zos.tavg-u-hxy-sea.mon.glb",
            {"zos": Method("point", "declared")},
            "area: mean where sea time: mean",
        )


def test_a_wrong_method_other_than_point_still_points_to_the_description():
    with pytest.raises(MipwrightError, match="fix time_method") as err:
        fits("atmos.tas.tavg.mon.glb", {"tas": Method("maximum", "file")}, "time: mean")
    assert "ADR 0022" not in str(err.value)
