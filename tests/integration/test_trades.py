import asyncio


def trade(symbol="AAPL", side="BUY", quantity=100, price="150", **extra):
    return {"symbol": symbol, "side": side, "quantity": quantity, "price": price, **extra}


async def test_trader_can_book_a_trade(client, trader):
    response = await client.post(
        "/trades", json=trade(symbol="aapl", timestamp="2024-05-01T14:30:00Z"), headers=trader
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["symbol"] == "AAPL"
    assert body["quantity"] == 100
    assert body["timestamp"].startswith("2024-05-01T14:30:00")
    assert float(body["realized_pnl"]) == 0


async def test_viewer_cannot_book_trades(client, viewer):
    response = await client.post("/trades", json=trade(), headers=viewer)
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "forbidden"


async def test_viewer_can_read_trades(client, trader, viewer):
    await client.post("/trades", json=trade(), headers=trader)
    response = await client.get("/trades", headers=viewer)
    assert response.status_code == 200
    assert response.json()["total"] == 1


async def test_unauthenticated_requests_are_rejected(client):
    assert (await client.get("/trades")).status_code == 401
    assert (await client.post("/trades", json=trade())).status_code == 401


async def test_unknown_symbol_is_rejected(client, trader):
    response = await client.post("/trades", json=trade(symbol="NOPE"), headers=trader)
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "unknown_symbol"


async def test_invalid_quantity_is_rejected(client, trader):
    response = await client.post("/trades", json=trade(quantity=0), headers=trader)
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"


async def test_oversell_is_rejected_and_nothing_is_written(client, trader):
    await client.post("/trades", json=trade(quantity=100), headers=trader)
    response = await client.post("/trades", json=trade(side="SELL", quantity=101), headers=trader)
    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "insufficient_position"
    assert error["details"] == {"symbol": "AAPL", "held": 100, "requested": 101}

    listing = (await client.get("/trades", headers=trader)).json()
    assert listing["total"] == 1


async def test_sell_without_any_position_is_rejected(client, trader):
    response = await client.post("/trades", json=trade(side="SELL", quantity=1), headers=trader)
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "insufficient_position"


async def test_concurrent_sells_cannot_oversell(client, trader):
    """Ten concurrent sells of 20 against a position of 100: the row lock lets exactly five
    through. Without the lock, sells read the same starting position and oversell."""
    await client.post("/trades", json=trade(quantity=100), headers=trader)
    responses = await asyncio.gather(
        *(
            client.post(
                "/trades", json=trade(side="SELL", quantity=20, price="160"), headers=trader
            )
            for _ in range(10)
        )
    )
    statuses = [r.status_code for r in responses]
    assert statuses.count(201) == 5
    assert statuses.count(422) == 5
    portfolio = (await client.get("/portfolio", headers=trader)).json()
    assert portfolio["positions"][0]["quantity"] == 0
    assert float(portfolio["total_realized_pnl"]) == 5 * 20 * 10  # five sells, 10 profit each
    listing = (await client.get("/trades", params={"side": "SELL"}, headers=trader)).json()
    assert listing["total"] == 5


async def test_list_filters_and_pagination(client, trader):
    bookings = [
        trade("AAPL", "BUY", 10, "100", timestamp="2024-01-01T10:00:00Z"),
        trade("MSFT", "BUY", 10, "300", timestamp="2024-01-02T10:00:00Z"),
        trade("AAPL", "BUY", 10, "110", timestamp="2024-01-03T10:00:00Z"),
        trade("AAPL", "SELL", 5, "120", timestamp="2024-01-04T10:00:00Z"),
    ]
    for b in bookings:
        assert (await client.post("/trades", json=b, headers=trader)).status_code == 201

    async def get(**params):
        response = await client.get("/trades", params=params, headers=trader)
        assert response.status_code == 200, response.text
        return response.json()

    assert (await get(symbol="aapl"))["total"] == 3
    assert (await get(side="SELL"))["total"] == 1
    window = await get(start="2024-01-02T00:00:00Z", end="2024-01-04T00:00:00Z")
    assert [t["symbol"] for t in window["items"]] == ["AAPL", "MSFT"]  # newest first

    page = await get(limit=2, offset=2)
    assert page["total"] == 4
    assert [t["timestamp"][:10] for t in page["items"]] == ["2024-01-02", "2024-01-01"]


async def test_bad_date_range_is_rejected(client, trader):
    response = await client.get(
        "/trades",
        params={"start": "2024-02-01T00:00:00Z", "end": "2024-01-01T00:00:00Z"},
        headers=trader,
    )
    assert response.status_code == 422


async def test_request_id_is_echoed(client, trader):
    response = await client.get("/trades", headers={**trader, "X-Request-ID": "abc-123"})
    assert response.headers["X-Request-ID"] == "abc-123"
