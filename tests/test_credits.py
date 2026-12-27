import httpx
import pytest
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from nightcode.db.engine import get_db
from nightcode.db.models import Base
from nightcode.server.app import app
from nightcode.server.dependencies import get_current_user_id, require_credits_balance
from nightcode.server.lib.billing import get_available_credits_balance, record_ledger_event
from nightcode.server.lib.credits import calculate_credits_for_usage


def test_decimal_credit_math_avoids_float_overcharge():
    # Exact $0.0700 (float math.ceil(0.07 / 0.01) would wrongly give 8!)
    assert calculate_credits_for_usage(provider="anthropic", model_id="claude-opus-4-6", input_tokens=14_000, output_tokens=0) == 7
    assert calculate_credits_for_usage(provider="anthropic", model_id="claude-opus-4-6", input_tokens=0, output_tokens=0) == 0
    assert calculate_credits_for_usage(provider="openai", model_id="gpt-5.4-nano", input_tokens=10, output_tokens=10) == 1
    with pytest.raises(ValueError):
        calculate_credits_for_usage(provider="anthropic", model_id="claude-opus-4-6", input_tokens=True, output_tokens=0)


async def test_idempotent_ledger_and_402_gate():
    eng = create_async_engine("sqlite+aiosqlite:///:memory:", future=True)
    SL = async_sessionmaker(eng, expire_on_commit=False, class_=AsyncSession)
    async with eng.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    async with SL() as db:
        # 0 balance -> 402 Payment Required!
        with pytest.raises(HTTPException) as exc:
            await require_credits_balance(user_id="alice", db=db)
        assert exc.value.status_code == 402

        assert await record_ledger_event(db, user_id="alice", event_id="grant:1", delta=100, reason="signup") is True
        assert await record_ledger_event(db, user_id="alice", event_id="llm-turn:m1", delta=-7, reason="chat") is True
        # Duplicate retry -> safe no-op!
        assert await record_ledger_event(db, user_id="alice", event_id="llm-turn:m1", delta=-7, reason="chat") is False
        assert await get_available_credits_balance(db, "alice") == 93
        assert await require_credits_balance(user_id="alice", db=db) == 93

    await eng.dispose()


async def test_billing_routes_grant_and_balance():
    eng = create_async_engine("sqlite+aiosqlite:///:memory:", future=True)
    SL = async_sessionmaker(eng, expire_on_commit=False, class_=AsyncSession)
    async with eng.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    async def ov_db():
        async with SL() as s:
            yield s

    async def ov_u():
        return "alice"

    app.dependency_overrides[get_db] = ov_db
    app.dependency_overrides[get_current_user_id] = ov_u
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as ac:
        assert (await ac.get("/billing/balance")).json() == {"balance": 0}
        r = await ac.post("/billing/grant", json={"credits": 1000, "event_id": "ord-1"})
        assert r.status_code == 200 and r.json() == {"applied": True, "balance": 1000}
        # Duplicate grant with same event_id -> idempotent!
        r2 = await ac.post("/billing/grant", json={"credits": 1000, "event_id": "ord-1"})
        assert r2.json() == {"applied": False, "balance": 1000}
    app.dependency_overrides.clear()
    await eng.dispose()


async def test_chat_is_gated_and_bills_every_tool_round(monkeypatch):
    from nightcode.server.lib import llm as llm_lib

    eng = create_async_engine("sqlite+aiosqlite:///:memory:", future=True)
    SL = async_sessionmaker(eng, expire_on_commit=False, class_=AsyncSession)
    async with eng.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    async def ov_db():
        async with SL() as s:
            yield s

    async def ov_u():
        return "alice"

    async def fake_stream(*, messages, **_kw):
        if len(messages) == 1:
            yield {"type": "tool-call", "tool_call_id": "c1", "tool_name": "readFile", "input": {"path": "a"}}
        else:
            yield {"type": "text-delta", "delta": "done"}
        yield {"type": "usage", "input_tokens": 14_000, "output_tokens": 0}

    monkeypatch.setattr(llm_lib, "stream_llm_turn", fake_stream)
    app.dependency_overrides[get_db] = ov_db
    app.dependency_overrides[get_current_user_id] = ov_u
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as ac:
            denied = await ac.post("/sessions", json={"title": "x"})
            assert denied.status_code == 402 and "/upgrade" in denied.json()["error"]

            await ac.post("/billing/grant", json={"credits": 100})
            sid = (await ac.post("/sessions", json={"title": "x"})).json()["id"]
            body = {"id": sid, "mode": "BUILD", "model": "claude-opus-4-6",
                    "messages": [{"id": "u1", "role": "user", "parts": [{"type": "text", "text": "hi"}]}]}
            await ac.post("/chat", json=body)
            assert (await ac.get(f"/sessions/{sid}")).json()["messages"] == []  # save deferred...
            assert (await ac.get("/billing/balance")).json() == {"balance": 93}  # ...but billed

            body["messages"].append({"id": "a1", "role": "assistant", "parts": [
                {"type": "tool", "tool_call_id": "c1", "tool_name": "readFile", "state": "output-available", "output": {}}]})
            await ac.post("/chat", json=body)
            assert (await ac.get("/billing/balance")).json() == {"balance": 86}

            await ac.post("/billing/grant", json={"credits": 1, "event_id": "x"})
            async with SL() as s:
                await record_ledger_event(s, user_id="alice", event_id="drain", delta=-87, reason="chat")
            assert (await ac.post("/chat", json=body)).status_code == 402
    finally:
        app.dependency_overrides.clear()
        await eng.dispose()


def test_long_prompts_use_the_higher_rate():
    def credits(tokens):
        return calculate_credits_for_usage(
            provider="anthropic", model_id="claude-haiku-5-5", input_tokens=tokens, output_tokens=100_000
        )

    assert credits(100_000) == 6  # $0.01 + $0.05
    assert credits(100_001) == 31  # just over $0.05 + $0.25
