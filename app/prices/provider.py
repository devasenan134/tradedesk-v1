"""Price providers: where market prices come from.

`SimulatedPriceProvider` is deterministic so that tests and demos are stable.
`HttpPriceProvider` shows the shape of a real market-data integration over httpx.
"""

import math
import random
import zlib
from decimal import Decimal
from typing import Protocol

import httpx

from app.instruments import INSTRUMENTS_BY_SYMBOL


class PriceUnavailableError(Exception):
    """The provider could not produce a price for a symbol."""


class PriceProvider(Protocol):
    async def get_price(self, symbol: str) -> Decimal:
        """Latest price for a symbol."""
        ...

    async def get_history(self, symbol: str, days: int) -> list[Decimal]:
        """Daily closes, oldest first, ending with the most recent close."""
        ...


def _to_price(value: float) -> Decimal:
    return Decimal(str(round(value, 2)))


class SimulatedPriceProvider:
    """Geometric random walk per symbol, seeded from the symbol name.

    The same symbol always produces the same series (crc32 is stable across processes,
    unlike Python's built-in `hash`). The latest price is the last close of the series.
    """

    SERIES_LENGTH = 750  # about three years of trading days

    def __init__(self) -> None:
        self._series: dict[str, list[Decimal]] = {}

    def _build_series(self, symbol: str) -> list[Decimal]:
        spec = INSTRUMENTS_BY_SYMBOL.get(symbol)
        if spec is None:
            raise PriceUnavailableError(f"no simulated data for {symbol}")
        rng = random.Random(zlib.crc32(symbol.encode()))
        price = spec.base_price
        series = []
        for _ in range(self.SERIES_LENGTH):
            # Log-normal step with zero drift; -sigma^2/2 keeps the expected price flat.
            shock = rng.gauss(0.0, spec.daily_vol)
            price *= math.exp(shock - spec.daily_vol**2 / 2)
            series.append(_to_price(price))
        return series

    def _get_series(self, symbol: str) -> list[Decimal]:
        if symbol not in self._series:
            self._series[symbol] = self._build_series(symbol)
        return self._series[symbol]

    async def get_price(self, symbol: str) -> Decimal:
        return self._get_series(symbol)[-1]

    async def get_history(self, symbol: str, days: int) -> list[Decimal]:
        return self._get_series(symbol)[-days:]


class HttpPriceProvider:
    """Fetches prices from an HTTP market-data service.

    Expected endpoints (adapt to the real vendor's API):
        GET {base_url}/prices/{symbol}             -> {"price": "189.12"}
        GET {base_url}/history/{symbol}?days=250   -> {"closes": ["180.1", ...]}
    """

    def __init__(self, client: httpx.AsyncClient) -> None:
        self._client = client

    async def get_price(self, symbol: str) -> Decimal:
        data = await self._get_json(f"/prices/{symbol}")
        try:
            return Decimal(str(data["price"]))
        except (KeyError, ArithmeticError) as exc:
            raise PriceUnavailableError(f"bad price payload for {symbol}") from exc

    async def get_history(self, symbol: str, days: int) -> list[Decimal]:
        data = await self._get_json(f"/history/{symbol}", params={"days": days})
        try:
            return [Decimal(str(close)) for close in data["closes"]]
        except (KeyError, TypeError, ArithmeticError) as exc:
            raise PriceUnavailableError(f"bad history payload for {symbol}") from exc

    async def _get_json(self, path: str, params: dict | None = None) -> dict:
        try:
            response = await self._client.get(path, params=params)
            response.raise_for_status()
            return response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise PriceUnavailableError(f"price request failed: {path}") from exc
