import asyncio
import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from decode.cli import chat_client
from decode.cli.chat_client import ChatController, SessionApiClient
from decode.db.engine import get_db
from decode.db.models import Base
from decode.server.app import app
from decode.server.dependencies import get_current_user_id, require_credits_balance
from decode.server.lib import llm as llm_lib
from decode.shared.schemas import Mode, TextPart, ToolPart


@pytest.fixture
async def asgi_client():
    eng = create_async_engine("sqlite+aiosqlite:///:memory:", future=True)
    SL = async_sessionmaker(eng, expire_on_commit=False, class_=AsyncSession)
    async with eng.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    async def ov_db():
        async with SL() as s:
            yield s

    async def ov_u():
        return "dev-user"

    app.dependency_overrides[get_db] = ov_db
    app.dependency_overrides[get_current_user_id] = ov_u
    app.dependency_overrides[require_credits_balance] = lambda: 1000
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as ac:
        yield ac
    app.dependency_overrides.clear()
    await eng.dispose()


async def test_full_ping_pong_reads_real_local_file(asgi_client, tmp_path, monkeypatch):
    (tmp_path / "hello.py").write_text("SECRET_GREETING = 'hi from disk'", encoding="utf-8")

    async def fake_llm(*, messages, **_kw):
        tool_parts = [p for m in messages for p in m.parts if isinstance(p, ToolPart)]
        if not tool_parts:
            yield {"type": "tool-call", "tool_call_id": "c1", "tool_name": "readFile", "input": {"path": "hello.py"}}
            yield {"type": "usage", "input_tokens": 50, "output_tokens": 10}
        else:
            content = tool_parts[-1].output["content"]
            yield {"type": "text-delta", "delta": f"Found: {content}"}
            yield {"type": "usage", "input_tokens": 80, "output_tokens": 15}

    monkeypatch.setattr(llm_lib, "stream_llm_turn", fake_llm)
    api = SessionApiClient("http://test", lambda: None, http_client=asgi_client)
    sess = await api.create_session("Read hello")

    ctrl = ChatController(
        api_url="http://test", session_id=sess["id"], initial_messages=[],
        get_token=lambda: None, cwd=tmp_path, http_client=asgi_client,
    )
    await ctrl.submit(user_text="Read hello.py", mode=Mode.PLAN, model="claude-opus-4-6")

    assert ctrl.error is None
    assert ctrl.status == "idle"
    assert len(ctrl.messages) == 3
    final_text = "".join(p.text for p in ctrl.messages[-1].parts if isinstance(p, TextPart))
    assert "hi from disk" in final_text


async def test_tool_error_feeds_back_for_self_correction(asgi_client, tmp_path, monkeypatch):
    async def fake_llm(*, messages, **_kw):
        tool_parts = [p for m in messages for p in m.parts if isinstance(p, ToolPart)]
        if not tool_parts:
            yield {"type": "tool-call", "tool_call_id": "c1", "tool_name": "readFile", "input": {"path": "missing.py"}}
            yield {"type": "usage", "input_tokens": 30, "output_tokens": 5}
        else:
            assert tool_parts[-1].state == "output-error"
            yield {"type": "text-delta", "delta": "Recovered after missing file!"}
            yield {"type": "usage", "input_tokens": 40, "output_tokens": 10}

    monkeypatch.setattr(llm_lib, "stream_llm_turn", fake_llm)
    api = SessionApiClient("http://test", lambda: None, http_client=asgi_client)
    sess = await api.create_session("Error recovery")
    ctrl = ChatController(
        api_url="http://test", session_id=sess["id"], initial_messages=[],
        get_token=lambda: None, cwd=tmp_path, http_client=asgi_client,
    )
    await ctrl.submit(user_text="Read missing.py", mode=Mode.PLAN, model="claude-opus-4-6")
    assert ctrl.error is None
    assert "Recovered" in ctrl.messages[-1].parts[0].text


async def test_abort_and_resubmit_leave_a_clean_state(asgi_client, tmp_path, monkeypatch):
    started = asyncio.Event()

    async def slow_tool(*_a, **_kw):
        started.set()
        await asyncio.sleep(30)

    async def fake_llm(*, messages, **_kw):
        if messages[-1].parts[0].text == "first":
            yield {"type": "tool-call", "tool_call_id": "c1", "tool_name": "bash", "input": {"command": "x"}}
        else:
            yield {"type": "text-delta", "delta": "second answer"}

    monkeypatch.setattr(llm_lib, "stream_llm_turn", fake_llm)
    monkeypatch.setattr(chat_client, "execute_local_tool", slow_tool)
    sess = await SessionApiClient("http://test", lambda: None, http_client=asgi_client).create_session("Abort")
    ctrl = ChatController(
        api_url="http://test", session_id=sess["id"], initial_messages=[],
        get_token=lambda: None, cwd=tmp_path, http_client=asgi_client,
    )
    first = ctrl.submit(user_text="first", mode=Mode.BUILD, model="claude-opus-4-6")
    await asyncio.wait_for(started.wait(), 5)
    second = ctrl.submit(user_text="second", mode=Mode.BUILD, model="claude-opus-4-6")
    await asyncio.wait_for(second, 5)

    assert first.done() and ctrl.status == "idle" and ctrl.error is None
    assert ctrl.messages[1].parts[0].error_text == "Cancelled"
    assert ctrl.messages[-1].parts[0].text == "second answer"


