"""Seed demo data: a trader and a viewer account plus a handful of sample trades.

Usage (inside the api container, or locally with DATABASE_URL set):
    python -m scripts.seed

Passwords come from DEMO_TRADER_PASSWORD / DEMO_VIEWER_PASSWORD. If unset, random ones are
generated and printed once. Safe to re-run: existing users are kept, and sample trades are
only added when the trade table is empty.
"""

import asyncio
import os
import secrets
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select

from app.config import get_settings
from app.db import make_engine, make_sessionmaker
from app.models import Role, Side, Trade, User
from app.prices.provider import SimulatedPriceProvider
from app.schemas import TradeCreate
from app.security import hash_password
from app.services.trading import book_trade

# (symbol, side, quantity, days ago). Prices are taken from the simulated history on that day,
# so the demo portfolio's P&L is consistent with the price feed.
SAMPLE_TRADES = [
    ("AAPL", Side.BUY, 200, 60),
    ("MSFT", Side.BUY, 80, 55),
    ("NVDA", Side.BUY, 300, 50),
    ("JPM", Side.BUY, 150, 45),
    ("AAPL", Side.BUY, 100, 30),
    ("NVDA", Side.SELL, 120, 20),
    ("XOM", Side.BUY, 250, 15),
    ("MSFT", Side.SELL, 30, 10),
    ("TSLA", Side.BUY, 60, 5),
]


async def ensure_user(session, username: str, role: Role, env_var: str) -> User:
    user = await session.scalar(select(User).where(User.username == username))
    if user is not None:
        print(f"user {username!r} already exists, leaving it unchanged")
        return user
    password = os.environ.get(env_var) or secrets.token_urlsafe(12)
    user = User(username=username, password_hash=hash_password(password), role=role)
    session.add(user)
    await session.commit()
    source = "from " + env_var if os.environ.get(env_var) else "generated"
    print(f"created {role.value} {username!r} with password ({source}): {password}")
    return user


async def seed() -> None:
    settings = get_settings()
    engine = make_engine(settings.database_url)
    sessionmaker = make_sessionmaker(engine)
    provider = SimulatedPriceProvider()
    try:
        async with sessionmaker() as session:
            trader = await ensure_user(session, "demo_trader", Role.TRADER, "DEMO_TRADER_PASSWORD")
            await ensure_user(session, "demo_viewer", Role.VIEWER, "DEMO_VIEWER_PASSWORD")

            if await session.scalar(select(func.count()).select_from(Trade)):
                print("trades already present, skipping sample trades")
                return

            now = datetime.now(UTC).replace(microsecond=0)
            for symbol, side, quantity, days_ago in SAMPLE_TRADES:
                history = await provider.get_history(symbol, days_ago + 1)
                request = TradeCreate(
                    symbol=symbol,
                    side=side,
                    quantity=quantity,
                    price=history[0],
                    timestamp=now - timedelta(days=days_ago),
                )
                trade = await book_trade(session, request, trader)
                print(f"booked {side.value} {quantity} {symbol} @ {trade.price}")
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(seed())
