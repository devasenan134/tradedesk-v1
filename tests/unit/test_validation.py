from datetime import datetime

import pytest
from pydantic import ValidationError

from app.models import Role
from app.schemas import RegisterRequest, TradeCreate


def valid_trade(**overrides):
    data = {"symbol": "aapl", "side": "BUY", "quantity": 10, "price": "189.5"}
    data.update(overrides)
    return data


def test_symbol_is_normalised():
    trade = TradeCreate(**valid_trade(symbol="  msft "))
    assert trade.symbol == "MSFT"


@pytest.mark.parametrize(
    "overrides",
    [
        {"quantity": 0},
        {"quantity": -5},
        {"price": "0"},
        {"price": "-1"},
        {"price": "1.1234567"},  # more than 6 decimal places
        {"side": "HOLD"},
        {"symbol": ""},
        {"timestamp": "2024-05-01T10:00:00"},  # naive timestamp
    ],
)
def test_invalid_trades_are_rejected(overrides):
    with pytest.raises(ValidationError):
        TradeCreate(**valid_trade(**overrides))


def test_aware_timestamp_is_accepted():
    trade = TradeCreate(**valid_trade(timestamp="2024-05-01T10:00:00Z"))
    assert isinstance(trade.timestamp, datetime)
    assert trade.timestamp.tzinfo is not None


def test_register_defaults_to_viewer():
    assert RegisterRequest(username="bob", password="longenough").role is Role.VIEWER


@pytest.mark.parametrize(
    "username,password",
    [("ab", "longenough"), ("bad name", "longenough"), ("bob", "short"), ("bob", "é" * 40)],
)
def test_invalid_registrations_are_rejected(username, password):
    with pytest.raises(ValidationError):
        RegisterRequest(username=username, password=password)
