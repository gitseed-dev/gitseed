"""Runner bridge endpoints and context builder for RoutineRun container executions."""

from __future__ import annotations

import hashlib
import logging
import mimetypes
import re
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path, PurePosixPath
from typing import Any

import httpx
from gitseed_common.coerce import as_dict, as_list
from gitseed_common.enums import (
    ROUTINE_RUN_ACTIVE_STATUSES,
    ActivityType,
    ActorType,
    RoutineOutcome,
    RoutineRunStatus,
    RoutineWorkspaceMode,
)
from gitseed_common.schemas.routine import (
    RoutineArtifactItem,
    RoutineArtifactPreviewKind,
    RoutineRunResponse,
)
from gitseed_common.schemas.runner_output import (
    RoutineOutput,
    validate_routine_output_data,
)
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col

from gitseed_core.config import settings
from gitseed_core.models.agent import Agent
from gitseed_core.models.backend import Backend
from gitseed_core.models.project import Project, ProjectRepository
from gitseed_core.models.routine import Routine, RoutineRun
from gitseed_core.schemas.runner import (
    RunnerGatewayConfig,
    RunnerGitPushTokenResponse,
    RunnerMCPServerItem,
    RunnerPrepareCompleteRequest,
    RunnerPrepareCompleteResponse,
    RunnerRepositoryItem,
    RunnerSkillItem,
    RunnerSteeringRequest,
    RunnerSteeringResponse,
)
from gitseed_core.security import decrypt_secrets, verify_run_token, verify_scoped_run_token
from gitseed_core.services.activity import record
from gitseed_core.services.broker_common import (
    NATIVE_CLI_MODELS,
    append_cli_auth_rejection_notice,
    apply_refreshed_cli_auth_to_backend,
    collect_issued_runner_secrets,
    fetch_and_lock_routine_run,
    load_cli_auth_bundle,
    project_repo_full_names,
    record_routine_failure_or_enqueue_retry,
    resolve_cli_model,
    runner_skill_item,
    validate_http_url,
    validate_prepare_heads,
)
from gitseed_core.services.compute_runtime import stop_runner_agent_phase
from gitseed_core.services.errors import Conflict, Forbidden, Invalid, NotFound, Unauthorized
from gitseed_core.services.gateway import (
    compute_project_remaining_monthly_budget,
    create_routine_run_virtual_key,
    ensure_litellm_model_context_limits,
    estimate_model_usage_cost,
    finalize_routine_run_litellm_key,
    is_personal_mode_backend,
    is_unpriced_backend,
    merge_run_context_window,
    resolve_models_backend_for_routine_run,
)
from gitseed_core.services.git_auth import resolve_git_backend_token
from gitseed_core.services.git_merge import (
    _build_git_urls,
    resolve_agent_mcp_server_items,
)
from gitseed_core.services.git_pr_providers import ensure_provider_pull_request
from gitseed_core.services.queries import list_skills
from gitseed_core.services.webhooks import sanitize_sandbox_config_for_response

logger = logging.getLogger("uvicorn.error")

_TEMPLATE_VAR_RE = re.compile(r"\{\{\s*([a-zA-Z0-9_.-]+)\s*\}\}")


class RoutineRunnerContextResponse(BaseModel):
    run_id: str
    routine_id: str
    routine_name: str
    routine_slug: str
    workspace_mode: RoutineWorkspaceMode
    ref: str | None = None
    attempt: int
    timeout_minutes: int
    runtime: str
    model: str
    project_id: str | None = None
    project_slug: str = ""
    project_name: str = ""
    agent_id: str
    agent_handle: str
    agent_name: str
    agent_instructions: str
    prompt: str
    inputs: dict[str, Any] = Field(default_factory=dict)
    routine_context: dict[str, Any] = Field(default_factory=dict)
    skills: list[RunnerSkillItem] = Field(default_factory=list)
    repositories: list[RunnerRepositoryItem] = Field(default_factory=list)
    mcp_servers: list[RunnerMCPServerItem] = Field(default_factory=list)
    sandbox_config: dict[str, Any] = Field(default_factory=dict)
    gateway: RunnerGatewayConfig
    output_schema: dict[str, Any]


class RoutineRunnerFinalizeContextResponse(BaseModel):
    run_id: str
    routine_id: str
    routine_slug: str
    project_id: str
    project_slug: str
    routine_branch: str
    base_heads: dict[str, str] = Field(default_factory=dict)
    blocked_paths: list[str] = Field(default_factory=list)
    blocked_paths_action: str = "fail"
    max_file_bytes: int = 5 * 1024 * 1024
    max_diff_bytes: int = 20 * 1024 * 1024
    issued_secrets: list[str] = Field(default_factory=list)
    repositories: list[RunnerRepositoryItem] = Field(default_factory=list)
    output_schema: dict[str, Any] = Field(default_factory=dict)


class RoutineRunnerCompleteRequest(BaseModel):
    status: RoutineRunStatus
    exit_code: int = 0
    error: str | None = None
    input_tokens: int = 0
    output_tokens: int = 0
    context_tokens: int = 0
    peak_context_tokens: int = 0
    context_window_max: int = 0
    turn_count: int = 0
    routine_output: dict[str, Any] | None = None
    log_tail: str | None = None
    commit_sha: str | None = None
    branch_name: str | None = None
    pull_request_url: str | None = None
    updated_cli_auth_bundle: dict[str, str] | None = None
    model_usage: dict[str, dict[str, int]] | None = None


def render_routine_prompt(
    raw_prompt: str,
    *,
    now: datetime,
    project: Project | None,
    default_branch: str,
    inputs: dict[str, Any],
    watermark: dict[str, Any],
) -> str:
    """Substitute `{{date}}`, `{{last_successful_run_at}}`, `{{project.*}}`, and `{{inputs.*}}`."""
    lookup: dict[str, str] = {
        "date": now.strftime("%Y-%m-%d"),
        "datetime_utc": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "last_successful_run_at": str(
            watermark.get("last_successful_run_at") or "never"
        ),
        "project.slug": project.slug if project is not None else "",
        "project.name": project.name if project is not None else "",
        "default_branch": default_branch,
    }
    for k, v in (inputs or {}).items():
        lookup[f"inputs.{k}"] = str(v)
        if k not in lookup:
            lookup[k] = str(v)

    def _replace(match: re.Match[str]) -> str:
        key = match.group(1)
        return lookup.get(key, match.group(0))

    return _TEMPLATE_VAR_RE.sub(_replace, raw_prompt)


