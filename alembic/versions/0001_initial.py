"""initial schema: users, instruments, trades, positions

Revision ID: 0001
Revises:
Create Date: 2026-12-01
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from app.instruments import INSTRUMENTS

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

user_role = sa.Enum("trader", "viewer", name="user_role")
trade_side = sa.Enum("BUY", "SELL", name="trade_side")
money = sa.Numeric(20, 6)


def upgrade() -> None:
    op.create_table(
        "users",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("username", sa.String(64), nullable=False, unique=True),
        sa.Column("password_hash", sa.String(128), nullable=False),
        sa.Column("role", user_role, nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )

    instruments = op.create_table(
        "instruments",
        sa.Column("symbol", sa.String(16), primary_key=True),
        sa.Column("name", sa.String(128), nullable=False),
    )
    op.bulk_insert(instruments, [{"symbol": i.symbol, "name": i.name} for i in INSTRUMENTS])

    op.create_table(
        "trades",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("symbol", sa.String(16), sa.ForeignKey("instruments.symbol"), nullable=False),
        sa.Column("side", trade_side, nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("price", money, nullable=False),
        sa.Column("executed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("realized_pnl", money, nullable=False),
        sa.Column("booked_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column(
            "booked_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint("quantity > 0", name="ck_trades_quantity_positive"),
        sa.CheckConstraint("price > 0", name="ck_trades_price_positive"),
    )
    op.create_index("ix_trades_symbol_executed_at", "trades", ["symbol", "executed_at"])

    op.create_table(
        "positions",
        sa.Column("symbol", sa.String(16), sa.ForeignKey("instruments.symbol"), primary_key=True),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("avg_cost", money, nullable=False),
        sa.Column("realized_pnl", money, nullable=False),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint("quantity >= 0", name="ck_positions_no_short"),
    )


def downgrade() -> None:
    op.drop_table("positions")
    op.drop_index("ix_trades_symbol_executed_at", table_name="trades")
    op.drop_table("trades")
    op.drop_table("instruments")
    op.drop_table("users")
    user_role.drop(op.get_bind(), checkfirst=True)
    trade_side.drop(op.get_bind(), checkfirst=True)
