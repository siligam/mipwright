import hashlib
import re
from importlib.resources import files

import pytest

from mipwright.errors import MipwrightError
from mipwright.mip import compile_variable
from mipwright.mips.cmip7 import tables, vocab

# Stand-ins for the kinds' claims; the real ones come with the kind modules.
CLAIMS = {
    "time": lambda name, entry: entry["axis"] == "T",
    "scalar": lambda name, entry: entry["value"] != "",
    "pressure": lambda name, entry: entry["standard_name"] == "air_pressure" and not entry["value"],
    "latitude": lambda name, entry: entry["axis"] == "Y",
    "category": lambda name, entry: name == "basin",
}

CHECKSUMS = {
    "CMIP7_aerosol.json": "fb617f79c9ef5047b9629ec597026a50089124b38c515f6f75b20477078001db",
    "CMIP7_atmos.json": "b896c2db8a8f320b0e3bae22d8687973d9cbd7d77ecffdce77d40e98cd9a8a2d",
    "CMIP7_atmosChem.json": "98ddfc775b5b36740d811874e220c7657c16e848e2758e8d2a33961d3682ab3f",
    "CMIP7_land.json": "6aadcb035a57890bc86ae8bf42628f8ba2cebe63db0dd41f62b7f85dfe1d112a",
    "CMIP7_landIce.json": "ee5a02330f13c38027db4c9e83e02e749c497e752e94ee4591a472a0b887a001",
    "CMIP7_ocnBgchem.json": "beb6c119d142491d9c1e27704f677f2cc688aab66ea6f22969797486fb485bc2",
    "CMIP7_ocean.json": "eff196e8a2aa2f1551fb1b9eb544f0c81942cd85ab571055261e3a96026dfa89",
    "CMIP7_seaIce.json": "7bfd2531a33a47c0bf0155c1597db1b361c569ddbed450d53253b9c88cdf66eb",
    "CMIP7_coordinate.json": "04c2eb9e421821f415ff2bb63a18eb0476e4a02c905669f0f008d62e28fbdb12",
    "CMIP7_formula_terms.json": "ff0d69fa355bc76ef68793767d0d7f1ba27853d3e8ccfb0db956aca21fdd2094",
    "LICENSE": "2fb09b30c2ac4171e697ffbbb7009f86c4237345fd0d63b1daded9d38c32c0eb",
}


def spec(branded):
    return compile_variable(branded, horizontal="regular_xy", kinds=CLAIMS)


@pytest.mark.parametrize("name", sorted(CHECKSUMS))
def test_vendored_tables_are_unchanged(name):
    data = files("mipwright.mips.cmip7").joinpath("data", name).read_bytes()
    assert hashlib.sha256(data).hexdigest() == CHECKSUMS[name]


def test_tas():
    tas = spec("atmos.tas.tavg-h2m-hxy-u.mon.glb")
    assert (tas.out_name, tas.units, tas.standard_name) == ("tas", "K", "air_temperature")
    assert (tas.cell_methods, tas.frequency, tas.missing_value) == ("area: time: mean", "mon", 1e20)
    assert [a.kind for a in tas.axes] == ["regular_xy", "time", "scalar"]
    height = tas.axis("scalar")
    assert (height.out_name, height.value, height.units, height.table_axis) == (
        "height",
        2.0,
        "m",
        "height2m",
    )
    assert height.attrs["positive"] == "up"
    assert tas.axis("time").bounds


def test_cell_measures_come_from_the_vocabulary_when_the_table_has_none():
    assert spec("atmos.tas.tavg-h2m-hxy-u.mon.glb").cell_measures == "area: areacella"


def test_horizontal_plane_is_one_axis_with_both_parts():
    plane = spec("atmos.rsut.tavg-u-hxy-u.mon.glb").axis("regular_xy")
    assert plane.out_name == "lat lon"
    assert [(p.out_name, p.units, p.bounds) for p in plane.parts] == [
        ("lat", "degrees_north", True),
        ("lon", "degrees_east", True),
    ]


def test_the_grid_names_the_horizontal_kind():
    rsut = compile_variable("atmos.rsut.tavg-u-hxy-u.mon.glb", horizontal="cells", kinds=CLAIMS)
    assert [a.kind for a in rsut.dimension_axes] == ["cells", "time"]


def test_rsut_keeps_positive():
    rsut = spec("atmos.rsut.tavg-u-hxy-u.mon.glb")
    assert (rsut.positive, rsut.units) == ("up", "W m-2")


def test_ta_on_plev19():
    plev = spec("atmos.ta.tavg-p19-hxy-air.mon.glb").axis("pressure")
    assert (plev.out_name, plev.units, len(plev.values or ())) == ("plev", "Pa", 19)
    assert plev.attrs["stored_direction"] == "decreasing"
    assert not plev.bounds


def test_every_axis_problem_at_once():
    with pytest.raises(MipwrightError) as err:
        compile_variable("atmos.tas.tavg-h2m-hxy-u.mon.glb", horizontal="regular_xy", kinds={})
    assert err.value.layer == "spec"
    assert err.value.problems == (
        "axis 'time': no kind takes it",
        "axis 'height2m': no kind takes it",
    )


