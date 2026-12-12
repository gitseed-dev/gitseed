from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import uuid4

from gitseed_common.enums import (
    AgentRuntime,
    RoutineGitSeedMCPMode,
    RoutineOutcome,
    RoutineOverlapPolicy,
    RoutineRunStatus,
    RoutineSeedStartMode,
    RoutineTrigger,
    RoutineWorkspaceMode,
)
from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlmodel import Field, SQLModel


def _routine_id() -> str:
    return f"rtn_{uuid4().hex[:12]}"


def _routine_run_id() -> str:
    return f"rrn_{uuid4().hex[:12]}"


class Routine(SQLModel, table=True):
    """A scheduled or on-demand autonomous agent routine scoped to a Project or the Org."""

    __tablename__ = "routine"
    __table_args__ = (
        CheckConstraint(
            "slug ~ '^[a-z0-9][a-z0-9-]{1,62}$'", name="ck_routine_slug_format"
        ),
        CheckConstraint(
            "workspace_mode IN ('no_repo', 'read_only', 'branch_pr')",
            name="ck_routine_workspace_mode",
        ),
        CheckConstraint(
            "project_id IS NOT NULL OR workspace_mode = 'no_repo'",
            name="ck_routine_org_scope_no_repo",
        ),
        CheckConstraint(
            "overlap_policy IN ('skip', 'queue_one', 'cancel_previous')",
            name="ck_routine_overlap_policy",
        ),
        CheckConstraint(
            "gitseed_mcp_mode IN ('inherit', 'off', 'read_only', 'triage_write')",
            name="ck_routine_gitseed_mcp_mode",
        ),
        CheckConstraint(
            "seed_start_mode IN ('staged', 'auto_start', 'inherit_project')",
            name="ck_routine_seed_start_mode",
        ),
        CheckConstraint(
            "max_seeds_per_run >= 0 AND max_seeds_per_run <= 20",
            name="ck_routine_max_seeds_per_run",
        ),
        CheckConstraint(
            "timeout_minutes >= 1 AND timeout_minutes <= 720",
            name="ck_routine_timeout_minutes",
        ),
        CheckConstraint(
            "max_attempts >= 1 AND max_attempts <= 5",
            name="ck_routine_max_attempts",
        ),
        CheckConstraint(
            "max_cost_per_run IS NULL OR max_cost_per_run > 0",
            name="ck_routine_max_cost",
        ),
        CheckConstraint(
            "auto_pause_after_failures >= 0 AND consecutive_failures >= 0",
            name="ck_routine_failure_counters",
        ),
        CheckConstraint(
            "archived_at IS NOT NULL OR archived_by IS NULL",
            name="ck_routine_archived_by",
        ),
        Index("ix_routine_project", "project_id"),
        Index(
            "ux_routine_project_slug_active",
            "project_id",
            "slug",
            unique=True,
            postgresql_where=text("project_id IS NOT NULL AND archived_at IS NULL"),
        ),
        Index(
            "ux_routine_org_slug_active",
            "slug",
            unique=True,
            postgresql_where=text("project_id IS NULL AND archived_at IS NULL"),
        ),
        Index(
            "ix_routine_due",
            "next_run_at",
            postgresql_where=text(
                "enabled IS TRUE AND next_run_at IS NOT NULL AND archived_at IS NULL"
            ),
        ),
    )

    id: str = Field(default_factory=_routine_id, primary_key=True)
    project_id: str | None = Field(
        default=None,
        sa_column=Column(
            String, ForeignKey("project.id", ondelete="CASCADE"), nullable=True
        ),
    )
    name: str = Field(sa_column=Column(String(120), nullable=False))
    slug: str = Field(sa_column=Column(String(64), nullable=False))
    description: str = Field(
        default="", sa_column=Column(Text, nullable=False, server_default="")
    )
    enabled: bool = Field(
        default=True,
        sa_column=Column(Boolean, nullable=False, server_default=text("true")),
    )
    agent_id: str = Field(
        sa_column=Column(
            String, ForeignKey("agent.id", ondelete="RESTRICT"), nullable=False
        )
    )
    additional_skills: list[str] = Field(
        default_factory=list,
        sa_column=Column(JSONB, nullable=False, server_default=text("'[]'::jsonb")),
    )
    additional_tools: list[str] = Field(
        default_factory=list,
        sa_column=Column(JSONB, nullable=False, server_default=text("'[]'::jsonb")),
    )
    gitseed_mcp_mode: RoutineGitSeedMCPMode = Field(
        default=RoutineGitSeedMCPMode.INHERIT,
        sa_column=Column(
            String,
            nullable=False,
            server_default=RoutineGitSeedMCPMode.INHERIT.value,
        ),
    )
    seed_start_mode: RoutineSeedStartMode = Field(
        default=RoutineSeedStartMode.STAGED,
        sa_column=Column(
            String,
            nullable=False,
            server_default=RoutineSeedStartMode.STAGED.value,
        ),
    )
    max_seeds_per_run: int = Field(
        default=3,
        sa_column=Column(Integer, nullable=False, server_default=text("3")),
    )
    workspace_mode: RoutineWorkspaceMode = Field(
        default=RoutineWorkspaceMode.READ_ONLY,
        sa_column=Column(
            String,
            nullable=False,
            server_default=RoutineWorkspaceMode.READ_ONLY.value,
        ),
    )
    ref: str | None = Field(default=None, sa_column=Column(String(160), nullable=True))
    skip_if_repo_unchanged: bool = Field(
        default=False,
        sa_column=Column(Boolean, nullable=False, server_default=text("false")),
    )
    include_previous_artifacts: bool = Field(
        default=True,
        sa_column=Column(Boolean, nullable=False, server_default=text("true")),
    )
    prompt: str = Field(sa_column=Column(Text, nullable=False))
    input_schema: list[dict[str, Any]] = Field(
        default_factory=list,
        sa_column=Column(JSONB, nullable=False, server_default=text("'[]'::jsonb")),
    )
    schedule_cron: str | None = Field(
        default=None, sa_column=Column(String(120), nullable=True)
    )
    timezone: str = Field(
        default="UTC",
        sa_column=Column(String(64), nullable=False, server_default="UTC"),
    )
    next_run_at: datetime | None = Field(
        default=None, sa_column=Column(DateTime(timezone=True), nullable=True)
    )
    overlap_policy: RoutineOverlapPolicy = Field(
        default=RoutineOverlapPolicy.SKIP,
        sa_column=Column(
            String,
            nullable=False,
            server_default=RoutineOverlapPolicy.SKIP.value,
        ),
    )
    timeout_minutes: int = Field(
        default=30,
        sa_column=Column(Integer, nullable=False, server_default=text("30")),
    )
    max_attempts: int = Field(
        default=1,
        sa_column=Column(Integer, nullable=False, server_default=text("1")),
    )
    max_cost_per_run: Decimal | None = Field(
        default=None, sa_column=Column(Numeric(12, 2), nullable=True)
    )
    auto_pause_after_failures: int = Field(
        default=5,
        sa_column=Column(Integer, nullable=False, server_default=text("5")),
    )
    consecutive_failures: int = Field(
        default=0,
        sa_column=Column(Integer, nullable=False, server_default=text("0")),
    )
    last_run_at: datetime | None = Field(
        default=None, sa_column=Column(DateTime(timezone=True), nullable=True)
    )
    last_run_status: RoutineRunStatus | None = Field(
        default=None, sa_column=Column(String(32), nullable=True)
    )
    last_outcome: RoutineOutcome | None = Field(
        default=None, sa_column=Column(String(32), nullable=True)
    )
    state_watermark: dict[str, Any] = Field(
        default_factory=dict,
        sa_column=Column(JSONB, nullable=False, server_default=text("'{}'::jsonb")),
    )
    created_by: str | None = Field(
        default=None,
        sa_column=Column(
            String, ForeignKey("user.id", ondelete="SET NULL"), nullable=True
        ),
    )
    archived_at: datetime | None = Field(
        default=None, sa_column=Column(DateTime(timezone=True), nullable=True)
    )
    archived_by: str | None = Field(
        default=None,
        sa_column=Column(
            String, ForeignKey("user.id", ondelete="SET NULL"), nullable=True
        ),
    )
    created_at: datetime | None = Field(
        default=None,
        sa_column=Column(
            DateTime(timezone=True), nullable=False, server_default=text("now()")
        ),
    )
    updated_at: datetime | None = Field(
        default=None,
        sa_column=Column(
            DateTime(timezone=True),
            nullable=False,
            server_default=text("now()"),
            onupdate=text("now()"),
        ),
    )