async def _controller(client, cwd):
    api = SessionApiClient("http://test", lambda: None, http_client=client)
    session = await api.create_session("Interrupted")
    ctrl = ChatController(
        api_url="http://test", session_id=session["id"], initial_messages=[],
        get_token=lambda: None, cwd=cwd, http_client=client,
    )
    return api, ctrl


def _record_history(monkeypatch, first_turn):
    """Fake LLM: runs `first_turn` for the prompt "first", then notes what it is sent for "second"."""
    seen = []

    async def fake_llm(*, messages, **_kw):
        prompts = [m.parts[0].text for m in messages if m.role == "user"]
        if prompts[-1] == "first":
            async for event in first_turn(messages):
                yield event
        else:
            seen.extend(messages)
            yield {"type": "text-delta", "delta": "ok"}

    monkeypatch.setattr(llm_lib, "stream_llm_turn", fake_llm)
    return seen


async def test_stopped_turn_is_remembered(asgi_client, tmp_path, monkeypatch):
    started = asyncio.Event()
    real_tool = chat_client.execute_local_tool

    async def tool(name, *args, **kw):
        if name == "bash":
            started.set()
            await asyncio.sleep(30)
        return await real_tool(name, *args, **kw)

    async def first_turn(_messages):
        yield {"type": "tool-call", "tool_call_id": "c1", "tool_name": "writeFile", "input": {"path": "a.txt", "content": "hi"}}
        yield {"type": "tool-call", "tool_call_id": "c2", "tool_name": "bash", "input": {"command": "x"}}

    seen = _record_history(monkeypatch, first_turn)
    monkeypatch.setattr(chat_client, "execute_local_tool", tool)
    api, ctrl = await _controller(asgi_client, tmp_path)
    ctrl.submit(user_text="first", mode=Mode.BUILD, model="claude-opus-4-6")
    await asyncio.wait_for(started.wait(), 5)
    await ctrl.close()  # what happens on quit

    saved = (await api.get_session(ctrl.session_id))["messages"]
    assert [p["state"] for p in saved[1]["parts"]] == ["output-available", "output-error"]

    await ctrl.submit(user_text="second", mode=Mode.BUILD, model="claude-opus-4-6")
    assert [m.role for m in seen] == ["user", "assistant", "user"]
    assert seen[1].parts[0].output["path"] == "a.txt" and seen[1].parts[1].error_text == "Cancelled"


async def test_turn_that_hits_the_round_limit_is_remembered(asgi_client, tmp_path, monkeypatch):
    async def first_turn(messages):
        yield {"type": "tool-call", "tool_call_id": f"c{len(messages)}", "tool_name": "glob", "input": {"pattern": "*"}}

    seen = _record_history(monkeypatch, first_turn)
    monkeypatch.setattr(chat_client, "MAX_TOOL_ROUNDS", 2)
    _, ctrl = await _controller(asgi_client, tmp_path)
    await ctrl.submit(user_text="first", mode=Mode.BUILD, model="claude-opus-4-6")
    assert "maximum" in ctrl.error
    await ctrl.submit(user_text="second", mode=Mode.BUILD, model="claude-opus-4-6")
    assert [m.role for m in seen] == ["user", "assistant", "assistant", "user"]


async def test_failed_turn_is_sent_later_if_it_could_not_be_saved(asgi_client, tmp_path, monkeypatch):
    async def first_turn(_messages):
        yield {"type": "text-delta", "delta": "partial"}
        raise RuntimeError("provider down")

    seen = _record_history(monkeypatch, first_turn)
    api, ctrl = await _controller(asgi_client, tmp_path)

    async def offline(*_a, **_kw):
        raise httpx.ConnectError("offline")

    with monkeypatch.context() as m:
        m.setattr(asgi_client, "post", offline)
        await ctrl.submit(user_text="first", mode=Mode.PLAN, model="claude-opus-4-6")
    assert ctrl.error == "provider down"
    assert (await api.get_session(ctrl.session_id))["messages"] == []

    await ctrl.submit(user_text="second", mode=Mode.BUILD, model="claude-opus-4-6")
    assert [m.parts[0].text for m in seen] == ["first", "partial", "second"]
    saved = (await api.get_session(ctrl.session_id))["messages"]
    assert [m["metadata"]["mode"] for m in saved] == ["PLAN", "PLAN", "BUILD", "BUILD"]
