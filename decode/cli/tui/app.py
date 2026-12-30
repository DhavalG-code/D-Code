import asyncio
import os
import re
import webbrowser
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from rich.markup import escape
from rich.text import Text
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import VerticalScroll
from textual.reactive import reactive
from textual.theme import Theme as TextualTheme
from textual.widgets import Input, Static

from decode.cli.approvals import ApprovalRequest, Decision
from decode.cli.auth_store import clear_auth, get_auth
from decode.cli.chat_client import ChatController, SessionApiClient
from decode.cli.oauth import perform_login
from decode.cli.tui.commands import COMMANDS, filter_commands
from decode.cli.tui.dialogs import PickerDialog, ApprovalDialog
from decode.cli.tui.keyboard import KeyboardLayerStack
from decode.cli.tui.mentions import find_active_mention, get_mention_candidates
from decode.cli.tui.themes import DEFAULT_THEME, THEMES, Theme, find_theme
from decode.cli.tui.widgets import mode_badge, render_message_markup
from decode.shared.models import DEFAULT_CHAT_MODEL_ID, SUPPORTED_CHAT_MODELS
from decode.shared.schemas import ChatMessage, Mode

MAX_POPUP_ITEMS = 8
WELCOME = "[dim]Type a prompt, /command, or @file...[/dim]"
POPUP_LAYERS = ("command", "mention")


@dataclass(frozen=True)
class PopupItem:
    label: str  # Rich markup
    insert: str
    start: int
    end: int


def _to_textual_theme(theme: Theme) -> TextualTheme:
    c = theme.colors
    return TextualTheme(
        name=theme.name, primary=c.primary, secondary=c.plan_mode, accent=c.thinking,
        success=c.success, error=c.error, background=c.background, surface=c.surface,
        foreground="#e6e9f5", dark=True,
    )


