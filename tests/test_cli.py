from mipwright.cli import main


def test_grids_finds_a_label_by_its_number_of_cells(capsys):
    assert main(["grids", "--cells", "220509"]) == 0
    [line] = capsys.readouterr().out.splitlines()
    assert line.split()[:3] == ["g236", "220509", "glb"]


def test_grids_without_a_match_says_what_to_do(capsys):
    assert main(["grids", "--cells", "1234567"]) == 1
    got = capsys.readouterr()
    assert got.out == ""
    assert "no grid with 1234567 cells in CMIP7 vocabulary" in got.err


def test_grids_lists_every_label(capsys):
    assert main(["grids"]) == 0
    labels = [line.split()[0] for line in capsys.readouterr().out.splitlines()]
    assert labels == sorted(labels)
    assert {"g235", "g236", "g271"} <= set(labels)


def test_plugins_lists_every_group(capsys):
    assert main(["plugins"]) == 0
    out = capsys.readouterr().out.splitlines()
    assert [line.split(":")[0] for line in out] == [
        "mipwright.models",
        "mipwright.readers",
        "mipwright.grids",
        "mipwright.kinds",
        "mipwright.operations",
    ]
