"""Transports of the ocean across latitudes, and its overturning: the paths through FESOM's
triangles, with flows whose transport is known, and a run from the model's files to checked
output."""

from dataclasses import replace

import awiesm3
import numpy as np
import pytest
import xarray as xr
from awiesm3.fesom_paths import (
    BASIN_NUMBERS,
    LATITUDES,
    OCEANS,
    RADIUS,
    corners,
    on_sphere,
    paths,
    places,
)
from awiesm3.fesom_triangles import FESOM_TRIANGLES
from test_run import runfile
from xios_files import (
    CLASSES,
    CORE3,
    mesh_diag,
    nodes_on_sphere,
    triangle_diag,
    triangle_mesh,
    write_basins,
    write_fesom,
)

from mipwright.errors import MipwrightError
from mipwright.recipe.operations import (
    across_latitudes,
    overturning_by_density,
    through_openings,
)
from mipwright.run import run
from mipwright.runfile import RunFile

HEAT = "ocean.hfbasin.tavg-u-hyb-sea.mon.glb"
SALT = "ocean.sltbasin.tavg-u-hyb-sea.mon.glb"
OVERTURNING = "ocean.msftm.tavg-ol-hyb-sea.mon.glb"
EDDIES = "ocean.msftmmpa.tavg-ol-hyb-sea.mon.glb"
BY_DENSITY = "ocean.msftm.tavg-rho-hyb-sea.mon.glb"
EDDIES_BY_DENSITY = "ocean.msftmmpa.tavg-rho-hyb-sea.mon.glb"
ATLANTIC, PACIFIC = BASIN_NUMBERS["atlantic_ocean"], BASIN_NUMBERS["pacific_ocean"]


def crossing(flow, across):
    """What a flow (triangle, 2) carries across: by basin and latitude."""
    east, north = (xr.DataArray(flow[:, k], dims="cell") for k in (0, 1))
    return across_latitudes(east, north, across).values


def around(lat, lon, nodes, psi):
    """The flow along the lines of equal ``psi`` (given at the nodes): it has no divergence, and
    between two points it carries the difference of ``psi``."""
    p = corners(lat, lon, nodes)
    (ax, ay), (bx, by) = (np.moveaxis(p[:, k] - p[:, 0], -1, 0) for k in (1, 2))
    a, b = (psi[nodes[:, k]] - psi[nodes[:, 0]] for k in (1, 2))
    size = ax * by - ay * bx
    dx, dy = (a * by - b * ay) / size, (b * ax - a * bx) / size
    return np.stack([-dy, dx], axis=-1)


def globe():
    return triangle_mesh(20)


def fine():
    """One degree wide, from 80 S to 80 N."""
    return triangle_mesh(2 * 360 * 160, 360)


def strip():
    """A sea of 60 degrees of longitude, with coasts in the west and the east."""
    lat, lon, nodes = triangle_mesh(2 * 72 * 40, 72)
    return lat, lon, nodes[(np.abs(lon[nodes]) <= 30).all(axis=1)]


def test_a_flow_without_divergence_adds_up_to_0():
    lat, lon, nodes = globe()
    psi = np.random.default_rng(1).normal(size=lat.size)
    flow = around(lat, lon, nodes, psi)
    across = paths(lat, lon, nodes, np.full(lat.size, ATLANTIC))
    got = crossing(flow, across)[2]
    inside = np.abs(LATITUDES) < 80
    np.testing.assert_allclose(got[inside], 0, atol=1e-9)
    assert np.isnan(got[~inside]).all()  # no node is farther north
    turned = np.stack([flow[:, 1], -flow[:, 0]], axis=-1)  # as if on a grid turned by 90 degrees
    assert np.abs(crossing(turned, across)[2][inside]).min() > 1e-3


def test_between_two_coasts_it_is_the_difference_between_them():
    """``psi`` is 1 on the western coast and 4 on the eastern one."""
    lat, lon, nodes = strip()
    used = np.unique(nodes)
    ring = np.round(lat, 6)
    psi = np.random.default_rng(1).normal(size=lat.size)
    for one in np.unique(ring[used]):
        row = used[ring[used] == one]
        psi[row[lon[row].argmin()]], psi[row[lon[row].argmax()]] = 1.0, 4.0
    across = paths(lat, lon, nodes, np.full(lat.size, PACIFIC))
    got = crossing(around(lat, lon, nodes, psi), across)
    inside = np.abs(LATITUDES) < 80
    np.testing.assert_allclose(got[1:, inside], 3.0)
    assert np.isnan(got[0]).all()  # no Atlantic


