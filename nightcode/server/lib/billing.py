from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from nightcode.db.models import CreditLedgerEntry


async def get_available_credits_balance(db: AsyncSession, user_id: str) -> int:
    stmt = select(func.coalesce(func.sum(CreditLedgerEntry.delta), 0)).where(
        CreditLedgerEntry.user_id == user_id
    )
    return int((await db.execute(stmt)).scalar_one())


async def record_ledger_event(
    db: AsyncSession,
    *,
    user_id: str,
    event_id: str,
    delta: int,
    reason: str,
) -> bool:
    if delta == 0:
        return False
    db.add(CreditLedgerEntry(user_id=user_id, event_id=event_id, delta=delta, reason=reason))
    try:
        await db.commit()
        return True
    except IntegrityError:
        await db.rollback()
        return False