async def _resolve_routine_repositories(
    session: AsyncSession,
    project: Project | None,
    ref_override: str | None,
    *,
    include_clone_credentials: bool,
) -> list[RunnerRepositoryItem]:
    if project is None:
        return []
    repo_rows = list(
        (
            await session.execute(
                select(ProjectRepository)
                .where(col(ProjectRepository.project_id) == project.id)
                .order_by(
                    col(ProjectRepository.is_primary).desc(),
                    col(ProjectRepository.id).asc(),
                )
            )
        )
        .scalars()
        .all()
    )
    repos_by_backend: dict[str, list[ProjectRepository]] = {}
    for r in repo_rows:
        repos_by_backend.setdefault(r.backend_id, []).append(r)

    items: list[RunnerRepositoryItem] = []
    for bid, b_repos in repos_by_backend.items():
        git_backend = await session.get(Backend, bid)
        if git_backend is None or not git_backend.enabled:
            continue
        clone_token: str | None = None
        if include_clone_credentials:
            b_secrets = decrypt_secrets(git_backend.secrets_encrypted)
            clone_token = await resolve_git_backend_token(
                git_backend,
                b_secrets,
                repo_full_names=[r.full_name for r in b_repos],
                write_access=False,
            )
        for r in b_repos:
            eff_branch = (
                ref_override.strip()
                if (ref_override and ref_override.strip() and r.is_primary)
                else r.default_branch
            )
            clone_url, clean_url = _build_git_urls(
                git_backend, r.full_name, clone_token if include_clone_credentials else None
            )
            items.append(
                RunnerRepositoryItem(
                    id=r.id or 0,
                    backend_id=git_backend.id,
                    provider=git_backend.provider,
                    full_name=r.full_name,
                    default_branch=eff_branch,
                    is_primary=r.is_primary,
                    clone_url=clone_url if include_clone_credentials else clean_url,
                    clean_remote_url=clean_url,
                )
            )
    return items


async def _resolve_previous_routine_artifacts_and_history(
    session: AsyncSession,
    routine: Routine,
    current_run_id: str,
) -> tuple[str | None, str | None, list[dict[str, Any]], list[dict[str, Any]]]:
    """Return `(prev_artifacts_run_id, prev_artifacts_run_at, prev_artifacts, recent_runs)` for continuity."""
    recent_rows = list(
        (
            await session.execute(
                select(RoutineRun)
                .where(
                    col(RoutineRun.routine_id) == routine.id,
                    col(RoutineRun.id) != current_run_id,
                    col(RoutineRun.status) == RoutineRunStatus.SUCCEEDED,
                )
                .order_by(col(RoutineRun.created_at).desc())
                .limit(5)
            )
        )
        .scalars()
        .all()
    )
    recent_runs_summary: list[dict[str, Any]] = []
    prev_run_id: str | None = None
    prev_run_at: str | None = None
    prev_artifacts: list[dict[str, Any]] = []
    include_prev = bool(getattr(routine, "include_previous_artifacts", True))

    for prev_rr in recent_rows:
        if not isinstance(prev_rr, RoutineRun):
            continue
        p_out = as_dict(prev_rr.output)
        raw_arts = as_list(p_out.get("artifacts"))
        base_dir = (
            Path(settings.ARTIFACTS_DIR) / "routine-runs" / prev_rr.id
        ).resolve()
        verified_arts: list[dict[str, Any]] = []
        for art in raw_arts:
            if not isinstance(art, dict) or not art.get("rel_path"):
                continue
            rel = str(art["rel_path"])
            target = (base_dir / rel).resolve()
            if target.is_relative_to(base_dir) and target.is_file():
                verified_arts.append(dict(art))

        finished_iso = (
            prev_rr.finished_at.isoformat()
            if prev_rr.finished_at is not None
            else (
                prev_rr.created_at.isoformat()
                if prev_rr.created_at is not None
                else None
            )
        )
        recent_runs_summary.append(
            {
                "run_id": prev_rr.id,
                "finished_at": finished_iso,
                "outcome": str(prev_rr.outcome or ""),
                "summary_excerpt": str(prev_rr.summary_markdown or "").strip()[:300],
                "artifact_paths": [str(a["rel_path"]) for a in verified_arts],
            }
        )
        if include_prev and prev_run_id is None and verified_arts:
            prev_run_id = prev_rr.id
            prev_run_at = finished_iso
            prev_artifacts = verified_arts

    return prev_run_id, prev_run_at, prev_artifacts, recent_runs_summary


def _build_routine_gateway_config(
    *,
    rr: RoutineRun,
    models_backend: Backend,
    resolved_model: str,
    virtual_key: str,
) -> RunnerGatewayConfig:
    """Return the model gateway settings and credentials for the run."""
    m_secrets = decrypt_secrets(models_backend.secrets_encrypted)
    auth_mode = (
        "cli_oauth" if is_personal_mode_backend(models_backend) else "api_key"
    )
    cli_auth_bundle = load_cli_auth_bundle(
        m_secrets,
        runtime=str(rr.runtime),
        provider=models_backend.provider,
        label=f"routine run {rr.id}",
    )

    gw_base = settings.RUNNER_GATEWAY_URL.rstrip("/")
    gateway_cfg = RunnerGatewayConfig(
        base_url=gw_base,
        anthropic_base_url=gw_base.removesuffix("/v1"),
        api_key=virtual_key,
        model=resolved_model,
        provider=models_backend.provider,
        auth_mode=auth_mode,
        oauth_token=m_secrets.get("oauth_token") if auth_mode == "cli_oauth" else None,
        cli_auth_bundle=cli_auth_bundle if auth_mode == "cli_oauth" else {},
    )
    return gateway_cfg


