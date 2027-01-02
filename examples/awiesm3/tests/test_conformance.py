"""The conformance kit on the AWI-ESM3 plugin: every variable of the model description, two years,
on files laid out as XIOS writes them (FESOM's mesh written here, as the description's mesh path
is on Levante) and as LPJ-GUESS does."""

from dataclasses import replace

import awiesm3
from lpj_files import write_cells, write_lpj
from xios_files import (
    DAILY_NATIVE,
    DAILY_REMAPPED,
    FESOM_UNITS,
    MODEL_LEVELS,
    MODEL_LEVELS_DAILY_OR_6H,
    MONTHLY_NATIVE,
    MONTHLY_REMAPPED,
    PLEV19,
    SUBDAILY_UNITS,
    mesh_diag,
    model_levels,
    subdaily,
    triangle_diag,
    write,
    write_fesom,
    write_gas,
    write_gas_climatology,
    write_native,
    write_oifs_input,
    write_vtable,
    write_waves,
)

from mipwright.conformance import (
    check_model,
    check_reader,
    definition_review,
    factor_review,
    failures,
    sign_review,
    time_review,
)

MODEL = awiesm3.model()
YEARS = (1850, 1851)
ON_LEVELS = {name for name, v in MODEL.readable().items() if v.stream == "oifs_1m_pl"}


def test_model_and_recipes_conform():
    assert failures(check_model(MODEL, awiesm3.recipes())) == []


def test_every_grid_is_described():
    # The written files' global `grid` attribute; core3 lost its description once, unnoticed.
    assert [name for name, grid in sorted(MODEL.grids.items()) if not grid.description] == []


def test_reader_conforms_for_every_variable(tmp_path):
    for year in YEARS:
        for name, units in MONTHLY_REMAPPED.items():
            levels = {"levels": PLEV19} if f"{name}@oifs_1m_pl" in ON_LEVELS else {}
            write(tmp_path, name, units, year=year, **levels)
        for name, units in MONTHLY_NATIVE.items():
            write_native(tmp_path, name, units, year=year, monthly=True, operation="average")
        for name, units in DAILY_REMAPPED.items():
            levels = {"levels": PLEV19} if name.endswith("_pl") else {}
            write(tmp_path, name, units, year=year, hours=24, month=None, **levels)
        for name, units in DAILY_NATIVE.items():
            write_native(tmp_path, name, units, year=year, operation="average")
        for name in ("tasmax", "tasmin"):
            write_native(tmp_path, name, year=year)
        write_native(tmp_path, "sfcWindmax", "m s-1", year=year)
        on_levels = {"monthly": True, "operation": "average", "levels": ("pressure_levels", PLEV19)}
        write_native(tmp_path, "o3_pl", "kg*kg-1", year=year, **on_levels)
        write_native(tmp_path, "zg@oifs_mon_pl", "m", year=year, **on_levels)
        write_native(tmp_path, "zg@oifs_day_pl", "m", year=year, **{**on_levels, "monthly": False})
        for stream in ("waves_mon", "waves_3h_pt", "waves_3h_max"):
            waves = [v.in_file for v in MODEL.readable().values() if v.stream == stream]
            write_waves(tmp_path, stream, dict.fromkeys(waves, 0.5), year=year)
        for name, variable in MODEL.readable().items():
            source = name.partition("@")[0]
            if variable.reader == "lpj_guess":
                if year == YEARS[0]:  # one file for five years
                    write_lpj(tmp_path, name, [3, 9, 30], lambda *_: 1.5)
            elif variable.in_file == "a_ice":  # as written: daily, a bare 1, ice-free nodes missing
                write_fesom(tmp_path, name, "1", year=year, daily=True, missing=[2])
            elif variable.grid == "oifs_levels":
                units = {**MODEL_LEVELS, **MODEL_LEVELS_DAILY_OR_6H}
                units = units.get(name) or units[source]
                write_native(tmp_path, name, units, year=year, **model_levels(name, 2))
            elif variable.grid == "waves":
                continue  # written above
            elif variable.grid in ("core3", "core3_triangles"):
                correction = variable.units_correction
                units = correction.found if correction else FESOM_UNITS.get(source, "mol m-3")
                write_fesom(tmp_path, name, units, year=year)
            elif variable.frequency in ("1hr", "3hr", "6hr"):
                units = SUBDAILY_UNITS[variable.in_file]
                write_native(
                    tmp_path, name, units, year=year, month=None, **subdaily(variable.stream)
                )
    mesh = mesh_diag(tmp_path / "core3")
    levels = write_vtable(tmp_path / "vtable_L2", [0.0, 2000.0, 0.0], [0.0, 0.5, 1.0])
    paths = {
        "core3": mesh,
        "core3_triangles": triangle_diag(tmp_path / "triangles"),
        "lpj_guess": write_cells(tmp_path / "cells.nc"),
        "oifs_co2": write_gas(tmp_path / "co2.nc"),
        "oifs_ch4": write_gas(tmp_path / "ch4.nc", "ch4", units="ppb"),
        "oifs_n2o": write_gas(tmp_path / "n2o.nc", "n2o", units="ppb"),
        "oifs_cfc12": write_gas(tmp_path / "cfc12.nc", "cfc12", units="ppt"),
        "oifs_gas_climatology": write_gas_climatology(tmp_path / "climatology.nc"),
        "oifs_gas_levels": write_oifs_input(
            tmp_path / "oifs-48r1", [0.0, 2000.0, 0.0], [0.0, 0.5, 1.0]
        ),
        "oifs_edges": levels,
        "oifs_levels": levels,
        "oifs_regular_cells": write(tmp_path / "regular", "2t", "K"),
    }
    given = {n: replace(MODEL.grids[n], path=str(p)) for n, p in paths.items()}
    model = replace(MODEL, grids={**MODEL.grids, **given})
    results = check_reader(model, tmp_path, YEARS)
    assert failures(results) == []
    assert {r.status for r in results} == {"pass"}
    assert factor_review(model, awiesm3.recipes(), tmp_path, YEARS[0]) == []  # every scale named
    assert time_review(model, awiesm3.recipes(), tmp_path, YEARS[0]) == []  # every method stated


def test_definitions_to_review():
    review = definition_review(MODEL, awiesm3.recipes())
    assert len(review) == len({tuple(b.split(".")[:2]) for b in awiesm3.recipes()})
    (intpp,) = (block for block in review if block.startswith("ocnBgchem.intpp\n"))
    assert "total primary (organic carbon) production" in " ".join(intpp.split())
    assert "recipe  NPPn + NPPd" in intpp


def test_signs_to_review():
    review = sign_review(MODEL, awiesm3.recipes())
    listed = {line.split(".")[1] for line in review}
    assert {"rsut", "hfds"} <= listed  # the table says which way is positive
    assert {"wfo", "friver", "vsf", "mlotst", "evspsbl", "gpp"} <= listed  # only the name does
    assert not {"tas", "tossq", "mlotstsq", "sos"} & listed
