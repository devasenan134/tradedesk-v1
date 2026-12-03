# TradeDesk

Async trade booking and portfolio risk API, built with FastAPI, async SQLAlchemy on
PostgreSQL, and Redis.

A trader books equity trades into a single desk book. The service keeps positions with
average-cost accounting, values them against a cached price feed, and reports P&L, exposure
and a 1-day historical Value at Risk. Viewers get read-only access.

## Features

- **Auth**: register and log in using the OAuth2 password flow, which returns JWT access
  tokens that expire. There are two roles, `trader` (books trades) and `viewer` (read-only),
  and FastAPI dependencies enforce them.
- **Trades**: `POST /trades` books a trade, and `GET /trades` lists them with pagination and
  filters for symbol, side and date range. Quantity and price must be positive, the symbol
  must be known, and a SELL cannot exceed the current position (no shorting).
- **Positions**: each trade updates its position in the same database transaction, under a
  row lock.
- **Price feed**: prices come through a pluggable `PriceProvider`. The default provider is a
  deterministic simulation, and the code is set up for an HTTP vendor too. A background task
  refreshes held symbols concurrently and caches them in Redis with a TTL.
- **Portfolio and risk**: market value, unrealised P&L and realised P&L (average cost),
  gross and net exposure, weights, and 1-day 95% historical VaR.
- **Ops**: `/health` checks the database and Redis. The service logs structured JSON, tags
  each request with an ID (`X-Request-ID`), and returns all errors in one shape. Settings
  come from environment variables.

## Architecture

```mermaid
flowchart LR
    client[Client / reverse proxy] -->|HTTPS| api

    subgraph api[FastAPI app]
        mw[Request-ID + access log middleware] --> routers
        routers[Routers: auth, trades, portfolio, health] --> deps[Auth + role dependencies]
        routers --> svc[Services: trading, portfolio, pnl, risk]
        svc --> prices[PriceService]
        refresher[[Background price refresher<br/>lifespan task]] --> prices
    end

    svc -->|SQLAlchemy async / asyncpg| pg[(PostgreSQL 16<br/>users, instruments,<br/>trades, positions)]
    refresher -->|held symbols| pg
    prices -->|cache, TTL| redis[(Redis 7)]
    prices -->|on miss / refresh,<br/>gather + semaphore + timeout| provider{{PriceProvider<br/>simulated or HTTP}}
```

Code layout:

```
app/
  main.py            app factory, lifespan (engine, Redis, price service, refresher)
  config.py          settings (pydantic-settings, env vars)
  models.py          SQLAlchemy models: User, Instrument, Trade, Position
  schemas.py         Pydantic request/response models
  deps.py            auth and role dependencies
  errors.py          error types and the standard error body
  middleware.py      request id, access log, catch-all 500
  routers/           HTTP layer only
  services/          trading (booking), pnl (pure maths), risk (pure maths), portfolio
  prices/            provider interface + implementations, Redis-cached service, refresher
alembic/             migrations (the initial one also seeds the instrument list)
scripts/seed.py      demo users and sample trades
tests/unit           P&L, VaR, validation, security, price service
tests/integration    end-to-end API tests against PostgreSQL
```

## Running locally

Requirements: Python 3.12, [uv](https://docs.astral.sh/uv/), and Docker (for Postgres and
Redis).

```bash
uv sync                                   # install dependencies, including dev tools
cp .env.example .env                      # then set JWT_SECRET to a long random value

# Option A: everything in Docker
docker compose up -d --build
docker compose exec api python -m scripts.seed

# Option B: run the API from source. compose.test.yml starts Postgres on :55432 and
# Redis on :56379. Point DATABASE_URL and REDIS_URL in .env at them.
docker compose -f compose.test.yml up -d
uv run alembic upgrade head
uv run python -m scripts.seed
uv run uvicorn app.asgi:app --reload
```

Then open http://localhost:8000/docs.