def test_an_axis_claimed_twice_names_both_kinds():
    greedy = {**CLAIMS, "anything": lambda name, entry: True}
    with pytest.raises(MipwrightError, match="axis 'time': claimed by anything, time"):
        compile_variable("atmos.rsut.tavg-u-hxy-u.mon.glb", horizontal="regular_xy", kinds=greedy)


def test_a_latitude_without_a_longitude_is_an_axis_of_its_own():
    zonal = spec("atmos.ta.tavg-p39-hy-air.mon.glb")
    assert [a.kind for a in zonal.axes] == ["latitude", "pressure", "time"]
    transport = spec("ocean.hfbasin.tavg-u-hyb-sea.mon.glb")
    assert [a.kind for a in transport.axes] == ["latitude", "category", "time"]
    assert transport.axis("latitude").bounds
    assert transport.axis("category").values == (
        "atlantic_arctic_ocean",
        "indian_pacific_ocean",
        "global_ocean",
    )


def test_unknown_variable_suggests_close_names():
    with pytest.raises(MipwrightError, match=r"no variable 'tas_tavg-h2m-hxy' .* closest: tas_"):
        spec("atmos.tas.tavg-h2m-hxy.mon.glb")


def test_not_a_branded_name():
    with pytest.raises(MipwrightError, match=r"realm\.variable\.branding\.frequency\.region"):
        spec("tas_tavg-h2m-hxy-u")


def test_unknown_realm_names_the_vendored_ones():
    with pytest.raises(
        MipwrightError, match="no vendored table 'aerosols'; vendored: aerosol, atmos"
    ):
        spec("aerosols.od550aer.tavg-u-hxy-u.mon.glb")


def test_no_cell_measure_is_named_twice():
    """``area: areacella area: areacellg`` is a choice in the vocabulary, not a value."""
    twice = []
    for realm in tables.realms():
        for entry in tables._table(realm)["variable_entry"]:
            measures = re.findall(r"(\w+):", vocab.cell_measures(entry) or "")
            if len(measures) != len(set(measures)):
                twice.append(entry)
    assert twice == []


@pytest.mark.parametrize("realm", ["aerosol", "atmos", "atmosChem", "land", "landIce"])
def test_every_variable_compiles_or_names_what_is_missing(realm):
    """Whole-table sweep: the only problems are axes no Phase 1 kind takes, never a crash."""
    entries = tables._table(realm)["variable_entry"]
    for key, entry in sorted(entries.items()):
        branding = key.removeprefix(f"{entry['out_name']}_")
        try:
            spec(f"{realm}.{entry['out_name']}.{branding}.mon.glb")
        except MipwrightError as err:
            assert err.layer == "spec"
            assert all(
                any(
                    known in p
                    for known in (
                        "no kind takes it",
                        "without its pair",
                        "coordinate table",
                        "is a generic level",
                    )
                )
                for p in err.problems
            ), (key, err.problems)


def test_units_with_a_scaling_factor_compile():
    co2 = spec("atmos.co2.tavg-h2m-hxy-u.mon.glb")
    assert co2.units == "1E-06"


# generic levels (olevel): the grid says which coordinate entry

DEPTH = {**CLAIMS, "depth": lambda name, entry: entry["standard_name"] == "depth"}
DISSIC = "ocnBgchem.dissic.tavg-ol-hxy-sea.mon.glb"


def ocean(levels=None):
    return compile_variable(DISSIC, horizontal="unstructured_xy", kinds=DEPTH, levels=levels)


def test_a_generic_level_takes_the_grids_choice():
    s = ocean({"olevel": "depth_coord"})
    lev = s.axis("depth")
    assert (lev.table_axis, lev.out_name, lev.units, lev.bounds) == (
        "depth_coord",
        "lev",
        "m",
        True,
    )
    assert s.units == "mol m-3"


def test_a_generic_level_without_a_choice_is_refused():
    with pytest.raises(MipwrightError) as err:
        ocean()
    assert err.value.problems == (
        "axis 'olevel' is a generic level; the grid must say which"
        " (levels: {olevel: one of depth_coord, ocean_sigma, ocean_sigma_z})",
    )


def test_a_choice_outside_the_generic_level_is_refused():
    with pytest.raises(MipwrightError) as err:
        ocean({"olevel": "plev19"})
    assert err.value.problems == (
        "levels.olevel: 'plev19' is not one of depth_coord, ocean_sigma, ocean_sigma_z",
    )


def test_comment_is_the_data_requests_description_of_that_output():
    intpp = spec("ocnBgchem.intpp.tavg-u-hxy-sea.mon.glb")
    assert intpp.comment.startswith("Vertically integrated total primary (organic carbon)")
    tasmax = spec("atmos.tas.tmax-h2m-hxy-u.day.glb")
    assert tasmax.comment.endswith('(add cell_method attribute "time: max")')


def test_every_vendored_table_variable_has_a_description():
    """Not one-to-one with the table entries: a branded name can have several frequencies or
    regions, each its own compound name. Every entry needs at least one."""
    described = {".".join(k.split(".")[:3]) for k in tables._descriptions()}
    missing = [
        f"{realm}.{entry.replace('_', '.', 1)}"
        for realm in tables.realms()
        for entry in tables._table(realm)["variable_entry"]
        if f"{realm}.{entry.replace('_', '.', 1)}" not in described
    ]
    assert missing == []


def test_no_description_no_comment():
    assert tables.description("atmos.tas.tavg-h2m-hxy-u.mon.nowhere") is None
