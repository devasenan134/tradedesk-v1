"""Background task that keeps cached prices fresh for every symbol the desk holds."""

import asyncio
import logging

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models import Position
from app.prices.service import PriceService

logger = logging.getLogger(__name__)


async def held_symbols(sessionmaker: async_sessionmaker[AsyncSession]) -> list[str]:
    async with sessionmaker() as session:
        rows = await session.scalars(
            select(Position.symbol).where(Position.quantity > 0).order_by(Position.symbol)
        )
        return list(rows)


async def run_price_refresher(
    sessionmaker: async_sessionmaker[AsyncSession],
    price_service: PriceService,
    interval_seconds: float,
) -> None:
    """Loop forever; cancelled by the app lifespan on shutdown.

    Any error in one cycle is logged and the loop carries on, so a database or Redis blip
    does not kill price refreshes for the life of the process.
    """
    logger.info("price refresher started", extra={"interval_seconds": interval_seconds})
    while True:
        try:
            symbols = await held_symbols(sessionmaker)
            if symbols:
                quotes = await price_service.refresh(symbols)
                logger.info(
                    "prices refreshed",
                    extra={"requested": len(symbols), "succeeded": len(quotes)},
                )
        except Exception:  # CancelledError is not an Exception, so shutdown still works
            logger.exception("price refresh cycle failed")
        await asyncio.sleep(interval_seconds)
