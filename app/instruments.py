"""The static instrument universe used in v1.

Each entry has a starting price and a daily volatility that drive the simulated price feed.
The same list seeds the `instruments` table in the initial migration.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class InstrumentSpec:
    symbol: str
    name: str
    base_price: float
    daily_vol: float


INSTRUMENTS: tuple[InstrumentSpec, ...] = (
    InstrumentSpec("AAPL", "Apple Inc.", 190.0, 0.016),
    InstrumentSpec("MSFT", "Microsoft Corp.", 410.0, 0.015),
    InstrumentSpec("GOOGL", "Alphabet Inc. Class A", 165.0, 0.018),
    InstrumentSpec("AMZN", "Amazon.com Inc.", 180.0, 0.020),
    InstrumentSpec("NVDA", "NVIDIA Corp.", 120.0, 0.032),
    InstrumentSpec("JPM", "JPMorgan Chase & Co.", 200.0, 0.014),
    InstrumentSpec("XOM", "Exxon Mobil Corp.", 115.0, 0.015),
    InstrumentSpec("TSLA", "Tesla Inc.", 240.0, 0.035),
)

INSTRUMENTS_BY_SYMBOL: dict[str, InstrumentSpec] = {i.symbol: i for i in INSTRUMENTS}
