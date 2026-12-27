import json
import time
import uuid
from typing import Any
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from nightcode.db.engine import get_db
from nightcode.db.models import SessionRecord
from nightcode.server.dependencies import get_current_user_id, require_credits_balance
from nightcode.server.lib import llm as llm_lib
from nightcode.server.lib.billing import record_ledger_event
from nightcode.server.lib.credits import calculate_credits_for_usage
from nightcode.server.system_prompt import build_system_prompt
from nightcode.shared.models import SupportedChatModel, find_supported_chat_model
from nightcode.shared.schemas import ChatMessage, MessageMetadata, MessagePart, Mode, ToolPart
from nightcode.shared.stream import apply_stream_event

router = APIRouter(prefix="/chat", tags=["chat"])


class ChatSubmitRequest(BaseModel):
    id: str
    messages: list[ChatMessage] = Field(min_length=1)
    mode: Mode
    model: str


def merge_messages(
    previous: list[ChatMessage],
    incoming: list[ChatMessage],
    mode: Mode,
    model: str,
) -> list[ChatMessage]:
    merged = list(previous)
    idx_by_id = {m.id: i for i, m in enumerate(merged)}
    for msg in incoming:
        stamped = msg.model_copy(
            update={"metadata": msg.metadata.model_copy(update={"mode": mode, "model": model})}
        )
        if stamped.id in idx_by_id:
            merged[idx_by_id[stamped.id]] = stamped
        else:
            idx_by_id[stamped.id] = len(merged)
            merged.append(stamped)
    return merged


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
    merged = merge_messages(previous, body.messages, body.mode, body.model)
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
