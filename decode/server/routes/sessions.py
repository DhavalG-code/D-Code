from datetime import datetime
from typing import Any
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from decode.db.engine import get_db
from decode.db.models import SessionRecord
from decode.server.dependencies import get_current_user_id, require_credits_balance
from decode.server.routes.chat import has_pending_tool_calls, merge_messages
from decode.shared.schemas import ChatMessage

router = APIRouter(prefix = "/sessions", tags = ["sessions"] )
class CreateSessionRequest(BaseModel):
    title: str

class SaveMessagesRequest(BaseModel):
    messages: list[ChatMessage] = Field(min_length=1)

class SessionSummary(BaseModel):
    model_config = ConfigDict(from_attributes= True)
    id: str
    title: str
    created_at: datetime

class SessionDetail(SessionSummary):
    user_id: str
    updated_at: datetime
    messages: list[dict[str, Any]]

@router.get("", response_model= list[SessionSummary])
async def get_response(user_id: str = Depends(get_current_user_id), db: AsyncSession = Depends(get_db)):
    stmt = select(SessionRecord.id, SessionRecord.title, SessionRecord.created_at).where(SessionRecord.user_id == user_id).order_by(SessionRecord.created_at.desc())
    rows = (await db.execute(stmt)).all()
    return [SessionSummary(id=r.id, title=r.title, created_at=r.created_at) for r in rows]

@router.get("/{session_id}", response_model=SessionDetail)
async def get_session(
    session_id: str,
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),):
    stmt = select(SessionRecord).where(
        SessionRecord.id == session_id,
        SessionRecord.user_id == user_id,)
    record = (await db.execute(stmt)).scalar_one_or_none()
    if record is None:
        raise HTTPException(status_code=404, detail="Session not found")
    return record

@router.post("/{session_id}/messages", status_code=status.HTTP_204_NO_CONTENT)
async def save_messages(
    session_id: str,
    body: SaveMessagesRequest,
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
):
    """Save a turn that was stopped or failed, so the model still knows what it did."""
    if any(has_pending_tool_calls(m) for m in body.messages):
        # Providers reject a history where a tool call has no result.
        raise HTTPException(status_code=422, detail="Every tool call needs a result before saving")
    record = await get_session(session_id, user_id, db)
    previous = [ChatMessage.model_validate(m) for m in (record.messages or [])]
    record.messages = [m.model_dump(mode="json") for m in merge_messages(previous, body.messages)]
    await db.commit()

@router.post("", response_model=SessionDetail, status_code=status.HTTP_201_CREATED)
async def create_session(
    body: CreateSessionRequest,
    user_id: str = Depends(get_current_user_id),
    _balance: int = Depends(require_credits_balance),
    db: AsyncSession = Depends(get_db),
):
    record = SessionRecord(user_id=user_id, title=body.title[:256], messages=[])
    db.add(record)
    await db.commit()
    await db.refresh(record)
    return record