def test_a_flow_to_the_north_crosses_the_whole_circle():
    lat, lon, nodes = fine()
    across = paths(lat, lon, nodes, np.full(lat.size, ATLANTIC))
    got = crossing(np.tile([0.0, 2.0], (len(nodes), 1)), across)[2]
    inside = np.abs(LATITUDES) < 80
    want = 2 * 2 * np.pi * RADIUS * np.cos(np.deg2rad(LATITUDES))
    np.testing.assert_allclose(got[inside], want[inside], rtol=0.01)
    east = crossing(np.tile([2.0, 0.0], (len(nodes), 1)), across)[2]
    assert np.abs(east[inside]).max() < 1e-6 * want.max()


def test_two_basins_that_touch_have_no_value_there():
    """The Atlantic is west of 0 E, the Pacific east of it, with land between them in the north."""
    lat, lon, nodes = strip()
    ocean = np.where(lon < 0, ATLANTIC, PACIFIC)
    both = (ocean[nodes] == ATLANTIC).any(axis=1) & (ocean[nodes] == PACIFIC).any(axis=1)
    nodes = nodes[~(both & (lat[nodes] > 0).any(axis=1))]
    got = paths(lat, lon, nodes, ocean)
    closed = got["path_closed"].values.T
    inside = np.abs(LATITUDES) < 80
    touching = inside & (LATITUDES < -4)  # rows are 4 degrees apart
    assert not closed[:2, touching].any()
    assert closed[:, inside & (LATITUDES > 0)].all()
    assert closed[2, inside].all()
    flow = np.tile([0.0, 1.0], (len(nodes), 1))
    west, east, everywhere = crossing(flow, got)
    north = inside & (LATITUDES > 0)
    np.testing.assert_allclose(west[north] + east[north], everywhere[north])


@pytest.mark.parametrize(
    ("sea", "ocean"),
    [
        ("mediterranean_sea", "atlantic_ocean"),
        ("black_sea", "atlantic_ocean"),
        ("baltic_sea", "atlantic_ocean"),
        ("hudson_bay", "atlantic_ocean"),
        ("red_sea", "indian_ocean"),
    ],
)
def test_a_sea_with_its_own_number_belongs_to_the_ocean_it_opens_to(sea, ocean):
    """A mask can name the sea or count it to its ocean: the transports are the same."""
    lat, lon, nodes = strip()
    counted = np.full(lat.size, BASIN_NUMBERS[ocean])
    named = np.where((lon > 10) & (np.abs(lat - 40) < 10), BASIN_NUMBERS[sea], counted)
    assert (named != counted).any()
    want, got = (paths(lat, lon, nodes, mask) for mask in (counted, named))
    basin = list(OCEANS).index(
        "atlantic_arctic_ocean" if ocean[0] == "a" else "indian_pacific_ocean"
    )
    assert want["path_closed"].values[np.abs(LATITUDES) < 80, basin].all()
    xr.testing.assert_identical(got, want)
    xr.testing.assert_identical(places(lat, named), places(lat, counted))


def test_the_pieces_are_the_ways_from_the_middle_to_the_cut_sides():
    """One triangle around 0 N 0 E, by hand: the node in the north has two sides that are cut."""
    lat, lon = np.array([1.0, -1.0, -1.0]), np.array([0.0, 1.0, -1.0])
    got = paths(lat, lon, np.array([[0, 1, 2]]), np.full(3, ATLANTIC), np.array([0.0]))
    assert got["path_cell"].values.tolist() == [0, 0]
    degree = RADIUS * np.pi / 180
    # to the middles of the sides, half a degree to the east and to the west
    np.testing.assert_allclose(got["path_northward"].values, 0.5 * degree, rtol=1e-3)
    np.testing.assert_allclose(np.abs(got["path_eastward"].values), degree / 3, rtol=1e-3)
    assert got["path_eastward"].values.sum() == pytest.approx(0, abs=1e-3 * degree)


