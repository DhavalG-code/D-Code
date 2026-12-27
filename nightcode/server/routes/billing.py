import uuid
from fastapi import APIRouter, Depends, Request
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from nightcode.db.engine import get_db
from nightcode.server.dependencies import get_current_user_id
from nightcode.server.lib.billing import get_available_credits_balance, record_ledger_event

router = APIRouter(prefix="/billing", tags=["billing"])


class GrantCreditsRequest(BaseModel):
    credits: int = Field(default=1000, gt=0, le=100_000)
    event_id: str | None = None


@router.get("/balance")
async def get_balance(
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
):
    return {"balance": await get_available_credits_balance(db, user_id)}


@router.post("/grant")
async def grant_local_credits(
    body: GrantCreditsRequest,
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
):
    eid = body.event_id or f"grant:{uuid.uuid4().hex[:12]}"
    applied = await record_ledger_event(db, user_id=user_id, event_id=eid, delta=body.credits, reason="local-grant")
    return {"applied": applied, "balance": await get_available_credits_balance(db, user_id)}


@router.post("/checkout")
async def create_checkout(request: Request, _user_id: str = Depends(get_current_user_id)):
    return {"url": str(request.url_for("billing_success"))}


@router.post("/portal")
async def create_portal(request: Request, _user_id: str = Depends(get_current_user_id)):
    return {"url": str(request.url_for("billing_success"))}


@router.get("/success", name="billing_success", response_class=PlainTextResponse)
async def billing_success():
    return "Done. You can close this tab and return to NightCode."
