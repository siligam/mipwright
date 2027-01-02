import errno
import os
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import cast

import cftime
import numpy as np
import pytest
import xarray as xr
from helpers import LAND_USE, LEVELS_HPA, canonical_data, with_categories

from mipwright import plugins
from mipwright import write as write_module
from mipwright.compare import named_place, names_along
from mipwright.errors import MipwrightError
from mipwright.finish import finish
from mipwright.kinds import AxisKind
from mipwright.mip import GridIdentity, Identity, compile_variable
from mipwright.mips.cmip7 import vocab
from mipwright.mips.cmip7.profile import ONE_CELL, PROFILE
from mipwright.write import (
    chunks,
    file_problems,
    split,
    steps_per_chunk,
    time_range,
    write,
)

KINDS = {n: cast(AxisKind, k) for n, k in plugins.load("mipwright.kinds").items()}
CLAIMS = {name: kind.claims for name, kind in KINDS.items()}
IDENTITY = {
    "activity_id": "CMIP",
    "institution_id": "AWI",
    "source_id": "AWI-ESM3-5-2-cc-LR",
    "experiment_id": "esm-hist",
    "variant_label": "r1i1p1f1",
    "license_id": "CC-BY-4.0",
    "parent": {
        "variant_label": "r1i1p1f1",
        "time_units": "days since 1850-01-01",
        "branch_time_in_parent": 1826,
        "branch_time_in_child": 0,
    },
}
GRID = GridIdentity("g271", "100 km", "a small regular test grid")
NOW = datetime(2026, 12, 20, 12, 0, tzinfo=UTC)
CASES = {
    "atmos.tas.tavg-h2m-hxy-u.mon.glb": None,
    "atmos.rsut.tavg-u-hxy-u.mon.glb": None,
    "atmos.ta.tavg-p19-hxy-air.mon.glb": LEVELS_HPA,
}


def finished(branded, levels=None, units=None):
    spec = compile_variable(branded, horizontal="regular_xy", kinds=CLAIMS)
    data = canonical_data(levels=levels, months=12)
    data["x"].attrs = {"units": units or ("W m-2" if ".rsut." in branded else "K")}
    return spec, finish(data, spec, KINDS).dataset


def ident(**changes):
    return Identity.from_mapping({**IDENTITY, **changes})


# identity


def test_identity_takes_the_parent_from_the_vocabulary():
    parent = ident().parent
    assert parent is not None
    assert (parent.activity_id, parent.experiment_id, parent.mip_era) == (
        "CMIP",
        "esm-piControl",
        "CMIP7",
    )
    assert parent.source_id == "AWI-ESM3-5-2-cc-LR"


def test_identity_problems_all_at_once():
    with pytest.raises(MipwrightError) as err:
        Identity.from_mapping(
            {**IDENTITY, "institution_id": "AWX", "variant_label": "r1i1", "colour": "blue"}
        )
    assert err.value.problems == (
        "identity.colour: unknown key",
        "identity.institution_id: 'AWX' is not a CMIP7 institution",
        "identity.variant_label: 'r1i1' is not r<n>i<n>p<n>f<n>",
    )


@pytest.mark.parametrize(
    "label", ["r1i1p1f1\n", "r\u0661i1p1f1", "../r1i1p1f1", "r1i1p1f1/../../x"]
)
def test_a_variant_label_fits_in_a_path(label):
    """The first two were accepted, and got into the folder and file names."""
    with pytest.raises(MipwrightError) as err:
        ident(variant_label=label)
    assert err.value.problems == (f"identity.variant_label: {label!r} is not r<n>i<n>p<n>f<n>",)


@pytest.mark.parametrize("label", ["r1i1p1f1\n", "r\u0661i1p1f1"])
def test_the_parents_variant_label_is_as_strict(label):
    with pytest.raises(MipwrightError) as err:
        ident(parent=cast(dict, IDENTITY["parent"]) | {"variant_label": label})
    assert err.value.problems == (
        f"identity.parent.variant_label: {label!r} is not r<n>i<n>p<n>f<n>",
    )


@pytest.mark.parametrize(
    ("key", "collection"),
    [
        ("activity_id", "activity"),
        ("institution_id", "institution"),
        ("source_id", "source"),
        ("experiment_id", "experiment"),
    ],
)
@pytest.mark.parametrize("value", ["../../x", "/etc"])
def test_an_identity_cant_leave_the_output_folder(key, collection, value):
    with pytest.raises(MipwrightError) as err:
        ident(**{key: value})
    assert f"identity.{key}: {value!r} is not a CMIP7 {collection}" in err.value.problems