async def _build_routine_context_payload(
    session: AsyncSession,
    *,
    rr: RoutineRun,
    routine: Routine,
    watermark: dict[str, Any],
) -> dict[str, list[dict[str, Any]] | bool | list[Any] | dict[str, Any] | Any | None | dict[Any, Any] | str]:
    """Return the run's inputs, watermark and history for the agent."""
    prev_art_run_id, prev_art_run_at, prev_artifacts, recent_runs = (
        await _resolve_previous_routine_artifacts_and_history(
            session, routine, rr.id
        )
    )
    include_prev_arts = bool(getattr(routine, "include_previous_artifacts", True))
    routine_ctx_payload = {
        "routine_id": routine.id,
        "routine_name": routine.name,
        "routine_slug": routine.slug,
        "routine_run_id": rr.id,
        "trigger": str(rr.trigger),
        "workspace_mode": str(routine.workspace_mode),
        "inputs": dict(rr.inputs or {}),
        "last_successful_run_at": watermark.get("last_successful_run_at"),
        "last_repo_heads": watermark.get("last_repo_heads") or {},
        "carryover_note": watermark.get("carryover_note"),
        "ignored_findings": list(watermark.get("ignored_findings") or []),
        "include_previous_artifacts": include_prev_arts,
        "previous_artifacts_run_id": prev_art_run_id,
        "previous_artifacts_run_at": prev_art_run_at,
        "previous_artifacts": prev_artifacts,
        "recent_runs": recent_runs,
    }
    return routine_ctx_payload


def _mark_context_issued(
    *,
    rr: RoutineRun,
    watermark: dict[str, Any],
    issued_secrets_list: list[str],
) -> None:
    """Note on the run that its single-use context and secrets were handed out."""
    rr_out = dict(rr.output or {})
    rr_broker = (
        dict(rr_out["_broker"])
        if isinstance(rr_out.get("_broker"), dict)
        else {}
    )
    rr_broker["routine_context_used"] = True
    rr_broker["issued_secrets"] = issued_secrets_list
    rr_out["_broker"] = rr_broker
    raw_used_carryover = watermark.get("carryover_note")
    if isinstance(raw_used_carryover, str) and raw_used_carryover.strip():
        rr_out["used_carryover"] = {
            "note": raw_used_carryover.strip()[:2000],
            "from_run_at": watermark.get("carryover_updated_at")
            or watermark.get("last_successful_run_at"),
            "from_run_id": watermark.get("carryover_run_id"),
        }
    rr.output = rr_out


async def get_routine_runner_context(
    session: AsyncSession, raw_token: str | None
) -> RoutineRunnerContextResponse:
    """Build execution context for a RoutineRun (`routine_prepare` or `no_repo` `routine_agent`)."""
    if not raw_token:
        raise Unauthorized("Missing routine run token")
    verified = verify_scoped_run_token(raw_token)
    if verified is None or verified[1] not in ("routine_prepare", "routine_agent"):
        raise Unauthorized("Invalid or expired routine run token")
    run_id, token_scope = verified

    rr = await fetch_and_lock_routine_run(session, run_id)
    if rr is None:
        raise NotFound("Routine run not found")
    routine = await session.get(Routine, rr.routine_id)
    if routine is None:
        raise NotFound("Routine not found")
    if (
        routine.workspace_mode != RoutineWorkspaceMode.NO_REPO
        and token_scope != "routine_prepare"
    ):
        raise Forbidden(
            "Repository-backed routine context requires 'routine_prepare' token scope"
        )
    existing_out = dict(rr.output or {})
    existing_broker = (
        dict(existing_out["_broker"])
        if isinstance(existing_out.get("_broker"), dict)
        else {}
    )
    if existing_broker.get("routine_context_used"):
        raise Forbidden("Routine execution context has already been fetched for this run")
    project = (
        await session.get(Project, routine.project_id)
        if routine.project_id is not None
        else None
    )
    agent = await session.get(Agent, rr.agent_id)
    if agent is None:
        raise NotFound("Agent not found")

    if rr.status in (
        RoutineRunStatus.CANCELLED,
        RoutineRunStatus.FAILED,
        RoutineRunStatus.SUCCEEDED,
        RoutineRunStatus.TIMED_OUT,
    ):
        raise Conflict(f"Routine run is already in terminal state '{rr.status}'")

    now = datetime.now(UTC)
    was_running = rr.status == RoutineRunStatus.RUNNING
    rr.status = RoutineRunStatus.RUNNING
    if rr.started_at is None:
        rr.started_at = now
    rr.updated_at = now

    # Resolve Inference backend & virtual key
    requested_cli_model = (rr.model or "default").strip()
    models_backend, resolved_model = await resolve_models_backend_for_routine_run(
        session, rr, routine, project
    )
    runtime_str = str(rr.runtime or "opencode").strip().lower()
    cli_model = resolve_cli_model(
        runtime=runtime_str,
        requested_model=requested_cli_model,
        resolved_model=resolved_model,
        provider=models_backend.provider,
        personal_mode=is_personal_mode_backend(models_backend),
        native_models=NATIVE_CLI_MODELS | {"auto"},
    )
    if rr.model != cli_model:
        rr.model = cli_model
    proj_rem = (
        await compute_project_remaining_monthly_budget(session, project)
        if project is not None
        else None
    )
    if proj_rem is not None and proj_rem <= Decimal("0"):
        raise Forbidden("Project monthly budget is exhausted")

    cap_candidates = [
        c for c in (routine.max_cost_per_run, proj_rem) if c is not None
    ]
    effective_budget = min(cap_candidates) if cap_candidates else None
    ttl_seconds = max(3600, routine.timeout_minutes * 60 + 600)
    virtual_key = await create_routine_run_virtual_key(
        routine_run=rr,
        routine=routine,
        project=project,
        backend=models_backend,
        resolved_model=resolved_model,
        remaining_budget=effective_budget,
        ttl_seconds=ttl_seconds,
    )

    gateway_cfg = _build_routine_gateway_config(
        rr=rr,
        models_backend=models_backend,
        resolved_model=resolved_model,
        virtual_key=virtual_key,
    )

    # Resolve Skills (Agent skills + Routine additional_skills)
    wanted_skills: list[str] = []
    for s_ref in [*(agent.skills or []), *(routine.additional_skills or [])]:
        cs = str(s_ref).strip()
        if cs and cs not in wanted_skills:
            wanted_skills.append(cs)
    skill_items = [
        runner_skill_item(sk) for sk in await list_skills(session, wanted_skills)
    ]

    # Resolve MCP servers (honoring agent.tools + routine.additional_tools + gitseed_mcp_mode)
    mcp_items = await resolve_agent_mcp_server_items(
        session,
        project=project,
        agent_id=agent.id,
        additional_tools=list(routine.additional_tools or []),
        gitseed_mcp_mode=str(routine.gitseed_mcp_mode),
        seed_start_mode=str(routine.seed_start_mode),
        max_seeds_per_run=routine.max_seeds_per_run,
        routine_id=routine.id,
        routine_run_id=rr.id,
        ttl_seconds=ttl_seconds,
    )

    # Resolve repositories (never include clone tokens on untrusted `routine_agent` scope!)
    include_repos = routine.workspace_mode != RoutineWorkspaceMode.NO_REPO
    repos = (
        await _resolve_routine_repositories(
            session,
            project,
            rr.ref or routine.ref,
            include_clone_credentials=(token_scope == "routine_prepare"),
        )
        if include_repos
        else []
    )
    primary_branch = (
        next((r.default_branch for r in repos if r.is_primary), None)
        or (repos[0].default_branch if repos else "main")
    )

    watermark = dict(routine.state_watermark or {})
    rendered_prompt = render_routine_prompt(
        routine.prompt,
        now=now,
        project=project,
        default_branch=primary_branch,
        inputs=dict(rr.inputs or {}),
        watermark=watermark,
    )
    routine_ctx_payload = await _build_routine_context_payload(
        session,
        rr=rr,
        routine=routine,
        watermark=watermark,
    )

    issued_secrets_list = collect_issued_runner_secrets(
        virtual_key=virtual_key,
        oauth_token=gateway_cfg.oauth_token,
        cli_auth_bundle=gateway_cfg.cli_auth_bundle,
        mcp_servers=mcp_items,
    )
    _mark_context_issued(
        rr=rr,
        watermark=watermark,
        issued_secrets_list=issued_secrets_list,
    )

    if not was_running:
        record(
            session,
            type=ActivityType.ROUTINE_RUN_STARTED,
            actor_type=ActorType.AGENT,
            actor_id=agent.id,
            project_id=routine.project_id,
            data={
                "routine_id": routine.id,
                "routine_name": routine.name,
                "routine_run_id": rr.id,
                "trigger": str(rr.trigger),
            },
        )
    await session.commit()

    sbx_cfg = (
        sanitize_sandbox_config_for_response(project.sandbox_config)
        if project is not None
        else {}
    )
    return RoutineRunnerContextResponse(
        run_id=rr.id,
        routine_id=routine.id,
        routine_name=routine.name,
        routine_slug=routine.slug,
        workspace_mode=routine.workspace_mode,
        ref=rr.ref or routine.ref or primary_branch,
        attempt=rr.attempt,
        timeout_minutes=routine.timeout_minutes,
        runtime=str(rr.runtime),
        model=cli_model,
        project_id=project.id if project is not None else None,
        project_slug=project.slug if project is not None else "",
        project_name=project.name if project is not None else "",
        agent_id=agent.id,
        agent_handle=agent.handle,
        agent_name=agent.name,
        agent_instructions=agent.instructions or "",
        prompt=rendered_prompt,
        inputs=dict(rr.inputs or {}),
        routine_context=routine_ctx_payload,
        skills=skill_items,
        repositories=repos,
        mcp_servers=mcp_items,
        sandbox_config=sbx_cfg,
        gateway=gateway_cfg,
        output_schema=RoutineOutput.model_json_schema(),
    )