### Tests

The integration tests run against a real PostgreSQL. SQLite isn't used because the tests
rely on Postgres behaviour: `SELECT ... FOR UPDATE` row locks (one test fires ten
concurrent sells at the API to check this), native enums and check constraints. The test
database is built with the real Alembic migrations, so those are tested as well.

```bash
docker compose -f compose.test.yml up -d       # Postgres on :55432, Redis on :56379
TEST_REDIS_URL=redis://localhost:56379/0 uv run pytest
uv run ruff check . && uv run ruff format --check .
```

`TEST_DATABASE_URL` defaults to the `compose.test.yml` database. Without `TEST_REDIS_URL`
the tests use `fakeredis`. CI (GitHub Actions) runs ruff and pytest against real
Postgres 16 and Redis 7 service containers, then builds the Docker image.

## API overview

You can try every endpoint from the interactive docs at `/docs` (Swagger UI) or `/redoc`.
Click **Authorize** and log in with a demo account.

| Method | Path              | Role           | Description                                         |
|--------|-------------------|----------------|-----------------------------------------------------|
| POST   | `/auth/register`  | public         | Create a user (`role`: `viewer` default, `trader`)  |
| POST   | `/auth/token`     | public         | OAuth2 password form → `{access_token, expires_in}` |
| GET    | `/auth/me`        | any            | Current user                                        |
| POST   | `/trades`         | trader         | Book a trade                                        |
| GET    | `/trades`         | trader, viewer | `symbol`, `side`, `start`, `end`, `limit`, `offset` |
| GET    | `/portfolio`      | trader, viewer | Positions, valuations, P&L                          |
| GET    | `/portfolio/risk` | trader, viewer | Exposure, weights, 1-day VaR                        |
| GET    | `/health`         | public         | DB + Redis checks (200 or 503)                      |

Example:

```bash
TOKEN=$(curl -s -X POST localhost:8000/auth/token \
  -d 'username=demo_trader&password=...' | jq -r .access_token)

curl -s -X POST localhost:8000/trades -H "Authorization: Bearer $TOKEN" \
  -H 'Content-Type: application/json' \
  -d '{"symbol": "AAPL", "side": "BUY", "quantity": 100, "price": "189.50",
       "timestamp": "2024-05-01T14:30:00Z"}'
```

Every error comes back in this shape:

```json
{"error": {"code": "insufficient_position",
           "message": "Cannot sell 26 GOOGL: position is 25",
           "details": {"symbol": "GOOGL", "held": 25, "requested": 26},
           "request_id": "6039ef32da074970aafe0c8d26d9dd77"}}
```

The known symbols in v1 are AAPL, MSFT, GOOGL, AMZN, NVDA, JPM, XOM and TSLA, listed in
`app/instruments.py`.

## Design decisions and trade-offs

**Why async.** Most of the work is I/O: database queries, Redis and calls to the price
vendor. With async, one process can serve many concurrent requests while those calls are
in flight. It also lets the price refresher fan out to many symbols with `asyncio.gather`
instead of using a thread pool. The CPU-heavy parts (bcrypt and the VaR loop) are small
at this scale. If they grew, they would move to a worker pool.

**Positions stored, not recomputed.** Each booking writes the trade and updates the
`positions` row in one transaction. Reads are then cheap, and the oversell check compares
against a value the database keeps consistent. To stop two concurrent SELLs from both
passing the check, booking first locks the instrument row with `SELECT ... FOR UPDATE`, so
trades in the same symbol are applied one at a time. Trades in different symbols don't
block each other. A `CHECK (quantity >= 0)` constraint backs this up in the database.
Trades are applied in booking order. A back-dated `timestamp` is stored and can be
filtered on, but it doesn't reorder the average-cost history.

