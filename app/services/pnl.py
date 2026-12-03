"""Average-cost position and P&L arithmetic. Pure functions, no I/O, so they are easy to test.

Average-cost method:
- BUY:  new_avg = (qty * avg + buy_qty * buy_price) / (qty + buy_qty); nothing realised.
- SELL: realised = (sell_price - avg) * sell_qty; average cost is unchanged.
        When the position goes flat the average cost resets to zero.
"""

from dataclasses import dataclass
from decimal import ROUND_HALF_EVEN, Decimal

from app.models import Side

SIX_DP = Decimal("0.000001")


def round_money(value: Decimal) -> Decimal:
    return value.quantize(SIX_DP, rounding=ROUND_HALF_EVEN)


@dataclass(frozen=True)
class PositionState:
    quantity: int
    avg_cost: Decimal
    realized_pnl: Decimal


EMPTY_POSITION = PositionState(quantity=0, avg_cost=Decimal("0"), realized_pnl=Decimal("0"))


class OversellError(ValueError):
    def __init__(self, held: int, requested: int) -> None:
        super().__init__(f"cannot sell {requested}, only {held} held")
        self.held = held
        self.requested = requested


@dataclass(frozen=True)
class TradeEffect:
    position: PositionState
    realized_pnl: Decimal  # P&L realised by this trade alone


def apply_trade(position: PositionState, side: Side, quantity: int, price: Decimal) -> TradeEffect:
    if quantity <= 0 or price <= 0:
        raise ValueError("quantity and price must be positive")

    if side is Side.BUY:
        new_qty = position.quantity + quantity
        total_cost = position.avg_cost * position.quantity + price * quantity
        new_avg = round_money(total_cost / new_qty)
        return TradeEffect(
            position=PositionState(new_qty, new_avg, position.realized_pnl),
            realized_pnl=Decimal("0"),
        )

    if quantity > position.quantity:
        raise OversellError(held=position.quantity, requested=quantity)
    realized = round_money((price - position.avg_cost) * quantity)
    new_qty = position.quantity - quantity
    new_avg = position.avg_cost if new_qty > 0 else Decimal("0")
    return TradeEffect(
        position=PositionState(new_qty, new_avg, round_money(position.realized_pnl + realized)),
        realized_pnl=realized,
    )


@dataclass(frozen=True)
class Valuation:
    cost_basis: Decimal
    market_value: Decimal | None
    unrealized_pnl: Decimal | None


def value_position(quantity: int, avg_cost: Decimal, market_price: Decimal | None) -> Valuation:
    cost_basis = round_money(avg_cost * quantity)
    if market_price is None:
        return Valuation(cost_basis=cost_basis, market_value=None, unrealized_pnl=None)
    market_value = round_money(market_price * quantity)
    return Valuation(
        cost_basis=cost_basis,
        market_value=market_value,
        unrealized_pnl=market_value - cost_basis,
    )
