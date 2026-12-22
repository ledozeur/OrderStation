"""add carriers and carrier_hours

Revision ID: 1157bdc8e61e
Revises: 1e17580ab215
Create Date: 2026-12-18 16:51:02.790158

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "1157bdc8e61e"
down_revision: str | None = "1e17580ab215"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "carriers",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("phone", sa.String(length=64), nullable=True),
        sa.Column("is_active", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("carriers", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_carriers_name"), ["name"], unique=False)

    op.create_table(
        "carrier_hours",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("carrier_id", sa.Uuid(), nullable=False),
        sa.Column("weekday", sa.Integer(), nullable=False),
        sa.Column("opens_at", sa.Time(), nullable=True),
        sa.Column("closes_at", sa.Time(), nullable=True),
        sa.Column("is_closed", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.CheckConstraint("weekday >= 1 AND weekday <= 7", name="ck_carrier_hours_day_range"),
        sa.ForeignKeyConstraint(["carrier_id"], ["carriers.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("carrier_id", "weekday", name="uq_carrier_hours_carrier_day"),
    )
    with op.batch_alter_table("carrier_hours", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_carrier_hours_carrier_id"), ["carrier_id"], unique=False
        )


def downgrade() -> None:
    op.drop_table("carrier_hours")
    op.drop_table("carriers")