def test_a_grid_label_cant_leave_the_output_folder():
    spec = compile_variable(
        "atmos.tas.tavg-h2m-hxy-u.mon.glb", horizontal="regular_xy", kinds=CLAIMS
    )
    grid = GridIdentity("../../x", "100 km")
    with pytest.raises(MipwrightError, match="not compliant with grid_label"):
        PROFILE.path(spec, ident(), grid, time_range="185001-185012", version="v20261220")


@pytest.mark.parametrize(
    ("branded", "problem"),
    [
        ("../../x.tas.tavg-h2m-hxy-u.mon.glb", "a branded name is"),
        ("/etc/passwd.tas.tavg-h2m-hxy-u.mon.glb", "no vendored table '/etc/passwd'"),
        ("atmos.tas.tavg-h2m-hxy-u.mon.a/b", "region 'a/b' is not a CMIP7 region"),
    ],
)
def test_a_branded_name_cant_leave_the_output_folder(branded, problem):
    with pytest.raises(MipwrightError, match=problem):
        compile_variable(branded, horizontal="regular_xy", kinds=CLAIMS)


def test_a_resolution_in_the_identity_is_sent_to_the_grid():
    with pytest.raises(MipwrightError) as err:
        Identity.from_mapping({**IDENTITY, "nominal_resolution": "100 km"})
    assert err.value.problems == (
        "identity.nominal_resolution: belongs to each grid; say it in the model description "
        "(grids.<name>.nominal_resolution) and remove it here",
    )


def test_a_file_has_the_resolution_of_its_grid(tmp_path):
    spec, ds = finished("atmos.tas.tavg-h2m-hxy-u.mon.glb")
    grid = GridIdentity("g271", "25 km")
    file = write(ds, spec, ident(), grid, KINDS, root=tmp_path, version="v20261220", now=NOW)
    with xr.open_dataset(file) as back:
        assert back.attrs["nominal_resolution"] == "25 km"


def test_an_unknown_resolution_is_refused_before_writing(tmp_path):
    spec, ds = finished("atmos.tas.tavg-h2m-hxy-u.mon.glb")
    grid = GridIdentity("g271", "80 km")
    with pytest.raises(
        MipwrightError, match="grid g271: '80 km' is not a CMIP7 nominal_resolution"
    ):
        write(ds, spec, ident(), grid, KINDS, root=tmp_path, version="v20261220", now=NOW)
    assert list(tmp_path.iterdir()) == []


def test_a_child_experiment_needs_its_branch():
    data = {k: v for k, v in IDENTITY.items() if k != "parent"}
    with pytest.raises(MipwrightError, match="esm-hist has a parent \\(esm-piControl\\)"):
        Identity.from_mapping(data)


def test_the_activity_must_be_the_experiments():
    with pytest.raises(MipwrightError) as err:
        ident(activity_id="ScenarioMIP")
    assert err.value.problems == (
        "identity.activity_id: esm-hist belongs to CMIP, not ScenarioMIP",
    )


def test_an_unknown_activity_is_one_problem_not_two():
    with pytest.raises(MipwrightError) as err:
        ident(activity_id="NoMIP")
    assert err.value.problems == ("identity.activity_id: 'NoMIP' is not a CMIP7 activity",)


def test_an_experiment_without_a_parent_takes_none():
    with pytest.raises(MipwrightError) as err:
        ident(experiment_id="piControl-spinup")
    assert err.value.problems == (
        "identity.parent: piControl-spinup has no parent in CMIP7; remove it",
    )
    data = {k: v for k, v in IDENTITY.items() if k != "parent"}
    assert Identity.from_mapping({**data, "experiment_id": "piControl-spinup"}).parent is None


# attributes and paths


def test_realm_lists_every_realm_of_the_variable():
    spec, _ = finished("atmos.evspsbl.tavg-u-hxy-u.mon.glb", units="kg m-2 s-1")
    attrs = PROFILE.global_attributes(
        spec, ident(), GRID, tracking_id=f"hdl:21.14107/{uuid.uuid4()}", creation_date=NOW
    )
    assert attrs["realm"] == "atmos land"
    assert vocab.attribute_problems(attrs) == []


