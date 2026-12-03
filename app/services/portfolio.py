"""Builds the portfolio and risk views from stored positions plus market prices."""

from decimal import Decimal

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Position
from app.prices.service import PriceService
from app.schemas import PortfolioOut, PositionOut, RiskOut, SymbolWeight
from app.services import risk
from app.services.pnl import round_money, value_position

ZERO = Decimal("0")


async def load_positions(session: AsyncSession) -> list[Position]:
    """Open positions plus closed ones that still carry realised P&L."""
    rows = await session.scalars(
        select(Position)
        .where(or_(Position.quantity > 0, Position.realized_pnl != 0))
        .order_by(Position.symbol)
    )
    return list(rows)


async def build_portfolio(session: AsyncSession, prices: PriceService) -> PortfolioOut:
    positions = await load_positions(session)
    held = [p.symbol for p in positions if p.quantity > 0]
    quotes = await prices.get_quotes(held)

    rows: list[PositionOut] = []
    missing: list[str] = []
    total_mv = total_cost = total_unrealized = total_realized = ZERO
    for p in positions:
        quote = quotes.get(p.symbol)
        market_price = quote.price if quote else None
        if p.quantity == 0:
            market_price = None
        elif quote is None:
            missing.append(p.symbol)

        valuation = value_position(p.quantity, p.avg_cost, market_price)
        rows.append(
            PositionOut(
                symbol=p.symbol,
                quantity=p.quantity,
                avg_cost=p.avg_cost,
                cost_basis=valuation.cost_basis,
                market_price=market_price,
                market_value=valuation.market_value,
                unrealized_pnl=valuation.unrealized_pnl,
                realized_pnl=p.realized_pnl,
            )
        )
        total_realized += p.realized_pnl
        if valuation.market_value is not None:
            total_mv += valuation.market_value
            total_cost += valuation.cost_basis
            total_unrealized += valuation.unrealized_pnl

    return PortfolioOut(
        positions=rows,
        total_market_value=total_mv,
        total_cost_basis=total_cost,
        total_unrealized_pnl=total_unrealized,
        total_realized_pnl=total_realized,
        missing_prices=missing,
    )


async def build_risk(
    session: AsyncSession, prices: PriceService, *, lookback_days: int, confidence: float
) -> RiskOut:
    positions = [p for p in await load_positions(session) if p.quantity > 0]
    quotes = await prices.get_quotes([p.symbol for p in positions])

    market_values = {
        p.symbol: round_money(quotes[p.symbol].price * p.quantity)
        for p in positions
        if p.symbol in quotes
    }
    missing = [p.symbol for p in positions if p.symbol not in quotes]
    exposure = risk.compute_exposure(market_values)

    var_1d: Decimal | None = None
    observations = 0
    # N returns need N+1 closes.
    histories = await prices.get_histories(list(market_values), lookback_days + 1)
    usable = {s: h for s, h in histories.items() if len(h) == lookback_days + 1}
    missing += [s for s in market_values if s not in usable]
    if not market_values:
        var_1d = ZERO
    elif len(usable) == len(market_values):
        # VaR over a partial portfolio would understate risk, so only report it when complete.
        returns = {s: risk.daily_returns([float(c) for c in h]) for s, h in usable.items()}
        pnls = risk.scenario_pnls({s: float(mv) for s, mv in market_values.items()}, returns)
        var_1d = round_money(Decimal(str(risk.historical_var(pnls, confidence))))
        observations = len(pnls)

    weights = [
        SymbolWeight(symbol=s, market_value=mv, weight=round(exposure.weights[s], 6))
        for s, mv in market_values.items()
    ]
    return RiskOut(
        gross_exposure=exposure.gross,
        net_exposure=exposure.net,
        weights=weights,
        var_1d=var_1d,
        var_confidence=confidence,
        var_lookback_days=lookback_days,
        var_observations=observations,
        missing_prices=missing,
    )
