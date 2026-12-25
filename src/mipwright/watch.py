"""``mipwright watch``: the status of run files on a full screen that keeps itself up to date.

It shows what ``status`` finds and nothing else, and only reads. The screen is made with Textual,
which is an extra (``mipwright[tui]``): nothing else in mipwright imports this module.
"""

from collections import Counter
from collections.abc import Callable, Sequence
from datetime import datetime
from os.path import commonpath
from pathlib import Path
from typing import ClassVar

from rich.text import Text
from textual import work
from textual.app import App, ComposeResult
from textual.binding import Binding, BindingType
from textual.containers import Horizontal, VerticalScroll
from textual.timer import Timer
from textual.widgets import DataTable, Footer, Header, Input, ProgressBar, Static

from mipwright.errors import reported
from mipwright.history import duration
from mipwright.status import STATES, OutputStatus, RunStatus, State, readable_size

LOOKS: dict[State, tuple[str, str]] = {
    "done": ("✔", "green"),
    "running": ("▶", "cyan"),
    "out of date": ("↻", "yellow"),
    "failed": ("✘", "red"),
    "missing": ("·", "grey62"),
}
"""The sign and the colour of each state."""

COLUMNS = ("State", "Output", "Size", "Took")


def _short(files: Sequence[str]) -> list[str]:
    """Run files without the folders they have in common; nothing for a single one.

    >>> _short(["/work/b1/run.yaml", "/work/b2/run.yaml"]), _short(["/work/run.yaml"])
    (['b1/run.yaml', 'b2/run.yaml'], [''])
    """
    if len(files) == 1:
        return [""]
    paths = [Path(file) for file in files]
    shared = commonpath([path.parent for path in paths]) if paths else ""
    return [str(path.relative_to(shared)) for path in paths]


