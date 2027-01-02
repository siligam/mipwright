"""AWI-ESM3 recipes with inputs chosen so that the output can be worked out by hand: from the units
the model description gives to the units of the CMIP7 table."""

from importlib.resources import files
from typing import cast

import numpy as np
import pytest
import xarray as xr
import yaml
from xios_files import FESOM_UNITS

from mipwright import plugins
from mipwright.kinds import AxisKind
from mipwright.mip import compile_variable
from mipwright.recipe import Operation, parse
from mipwright.recipe.evaluate import evaluate
from mipwright.units import conversion

OPS = {n: cast(Operation, op) for n, op in plugins.load("mipwright.operations").items()}
CLAIMS = {n: cast(AxisKind, k).claims for n, k in plugins.load("mipwright.kinds").items()}
RECIPES = yaml.safe_load((files("awiesm3") / "recipes.yaml").read_text())
# From the fields the model sums over each hour; AWI-ESM3's own recipe reads it from one file
RECIPES["atmos.rsut.tavg-u-hxy-u.mon.glb"] = "deaccumulate(tisr - tsr)"
VARIABLES = yaml.safe_load((files("awiesm3") / "model.yaml").read_text())["variables"]
# Not in the model description: the file's own units, and the mesh's
UNITS = {"tisr": "J m-2", "tsr": "J m-2", "cell_thickness": "m"} | FESOM_UNITS
UNITS |= dict.fromkeys(("rsdt", "rsut", "rlut"), "W m-2") | dict.fromkeys(
    ("tclw", "tciw", "clivi"), "kg m-2"
)
UNITS |= {"level_area": "m2", "level_thickness": "m", "ice_shelf_share": "%"}

