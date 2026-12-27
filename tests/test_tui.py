from nightcode.cli.tui.app import NightCodeApp
from nightcode.cli.tui.keyboard import KeyboardLayerStack
from nightcode.cli.tui.mentions import find_active_mention, get_mention_candidates
from nightcode.cli.tui.widgets import group_consecutive_parts
from nightcode.shared.schemas import Mode, ReasoningPart, TextPart, ToolPart


def test_keyboard_layer_stack_unwinds_lifo():
    stack = KeyboardLayerStack()
    closed = []
    stack.set_responder("base", lambda: False)
    stack.push("mention", lambda: (closed.append("mention"), stack.pop("mention"), True)[2])
    stack.push("dialog", lambda: (closed.append("dialog"), stack.pop("dialog"), True)[2])

    assert stack.handle_ctrl_c() is True
    assert closed == ["dialog"]
    assert stack.handle_ctrl_c() is True
    assert closed == ["dialog", "mention"]
    assert stack.handle_ctrl_c() is False  # ready to exit!


def test_mentions_ignore_emails_and_support_recursive_fallback(tmp_path):
    assert find_active_mention("Email dev@company.com", 21) is None
    m = find_active_mention("Check @local", 12)
    assert m is not None and m.query == "local"

    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "local_tools.py").write_text("", encoding="utf-8")
    cands = get_mention_candidates("local", cwd=tmp_path)
    assert any(c.path == "pkg/local_tools.py" for c in cands)


def test_group_consecutive_parts():
    groups = group_consecutive_parts([
        ReasoningPart(text="a"), ReasoningPart(text="b"),
        ToolPart(tool_call_id="1", tool_name="readFile"),
        TextPart(text="done"),
    ])
    assert [g.part_type for g in groups] == ["reasoning", "tool-readFile", "text"]
    assert len(groups[0].parts) == 2


async def test_textual_app_tab_toggles_mode(tmp_path):
    app = NightCodeApp(cwd=tmp_path)
    async with app.run_test() as pilot:
        assert app.mode == Mode.BUILD
        await pilot.press("tab")
        assert app.mode == Mode.PLAN
        await pilot.press("tab")
        assert app.mode == Mode.BUILD


class FakeApi:
    def __init__(self):
        self.created = []

    async def create_session(self, title):
        self.created.append(title)
        return {"id": "s1", "messages": []}

    async def list_sessions(self):
        return [{"id": "old", "title": "Fix [bug] in [/x]", "created_at": "2026-01-01T10:00:00"}]

    async def get_session(self, session_id):
        return {"id": session_id, "messages": [
            {"id": "u", "role": "user", "parts": [{"type": "text", "text": "tricky [markup] a[0] [/red] \\"}]}]}


async def test_command_popup_dialog_and_theme(tmp_path):
    app = NightCodeApp(cwd=tmp_path)
    async with app.run_test() as pilot:
        await pilot.press("/", "t", "h", "e")
        assert not app.keys.is_top_layer("base")
        await pilot.press("escape")  # closes only the popup
        assert app.keys.is_top_layer("base") and app._prompt.value == "/the"

        await pilot.press("m", "enter")  # Enter runs the highlighted match
        await pilot.pause()
        assert app.keys.is_top_layer("dialog")
        await pilot.press("ctrl+c")  # closes the dialog, does not exit
        await pilot.pause()
        assert app.is_running and app.keys.is_top_layer("base")

        await pilot.press(*"/theme", "enter")
        await pilot.pause()
        await pilot.press("down", "enter")
        await pilot.pause()
        assert app.theme == app.theme_obj.name == "Catppuccin Mocha"


async def test_mention_tab_completes_instead_of_toggling_mode(tmp_path):
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "local_tools.py").write_text("", encoding="utf-8")
    app = NightCodeApp(cwd=tmp_path)
    async with app.run_test() as pilot:
        await pilot.press(*"see @local")
        await app.workers.wait_for_complete()
        await pilot.pause()
        await pilot.press("tab")
        assert app._prompt.value == "see @pkg/local_tools.py "
        assert app.mode == Mode.BUILD


async def test_sessions_dialog_renders_untrusted_markup(tmp_path):
    app = NightCodeApp(cwd=tmp_path)
    app.api = FakeApi()
    async with app.run_test() as pilot:
        await pilot.press(*"/sessions", "enter")
        await app.workers.wait_for_complete()
        await pilot.pause()
        app._render_messages()  # a stream update while a dialog is open must not crash
        await pilot.press("enter")
        await pilot.pause()
        await app.workers.wait_for_complete()
        assert app.controller is not None and app.controller.session_id == "old"


async def test_prompt_is_restored_when_the_server_is_unreachable(tmp_path):
    app = NightCodeApp(api_url="http://127.0.0.1:9", cwd=tmp_path)
    async with app.run_test() as pilot:
        await pilot.press(*"hello", "enter")
        await app.workers.wait_for_complete()
        assert app.controller is None and app._prompt.value == "hello"