**Average-cost P&L.** A BUY moves the average cost to the quantity-weighted mean. A SELL
realises `(sell price − average cost) × quantity` and leaves the average cost unchanged.
When a position goes flat its average cost resets, but its realised P&L stays.
Unrealised P&L is `(market price − average cost) × quantity`. Average cost is common in
position keeping and easy to audit. FIFO or specific-lot accounting would give different
realised numbers. Money is held as `Decimal` and stored as `NUMERIC(20, 6)`, with explicit
banker's rounding.

**Caching strategy.** Prices are cached in Redis as `price:{symbol}` with a TTL (60 s by
default). A lifespan task refreshes every held symbol every 15 s. Each fetch has its own
timeout, a semaphore bounds how many run at once, and `gather(..., return_exceptions=True)`
means one bad symbol is logged and skipped while the rest still update. API reads go to
the cache first. On a miss, the service fetches from the provider and fills the cache. If
a price is still unavailable, the position appears under `missing_prices` and is left out
of the totals. The API doesn't fail. The TTL is longer than the refresh interval, so
prices stay warm through one failed cycle, and the price data is never older than one TTL.
VaR price histories are cached for an hour. If Redis goes down, reads fall through to the
provider.

**Simulated prices.** The simulated provider generates a geometric random walk for each
symbol, seeded with `crc32(symbol)`. It returns the same series in every process, so tests
and demos are repeatable. The "current price" is the last close of that series. A real
vendor plugs in through `HttpPriceProvider` (httpx) by setting `PRICE_PROVIDER=http` and
`PRICE_HTTP_BASE_URL`.

**VaR method.** 1-day historical-simulation VaR at 95%:

1. For each held symbol, take the last 251 daily closes, which give 250 daily returns
   `r = P_t / P_{t-1} − 1`.
2. Apply each historical day's returns to today's positions:
   `P&L_t = Σ_i MV_i × r_{i,t}`. This gives 250 P&L scenarios that keep the real
   co-movement between symbols, so correlation needs no model.
3. VaR is the loss at the 5th percentile of those scenarios (linear interpolation, the
   same as NumPy's default), reported as a positive amount.

Limits of this method:

- It assumes the next day looks like one of the last 250 days. Regime changes and events
  outside that window aren't captured.
- The 5% tail of 250 points rests on about 12 observations, so the estimate is noisy.
- Every scenario day has equal weight, and there's no volatility scaling.
- VaR says nothing about how large losses get beyond the cutoff. Expected shortfall would.
- It uses linear revaluation of equity positions, which is fine for cash equities and
  wrong for options.
- Here the history is simulated, so the number shows the method working, not real risk.
- If any held symbol has no history, the service returns `var_1d: null` and lists the
  symbol under `missing_prices`. A VaR over part of the book would understate risk.

**Auth.** Passwords are hashed with bcrypt. Access tokens are HS256 JWTs that carry `sub`
and `role` and expire after `JWT_EXPIRE_MINUTES`. The role check reads the user from the
database on every request, so a demotion takes effect immediately. There are no refresh
tokens. Self-registration can choose `trader` so the demo is easy to try. A real
deployment would put role assignment behind an admin.

**Errors and logging.** Domain errors (`UnknownSymbolError`, `InsufficientPositionError`,
…) map to a status code and a machine-readable `code`. HTTP and validation errors use the
same body. Logs are JSON lines that carry the request ID, and the middleware writes one
access log per request with its duration.

## What v2 would add

- Multiple books or accounts, each with its own permissions, and an admin role for user
  management.
- Short selling, with signed positions and margin checks. FIFO and lot-level P&L as options.
- A real market-data vendor, and price push over WebSocket or SSE.
- Expected shortfall, VaR by symbol and marginal VaR, stress scenarios, and backtesting of
  VaR breaches.
- Trade amend and cancel with an audit trail, and idempotency keys on `POST /trades`.
- Refresh tokens and rate limiting on `/auth/token`.
- Prometheus metrics and OpenTelemetry tracing.
- Cursor-based pagination for large trade blotters.