CASES = [
    # (1 224 000 - 864 000) J m-2 in 3600 s
    ("atmos.rsut.tavg-u-hxy-u.mon.glb", {"tisr": 1224000, "tsr": 864000}, 100.0),
    # what comes in at the top, less what goes out
    ("atmos.rtmt.tavg-u-hxy-u.mon.glb", {"rsdt": 340, "rsut": 100, "rlut": 239}, 1.0),
    ("atmos.clwvi.tavg-u-hxy-u.mon.glb", {"tclw": 0.05, "tciw": 0.02}, 0.07),  # liquid and ice
    ("atmos.clwvi.tavg-u-hxy-u.day.glb", {"tclw": 0.05, "clivi": 0.02}, 0.07),
    # 86.4 mmol a day is 1e-3 mmol, 1e-6 mol a second; a mol of carbon is 0.012011 kg
    ("ocnBgchem.intpp.tavg-u-hxy-sea.mon.glb", {"NPPn": 60, "NPPd": 26.4}, 1e-6),
    ("ocnBgchem.intpbn.tavg-u-hxy-sea.mon.30S-90S", {"NNAn": 60, "NNAd": 26.4}, 1e-6),
    ("ocnBgchem.intpbp.tavg-u-hxy-sea.mon.30S-90S", {"NNAn": 1000, "NNAd": 382.4}, 1e-6),
    ("ocnBgchem.intpbfe.tavg-u-hxy-sea.mon.30S-90S", {"NNAn": 60, "NNAd": 26.4}, 3.3e-11),
    ("ocnBgchem.intpbsi.tavg-u-hxy-sea.mon.30S-90S", {"intpbsi": 86.4}, 1e-6),
    ("ocnBgchem.intdic.tavg-u-hxy-sea.mon.30S-90S", {"intDIC": 1000}, 0.012011),
    ("ocnBgchem.intdoc.tavg-u-hxy-sea.mon.30S-90S", {"intDOC": 1000}, 0.012011),
    ("ocnBgchem.intpoc.tavg-u-hxy-sea.mon.30S-90S", {"intPOC": 1000}, 0.012011),
    ("ocnBgchem.fgco2.tavg-u-hxy-sea.mon.glb", {"CO2f": 86.4}, 1.2011e-8),
    ("ocnBgchem.dissic.tavg-ol-hxy-sea.mon.glb", {"DIC": 2100}, 2.1),  # mmol
    ("ocnBgchem.dfe.tavg-ol-hxy-sea.mon.glb", {"DFe": 0.5}, 5e-7),  # umol, whatever the file says
    ("ocnBgchem.chl.tavg-ol-hxy-sea.mon.glb", {"PhyChl": 0.3, "DiaChl": 0.2}, 5e-7),  # mg to kg
    ("ocnBgchem.zooc.tavg-ol-hxy-sea.day.glb", {"HetC": 1, "Zoo2C": 2, "Zoo3C": 4}, 0.007),
    (
        "ocnBgchem.calc.tavg-ol-hxy-sea.mon.glb",
        {"PhyCalc": 1, "DetCalc": 2, "idetz2calc": 4},
        0.007,
    ),
    ("ocnBgchem.detoc.tavg-ol-hxy-sea.mon.glb", {"DetC": 1, "idetz2c": 2}, 0.003),
    ("ocnBgchem.talk.tavg-ol-hxy-sea.mon.glb", {"Alk": 2350}, 2.35),
    ("ocnBgchem.chldiat.tavg-ol-hxy-sea.mon.glb", {"DiaChl": 0.2}, 2e-7),  # mg to kg
    ("ocnBgchem.ph.tavg-ol-hxy-sea.mon.glb", {"pH": 8.1}, 8.1),
    # 400 millionths of 101325 Pa; more in the air than in the water is negative
    ("ocnBgchem.spco2.tavg-u-hxy-sea.mon.glb", {"pCO2s": 400}, 40.53),
    ("ocnBgchem.dpco2.tavg-u-hxy-sea.mon.glb", {"dpCO2s": -20}, -2.0265),
    ("ocean.mlotst.tavg-u-hxy-sea.day.glb", {"MLD4": -50}, 50.0),
    ("ocnBgchem.co3.tavg-ols-hxy-sea.day.glb", {"CO3@fesom_day_sfc": 0.2}, 0.2),  # mol
    (
        "ocnBgchem.co3satarag.tavg-ols-hxy-sea.day.glb",
        {"CO3satA@fesom_day_sfc": 0.07},
        0.07,
    ),  # mol
    ("ocnBgchem.dpo2.tavg-u-hxy-sea.mon.glb", {"dpO2s": -700}, -700.0),  # already Pa
    ("ocnBgchem.no3.tavg-ol-hxy-sea.mon.glb", {"DIN": 32}, 0.032),
    ("ocnBgchem.po4.tavg-ol-hxy-sea.mon.glb", {"DIN": 32}, 0.002),  # 1 P for 16 N
    ("ocnBgchem.o2sat.tavg-ol-hxy-sea.mon.glb", {"O2sat": 300}, 0.3),
    ("ocnBgchem.graz.tavg-ol-hxy-sea.mon.glb", {"graz": 86.4}, 1e-6),  # a day has 86400 s
    ("ocnBgchem.expcob.tavg-u-hxy-sea.mon.glb", {"bflxC": 1e-3}, 1e-6),
    ("ocnBgchem.expcalcob.tavg-u-hxy-sea.mon.glb", {"bflxCalc": 1e-3}, 1e-6),
    ("ocnBgchem.expnob.tavg-u-hxy-sea.mon.glb", {"bflxN": 1.6e-3}, 1.6e-6),
    ("ocnBgchem.expsiob.tavg-u-hxy-sea.mon.glb", {"bflxSi": 1e-3}, 1e-6),
    ("ocnBgchem.exppob.tavg-u-hxy-sea.mon.glb", {"bflxN": 1.6e-3}, 1e-7),
    # 0.033 umol of iron for each mmol of nitrogen, and what sticks to particles, per day
    ("ocnBgchem.expfeob.tavg-u-hxy-sea.mon.glb", {"bflxN": 1e-3}, 3.3e-11),
    ("ocnBgchem.frfe.tavg-u-hxy-sea.mon.glb", {"bflxN": 1e-3, "scavFe": 0.864}, 4.3e-11),
    ("ocnBgchem.o2min.tavg-u-hxy-sea.day.glb", {"O2min": 5}, 0.005),
    ("ocnBgchem.intpoc.tavg-u-hxy-sea.day.glb", {"intPOC": 1000}, 0.012011),  # mmol to kg of carbon
    ("ocean.volcello.ti-ol-hxy-sea.fx.glb", {"level_area": 2e8, "level_thickness": 5}, 1e9),
    ("ocean.masscello.ti-ol-hxy-sea.fx.glb", {"cell_thickness": 10}, 10300.0),
    ("ocean.volcello.tavg-ol-hxy-sea.mon.glb", {"level_area": 2e8, "hnode": 5}, 1e9),
    # out of the ocean in the files, into it in CMIP
    ("ocean.hfds.tavg-u-hxy-sea.mon.glb", {"fh": -150}, 150.0),
    # 1025 kg m-3
    ("ocean.wfo.tavg-u-hxy-sea.mon.glb", {"fw": -4e-8, "ice_shelf_share": 0}, 4.1e-5),
    # under an ice shelf: 1000 kg m-3, and all of it melts from the shelf
    ("ocean.wfo.tavg-u-hxy-sea.mon.glb", {"fw": -4e-8, "ice_shelf_share": 100}, 4e-5),
    ("ocean.flandice.tavg-u-hxy-sea.mon.glb", {"fw": -4e-8, "ice_shelf_share": 100}, 4e-5),
    ("ocean.flandice.tavg-u-hxy-sea.3hr.glb", {"fw": 1e-8, "ice_shelf_share": 100}, -1e-5),
    ("ocean.flandice.tavg-u-hxy-sea.3hr.glb", {"fw": -4e-8, "ice_shelf_share": 0}, 0.0),
    ("ocean.friver.tavg-u-hxy-sea.mon.glb", {"runoff": 4e-8}, 4e-5),  # 1000 kg m-3
    ("ocean.friver.tavg-u-hxy-sea.3hr.glb", {"runoff": 4e-8}, 4e-5),
    (  # 4e-8 m/s of water of 1027.5 kg m-3; the base can also freeze a little
        "ocean.ficeberg.tavg-u-hxy-sea.mon.glb",
        {"ibfwb": 3e-8, "ibfwbv": -1e-8, "ibfwl": 0.5e-8, "ibfwe": 1.5e-8},
        4.11e-5,
    ),
    # evaporation of 4e-8 m/s at a salinity of 35: 1030 kg m-3 with 35 g of salt in a kg
    ("ocean.vsf.tavg-u-hxy-sea.mon.glb", {"virtsalt": 1.4e-6}, 1.442e-6),
    ("ocean.so.tavg-ol-hxy-sea.mon.glb", {"salt": 35}, 35.0),
    ("ocean.thetao.tavg-ol-hxy-sea.mon.glb", {"temp": 4}, 4.0),  # degC, not K
    # 1e-6 umol of dust, and 40 mmol of nitrogen in the sediment: 0.2 mmol a day, 0.03 umol of iron
    ("ocnBgchem.fsfe.tavg-u-hxy-sea.mon.glb", {"aFe": 1e-6, "benN": 40}, 1e-12 + 0.03e-6 / 86400),
    ("seaIce.siconc.tavg-u-hxy-u.day.glb", {"a_ice": 0.25}, 25.0),
    # 0.1 m of snow: 29 kg, 3.34e5 J to melt each
    ("seaIce.sisnhc.tavg-u-hxy-si.day.glb", {"m_snow": 0.1, "a_ice": 0.5}, -9.686e6),
    # 2 m of ice and 0.2 m of snow: 2 * (1 - 910/1025) - 0.2 * 290/1025
    (
        "seaIce.sifb.tavg-u-hxy-si.day.glb",
        {"h_ice": 2, "h_snow_or_bare": 0.2},
        (2 * 115 - 0.2 * 290) / 1025,
    ),
    ("seaIce.sisaltmass.tavg-u-hxy-si.day.glb", {"m_ice": 1}, 3.64),
    ("seaIce.siconca.tavg-u-hxy-u.mon.glb", {"ci": 0.25}, 25.0),
    ("seaIce.sidconcdyn.tavg-u-hxy-sea.mon.glb", {"sidc_dyn": 3e-7, "sidc_cut": -1e-7}, 2e-7),
    ("seaIce.sidmassdyn.tavg-u-hxy-si.mon.glb", {"sidm_dyn": 3e-5, "sidm_cut": -1e-5}, 2e-5),
    ("seaIce.sisndmassdyn.tavg-u-hxy-si.mon.glb", {"sisn_dyn": 3e-6, "sisn_cut": -1e-6}, 2e-6),
    ("land.cVeg.tavg-u-hxy-lnd.mon.glb", {"cVeg": 12.5}, 12.5),  # already kg
    ("land.gpp.tavg-u-hxy-lnd.mon.glb", {"gpp": 3e-8}, 3e-8),  # already kg a second
]


