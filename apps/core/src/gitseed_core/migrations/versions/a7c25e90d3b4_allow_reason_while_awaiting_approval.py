"""allow blocked_reason of any length, also while a seed awaits approval

Revision ID: a7c25e90d3b4
Revises: e5a1c3f70912
Create Date: 2026-12-28 12:00:00.000000

"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "a7c25e90d3b4"
down_revision: str | Sequence[str] | None = "e5a1c3f70912"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_constraint(op.f("ck_seed_blocked_reason"), "seed", type_="check")
    op.alter_column(
        "seed", "blocked_reason", existing_type=sa.String(length=200), type_=sa.Text()
    )
    op.create_check_constraint(
        op.f("ck_seed_blocked_reason"),
        "seed",
        "CASE WHEN blocked_reason IS NULL THEN status <> 'blocked' "
        "ELSE status IN ('blocked', 'awaiting_approval') END",
    )


def downgrade() -> None:
    op.drop_constraint(op.f("ck_seed_blocked_reason"), "seed", type_="check")
    op.execute("UPDATE seed SET blocked_reason = NULL WHERE status <> 'blocked'")
    op.alter_column(
        "seed",
        "blocked_reason",
        existing_type=sa.Text(),
        type_=sa.String(length=200),
        postgresql_using="left(blocked_reason, 200)",
    )
    op.create_check_constraint(
        op.f("ck_seed_blocked_reason"),
        "seed",
        "(status = 'blocked') = (blocked_reason IS NOT NULL)",
    )