def test_global_attributes_pass_esgvoc():
    spec, _ = finished("atmos.tas.tavg-h2m-hxy-u.mon.glb")
    attrs = PROFILE.global_attributes(
        spec, ident(), GRID, tracking_id=f"hdl:21.14107/{uuid.uuid4()}", creation_date=NOW
    )
    assert attrs["external_variables"] == "areacella"
    assert attrs["branded_variable"] == "tas_tavg-h2m-hxy-u"
    assert attrs["grid"] == "a small regular test grid"
    assert vocab.attribute_problems(attrs) == []


@pytest.mark.parametrize("branded", sorted(CASES))
def test_written_files_pass_every_check_read_back(tmp_path, branded):
    spec, ds = finished(branded, CASES[branded])
    path = write(ds, spec, ident(), GRID, KINDS, root=tmp_path, version="v20261220", now=NOW)
    out = spec.out_name
    branding = spec.name.split(".")[2]
    assert (
        path.name
        == f"{out}_{branding}_mon_glb_g271_AWI-ESM3-5-2-cc-LR_esm-hist_r1i1p1f1_185001-185012.nc"
    )
    assert path.relative_to(tmp_path).parts[:4] == ("MIP-DRS7", "CMIP7", "CMIP", "AWI")
    assert file_problems(path, spec, KINDS) == []
    assert [p.name for p in path.parent.iterdir()] == [path.name]  # no temporary left


def test_categories_are_characters_in_the_file(tmp_path):
    spec = compile_variable(
        "land.gppLut.tavg-u-hxy-multi.mon.glb", horizontal="regular_xy", kinds=CLAIMS
    )
    data = with_categories(canonical_data(months=12))
    data["x"].attrs = {"units": "kg m-2 s-1"}
    ds = finish(data, spec, KINDS).dataset
    path = write(ds, spec, ident(), GRID, KINDS, root=tmp_path, version="v20261220", now=NOW)
    assert file_problems(path, spec, KINDS) == []
    with xr.open_dataset(path, decode_cf=False) as raw:
        assert raw["gppLut"].dims == ("time", "landuse", "lat", "lon")
        assert raw["gppLut"].attrs["coordinates"] == "sector"
        assert raw["sector"].dims == ("landuse", "strlen") and raw["sector"].dtype == "S1"
        assert names_along(raw, "landuse") == list(LAND_USE)
        assert named_place(raw, "gppLut", (0, 2, 0, 0)).startswith(
            "time 1850-01-16 12:00, landuse crops, lat "
        )


def test_a_name_is_asked_of_esgvoc_once(monkeypatch):
    """``watch`` needs the names of all outputs at each look. A refusal isn't remembered."""
    spec, _ = finished("atmos.tas.tavg-h2m-hxy-u.mon.glb")
    asked = []
    generator = vocab._generator()

    class Counting:
        def __getattr__(self, name):
            asked.append(name)
            return getattr(generator, name)

    monkeypatch.setattr(vocab, "_generator", Counting)
    vocab._drs.cache_clear()

    def name(version: str, time_range: str | None = None, **changed: str) -> Path:
        return PROFILE.path(spec, ident(**changed), GRID, time_range=time_range, version=version)

    first = name("v20261220")
    assert name("v20261220") == first
    assert len(asked) == 2  # the folder and the file
    others = [
        name("v20261221"),
        name("v20261220", "185001-185012"),
        name("v20261220", variant_label="r2i1p1f1"),
    ]
    assert len({first, *others}) == 4
    for _ in range(2):
        with pytest.raises(MipwrightError, match="directory: "):
            name("yesterday")


def test_written_data_is_compressed_in_large_enough_chunks(tmp_path):
    spec, ds = finished("atmos.ta.tavg-p19-hxy-air.mon.glb", LEVELS_HPA)
    path = write(ds, spec, ident(), GRID, KINDS, root=tmp_path, version="v20261220", now=NOW)
    with xr.open_dataset(path) as back:
        enc = back["ta"].encoding
        assert enc["chunksizes"] == (12, 19, 3, 3)  # under 4 MiB in all: one chunk
        assert enc["zlib"] and enc["complevel"] == 1
        np.testing.assert_allclose(back["ta"].values, ds["ta"].values)
        assert "coordinates" not in back["time_bnds"].attrs
        assert "_FillValue" not in back["lat"].attrs and "_FillValue" not in back["lat"].encoding