async def complete_routine_prepare(
    session: AsyncSession,
    raw_token: str | None,
    payload: RunnerPrepareCompleteRequest,
) -> RunnerPrepareCompleteResponse:
    """Record trusted repository base SHAs prepared for a RoutineRun."""
    run_id = verify_run_token(raw_token or "", required_scope="routine_prepare")
    if not run_id:
        raise Unauthorized("Invalid or expired routine prepare token")
    rr = await fetch_and_lock_routine_run(session, run_id)
    if rr is None:
        raise NotFound("Routine run not found")
    if rr.status not in ROUTINE_RUN_ACTIVE_STATUSES:
        raise Conflict("Routine run is no longer active")
    out = dict(rr.output or {})
    broker = dict(out.get("_broker") or {})
    if broker.get("prepare_complete_used"):
        raise Forbidden(
            "Routine prepare completion has already been recorded for this run"
        )
    routine = await session.get(Routine, rr.routine_id)
    repo_names = (
        await project_repo_full_names(session, routine.project_id)
        if routine is not None and routine.project_id is not None
        else []
    )
    clean_base_heads = validate_prepare_heads(
        payload.base_heads,
        field="base_heads",
        repo_names=repo_names,
        allow_empty=False,
    )
    broker["prepare_complete_used"] = True
    broker["base_heads"] = clean_base_heads
    if payload.error:
        broker["prepare_error"] = payload.error
    out["_broker"] = broker
    rr.output = out
    rr.updated_at = datetime.now(UTC)
    await session.commit()
    return RunnerPrepareCompleteResponse(
        ok=True, run_id=rr.id, base_heads=clean_base_heads
    )


async def poll_routine_heartbeat(
    session: AsyncSession,
    raw_token: str | None,
    payload: RunnerSteeringRequest,
) -> RunnerSteeringResponse:
    """Update live log_tail/token telemetry on a RoutineRun and report cancellation."""
    run_id = verify_run_token(raw_token or "", required_scope="routine_agent")
    if not run_id:
        raise Unauthorized("Invalid or expired routine agent token")
    rr = await fetch_and_lock_routine_run(session, run_id)
    if rr is None:
        return RunnerSteeringResponse(should_abort=True, abort_reason="Routine run deleted")
    if rr.status not in ROUTINE_RUN_ACTIVE_STATUSES:
        return RunnerSteeringResponse(
            should_abort=True,
            abort_reason=f"Routine run is {rr.status}",
        )

    dirty = False
    out = dict(rr.output or {})
    if payload.log_tail:
        out["_log_tail"] = payload.log_tail[-64000:]
        dirty = True
    if payload.input_tokens and payload.input_tokens > (rr.input_tokens or 0):
        rr.input_tokens = payload.input_tokens
        dirty = True
    if payload.output_tokens and payload.output_tokens > (rr.output_tokens or 0):
        rr.output_tokens = payload.output_tokens
        dirty = True
    if payload.context_tokens and payload.context_tokens > 0:
        if not payload.context_window_max:
            await ensure_litellm_model_context_limits()
        out = merge_run_context_window(
            out,
            used_tokens=payload.context_tokens,
            peak_tokens=payload.peak_context_tokens or payload.context_tokens,
            turns=payload.turn_count or 0,
            model=rr.model,
            runtime=str(rr.runtime),
            reported_max_tokens=payload.context_window_max,
        )
        dirty = True
    if dirty:
        rr.output = out
        rr.updated_at = datetime.now(UTC)
        await session.commit()

    return RunnerSteeringResponse(should_abort=False, steering_comments=[])


