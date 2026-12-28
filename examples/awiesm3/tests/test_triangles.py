"""Fields on the triangles of FESOM's mesh: the grid from the mesh's file, the reader, and runs from
the model's files to checked output."""

from dataclasses import replace

import awiesm3
import numpy as np
import pytest
import xarray as xr
from awiesm3.fesom_triangles import FESOM_TRIANGLES, anticlockwise, on_sphere
from awiesm3.reader import READER
from test_run import runfile
from xios_files import mesh_diag, triangle_diag, triangle_mesh, variable, write_fesom

from mipwright.diagnose import diagnose
from mipwright.errors import MipwrightError
from mipwright.run import run
from mipwright.runfile import RunFile

GRID = awiesm3.model().grids["core3_triangles"]
MONTHLY = "ocean.tauuo.tavg-u-hxy-sea.mon.glb"
NORTHWARD = "ocean.tauvo.tavg-u-hxy-sea.mon.glb"


def geometry_of(mesh):
    return FESOM_TRIANGLES.geometry(replace(GRID, path=str(mesh)), None)


def cells(mesh):
    return geometry_of(mesh).coords


def run_file(tmp_path, select, **changes):
    grids = {"core3_triangles": str(tmp_path / "mesh"), "core3": str(tmp_path / "core3")}
    given = {"directory": "outdata", "years": [1850, 1850], "grids": grids}
    return RunFile.load(runfile(tmp_path, input=given, select=select, **changes))


def test_the_test_mesh_covers_the_sphere_once():
    lat, lon, faces = triangle_mesh()
    corner = on_sphere(lat[faces], lon[faces])
    a, b, c = (corner[:, k] for k in range(3))
    volume = np.einsum("ij,ij->i", a, np.cross(b, c))
    shared = [np.einsum("ij,ij->i", p, q) for p, q in ((a, b), (b, c), (c, a))]
    solid = 2 * np.arctan2(np.abs(volume), 1 + sum(shared))
    assert (volume < 0).all()  # clockwise, as FESOM's
    assert solid.sum() == pytest.approx(4 * np.pi)


def test_corners_come_from_the_nodes_anticlockwise_and_centres_are_the_middle(tmp_path):
    coords = cells(triangle_diag(tmp_path / "mesh"))
    lat, lon, faces = triangle_mesh()
    have_lat, have_lon = coords["lat_vertices"].values, coords["lon_vertices"].values
    assert have_lat.shape == (20, 3)
    assert anticlockwise(have_lat, have_lon).all()
    for k, nodes in enumerate(faces):  # the same three corners, whatever their order
        assert sorted(zip(have_lat[k], have_lon[k], strict=True)) == sorted(
            zip(lat[nodes], lon[nodes], strict=True)
        )
    centre = on_sphere(coords["lat"].values, coords["lon"].values)
    corner = on_sphere(have_lat, have_lon)
    np.testing.assert_allclose(np.linalg.norm(centre, axis=1), 1)
    apart = np.einsum("ij,ikj->ik", centre, corner)
    np.testing.assert_allclose(coords["lat"].values[[0, -1]], [90, -90])  # the two around a pole
    np.testing.assert_allclose(apart[0], np.sin(np.deg2rad(80)))
    assert (apart > 0).all()


def test_triangles_that_are_anticlockwise_already_stay(tmp_path):
    want = cells(triangle_diag(tmp_path / "mesh"))
    path = tmp_path / "mesh" / "fesom.mesh.diag.nc"
    with xr.open_dataset(path) as ds:
        turned = ds.load()
    turned["face_nodes"] = turned["face_nodes"].copy(data=turned["face_nodes"].values[::-1])
    turned.to_netcdf(path)
    xr.testing.assert_identical(cells(tmp_path / "mesh"), want)


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda ds: ds.drop_vars("face_nodes"), "no face_nodes"),
        (lambda ds: ds.isel(n3=slice(2)), "expected 3 nodes by triangle"),
        (lambda ds: ds.isel(nod2=slice(11)), r"\d triangle\(s\) with a node the mesh doesn't have"),
    ],
)
def test_a_mesh_that_is_not_one_is_refused(tmp_path, change, message):
    path = triangle_diag(tmp_path / "mesh") / "fesom.mesh.diag.nc"
    with xr.open_dataset(path) as ds:
        changed = change(ds.load())
    changed.to_netcdf(path)
    with pytest.raises(MipwrightError, match=message):
        cells(tmp_path / "mesh")