def units(name):
    """The units the reader gives ``name`` its values in."""
    name = name.partition("@")[0]
    declared = VARIABLES.get(name, {})
    return declared.get("units_correction", {}).get("units") or declared.get("units") or UNITS[name]


@pytest.mark.parametrize(("branded", "inputs", "want"), CASES, ids=[c[0] for c in CASES])
def test_a_recipe_gives_the_number_worked_out_by_hand(branded, inputs, want):
    cell = {"lat": ("cell", [0.0]), "lon": ("cell", [0.0])}
    data = xr.Dataset(coords=cell)
    for name, value in inputs.items():
        data[name] = ("cell", np.array([float(value)]), {"units": units(name)})
        if name in ("tisr", "tsr"):
            data[name].attrs["accumulated"] = "1h"
    spec = compile_variable(
        branded, horizontal="unstructured_xy", kinds=CLAIMS, levels={"olevel": "depth_coord"}
    )
    out = evaluate(parse(RECIPES[branded], set(inputs), OPS), data, OPS, "out")["out"]
    got = conversion(out.attrs["units"], spec.units, layer="finish").apply(out)
    assert got.values.tolist() == pytest.approx([want], rel=1e-12)


# At a depth: the depths of the inputs, their values there, and the result
DEPTHS = [
    # 3e-3 mmol at 90 m and 1e-3 at 110 m are 2e-6 mol at 100 m
    ("ocnBgchem.expc.tavg-d100m-hxy-sea.mon.glb", [90, 110], {"expC": [3e-3, 1e-3]}, 2e-6),
    ("ocnBgchem.expcalc.tavg-d100m-hxy-sea.mon.glb", [90, 110], {"expCalc": [3e-3, 1e-3]}, 2e-6),
    ("ocnBgchem.epn.tavg-d100m-hxy-sea.mon.glb", [90, 110], {"expN": [3e-3, 1e-3]}, 2e-6),
    ("ocnBgchem.epsi.tavg-d100m-hxy-sea.mon.glb", [90, 110], {"expSi": [3e-3, 1e-3]}, 2e-6),
    # a quarter of the way from 975 to 1075 m
    ("ocnBgchem.expc.tavg-d1000m-hxy-sea.mon.glb", [975, 1075], {"expC": [4e-3, 0]}, 3e-6),
    ("ocnBgchem.expcalc.tavg-d1000m-hxy-sea.mon.glb", [975, 1075], {"expCalc": [4e-3, 0]}, 3e-6),
    # 25 of the 35 m from 175 to 210 m
    ("ocnBgchem.o2.tavg-op20bar-hxy-sea.day.glb", [175, 210], {"O2": [100, 170]}, 0.15),
    ("ocean.thetao.tavg-op20bar-hxy-sea.day.glb", [175, 210], {"temp": [12, 5]}, 7),
    ("ocnBgchem.ph.tavg-op20bar-hxy-sea.day.glb", [175, 210], {"pH": [8.1, 7.4]}, 7.6),
    ("ocnBgchem.co3.tavg-op20bar-hxy-sea.day.glb", [175, 210], {"CO3": [0.1, 0.17]}, 0.15),
    ("ocnBgchem.co3satarag.tavg-op20bar-hxy-sea.day.glb", [175, 210], {"CO3satA": [0, 0.7]}, 0.5),
    (
        "ocnBgchem.chl.tavg-op20bar-hxy-sea.day.glb",
        [175, 210],
        {"PhyChl": [0, 0.7], "DiaChl": [0.7, 0]},
        7e-7,
    ),
    (
        "ocnBgchem.phyc.tavg-op20bar-hxy-sea.day.glb",
        [175, 210],
        {"PhyC": [0, 7], "DiaC": [7, 14]},
        0.017,
    ),
]