def test_dask_data_writes_the_same_file(tmp_path):
    spec, ds = finished("atmos.ta.tavg-p19-hxy-air.mon.glb", LEVELS_HPA)
    lazy = ds.assign(ta=ds["ta"].chunk({"time": 1}))
    paths = [
        write(d, spec, ident(), GRID, KINDS, root=tmp_path / name, version="v20261220", now=NOW)
        for name, d in (("eager", ds), ("lazy", lazy))
    ]
    with xr.open_dataset(paths[0]) as eager, xr.open_dataset(paths[1]) as back:
        keep = {k: v for k, v in back.attrs.items() if k != "tracking_id"}
        assert keep == {k: v for k, v in eager.attrs.items() if k != "tracking_id"}
        assert back.drop_attrs(deep=False).identical(eager.drop_attrs(deep=False))
        assert back["ta"].encoding["chunksizes"] == eager["ta"].encoding["chunksizes"]


def test_existing_files_are_not_overwritten(tmp_path):
    spec, ds = finished("atmos.tas.tavg-h2m-hxy-u.mon.glb")
    write(ds, spec, ident(), GRID, KINDS, root=tmp_path, version="v20261220", now=NOW)
    with pytest.raises(MipwrightError, match="exists; refusing to overwrite"):
        write(ds, spec, ident(), GRID, KINDS, root=tmp_path, version="v20261220", now=NOW)


@pytest.mark.parametrize(
    ("there", "refused"),
    [
        ("185001-185001", True),  # a short test run left there
        ("184901-185006", True),
        ("184001-189912", True),
        ("185101-185112", False),  # the next year
        ("184901-184912", False),
    ],
)
def test_files_with_overlapping_time_are_not_put_in_one_version(tmp_path, there, refused):
    spec, ds = finished("atmos.tas.tavg-h2m-hxy-u.mon.glb")

    def again():
        return write(ds, spec, ident(), GRID, KINDS, root=tmp_path, version="v20261220", now=NOW)

    first = again()
    own = first.stem.rsplit("_", 1)[1]
    assert own.startswith("185001-1850")
    other = first.rename(first.with_name(first.name.replace(own, there)))
    if not refused:
        assert again() == first
        return
    with pytest.raises(
        MipwrightError, match="already have; remove them, or write a new version"
    ) as e:
        again()
    assert e.value.problems == (other.name,)
    assert [p.name for p in first.parent.iterdir()] == [other.name]


def test_another_output_next_to_it_is_no_overlap(tmp_path):
    spec, ds = finished("atmos.tas.tavg-h2m-hxy-u.mon.glb")
    first = write(ds, spec, ident(), GRID, KINDS, root=tmp_path, version="v20261220", now=NOW)
    first.rename(first.with_name(first.name.replace("tas_", "xtas_")))
    write(ds, spec, ident(), GRID, KINDS, root=tmp_path, version="v20261220", now=NOW)


def test_a_file_that_fails_its_checks_is_not_kept(tmp_path):
    spec, ds = finished("atmos.tas.tavg-h2m-hxy-u.mon.glb")
    ds["tas"].attrs["units"] = "degC"
    with pytest.raises(MipwrightError) as err:
        write(ds, spec, ident(), GRID, KINDS, root=tmp_path, version="v20261220", now=NOW)
    assert err.value.problems == ("variable.attrs: units is 'degC', expected 'K'",)
    assert [p for p in tmp_path.rglob("*") if p.is_file()] == []


def test_chunks_of_whole_time_steps_reach_4_mib():
    assert chunks((120, 192, 400), 4) == (14, 192, 400)
    assert chunks((24, 19, 192, 400), 4) == (1, 19, 192, 400)


def test_never_more_than_64_chunks_so_the_index_stays_before_the_data():
    # 165 years of monthly tas: 14 steps would make 142 chunks (FILE004a fails past 64)
    assert chunks((1980, 192, 400), 4) == (31, 192, 400)
    assert chunks((365, 220509), 4) == (6, 220509)  # CORE3 siconc, a year of days: 61 chunks


def files(*lengths, cells):
    return [
        xr.Dataset({"x": (("time", "i"), np.broadcast_to(np.float32(0), (n, cells)))})
        for n in lengths
    ]