async def get_routine_finalize_context(
    session: AsyncSession, raw_token: str | None
) -> RoutineRunnerFinalizeContextResponse:
    """Return trusted finalize context for `branch_pr` RoutineRuns."""
    run_id = verify_run_token(raw_token or "", required_scope="routine_finalize")
    if not run_id:
        raise Unauthorized("Invalid or expired routine finalize token")
    rr = await session.get(RoutineRun, run_id)
    if rr is None:
        raise NotFound("Routine run not found")
    routine = await session.get(Routine, rr.routine_id)
    if routine is None or routine.project_id is None:
        raise NotFound("Routine or project not found")
    if routine.workspace_mode != RoutineWorkspaceMode.BRANCH_PR:
        raise Forbidden("Finalize phase is only permitted for branch_pr routines")
    project = await session.get(Project, routine.project_id)
    if project is None:
        raise NotFound("Project not found")

    if rr.compute_backend_id:
        compute_b = await session.get(Backend, rr.compute_backend_id)
        if compute_b is not None:
            try:
                await stop_runner_agent_phase(compute_b, rr.id, rr.container_id)
            except RuntimeError as exc:
                raise Conflict(str(exc)) from exc

    broker = as_dict(as_dict(rr.output).get("_broker"))
    sbx_cfg = as_dict(project.sandbox_config)
    blocked_paths = [
        str(p).strip()
        for p in (sbx_cfg.get("blocked_paths") or [])
        if str(p).strip()
    ]
    repos = await _resolve_routine_repositories(
        session, project, rr.ref or routine.ref, include_clone_credentials=False
    )
    short_run = rr.id.removeprefix("rrn_")[:8]
    routine_branch = f"gitseed/{project.slug}/routine-{routine.slug}-{short_run}"
    issued_secrets = [
        s for s in as_list(broker.get("issued_secrets")) if isinstance(s, str) and s
    ]

    return RoutineRunnerFinalizeContextResponse(
        run_id=rr.id,
        routine_id=routine.id,
        routine_slug=routine.slug,
        project_id=project.id,
        project_slug=project.slug,
        routine_branch=routine_branch,
        base_heads=dict(broker.get("base_heads") or {}),
        blocked_paths=blocked_paths,
        blocked_paths_action=settings.RUNNER_BLOCKED_PATHS_ACTION,
        max_file_bytes=settings.RUNNER_MAX_FILE_BYTES,
        max_diff_bytes=settings.RUNNER_MAX_DIFF_BYTES,
        issued_secrets=issued_secrets,
        repositories=repos,
        output_schema=RoutineOutput.model_json_schema(),
    )


async def issue_routine_git_push_token(
    session: AsyncSession,
    raw_token: str | None,
    *,
    repository_full_name: str,
) -> RunnerGitPushTokenResponse:
    """Issue a single-use Git push credential exclusively to `routine_finalize` on `branch_pr` routines."""
    run_id = verify_run_token(raw_token or "", required_scope="routine_finalize")
    if not run_id:
        raise Unauthorized("Invalid or expired routine finalize token")
    rr = await fetch_and_lock_routine_run(session, run_id)
    if rr is None:
        raise NotFound("Routine run not found")
    if rr.status not in ROUTINE_RUN_ACTIVE_STATUSES:
        raise Conflict("Routine run is no longer active")
    routine = await session.get(Routine, rr.routine_id)
    if (
        routine is None
        or routine.project_id is None
        or routine.workspace_mode != RoutineWorkspaceMode.BRANCH_PR
    ):
        raise Forbidden("Git push credentials are not permitted for this routine")

    repo_row = (
        await session.execute(
            select(ProjectRepository).where(
                col(ProjectRepository.project_id) == routine.project_id,
                col(ProjectRepository.full_name) == repository_full_name.strip(),
            )
        )
    ).scalar_one_or_none()
    if repo_row is None:
        raise NotFound(f"Repository '{repository_full_name}' is not attached to this project")
    git_backend = await session.get(Backend, repo_row.backend_id)
    if git_backend is None or not git_backend.enabled:
        raise Invalid("Git backend is disabled or missing")

    out = dict(rr.output or {})
    broker = dict(out.get("_broker") or {})
    issued_repos = list(broker.get("issued_push_repos") or [])
    if repo_row.full_name in issued_repos:
        raise Conflict(
            f"Git push credential already issued for '{repo_row.full_name}' in this routine run"
        )
    issued_repos.append(repo_row.full_name)
    broker["issued_push_repos"] = issued_repos

    b_secrets = decrypt_secrets(git_backend.secrets_encrypted)
    write_tok = await resolve_git_backend_token(
        git_backend,
        b_secrets,
        repo_full_names=[repo_row.full_name],
        write_access=True,
    )
    if write_tok and len(write_tok) >= 8:
        cur_issued = [
            str(s)
            for s in (broker.get("issued_secrets") or [])
            if isinstance(s, str) and s
        ]
        if write_tok not in cur_issued:
            cur_issued.append(write_tok)
        broker["issued_secrets"] = cur_issued

    out["_broker"] = broker
    rr.output = out
    rr.updated_at = datetime.now(UTC)
    await session.commit()

    push_url, clean_url = _build_git_urls(git_backend, repo_row.full_name, None)
    provider_low = (git_backend.provider or "").strip().lower()
    effective_push_token = write_tok
    if provider_low == "gitlab":
        username = "oauth2"
    elif provider_low == "bitbucket":
        if write_tok and ":" in write_tok:
            username, effective_push_token = write_tok.split(":", 1)
        else:
            username = "x-token-auth"
    else:
        username = "x-access-token"
    return RunnerGitPushTokenResponse(
        repository_full_name=repo_row.full_name,
        push_url=push_url,
        clean_remote_url=clean_url,
        username=username,
        push_token=effective_push_token,
    )


