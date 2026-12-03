from decimal import Decimal

import pytest

from app.models import Side
from app.services.pnl import (
    EMPTY_POSITION,
    OversellError,
    PositionState,
    apply_trade,
    value_position,
)

D = Decimal


def test_first_buy_sets_average_cost():
    effect = apply_trade(EMPTY_POSITION, Side.BUY, 100, D("150"))
    assert effect.position == PositionState(100, D("150.000000"), D("0"))
    assert effect.realized_pnl == 0


def test_second_buy_blends_average_cost():
    pos = apply_trade(EMPTY_POSITION, Side.BUY, 100, D("150")).position
    pos = apply_trade(pos, Side.BUY, 50, D("180")).position
    # (100*150 + 50*180) / 150 = 160
    assert pos.quantity == 150
    assert pos.avg_cost == D("160.000000")


def test_average_cost_is_rounded_to_six_places():
    pos = apply_trade(EMPTY_POSITION, Side.BUY, 1, D("10")).position
    pos = apply_trade(pos, Side.BUY, 2, D("11")).position
    assert pos.avg_cost == D("10.666667")


def test_sell_realises_against_average_cost_and_keeps_average():
    pos = apply_trade(EMPTY_POSITION, Side.BUY, 100, D("160")).position
    effect = apply_trade(pos, Side.SELL, 40, D("175.50"))
    assert effect.realized_pnl == D("620.000000")  # (175.50 - 160) * 40
    assert effect.position.quantity == 60
    assert effect.position.avg_cost == D("160")
    assert effect.position.realized_pnl == D("620.000000")


def test_sell_at_a_loss_gives_negative_realised_pnl():
    pos = apply_trade(EMPTY_POSITION, Side.BUY, 10, D("100")).position
    effect = apply_trade(pos, Side.SELL, 10, D("90"))
    assert effect.realized_pnl == D("-100.000000")


def test_selling_to_flat_resets_average_cost_but_keeps_realised():
    pos = apply_trade(EMPTY_POSITION, Side.BUY, 10, D("100")).position
    pos = apply_trade(pos, Side.SELL, 10, D("110")).position
    assert pos.quantity == 0
    assert pos.avg_cost == 0
    assert pos.realized_pnl == D("100.000000")
    # A new buy after going flat starts a fresh average.
    pos = apply_trade(pos, Side.BUY, 5, D("50")).position
    assert pos.avg_cost == D("50.000000")
    assert pos.realized_pnl == D("100.000000")


def test_oversell_is_rejected():
    pos = apply_trade(EMPTY_POSITION, Side.BUY, 10, D("100")).position
    with pytest.raises(OversellError) as info:
        apply_trade(pos, Side.SELL, 11, D("100"))
    assert (info.value.held, info.value.requested) == (10, 11)


def test_sell_with_no_position_is_rejected():
    with pytest.raises(OversellError):
        apply_trade(EMPTY_POSITION, Side.SELL, 1, D("100"))


@pytest.mark.parametrize("quantity,price", [(0, D("1")), (-1, D("1")), (1, D("0"))])
def test_non_positive_inputs_are_rejected(quantity, price):
    with pytest.raises(ValueError):
        apply_trade(EMPTY_POSITION, Side.BUY, quantity, price)


def test_value_position_with_price():
    v = value_position(150, D("160"), D("170.25"))
    assert v.cost_basis == D("24000.000000")
    assert v.market_value == D("25537.500000")
    assert v.unrealized_pnl == D("1537.500000")


def test_value_position_without_price():
    v = value_position(150, D("160"), None)
    assert v.market_value is None
    assert v.unrealized_pnl is None
