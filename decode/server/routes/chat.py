import json
import time
import uuid
from typing import Any
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from decode.db.engine import get_db
from decode.db.models import SessionRecord
from decode.server.dependencies import get_current_user_id, require_credits_balance
from decode.server.lib import llm as llm_lib
from decode.server.lib.billing import record_ledger_event
from decode.server.lib.credits import calculate_credits_for_usage
from decode.server.system_prompt import build_system_prompt
from decode.shared.models import SupportedChatModel, find_supported_chat_model
from decode.shared.schemas import ChatMessage, MessageMetadata, MessagePart, Mode, ToolPart
from decode.shared.stream import apply_stream_event

router = APIRouter(prefix="/chat", tags=["chat"])


class ChatSubmitRequest(BaseModel):
    id: str
    messages: list[ChatMessage] = Field(min_length=1)
    mode: Mode
    model: str


def merge_messages(previous: list[ChatMessage], incoming: list[ChatMessage]) -> list[ChatMessage]:
    """Append new messages, replacing any that were already saved under the same id."""
    by_id = {m.id: m for m in previous}
    by_id.update((m.id, m) for m in incoming)
    return list(by_id.values())


def fill_metadata(message: ChatMessage, mode: Mode, model: str) -> ChatMessage:
    # An earlier unsaved turn can arrive with this one, so keep a mode and model that are already set.
    meta = message.metadata
    return message.model_copy(
        update={"metadata": meta.model_copy(update={"mode": meta.mode or mode, "model": meta.model or model})}
    )


def has_pending_tool_calls(message: ChatMessage) -> bool:
    return any(
        isinstance(p, ToolPart) and p.state not in ("output-available", "output-error")
        for p in message.parts
    )


def format_sse(payload: dict[str, Any]) -> str:
    return f"data: {json.dumps(payload)}\n\n"


async def bill_turn(
    db: AsyncSession,
    *,
    user_id: str,
    model: SupportedChatModel,
    assistant_id: str,
    input_tokens: int,
    output_tokens: int,
) -> None:
    credits = calculate_credits_for_usage(
        provider=model.provider, model_id=model.id, input_tokens=input_tokens, output_tokens=output_tokens
    )
    await record_ledger_event(
        db, user_id=user_id, event_id=f"llm-turn:{assistant_id}", delta=-credits, reason="chat"
    )


@router.post("")
async def submit_chat(
    body: ChatSubmitRequest,
    user_id: str = Depends(get_current_user_id),
    _balance: int = Depends(require_credits_balance),
    db: AsyncSession = Depends(get_db),
):
    model_def = find_supported_chat_model(body.model)
    if model_def is None:
        raise HTTPException(status_code=400, detail="Unsupported model")

    stmt = select(SessionRecord).where(
        SessionRecord.id == body.id,
        SessionRecord.user_id == user_id,
    )
    record = (await db.execute(stmt)).scalar_one_or_none()
    if record is None:
        raise HTTPException(status_code=404, detail="Session not found")

    previous = [ChatMessage.model_validate(m) for m in (record.messages or [])]
    merged = merge_messages(previous, [fill_metadata(m, body.mode, body.model) for m in body.messages])
    system_prompt = build_system_prompt(body.mode)

    async def event_stream():
        start_ms = time.perf_counter() * 1000
        assistant_id = f"msg_{uuid.uuid4().hex[:12]}"
        parts: list[MessagePart] = []
        usage = {"input_tokens": 0, "output_tokens": 0}

        yield format_sse({"type": "start", "message_id": assistant_id, "mode": body.mode.value, "model": body.model})

        try:
            async for event in llm_lib.stream_llm_turn(
                model=model_def,
                system_prompt=system_prompt,
                messages=merged,
                mode=body.mode,
            ):
                if event["type"] == "usage":
                    usage["input_tokens"] = event["input_tokens"]
                    usage["output_tokens"] = event["output_tokens"]
                    # Bill every round, including tool rounds whose messages are not saved yet.
                    await bill_turn(db, user_id=user_id, model=model_def, assistant_id=assistant_id, **usage)
                else:
                    apply_stream_event(parts, event)
                    yield format_sse(event)

            duration_ms = int(time.perf_counter() * 1000 - start_ms)
            assistant_msg = ChatMessage(
                id=assistant_id,
                role="assistant",
                parts=parts,
                metadata=MessageMetadata(
                    mode=body.mode,
                    model=body.model,
                    duration_ms=duration_ms,
                    input_tokens=usage["input_tokens"],
                    output_tokens=usage["output_tokens"],
                ),
            )
            yield format_sse({"type": "finish", "message_id": assistant_id, "duration_ms": duration_ms, "usage": usage})

            if not has_pending_tool_calls(assistant_msg):
                final_messages = [*merged, assistant_msg]
                record.messages = [m.model_dump(mode="json") for m in final_messages]
                await db.commit()
        except Exception as exc:
            yield format_sse({"type": "error", "error": str(exc)})

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
