from rich.text import Text
from textual.app import ComposeResult
from textual.containers import Vertical
from textual.screen import ModalScreen
from textual.widgets import OptionList, Static
from textual.widgets.option_list import Option


class PickerDialog(ModalScreen[str | None]):
    """Pick one item from a list; dismisses with its id, or None when closed."""

    CSS = """
    PickerDialog { align: center middle; }
    PickerDialog > Vertical {
        width: 80; max-width: 90%; height: auto; max-height: 80%;
        background: $surface; border: tall $primary; padding: 1 2;
    }
    PickerDialog #picker-title { text-style: bold; color: $primary; margin-bottom: 1; }
    PickerDialog OptionList { height: auto; max-height: 20; background: $surface; border: none; }
    """

    def __init__(self, title: str, items: list[tuple[str, str]], current: str | None = None) -> None:
        super().__init__()
        self._title = title
        self._items = items
        self._current = current

    def compose(self) -> ComposeResult:
        with Vertical():
            yield Static(Text(self._title), id="picker-title")
            yield OptionList(*(Option(Text(label), id=item_id) for item_id, label in self._items))

    def on_mount(self) -> None:
        options = self.query_one(OptionList)
        ids = [item_id for item_id, _ in self._items]
        options.highlighted = ids.index(self._current) if self._current in ids else 0
        options.focus()

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        self.dismiss(event.option.id)
