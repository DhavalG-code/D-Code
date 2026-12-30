from rich.text import Text
from textual.app import ComposeResult
from textual.containers import Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import OptionList, Static
from textual.widgets.option_list import Option
from decode.cli.approvals import ApprovalRequest, Decision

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
    
def color_diff(preview: str) -> Text:
    text = Text()
    for line in preview.splitlines():
        style = "green" if line.startswith("+") else "red" if line.startswith("-") else ""
        text.append(line + "\n", style=style)
    return text


class ApprovalDialog(ModalScreen[Decision]):
    """Show what a tool is about to do, and dismiss with the user's decision."""

    CSS = """
    ApprovalDialog { align: center middle; }
    ApprovalDialog > Vertical {
        width: 100; max-width: 90%; height: auto; max-height: 90%;
        background: $surface; border: tall $primary; padding: 1 2;
    }
    ApprovalDialog #approval-title { text-style: bold; color: $primary; margin-bottom: 1; }
    ApprovalDialog VerticalScroll { height: auto; max-height: 20; margin-bottom: 1; }
    ApprovalDialog OptionList { height: auto; background: $surface; border: none; }
    """

    def __init__(self, request: ApprovalRequest) -> None:
        super().__init__()
        self._request = request

    def compose(self) -> ComposeResult:
        with Vertical():
            yield Static(Text(self._request.title), id="approval-title")
            with VerticalScroll():
                yield Static(color_diff(self._request.preview), id="approval-preview")
            # Deny comes first: an Enter meant for the prompt must never approve anything.
            yield OptionList(
                Option("Deny", id=Decision.DENY.value),
                Option("Allow once", id=Decision.ONCE.value),
                Option("Always allow this", id=Decision.ALWAYS.value),
            )

    def on_mount(self) -> None:
        options = self.query_one(OptionList)
        options.highlighted = 0
        options.focus()

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        self.dismiss(Decision(event.option.id))
