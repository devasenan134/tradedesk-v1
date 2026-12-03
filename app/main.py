import asyncio
import contextlib
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI
from redis.asyncio import Redis

from app.config import Settings, get_settings
from app.db import make_engine, make_sessionmaker
from app.errors import register_error_handlers
from app.log import configure_logging
from app.middleware import RequestIdMiddleware
from app.prices.provider import HttpPriceProvider, PriceProvider, SimulatedPriceProvider
from app.prices.refresher import run_price_refresher
from app.prices.service import PriceService
from app.routers import auth, health, portfolio, trades

logger = logging.getLogger("tradedesk")


def build_price_service(
    settings: Settings, redis: Redis, http_client: httpx.AsyncClient | None
) -> PriceService:
    provider: PriceProvider
    if settings.price_provider == "http":
        if http_client is None:
            raise ValueError("http price provider needs an http client")
        provider = HttpPriceProvider(http_client)
    else:
        provider = SimulatedPriceProvider()
    return PriceService(
        provider,
        redis,
        cache_ttl_seconds=settings.price_cache_ttl_seconds,
        history_ttl_seconds=settings.price_history_cache_ttl_seconds,
        fetch_timeout_seconds=settings.price_fetch_timeout_seconds,
        concurrency=settings.price_fetch_concurrency,
    )


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings: Settings = app.state.settings
    engine = make_engine(settings.database_url)
    redis = Redis.from_url(settings.redis_url, decode_responses=True)
    http_client = None
    if settings.price_provider == "http":
        http_client = httpx.AsyncClient(
            base_url=settings.price_http_base_url, timeout=settings.price_fetch_timeout_seconds
        )

    app.state.sessionmaker = make_sessionmaker(engine)
    app.state.redis = redis
    app.state.price_service = build_price_service(settings, redis, http_client)

    refresher: asyncio.Task | None = None
    if settings.price_refresh_enabled:
        refresher = asyncio.create_task(
            run_price_refresher(
                app.state.sessionmaker,
                app.state.price_service,
                settings.price_refresh_interval_seconds,
            ),
            name="price-refresher",
        )
    logger.info("startup complete", extra={"env": settings.app_env})
    try:
        yield
    finally:
        if refresher is not None:
            refresher.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await refresher
        if http_client is not None:
            await http_client.aclose()
        await redis.aclose()
        await engine.dispose()
        logger.info("shutdown complete")


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.log_level)

    app = FastAPI(
        title="TradeDesk",
        version="0.1.0",
        description="Async trade booking and portfolio risk API.",
        lifespan=lifespan,
    )
    app.state.settings = settings
    app.add_middleware(RequestIdMiddleware)
    register_error_handlers(app)

    app.include_router(health.router)
    app.include_router(auth.router)
    app.include_router(trades.router)
    app.include_router(portfolio.router)
    return app
