from datetime import datetime, timezone
from typing import Any
import uuid
from sqlalchemy import DateTime, Integer, JSON, String
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

class Base(DeclarativeBase):
    pass


#helper 1
def utc_now() -> datetime:
    return datetime.now(timezone.utc)

def new_id() -> str:
    return uuid.uuid4().hex

class SessionRecord(Base):
    __tablename__ = "sessions"
    id : Mapped[str] = mapped_column(String(64), primary_key = True, default = new_id)
    user_id : Mapped[str] = mapped_column(String(128), nullable = False, index = True)
    title : Mapped[str] = mapped_column(String(256), nullable = False)
    messages : Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable = False, default = list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now
    )


class CreditLedgerEntry(Base):
    __tablename__ = "credit_ledger"

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    event_id: Mapped[str] = mapped_column(String(160), nullable=False, unique=True)
    delta: Mapped[int] = mapped_column(Integer, nullable=False)
    reason: Mapped[str] = mapped_column(String(128), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
