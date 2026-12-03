from decimal import Decimal

import pytest

from app.prices.provider import SimulatedPriceProvider
from app.services.risk import (
    compute_exposure,
    daily_returns,
    historical_var,
    quantile,
    scenario_pnls,
)


def test_exposure_and_weights():
    exposure = compute_exposure({"AAPL": Decimal("750"), "MSFT": Decimal("250")})
    assert exposure.gross == Decimal("1000")
    assert exposure.net == Decimal("1000")
    assert exposure.weights == {"AAPL": 0.75, "MSFT": 0.25}


def test_exposure_handles_short_values_and_empty():
    # Not reachable in v1 (no shorting) but the maths should still be right.
    exposure = compute_exposure({"A": Decimal("300"), "B": Decimal("-100")})
    assert (exposure.gross, exposure.net) == (Decimal("400"), Decimal("200"))
    assert compute_exposure({}).gross == 0


def test_daily_returns():
    assert daily_returns([100.0, 110.0, 99.0]) == pytest.approx([0.10, -0.10])


def test_quantile_matches_linear_interpolation():
    values = [float(v) for v in range(1, 102)]  # 1..101
    assert quantile(values, 0.05) == pytest.approx(6.0)
    assert quantile([1.0, 2.0, 3.0, 4.0], 0.5) == pytest.approx(2.5)
    assert quantile([5.0], 0.05) == 5.0


def test_scenario_pnls_revalue_today_positions():
    pnls = scenario_pnls({"A": 1000.0, "B": 500.0}, {"A": [0.01, -0.02], "B": [0.02, 0.0]})
    assert pnls == pytest.approx([20.0, -20.0])


def test_scenario_pnls_rejects_misaligned_series():
    with pytest.raises(ValueError):
        scenario_pnls({"A": 1.0, "B": 1.0}, {"A": [0.1], "B": [0.1, 0.2]})


def test_historical_var_is_loss_at_tail_quantile():
    # 100 scenarios: -100, -99, ..., -1. 5% quantile = -95.05 by linear interpolation.
    pnls = [float(-v) for v in range(1, 101)]
    assert historical_var(pnls, 0.95) == pytest.approx(95.05)


def test_historical_var_is_zero_when_tail_is_a_gain():
    assert historical_var([1.0, 2.0, 3.0], 0.95) == 0.0


async def test_simulated_history_is_deterministic_and_aligned():
    a, b = SimulatedPriceProvider(), SimulatedPriceProvider()
    history = await a.get_history("AAPL", 251)
    assert history == await b.get_history("AAPL", 251)
    assert len(history) == 251
    assert await a.get_price("AAPL") == history[-1]


async def test_var_on_simulated_history_is_plausible():
    provider = SimulatedPriceProvider()
    closes = [float(c) for c in await provider.get_history("MSFT", 251)]
    pnls = scenario_pnls({"MSFT": 100_000.0}, {"MSFT": daily_returns(closes)})
    var = historical_var(pnls, 0.95)
    # Daily vol is 1.5%, so 95% VaR on 100k should be roughly 1.65 * 1.5% * 100k = ~2.5k.
    assert 1_500 < var < 3_500