@pytest.mark.parametrize(("branded", "depths", "inputs", "want"), DEPTHS, ids=lambda x: str(x)[:45])
def test_a_value_at_a_depth_worked_out_by_hand(branded, depths, inputs, want):
    attrs = {"units": "m", "positive": "down", "level_kind": "depth"}
    data = xr.Dataset(
        coords={
            "lat": ("cell", [0.0]),
            "lon": ("cell", [0.0]),
            "level": ("level", np.array(depths, "float64"), attrs),
        }
    )
    stream = "@fesom_day_200" if ".day." in branded else ""
    for name, values in inputs.items():
        x = np.array([values], "float64")
        data[name + stream] = (("cell", "level"), x, {"units": units(name)})
    spec = compile_variable(branded, horizontal="unstructured_xy", kinds=CLAIMS)
    recipe = parse(RECIPES[branded], {n + stream for n in inputs}, OPS)
    out = evaluate(recipe, data, OPS, "out")["out"]
    got = conversion(out.attrs["units"], spec.units, layer="finish").apply(out)
    assert got.values.tolist() == pytest.approx([want], rel=1e-12)


@pytest.mark.parametrize(("output", "name"), [("limndiat", "limNd"), ("limfediat", "limFed")])
def test_the_limitation_of_diatoms_worked_out_by_hand(output, name):
    """Down to 100 m: 60 m with 2 mmol of carbon and 40 m with 0.5; the layer below isn't in it."""
    attrs = {"units": "m", "positive": "down", "level_kind": "depth"}
    data = xr.Dataset(
        {"level_bounds": (("level", "bound"), [[0.0, 60.0], [60.0, 100.0], [100.0, 200.0]])},
        coords={
            "lat": ("cell", [0.0]),
            "lon": ("cell", [0.0]),
            "level": ("level", [30.0, 80.0, 150.0], attrs),
        },
    )
    inputs = {name: [0.2, 0.9, 1.0], "DiaC": [2, 0.5, 9], "hnode": [60, 40, 100]}
    for v, values in inputs.items():
        data[v] = (("cell", "level"), np.array([values], "float64"), {"units": units(v)})
    recipe = parse(RECIPES[f"ocnBgchem.{output}.tavg-u-hxy-sea.mon.glb"], set(inputs), OPS)
    out = evaluate(recipe, data, OPS, "out")["out"]
    assert out.values.tolist() == pytest.approx([(0.2 * 120 + 0.9 * 20) / 140], rel=1e-12)
    assert out.attrs["units"] == "1"