@pytest.mark.parametrize(
    ("lengths", "cells", "expected"),
    [
        ((12,), 220509, 6),  # a year of months on CORE3: 5 steps have 4 MiB
        ((120, 120, 60), 192 * 400, 15),  # not 14
        ((120, 120, 60), 47 * 220509, 2),  # the last file alone would have 1
        ((60, 120, 120), 47 * 220509, 2),
        ((120,), 131072, 8),
        ((120, 60), 131072, 8),  # a longer run, whose first file is kept (ADR 0042)
        ((360, 360), 192 * 400, 15),  # a year of 360 days
        ((365, 366, 365), 192 * 400, 14),  # nothing divides both
        ((365,), 192 * 400, 14),  # 73 would be far more than is needed
        ((3, 3), 2, 3),  # small: one chunk
    ],
)
def test_files_have_the_same_chunks_and_end_with_a_whole_one(lengths, cells, expected):
    """Else they can't be joined into one virtual Zarr array (ADR 0102)."""
    made = files(*lengths, cells=cells)
    steps = steps_per_chunk(made, "x")
    assert steps == expected
    for ds in made:
        shape = chunks(ds["x"].shape, 4, steps)
        assert shape == (min(ds.sizes["time"], expected), cells)
        assert ds.sizes["time"] <= shape[0] * write_module.MAX_CHUNKS


def test_even_chunks_are_not_larger_than_netcdf_stores(monkeypatch):
    monkeypatch.setattr(write_module, "MAX_CHUNK_BYTES", 14 * 192 * 400 * 4)
    assert steps_per_chunk(files(120, cells=192 * 400), "x") == 14


def test_a_fixed_field_has_no_steps():
    assert steps_per_chunk([xr.Dataset({"x": ("i", np.zeros(3))})], "x") is None


def test_a_run_too_long_for_one_file_is_refused_before_computing():
    # CORE3 levels: netCDF still takes 6592 steps (103 per chunk), not one more
    assert chunks((6592, 47, 220509), 4) == (103, 47, 220509)
    with pytest.raises(MipwrightError, match=r"at most 6592 steps fit\. A year is not split"):
        chunks((6593, 47, 220509), 4)


@pytest.mark.parametrize("steps", [1, 12])
def test_a_time_step_too_large_for_a_chunk_is_refused(steps):
    # 90 levels of a 5 km icosahedral grid: 7.5 GB a step, whatever the number of steps
    with pytest.raises(MipwrightError, match=r"one time step has 7\.5 GB") as err:
        chunks((steps, 90, 20971520), 4)
    assert "steps fit" not in str(err.value)


def test_fixed_fields_have_no_time_range():
    spec = compile_variable(
        "ocean.areacello.ti-u-hxy-u.fx.glb", horizontal="regular_xy", kinds=CLAIMS
    )
    fixed = xr.Dataset({"areacello": (("lat", "lon"), np.ones((2, 2)))})
    assert time_range(fixed, "fx") is None
    with pytest.raises(MipwrightError, match="no time in the data, but frequency 'mon'"):
        time_range(fixed, "mon")
    name = PROFILE.path(spec, ident(), GRID, time_range=None, version="v20261220").name
    assert name == "areacello_ti-u-hxy-u_fx_glb_g271_AWI-ESM3-5-2-cc-LR_esm-hist_r1i1p1f1.nc"


@pytest.mark.parametrize("frequency", ["1hr", "3hr", "6hr"])
def test_the_time_range_of_hours_is_the_first_and_last_stamp_to_the_minute(frequency):
    stamps = np.array(["1850-01-01T00:30:00", "1850-12-31T23:29:59.9"], dtype="datetime64[ms]")
    assert time_range(xr.Dataset(coords={"time": stamps}), frequency) == (
        "185001010030-185012312330"
    )
    noleap = [cftime.DatetimeNoLeap(1, 1, 1), cftime.DatetimeNoLeap(1, 12, 31, 23, 59, 40)]
    assert time_range(xr.Dataset(coords={"time": noleap}), frequency) == (
        "000101010000-000201010000"
    )


@pytest.mark.parametrize(("region", "label"), sorted(ONE_CELL.items()))
def test_the_label_for_one_number_is_registered_with_one_cell_in_that_region(region, label):
    assert vocab.cells(label) == 1
    assert vocab.terms("grid_label")[label].region.drs_name == region


