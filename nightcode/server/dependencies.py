from fastapi import Depends, Header, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from nightcode.db.engine import get_db
from nightcode.server.lib.billing import get_available_credits_balance
from nightcode.server.routes.auth import verify_access_token


async def get_current_user_id(authorization: str | None = Header(default=None)) -> str:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Unauthorized. Run /login to continue.")
    token = authorization[len("Bearer ") :].strip()
    user_id = verify_access_token(token)
    if not user_id:
        raise HTTPException(status_code=401, detail="Unauthorized. Run /login to continue.")
    return user_id


async def require_credits_balance(
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
) -> int:
    try:
        balance = await get_available_credits_balance(db, user_id)
    except Exception:
        raise HTTPException(status_code=503, detail="Unable to verify credits balance right now.")
    if balance <= 0:
        raise HTTPException(status_code=402, detail="No credits remaining. Run /upgrade to buy more credits.")
    return balance