def test_every_basin_of_the_table_and_no_other():
    assert {n for names in OCEANS.values() for n in names} == set(BASIN_NUMBERS)
    np.testing.assert_allclose(np.linalg.norm(on_sphere(LATITUDES, LATITUDES), axis=-1), 1)


def flow_into(lat, lon, nodes, flow):
    """What a flow (triangle, 2) brings to each node: through the lines from the middle of a
    triangle to the middles of its sides, each between two nodes."""
    at = corners(lat, lon, nodes)
    into = np.zeros(lat.size)
    for one, two in ((0, 1), (1, 2), (2, 0)):
        x, y = np.moveaxis((at[:, one] + at[:, two]) / 2, -1, 0)
        through = flow[:, 0] * y - flow[:, 1] * x  # to the right of the line
        dx, dy = np.moveaxis(at[:, one] - at[:, two], -1, 0)
        through = through * np.sign(y * dx - x * dy)  # to node one
        np.add.at(into, nodes[:, one], through)
        np.add.at(into, nodes[:, two], -through)
    return into


def test_the_cells_and_the_openings_say_the_same_as_the_paths():
    """The Atlantic and the Pacific touch north of 60 N only, as at the Bering Strait. Any flow at
    all, also one with divergence: what flows into the cells north of a latitude came across it, or
    through the opening."""
    lat, lon, nodes = strip()
    ocean = np.where(lon < 0, ATLANTIC, PACIFIC)
    both = (ocean[nodes] == ATLANTIC).any(axis=1) & (ocean[nodes] == PACIFIC).any(axis=1)
    nodes = nodes[~(both & (lat[nodes] < 60).any(axis=1))]
    flow = np.random.default_rng(1).normal(size=(len(nodes), 2))
    across = paths(lat, lon, nodes, ocean)
    assert across["path_closed"].values.T[:, (LATITUDES > -80) & (LATITUDES < 56)].all()
    share = np.array([0.2, 0.5, 0.3])
    level = xr.DataArray([0.0, 30.0, 40.0], dims="level", attrs={"level_kind": "sigma2"})
    split = xr.DataArray(share[:, None], dims=("level", "cell"), coords={"level": level})
    east, north = (xr.DataArray(flow[:, k], dims="cell") for k in (0, 1))
    openings = through_openings(east, north, split.isel(cell=np.zeros(len(nodes), int)), across)
    assert np.nanmax(np.abs(openings.isel(path_basin=2))) == 0  # all oceans have no opening
    assert np.nanmin(np.abs(openings.isel(path_basin=0, path_latitude=90))) > 0
    into = split.isel(cell=np.zeros(lat.size, int)) * flow_into(lat, lon, nodes, flow)
    got = overturning_by_density(into, openings, places(lat, ocean))
    want = -crossing(flow, across)
    np.testing.assert_allclose(got.isel(level=0).values, want, rtol=1e-9, atol=1e-6)
    np.testing.assert_allclose(got.isel(level=1).values, want * (0.3 + 0.5), atol=1e-6)


UPPER, LOWER = np.abs(CORE3)[:-1], np.abs(CORE3)[1:]
FIRST = np.where(np.arange(20) == 7, 3, 1)  # one triangle under an ice shelf
LAST = np.where(np.arange(20) == 4, 5, 47)  # and one in shallow water
WATER = (np.arange(1, 48) >= FIRST[:, None]) & (np.arange(1, 48) <= LAST[:, None])
DEPTH = (WATER * (LOWER - UPPER)).sum(axis=1)
SHEAR = np.where(UPPER < 1000, 0.05, -0.02)  # north in the upper ocean, south below


