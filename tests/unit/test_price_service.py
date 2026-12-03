import asyncio
from decimal import Decimal

import fakeredis
import pytest

from app.prices.provider import PriceUnavailableError
from app.prices.service import PriceService


class FakeProvider:
    """Returns 100 for every symbol, except: BROKEN raises, SLOW hangs past the timeout."""

    def __init__(self) -> None:
        self.calls: list[str] = []
        self.in_flight = 0
        self.max_in_flight = 0

    async def get_price(self, symbol: str) -> Decimal:
        self.calls.append(symbol)
        self.in_flight += 1
        self.max_in_flight = max(self.max_in_flight, self.in_flight)
        try:
            if symbol == "BROKEN":
                raise PriceUnavailableError("feed down")
            await asyncio.sleep(10 if symbol == "SLOW" else 0.01)
            return Decimal("100")
        finally:
            self.in_flight -= 1

    async def get_history(self, symbol: str, days: int) -> list[Decimal]:
        self.calls.append(f"history:{symbol}")
        return [Decimal("100")] * days


@pytest.fixture
def provider() -> FakeProvider:
    return FakeProvider()


@pytest.fixture
async def service(provider):
    redis = fakeredis.FakeAsyncRedis(decode_responses=True)
    yield PriceService(
        provider,
        redis,
        cache_ttl_seconds=60,
        history_ttl_seconds=60,
        fetch_timeout_seconds=0.2,
        concurrency=2,
    )
    await redis.aclose()


async def test_one_failing_symbol_does_not_break_the_others(service, provider):
    quotes = await service.refresh(["AAPL", "BROKEN", "SLOW", "MSFT"])
    assert set(quotes) == {"AAPL", "MSFT"}
    assert quotes["AAPL"].price == Decimal("100")


async def test_cached_quotes_skip_the_provider(service, provider):
    await service.refresh(["AAPL"])
    provider.calls.clear()
    quotes = await service.get_quotes(["AAPL", "MSFT"])
    assert set(quotes) == {"AAPL", "MSFT"}
    assert provider.calls == ["MSFT"]  # only the cache miss went to the provider


async def test_cache_entries_have_a_ttl(service):
    await service.refresh(["AAPL"])
    ttl = await service._redis.ttl("price:AAPL")
    assert 0 < ttl <= 60


async def test_concurrency_is_bounded_by_the_semaphore(service, provider):
    await service.refresh([f"S{i}" for i in range(10)])
    assert provider.max_in_flight == 2


async def test_history_is_cached(service, provider):
    first = await service.get_histories(["AAPL"], 5)
    second = await service.get_histories(["AAPL"], 5)
    assert first == second == {"AAPL": [Decimal("100")] * 5}
    assert provider.calls.count("history:AAPL") == 1
