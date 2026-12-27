import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from nightcode.db.engine import get_db
from nightcode.db.models import Base
from nightcode.server.app import app
from nightcode.server.dependencies import get_current_user_id, require_credits_balance


@pytest.fixture
async def client():
    test_engine = create_async_engine("sqlite+aiosqlite:///:memory:", future=True)
    TestSession = async_sessionmaker(test_engine, expire_on_commit=False, class_=AsyncSession)
    async with test_engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    active_user = {"id": "alice"}

    async def override_db():
        async with TestSession() as session:
            yield session

    async def override_user():
        return active_user["id"]

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_current_user_id] = override_user
    app.dependency_overrides[require_credits_balance] = lambda: 1000

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as ac:
        ac.active_user = active_user  # helper for switching users mid-test
        yield ac

    app.dependency_overrides.clear()
    await test_engine.dispose()

async def test_create_list_and_detail_session(client):
    r1 = await client.post("/sessions", json={"title": "First task"})
    assert r1.status_code == 201
    s1 = r1.json()
    assert s1["messages"] == []

    r_list = await client.get("/sessions")
    assert r_list.status_code == 200
    items = r_list.json()
    assert len(items) == 1
    assert "messages" not in items[0]  # lightweight summary skips messages!

    r_detail = await client.get(f"/sessions/{s1['id']}")
    assert r_detail.status_code == 200
    assert r_detail.json()["title"] == "First task"


async def test_cross_user_idor_returns_404(client):
    r = await client.post("/sessions", json={"title": "Alice secret"})
    alice_sid = r.json()["id"]

    # Switch authenticated user to Bob
    client.active_user["id"] = "bob"

    r_bob = await client.get(f"/sessions/{alice_sid}")
    assert r_bob.status_code == 404
    assert r_bob.json() == {"error": "Session not found"}

    r_bob_list = await client.get("/sessions")
    assert r_bob_list.json() == []