async def _maybe_create_routine_pull_request(
    session: AsyncSession,
    *,
    rr: RoutineRun,
    routine: Routine,
    project: Project,
    branch_name: str,
) -> str | None:
    """Open or retrieve a Pull Request / Merge Request on the primary cloud repository for `branch_pr`."""
    try:
        repo_res = await session.execute(
            select(ProjectRepository)
            .where(col(ProjectRepository.project_id) == project.id)
            .order_by(
                col(ProjectRepository.is_primary).desc(),
                col(ProjectRepository.id).asc(),
            )
            .limit(1)
        )
        scalars_fn = getattr(repo_res, "scalars", None)
        primary_repo = scalars_fn().first() if callable(scalars_fn) else None
        if not isinstance(primary_repo, ProjectRepository):
            return None

        git_backend = await session.get(Backend, primary_repo.backend_id)
        if git_backend is None or not git_backend.enabled:
            return None
        provider = str(git_backend.provider or "").strip().lower()
        if provider not in (
            "github",
            "github-enterprise",
            "github-app",
            "gitlab",
            "bitbucket",
        ):
            return None

        b_secrets = decrypt_secrets(git_backend.secrets_encrypted)
        write_tok = await resolve_git_backend_token(
            git_backend,
            b_secrets,
            repo_full_names=[primary_repo.full_name],
            write_access=True,
        )
        if not write_tok:
            return None

        base_branch = (
            (rr.ref or routine.ref or primary_repo.default_branch or "main").strip()
            or "main"
        )
        pr_title = f"chore(routine): {routine.name} ({rr.id})"
        pr_body = rr.summary_markdown or ""

        async with httpx.AsyncClient(timeout=15.0, follow_redirects=True) as client:
            return await ensure_provider_pull_request(
                client,
                provider=provider,
                backend=git_backend,
                repo=primary_repo,
                token=write_tok,
                seed_branch=branch_name,
                default_branch=base_branch,
                pr_title=pr_title,
                pr_body=pr_body,
            )
    except Exception as exc:
        logger.warning(
            "Routine Pull Request creation skipped for routine_run %s: %s",
            rr.id,
            exc,
        )
        return None


async def complete_routine_execution(
    session: AsyncSession,
    raw_token: str | None,
    payload: RoutineRunnerCompleteRequest,
) -> RoutineRunResponse:
    """Validate RoutineOutput, finalize spend, update Routine watermark & circuit breaker."""
    verified = verify_scoped_run_token(raw_token or "")
    if verified is None or verified[1] not in ("routine_agent", "routine_finalize"):
        raise Unauthorized("Invalid or expired routine run token")
    run_id, token_scope = verified

    rr = await fetch_and_lock_routine_run(session, run_id)
    if rr is None:
        raise NotFound("Routine run not found")
    routine = await session.get(Routine, rr.routine_id)
    if routine is None:
        raise NotFound("Routine not found")
    project = (
        await session.get(Project, routine.project_id)
        if routine.project_id is not None
        else None
    )

    if rr.status not in ROUTINE_RUN_ACTIVE_STATUSES:
        return RoutineRunResponse.model_validate(rr)

    out = dict(rr.output or {})
    broker = dict(out["_broker"]) if isinstance(out.get("_broker"), dict) else {}
    if (
        routine.workspace_mode == RoutineWorkspaceMode.BRANCH_PR
        and token_scope != "routine_finalize"
    ):
        if payload.status != RoutineRunStatus.FAILED or bool(broker.get("base_heads")):
            raise Forbidden(
                "Branch/PR routine completion requires 'routine_finalize' token scope"
            )

    now = datetime.now(UTC)
    if payload.updated_cli_auth_bundle and settings.GITSEED_ALLOW_PERSONAL_CLI_OAUTH:
        try:
            models_backend, _ = await resolve_models_backend_for_routine_run(
                session, rr, routine, project, allow_disabled=True
            )
            bound_bid = str(out.get("models_backend_id") or "").strip()
            if (
                models_backend is not None
                and is_personal_mode_backend(models_backend)
                and (not bound_bid or str(models_backend.id) == bound_bid)
            ):
                apply_refreshed_cli_auth_to_backend(
                    payload.updated_cli_auth_bundle,
                    runtime=str(rr.runtime or ""),
                    models_backend=models_backend,
                    broker_state=broker,
                    now=now,
                )
                out["_broker"] = broker
        except Invalid as exc:
            # The credentials are refused, but the run's own result must still be recorded.
            logger.warning(
                "Refreshed CLI sign-in rejected for routine_run %s: %s", rr.id, exc.message
            )
            payload = payload.model_copy(
                update={
                    "log_tail": append_cli_auth_rejection_notice(
                        payload.log_tail or out.get("_log_tail"), exc
                    )
                }
            )
        except Exception as exc:
            logger.debug(
                "Skipping CLI auth bundle refresh on routine completion: %s", exc
            )

    if payload.input_tokens > (rr.input_tokens or 0):
        rr.input_tokens = payload.input_tokens
    if payload.output_tokens > (rr.output_tokens or 0):
        rr.output_tokens = payload.output_tokens

    if payload.log_tail:
        out["_log_tail"] = payload.log_tail[-64000:]
    if payload.context_tokens > 0:
        if not payload.context_window_max:
            await ensure_litellm_model_context_limits()
        out = merge_run_context_window(
            out,
            used_tokens=payload.context_tokens,
            peak_tokens=payload.peak_context_tokens or payload.context_tokens,
            turns=payload.turn_count,
            model=rr.model,
            runtime=str(rr.runtime),
            reported_max_tokens=payload.context_window_max,
        )

    validated_out: dict[str, Any] | None = None
    validation_err: str | None = None
    if payload.status == RoutineRunStatus.SUCCEEDED and payload.routine_output is not None:
        sanitized_routine_output: Any = (
            {
                k: v
                for k, v in payload.routine_output.items()
                if k not in ("branch_name", "commit_sha", "pull_request_url")
            }
            if isinstance(payload.routine_output, dict)
            else payload.routine_output
        )
        try:
            validated_out = validate_routine_output_data(sanitized_routine_output)
        except Exception as exc:
            validation_err = f"Invalid RoutineOutput JSON: {exc}"

    is_trusted_branch_pr_finalize = (
        token_scope == "routine_finalize"
        and routine.workspace_mode == RoutineWorkspaceMode.BRANCH_PR
    )

    if payload.status == RoutineRunStatus.SUCCEEDED and validated_out is not None:
        rr.status = RoutineRunStatus.SUCCEEDED
        rr.exit_code = 0
        rr.error = None
        rr.outcome = RoutineOutcome(validated_out["outcome"])
        rr.summary_markdown = str(validated_out["summary_markdown"])
        # Never copy VCS fields (`branch_name`, `commit_sha`, `pull_request_url`) from untrusted `output.json`
        for k in ("findings", "proposed_seeds", "carryover_note"):
            if validated_out.get(k) is not None:
                out[k] = validated_out[k]
        if is_trusted_branch_pr_finalize:
            if payload.commit_sha and payload.commit_sha.strip():
                out["commit_sha"] = payload.commit_sha.strip()
                if rr.outcome == RoutineOutcome.NOMINAL:
                    rr.outcome = RoutineOutcome.ACTION_TAKEN
            if payload.branch_name and payload.branch_name.strip():
                out["branch_name"] = payload.branch_name.strip()
            if payload.pull_request_url and payload.pull_request_url.strip():
                out["pull_request_url"] = validate_http_url(
                    payload.pull_request_url, field="pull_request_url"
                )
            if (
                out.get("branch_name")
                and out.get("commit_sha")
                and not out.get("pull_request_url")
                and project is not None
            ):
                created_pr_url = await _maybe_create_routine_pull_request(
                    session,
                    rr=rr,
                    routine=routine,
                    project=project,
                    branch_name=str(out["branch_name"]),
                )
                if created_pr_url:
                    out["pull_request_url"] = created_pr_url
    else:
        rr.status = RoutineRunStatus.FAILED
        rr.exit_code = payload.exit_code or 1
        rr.error = payload.error or validation_err or "Routine execution failed"

    if isinstance(out.get("_broker"), dict):
        cleaned_broker = dict(out["_broker"])
        cleaned_broker.pop("issued_secrets", None)
        out["_broker"] = cleaned_broker
    rr.output = out
    if rr.started_at is None:
        rr.started_at = now
    rr.finished_at = now
    rr.updated_at = now

    await finalize_routine_run_litellm_key(
        session, rr, routine, project, delete_key=True
    )
    # Estimate fallback cost for CLI OAuth / unpriced local runs when LiteLLM spend is 0
    if (rr.cost or Decimal("0")) <= Decimal("0") and (
        (rr.input_tokens or 0) > 0 or (rr.output_tokens or 0) > 0
    ):
        try:
            mb, _ = await resolve_models_backend_for_routine_run(
                session, rr, routine, project, allow_disabled=True
            )
            if rr.status == RoutineRunStatus.SUCCEEDED and not is_unpriced_backend(
                mb, rr.model
            ):
                est = estimate_model_usage_cost(
                    payload.model_usage,
                    fallback_model=rr.model,
                    input_tokens=rr.input_tokens or 0,
                    output_tokens=rr.output_tokens or 0,
                    backend=mb,
                )
                if est > Decimal("0"):
                    rr.cost = est.quantize(Decimal("0.0001"))
                    if is_personal_mode_backend(mb) or str(out.get("auth_mode") or "").lower() == "cli_oauth":
                        updated_out = dict(rr.output or {})
                        updated_out.setdefault("cost_enforcement", "estimated")
                        rr.output = updated_out
        except Exception as err:
            logger.warning(
                "Could not estimate cost for routine run %s: %s", rr.id, type(err).__name__
            )

    routine.last_run_at = now
    routine.last_run_status = rr.status
    routine.last_outcome = rr.outcome
    routine.updated_at = now

    if rr.status == RoutineRunStatus.SUCCEEDED:
        routine.consecutive_failures = 0
        wm = dict(routine.state_watermark or {})
        wm["last_successful_run_at"] = now.isoformat()
        wm["findings_acknowledged"] = False
        wm.pop("acknowledged_run_id", None)
        cur_broker = as_dict(out.get("_broker"))
        if isinstance(cur_broker.get("base_heads"), dict) and cur_broker["base_heads"]:
            wm["last_repo_heads"] = dict(cur_broker["base_heads"])
        if validated_out and validated_out.get("carryover_note"):
            wm["carryover_note"] = str(validated_out["carryover_note"])[:2000]
            wm["carryover_updated_at"] = now.isoformat()
            wm["carryover_run_id"] = rr.id
        routine.state_watermark = wm

        record(
            session,
            type=ActivityType.ROUTINE_RUN_SUCCEEDED,
            actor_type=ActorType.AGENT,
            actor_id=rr.agent_id,
            project_id=routine.project_id,
            data={
                "routine_id": routine.id,
                "routine_name": routine.name,
                "routine_run_id": rr.id,
                "outcome": str(rr.outcome or RoutineOutcome.NOMINAL.value),
                "findings_count": len(out.get("findings") or []),
            },
        )
    else:
        record_routine_failure_or_enqueue_retry(
            session, routine, rr, now, timed_out=False
        )

    await session.commit()
    await session.refresh(rr)
    return RoutineRunResponse.model_validate(rr)