class Watch(App[None]):
    """The screen. ``look`` gives the status of every run file, and is asked again ``every`` so
    many seconds after its last answer."""

    TITLE = "mipwright watch"
    CSS = """
    #top { height: auto; padding: 1 2; }
    #counts { width: 1fr; height: auto; }
    ProgressBar { width: auto; }
    #filter { display: none; }
    #filter.shown { display: block; }
    #outputs { height: 2fr; }
    #detail { height: 1fr; min-height: 6; border-top: solid $primary; padding: 0 2; }
    #runs { height: auto; padding: 0 2; color: $text-muted; }
    """
    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("q", "quit", "Quit"),
        Binding("r", "refresh_now", "Look now"),
        Binding("slash", "filter", "Filter"),
        Binding("escape", "clear", "Show all"),
        Binding("d", "only('done')", "Done"),
        Binding("u", "only('running')", "Running"),
        Binding("o", "only('out of date')", "Out of date"),
        Binding("f", "only('failed')", "Failed"),
        Binding("m", "only('missing')", "Missing"),
    ]

    def __init__(self, look: Callable[[], Sequence[RunStatus]], every: float = 5.0) -> None:
        super().__init__()
        self.look = look
        self.every = every
        self.runs: Sequence[RunStatus] = ()
        self.state: State | None = None
        self.looking = False
        self.next_look: Timer | None = None
        self.outputs: dict[str, OutputStatus] = {}

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        with Horizontal(id="top"):
            yield Static("looking...", id="counts")
            yield ProgressBar(show_eta=False)
        yield Input(placeholder="part of a name, such as tas or ocean.", id="filter")
        yield DataTable(id="outputs", cursor_type="row", zebra_stripes=True)
        with VerticalScroll(id="detail"):
            yield Static(id="why")
        yield Static(id="runs")
        yield Footer()

    def on_mount(self) -> None:
        table = self.query_one(DataTable)
        for name in COLUMNS:
            table.add_column(name, key=name)
        table.focus()
        self.action_refresh_now()

    def action_refresh_now(self) -> None:
        """Look again, unless a look is going on."""
        if not self.looking:
            self.looking = True
            if self.next_look is not None:  # else each look asked for by hand adds a timer
                self.next_look.stop()
            self._look()

    @work(thread=True)
    def _look(self) -> None:
        try:
            found = self.look()
        except Exception as err:  # a run file that is being edited: say it, and look again
            self.call_from_thread(self._failed, str(reported(err)))
        else:
            self.call_from_thread(self._found, found)

    def _failed(self, why: str) -> None:
        self.notify(why, title="could not look", severity="error", markup=False)
        self._again()

    def _found(self, runs: Sequence[RunStatus]) -> None:
        self.runs = runs
        self.sub_title = f"looked at {datetime.now():%H:%M:%S}"
        self._draw(stay=True)
        self._again()

    def _again(self) -> None:
        self.looking = False
        self.next_look = self.set_timer(self.every, self.action_refresh_now)

    def _draw(self, *, stay: bool = False) -> None:
        """Everything on the screen, from the last look. The cursor stays on its output, and with
        ``stay`` the table isn't scrolled to it."""
        count = Counter(o.state for run in self.runs for o in run.outputs)
        total = count.total()
        counts = Text(f"{count['done']} of {total} done   ", style="bold")
        for state in STATES:
            if count[state]:
                sign, colour = LOOKS[state]
                chosen = " reverse" if state == self.state else ""
                counts.append(f"{sign} {count[state]} {state}", style=colour + chosen)
                counts.append("   ")
        self.query_one("#counts", Static).update(counts)
        self.query_one(ProgressBar).update(total=total or None, progress=count["done"])

        part = self.query_one(Input).value.strip()
        states = [self.state] if self.state else []
        self.outputs = {}
        rows: dict[str, tuple[str | Text, ...]] = {}
        short = _short([run.run_file for run in self.runs])
        for run, file in zip(self.runs, short, strict=True):
            for o in run.chosen(part, states):
                key = f"{run.run_file}\n{o.branded}"
                self.outputs[key] = o
                sign, colour = LOOKS[o.state]
                rows[key] = (
                    Text(f"{sign} {o.state}", style=colour),
                    f"{o.branded}  ({file})" if file else o.branded,
                    Text(readable_size(o.size) if o.files else "", justify="right"),
                    Text(duration(o.seconds) if o.seconds is not None else "", justify="right"),
                )
        self._fill(rows, stay=stay)
        self._explain(self._current())
        lines = []
        for run in self.runs:
            lines.append(f"{run.run_file}, {run.version}")
            lines += [f"  {run.last_run}"] if run.last_run else []
            lines += [f"  note: {run.note}"] if run.note else []
        self.query_one("#runs", Static).update(Text("\n".join(lines)))

    def _fill(self, rows: dict[str, tuple[str | Text, ...]], *, stay: bool) -> None:
        """Put ``rows`` in the table. The same outputs as before are changed where they are."""
        table = self.query_one(DataTable)
        if [key.value for key in table.rows] == [*rows]:
            for key, cells in rows.items():
                for name, cell in zip(COLUMNS, cells, strict=True):
                    if table.get_cell(key, name) != cell:
                        table.update_cell(key, name, cell, update_width=True)
            return
        at, row, top = self._current(), table.cursor_row, table.scroll_y
        table.clear()
        for key, cells in rows.items():
            table.add_row(*cells, key=key)
        if rows:
            table.move_cursor(row=[*rows].index(at) if at in rows else row)
        if stay:  # after the table has scrolled to its cursor, which it does by itself
            table.call_after_refresh(table.scroll_to, y=top, animate=False, force=True)

    def _current(self) -> str | None:
        """The key of the row the cursor is on."""
        table = self.query_one(DataTable)
        if not table.is_valid_row_index(table.cursor_row):
            return None
        return table.coordinate_to_cell_key(table.cursor_coordinate).row_key.value

    def _explain(self, key: str | None) -> None:
        """Below the table: why this output isn't done, and its files."""
        text = Text()
        if key is None or (o := self.outputs.get(key)) is None:
            text.append("no output to show", style="dim")
        else:
            text.append(f"{o.branded}\n", style="bold")
            text.append(f"{o.state}\n", style=LOOKS[o.state][1])
            text.append("".join(f"{line}\n" for line in o.why))
            text.append("".join(f"{file}\n" for file in o.files), style="dim")
        self.query_one("#why", Static).update(text)

    def on_data_table_row_highlighted(self, event: DataTable.RowHighlighted) -> None:
        self._explain(event.row_key.value)

    def on_input_changed(self) -> None:
        self._draw()

    def on_input_submitted(self) -> None:
        self.query_one(DataTable).focus()

    def action_filter(self) -> None:
        box = self.query_one(Input)
        box.add_class("shown")
        box.focus()

    def action_only(self, state: State) -> None:
        """Only outputs in ``state``; the same key again shows all."""
        self.state = None if self.state == state else state
        self._draw()

    def action_clear(self) -> None:
        """No filter and no state: every output."""
        self.state = None
        box = self.query_one(Input)
        box.value = ""
        box.remove_class("shown")
        self.query_one(DataTable).focus()
        self._draw()
