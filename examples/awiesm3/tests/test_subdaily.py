"""Outputs every 1, 3 and 6 hours, from files on the native grid laid out as XIOS writes them,
and the daily and monthly ones averaged from the same files (wind speed, humidity, fluxes...).

Every one of these recipes runs on a small grid, those every 3 or 6 hours here and the others in
``test_subdaily_others.py``; ``test_subdaily_full_size.py`` has one of each sort at the real grid
size.
"""

import json
from pathlib import Path

import awiesm3
import numpy as np
import pytest
import xarray as xr
from awiesm3.reader import READER
from test_run import runfile
from xios_files import (
    FESOM_UNITS,
    PLEV19,
    SUBDAILY_UNITS,
    mesh_diag,
    subdaily,
    triangle_diag,
    write_fesom,
    write_native,
)

from mipwright.cli import main
from mipwright.diagnose import diagnose
from mipwright.errors import MipwrightError
from mipwright.recipe import non_linear_uses, parse
from mipwright.run import run
from mipwright.runfile import RunFile
from mipwright.stages import Plugins

MODEL = awiesm3.model()
SUBDAILY = [k for k in awiesm3.recipes() if k.split(".")[3] in ("1hr", "3hr", "6hr")]
FIELDS = MODEL.grid_fields()
OPERATIONS = Plugins.installed().operations
MODEL_LEVEL_GRIDS = ("oifs_levels", "oifs_edges")
OTHER_GRIDS = (*MODEL_LEVEL_GRIDS, "waves")  # with tests of their own


def from_hours(branded: str, text: str) -> bool:
    """Whether the recipe reads a file with steps of 1, 3 or 6 hours. Not those for land only,
    which are in ``test_land_days_and_hours.py``, or on the model levels and the edges between
    them, which have a value for each level and are in ``test_model_levels.py``, or the waves, which
    are in ``test_waves.py``."""
    names = parse(text, MODEL.inputs(), OPERATIONS, FIELDS).inputs
    names = [n for n in names if n not in FIELDS and n not in MODEL.derived]
    read = [MODEL.resolve(n, branded.split(".")[3]) for n in names]
    steps = {v.frequency for v in read if v.mask is None and v.grid not in OTHER_GRIDS}
    return bool(steps & {"1hr", "3hr", "6hr"})


FROM_HOURS = sorted(k for k, r in awiesm3.recipes().items() if from_hours(k, r))
EVERY_3_OR_6_HOURS = [k for k in FROM_HOURS if k.split(".")[3] in ("3hr", "6hr")]
OTHERS = [k for k in FROM_HOURS if k not in EVERY_3_OR_6_HOURS]
JANUARY = {"directory": "outdata", "years": [1850, 1850], "months": [1, 1]}

SNAPSHOTS = "atmos.tas.tpt-h2m-hxy-u.3hr.glb"
WIND_MONTH = "atmos.sfcWind.tavg-h10m-hxy-u.mon.glb"
SEA_LEVEL = 101325.0  # Pa


# Every recipe, small


# No level is below the ground; saturated air at 20 degC. Every other input is 7.0.
# o3 is a share of the mass in the files and of the molecules in the output.
# hfds and wfo are out of the ocean in the files; 1025 kg m-3 in wfo and 1000 in friver.
# The second of the six nodes is under an ice shelf: 1000 kg m-3 in wfo too, all from the shelf
WFO = [-7175.0, -7000.0, -7175.0, -7175.0, -7175.0, -7175.0]
FLANDICE = [0.0, -7000.0, 0.0, 0.0, 0.0, 0.0]
OCEAN = {"hfds": -7.0, "wfo": WFO, "flandice": FLANDICE, "friver": 7000.0}
SMALL = {"sp": SEA_LEVEL, "2t": 293.15, "2d": 293.15, "prsn": 2.0}
WANT = {
    "ps": SEA_LEVEL,
    "tas": 293.15,
    "hurs": 100.0,
    "sfcWind": 7 * 2**0.5,
    "huss": 0.01446,
    "prsn": 2.0,
    "prra": 5.0,
    "o3": 7 * 28.9644 / 47.9942,
} | OCEAN