class DecodeApp(App):
    CSS = """
    Screen { background: $background; color: $foreground; padding: 1 2; }
    #header { height: auto; padding: 0 0 1 0; color: $primary; text-style: bold; }
    #chat-log { height: 1fr; border: tall $surface; padding: 1; }
    #messages { height: auto; }
    #popup { height: auto; max-height: 8; background: $surface; padding: 0 1; display: none; }
    #popup.visible { display: block; }
    #prompt { margin-top: 1; }
    #status { height: 1; margin-top: 1; }
    """

    # priority=True: otherwise Textual's own Tab (focus next) and Ctrl+C (copy) bindings win.
    BINDINGS = [
        Binding("tab", "tab", "Complete / Toggle Plan/Build", show=False, priority=True),
        Binding("ctrl+c", "smart_ctrl_c", "Dismiss/Exit", show=False, priority=True),
        Binding("escape", "smart_escape", "Dismiss/Cancel Stream", show=False, priority=True),
        Binding("up", "popup_move(-1)", show=False),
        Binding("down", "popup_move(1)", show=False),
    ]

    mode: reactive[Mode] = reactive(Mode.BUILD)
    model_id: reactive[str] = reactive(DEFAULT_CHAT_MODEL_ID)

    def __init__(self, api_url: str | None = None, cwd: Path | None = None) -> None:
        super().__init__()
        self.api_url = api_url or os.getenv("API_URL") or "http://localhost:3000"
        self.cwd = cwd or Path.cwd()
        self.theme_obj: Theme = DEFAULT_THEME
        self.keys = KeyboardLayerStack()
        self.controller: ChatController | None = None
        self.api = SessionApiClient(self.api_url, self._read_token, on_unauthorized=clear_auth)
        self._session_lock = asyncio.Lock()
        self._popup_items: list[PopupItem] = []
        self._popup_index = 0
        self._mention_seq = 0

        # Kept as attributes because App.query_one searches the *active* screen,
        # which is the dialog's whenever one is open during a stream.
        self._messages = Static(Text.from_markup(WELCOME), id="messages")
        self._chat_log = VerticalScroll(self._messages, id="chat-log")
        self._popup = Static("", id="popup")
        self._prompt = Input(
            placeholder='Ask anything... "Fix a bug" (Tab: PLAN/BUILD, /cmd, @file)', id="prompt"
        )
        self._status = Static("", id="status")

    def compose(self) -> ComposeResult:
        yield Static("◉ DECODE", id="header")
        yield self._chat_log
        yield self._popup
        yield self._prompt
        yield self._status

    # --- lifecycle & status -------------------------------------------------

    def _read_token(self) -> str | None:
        return get_auth()

    def on_mount(self) -> None:
        for theme in THEMES:
            self.register_theme(_to_textual_theme(theme))
        self.theme = self.theme_obj.name
        self.keys.set_responder("base", self._clear_prompt)
        self._refresh_status()
        self._prompt.focus()

    async def on_unmount(self) -> None:
        if self.controller:
            await self.controller.close()

    def _clear_prompt(self) -> bool:
        if not self._prompt.value:
            return False
        self._prompt.clear()
        return True

    def _refresh_status(self) -> None:
        if not self._status.is_mounted:
            return
        st = self.controller.status if self.controller else "idle"
        self._status.update(Text.from_markup(
            f"{mode_badge(self.mode, self.theme_obj)}[dim]  ›  {self.model_id}  ›  {self.theme_obj.name}"
            f"  ›  {st}  (Tab: mode • Esc: stop • /: commands)[/dim]"
        ))

    def watch_mode(self) -> None:
        self._refresh_status()

    def watch_model_id(self) -> None:
        self._refresh_status()

    def _notify_error(self, exc: Exception | str) -> None:
        self.notify(str(exc) or type(exc).__name__, severity="error", markup=False)

    # --- keyboard -----------------------------------------------------------

    def action_tab(self) -> None:
        if self._popup_items:
            self._accept_popup_item()
        elif self.keys.is_top_layer("base"):
            self.mode = Mode.PLAN if self.mode == Mode.BUILD else Mode.BUILD
        else:
            self.screen.focus_next()

    def action_smart_ctrl_c(self) -> None:
        if not self.keys.handle_ctrl_c():
            self.exit()

    def action_smart_escape(self) -> None:
        if not self.keys.is_top_layer("base"):
            self.keys.handle_ctrl_c()
        elif self.controller and self.controller.status in ("submitted", "streaming"):
            self.controller.abort()

    def action_popup_move(self, step: int) -> None:
        if self._popup_items:
            self._popup_index = (self._popup_index + step) % len(self._popup_items)
            self._draw_popup()

    # --- /command and @file popup -------------------------------------------

    def _draw_popup(self) -> None:
        lines = [
            f"{'›' if i == self._popup_index else ' '} {item.label}" for i, item in enumerate(self._popup_items)
        ]
        self._popup.update(Text.from_markup("\n".join(lines)))

    def _close_popup(self) -> bool:
        self._mention_seq += 1  # discard any file scan still running
        self._popup_items = []
        self._popup.remove_class("visible")
        for layer in POPUP_LAYERS:
            self.keys.pop(layer)
        return True

    def _open_popup(self, layer: str, items: list[PopupItem]) -> None:
        self._close_popup()
        if not items:
            return
        self._popup_items = items[:MAX_POPUP_ITEMS]
        self._popup_index = 0
        self._draw_popup()
        self._popup.add_class("visible")
        self.keys.push(layer, self._close_popup)

    def _accept_popup_item(self) -> None:
        item = self._popup_items[self._popup_index]
        text = self._prompt.value
        self._close_popup()
        self._prompt.value = text[: item.start] + item.insert + text[item.end :]
        self._prompt.cursor_position = item.start + len(item.insert)

    async def on_input_changed(self, event: Input.Changed) -> None:
        text = self._prompt.value
        if text.startswith("/"):
            color = self.theme_obj.colors.primary
            self._open_popup("command", [
                PopupItem(f"[{color}]{c.value}[/] — {c.description}", c.value, 0, len(text))
                for c in filter_commands(text)
            ])
            return

        mention = find_active_mention(text, self._prompt.cursor_position)
        if mention is None:
            self._close_popup()
            return
        self._mention_seq += 1
        self.run_worker(self._load_mentions(mention.query, mention.start, mention.end, self._mention_seq))

    async def _load_mentions(self, query: str, start: int, end: int, seq: int) -> None:
        try:
            found = await asyncio.to_thread(get_mention_candidates, query, self.cwd)
        except OSError:
            found = []
        if seq != self._mention_seq:
            return  # the user kept typing; a newer scan owns the popup
        self._open_popup("mention", [
            PopupItem(
                f"@{escape(c.path)} [dim]({c.kind})[/dim]",
                f"@{c.path}" + ("" if c.kind == "directory" else " "), start, end,
            )
            for c in found
            if c.path != query
        ])

    # --- dialogs ------------------------------------------------------------

    def _pick(
        self, title: str, items: list[tuple[str, str]], current: str | None, on_pick: Callable[[str], object]
    ) -> None:
        dialog = PickerDialog(title, items, current)

        def close() -> bool:
            dialog.dismiss(None)
            return True

        def done(choice: str | None) -> None:
            self.keys.pop("dialog")
            if choice is not None:
                on_pick(choice)

        self.keys.push("dialog", close)
        self.push_screen(dialog, done)

    async def _ask_approval(self, request: ApprovalRequest) -> Decision:
        answer: asyncio.Future[Decision] = asyncio.get_running_loop().create_future()
        dialog = ApprovalDialog(request)

        def deny() -> bool:
            dialog.dismiss(Decision.DENY)
            return True

        def done(decision: Decision | None) -> None:
            self.keys.pop("approval")
            if not answer.done():
                answer.set_result(decision or Decision.DENY)

        self._close_popup()
        self.keys.push("approval", deny)
        self.push_screen(dialog, done)
        try:
            return await answer
        except asyncio.CancelledError:
            if dialog.is_active:
                dialog.dismiss(Decision.DENY)
            raise
    def _set_model(self, model_id: str) -> None:
        self.model_id = model_id

    def _set_theme(self, name: str) -> None:
        self.theme_obj = find_theme(name)
        self.theme = self.theme_obj.name
        self._render_messages()
        self._refresh_status()

    # --- messages -----------------------------------------------------------

    def _render_messages(self) -> None:
        if not self.controller or not self._messages.is_mounted:
            return
        parts = [render_message_markup(m, self.theme_obj) for m in self.controller.messages]
        if self.controller.error:
            parts.append(f"[{self.theme_obj.colors.error}]Error: {escape(self.controller.error)}[/]")
        self._messages.update(Text.from_markup("\n\n".join(parts) or WELCOME))
        self._chat_log.scroll_end(animate=False)
        self._refresh_status()

    def _open_session(self, session: dict) -> None:
        if self.controller:
            self.controller.abort()
        self.controller = ChatController(
            api_url=self.api_url, session_id=session["id"],
            initial_messages=[ChatMessage.model_validate(m) for m in session.get("messages", [])],
            get_token=self._read_token, on_unauthorized=clear_auth,
            on_update=self._render_messages, cwd=self.cwd,
            ask=self._ask_approval,
        )
        self._render_messages()

    async def on_input_submitted(self, event: Input.Submitted) -> None:
        text = event.value.strip()
        known = {c.value for c in COMMANDS}
        if self._popup_items and text.startswith("/") and text not in known:
            text = self._popup_items[self._popup_index].insert
        self._close_popup()
        event.input.clear()
        if not text:
            return
        if text in known:
            self._run_command(text)
        elif re.fullmatch(r"/\w+", text):
            self._notify_error(f"Unknown command: {text}")
        else:
            self.run_worker(self._send_prompt(text), group="session")

    async def _send_prompt(self, text: str) -> None:
        try:
            async with self._session_lock:  # two fast prompts must not create two sessions
                if self.controller is None:
                    # The POST response already holds the full session, so no follow-up GET.
                    self._open_session(await self.api.create_session(text[:100]))
        except Exception as exc:
            self._notify_error(exc)
            if not self._prompt.value:
                self._prompt.value = text  # give the prompt back so it can be retried
            return
        assert self.controller is not None
        self.controller.submit(user_text=text, mode=self.mode, model=self.model_id)

    # --- slash commands -----------------------------------------------------

    def _run_command(self, command: str) -> None:
        if command == "/exit":
            self.exit()
        elif command == "/new":
            self.workers.cancel_group(self, "session")
            if self.controller:
                self.controller.abort()
            self.controller = None
            self._messages.update(Text.from_markup("[dim]Started a fresh session.[/dim]"))
            self._refresh_status()
        elif command == "/agents":
            self.mode = Mode.PLAN if self.mode == Mode.BUILD else Mode.BUILD
        elif command == "/models":
            items = [(m.id, f"{m.id}  ({m.provider})") for m in SUPPORTED_CHAT_MODELS]
            self._pick("Select a model", items, self.model_id, self._set_model)
        elif command == "/theme":
            self._pick("Select a theme", [(t.name, t.name) for t in THEMES], self.theme_obj.name, self._set_theme)
        elif command == "/logout":
            clear_auth()
            self.notify("Signed out")
        elif command == "/login":
            self.run_worker(self._login(), group="login", exclusive=True)
        elif command == "/sessions":
            self.run_worker(self._browse_sessions(), group="session")
        elif command == "/upgrade":
            self.run_worker(self._upgrade(), group="billing", exclusive=True)
        elif command == "/usage":
            self.run_worker(self._usage(), group="billing", exclusive=True)

    async def _login(self) -> None:
        self.notify("Opening browser to sign in...")
        try:
            await perform_login(self.api_url)
        except asyncio.TimeoutError:
            self._notify_error("Sign-in timed out. Run /login to try again.")
        except Exception as exc:
            self._notify_error(exc)
        else:
            self.notify("Signed in!")

    async def _browse_sessions(self) -> None:
        try:
            sessions = await self.api.list_sessions()
        except Exception as exc:
            self._notify_error(exc)
            return
        if not sessions:
            self.notify("No past sessions yet")
            return
        items = [(s["id"], f"{s['created_at'][:16].replace('T', ' ')}  {s['title']}") for s in sessions]
        current = self.controller.session_id if self.controller else None
        self._pick(
            "Past sessions", items, current,
            lambda sid: self.run_worker(self._load_session(sid), group="session"),
        )

    async def _load_session(self, session_id: str) -> None:
        try:
            if self.controller and self.controller.session_id == session_id:
                await self.controller.close()  # save a running turn before reloading it
            self._open_session(await self.api.get_session(session_id))
        except Exception as exc:
            self._notify_error(exc)

    async def _upgrade(self) -> None:
        # Local stand-in for a payment provider: the server grants credits directly.
        try:
            balance = await self.api.grant_credits()
            url = await self.api.create_checkout_url()
        except Exception as exc:
            self._notify_error(exc)
            return
        self.notify(f"Credits added. Balance: {balance}")
        await asyncio.to_thread(webbrowser.open, url)

    async def _usage(self) -> None:
        try:
            balance = await self.api.get_balance()
            url = await self.api.create_portal_url()
        except Exception as exc:
            self._notify_error(exc)
            return
        self.notify(f"Balance: {balance} credits")
        await asyncio.to_thread(webbrowser.open, url)
