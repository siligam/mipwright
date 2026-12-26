"""Step by step with AWI-ESM3's plugin (``mipwright.interactive``): the same outputs as a run."""

import contextlib
import io
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import xarray as xr
import yaml
from test_run import RSUT, TAS, outdata, runfile
from xios_files import mesh_diag, write_fesom

from mipwright.errors import MipwrightError
from mipwright.interactive import Workbench
from mipwright.run import run
from mipwright.runfile import RunFile
from mipwright.units import conversion

ROOT = Path(__file__).parents[3]
PAGE = (ROOT / "docs" / "using" / "python.md").read_text("utf-8")
PP = "ocnBgchem.pp.tavg-ol-hxy-sea.mon.glb"
VOLCELLO = "ocean.volcello.ti-ol-hxy-sea.fx.glb"
ZOSTOGA = "ocean.zostoga.tavg-u-hm-sea.mon.glb"
BAND = "ocean.zos.tavg-u-hxy-sea.mon.30S-90S"


def files(folder: Path, *names: str) -> list[Path]:
    """The files of the variables ``names``."""
    return sorted(p for n in names for p in folder.rglob(f"*{n}[_.]*"))


def same_as_a_run(rf: RunFile, bench: Workbench, inputs: dict[str, list[Path]]) -> None:
    """Every output is what ``run`` writes, and its file passes ``check`` too."""
    for outcome in run(rf):
        assert outcome.error is None and outcome.path is not None
        name = outcome.branded
        out = bench.make(name, bench.read(name, inputs[name])).mip.view(name)
        assert out[name.split(".")[1]].chunks is not None  # nothing computed yet
        assert out.mip.check(name).ok
        with xr.open_dataset(outcome.path) as written:
            xr.testing.assert_equal(out.load(), written.load())
            assert written.mip.check(name).ok


def test_the_atmosphere_is_what_run_writes(tmp_path):
    folder = outdata(tmp_path, years=(1850,))
    given = {"directory": "outdata", "years": [1850, 1850]}
    rf = RunFile.load(runfile(tmp_path, select=[TAS, RSUT], input=given))
    inputs = {TAS: files(folder, "2t"), RSUT: files(folder, "tisr", "tsr")}
    same_as_a_run(rf, Workbench("awiesm3-lr", rf.recipes), inputs)


def test_the_ocean_is_what_run_writes(tmp_path):
    mesh = mesh_diag(tmp_path / "core3")
    folder = tmp_path / "outdata"
    for name in ("NPPn3D", "NPPd3D"):
        write_fesom(folder, name, "mmolC/m2/d")
    write_fesom(folder, "ssh", "m")
    given = {"directory": "outdata", "years": [1850, 1850], "grids": {"core3": str(mesh)}}
    path = runfile(tmp_path, input=given, select=[PP, VOLCELLO, ZOSTOGA, BAND])
    recipes = yaml.safe_load((tmp_path / "recipes.yaml").read_text())
    recipes |= {ZOSTOGA: "time_mean(global_mean(ssh, cell_area))", BAND: "time_mean(ssh)"}
    (tmp_path / "recipes.yaml").write_text(yaml.safe_dump(recipes))
    rf = RunFile.load(path)
    ssh = files(folder, "ssh")
    inputs = {PP: files(folder, "NPPn3D", "NPPd3D"), VOLCELLO: [], ZOSTOGA: ssh, BAND: ssh}
    same_as_a_run(rf, Workbench("awiesm3-lr", rf.recipes, grids={"core3": mesh}), inputs)


def test_what_can_go_wrong(tmp_path):
    folder = outdata(tmp_path, years=(1850,))
    bench = Workbench("awiesm3-lr", {TAS: "`2t`", RSUT: "tisr - tsr"})
    data = bench.read(TAS, files(folder, "2t"))
    with pytest.raises(MipwrightError, match="the data has no tisr, tsr; read it again"):
        bench.make(RSUT, data)
    with pytest.raises(MipwrightError, match="J m-2 is missing a time division"):
        bench.make(RSUT, bench.read(RSUT, files(folder, "tisr", "tsr")))
    with pytest.raises(MipwrightError, match="1 input file"):
        bench.read(TAS, [folder / "nope.nc"])
    with pytest.raises(MipwrightError, match="no files given"):
        bench.read(TAS)
    with pytest.raises(MipwrightError, match=r"no recipe for atmos\.nope"):
        bench.read("atmos.nope", files(folder, "2t"))
    with pytest.raises(MipwrightError, match=r"grids\.nope: awiesm3-lr has no grid"):
        Workbench("awiesm3-lr", {}, grids={"nope": tmp_path})


def test_salinity_in_psu():
    """What the page warns about: with cf-xarray, 35 psu is 35 and not 35 grams per kilogram."""
    pytest.importorskip("cf_xarray.units")
    pytest.importorskip("pint_xarray")
    psu = xr.DataArray([35.0], dims="time", attrs={"units": "psu"})
    one = psu.pint.quantify().pint.to("1").pint.dequantify("cf")
    assert (one.item(), one.attrs["units"]) == (35.0, "1")
    assert conversion("1", "1E-03", layer="finish").scale == pytest.approx(1000)
    with pytest.raises(MipwrightError, match="practical salinity is 1E-03"):
        conversion("psu", "1E-03", layer="finish")


def test_the_page(tmp_path, monkeypatch):
    """The code on docs/using/python.md runs, and prints what the page shows."""
    for path in (ROOT / "examples" / "quickstart").iterdir():
        if path.is_file():
            shutil.copy(path, tmp_path)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("MPLBACKEND", "Agg")  # the plot needs no screen
    subprocess.run([sys.executable, "make_sample.py"], check=True, capture_output=True)
    names: dict[str, object] = {}
    compared = 0
    for code, shown in re.findall(
        r"^```python\n(.*?)^```\n(?:\n```text\n(.*?)^```)?", PAGE, re.DOTALL | re.MULTILINE
    ):
        if "/path/to" in code:
            continue
        printed = io.StringIO()
        with contextlib.redirect_stdout(printed):
            exec(code, names)
        if shown:
            assert printed.getvalue().startswith(shown), code
            compared += 1
    assert compared == 11
    again, made = names["again"], names["made"]
    assert isinstance(again, xr.Dataset) and isinstance(made, xr.Dataset)
    xr.testing.assert_allclose(again, made)
