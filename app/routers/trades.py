from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, status

from app.deps import AnyUser, SessionDep, TraderUser
from app.models import Side, Trade
from app.schemas import TradeCreate, TradeOut, TradePage
from app.services import trading

router = APIRouter(prefix="/trades", tags=["trades"])


@router.post("", response_model=TradeOut, status_code=status.HTTP_201_CREATED)
async def create_trade(body: TradeCreate, session: SessionDep, user: TraderUser) -> Trade:
    return await trading.book_trade(session, body, user)


@router.get("", response_model=TradePage)
async def get_trades(
    session: SessionDep,
    _user: AnyUser,
    symbol: str | None = None,
    side: Side | None = None,
    start: Annotated[datetime | None, Query(description="Executed at or after (inclusive)")] = None,
    end: Annotated[datetime | None, Query(description="Executed before (exclusive)")] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> TradePage:
    if start and end and start >= end:
        raise HTTPException(status_code=422, detail="start must be before end")
    items, total = await trading.list_trades(
        session, symbol=symbol, side=side, start=start, end=end, limit=limit, offset=offset
    )
    return TradePage(
        items=[TradeOut.model_validate(t) for t in items], total=total, limit=limit, offset=offset
    )
