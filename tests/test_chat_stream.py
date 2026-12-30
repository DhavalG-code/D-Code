import json
import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from decode.db.engine import get_db
from decode.db.models import Base
from decode.server.app import app
from decode.server.dependencies import get_current_user_id, require_credits_balance
from decode.server.lib import llm as llm_lib


def parse_sse(text: str) -> list[dict]:
    return [json.loads(line[5:].strip()) for line in text.splitlines() if line.startswith("data:")]


@pytest.fixture
async def client():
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


async def test_plain_text_stream_persists_to_db(client, monkeypatch):
    async def fake_stream(**_kw):
        yield {"type": "reasoning-delta", "delta": "thinking"}
        yield {"type": "text-delta", "delta": "Hello world"}
        yield {"type": "usage", "input_tokens": 100, "output_tokens": 20}

    monkeypatch.setattr(llm_lib, "stream_llm_turn", fake_stream)
    sid = (await client.post("/sessions", json={"title": "Test"})).json()["id"]

    r = await client.post("/chat", json={
        "id": sid, "mode": "BUILD", "model": "claude-opus-4-6",
        "messages": [{"id": "u1", "role": "user", "parts": [{"type": "text", "text": "Hi"}]}],
    })
    assert r.status_code == 200
    events = parse_sse(r.text)
    assert any(e["type"] == "text-delta" and e["delta"] == "Hello world" for e in events)

    detail = (await client.get(f"/sessions/{sid}")).json()
    assert len(detail["messages"]) == 2


async def test_pending_tool_defers_save_and_round2_merges(client, monkeypatch):
    calls = {"n": 0}
    async def fake_stream(**_kw):
        calls["n"] += 1
        if calls["n"] == 1:
            yield {"type": "tool-call", "tool_call_id": "c1", "tool_name": "readFile", "input": {"path": "a.py"}}
            yield {"type": "usage", "input_tokens": 50, "output_tokens": 10}
        else:
            yield {"type": "text-delta", "delta": "File read!"}
            yield {"type": "usage", "input_tokens": 80, "output_tokens": 15}

    monkeypatch.setattr(llm_lib, "stream_llm_turn", fake_stream)
    sid = (await client.post("/sessions", json={"title": "Tool test"})).json()["id"]
    u_msg = {"id": "u1", "role": "user", "parts": [{"type": "text", "text": "Read a.py"}]}

    r1 = await client.post("/chat", json={"id": sid, "mode": "BUILD", "model": "claude-opus-4-6", "messages": [u_msg]})
    ev1 = parse_sse(r1.text)
    a1_id = next(e["message_id"] for e in ev1 if e["type"] == "start")

    # Deferred: DB still has 0 saved messages!
    assert (await client.get(f"/sessions/{sid}")).json()["messages"] == []

    # Round 2: send [u_msg, assistant_with_output]
    a1_done = {
        "id": a1_id, "role": "assistant",
        "parts": [{"type": "tool", "tool_call_id": "c1", "tool_name": "readFile", "input": {"path": "a.py"}, "state": "output-available", "output": {"content": "ok"}}],
    }
    r2 = await client.post("/chat", json={"id": sid, "mode": "BUILD", "model": "claude-opus-4-6", "messages": [u_msg, a1_done]})
    assert r2.status_code == 200
    saved = (await client.get(f"/sessions/{sid}")).json()["messages"]
    assert [m["id"] for m in saved][:2] == ["u1", a1_id]
    assert len(saved) == 3


async def test_saving_a_turn_checks_owner_and_tool_results(client):
    sid = (await client.post("/sessions", json={"title": "Save"})).json()["id"]
    pending = {"type": "tool", "tool_call_id": "c1", "tool_name": "glob", "input": {}, "state": "input-available"}
    body = {"messages": [{"id": "a1", "role": "assistant", "parts": [pending]}]}
    assert (await client.post(f"/sessions/{sid}/messages", json=body)).status_code == 422

    body["messages"][0]["parts"] = [{"type": "text", "text": "partial"}]
    app.dependency_overrides[get_current_user_id] = lambda: "someone-else"
    assert (await client.post(f"/sessions/{sid}/messages", json=body)).status_code == 404
    app.dependency_overrides[get_current_user_id] = lambda: "dev-user"
    for _ in range(2):  # saving twice must not duplicate the message
        assert (await client.post(f"/sessions/{sid}/messages", json=body)).status_code == 204
    assert len((await client.get(f"/sessions/{sid}")).json()["messages"]) == 1
