"""The screen of ``mipwright watch``, run without a terminal on made-up statuses."""

import asyncio
import sys
from collections.abc import Awaitable, Callable, Sequence
from pathlib import Path

import pytest
from textual.pilot import Pilot
from textual.widgets import DataTable, Input

from mipwright.cli import main
from mipwright.errors import MipwrightError
from mipwright.status import OutputStatus, RunStatus, State
from mipwright.watch import Watch


def name(i: int) -> str:
    return f"atmos.v{i:03}.tavg-u-hxy-u.mon.glb"


def a_run(states: Sequence[State], file: str = "run.yaml") -> RunStatus:
    outputs = tuple(OutputStatus(name(i), state, why=(state,)) for i, state in enumerate(states))
    return RunStatus(file, "v20261225", outputs)


def on_screen(app: Watch, steps: Callable[[Pilot[None]], Awaitable[None]]) -> None:
    """Open the screen, wait for the first look and do ``steps``."""

    async def go() -> None:
        async with app.run_test(size=(120, 40)) as pilot:
            await settled(pilot)
            await steps(pilot)

    asyncio.run(go())


async def settled(pilot: Pilot[None]) -> None:
    """Wait until the look that is going on is on the screen."""
    await pilot.app.workers.wait_for_complete()
    await pilot.pause()
    await pilot.pause()


def names(app: Watch) -> list[str]:
    table = app.query_one(DataTable)
    return [str(table.get_row_at(i)[1]) for i in range(table.row_count)]


def test_looking_by_hand_does_not_make_it_look_more_often():
    looks = []
    app = Watch(lambda: looks.append(1) or [a_run(["missing"])], every=0.5)

    async def steps(pilot: Pilot[None]) -> None:
        for _ in range(3):
            await pilot.press("r")
            await settled(pilot)
        assert len(looks) >= 4
        looks.clear()
        await asyncio.sleep(1.7)
        assert 1 <= len(looks) <= 4  # each of the three used to add its own timer

    on_screen(app, steps)


@pytest.mark.parametrize("more", [0, 1])
def test_a_look_leaves_the_table_where_it_was_scrolled_to(more):
    """Also when the outputs shown aren't the same as before (``more``)."""
    found = [a_run(["missing"] * 200)]
    app = Watch(lambda: found, every=600)

    async def steps(pilot: Pilot[None]) -> None:
        table = app.query_one(DataTable)
        table.move_cursor(row=100)
        await settled(pilot)
        table.scroll_to(y=10, animate=False)
        await settled(pilot)
        assert table.scroll_y == 10
        found[0] = a_run(["done"] * (200 + more))
        await pilot.press("r")
        await settled(pilot)
        assert str(table.get_row_at(0)[0]) == "✔ done"
        assert (table.row_count, table.cursor_row, table.scroll_y) == (200 + more, 100, 10)

    on_screen(app, steps)


def test_one_state_or_a_part_of_a_name_and_all_again():
    app = Watch(lambda: [a_run(["done", "failed", "missing", "failed"])], every=600)

    async def steps(pilot: Pilot[None]) -> None:
        await pilot.press("f")
        assert names(app) == [name(1), name(3)]
        await pilot.press("slash", *"v003")
        assert names(app) == [name(3)]
        await pilot.press("escape")
        assert names(app) == [name(i) for i in range(4)]
        assert app.query_one(Input).value == ""

    on_screen(app, steps)


def test_several_run_files_are_told_apart():
    app = Watch(
        lambda: [a_run(["done"], "/w/b1/run.yaml"), a_run(["failed"], "/w/b2/run.yaml")], every=600
    )

    async def steps(_: Pilot[None]) -> None:
        assert names(app) == [f"{name(0)}  (b1/run.yaml)", f"{name(0)}  (b2/run.yaml)"]

    on_screen(app, steps)


def test_it_goes_on_after_a_run_file_that_cant_be_read():
    answers: list[RunStatus | None] = [None, a_run(["done"])]

    def look() -> list[RunStatus]:
        if (now := answers.pop(0)) is None:
            raise MipwrightError("edge", "run.yaml is being edited")
        return [now]

    app = Watch(look, every=600)

    async def steps(pilot: Pilot[None]) -> None:
        assert names(app) == []
        await pilot.press("r")
        await settled(pilot)
        assert names(app) == [name(0)]

    on_screen(app, steps)


RUN_FILE = str(Path(__file__).parents[1] / "examples" / "quickstart" / "run.yaml")


def test_without_a_terminal_it_says_so_and_ends(capsys):
    assert main(["watch", RUN_FILE]) == 1
    assert "watch needs a terminal; mipwright status works without one" in capsys.readouterr().err


def test_without_textual_it_says_what_to_install(capsys, monkeypatch):
    monkeypatch.delitem(sys.modules, "mipwright.watch")
    for module in [m for m in sys.modules if m.split(".")[0] == "textual"]:
        monkeypatch.delitem(sys.modules, module)
    monkeypatch.setitem(sys.modules, "textual", None)
    assert main(["watch", RUN_FILE]) == 1
    assert "mipwright[tui]" in capsys.readouterr().err


@pytest.mark.parametrize("every", ["0", "-3", "nan", "inf", "x"])
def test_the_time_between_two_looks_is_half_a_second_or_more(every, capsys):
    with pytest.raises(SystemExit) as err:
        main(["watch", RUN_FILE, "--every", every])
    assert err.value.code == 2
    assert "0.5 or more" in " ".join(capsys.readouterr().err.split())
