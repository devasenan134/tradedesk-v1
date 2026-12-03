"""Trade booking: validates, writes the trade and updates the position in one transaction."""

import logging
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.errors import InsufficientPositionError, UnknownSymbolError
from app.models import Instrument, Position, Side, Trade, User
from app.schemas import TradeCreate
from app.services.pnl import EMPTY_POSITION, OversellError, PositionState, apply_trade

logger = logging.getLogger(__name__)


async def book_trade(session: AsyncSession, request: TradeCreate, user: User) -> Trade:
    """Book a trade against the desk book.

    Concurrency: the instrument row is locked with SELECT ... FOR UPDATE before the position
    is read, so two concurrent trades in the same symbol are applied one after the other.
    Without the lock two SELLs could both pass the "enough position" check.
    """
    instrument = await session.scalar(
        select(Instrument).where(Instrument.symbol == request.symbol).with_for_update()
    )
    if instrument is None:
        raise UnknownSymbolError(f"Unknown symbol: {request.symbol}")

    position = await session.get(Position, request.symbol)
    current = (
        PositionState(position.quantity, position.avg_cost, position.realized_pnl)
        if position is not None
        else EMPTY_POSITION
    )

    try:
        effect = apply_trade(current, request.side, request.quantity, request.price)
    except OversellError as exc:
        raise InsufficientPositionError(
            f"Cannot sell {exc.requested} {request.symbol}: position is {exc.held}",
            details={"symbol": request.symbol, "held": exc.held, "requested": exc.requested},
        ) from exc

    if position is None:
        position = Position(symbol=request.symbol)
        session.add(position)
    position.quantity = effect.position.quantity
    position.avg_cost = effect.position.avg_cost
    position.realized_pnl = effect.position.realized_pnl

    trade = Trade(
        symbol=request.symbol,
        side=request.side,
        quantity=request.quantity,
        price=request.price,
        executed_at=request.timestamp or datetime.now(UTC),
        realized_pnl=effect.realized_pnl,
        booked_by=user.id,
    )
    session.add(trade)
    await session.commit()
    await session.refresh(trade)

    logger.info(
        "trade booked",
        extra={
            "trade_id": trade.id,
            "symbol": trade.symbol,
            "side": trade.side.value,
            "quantity": trade.quantity,
            "user": user.username,
        },
    )
    return trade


async def list_trades(
    session: AsyncSession,
    *,
    symbol: str | None,
    side: Side | None,
    start: datetime | None,
    end: datetime | None,
    limit: int,
    offset: int,
) -> tuple[list[Trade], int]:
    filters = []
    if symbol:
        filters.append(Trade.symbol == symbol.upper())
    if side:
        filters.append(Trade.side == side)
    if start:
        filters.append(Trade.executed_at >= start)
    if end:
        filters.append(Trade.executed_at < end)

    total = await session.scalar(select(func.count()).select_from(Trade).where(*filters))
    rows = await session.scalars(
        select(Trade)
        .where(*filters)
        .order_by(Trade.executed_at.desc(), Trade.id.desc())
        .limit(limit)
        .offset(offset)
    )
    return list(rows), total or 0
