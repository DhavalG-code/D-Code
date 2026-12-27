from datetime import datetime
from typing import Any
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from nightcode.db.engine import get_db
from nightcode.db.models import SessionRecord
from nightcode.server.dependencies import get_current_user_id, require_credits_balance

router = APIRouter(prefix = "/sessions", tags = ["sessions"] )
class CreateSessionRequest(BaseModel):
    title: str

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