def write_small(base: Path, select: list[str]) -> dict[str, Path]:
    """The files of the outputs in ``select``, from one January on a small grid."""
    for name, v in MODEL.readable().items():
        if v.grid in ("core3", "core3_triangles") and v.frequency == "3hr":
            write_fesom(base / "outdata", name, FESOM_UNITS[v.in_file], value=7.0, days=31)
        elif v.grid in OTHER_GRIDS:
            continue
        elif v.frequency in ("1hr", "3hr", "6hr") and v.mask is None:
            options = subdaily(v.stream)
            value = SMALL.get(v.in_file, 7.0)
            write_native(base / "outdata", name, SUBDAILY_UNITS[v.in_file], value=value, **options)
    monthly = {"monthly": True, "operation": "average", "levels": ("pressure_levels", PLEV19)}
    write_native(base / "outdata", "o3_pl", "kg*kg-1", value=7.0, **monthly)
    write_native(base / "outdata", "zg@oifs_mon_pl", "m", value=7.0, **monthly)
    daily = {**monthly, "monthly": False, "days": 31}
    write_native(base / "outdata", "zg@oifs_day_pl", "m", value=7.0, **daily)
    grids = {
        "core3": str(mesh_diag(base / "core3")),
        "core3_triangles": str(triangle_diag(base / "mesh")),
    }
    given = {**JANUARY, "grids": grids}
    outcomes = run(RunFile.load(runfile(base, input=given, select=select)))
    assert {o.branded: o.error for o in outcomes} == dict.fromkeys(select)
    assert not any(o.warnings for o in outcomes)
    return {o.branded: o.path for o in outcomes if o.path is not None}


def check_small(file: Path, branded: str) -> None:
    _realm, name, branding, frequency, _region = branded.split(".")
    with xr.open_dataset(file) as ds:
        hours = {"day": 24, "mon": 744}.get(frequency) or int(frequency.removesuffix("hr"))
        point = branding.startswith("tpt")
        assert ds.sizes["time"] == 744 // hours - point  # the snapshot of February 1st is cut
        assert ("time_bnds" in ds) != point
        # every input is in CMIP7's units
        want = np.broadcast_to(WANT.get(name, 7.0), ds[name].shape)
        np.testing.assert_allclose(ds[name].values, want, rtol=1e-3)


@pytest.fixture(scope="module")
def small(tmp_path_factory) -> dict[str, Path]:
    return write_small(tmp_path_factory.mktemp("small"), EVERY_3_OR_6_HOURS)


@pytest.mark.parametrize("branded", EVERY_3_OR_6_HOURS)
def test_every_recipe(small, branded):
    check_small(small[branded], branded)


def test_every_pressure_level_output_leaves_out_what_is_below_the_ground():
    recipes = {k: r for k, r in awiesm3.recipes().items() if k in SUBDAILY and "-air." in k}
    assert len(recipes) == 14
    assert all("above_surface(" in r for r in recipes.values())


# Made from monthly means, which is all the model writes: these two do warn (ADR 0080)
FROM_MONTHLY_MEANS = {
    "ocnBgchem.limfediat.tavg-u-hxy-sea.mon.glb",
    "ocnBgchem.limndiat.tavg-u-hxy-sea.mon.glb",
}
# From daily means, all the model writes: test_hemisphere_sums.py (ADR 0091)
FROM_DAILY_MEANS = {
    "seaIce.siextent.tavg-u-hm-u.day.nh",
    "seaIce.siextent.tavg-u-hm-u.day.sh",
}


def test_every_other_recipe_that_is_not_linear_runs_here_and_so_without_a_warning():
    """``write_small`` sees no warning about averaging order. Only four other recipes give one."""
    used = {
        branded
        for branded, text in awiesm3.recipes().items()
        if non_linear_uses(parse(text, MODEL.inputs(), OPERATIONS, FIELDS), OPERATIONS)
    }
    warn = FROM_MONTHLY_MEANS | FROM_DAILY_MEANS
    assert used >= warn
    used -= warn
    assert len(used) == 20 and used <= set(FROM_HOURS)


# Averages before an operation that is not linear


@pytest.mark.parametrize("inside", [True, False])
def test_averaging_too_early_is_said_and_the_output_written(tmp_path, capsys, inside):
    names = ("10u@oifs_1h", "10v@oifs_1h")
    for name in names:
        write_native(tmp_path / "outdata", name, "m s-1", value=5.0, **subdaily("oifs_1h"))
    path = runfile(tmp_path, input=JANUARY, select=[WIND_MONTH])
    u, v = (f"`{n}`" for n in names)
    early, right = f"wind_speed(time_mean({u}), time_mean({v}))", f"time_mean(wind_speed({u}, {v}))"
    recipe = json.dumps({WIND_MONTH: early if inside else right})
    (tmp_path / "recipes.yaml").write_text(recipe)
    said = "warning: wind_speed: the recipe averages 10u@oifs_1h, 10v@oifs_1h before wind_speed"

    stage = diagnose(RunFile.load(path))[WIND_MONTH]["time"]
    assert stage.status == "ok" and any(n.startswith(said) for n in stage.notes) == inside
    assert main(["run", str(path)]) == 0
    assert (said in capsys.readouterr().out) == inside
    (record,) = (tmp_path / "cmorized" / "records").glob("v*/*.json")
    assert ("averaging_order" in json.loads(record.read_text())) == inside
    assert len(list((tmp_path / "cmorized").rglob("*.nc"))) == 1


