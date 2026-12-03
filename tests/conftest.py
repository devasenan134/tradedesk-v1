"""Test fixtures.

Integration tests need a real PostgreSQL (row locks, enums and constraints behave as in
production). Point TEST_DATABASE_URL at a disposable database; the default matches
compose.test.yml. Redis uses fakeredis unless TEST_REDIS_URL is set (CI sets it).
"""

import asyncio
import os
from collections.abc import AsyncIterator

import fakeredis
import pytest
from alembic import command
from alembic.config import Config
from httpx import ASGITransport, AsyncClient
from redis.asyncio import Redis
from sqlalchemy import text

TEST_DATABASE_URL = os.environ.get(
    "TEST_DATABASE_URL", "postgresql+asyncpg://tradedesk:tradedesk@localhost:55432/tradedesk_test"
)
TEST_REDIS_URL = os.environ.get("TEST_REDIS_URL")

# Settings are read from the environment (alembic/env.py uses them too), so set them first.
os.environ["DATABASE_URL"] = TEST_DATABASE_URL
os.environ["JWT_SECRET"] = "test-secret-not-for-production-use-0123456789"
os.environ["APP_ENV"] = "test"
os.environ["PRICE_REFRESH_ENABLED"] = "false"
os.environ["LOG_LEVEL"] = "WARNING"

from app.config import Settings  # noqa: E402
from app.db import make_engine, make_sessionmaker  # noqa: E402
from app.main import build_price_service, create_app  # noqa: E402


@pytest.fixture(scope="session")
def settings() -> Settings:
    return Settings()


@pytest.fixture(scope="session")
async def engine(settings: Settings):
    engine = make_engine(settings.database_url)
    async with engine.begin() as conn:
        await conn.execute(text("DROP SCHEMA IF EXISTS public CASCADE"))
        await conn.execute(text("CREATE SCHEMA public"))
    # Build the schema with the real migrations, so they are tested too. Alembic's env.py
    # calls asyncio.run(), which cannot run inside this loop, hence the worker thread.
    await asyncio.to_thread(command.upgrade, Config("alembic.ini"), "head")
    yield engine
    await engine.dispose()


@pytest.fixture
async def redis() -> AsyncIterator[Redis]:
    if TEST_REDIS_URL:
        client = Redis.from_url(TEST_REDIS_URL, decode_responses=True)
    else:
        client = fakeredis.FakeAsyncRedis(decode_responses=True)
    await client.flushdb()
    yield client
    await client.aclose()


@pytest.fixture
async def app(settings: Settings, engine, redis: Redis):
    async with engine.begin() as conn:
        await conn.execute(text("TRUNCATE trades, positions, users RESTART IDENTITY CASCADE"))

    # Wire the same state the lifespan would, but with test resources.
    application = create_app(settings)
    application.state.sessionmaker = make_sessionmaker(engine)
    application.state.redis = redis
    application.state.price_service = build_price_service(settings, redis, http_client=None)
    return application


@pytest.fixture
async def client(app) -> AsyncIterator[AsyncClient]:
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


async def auth_headers(client: AsyncClient, username: str, role: str) -> dict[str, str]:
    password = "correct-horse-battery"
    response = await client.post(
        "/auth/register", json={"username": username, "password": password, "role": role}
    )
    assert response.status_code == 201, response.text
    response = await client.post("/auth/token", data={"username": username, "password": password})
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


@pytest.fixture
async def trader(client: AsyncClient) -> dict[str, str]:
    return await auth_headers(client, "alice", "trader")


@pytest.fixture
async def viewer(client: AsyncClient) -> dict[str, str]:
    return await auth_headers(client, "victor", "viewer")
