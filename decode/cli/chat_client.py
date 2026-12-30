import asyncio
import json
import uuid
from collections.abc import AsyncIterator, Callable
from pathlib import Path
from typing import Any, Literal
import httpx

from decode.cli.approvals import ApprovalGate, Ask
from decode.cli.local_tools import execute_local_tool
from decode.shared.schemas import ChatMessage, MessageMetadata, Mode, TextPart, ToolPart
from decode.shared.stream import apply_stream_event

MAX_TOOL_ROUNDS = 15


async def iter_sse_events(response: httpx.Response) -> AsyncIterator[dict[str, Any]]:
    async for line in response.aiter_lines():
        if not line or line.startswith(":"):
            continue
        if line.startswith("data:"):
            raw = line[len("data:") :].strip()
            if raw and raw != "[DONE]":
                yield json.loads(raw)


async def extract_http_error(response: httpx.Response) -> str:
    body = await response.aread()
    try:
        parsed = json.loads(body.decode("utf-8"))
        if isinstance(parsed, dict):
            return str(parsed.get("error") or parsed.get("detail") or f"HTTP {response.status_code}")
    except Exception:
        pass
    return body.decode("utf-8", errors="replace").strip() or f"HTTP {response.status_code}"


def describe_error(exc: Exception, api_url: str) -> str:
    if isinstance(exc, (httpx.ConnectError, httpx.ConnectTimeout)):
        return f"Cannot reach the Decode server at {api_url}. Is it running?"
    return str(exc) or type(exc).__name__


