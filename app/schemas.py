from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.models import Role, Side

# ---- auth -----------------------------------------------------------------------------------


class RegisterRequest(BaseModel):
    username: str = Field(min_length=3, max_length=64, pattern=r"^[A-Za-z0-9_.-]+$")
    password: str = Field(min_length=8, max_length=72)
    role: Role = Role.VIEWER

    @field_validator("password")
    @classmethod
    def password_fits_bcrypt(cls, value: str) -> str:
        if len(value.encode()) > 72:
            raise ValueError("password must be at most 72 bytes")
        return value


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    username: str
    role: Role
    created_at: datetime


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int


# ---- trades ---------------------------------------------------------------------------------


class TradeCreate(BaseModel):
    symbol: str = Field(min_length=1, max_length=16)
    side: Side
    quantity: int = Field(gt=0, le=10_000_000)
    price: Decimal = Field(gt=0, max_digits=14, decimal_places=6)
    timestamp: datetime | None = Field(
        default=None, description="Execution time (timezone-aware). Defaults to now."
    )

    @field_validator("symbol")
    @classmethod
    def normalise_symbol(cls, value: str) -> str:
        return value.strip().upper()

    @field_validator("timestamp")
    @classmethod
    def timestamp_must_be_aware(cls, value: datetime | None) -> datetime | None:
        if value is not None and value.tzinfo is None:
            raise ValueError("timestamp must include a timezone, e.g. 2024-05-01T14:30:00Z")
        return value


class TradeOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    symbol: str
    side: Side
    quantity: int
    price: Decimal
    timestamp: datetime = Field(validation_alias="executed_at")
    realized_pnl: Decimal
    booked_by: int
    booked_at: datetime


class TradePage(BaseModel):
    items: list[TradeOut]
    total: int
    limit: int
    offset: int


# ---- portfolio and risk ---------------------------------------------------------------------


class PositionOut(BaseModel):
    symbol: str
    quantity: int
    avg_cost: Decimal
    cost_basis: Decimal
    market_price: Decimal | None
    market_value: Decimal | None
    unrealized_pnl: Decimal | None
    realized_pnl: Decimal


class PortfolioOut(BaseModel):
    positions: list[PositionOut]
    total_market_value: Decimal
    total_cost_basis: Decimal
    total_unrealized_pnl: Decimal
    total_realized_pnl: Decimal
    missing_prices: list[str] = Field(
        description="Symbols held but with no available price; excluded from totals."
    )


class SymbolWeight(BaseModel):
    symbol: str
    market_value: Decimal
    weight: float


class RiskOut(BaseModel):
    gross_exposure: Decimal
    net_exposure: Decimal
    weights: list[SymbolWeight]
    var_1d: Decimal | None = Field(description="1-day historical VaR, as a positive loss amount")
    var_confidence: float
    var_lookback_days: int
    var_observations: int
    var_method: str = "historical simulation"
    missing_prices: list[str]
