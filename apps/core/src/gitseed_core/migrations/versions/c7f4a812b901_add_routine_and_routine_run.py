"""add routine and routine_run tables

Revision ID: c7f4a812b901
Revises: 9e950e936b59
Create Date: 2026-12-05 11:35:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa
import sqlmodel
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "c7f4a812b901"
down_revision: str | Sequence[str] | None = "9e950e936b59"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "routine",
        sa.Column("id", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("project_id", sa.String(), nullable=True),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("slug", sa.String(length=64), nullable=False),
        sa.Column("description", sa.Text(), server_default="", nullable=False),
        sa.Column(
            "enabled", sa.Boolean(), server_default=sa.text("true"), nullable=False
        ),
        sa.Column("agent_id", sa.String(), nullable=False),
        sa.Column(
            "additional_skills",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "additional_tools",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "gitseed_mcp_mode", sa.String(), server_default="inherit", nullable=False
        ),
        sa.Column(
            "seed_start_mode", sa.String(), server_default="staged", nullable=False
        ),
        sa.Column(
            "max_seeds_per_run",
            sa.Integer(),
            server_default=sa.text("3"),
            nullable=False,
        ),
        sa.Column(
            "workspace_mode", sa.String(), server_default="read_only", nullable=False
        ),
        sa.Column("ref", sa.String(length=160), nullable=True),
        sa.Column(
            "skip_if_repo_unchanged",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
        sa.Column("prompt", sa.Text(), nullable=False),
        sa.Column(
            "input_schema",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("schedule_cron", sa.String(length=120), nullable=True),
        sa.Column("timezone", sa.String(length=64), server_default="UTC", nullable=False),
        sa.Column("next_run_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("overlap_policy", sa.String(), server_default="skip", nullable=False),
        sa.Column(
            "timeout_minutes",
            sa.Integer(),
            server_default=sa.text("30"),
            nullable=False,
        ),
        sa.Column(
            "max_attempts",
            sa.Integer(),
            server_default=sa.text("1"),
            nullable=False,
        ),
        sa.Column("max_cost_per_run", sa.Numeric(precision=12, scale=2), nullable=True),
        sa.Column(
            "auto_pause_after_failures",
            sa.Integer(),
            server_default=sa.text("5"),
            nullable=False,
        ),
        sa.Column(
            "consecutive_failures",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column("last_run_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_run_status", sa.String(length=32), nullable=True),
        sa.Column("last_outcome", sa.String(length=32), nullable=True),
        sa.Column(
            "state_watermark",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("created_by", sa.String(), nullable=True),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("archived_by", sa.String(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "slug ~ '^[a-z0-9][a-z0-9-]{1,62}$'", name="ck_routine_slug_format"
        ),
        sa.CheckConstraint(
            "workspace_mode IN ('no_repo', 'read_only', 'branch_pr')",
            name="ck_routine_workspace_mode",
        ),
        sa.CheckConstraint(
            "project_id IS NOT NULL OR workspace_mode = 'no_repo'",
            name="ck_routine_org_scope_no_repo",
        ),
        sa.CheckConstraint(
            "overlap_policy IN ('skip', 'queue_one', 'cancel_previous')",
            name="ck_routine_overlap_policy",
        ),
        sa.CheckConstraint(
            "gitseed_mcp_mode IN ('inherit', 'off', 'read_only', 'triage_write')",
            name="ck_routine_gitseed_mcp_mode",
        ),
        sa.CheckConstraint(
            "seed_start_mode IN ('staged', 'auto_start', 'inherit_project')",
            name="ck_routine_seed_start_mode",
        ),
        sa.CheckConstraint(
            "max_seeds_per_run >= 0 AND max_seeds_per_run <= 20",
            name="ck_routine_max_seeds_per_run",
        ),
        sa.CheckConstraint(
            "timeout_minutes >= 1 AND timeout_minutes <= 720",
            name="ck_routine_timeout_minutes",
        ),
        sa.CheckConstraint(
            "max_attempts >= 1 AND max_attempts <= 5",
            name="ck_routine_max_attempts",
        ),
        sa.CheckConstraint(
            "max_cost_per_run IS NULL OR max_cost_per_run > 0",
            name="ck_routine_max_cost",
        ),
        sa.CheckConstraint(
            "auto_pause_after_failures >= 0 AND consecutive_failures >= 0",
            name="ck_routine_failure_counters",
        ),
        sa.CheckConstraint(
            "archived_at IS NOT NULL OR archived_by IS NULL",
            name="ck_routine_archived_by",
        ),
        sa.ForeignKeyConstraint(
            ["agent_id"],
            ["agent.id"],
            name=op.f("fk_routine_agent_id_agent"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["archived_by"],
            ["user.id"],
            name=op.f("fk_routine_archived_by_user"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["created_by"],
            ["user.id"],
            name=op.f("fk_routine_created_by_user"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["project.id"],
            name=op.f("fk_routine_project_id_project"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_routine")),
    )
    op.create_index("ix_routine_project", "routine", ["project_id"], unique=False)
    op.create_index(
        "ux_routine_project_slug_active",
        "routine",
        ["project_id", "slug"],
        unique=True,
        postgresql_where=sa.text("project_id IS NOT NULL AND archived_at IS NULL"),
    )
    op.create_index(
        "ux_routine_org_slug_active",
        "routine",
        ["slug"],
        unique=True,
        postgresql_where=sa.text("project_id IS NULL AND archived_at IS NULL"),
    )
    op.create_index(
        "ix_routine_due",
        "routine",
        ["next_run_at"],
        unique=False,
        postgresql_where=sa.text(
            "enabled IS TRUE AND next_run_at IS NOT NULL AND archived_at IS NULL"
        ),
    )

    op.create_table(
        "routine_run",
        sa.Column("id", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("routine_id", sa.String(), nullable=False),
        sa.Column("project_id", sa.String(), nullable=True),
        sa.Column("trigger", sa.String(), server_default="manual", nullable=False),
        sa.Column("triggered_by", sa.String(), nullable=True),
        sa.Column(
            "attempt", sa.Integer(), server_default=sa.text("1"), nullable=False
        ),
        sa.Column("agent_id", sa.String(), nullable=False),
        sa.Column("runtime", sa.String(), nullable=False),
        sa.Column("model", sa.String(length=120), nullable=False),
        sa.Column("compute_backend_id", sa.String(), nullable=True),
        sa.Column(
            "inputs",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("ref", sa.String(length=160), nullable=True),
        sa.Column("status", sa.String(), server_default="queued", nullable=False),
        sa.Column("outcome", sa.String(length=32), nullable=True),
        sa.Column("summary_markdown", sa.Text(), nullable=True),
        sa.Column("container_id", sa.String(length=120), nullable=True),
        sa.Column(
            "input_tokens",
            sa.BigInteger(),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column(
            "output_tokens",
            sa.BigInteger(),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column(
            "cost",
            sa.Numeric(precision=12, scale=4),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column(
            "output",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("exit_code", sa.Integer(), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("log_path", sa.Text(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("cancelled_by", sa.String(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "status IN ('queued', 'starting', 'running', 'succeeded', 'failed', "
            "'cancelled', 'timed_out', 'skipped')",
            name="ck_routine_run_status",
        ),
        sa.CheckConstraint(
            "trigger IN ('scheduled', 'manual', 'api')",
            name="ck_routine_run_trigger",
        ),
        sa.CheckConstraint(
            "outcome IS NULL OR outcome IN ('nominal', 'findings', 'action_taken')",
            name="ck_routine_run_outcome",
        ),
        sa.CheckConstraint("attempt >= 1", name="ck_routine_run_attempt"),
        sa.CheckConstraint(
            "input_tokens >= 0 AND output_tokens >= 0 AND cost >= 0",
            name="ck_routine_run_usage",
        ),
        sa.CheckConstraint(
            "(status IN ('succeeded', 'failed', 'cancelled', 'timed_out', 'skipped')) "
            "= (finished_at IS NOT NULL)",
            name="ck_routine_run_finished_at",
        ),
        sa.CheckConstraint(
            "status = 'cancelled' OR cancelled_by IS NULL",
            name="ck_routine_run_cancelled_by",
        ),
        sa.ForeignKeyConstraint(
            ["agent_id"],
            ["agent.id"],
            name=op.f("fk_routine_run_agent_id_agent"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["cancelled_by"],
            ["user.id"],
            name=op.f("fk_routine_run_cancelled_by_user"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["compute_backend_id"],
            ["backend.id"],
            name=op.f("fk_routine_run_compute_backend_id_backend"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["project.id"],
            name=op.f("fk_routine_run_project_id_project"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["routine_id"],
            ["routine.id"],
            name=op.f("fk_routine_run_routine_id_routine"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["triggered_by"],
            ["user.id"],
            name=op.f("fk_routine_run_triggered_by_user"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_routine_run")),
    )
    op.create_index(
        "ix_routine_run_routine_created",
        "routine_run",
        ["routine_id", "created_at"],
        unique=False,
    )
    op.create_index(
        "ix_routine_run_project_created",
        "routine_run",
        ["project_id", "created_at"],
        unique=False,
    )
    op.create_index(
        "ix_routine_run_active",
        "routine_run",
        ["compute_backend_id", "status"],
        unique=False,
        postgresql_where=sa.text("status IN ('queued', 'starting', 'running')"),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index("ix_routine_run_active", table_name="routine_run")
    op.drop_index("ix_routine_run_project_created", table_name="routine_run")
    op.drop_index("ix_routine_run_routine_created", table_name="routine_run")
    op.drop_table("routine_run")
    op.drop_index("ix_routine_due", table_name="routine")
    op.drop_index("ux_routine_org_slug_active", table_name="routine")
    op.drop_index("ux_routine_project_slug_active", table_name="routine")
    op.drop_index("ix_routine_project", table_name="routine")
    op.drop_table("routine")