class SessionApiClient:
    def __init__(
        self,
        api_url: str,
        get_token: Callable[[], str | None],
        on_unauthorized: Callable[[], None] | None = None,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self.api_url = api_url.rstrip("/")
        self._get_token = get_token
        self._on_unauthorized = on_unauthorized
        self._external_client = http_client

    def _headers(self) -> dict[str, str]:
        token = self._get_token()
        return {"Authorization": f"Bearer {token}"} if token else {}

    async def _request(self, method: str, path: str, **kwargs: Any) -> Any:
        own = self._external_client is None
        client = self._external_client or httpx.AsyncClient(timeout=30.0)
        try:
            res = await client.request(method, f"{self.api_url}{path}", headers=self._headers(), **kwargs)
            if res.status_code == 401 and self._on_unauthorized:
                self._on_unauthorized()
            if res.status_code >= 400:
                raise RuntimeError(await extract_http_error(res))
            return res.json()
        except httpx.HTTPError as exc:
            raise RuntimeError(describe_error(exc, self.api_url)) from exc
        finally:
            if own:
                await client.aclose()

    async def list_sessions(self) -> list[dict[str, Any]]:
        return await self._request("GET", "/sessions")

    async def get_session(self, session_id: str) -> dict[str, Any]:
        return await self._request("GET", f"/sessions/{session_id}")

    async def create_session(self, title: str) -> dict[str, Any]:
        return await self._request("POST", "/sessions", json={"title": title})

    async def get_balance(self) -> int:
        return (await self._request("GET", "/billing/balance"))["balance"]

    async def grant_credits(self, credits: int = 1000) -> int:
        return (await self._request("POST", "/billing/grant", json={"credits": credits}))["balance"]

    async def create_checkout_url(self) -> str:
        return (await self._request("POST", "/billing/checkout"))["url"]

    async def create_portal_url(self) -> str:
        return (await self._request("POST", "/billing/portal"))["url"]


class ChatController:
    def __init__(
        self,
        *,
        api_url: str,
        session_id: str,
        initial_messages: list[ChatMessage],
        get_token: Callable[[], str | None],
        on_unauthorized: Callable[[], None] | None = None,
        on_update: Callable[[], None] = lambda: None,
        cwd: Path | None = None,
        http_client: httpx.AsyncClient | None = None,
        ask: Ask | None = None,
    ) -> None:
        self._gate = ApprovalGate(ask) if ask else None
        self.api_url = api_url.rstrip("/")
        self.session_id = session_id
        self.messages: list[ChatMessage] = list(initial_messages)
        self.api_url = api_url.rstrip("/")
        self.session_id = session_id
        self.messages: list[ChatMessage] = list(initial_messages)
        self.status: Literal["idle", "submitted", "streaming"] = "idle"
        self.error: str | None = None
        self._get_token = get_token
        self._on_unauthorized = on_unauthorized
        self._on_update = on_update
        self._cwd = cwd
        self._external_client = http_client
        self._current_task: asyncio.Task[None] | None = None
        self._saving_task: asyncio.Task[None] | None = None
        self._saved_count = len(self.messages)  # messages the server already has

    def _headers(self) -> dict[str, str]:
        token = self._get_token()
        return {"Authorization": f"Bearer {token}"} if token else {}

    def abort(self) -> None:
        task = self._current_task
        # A turn that is already saving has stopped; cancelling it again would lose the save.
        if task and not task.done() and task is not self._saving_task:
            task.cancel()

    async def close(self, timeout: float = 3.0) -> None:
        """Stop the current turn and give it a moment to be saved."""
        self.abort()
        if self._current_task:
            await asyncio.wait({self._current_task}, timeout=timeout)

    def submit(self, *, user_text: str, mode: Mode, model: str) -> asyncio.Task[None]:
        previous = self._current_task
        self.abort()
        self._current_task = asyncio.create_task(self._run_turn(user_text, mode, model, previous))
        return self._current_task

    async def _stream_once(
        self, client: httpx.AsyncClient, payload_messages: list[ChatMessage], mode: Mode, model: str
    ) -> ChatMessage:
        assistant_msg = ChatMessage(
            id=f"pending_{uuid.uuid4().hex[:8]}",
            role="assistant",
            parts=[],
            metadata=MessageMetadata(mode=mode, model=model),
        )
        self.messages.append(assistant_msg)
        self.status = "submitted"
        self._on_update()

        body = {
            "id": self.session_id,
            "messages": [m.model_dump(mode="json") for m in payload_messages],
            "mode": mode.value,
            "model": model,
        }
        async with client.stream("POST", f"{self.api_url}/chat", json=body, headers=self._headers()) as response:
            if response.status_code == 401 and self._on_unauthorized:
                self._on_unauthorized()
            if response.status_code >= 400:
                raise RuntimeError(await extract_http_error(response))

            self.status = "streaming"
            self._on_update()

            async for event in iter_sse_events(response):
                etype = event.get("type")
                if etype == "start":
                    assistant_msg.id = event["message_id"]
                elif etype == "finish":
                    assistant_msg.metadata.duration_ms = event.get("duration_ms")
                    usage = event.get("usage") or {}
                    assistant_msg.metadata.input_tokens = usage.get("input_tokens")
                    assistant_msg.metadata.output_tokens = usage.get("output_tokens")
                elif etype == "error":
                    raise RuntimeError(event.get("error", "Stream error"))
                else:
                    apply_stream_event(assistant_msg.parts, event)
                self._on_update()

        return assistant_msg

    async def _execute_tool_part(self, part: ToolPart, mode: Mode) -> None:
        async def execute() -> Any:
            return await execute_local_tool(part.tool_name, part.input, mode, cwd=self._cwd)

        try:
            if self._gate and mode == Mode.BUILD:
                part.output = await self._gate.run(part.tool_name, part.input, execute, self._cwd)
            else:
                part.output = await execute()
            part.state = "output-available"
        except Exception as exc:
            part.error_text = str(exc)
            part.state = "output-error"
        self._on_update()

    def _close_interrupted_message(self) -> None:
        """After an abort/error: drop an empty reply and stop tools showing as running."""
        last = self.messages[-1]
        if last.role != "assistant":
            return
        if not last.parts:
            self.messages.pop()
            return
        for part in last.parts:
            if isinstance(part, ToolPart) and part.state not in ("output-available", "output-error"):
                part.state = "output-error"
                part.error_text = "Cancelled"

    async def _save_interrupted_turn(self, client: httpx.AsyncClient) -> None:
        """Tell the server about a turn that didn't finish, so the model remembers it."""
        end = len(self.messages)
        unsaved = self.messages[self._saved_count : end]
        if not unsaved:
            return
        self._saving_task = asyncio.current_task()
        try:
            response = await client.post(
                f"{self.api_url}/sessions/{self.session_id}/messages",
                json={"messages": [m.model_dump(mode="json") for m in unsaved]},
                headers=self._headers(),
                timeout=10.0,
            )
        except httpx.HTTPError:
            return  # still unsaved, so it is sent along with the next prompt
        if response.is_success:
            self._saved_count = max(self._saved_count, end)

    async def _run_turn(
        self, user_text: str, mode: Mode, model: str, previous: asyncio.Task[None] | None = None
    ) -> None:
        if previous is not None:
            # Let the aborted turn finish cleaning up, or it would reset our status to idle.
            await asyncio.wait({previous})
        self.error = None
        user_msg = ChatMessage(
            id=f"usr_{uuid.uuid4().hex[:12]}",
            role="user",
            parts=[TextPart(text=user_text)],
            metadata=MessageMetadata(mode=mode, model=model),
        )
        self.messages.append(user_msg)
        self._on_update()

        own = self._external_client is None
        client = self._external_client or httpx.AsyncClient(timeout=httpx.Timeout(10.0, read=255.0, write=30.0, pool=10.0))
        try:
            for _ in range(MAX_TOOL_ROUNDS):
                assistant_msg = await self._stream_once(client, self.messages[self._saved_count :], mode, model)
                pending = [
                    p for p in assistant_msg.parts
                    if isinstance(p, ToolPart) and p.state not in ("output-available", "output-error")
                ]
                if not pending:
                    self._saved_count = len(self.messages)  # the server saves finished turns itself
                    return
                await asyncio.gather(*(self._execute_tool_part(tp, mode) for tp in pending))
            self.error = f"Reached maximum tool execution rounds ({MAX_TOOL_ROUNDS})."
        except asyncio.CancelledError:
            self._close_interrupted_message()
            return
        except Exception as exc:
            self._close_interrupted_message()
            self.error = describe_error(exc, self.api_url)
        finally:
            self.status = "idle"
            self._on_update()
            try:
                await self._save_interrupted_turn(client)
            finally:
                if own:
                    await client.aclose()