MAX_ROUTINE_ARTIFACTS = 20
MAX_SINGLE_ROUTINE_ARTIFACT_BYTES = 10 * 1024 * 1024
MAX_TOTAL_ROUTINE_ARTIFACT_BYTES = 25 * 1024 * 1024

_TEXT_EXTENSIONS = frozenset(
    {
        ".txt",
        ".log",
        ".yaml",
        ".yml",
        ".toml",
        ".xml",
        ".sql",
        ".py",
        ".ts",
        ".tsx",
        ".js",
        ".jsx",
        ".sh",
        ".diff",
        ".patch",
    }
)


def classify_routine_artifact(
    rel_path: str,
) -> tuple[str, RoutineArtifactPreviewKind]:
    """Infer safe MIME type and UI preview kind from a routine artifact filename."""
    suffix = PurePosixPath(rel_path.lower()).suffix
    if suffix in (".html", ".htm"):
        return "text/html; charset=utf-8", "html"
    if suffix in (".md", ".markdown"):
        return "text/markdown; charset=utf-8", "markdown"
    if suffix in (".json", ".jsonl"):
        return "application/json; charset=utf-8", "json"
    if suffix in (".csv", ".tsv"):
        return "text/csv; charset=utf-8", "csv"
    if suffix in _TEXT_EXTENSIONS:
        return "text/plain; charset=utf-8", "text"
    if suffix == ".png":
        return "image/png", "image"
    if suffix in (".jpg", ".jpeg"):
        return "image/jpeg", "image"
    if suffix == ".webp":
        return "image/webp", "image"
    if suffix == ".gif":
        return "image/gif", "image"
    if suffix == ".svg":
        return "image/svg+xml", "image"
    if suffix == ".pdf":
        return "application/pdf", "download"
    guessed, _ = mimetypes.guess_type(rel_path)
    return (guessed or "application/octet-stream"), "download"


