"""Runs over the year 2262, in which numpy's nanoseconds end. The files before and after it have to
get the same type of date, or their times can't be put in one order."""

import numpy as np
import pytest
import xarray as xr
from test_run import IDENTITY, TAS, TASMAX, runfile
from test_subdaily import SNAPSHOTS
from xios_files import DATES, mesh_diag, subdaily, write, write_fesom, write_native

from mipwright.run import run
from mipwright.runfile import RunFile

ZOS = "ocean.zos.tavg-u-hxy-sea.mon.glb"
CONTROL = {**IDENTITY, "experiment_id": "esm-piControl"}  # may have any years


def written(base, select, years, **more) -> xr.Dataset:
    given = {"directory": "outdata", "years": years, **more}
    [outcome] = run(RunFile.load(runfile(base, select=[select], input=given, identity=CONTROL)))
    assert outcome.error is None and outcome.path is not None
    with xr.open_dataset(outcome.path, decode_times=DATES) as ds:
        return ds.load()


def check_means(ds: xr.Dataset, starts: np.ndarray) -> None:
    """The means' intervals begin at ``starts`` and go on to 2263, without a gap."""
    edges = np.append(starts, np.datetime64("2263-01-01")).astype("datetime64[us]")
    np.testing.assert_array_equal(ds["time_bnds"].values, np.stack([edges[:-1], edges[1:]], 1))
    np.testing.assert_array_equal(ds["time"].values, edges[:-1] + np.diff(edges) / 2)


@pytest.mark.parametrize(
    ("select", "step", "ratio"), [(TAS, "M", 290 / 280), (TASMAX, "D", 290 / 280), (ZOS, "M", 11)]
)
def test_means_and_maxima_over_2262(tmp_path, select, step, ratio):
    """Each year has its own number, so that a year in the wrong place shows."""
    more = {}
    if select == ZOS:
        more = {"grids": {"core3": str(mesh_diag(tmp_path / "core3"))}}
    outdata = tmp_path / "outdata"
    pattern = np.array([0.5, 1.0, -0.5, 0.25, 2.0, -1.0])
    for year, value in ((2261, 280.0), (2262, 290.0)):
        if select == TAS:
            write(outdata, "2t", "K", year=year, value=value)
        elif select == TASMAX:
            write_native(outdata, "tasmax", year=year, value=value)
        else:
            write_fesom(outdata, "ssh", "m", year=year, value=pattern * (value - 279))
    ds = written(tmp_path, select, [2261, 2262], **more)
    check_means(ds, np.arange("2261-01", "2263-01", dtype=f"datetime64[{step}]"))
    x = ds[select.split(".")[1]]
    first, second = (float(x[x["time"].dt.year == year].max()) for year in (2261, 2262))
    assert second / first == pytest.approx(ratio, rel=1e-4)


def test_snapshots_of_2262_with_the_first_one_in_the_file_before(tmp_path):
    name = "2t@oifs_3h_pt"
    for year, month, value in ((2261, 12, 280.0), (2262, None, 290.0)):
        options = {**subdaily("oifs_3h_pt"), "month": month}
        write_native(tmp_path / "outdata", name, year=year, value=value, **options)
    ds = written(tmp_path, SNAPSHOTS, [2262, 2262])
    want = np.arange("2262-01-01T00", "2263-01-01T00", 3, dtype="datetime64[h]")
    np.testing.assert_array_equal(ds["time"].values, want)
    assert ds["tas"].isel(time=slice(2)).mean("i").values.tolist() == [280.0, 290.0]