def outdata(base, ocean="atlantic_ocean"):
    triangle_diag(base / "mesh", interfaces=CORE3, layers=(FIRST, LAST))
    attrs = {"flag_values": np.array([1], "int32"), "flag_meanings": ocean}
    basin = xr.Dataset({"basin": ("ncells", np.ones(12, "int32"), attrs)})
    basin.to_netcdf(base / "mesh" / "basin_mask.nc")
    month = np.arange(1.0, 13.0)[:, None, None]
    for name, units, value in (
        ("utemp", "m s-1 degC", 0.3),
        ("vtemp", "m s-1 degC", 0.2),
        ("usalt", "m s-1 psu", 1.0),
        ("vsalt", "m s-1 psu", 3.0),
        ("u_sea", "m s-1", 0.1),
        ("v_sea", "m s-1", SHEAR),
        ("bolus_u", "m s-1", 0.01),
        ("bolus_v", "m s-1", -SHEAR / 10),
    ):
        field = np.where(WATER, value, np.nan)[None] * month
        write_fesom(base / "outdata", name, units, interfaces=CORE3, value=field)


def outcomes(tmp_path, select=(HEAT, SALT)):
    grids = {"core3_triangles": str(tmp_path / "mesh"), "core3": str(tmp_path / "nodes")}
    given = {"directory": "outdata", "years": [1850, 1850], "grids": grids}
    loaded = RunFile.load(runfile(tmp_path, input=given, select=list(select)))
    return {o.branded: o for o in run(loaded)}


def test_from_the_files_to_checked_output(tmp_path):
    outdata(tmp_path)
    found = outcomes(tmp_path)
    assert {b: (o.error, o.warnings) for b, o in found.items()} == {
        HEAT: (None, ()),
        SALT: (None, ()),
    }
    lat, lon, nodes = triangle_mesh()
    across = paths(lat, lon, nodes, np.full(12, ATLANTIC))
    month = np.arange(1.0, 13.0)[:, None, None]
    for branded, name, units, flow, factor in (
        (HEAT, "hfbasin", "W", (0.3, 0.2), 4.2e6),
        (SALT, "sltbasin", "kg s-1", (1.0, 3.0), 1.030),  # 1030 kg m-3, and 1E-03 of it is salt
    ):
        want = crossing(DEPTH[:, None] * flow, across) * factor * month
        with xr.open_dataset(found[branded].path) as ds:
            assert ds.attrs["grid_label"] == "g262"
            assert ds[name].dims == ("time", "basin", "lat")
            assert ds[name].attrs["units"] == units
            assert "equal density" in ds[name].attrs["comment"]
            assert [n.decode() for n in ds["sector"].values] == list(OCEANS)
            np.testing.assert_allclose(ds["lat"].values, LATITUDES)
            np.testing.assert_allclose(ds["lat_bnds"].values[[0, -1]], [[-90, -89], [89, 90]])
            np.testing.assert_allclose(ds[name].values, want, rtol=1e-5)
            assert np.isfinite(ds[name].values[:, 0]).sum() == 12 * 160


def test_the_overturning_with_and_without_the_flow_that_is_resolved(tmp_path):
    outdata(tmp_path)
    found = outcomes(tmp_path, (OVERTURNING, EDDIES))
    assert {b: (o.error, o.warnings) for b, o in found.items()} == {
        OVERTURNING: (None, ()),
        EDDIES: (None, ()),
    }
    lat, lon, nodes = triangle_mesh()
    across = paths(lat, lon, nodes, np.full(12, ATLANTIC))
    size = WATER * (LOWER - UPPER)
    share = np.tril(np.ones((47, 47)), -1).T + np.eye(47) / 2  # what is below the middle of a layer
    month = np.arange(1.0, 13.0)[:, None, None, None]
    for branded, name, east, north in (
        (OVERTURNING, "msftm", 0.11, 0.9 * SHEAR),
        (EDDIES, "msftmmpa", 0.01, -SHEAR / 10),
    ):
        each = [
            crossing(np.stack([(size * v) @ share[k] for v in (east, north)], axis=-1), across)
            for k in range(47)
        ]
        want = -1030 * np.stack(each, axis=1)
        with xr.open_dataset(found[branded].path) as ds:
            assert ds.attrs["grid_label"] == "g262"
            assert ds[name].dims == ("time", "basin", "lev", "lat")
            assert ds[name].attrs["units"] == "kg s-1"
            np.testing.assert_allclose(ds["lev_bnds"].values, np.stack([UPPER, LOWER], axis=1))
            np.testing.assert_allclose(ds[name].values, want * month, rtol=1e-4, atol=1)
            assert np.isfinite(ds[name].values[:, 0]).sum() == 12 * 47 * 160


