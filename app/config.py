from functools import lru_cache
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings, read from environment variables (and .env if present)."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_env: Literal["development", "test", "production"] = "development"
    log_level: str = "INFO"

    jwt_secret: str = Field(min_length=32)
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = Field(default=30, gt=0)

    database_url: str = "postgresql+asyncpg://tradedesk:tradedesk@localhost:5432/tradedesk"
    redis_url: str = "redis://localhost:6379/0"

    price_provider: Literal["simulated", "http"] = "simulated"
    price_http_base_url: str = ""
    price_refresh_enabled: bool = True
    price_refresh_interval_seconds: float = Field(default=15.0, gt=0)
    price_cache_ttl_seconds: int = Field(default=60, gt=0)
    price_history_cache_ttl_seconds: int = Field(default=3600, gt=0)
    price_fetch_timeout_seconds: float = Field(default=2.0, gt=0)
    price_fetch_concurrency: int = Field(default=8, gt=0)

    var_lookback_days: int = Field(default=250, ge=30)
    var_confidence: float = Field(default=0.95, gt=0.5, lt=1.0)


@lru_cache
def get_settings() -> Settings:
    return Settings()
