"""Exposure and historical-simulation Value at Risk. Pure functions, no I/O.

VaR method (see README for the discussion of limits):
1. For each held symbol take the last N+1 daily closes and compute N daily simple returns.
2. Revalue today's positions under each historical day: scenario P&L_t = sum_i MV_i * r_i,t.
3. 1-day VaR at confidence c is the loss at the (1 - c) quantile of those N scenario P&Ls,
   using linear interpolation between order statistics (same as numpy's default).
"""

import math
from dataclasses import dataclass
from decimal import Decimal


@dataclass(frozen=True)
class Exposure:
    gross: Decimal
    net: Decimal
    weights: dict[str, float]  # market value / gross exposure


def compute_exposure(market_values: dict[str, Decimal]) -> Exposure:
    gross = sum((abs(mv) for mv in market_values.values()), Decimal("0"))
    net = sum(market_values.values(), Decimal("0"))
    if gross == 0:
        weights = {symbol: 0.0 for symbol in market_values}
    else:
        weights = {symbol: float(mv / gross) for symbol, mv in market_values.items()}
    return Exposure(gross=gross, net=net, weights=weights)


def daily_returns(closes: list[float]) -> list[float]:
    return [today / yesterday - 1.0 for yesterday, today in zip(closes, closes[1:], strict=False)]


def quantile(values: list[float], q: float) -> float:
    """Linear-interpolation quantile of `values` (0 <= q <= 1)."""
    if not values:
        raise ValueError("quantile of empty list")
    ordered = sorted(values)
    position = (len(ordered) - 1) * q
    lower = math.floor(position)
    upper = math.ceil(position)
    fraction = position - lower
    return ordered[lower] + (ordered[upper] - ordered[lower]) * fraction


def scenario_pnls(market_values: dict[str, float], returns: dict[str, list[float]]) -> list[float]:
    """P&L of today's portfolio under each historical day's returns.

    All return series must have the same length and be aligned on the same dates.
    """
    lengths = {len(series) for series in returns.values()}
    if len(lengths) != 1:
        raise ValueError("return series must be non-empty and equally long")
    (n_days,) = lengths
    return [
        sum(market_values[symbol] * returns[symbol][t] for symbol in market_values)
        for t in range(n_days)
    ]


def historical_var(pnls: list[float], confidence: float) -> float:
    """VaR as a positive loss amount (0 if even the tail scenario is a gain)."""
    tail_pnl = quantile(pnls, 1.0 - confidence)
    return max(0.0, -tail_pnl)
