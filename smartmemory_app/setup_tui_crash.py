"""The first screen of the full-screen setup: do anonymous crash reports stay on?"""

from __future__ import annotations

from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Center, Vertical
from textual.markup import escape
from textual.screen import Screen
from textual.widgets import Footer, Header, OptionList, Static
from textual.widgets.option_list import Option

from smartmemory_app import crash_consent


class CrashReportsScreen(Screen):
    """Asked first: the answer is stored before setup does anything else."""

    BINDINGS = [Binding("q", "quit", "Quit")]

    def __init__(self, next_screen: type[Screen]) -> None:
        super().__init__()
        self._next_screen = next_screen

    def compose(self) -> ComposeResult:
        yield Header()
        with Center():
            with Vertical(id="crash-box"):
                yield Static("\n[bold]Crash reports[/bold]\n")
                yield Static(escape(crash_consent.NOTICE) + "\n")
                yield OptionList(
                    Option("Keep crash reports on", id="on"),
                    Option("Turn crash reports off", id="off"),
                    id="crash-list",
                )
        yield Footer()

    def on_mount(self) -> None:
        # Enter keeps the stored answer. Nothing stored means on.
        choices = self.query_one("#crash-list", OptionList)
        self._shown = crash_consent.stored_answer()
        choices.highlighted = 0 if self._shown else 1
        choices.focus()
        try:
            crash_consent.start_asking()
        except crash_consent.NOT_SAVED as exc:
            self.app._setup_error = f"Setup cannot ask about crash reports: {exc}"
            self.app.exit(None)

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        try:
            chosen = event.option.id == "on"
            if crash_consent.record(chosen, shown=self._shown) != chosen:
                self.app.notify(crash_consent.SWITCHED_OFF_LINE)
        except crash_consent.NOT_SAVED as exc:
            self.app._setup_error = f"Your answer was not saved: {exc}"
            self.app.exit(None)
            return
        self.app.switch_screen(self._next_screen())

    def action_quit(self) -> None:
        self.app.exit(None)