@pytest.mark.parametrize("label", ["r1i196011p1f1", "r1i196011ap1f1"])
def test_an_initialization_may_be_a_date(label):
    """The vocabulary allows it, for forecasts started in November 1960."""
    spec, _ = finished("atmos.tas.tavg-h2m-hxy-u.mon.glb")
    identity = ident(variant_label=label)
    attrs = PROFILE.global_attributes(
        spec, identity, GRID, tracking_id=f"hdl:21.14107/{uuid.uuid4()}", creation_date=NOW
    )
    assert attrs["initialization_index"] == label[2:].split("p")[0]
    assert vocab.attribute_problems(attrs) == []


def test_the_parents_values_are_checked_when_the_run_file_is_loaded():
    """They were refused only when the first file was written, after computing it."""
    parent = {
        "variant_label": "r1",
        "time_units": "hours since 1850-01-01",
        "branch_time_in_parent": "1826",
        "branch_time_in_child": float("nan"),
        "source_id": "NoModel",
        "branch_method": "standard",
    }
    with pytest.raises(MipwrightError) as err:
        ident(parent=parent)
    assert err.value.problems == (
        "identity.parent.branch_method: unknown key",
        "identity.parent.source_id: 'NoModel' is not a CMIP7 source",
        "identity.parent.variant_label: 'r1' is not r<n>i<n>p<n>f<n>",
        "identity.parent.time_units: 'hours since 1850-01-01' is not like days since 1850-01-01",
        "identity.parent.branch_time_in_parent: '1826' is not a number",
        "identity.parent.branch_time_in_child: nan is not a number",
    )


TAS = "atmos.tas.tavg-h2m-hxy-u.mon.glb"


def written(root):
    spec, ds = finished(TAS)
    return write(ds, spec, ident(), GRID, KINDS, root=root, version="v20261220", now=NOW)


@pytest.mark.parametrize("links", [True, False])
def test_an_output_another_run_wrote_meanwhile_is_kept(tmp_path, monkeypatch, links):
    """Both runs saw no file at first; the slower one replaced the other's without a word."""
    real = file_problems

    def while_the_other_run_finishes(temporary, spec, kinds):
        name = temporary.name.removeprefix(".").rsplit(".", 2)[0]
        temporary.with_name(name).write_text("the other run's")
        return real(temporary, spec, kinds)

    def no_links(*_):
        raise OSError(errno.EOPNOTSUPP, "Operation not supported")

    monkeypatch.setattr("mipwright.write.file_problems", while_the_other_run_finishes)
    if not links:
        monkeypatch.setattr("mipwright.write.os.link", no_links)
    with pytest.raises(MipwrightError, match="exists; refusing to overwrite"):
        written(tmp_path)
    [kept] = [p for p in tmp_path.rglob("*") if p.is_file()]
    assert kept.read_text() == "the other run's"


def test_a_file_system_without_hard_links(tmp_path, monkeypatch):
    def no_links(*_):
        raise OSError(errno.EPERM, "Operation not permitted")

    monkeypatch.setattr("mipwright.write.os.link", no_links)
    target = written(tmp_path)
    assert [p for p in tmp_path.rglob("*") if p.is_file()] == [target]
    assert file_problems(target, finished(TAS)[0], KINDS) == []


@pytest.mark.parametrize(
    ("error", "said"),
    [
        (OSError(errno.EDQUOT, "Disk quota exceeded"), "[edge] can't write "),
        (RuntimeError("NetCDF: HDF error"), "disk full, quota?) or an input file is damaged"),
    ],
)
def test_a_write_that_fails_is_not_the_models_fault(tmp_path, monkeypatch, error, said):
    def full(*_):
        raise error

    monkeypatch.setattr("mipwright.write._to_netcdf", full)
    with pytest.raises(MipwrightError) as err:
        written(tmp_path)
    assert err.value.layer == "edge" and said in str(err.value)
    assert [p for p in tmp_path.rglob("*") if p.is_file()] == []


@pytest.mark.parametrize(
    "error",
    [OSError(errno.EIO, "Input/output error", "input.nc"), RuntimeError("a mistake in a plugin")],
)
def test_an_error_that_is_not_the_outputs_stays_what_it_is(tmp_path, monkeypatch, error):
    """Lazy inputs are read while the output is written."""

    def reading(*_):
        raise error

    monkeypatch.setattr("mipwright.write._to_netcdf", reading)
    with pytest.raises(type(error)) as err:
        written(tmp_path)
    assert err.value is error


