from decimal import Decimal

import pytest

from app.prices.provider import SimulatedPriceProvider
from app.services.risk import daily_returns, historical_var, scenario_pnls


async def book(client, headers, symbol, side, quantity, price):
    response = await client.post(
        "/trades",
        json={"symbol": symbol, "side": side, "quantity": quantity, "price": price},
        headers=headers,
    )
    assert response.status_code == 201, response.text
    return response.json()


async def test_empty_portfolio(client, viewer):
    body = (await client.get("/portfolio", headers=viewer)).json()
    assert body["positions"] == []
    assert Decimal(body["total_market_value"]) == 0

    risk = (await client.get("/portfolio/risk", headers=viewer)).json()
    assert Decimal(risk["gross_exposure"]) == 0
    assert Decimal(risk["var_1d"]) == 0


async def test_portfolio_numbers(client, trader, viewer):
    await book(client, trader, "AAPL", "BUY", 100, "150")
    await book(client, trader, "AAPL", "BUY", 100, "170")  # avg cost 160
    sell = await book(client, trader, "AAPL", "SELL", 50, "180")  # realised (180-160)*50
    assert Decimal(sell["realized_pnl"]) == Decimal("1000")
    await book(client, trader, "MSFT", "BUY", 10, "400")
    await book(client, trader, "MSFT", "SELL", 10, "390")  # closed, realised -100

    body = (await client.get("/portfolio", headers=viewer)).json()
    positions = {p["symbol"]: p for p in body["positions"]}

    price = await SimulatedPriceProvider().get_price("AAPL")
    aapl = positions["AAPL"]
    assert aapl["quantity"] == 150
    assert Decimal(aapl["avg_cost"]) == Decimal("160")
    assert Decimal(aapl["market_price"]) == price
    assert Decimal(aapl["market_value"]) == price * 150
    assert Decimal(aapl["unrealized_pnl"]) == (price - 160) * 150
    assert Decimal(aapl["realized_pnl"]) == Decimal("1000")

    msft = positions["MSFT"]
    assert msft["quantity"] == 0
    assert msft["market_value"] is None
    assert Decimal(msft["realized_pnl"]) == Decimal("-100")

    assert Decimal(body["total_realized_pnl"]) == Decimal("900")
    assert Decimal(body["total_market_value"]) == price * 150
    assert body["missing_prices"] == []


async def test_risk_numbers(client, trader, settings):
    await book(client, trader, "AAPL", "BUY", 100, "150")
    await book(client, trader, "NVDA", "BUY", 200, "100")

    risk = (await client.get("/portfolio/risk", headers=trader)).json()

    provider = SimulatedPriceProvider()
    mv = {s: float(await provider.get_price(s)) * q for s, q in [("AAPL", 100), ("NVDA", 200)]}
    gross = sum(mv.values())
    assert float(risk["gross_exposure"]) == pytest.approx(gross)
    assert float(risk["net_exposure"]) == pytest.approx(gross)
    weights = {w["symbol"]: w["weight"] for w in risk["weights"]}
    assert weights["AAPL"] == pytest.approx(mv["AAPL"] / gross, abs=1e-6)
    assert sum(weights.values()) == pytest.approx(1.0, abs=1e-5)

    days = settings.var_lookback_days
    returns = {
        s: daily_returns([float(c) for c in await provider.get_history(s, days + 1)]) for s in mv
    }
    expected_var = historical_var(scenario_pnls(mv, returns), settings.var_confidence)
    assert float(risk["var_1d"]) == pytest.approx(expected_var, abs=0.01)
    assert risk["var_observations"] == days
    assert 0 < float(risk["var_1d"]) < gross * 0.1


async def test_missing_price_is_reported_not_fatal(client, trader, app):
    await book(client, trader, "AAPL", "BUY", 10, "150")
    await book(client, trader, "MSFT", "BUY", 10, "400")

    class HalfBrokenProvider(SimulatedPriceProvider):
        async def get_price(self, symbol):
            if symbol == "MSFT":
                raise RuntimeError("feed down")
            return await super().get_price(symbol)

    app.state.price_service._provider = HalfBrokenProvider()
    body = (await client.get("/portfolio", headers=trader)).json()
    assert body["missing_prices"] == ["MSFT"]
    positions = {p["symbol"]: p for p in body["positions"]}
    assert positions["AAPL"]["market_value"] is not None
    assert positions["MSFT"]["market_value"] is None