def test_without_a_mesh_the_message_says_what_to_add(tmp_path):
    with pytest.raises(MipwrightError, match=r"add input\.grids: \{core3_triangles: <folder"):
        FESOM_TRIANGLES.geometry(GRID, None)
    with pytest.raises(MipwrightError, match=r"no fesom\.mesh\.diag\.nc in"):
        cells(tmp_path)


def test_the_reader_takes_the_cells_of_the_mesh(tmp_path):
    """The first centre in the file is 0.1 degrees off, which is no other mesh."""
    path = write_fesom(tmp_path, "tx_sur", "N m-2", value=0.1)
    geometry = geometry_of(triangle_diag(tmp_path / "mesh"))
    ds = READER.read([path], [variable("tx_sur")], None)
    assert abs(ds["lat"].values[0] - 90) < 1e-3  # the middle of the file's own corners
    ds = READER.read([path], [variable("tx_sur")], geometry)
    assert dict(ds["tx_sur"].sizes) == {"time": 12, "cell": 20}
    for name in ("lat", "lon", "lat_vertices", "lon_vertices"):
        np.testing.assert_array_equal(ds[name].values, geometry.coords[name].values)


@pytest.mark.parametrize(
    ("other", "message"),
    [
        ({"shift": 0.5}, "18 cell centre"),  # of 20: the two around a pole stay there
        ({"count": 18}, "20 cells, the mesh 18"),
    ],
)
def test_another_mesh_is_refused(tmp_path, other, message):
    path = write_fesom(tmp_path, "tx_sur", "N m-2")
    geometry = geometry_of(triangle_diag(tmp_path / "mesh", **other))
    with pytest.raises(MipwrightError, match=message):
        READER.read([path], [variable("tx_sur")], geometry)


def test_from_the_files_to_checked_output(tmp_path):
    triangle_diag(tmp_path / "mesh")
    write_fesom(tmp_path / "outdata", "tx_sur", "N m-2", value=0.1, missing=[4])
    write_fesom(tmp_path / "outdata", "ty_sur", "N m-2", value=-0.2)
    outcomes = {o.branded: o for o in run(run_file(tmp_path, [MONTHLY, NORTHWARD]))}
    assert {b: (o.error, o.warnings) for b, o in outcomes.items()} == {
        MONTHLY: (None, ()),
        NORTHWARD: (None, ()),
    }
    with xr.open_dataset(outcomes[MONTHLY].path) as ds:
        assert ds.attrs["grid_label"] == "g238"
        assert dict(ds["tauuo"].sizes) == {"time": 12, "i": 20}
        assert ds["vertices_latitude"].shape == (20, 3)
        assert np.flatnonzero(np.isnan(ds["tauuo"].values[0])).tolist() == [4]
        np.testing.assert_allclose(ds["tauuo"].values[:, 0], 0.1, rtol=1e-6)
        assert ds["tauuo"].attrs["units"] == "N m-2"
        lon, corners = ds["longitude"].values, ds["vertices_longitude"].values
        assert (np.abs(corners - lon[:, None]) <= 180).all()
        assert (corners < 0).any() or (corners > 360).any()  # one across 0 E keeps its shape
    with xr.open_dataset(outcomes[NORTHWARD].path) as ds:
        np.testing.assert_allclose(ds["tauvo"].values, -0.2, rtol=1e-6)


def test_nodes_and_triangles_in_one_recipe_are_refused(tmp_path):
    triangle_diag(tmp_path / "mesh")
    mesh_diag(tmp_path / "core3")
    write_fesom(tmp_path / "outdata", "tx_sur", "N m-2")
    write_fesom(tmp_path / "outdata", "fh", "W m-2")
    loaded = run_file(tmp_path, [MONTHLY])
    mixed = replace(loaded, recipes={**loaded.recipes, MONTHLY: "tx_sur * fh"})
    stages = diagnose(mixed)[MONTHLY]
    said = " ".join(str(s) for s in stages.stages if s.status == "failed")
    assert "core3" in said and "core3_triangles" in said