def normalize_routine_artifact_rel_path(raw_path: str) -> str:
    """Validate and normalize a relative artifact path inside `.gitseed/artifacts`."""
    cleaned = raw_path.replace("\\", "/").strip().lstrip("/")
    if not cleaned or len(cleaned) > 240:
        raise Invalid("Invalid routine artifact path")
    pure = PurePosixPath(cleaned)
    parts = pure.parts
    if not parts or any(
        p in ("", ".", "..") or p.startswith(".") for p in parts
    ):
        raise Invalid("Artifact path must be a clean relative path without '..' or hidden segments")
    return pure.as_posix()


async def store_routine_runner_artifact(
    session: AsyncSession,
    raw_token: str | None,
    *,
    rel_path: str,
    data: bytes,
) -> RoutineArtifactItem:
    """Persist an output artifact uploaded by `routine_agent` or `routine_finalize`."""
    run_id = verify_run_token(
        raw_token or "", required_scope=("routine_agent", "routine_finalize")
    )
    if not run_id:
        raise Unauthorized("Invalid or expired routine run token")

    rr = await fetch_and_lock_routine_run(session, run_id)
    if rr is None:
        raise NotFound("Routine run not found")
    if rr.status not in ROUTINE_RUN_ACTIVE_STATUSES:
        raise Conflict("Routine run is no longer active")

    clean_rel = normalize_routine_artifact_rel_path(rel_path)
    size_bytes = len(data)
    if size_bytes <= 0:
        raise Invalid("Routine artifact file cannot be empty")
    if size_bytes > MAX_SINGLE_ROUTINE_ARTIFACT_BYTES:
        raise Invalid(
            f"Artifact '{clean_rel}' exceeds maximum file size ({MAX_SINGLE_ROUTINE_ARTIFACT_BYTES // (1024 * 1024)} MiB)"
        )

    out = dict(rr.output or {})
    existing_raw = as_list(out.get("artifacts"))
    kept: list[dict[str, Any]] = [
        dict(a)
        for a in existing_raw
        if isinstance(a, dict) and a.get("rel_path") != clean_rel
    ]
    if len(kept) >= MAX_ROUTINE_ARTIFACTS:
        raise Invalid(f"Maximum of {MAX_ROUTINE_ARTIFACTS} artifacts per routine run exceeded")

    existing_bytes = sum(int(a.get("size_bytes") or 0) for a in kept)
    if existing_bytes + size_bytes > MAX_TOTAL_ROUTINE_ARTIFACT_BYTES:
        raise Invalid(
            f"Total routine artifact size exceeds {MAX_TOTAL_ROUTINE_ARTIFACT_BYTES // (1024 * 1024)} MiB cap"
        )

    base_dir = (Path(settings.ARTIFACTS_DIR) / "routine-runs" / rr.id).resolve()
    dest = (base_dir / clean_rel).resolve()
    if not dest.is_relative_to(base_dir):
        raise Invalid("Artifact path escapes routine artifact root")
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(data)

    mime_type, preview_kind = classify_routine_artifact(clean_rel)
    digest = hashlib.sha256(data).hexdigest()
    item = RoutineArtifactItem(
        name=PurePosixPath(clean_rel).name,
        rel_path=clean_rel,
        mime_type=mime_type,
        preview_kind=preview_kind,
        size_bytes=size_bytes,
        sha256=digest,
    )
    kept.append(item.model_dump(mode="json"))
    out["artifacts"] = kept
    rr.output = out
    rr.updated_at = datetime.now(UTC)
    await session.commit()
    return item


async def list_routine_runner_previous_artifacts(
    session: AsyncSession,
    raw_token: str | None,
) -> list[RoutineArtifactItem]:
    """List previous-run artifact metadata for an active RoutineRun (`routine_prepare` or `routine_agent`)."""
    run_id = verify_run_token(
        raw_token or "", required_scope=("routine_prepare", "routine_agent")
    )
    if not run_id:
        raise Unauthorized("Invalid or expired routine run token")
    rr = await session.get(RoutineRun, run_id)
    if rr is None:
        raise NotFound("Routine run not found")
    if rr.status not in ROUTINE_RUN_ACTIVE_STATUSES:
        raise Conflict("Routine run is no longer active")
    routine = await session.get(Routine, rr.routine_id)
    if routine is None or not bool(
        getattr(routine, "include_previous_artifacts", True)
    ):
        return []
    _, _, prev_artifacts, _ = (
        await _resolve_previous_routine_artifacts_and_history(
            session, routine, rr.id
        )
    )
    return [RoutineArtifactItem.model_validate(a) for a in prev_artifacts]


async def resolve_routine_runner_previous_artifact(
    session: AsyncSession,
    raw_token: str | None,
    artifact_path: str,
) -> tuple[Path, str, str]:
    """Resolve a previous-run artifact file for an active RoutineRun (`routine_prepare` or `routine_agent`)."""
    run_id = verify_run_token(
        raw_token or "", required_scope=("routine_prepare", "routine_agent")
    )
    if not run_id:
        raise Unauthorized("Invalid or expired routine run token")
    rr = await session.get(RoutineRun, run_id)
    if rr is None:
        raise NotFound("Routine run not found")
    if rr.status not in ROUTINE_RUN_ACTIVE_STATUSES:
        raise Conflict("Routine run is no longer active")
    routine = await session.get(Routine, rr.routine_id)
    if routine is None or not bool(
        getattr(routine, "include_previous_artifacts", True)
    ):
        raise NotFound("Previous routine artifacts are disabled or unavailable")

    clean_rel = normalize_routine_artifact_rel_path(artifact_path)
    prev_run_id, _, prev_artifacts, _ = (
        await _resolve_previous_routine_artifacts_and_history(
            session, routine, rr.id
        )
    )
    if not prev_run_id or not prev_artifacts:
        raise NotFound("No previous routine run artifacts found")

    matched = next(
        (
            a
            for a in prev_artifacts
            if a.get("rel_path") == clean_rel or a.get("name") == clean_rel
        ),
        None,
    )
    if matched is None:
        raise NotFound(f"Previous routine artifact '{clean_rel}' not found")

    base_dir = (
        Path(settings.ARTIFACTS_DIR) / "routine-runs" / prev_run_id
    ).resolve()
    target = (base_dir / str(matched["rel_path"])).resolve()
    if not target.is_relative_to(base_dir) or not target.is_file():
        raise NotFound("Previous routine artifact file is no longer available on disk")
    filename = str(matched.get("name") or target.name)
    mime_type = str(matched.get("mime_type") or "application/octet-stream")
    return target, filename, mime_type

