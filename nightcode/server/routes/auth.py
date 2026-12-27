import base64
import hashlib
import hmac
import html
import json
import os
import secrets
import time
import urllib.parse
from dataclasses import dataclass
from fastapi import APIRouter, Form, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse

router = APIRouter(prefix="/auth", tags=["auth"])
JWT_SECRET = (os.getenv("JWT_SECRET") or "dev-nightcode-secret-change-me").encode("utf-8")


@dataclass
class PendingAuthCode:
    user_id: str
    client_id: str
    redirect_uri: str
    code_challenge: str
    expires_at: float


_PENDING_CODES: dict[str, PendingAuthCode] = {}


def _b64u_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64u_decode(val: str) -> bytes:
    return base64.urlsafe_b64decode((val + "=" * (-len(val) % 4)).encode("ascii"))


def sign_access_token(user_id: str, ttl_seconds: int = 86400 * 7) -> str:
    payload = _b64u_encode(json.dumps({"sub": user_id, "exp": int(time.time()) + ttl_seconds}).encode())
    sig = _b64u_encode(hmac.new(JWT_SECRET, payload.encode(), hashlib.sha256).digest())
    return f"{payload}.{sig}"


def verify_access_token(token: str) -> str | None:
    try:
        payload_b64, sig_b64 = token.split(".", 1)
        expected = _b64u_encode(hmac.new(JWT_SECRET, payload_b64.encode(), hashlib.sha256).digest())
        if not hmac.compare_digest(sig_b64, expected):
            return None
        payload = json.loads(_b64u_decode(payload_b64))
        if payload.get("exp", 0) < time.time():
            return None
        sub = payload.get("sub")
        return sub if isinstance(sub, str) and sub else None
    except Exception:
        return None


def verify_pkce_s256(code_verifier: str, expected_challenge: str) -> bool:
    computed = _b64u_encode(hashlib.sha256(code_verifier.encode("utf-8")).digest())
    return hmac.compare_digest(computed.encode("utf-8"), expected_challenge.encode("utf-8"))


def _require_own_callback(request: Request, redirect_uri: str) -> None:
    """Auth codes may only ever be sent to this server's own /auth/callback relay."""
    if redirect_uri != str(request.url_for("oauth_callback_relay")):
        raise HTTPException(status_code=400, detail="Invalid redirect_uri")


@router.get("/oauth/authorize", response_class=HTMLResponse)
async def authorize_page(
    request: Request,
    client_id: str = Query(...),
    redirect_uri: str = Query(...),
    state: str = Query(...),
    code_challenge: str = Query(...),
    code_challenge_method: str = Query("S256"),
):
    if code_challenge_method != "S256":
        raise HTTPException(status_code=400, detail="Only S256 PKCE is supported")
    _require_own_callback(request, redirect_uri)
    client_id, redirect_uri, state, code_challenge = (
        html.escape(v, quote=True) for v in (client_id, redirect_uri, state, code_challenge)
    )
    return f"""<html><body style="font-family:system-ui;background:#0d0d12;color:#e6e9f5;padding:48px;max-width:460px;margin:auto">
      <h2>Authorize NightCode CLI</h2>
      <form method="post" action="/auth/oauth/approve">
        <input type="hidden" name="client_id" value="{client_id}" />
        <input type="hidden" name="redirect_uri" value="{redirect_uri}" />
        <input type="hidden" name="state" value="{state}" />
        <input type="hidden" name="code_challenge" value="{code_challenge}" />
        <label>Username:<br/><input name="username" value="dev-user" style="padding:8px;width:100%;margin:8px 0 16px" /></label>
        <button type="submit" style="padding:10px 20px;background:#56d6c2;border:none;border-radius:6px;font-weight:700">Approve &amp; Sign In</button>
      </form></body></html>"""


@router.post("/oauth/approve")
async def approve_login(
    request: Request,
    username: str = Form("dev-user"),
    client_id: str = Form(...),
    redirect_uri: str = Form(...),
    state: str = Form(...),
    code_challenge: str = Form(...),
):
    _require_own_callback(request, redirect_uri)
    code = secrets.token_urlsafe(24)
    _PENDING_CODES[code] = PendingAuthCode(
        user_id=username.strip() or "dev-user",
        client_id=client_id,
        redirect_uri=redirect_uri,
        code_challenge=code_challenge,
        expires_at=time.time() + 60,
    )
    qs = urllib.parse.urlencode({"code": code, "state": state})
    return RedirectResponse(url=f"{redirect_uri}?{qs}", status_code=302)


@router.get("/callback")
async def oauth_callback_relay(
    code: str | None = Query(None),
    state: str | None = Query(None),
    error: str | None = Query(None),
    error_description: str | None = Query(None),
):
    if error:
        raise HTTPException(status_code=400, detail=error_description or error)
    if not code or not state:
        raise HTTPException(status_code=400, detail="Missing authorization code or state")
    try:
        payload = json.loads(_b64u_decode(state.split(".", 1)[0]))
        port = payload.get("port")
        if type(port) is not int or not (1024 <= port <= 65535):
            raise ValueError("Invalid port")
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid authentication state")
    qs = urllib.parse.urlencode({"code": code, "state": state})
    return RedirectResponse(url=f"http://127.0.0.1:{port}/callback?{qs}", status_code=302)


@router.post("/oauth/token")
async def exchange_token(
    grant_type: str = Form(...),
    code: str = Form(...),
    redirect_uri: str = Form(...),
    client_id: str = Form(...),
    code_verifier: str = Form(...),
):
    if grant_type != "authorization_code":
        raise HTTPException(status_code=400, detail="Unsupported grant_type")
    pending = _PENDING_CODES.pop(code, None)
    if pending is None or pending.expires_at < time.time():
        raise HTTPException(status_code=400, detail="Invalid or expired authorization code")
    if pending.client_id != client_id or pending.redirect_uri != redirect_uri:
        raise HTTPException(status_code=400, detail="Client or redirect_uri mismatch")
    if not verify_pkce_s256(code_verifier, pending.code_challenge):
        raise HTTPException(status_code=400, detail="PKCE verification failed")
    return {"access_token": sign_access_token(pending.user_id), "token_type": "Bearer"}
