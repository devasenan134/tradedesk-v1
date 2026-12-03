"""Price access with a Redis cache in front of the provider.

Reads go to Redis first; on a miss the provider is called (with a timeout) and the result
is cached with a TTL. The background refresher keeps held symbols warm so API reads are
normally cache hits.
"""

import asyncio
import json
import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal

from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.prices.provider import PriceProvider

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Quote:
    symbol: str
    price: Decimal
    as_of: datetime


def _price_key(symbol: str) -> str:
    return f"price:{symbol}"


def _history_key(symbol: str, days: int) -> str:
    return f"history:{symbol}:{days}"


class PriceService:
    def __init__(
        self,
        provider: PriceProvider,
        redis: Redis,
        *,
        cache_ttl_seconds: int,
        history_ttl_seconds: int,
        fetch_timeout_seconds: float,
        concurrency: int,
    ) -> None:
        self._provider = provider
        self._redis = redis
        self._cache_ttl = cache_ttl_seconds
        self._history_ttl = history_ttl_seconds
        self._timeout = fetch_timeout_seconds
        self._semaphore = asyncio.Semaphore(concurrency)

    # ---- latest prices ----------------------------------------------------------------------

    async def refresh(self, symbols: list[str]) -> dict[str, Quote]:
        """Fetch fresh prices for all symbols concurrently and cache them.

        One slow or failing symbol does not affect the others: each call has its own timeout
        and errors are logged and skipped. Returns the quotes that succeeded.
        """
        results = await asyncio.gather(
            *(self._fetch_from_provider(s) for s in symbols), return_exceptions=True
        )
        quotes: dict[str, Quote] = {}
        for symbol, result in zip(symbols, results, strict=True):
            if isinstance(result, BaseException):
                logger.warning(
                    "price fetch failed",
                    extra={"symbol": symbol, "error": repr(result)},
                )
                continue
            quotes[symbol] = result
            await self._cache_quote(result)
        return quotes

    async def get_quotes(self, symbols: list[str]) -> dict[str, Quote]:
        """Cached quotes where available; misses are fetched (and cached) via `refresh`."""
        quotes: dict[str, Quote] = {}
        misses: list[str] = []
        for symbol in symbols:
            cached = await self._read_cached_quote(symbol)
            if cached is None:
                misses.append(symbol)
            else:
                quotes[symbol] = cached
        if misses:
            quotes.update(await self.refresh(misses))
        return quotes

    async def _fetch_from_provider(self, symbol: str) -> Quote:
        async with self._semaphore:
            price = await asyncio.wait_for(self._provider.get_price(symbol), self._timeout)
        return Quote(symbol=symbol, price=price, as_of=datetime.now(UTC))

    async def _cache_quote(self, quote: Quote) -> None:
        payload = json.dumps({"price": str(quote.price), "as_of": quote.as_of.isoformat()})
        try:
            await self._redis.set(_price_key(quote.symbol), payload, ex=self._cache_ttl)
        except RedisError:
            logger.warning("price cache write failed", extra={"symbol": quote.symbol})

    async def _read_cached_quote(self, symbol: str) -> Quote | None:
        try:
            raw = await self._redis.get(_price_key(symbol))
        except RedisError:
            logger.warning("price cache read failed", extra={"symbol": symbol})
            return None
        if raw is None:
            return None
        data = json.loads(raw)
        return Quote(
            symbol=symbol,
            price=Decimal(data["price"]),
            as_of=datetime.fromisoformat(data["as_of"]),
        )

    # ---- history ----------------------------------------------------------------------------

    async def get_histories(self, symbols: list[str], days: int) -> dict[str, list[Decimal]]:
        """Daily closes per symbol (cached). Symbols whose history fails are left out."""
        results = await asyncio.gather(
            *(self._get_history(s, days) for s in symbols), return_exceptions=True
        )
        histories: dict[str, list[Decimal]] = {}
        for symbol, result in zip(symbols, results, strict=True):
            if isinstance(result, BaseException):
                logger.warning(
                    "history fetch failed", extra={"symbol": symbol, "error": repr(result)}
                )
                continue
            histories[symbol] = result
        return histories

    async def _get_history(self, symbol: str, days: int) -> list[Decimal]:
        key = _history_key(symbol, days)
        try:
            raw = await self._redis.get(key)
        except RedisError:
            raw = None
        if raw is not None:
            return [Decimal(v) for v in json.loads(raw)]

        async with self._semaphore:
            closes = await asyncio.wait_for(self._provider.get_history(symbol, days), self._timeout)
        try:
            await self._redis.set(key, json.dumps([str(c) for c in closes]), ex=self._history_ttl)
        except RedisError:
            logger.warning("history cache write failed", extra={"symbol": symbol})
        return closes
