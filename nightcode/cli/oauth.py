import asyncio
import base64
import hashlib
import hmac
import json
import secrets
import threading
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any
import httpx

from nightcode.cli.auth_store import save_auth

LOGIN_TIMEOUT_SECONDS = 300


def to_base64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def from_base64url(encoded: str) -> bytes:
    padded = encoded + "=" * (-len(encoded) % 4)
    return base64.urlsafe_b64decode(padded.encode("ascii"))


def generate_pkce_pair() -> tuple[str, str]:
    verifier = to_base64url(secrets.token_bytes(32))
    challenge = to_base64url(hashlib.sha256(verifier.encode("ascii")).digest())
    return verifier, challenge


def encode_state(port: int, nonce: str) -> str:
    raw = json.dumps({"port": port, "nonce": nonce}, separators=(",", ":")).encode("utf-8")
    return to_base64url(raw)


def decode_state(state: str) -> dict[str, Any]:
    encoded = state.split(".", 1)[0]
    if not encoded:
        raise ValueError("Invalid state")
    return json.loads(from_base64url(encoded).decode("utf-8"))


async def perform_login(api_url: str = "http://localhost:3000", client_id: str = "nightcode-cli") -> str:
    nonce = secrets.token_urlsafe(16)
    code_verifier, code_challenge = generate_pkce_pair()
    loop = asyncio.get_running_loop()
    result_future: asyncio.Future[str] = loop.create_future()

    class CallbackHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            return

        def _reply(self, status: int, body: str) -> None:
            self.send_response(status)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.end_headers()
            self.wfile.write(body.encode("utf-8"))

        def do_GET(self) -> None:
            parsed = urllib.parse.urlparse(self.path)
            if parsed.path != "/callback":
                self._reply(404, "Not found")
                return
            qs = urllib.parse.parse_qs(parsed.query)
            if "error" in qs:
                err = qs.get("error_description", qs["error"])[0]
                self._reply(400, f"Authentication failed: {err}")
                if not result_future.done():
                    loop.call_soon_threadsafe(result_future.set_exception, RuntimeError(err))
                return
            code = (qs.get("code") or [None])[0]
            state = (qs.get("state") or [None])[0]
            if not code or not state:
                self._reply(400, "Missing code or state")
                return
            try:
                payload = decode_state(state)
                if not hmac.compare_digest(str(payload.get("nonce", "")), nonce):
                    raise ValueError("State nonce mismatch")
            except Exception as exc:
                self._reply(400, "Invalid state")
                if not result_future.done():
                    loop.call_soon_threadsafe(result_future.set_exception, exc)
                return

            self._reply(200, "Authenticated! You can close this tab and return to NightCode.")
            if not result_future.done():
                loop.call_soon_threadsafe(result_future.set_result, code)

    server = HTTPServer(("127.0.0.1", 0), CallbackHandler)
    port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()

    try:
        state = encode_state(port, nonce)
        redirect_uri = f"{api_url.rstrip('/')}/auth/callback"
        params = urllib.parse.urlencode({
            "response_type": "code",
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "scope": "openid email profile",
            "state": state,
            "code_challenge": code_challenge,
            "code_challenge_method": "S256",
        })
        webbrowser.open(f"{api_url.rstrip('/')}/auth/oauth/authorize?{params}")
        code = await asyncio.wait_for(result_future, timeout=LOGIN_TIMEOUT_SECONDS)

        async with httpx.AsyncClient(timeout=15.0) as client:
            res = await client.post(
                f"{api_url.rstrip('/')}/auth/oauth/token",
                data={
                    "grant_type": "authorization_code",
                    "code": code,
                    "redirect_uri": redirect_uri,
                    "client_id": client_id,
                    "code_verifier": code_verifier,
                },
            )
            res.raise_for_status()
            token = res.json()["access_token"]

        save_auth(token)
        return token
    finally:
        server.shutdown()
        server.server_close()
