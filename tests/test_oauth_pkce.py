import urllib.parse
import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from nightcode.cli.oauth import encode_state, generate_pkce_pair, to_base64url
from nightcode.db.engine import get_db
from nightcode.db.models import Base
from nightcode.server.app import app


@pytest.fixture
async def auth_client():
    eng = create_async_engine("sqlite+aiosqlite:///:memory:", future=True)
    SL = async_sessionmaker(eng, expire_on_commit=False, class_=AsyncSession)
    async with eng.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    async def ov_db():
        async with SL() as s:
            yield s

    app.dependency_overrides[get_db] = ov_db
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as ac:
        yield ac
    app.dependency_overrides.clear()
    await eng.dispose()


async def test_unauthenticated_sessions_returns_401(auth_client):
    r = await auth_client.get("/sessions")
    assert r.status_code == 401
    assert "login" in r.json()["error"].lower()


async def test_full_pkce_flow_and_single_use_code(auth_client):
    verifier, challenge = generate_pkce_pair()
    assert "=" not in challenge
    state = encode_state(54321, "nonce-123")
    redirect_uri = "http://test/auth/callback"

    r_app = await auth_client.post("/auth/oauth/approve", data={
        "username": "alice", "client_id": "nightcode-cli",
        "redirect_uri": redirect_uri, "state": state, "code_challenge": challenge,
    }, follow_redirects=False)
    assert r_app.status_code == 302
    code = urllib.parse.parse_qs(urllib.parse.urlparse(r_app.headers["location"]).query)["code"][0]

    # Test server callback relay bounces safely to 127.0.0.1:54321
    r_cb = await auth_client.get(f"/auth/callback?code={code}&state={state}", follow_redirects=False)
    assert r_cb.status_code == 302
    assert r_cb.headers["location"].startswith("http://127.0.0.1:54321/callback?")

    # Exchange valid verifier -> Bearer token
    r_tok = await auth_client.post("/auth/oauth/token", data={
        "grant_type": "authorization_code", "code": code,
        "redirect_uri": redirect_uri, "client_id": "nightcode-cli", "code_verifier": verifier,
    })
    assert r_tok.status_code == 200
    token = r_tok.json()["access_token"]

    # Token unlocks /sessions!
    r_s = await auth_client.get("/sessions", headers={"Authorization": f"Bearer {token}"})
    assert r_s.status_code == 200

    # Replaying the exact same auth code MUST fail!
    r_replay = await auth_client.post("/auth/oauth/token", data={
        "grant_type": "authorization_code", "code": code,
        "redirect_uri": redirect_uri, "client_id": "nightcode-cli", "code_verifier": verifier,
    })
    assert r_replay.status_code == 400


async def test_tampered_verifier_and_bad_callback_port_rejected(auth_client):
    verifier, challenge = generate_pkce_pair()
    state = encode_state(54321, "n2")
    r_app = await auth_client.post("/auth/oauth/approve", data={
        "username": "alice", "client_id": "nightcode-cli",
        "redirect_uri": "http://test/auth/callback", "state": state, "code_challenge": challenge,
    }, follow_redirects=False)
    code = urllib.parse.parse_qs(urllib.parse.urlparse(r_app.headers["location"]).query)["code"][0]

    r_bad = await auth_client.post("/auth/oauth/token", data={
        "grant_type": "authorization_code", "code": code,
        "redirect_uri": "http://test/auth/callback", "client_id": "nightcode-cli",
        "code_verifier": verifier + "TAMPERED",
    })
    assert r_bad.status_code == 400

    bad_state = to_base64url(b'{"port": 80, "nonce": "x"}')
    assert (await auth_client.get(f"/auth/callback?code=abc&state={bad_state}")).status_code == 400


async def test_consent_page_escapes_input_and_rejects_foreign_redirects(auth_client):
    params = {
        "client_id": "nightcode-cli", "redirect_uri": "http://test/auth/callback",
        "state": '"><script>alert(1)</script>', "code_challenge": "x",
    }
    page = await auth_client.get("/auth/oauth/authorize", params=params)
    assert page.status_code == 200
    assert "<script>" not in page.text

    evil = {**params, "redirect_uri": "https://evil.example/cb"}
    assert (await auth_client.get("/auth/oauth/authorize", params=evil)).status_code == 400
    r = await auth_client.post("/auth/oauth/approve", data=evil, follow_redirects=False)
    assert r.status_code == 400