def test_the_overturning_in_classes_of_density(tmp_path):
    outdata(tmp_path)
    write_basins(mesh_diag(tmp_path / "nodes", CORE3), flags={1: "atlantic_ocean"})
    lat = nodes_on_sphere(6)[0]
    base = np.arange(6)[:, None] + 10.0 * np.arange(6)  # node by class
    month = np.arange(1.0, 13.0)[:, None, None]
    for name, factor in (("std_dens_DIV", 1.0), ("std_dens_DIVbolus", 0.1)):
        write_fesom(tmp_path / "outdata", name, "m3 s-1", value=factor * base * month)
    write_fesom(tmp_path / "outdata", "std_dens_H", "m", value=10.0)
    found = outcomes(tmp_path, (BY_DENSITY, EDDIES_BY_DENSITY))
    assert [o.error for o in found.values()] == [None, None]
    assert all("through_openings is not linear" in w for o in found.values() for w in o.warnings)
    edges = 1000 + np.array([0, 15, 30.27778, 32.77778, 36, 38.5, 40])
    rho = 1000 + np.array(CLASSES)
    want = -np.einsum("kj,nj,nl->kl", np.triu(np.ones((6, 6))), base, lat[:, None] > LATITUDES)
    for branded, name, factor in ((BY_DENSITY, "msftm", 1.1), (EDDIES_BY_DENSITY, "msftmmpa", 0.1)):
        with xr.open_dataset(found[branded].path) as ds:
            assert ds.attrs["grid_label"] == "g262"
            assert ds[name].dims == ("time", "basin", "rho", "lat")
            assert ds[name].attrs["units"] == "kg s-1"
            assert "Bering Strait" in ds[name].attrs["comment"]
            np.testing.assert_allclose(ds["rho"].values, rho)
            np.testing.assert_allclose(ds["rho_bnds"].values[:, 1], edges[1:], atol=1e-6)
            there = np.isfinite(ds[name].values[0, 2, 0])
            assert there.sum() == 160  # where the triangles go
            got = ds[name].values[:, 2][..., there]
            np.testing.assert_allclose(got, 1030 * factor * want[:, there] * month, rtol=1e-4)


@pytest.mark.parametrize(
    ("latitudes", "says"),
    [
        (LATITUDES + 0.25, "its path_latitude values are not those of the other inputs"),
        (np.arange(-89.0, 90.0, 2), "180 on path_latitude, the other inputs 90"),
    ],
)
def test_the_two_grids_need_the_same_latitudes(tmp_path, monkeypatch, latitudes, says):
    """The latitudes of the nodes were lost on the way, and the values were wrong."""
    outdata(tmp_path)
    write_basins(mesh_diag(tmp_path / "nodes", CORE3), flags={1: "atlantic_ocean"})
    write_fesom(tmp_path / "outdata", "std_dens_DIV", "m3 s-1", value=1.0)
    write_fesom(tmp_path / "outdata", "std_dens_DIVbolus", "m3 s-1", value=1.0)
    write_fesom(tmp_path / "outdata", "std_dens_H", "m", value=10.0)
    monkeypatch.setattr(
        "awiesm3.fesom_mesh.places", lambda lat, ocean: places(lat, ocean, latitudes)
    )
    [found] = outcomes(tmp_path, (BY_DENSITY,)).values()
    assert found.error is not None and says in str(found.error)


def test_without_a_mask_of_the_basins_it_says_so(tmp_path):
    outdata(tmp_path)
    (tmp_path / "mesh" / "basin_mask.nc").unlink()
    for outcome in outcomes(tmp_path).values():
        assert outcome.error is not None
        assert "no basin_mask.nc in" in str(outcome.error)


def test_the_layers_of_a_mesh_without_them_are_refused(tmp_path):
    path = triangle_diag(tmp_path / "mesh") / "fesom.mesh.diag.nc"
    with xr.open_dataset(path) as ds:
        changed = ds.load().drop_vars("nlevels")
    changed.to_netcdf(path)
    grid = awiesm3.model().grids["core3_triangles"]
    with pytest.raises(MipwrightError, match="no nlevels"):
        FESOM_TRIANGLES.geometry(replace(grid, path=str(path.parent)), None)