def test_no_empty_file_keeps_the_name_of_an_output(tmp_path, monkeypatch):
    def failing(code):
        def call(*_):
            raise OSError(code, os.strerror(code))

        return call

    monkeypatch.setattr("mipwright.write.os.link", failing(errno.EPERM))
    monkeypatch.setattr("mipwright.write.os.replace", failing(errno.EIO))
    with pytest.raises(OSError, match="Input/output error"):
        written(tmp_path)
    assert [p for p in tmp_path.rglob("*") if p.is_file()] == []


def test_a_root_with_dots_is_still_the_outputs_folder(tmp_path, monkeypatch):
    """The error names the file as xarray opens it, without the dots."""

    def refused(ds, name, file):
        raise PermissionError(errno.EACCES, "Permission denied", os.path.abspath(file))

    (tmp_path / "run").mkdir()
    monkeypatch.setattr("mipwright.write._to_netcdf", refused)
    with pytest.raises(MipwrightError, match="can't write") as err:
        written(tmp_path / "run" / ".." / "out")
    assert err.value.layer == "edge"


@pytest.mark.parametrize("error", [OSError(errno.EIO, "Input/output error"), KeyboardInterrupt()])
def test_an_output_in_place_is_returned_or_removed(tmp_path, monkeypatch, error):
    """The caller writes the record of an output it gets back: a temporary file that can't be
    removed doesn't stop that, and an interrupt leaves no output."""
    unlink = Path.unlink
    raised = []

    def fails_once(self, missing_ok=False):
        if self.name.endswith(".tmp") and not raised:
            raised.append(self)
            raise error
        unlink(self, missing_ok=missing_ok)

    monkeypatch.setattr(Path, "unlink", fails_once)
    if isinstance(error, KeyboardInterrupt):
        with pytest.raises(KeyboardInterrupt):
            written(tmp_path)
        assert [p for p in tmp_path.rglob("*") if p.is_file()] == []
    else:
        assert written(tmp_path).is_file()
    assert raised


def test_an_output_folder_that_cant_be_made(tmp_path):
    (tmp_path / "MIP-DRS7").touch()
    with pytest.raises(MipwrightError, match="can't make the output folder") as err:
        written(tmp_path)
    assert err.value.layer == "edge"


def steps(freq, start, end, **kwargs):
    time = xr.date_range(start, end, freq=freq, **kwargs)
    return xr.Dataset({"x": (("time", "i"), np.zeros((len(time), 2), "float32"))}, {"time": time})


def pieces(ds, frequency, limit, monkeypatch):
    monkeypatch.setattr(write_module, "MAX_FILE_BYTES", limit)
    return [time_range(p, frequency) for p in split(ds, "x", frequency)]


def test_a_long_run_is_cut_at_the_calendars_blocks(monkeypatch):
    monthly = steps("MS", "1855-01-01", "1882-12-01")
    year = 12 * 2 * 4
    assert pieces(monthly, "mon", 28 * year, monkeypatch) == ["185501-188212"]
    ten = ["185501-185912", "186001-186912", "187001-187912", "188001-188212"]
    assert pieces(monthly, "mon", 10 * year, monkeypatch) == ten
    assert pieces(monthly, "mon", 19 * year, monkeypatch) == ten  # 20 years don't fit
    assert len(pieces(monthly, "mon", 1, monkeypatch)) == 28  # never less than a year


@pytest.mark.parametrize("calendar", ["standard", "360_day"])
def test_a_stamp_just_before_midnight_goes_where_its_name_says(monkeypatch, calendar):
    """File names round to the minute, so the cut has to as well."""
    ds = steps("6h", "1850-01-01", "1851-12-30", calendar=calendar, use_cftime=True)
    ds["time"] = ds["time"] - timedelta(seconds=1)
    names = pieces(ds, "6hr", 1500 * 2 * 4, monkeypatch)
    assert [n[:12] for n in names] == ["185001010000", "185101010000"]


def test_a_year_too_large_for_one_file_is_refused(monkeypatch):
    monkeypatch.setattr(write_module, "MAX_CHUNK_BYTES", 8)
    ds = steps("D", "1850-01-01", "1851-12-31")
    with pytest.raises(MipwrightError, match=r"A year is not split .* input\.months"):
        pieces(ds, "day", 1, monkeypatch)