# The snapshot at New Year


def tas_file(base: Path, stream="oifs_3h_pt", *, year=1850, month=12) -> Path:
    """One month of ``2t`` as ``year``'s file, each value the number of its month."""
    options = {**subdaily(stream), "year": year, "month": month, "value": float(month)}
    return write_native(base / "outdata", f"2t@{stream}", **options)


def january_1851(base: Path) -> RunFile:
    january = {"directory": "outdata", "years": [1851, 1851], "months": [1, 1]}
    return RunFile.load(runfile(base, input=january, select=[SNAPSHOTS]))


def test_the_snapshot_at_new_year_comes_from_the_file_before(tmp_path):
    before, own = tas_file(tmp_path), tas_file(tmp_path, year=1851, month=1)
    runs = january_1851(tmp_path)
    (outcome,) = run(runs)
    assert outcome.error is None and outcome.path is not None
    assert outcome.path.name.endswith("_185101010000-185101312100.nc")
    with xr.open_dataset(outcome.path) as ds:
        assert ds.sizes["time"] == 248
        # The first value is December's file's, and only that one.
        assert ds["tas"][:2, 0].values.tolist() == [12.0, 1.0]
    record = json.loads(
        (
            runs.output_root / "records" / outcome.path.parent.name / f"{outcome.path.stem}.json"
        ).read_text()
    )
    assert record["inputs"]["2t"]["files"] == [str(before), str(own)]
    assert "assumed_start" not in record


def test_without_the_file_before_the_run_says_so(tmp_path):
    tas_file(tmp_path, year=1851, month=1)
    (outcome,) = run(runs := january_1851(tmp_path))
    assert outcome.error is None and outcome.path is not None
    record = json.loads(
        (
            runs.output_root / "records" / outcome.path.parent.name / f"{outcome.path.stem}.json"
        ).read_text()
    )
    assert "one at the start may be in an earlier file" in record["assumed_start"][0]


def test_only_a_file_that_ends_with_the_years_snapshot_is_added(tmp_path):
    snapshots, means = (MODEL.readable()[f"2t@{s}"] for s in ("oifs_3h_pt", "oifs_1h"))
    out = tmp_path / "outdata"
    own = out / snapshots.files.format(year=1851)
    assert READER.files(snapshots, out, 1851) == [own]  # missing: the run reports it
    before = tas_file(tmp_path)
    assert READER.files(snapshots, out, 1851) == [before, own]
    tas_file(tmp_path, month=11)  # ends on December 1st, 1850
    assert READER.files(snapshots, out, 1851) == [own]
    tas_file(tmp_path, "oifs_1h")
    assert READER.files(means, out, 1851) == [out / means.files.format(year=1851)]


def test_inputs_with_different_times_are_refused_not_a_crash(tmp_path):
    names = ("2t@oifs_3h_pt", "ts@oifs_3h_pt")
    one, other = (MODEL.readable()[n] for n in names)
    paths = [tas_file(tmp_path), tas_file(tmp_path, year=1851, month=1)]
    ts = write_native(tmp_path / "outdata", names[1], year=1851, **subdaily("oifs_3h_pt"))
    with pytest.raises(MipwrightError, match="don't have the same coordinates") as err:
        READER.read([*paths, ts], [one, other], None)
    assert any(
        p.startswith("ts") and "1851-01-01T00:00" not in p and "time=248" in p
        for p in err.value.problems
    )


# Every second of the 3-hourly snapshots


def test_the_snapshots_of_a_finer_stream_are_picked_by_the_recipe_only(tmp_path):
    branded = "atmos.uas.tpt-h10m-hxy-u.6hr.glb"
    name = "10u@oifs_3h_pt"
    write_native(tmp_path / "outdata", name, "m s-1", value=5.0, **subdaily("oifs_3h_pt"))
    path = runfile(tmp_path, input=JANUARY, select=[branded])
    [outcome] = run(RunFile.load(path))
    assert outcome.error is None and outcome.path is not None
    assert outcome.path.name.endswith("_185001010600-185001311800.nc")
    [record] = (tmp_path / "cmorized" / "records").glob("v*/*.json")
    assert json.loads(record.read_text())["take_snapshots"] == {
        "to": "6hr",
        "periods": 123,
        "input_steps": 247,
        "from": "1850-01-01T06",
        "until": "1850-01-31T18",
    }
    stage = diagnose(RunFile.load(path))[branded]["time"]
    assert any(n.startswith("take_snapshots: 123 6hr") for n in stage.notes)

    outcome.path.unlink()
    (tmp_path / "recipes.yaml").write_text(json.dumps({branded: f"`{name}`"}))
    [refused] = run(RunFile.load(path))
    assert "pick the snapshots in the recipe: take_snapshots(" in str(refused.error)
