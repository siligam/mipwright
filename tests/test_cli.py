import pytest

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
        "mipwright.mips",
        "mipwright.models",
        "mipwright.readers",
        "mipwright.grids",
        "mipwright.kinds",
        "mipwright.operations",
    ]


@pytest.mark.parametrize(
    ("options", "said"),
    [
        (["--memory", "40G"], "--memory is for several at a time"),
        (["--jobs", "auto", "--memory", "40"], "'40' is not an amount of memory, such as 40G"),
        (["--jobs", "auto", "--memory", "0G"], "'0G' is not an amount of memory"),
        (["--jobs", "many"], "'many' is not a number or auto"),
    ],
)
@pytest.mark.parametrize("command", ["run", "diagnose"])
def test_jobs_and_memory_that_make_no_sense_are_refused(capsys, command, options, said):
    with pytest.raises(SystemExit) as err:
        main([command, "run.yaml", *options])
    assert err.value.code == 2 and said in capsys.readouterr().err


def test_without_a_command_it_shows_the_help(capsys):
    assert main([]) == 0
    assert "Usage: mipwright COMMAND" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("given", "said"),
    [
        (["stauts", "run.yaml"], 'Did you mean "status"?'),
        (["status", "--jsno", "run.yaml"], "Did you mean --json?"),
        (["run", "--miss", "run.yaml"], "Did you mean --missing?"),  # not taken for --missing
        (["run"], "RUNFILE"),
        (["run", "run.yaml", "more"], "more"),
    ],
)
def test_a_wrong_command_is_said_on_standard_error(capsys, given, said):
    """A script that reads the report, as JSON perhaps, gets nothing else."""
    with pytest.raises(SystemExit) as err:
        main(given)
    got = capsys.readouterr()
    assert (err.value.code, got.out) == (2, "")
    assert said in got.err
