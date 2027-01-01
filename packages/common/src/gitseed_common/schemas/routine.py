from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from gitseed_common.enums import (
    AgentRuntime,
    RoutineGitSeedMCPMode,
    RoutineInputType,
    RoutineOutcome,
    RoutineOverlapPolicy,
    RoutineRunStatus,
    RoutineSeedStartMode,
    RoutineTrigger,
    RoutineWorkspaceMode,
)
from gitseed_common.schemas.project import validate_refname


def _validate_optional_routine_ref(v: str | None) -> str | None:
    if v is None:
        return None
    cleaned = v.strip()
    if not cleaned:
        return None
    return validate_refname(cleaned)


class RoutineInputParameter(BaseModel):
    key: str = Field(
        min_length=1,
        max_length=64,
        pattern=r"^[a-zA-Z][a-zA-Z0-9_]{0,63}$",
    )
    label: str = Field(min_length=1, max_length=100)
    type: RoutineInputType = RoutineInputType.TEXT
    description: str = Field(default="", max_length=300)
    default: Any = None
    required: bool = False
    options: list[str] = Field(default_factory=list)


class RoutineRecentRunSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    status: RoutineRunStatus
    outcome: RoutineOutcome | None = None
    trigger: RoutineTrigger
    started_at: datetime | None = None
    finished_at: datetime | None = None
    created_at: datetime | None = None
    cost: Decimal = Decimal("0")


class CreateRoutineRequest(BaseModel):
    project_id: str | None = None
    name: str = Field(min_length=1, max_length=120)
    slug: str | None = Field(default=None, max_length=64)
    description: str = Field(default="", max_length=1000)
    enabled: bool = True
    agent_id: str
    additional_skills: list[str] = Field(default_factory=list)
    additional_tools: list[str] = Field(default_factory=list)
    gitseed_mcp_mode: RoutineGitSeedMCPMode = RoutineGitSeedMCPMode.INHERIT
    seed_start_mode: RoutineSeedStartMode = RoutineSeedStartMode.STAGED
    max_seeds_per_run: int = Field(default=3, ge=0, le=20)
    workspace_mode: RoutineWorkspaceMode | None = None
    ref: str | None = Field(default=None, max_length=160)
    skip_if_repo_unchanged: bool = False
    include_previous_artifacts: bool = True
    prompt: str = Field(min_length=1, max_length=50000)
    input_schema: list[RoutineInputParameter] = Field(default_factory=list)
    schedule_cron: str | None = Field(default=None, max_length=120)
    timezone: str = Field(default="UTC", max_length=64)
    overlap_policy: RoutineOverlapPolicy = RoutineOverlapPolicy.SKIP
    timeout_minutes: int = Field(default=30, ge=1, le=720)
    max_attempts: int = Field(default=1, ge=1, le=5)
    max_cost_per_run: Decimal | None = Field(default=None, gt=Decimal("0"))
    auto_pause_after_failures: int = Field(default=5, ge=0, le=50)

    @field_validator("ref")
    @classmethod
    def _check_ref(cls, v: str | None) -> str | None:
        return _validate_optional_routine_ref(v)


class UpdateRoutineRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=1000)
    enabled: bool | None = None
    agent_id: str | None = None
    additional_skills: list[str] | None = None
    additional_tools: list[str] | None = None
    gitseed_mcp_mode: RoutineGitSeedMCPMode | None = None
    seed_start_mode: RoutineSeedStartMode | None = None
    max_seeds_per_run: int | None = Field(default=None, ge=0, le=20)
    workspace_mode: RoutineWorkspaceMode | None = None
    ref: str | None = Field(default=None, max_length=160)
    skip_if_repo_unchanged: bool | None = None
    include_previous_artifacts: bool | None = None
    prompt: str | None = Field(default=None, min_length=1, max_length=50000)
    input_schema: list[RoutineInputParameter] | None = None
    schedule_cron: str | None = Field(default=None, max_length=120)
    timezone: str | None = Field(default=None, max_length=64)
    overlap_policy: RoutineOverlapPolicy | None = None
    timeout_minutes: int | None = Field(default=None, ge=1, le=720)
    max_attempts: int | None = Field(default=None, ge=1, le=5)
    max_cost_per_run: Decimal | None = Field(default=None, gt=Decimal("0"))
    auto_pause_after_failures: int | None = Field(default=None, ge=0, le=50)

    @field_validator("ref")
    @classmethod
    def _check_update_ref(cls, v: str | None) -> str | None:
        return _validate_optional_routine_ref(v)


class RoutineResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    project_id: str | None = None
    name: str
    slug: str
    description: str = ""
    enabled: bool = True
    agent_id: str
    additional_skills: list[str] = Field(default_factory=list)
    additional_tools: list[str] = Field(default_factory=list)
    gitseed_mcp_mode: RoutineGitSeedMCPMode = RoutineGitSeedMCPMode.INHERIT
    seed_start_mode: RoutineSeedStartMode = RoutineSeedStartMode.STAGED
    max_seeds_per_run: int = 3
    workspace_mode: RoutineWorkspaceMode = RoutineWorkspaceMode.READ_ONLY
    ref: str | None = None
    skip_if_repo_unchanged: bool = False
    include_previous_artifacts: bool = True
    prompt: str
    input_schema: list[RoutineInputParameter] = Field(default_factory=list)
    schedule_cron: str | None = None
    schedule_summary: str = "On-demand only"
    timezone: str = "UTC"
    next_run_at: datetime | None = None
    overlap_policy: RoutineOverlapPolicy = RoutineOverlapPolicy.SKIP
    timeout_minutes: int = 30
    max_attempts: int = 1
    max_cost_per_run: Decimal | None = None
    auto_pause_after_failures: int = 5
    consecutive_failures: int = 0
    last_run_at: datetime | None = None
    last_run_status: RoutineRunStatus | None = None
    last_outcome: RoutineOutcome | None = None
    findings_acknowledged: bool = False
    state_watermark: dict[str, Any] = Field(default_factory=dict)
    active_run_id: str | None = None
    recent_runs: list[RoutineRecentRunSummary] = Field(default_factory=list)
    total_runs: int = 0
    total_cost: Decimal = Decimal("0")
    created_by: str | None = None
    archived_at: datetime | None = None
    archived_by: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None

    @model_validator(mode="after")
    def _populate_findings_acknowledged(self) -> RoutineResponse:
        if isinstance(self.state_watermark, dict):
            self.findings_acknowledged = bool(
                self.state_watermark.get("findings_acknowledged")
            )
        return self


class PreviewScheduleRequest(BaseModel):
    schedule_cron: str | None = Field(default=None, max_length=120)
    timezone: str = Field(default="UTC", max_length=64)
    count: int = Field(default=5, ge=1, le=10)


class PreviewScheduleResponse(BaseModel):
    valid: bool
    summary: str
    timezone: str
    next_runs_utc: list[datetime] = Field(default_factory=list)
    next_runs_local: list[str] = Field(default_factory=list)
    error: str | None = None


class TriggerRoutineRunRequest(BaseModel):
    inputs: dict[str, Any] = Field(default_factory=dict)
    ref_override: str | None = Field(default=None, max_length=160)

    @field_validator("ref_override")
    @classmethod
    def _check_ref_override(cls, v: str | None) -> str | None:
        return _validate_optional_routine_ref(v)


class RoutineRunResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    routine_id: str
    project_id: str | None = None
    trigger: RoutineTrigger
    triggered_by: str | None = None
    attempt: int = 1
    agent_id: str
    runtime: AgentRuntime
    model: str
    compute_backend_id: str | None = None
    inputs: dict[str, Any] = Field(default_factory=dict)
    ref: str | None = None
    status: RoutineRunStatus
    outcome: RoutineOutcome | None = None
    summary_markdown: str | None = None
    container_id: str | None = None
    input_tokens: int = 0
    output_tokens: int = 0
    cost: Decimal = Decimal("0")
    cost_enforcement: Literal["enforced", "estimated", "unpriced"] = "enforced"
    enforcement: Literal["enforced", "estimated", "unpriced"] = "enforced"
    enforcement_detail: str | None = None
    output: dict[str, Any] = Field(default_factory=dict)
    exit_code: int | None = None
    error: str | None = None
    log_path: str | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None
    cancelled_by: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None

    @model_validator(mode="after")
    def _populate_enforcement_from_output(self) -> RoutineRunResponse:
        if isinstance(self.output, dict):
            raw_enf = str(
                self.output.get("cost_enforcement")
                or self.output.get("budget_enforcement")
                or self.output.get("enforcement")
                or ""
            ).strip().lower()
            if raw_enf in ("enforced", "estimated", "unpriced"):
                resolved: Literal["enforced", "estimated", "unpriced"] = (
                    "estimated"
                    if raw_enf == "estimated"
                    else "unpriced"
                    if raw_enf == "unpriced"
                    else "enforced"
                )
                self.cost_enforcement = resolved
                self.enforcement = resolved
            elif str(self.output.get("auth_mode") or "").strip().lower() == "cli_oauth":
                self.cost_enforcement = "estimated"
                self.enforcement = "estimated"
            raw_detail = self.output.get("enforcement_detail")
            if (
                isinstance(raw_detail, str)
                and raw_detail.strip()
                and not self.enforcement_detail
            ):
                self.enforcement_detail = raw_detail.strip()
            if "_broker" in self.output or "_log_tail" in self.output:
                self.output = {
                    k: v
                    for k, v in self.output.items()
                    if k not in ("_broker", "_log_tail")
                }
        return self


class RoutineRunLogsResponse(BaseModel):
    run_id: str
    status: RoutineRunStatus
    log_tail: str = ""


RoutineArtifactPreviewKind = Literal[
    "html", "markdown", "json", "csv", "text", "image", "download"
]


class RoutineArtifactItem(BaseModel):
    name: str
    rel_path: str
    mime_type: str = "application/octet-stream"
    preview_kind: RoutineArtifactPreviewKind = "download"
    size_bytes: int = 0
    sha256: str = ""


class PromoteRoutineSeedRequest(BaseModel):
    project_id: str | None = None
    title: str = Field(min_length=2, max_length=200)
    description: str = Field(default="", max_length=10000)
    specification: str = Field(default="", max_length=50000)
    acceptance_criteria: list[str] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    fast_track: bool = False
    staged: bool | None = None
    finding_index: int | None = Field(default=None, ge=0, le=500)


class UpdateRoutineFindingStateRequest(BaseModel):
    ignored: bool = True


class AcknowledgeRoutineRunRequest(BaseModel):
    acknowledged: bool = True
    ignore_remaining: bool = False