class RoutineRun(SQLModel, table=True):
    """One execution of a Routine (scheduled, manual 'Run Now', or API-triggered)."""

    __tablename__ = "routine_run"
    __table_args__ = (
        CheckConstraint(
            "status IN ('queued', 'starting', 'running', 'succeeded', 'failed', "
            "'cancelled', 'timed_out', 'skipped')",
            name="ck_routine_run_status",
        ),
        CheckConstraint(
            "trigger IN ('scheduled', 'manual', 'api')",
            name="ck_routine_run_trigger",
        ),
        CheckConstraint(
            "outcome IS NULL OR outcome IN ('nominal', 'findings', 'action_taken')",
            name="ck_routine_run_outcome",
        ),
        CheckConstraint("attempt >= 1", name="ck_routine_run_attempt"),
        CheckConstraint(
            "input_tokens >= 0 AND output_tokens >= 0 AND cost >= 0",
            name="ck_routine_run_usage",
        ),
        CheckConstraint(
            "(status IN ('succeeded', 'failed', 'cancelled', 'timed_out', 'skipped')) "
            "= (finished_at IS NOT NULL)",
            name="ck_routine_run_finished_at",
        ),
        CheckConstraint(
            "status = 'cancelled' OR cancelled_by IS NULL",
            name="ck_routine_run_cancelled_by",
        ),
        Index("ix_routine_run_routine_created", "routine_id", "created_at"),
        Index("ix_routine_run_project_created", "project_id", "created_at"),
        Index(
            "ix_routine_run_active",
            "compute_backend_id",
            "status",
            postgresql_where=text("status IN ('queued', 'starting', 'running')"),
        ),
    )

    id: str = Field(default_factory=_routine_run_id, primary_key=True)
    routine_id: str = Field(
        sa_column=Column(
            String, ForeignKey("routine.id", ondelete="CASCADE"), nullable=False
        )
    )
    project_id: str | None = Field(
        default=None,
        sa_column=Column(
            String, ForeignKey("project.id", ondelete="CASCADE"), nullable=True
        ),
    )
    trigger: RoutineTrigger = Field(
        default=RoutineTrigger.MANUAL,
        sa_column=Column(
            String, nullable=False, server_default=RoutineTrigger.MANUAL.value
        ),
    )
    triggered_by: str | None = Field(
        default=None,
        sa_column=Column(
            String, ForeignKey("user.id", ondelete="SET NULL"), nullable=True
        ),
    )
    attempt: int = Field(
        default=1,
        sa_column=Column(Integer, nullable=False, server_default=text("1")),
    )
    agent_id: str = Field(
        sa_column=Column(
            String, ForeignKey("agent.id", ondelete="RESTRICT"), nullable=False
        )
    )
    runtime: AgentRuntime = Field(sa_column=Column(String, nullable=False))
    model: str = Field(sa_column=Column(String(120), nullable=False))
    compute_backend_id: str | None = Field(
        default=None,
        sa_column=Column(
            String, ForeignKey("backend.id", ondelete="RESTRICT"), nullable=True
        ),
    )
    inputs: dict[str, Any] = Field(
        default_factory=dict,
        sa_column=Column(JSONB, nullable=False, server_default=text("'{}'::jsonb")),
    )
    ref: str | None = Field(default=None, sa_column=Column(String(160), nullable=True))
    status: RoutineRunStatus = Field(
        default=RoutineRunStatus.QUEUED,
        sa_column=Column(
            String, nullable=False, server_default=RoutineRunStatus.QUEUED.value
        ),
    )
    outcome: RoutineOutcome | None = Field(
        default=None, sa_column=Column(String(32), nullable=True)
    )
    summary_markdown: str | None = Field(
        default=None, sa_column=Column(Text, nullable=True)
    )
    container_id: str | None = Field(
        default=None, sa_column=Column(String(120), nullable=True)
    )
    input_tokens: int = Field(
        default=0,
        sa_column=Column(BigInteger, nullable=False, server_default=text("0")),
    )
    output_tokens: int = Field(
        default=0,
        sa_column=Column(BigInteger, nullable=False, server_default=text("0")),
    )
    cost: Decimal = Field(
        default=Decimal("0"),
        sa_column=Column(Numeric(12, 4), nullable=False, server_default=text("0")),
    )
    output: dict[str, Any] = Field(
        default_factory=dict,
        sa_column=Column(JSONB, nullable=False, server_default=text("'{}'::jsonb")),
    )
    exit_code: int | None = Field(
        default=None, sa_column=Column(Integer, nullable=True)
    )
    error: str | None = Field(default=None, sa_column=Column(Text, nullable=True))
    log_path: str | None = Field(default=None, sa_column=Column(Text, nullable=True))
    started_at: datetime | None = Field(
        default=None, sa_column=Column(DateTime(timezone=True), nullable=True)
    )
    finished_at: datetime | None = Field(
        default=None, sa_column=Column(DateTime(timezone=True), nullable=True)
    )
    cancelled_by: str | None = Field(
        default=None,
        sa_column=Column(
            String, ForeignKey("user.id", ondelete="SET NULL"), nullable=True
        ),
    )
    created_at: datetime | None = Field(
        default=None,
        sa_column=Column(
            DateTime(timezone=True), nullable=False, server_default=text("now()")
        ),
    )
    updated_at: datetime | None = Field(
        default=None,
        sa_column=Column(
            DateTime(timezone=True),
            nullable=False,
            server_default=text("now()"),
            onupdate=text("now()"),
        ),
    )

