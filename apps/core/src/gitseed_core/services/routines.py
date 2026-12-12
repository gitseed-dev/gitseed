"""Domain service for scheduled and on-demand autonomous Agent Routines."""

from __future__ import annotations

import re
import shutil
from collections import defaultdict
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path, PurePosixPath
from typing import Any

from gitseed_common.cron import (
    CronExpressionError,
    compute_next_run_at,
    compute_next_runs,
    describe_cron_schedule,
    parse_cron,
    resolve_timezone,
)
from gitseed_common.enums import (
    ROUTINE_RUN_ACTIVE_STATUSES,
    ActivityType,
    ActorType,
    OrgRole,
    ProjectVisibility,
    RoutineInputType,
    RoutineOutcome,
    RoutineOverlapPolicy,
    RoutineRunStatus,
    RoutineSeedStartMode,
    RoutineTrigger,
    RoutineWorkspaceMode,
    SeedAutonomy,
)
from gitseed_common.schemas.routine import (
    CreateRoutineRequest,
    PreviewScheduleResponse,
    PromoteRoutineSeedRequest,
    RoutineInputParameter,
    RoutineRecentRunSummary,
    RoutineResponse,
    RoutineRunLogsResponse,
    UpdateRoutineRequest,
)
from sqlalchemy import func, or_
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select

from gitseed_core.config import settings
from gitseed_core.models.agent import Agent
from gitseed_core.models.backend import Backend
from gitseed_core.models.project import Project, ProjectMember
from gitseed_core.models.routine import Routine, RoutineRun
from gitseed_core.models.seed import Seed
from gitseed_core.models.user import User
from gitseed_core.security import get_active_agent_mcp_claims
from gitseed_core.services import projects as projects_service
from gitseed_core.services import seeds as seeds_service
from gitseed_core.services.activity import record
from gitseed_core.services.compute_runtime import (
    fetch_docker_container_logs,
    stop_and_remove_docker_container,
)
from gitseed_core.services.errors import Conflict, Forbidden, Invalid, NotFound
from gitseed_core.services.gateway import (
    compute_project_remaining_monthly_budget,
    finalize_routine_run_litellm_key,
)

_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,62}$")


def _forbid_agent_mcp_mutation() -> None:
    if get_active_agent_mcp_claims() is not None:
        raise Forbidden(
            "Agent MCP tokens cannot create, modify, or trigger routines"
        )


def _slugify_routine(value: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", value.strip().lower()).strip("-")
    if not slug:
        slug = "routine"
    if len(slug) == 1:
        slug = f"{slug}-routine"
    return slug[:63].rstrip("-")


def _validate_routine_slug(slug: str) -> str:
    cleaned = slug.strip().lower()
    if not _SLUG_RE.match(cleaned):
        raise Invalid(
            "Routine slug must be 2-63 characters, start with a lowercase letter or digit, "
            "and contain only lowercase letters, digits, and hyphens"
        )
    return cleaned


async def _ensure_routine_slug_available(
    session: AsyncSession,
    project_id: str | None,
    slug: str,
    *,
    exclude_routine_id: str | None = None,
) -> None:
    stmt = select(Routine.id).where(
        Routine.slug == slug,
        col(Routine.archived_at).is_(None),
    )
    if project_id is not None:
        stmt = stmt.where(Routine.project_id == project_id)
    else:
        stmt = stmt.where(col(Routine.project_id).is_(None))
    if exclude_routine_id is not None:
        stmt = stmt.where(Routine.id != exclude_routine_id)
    existing = (await session.execute(stmt.limit(1))).scalar_one_or_none()
    if existing is not None:
        raise Conflict(f"An active routine with slug '{slug}' already exists")


def preview_schedule(
    schedule_cron: str | None,
    timezone_str: str = "UTC",
    *,
    count: int = 5,
    after: datetime | None = None,
) -> PreviewScheduleResponse:
    """Validate a cron + IANA timezone pair and compute upcoming fire timestamps."""
    cleaned_cron = (schedule_cron or "").strip() or None
    try:
        tz_obj, norm_tz = resolve_timezone(timezone_str)
    except CronExpressionError as exc:
        return PreviewScheduleResponse(
            valid=False,
            summary="Invalid timezone",
            timezone=timezone_str or "UTC",
            error=str(exc),
        )

    if cleaned_cron is None:
        return PreviewScheduleResponse(
            valid=True,
            summary="On-demand only",
            timezone=norm_tz,
            next_runs_utc=[],
            next_runs_local=[],
        )

    try:
        parse_cron(cleaned_cron)
        next_utc = compute_next_runs(
            cleaned_cron, norm_tz, after=after, count=max(1, min(10, count))
        )
        summary = describe_cron_schedule(cleaned_cron, norm_tz)
        next_local = [
            dt.astimezone(tz_obj).strftime("%a %b %d, %Y %H:%M %Z")
            for dt in next_utc
        ]
        return PreviewScheduleResponse(
            valid=True,
            summary=summary,
            timezone=norm_tz,
            next_runs_utc=next_utc,
            next_runs_local=next_local,
        )
    except CronExpressionError as exc:
        return PreviewScheduleResponse(
            valid=False,
            summary=cleaned_cron,
            timezone=norm_tz,
            error=str(exc),
        )


def _validate_cron_and_tz(
    schedule_cron: str | None, timezone_str: str | None
) -> tuple[str | None, str, datetime | None]:
    cleaned_cron = (schedule_cron or "").strip() or None
    try:
        _, norm_tz = resolve_timezone(timezone_str)
        if cleaned_cron is not None:
            parsed = parse_cron(cleaned_cron)
            cleaned_cron = parsed.raw
            next_at = compute_next_run_at(cleaned_cron, norm_tz)
        else:
            next_at = None
        return cleaned_cron, norm_tz, next_at
    except CronExpressionError as exc:
        raise Invalid(str(exc)) from exc


async def _require_routine_read_access(
    session: AsyncSession, actor: User, routine: Routine
) -> Project | None:
    agent_claims = get_active_agent_mcp_claims()
    if agent_claims is not None:
        scoped_pid = agent_claims.get("project_id")
        if scoped_pid and routine.project_id != scoped_pid:
            raise NotFound("Routine not found")
    if routine.project_id is not None:
        return await projects_service.get_project(session, actor, routine.project_id)
    # Org-wide routines: readable by org admins (and non-project-scoped org agent tokens for this routine)
    if agent_claims is not None and agent_claims.get("routine_id") == routine.id:
        return None
    if actor.org_role != OrgRole.ADMIN:
        raise NotFound("Routine not found")
    return None


async def _require_routine_write_access(
    session: AsyncSession, actor: User, project_id: str | None
) -> Project | None:
    _forbid_agent_mcp_mutation()
    if project_id is not None:
        project = await projects_service.require_project_contributor(
            session, actor, project_id
        )
        if project.archived_at is not None:
            raise Invalid("Cannot modify routines in an archived project")
        return project
    if actor.org_role != OrgRole.ADMIN:
        raise Forbidden(
            "Organization admin privileges are required for organization-wide routines"
        )
    return None


async def _resolve_routine_agent(session: AsyncSession, agent_id_or_handle: str) -> Agent:
    cleaned = (agent_id_or_handle or "").strip()
    if not cleaned:
        raise Invalid("Agent is required")
    agent = await session.get(Agent, cleaned)
    if agent is None:
        clean_handle = cleaned.lstrip("@").lower()
        agent = (
            await session.execute(
                select(Agent).where(
                    col(Agent.archived_at).is_(None),
                    Agent.handle == clean_handle,
                )
            )
        ).scalars().first()
    if agent is None or agent.archived_at is not None:
        raise NotFound(f"Agent '{agent_id_or_handle}' not found")
    return agent


def resolve_routine_inputs(
    schema_raw: list[dict[str, Any]] | None,
    provided: dict[str, Any] | None,
) -> dict[str, Any]:
    """Validate and merge caller input overrides against `routine.input_schema` defaults."""
    resolved: dict[str, Any] = {}
    raw_map = dict(provided or {})
    schema_items = [
        RoutineInputParameter.model_validate(item)
        for item in (schema_raw or [])
        if isinstance(item, dict)
    ]
    known_keys = {p.key for p in schema_items}

    for param in schema_items:
        val = raw_map.get(param.key, param.default)
        if val is None or (isinstance(val, str) and not val.strip() and param.type != RoutineInputType.BOOLEAN):
            if param.required:
                raise Invalid(f"Required routine input '{param.key}' is missing")
            if val is not None and param.type == RoutineInputType.TEXT:
                resolved[param.key] = val
            continue

        if param.type == RoutineInputType.BOOLEAN:
            if isinstance(val, bool):
                resolved[param.key] = val
            elif isinstance(val, str):
                resolved[param.key] = val.strip().lower() in ("1", "true", "yes", "on")
            else:
                resolved[param.key] = bool(val)
        elif param.type == RoutineInputType.NUMBER:
            if isinstance(val, bool):
                raise Invalid(f"Input '{param.key}' must be a number")
            try:
                num = float(val)
                resolved[param.key] = int(num) if num.is_integer() else num
            except (TypeError, ValueError) as exc:
                raise Invalid(f"Input '{param.key}' must be a number") from exc
        elif param.type == RoutineInputType.SELECT:
            str_val = str(val).strip()
            if param.options and str_val not in param.options:
                raise Invalid(
                    f"Input '{param.key}' must be one of: {', '.join(param.options)}"
                )
            resolved[param.key] = str_val
        else:
            resolved[param.key] = str(val)

    # Preserve extra ad-hoc string/primitive inputs if caller passed custom keys when schema is empty
    for extra_k, extra_v in raw_map.items():
        if extra_k not in known_keys and isinstance(extra_v, (str, int, float, bool)):
            resolved[str(extra_k)[:64]] = extra_v
    return resolved


def _visible_project_ids_select(user_id: str) -> Any:
    return (
        select(Project.id)
        .outerjoin(
            ProjectMember,
            (col(ProjectMember.project_id) == col(Project.id))
            & (col(ProjectMember.user_id) == user_id),
        )
        .where(
            col(Project.archived_at).is_(None),
            or_(
                col(Project.visibility) == ProjectVisibility.PUBLIC,
                col(ProjectMember.user_id).is_not(None),
            ),
        )
    )


async def get_routine(
    session: AsyncSession, actor: User, routine_id_or_slug: str
) -> Routine:
    """Resolve a Routine by `rtn_...` ID, `project_slug/routine_slug`, or unique slug."""
    cleaned = (routine_id_or_slug or "").strip()
    routine: Routine | None = None
    if cleaned.startswith("rtn_"):
        routine = await session.get(Routine, cleaned)
    elif "/" in cleaned:
        proj_slug, _, rtn_slug = cleaned.partition("/")
        proj = await projects_service.get_project(session, actor, proj_slug)
        routine = (
            await session.execute(
                select(Routine)
                .where(
                    Routine.project_id == proj.id,
                    Routine.slug == rtn_slug.strip().lower(),
                )
                .order_by(col(Routine.archived_at).asc().nulls_first())
            )
        ).scalars().first()
    else:
        stmt = select(Routine).where(Routine.slug == cleaned.lower())
        agent_claims = get_active_agent_mcp_claims()
        if agent_claims is not None and agent_claims.get("project_id"):
            stmt = stmt.where(Routine.project_id == str(agent_claims["project_id"]))
        elif actor.org_role != OrgRole.ADMIN:
            stmt = stmt.where(
                col(Routine.project_id).in_(_visible_project_ids_select(actor.id))
            )
        stmt = stmt.order_by(
            col(Routine.archived_at).asc().nulls_first(),
            col(Routine.created_at).asc(),
        )
        res = await session.execute(stmt)
        scalars_obj = res.scalars()
        all_rows = list(scalars_obj.all())
        if not all_rows:
            first_fn = getattr(scalars_obj, "first", None)
            maybe_first = first_fn() if callable(first_fn) else None
            if isinstance(maybe_first, Routine):
                all_rows = [maybe_first]
        active_matches = [m for m in all_rows if m.archived_at is None]
        if len(active_matches) > 1:
            raise Conflict(
                f"Multiple routines match slug '{cleaned}'; specify '<project>/{cleaned}' or routine ID"
            )
        routine = active_matches[0] if active_matches else (all_rows[0] if all_rows else None)

    if routine is None:
        raise NotFound("Routine not found")

    await _require_routine_read_access(session, actor, routine)
    return routine


async def list_routines(
    session: AsyncSession,
    actor: User,
    *,
    project_id: str | None = None,
    enabled: bool | None = None,
    needs_attention: bool = False,
    include_archived: bool = False,
    limit: int = 200,
    offset: int = 0,
) -> list[Routine]:
    """List routines visible to the caller."""
    if limit < 1 or limit > 500:
        raise Invalid("Limit must be between 1 and 500")
    if offset < 0:
        raise Invalid("Offset must be non-negative")

    stmt = select(Routine)
    if not include_archived:
        stmt = stmt.where(col(Routine.archived_at).is_(None))

    agent_claims = get_active_agent_mcp_claims()
    if (
        agent_claims is not None
        and agent_claims.get("project_id")
        and project_id is None
    ):
        project_id = str(agent_claims["project_id"])

    if project_id is not None:
        proj = await projects_service.get_project(session, actor, project_id)
        stmt = stmt.where(Routine.project_id == proj.id)
    elif actor.org_role != OrgRole.ADMIN:
        stmt = stmt.where(
            col(Routine.project_id).in_(_visible_project_ids_select(actor.id))
        )

    if enabled is not None:
        stmt = stmt.where(Routine.enabled == enabled)
    if needs_attention:
        stmt = stmt.where(
            or_(
                col(Routine.last_run_status).in_(
                    [RoutineRunStatus.FAILED.value, RoutineRunStatus.TIMED_OUT.value]
                ),
                Routine.last_outcome == RoutineOutcome.FINDINGS,
                col(Routine.enabled).is_(False) & (col(Routine.consecutive_failures) > 0),
            )
        )

    stmt = stmt.order_by(
        col(Routine.enabled).desc(),
        col(Routine.next_run_at).asc().nulls_last(),
        col(Routine.created_at).desc(),
    )
    if not needs_attention:
        stmt = stmt.offset(offset).limit(limit)
        return list((await session.execute(stmt)).scalars().all())

    rows = list((await session.execute(stmt)).scalars().all())
    filtered = [
        r
        for r in rows
        if (
            r.last_run_status
            in (RoutineRunStatus.FAILED, RoutineRunStatus.TIMED_OUT)
            or (not r.enabled and (r.consecutive_failures or 0) > 0)
            or (
                r.last_outcome == RoutineOutcome.FINDINGS
                and not bool(
                    (r.state_watermark or {}).get("findings_acknowledged")
                    if isinstance(r.state_watermark, dict)
                    else False
                )
            )
        )
    ]
    return filtered[offset : offset + limit]


async def enrich_routine_responses(
    session: AsyncSession, routines: list[Routine]
) -> list[RoutineResponse]:
    """Batch-hydrate `recent_runs`, `active_run_id`, `total_runs`, `total_cost`, and `schedule_summary`."""
    if not routines:
        return []
    r_ids = [r.id for r in routines]

    # 1. Aggregate total runs and total cost per routine in one query
    agg_rows = (
        await session.execute(
            select(
                RoutineRun.routine_id,
                func.count(col(RoutineRun.id)),
                func.coalesce(func.sum(col(RoutineRun.cost)), Decimal("0")),
            )
            .where(col(RoutineRun.routine_id).in_(r_ids))
            .group_by(col(RoutineRun.routine_id))
        )
    ).all()
    totals_map: dict[str, tuple[int, Decimal]] = {
        str(rid): (int(cnt or 0), Decimal(str(cost_sum or 0)))
        for rid, cnt, cost_sum in agg_rows
    }

    # 2. Fetch up to 7 recent runs per routine via window function so high-frequency routines never starve others
    ranked_subq = (
        select(
            col(RoutineRun.id).label("id"),
            func.row_number()
            .over(
                partition_by=col(RoutineRun.routine_id),
                order_by=col(RoutineRun.created_at).desc(),
            )
            .label("rn"),
        )
        .where(col(RoutineRun.routine_id).in_(r_ids))
        .subquery("ranked_routine_runs")
    )
    run_rows = list(
        (
            await session.execute(
                select(RoutineRun)
                .join(ranked_subq, col(RoutineRun.id) == ranked_subq.c.id)
                .where(ranked_subq.c.rn <= 7)
                .order_by(col(RoutineRun.created_at).desc())
            )
        )
        .scalars()
        .all()
    )

    # 3. Fetch active runs per routine separately so an older active run is always surfaced
    active_rows = (
        await session.execute(
            select(RoutineRun.routine_id, RoutineRun.id)
            .where(
                col(RoutineRun.routine_id).in_(r_ids),
                col(RoutineRun.status).in_(
                    [s.value for s in ROUTINE_RUN_ACTIVE_STATUSES]
                ),
            )
            .order_by(col(RoutineRun.created_at).desc())
        )
    ).all()

    recent_by_routine: dict[str, list[RoutineRecentRunSummary]] = defaultdict(list)
    active_by_routine: dict[str, str] = {}
    for active_rid, active_run_id in active_rows:
        s_rid = str(active_rid)
        if s_rid not in active_by_routine and active_run_id:
            active_by_routine[s_rid] = str(active_run_id)

    for rr in run_rows:
        if rr.status in ROUTINE_RUN_ACTIVE_STATUSES and rr.routine_id not in active_by_routine:
            active_by_routine[rr.routine_id] = rr.id
        bucket = recent_by_routine[rr.routine_id]
        if len(bucket) < 7:
            bucket.append(RoutineRecentRunSummary.model_validate(rr))

    responses: list[RoutineResponse] = []
    for r in routines:
        tot_runs, tot_cost = totals_map.get(r.id, (0, Decimal("0")))
        dto = RoutineResponse.model_validate(r)
        dto.schedule_summary = describe_cron_schedule(r.schedule_cron, r.timezone)
        dto.active_run_id = active_by_routine.get(r.id)
        # Chronological left-to-right order (oldest -> newest) for spark-strips
        dto.recent_runs = list(reversed(recent_by_routine.get(r.id, [])))
        dto.total_runs = tot_runs
        dto.total_cost = tot_cost
        responses.append(dto)
    return responses


async def create_routine(
    session: AsyncSession, actor: User, req: CreateRoutineRequest
) -> Routine:
    """Validate and create a new Routine."""
    proj = await _require_routine_write_access(session, actor, req.project_id)
    resolved_project_id = proj.id if proj is not None else None

    agent = await _resolve_routine_agent(session, req.agent_id)
    raw_slug = req.slug.strip() if req.slug and req.slug.strip() else _slugify_routine(req.name)
    slug = _validate_routine_slug(raw_slug)
    await _ensure_routine_slug_available(session, resolved_project_id, slug)

    if resolved_project_id is None:
        ws_mode = RoutineWorkspaceMode.NO_REPO
    else:
        ws_mode = req.workspace_mode or RoutineWorkspaceMode.READ_ONLY

    cleaned_cron, norm_tz, next_at = _validate_cron_and_tz(
        req.schedule_cron, req.timezone
    )
    if not req.enabled:
        next_at = None

    seen_keys: set[str] = set()
    dumped_inputs: list[dict[str, Any]] = []
    for p in req.input_schema:
        if p.key in seen_keys:
            raise Invalid(f"Duplicate routine input parameter key '{p.key}'")
        seen_keys.add(p.key)
        dumped_inputs.append(p.model_dump(mode="json"))

    now = datetime.now(UTC)
    routine = Routine(
        project_id=resolved_project_id,
        name=req.name.strip(),
        slug=slug,
        description=req.description.strip(),
        enabled=req.enabled,
        agent_id=agent.id,
        additional_skills=[s.strip() for s in req.additional_skills if s and s.strip()],
        additional_tools=[t.strip() for t in req.additional_tools if t and t.strip()],
        gitseed_mcp_mode=req.gitseed_mcp_mode,
        seed_start_mode=req.seed_start_mode,
        max_seeds_per_run=req.max_seeds_per_run,
        workspace_mode=ws_mode,
        ref=req.ref.strip() if req.ref and req.ref.strip() else None,
        skip_if_repo_unchanged=req.skip_if_repo_unchanged if ws_mode != RoutineWorkspaceMode.NO_REPO else False,
        include_previous_artifacts=req.include_previous_artifacts,
        prompt=req.prompt.strip(),
        input_schema=dumped_inputs,
        schedule_cron=cleaned_cron,
        timezone=norm_tz,
        next_run_at=next_at,
        overlap_policy=req.overlap_policy,
        timeout_minutes=req.timeout_minutes,
        max_attempts=req.max_attempts,
        max_cost_per_run=req.max_cost_per_run,
        auto_pause_after_failures=req.auto_pause_after_failures,
        created_by=actor.id,
        created_at=now,
        updated_at=now,
    )
    session.add(routine)
    await session.flush()

    record(
        session,
        type=ActivityType.ROUTINE_CREATED,
        actor_type=ActorType.USER,
        actor_id=actor.id,
        project_id=resolved_project_id,
        data={
            "routine_id": routine.id,
            "name": routine.name,
            "slug": routine.slug,
            "schedule_cron": routine.schedule_cron,
            "timezone": routine.timezone,
        },
    )
    await session.commit()
    await session.refresh(routine)
    return routine


async def update_routine(
    session: AsyncSession,
    actor: User,
    routine_id_or_slug: str,
    req: UpdateRoutineRequest,
) -> Routine:
    """Update an existing Routine and recompute `next_run_at` when schedule/enabled changes."""
    routine = await get_routine(session, actor, routine_id_or_slug)
    await _require_routine_write_access(session, actor, routine.project_id)
    if routine.archived_at is not None:
        raise Invalid("Cannot update an archived routine; restore it first")

    fields = req.model_fields_set
    was_enabled = routine.enabled

    if req.name is not None:
        routine.name = req.name.strip()
    if req.description is not None:
        routine.description = req.description.strip()
    if req.agent_id is not None:
        agent = await _resolve_routine_agent(session, req.agent_id)
        routine.agent_id = agent.id
    if req.additional_skills is not None:
        routine.additional_skills = [
            s.strip() for s in req.additional_skills if s and s.strip()
        ]
    if req.additional_tools is not None:
        routine.additional_tools = [
            t.strip() for t in req.additional_tools if t and t.strip()
        ]
    if req.gitseed_mcp_mode is not None:
        routine.gitseed_mcp_mode = req.gitseed_mcp_mode
    if req.seed_start_mode is not None:
        routine.seed_start_mode = req.seed_start_mode
    if req.max_seeds_per_run is not None:
        routine.max_seeds_per_run = req.max_seeds_per_run
    if req.workspace_mode is not None:
        if routine.project_id is None and req.workspace_mode != RoutineWorkspaceMode.NO_REPO:
            raise Invalid("Organization-wide routines must use 'no_repo' workspace mode")
        routine.workspace_mode = req.workspace_mode
    if "ref" in fields:
        routine.ref = req.ref.strip() if req.ref and req.ref.strip() else None
    if req.skip_if_repo_unchanged is not None:
        routine.skip_if_repo_unchanged = (
            req.skip_if_repo_unchanged
            if routine.workspace_mode != RoutineWorkspaceMode.NO_REPO
            else False
        )
    if req.include_previous_artifacts is not None:
        routine.include_previous_artifacts = req.include_previous_artifacts
    if req.prompt is not None:
        routine.prompt = req.prompt.strip()
    if req.input_schema is not None:
        seen_keys: set[str] = set()
        dumped_inputs: list[dict[str, Any]] = []
        for p in req.input_schema:
            if p.key in seen_keys:
                raise Invalid(f"Duplicate routine input parameter key '{p.key}'")
            seen_keys.add(p.key)
            dumped_inputs.append(p.model_dump(mode="json"))
        routine.input_schema = dumped_inputs

    if req.overlap_policy is not None:
        routine.overlap_policy = req.overlap_policy
    if req.timeout_minutes is not None:
        routine.timeout_minutes = req.timeout_minutes
    if req.max_attempts is not None:
        routine.max_attempts = req.max_attempts
    if "max_cost_per_run" in fields:
        routine.max_cost_per_run = req.max_cost_per_run
    if req.auto_pause_after_failures is not None:
        routine.auto_pause_after_failures = req.auto_pause_after_failures
    if req.enabled is not None:
        routine.enabled = req.enabled
        if req.enabled and not was_enabled:
            routine.consecutive_failures = 0

    if "schedule_cron" in fields or "timezone" in fields or "enabled" in fields:
        new_cron_in = req.schedule_cron if "schedule_cron" in fields else routine.schedule_cron
        new_tz_in = req.timezone if "timezone" in fields else routine.timezone
        cleaned_cron, norm_tz, next_at = _validate_cron_and_tz(new_cron_in, new_tz_in)
        routine.schedule_cron = cleaned_cron
        routine.timezone = norm_tz
        routine.next_run_at = next_at if routine.enabled else None

    now = datetime.now(UTC)
    routine.updated_at = now

    evt_type = ActivityType.ROUTINE_UPDATED
    if "enabled" in fields and routine.enabled != was_enabled:
        evt_type = (
            ActivityType.ROUTINE_RESUMED if routine.enabled else ActivityType.ROUTINE_PAUSED
        )
    record(
        session,
        type=evt_type,
        actor_type=ActorType.USER,
        actor_id=actor.id,
        project_id=routine.project_id,
        data={"routine_id": routine.id, "name": routine.name, "enabled": routine.enabled},
    )
    await session.commit()
    await session.refresh(routine)
    return routine


async def archive_routine(
    session: AsyncSession, actor: User, routine_id_or_slug: str
) -> Routine:
    """Archive a Routine, cancel any active runs, and pause future scheduled executions."""
    routine = await get_routine(session, actor, routine_id_or_slug)
    project = await _require_routine_write_access(session, actor, routine.project_id)
    if routine.archived_at is not None:
        return routine

    now = datetime.now(UTC)
    active_runs = list(
        (
            await session.execute(
                select(RoutineRun).where(
                    RoutineRun.routine_id == routine.id,
                    col(RoutineRun.status).in_(
                        [s.value for s in ROUTINE_RUN_ACTIVE_STATUSES]
                    ),
                )
            )
        )
        .scalars()
        .all()
    )
    for active_rr in active_runs:
        if not isinstance(active_rr, RoutineRun):
            continue
        if active_rr.compute_backend_id and active_rr.container_id:
            backend = await session.get(Backend, active_rr.compute_backend_id)
            if backend is not None:
                logs = await fetch_docker_container_logs(backend, active_rr.container_id)
                if logs:
                    out = dict(active_rr.output or {})
                    out["_log_tail"] = logs[-64000:]
                    active_rr.output = out
                try:
                    await stop_and_remove_docker_container(
                        backend, active_rr.container_id, run_id=active_rr.id
                    )
                except TypeError:
                    await stop_and_remove_docker_container(backend, active_rr.container_id)
                active_rr.container_id = None
        await finalize_routine_run_litellm_key(
            session, active_rr, routine, project, delete_key=True
        )
        active_rr.status = RoutineRunStatus.CANCELLED
        active_rr.cancelled_by = actor.id
        active_rr.finished_at = now
        active_rr.updated_at = now
        routine.last_run_at = now
        routine.last_run_status = RoutineRunStatus.CANCELLED
        record(
            session,
            type=ActivityType.ROUTINE_RUN_CANCELLED,
            actor_type=ActorType.USER,
            actor_id=actor.id,
            project_id=routine.project_id,
            data={
                "routine_id": routine.id,
                "routine_name": routine.name,
                "routine_run_id": active_rr.id,
                "reason": "routine_archived",
            },
        )

    routine.enabled = False
    routine.next_run_at = None
    routine.archived_at = now
    routine.archived_by = actor.id
    routine.updated_at = now
    record(
        session,
        type=ActivityType.ROUTINE_ARCHIVED,
        actor_type=ActorType.USER,
        actor_id=actor.id,
        project_id=routine.project_id,
        data={"routine_id": routine.id, "name": routine.name},
    )
    await session.commit()
    await session.refresh(routine)
    return routine


def cleanup_routine_run_artifacts_dir(run_id: str) -> None:
    """Delete persisted RoutineRun artifacts on disk when a routine or project is purged."""
    cleaned = (run_id or "").strip()
    if not cleaned or "/" in cleaned or "\\" in cleaned or ".." in cleaned:
        return
    base_dir = (Path(settings.ARTIFACTS_DIR) / "routine-runs").resolve()
    target_dir = (base_dir / cleaned).resolve()
    if target_dir != base_dir and target_dir.is_relative_to(base_dir):
        shutil.rmtree(target_dir, ignore_errors=True)


async def restore_routine(
    session: AsyncSession, actor: User, routine_id_or_slug: str
) -> Routine:
    """Restore an archived Routine (remains paused until explicitly enabled)."""
    routine = await get_routine(session, actor, routine_id_or_slug)
    await _require_routine_write_access(session, actor, routine.project_id)
    if routine.archived_at is None:
        return routine

    await _ensure_routine_slug_available(
        session, routine.project_id, routine.slug, exclude_routine_id=routine.id
    )
    now = datetime.now(UTC)
    routine.archived_at = None
    routine.archived_by = None
    routine.updated_at = now
    record(
        session,
        type=ActivityType.ROUTINE_RESTORED,
        actor_type=ActorType.USER,
        actor_id=actor.id,
        project_id=routine.project_id,
        data={"routine_id": routine.id, "name": routine.name},
    )
    await session.commit()
    await session.refresh(routine)
    return routine


async def trigger_routine_run(
    session: AsyncSession,
    actor: User,
    routine_id_or_slug: str,
    *,
    inputs: dict[str, Any] | None = None,
    ref_override: str | None = None,
    trigger: RoutineTrigger = RoutineTrigger.MANUAL,
) -> RoutineRun:
    """Trigger an immediate RoutineRun ('Run Now') with optional input overrides."""
    routine = await get_routine(session, actor, routine_id_or_slug)
    project = await _require_routine_write_access(session, actor, routine.project_id)
    if routine.archived_at is not None:
        raise Invalid("Cannot run an archived routine")

    agent = await session.get(Agent, routine.agent_id)
    if agent is None or agent.archived_at is not None or not agent.enabled:
        raise Invalid("The agent assigned to this routine is disabled or archived")

    if project is not None:
        rem_budget = await compute_project_remaining_monthly_budget(session, project)
        if rem_budget is not None and rem_budget <= Decimal("0"):
            raise Invalid("Project monthly budget is exhausted")

    resolved_inputs = resolve_routine_inputs(routine.input_schema, inputs)

    # Apply overlap policy against currently active runs of this routine
    active_runs = list(
        (
            await session.execute(
                select(RoutineRun).where(
                    RoutineRun.routine_id == routine.id,
                    col(RoutineRun.status).in_(
                        [s.value for s in ROUTINE_RUN_ACTIVE_STATUSES]
                    ),
                )
            )
        )
        .scalars()
        .all()
    )
    if active_runs and routine.overlap_policy == RoutineOverlapPolicy.CANCEL_PREVIOUS:
        for prev in active_runs:
            await cancel_routine_run(session, actor, prev.id)
    elif active_runs and trigger != RoutineTrigger.MANUAL:
        if routine.overlap_policy == RoutineOverlapPolicy.SKIP:
            raise Conflict("Routine already has an active run in progress")
        queued_already = any(r.status == RoutineRunStatus.QUEUED for r in active_runs)
        if queued_already:
            raise Conflict("Routine already has a queued run waiting")

    now = datetime.now(UTC)
    effective_ref = (
        ref_override.strip()
        if ref_override and ref_override.strip()
        else routine.ref
    )
    routine_run = RoutineRun(
        routine_id=routine.id,
        project_id=routine.project_id,
        trigger=trigger,
        triggered_by=actor.id,
        attempt=1,
        agent_id=agent.id,
        runtime=agent.runtime,
        model=agent.model,
        inputs=resolved_inputs,
        ref=effective_ref,
        status=RoutineRunStatus.QUEUED,
        created_at=now,
        updated_at=now,
    )
    session.add(routine_run)
    await session.commit()
    await session.refresh(routine_run)
    return routine_run


async def list_routine_runs(
    session: AsyncSession,
    actor: User,
    *,
    routine_id_or_slug: str | None = None,
    project_id: str | None = None,
    status: RoutineRunStatus | None = None,
    outcome: RoutineOutcome | None = None,
    active_only: bool = False,
    limit: int = 100,
    offset: int = 0,
) -> list[RoutineRun]:
    """List RoutineRuns visible to the caller, newest first."""
    if limit < 1 or limit > 500:
        raise Invalid("Limit must be between 1 and 500")
    if offset < 0:
        raise Invalid("Offset must be non-negative")

    stmt = select(RoutineRun)
    agent_claims = get_active_agent_mcp_claims()
    if (
        agent_claims is not None
        and agent_claims.get("project_id")
        and routine_id_or_slug is None
        and project_id is None
    ):
        project_id = str(agent_claims["project_id"])

    if routine_id_or_slug is not None:
        routine = await get_routine(session, actor, routine_id_or_slug)
        stmt = stmt.where(RoutineRun.routine_id == routine.id)
    elif project_id is not None:
        proj = await projects_service.get_project(session, actor, project_id)
        stmt = stmt.where(RoutineRun.project_id == proj.id)
    elif actor.org_role != OrgRole.ADMIN:
        visible_projects = (
            select(Project.id)
            .outerjoin(
                ProjectMember,
                (col(ProjectMember.project_id) == col(Project.id))
                & (col(ProjectMember.user_id) == actor.id),
            )
            .where(
                col(Project.archived_at).is_(None),
                or_(
                    col(Project.visibility) == ProjectVisibility.PUBLIC,
                    col(ProjectMember.user_id).is_not(None),
                ),
            )
        )
        stmt = stmt.where(col(RoutineRun.project_id).in_(visible_projects))

    if status is not None:
        stmt = stmt.where(RoutineRun.status == status)
    elif active_only:
        stmt = stmt.where(
            col(RoutineRun.status).in_([s.value for s in ROUTINE_RUN_ACTIVE_STATUSES])
        )
    if outcome is not None:
        stmt = stmt.where(RoutineRun.outcome == outcome)

    stmt = stmt.order_by(col(RoutineRun.created_at).desc()).offset(offset).limit(limit)
    return list((await session.execute(stmt)).scalars().all())


async def get_routine_run(
    session: AsyncSession, actor: User, run_id: str
) -> RoutineRun:
    """Retrieve a single RoutineRun and verify caller visibility."""
    rr = await session.get(RoutineRun, run_id)
    if rr is None:
        raise NotFound("Routine run not found")
    routine = await session.get(Routine, rr.routine_id)
    if routine is None:
        raise NotFound("Routine not found")
    await _require_routine_read_access(session, actor, routine)
    return rr


async def get_routine_run_logs(
    session: AsyncSession, actor: User, run_id: str, *, tail: int = 4000
) -> RoutineRunLogsResponse:
    """Fetch live or persisted container stdout/stderr logs for a RoutineRun."""
    rr = await get_routine_run(session, actor, run_id)
    log_tail = ""
    if isinstance(rr.output, dict) and isinstance(rr.output.get("_log_tail"), str):
        log_tail = rr.output["_log_tail"]
    if rr.container_id and rr.compute_backend_id:
        backend = await session.get(Backend, rr.compute_backend_id)
        if backend is not None:
            live = await fetch_docker_container_logs(
                backend, rr.container_id, tail_lines=max(100, min(10000, tail))
            )
            if live:
                log_tail = live
    return RoutineRunLogsResponse(
        run_id=rr.id,
        status=rr.status,
        log_tail=log_tail[-max(1000, tail * 120) :] if log_tail else "",
    )


async def cancel_routine_run(
    session: AsyncSession, actor: User, run_id: str
) -> RoutineRun:
    """Cancel a queued, starting, or running RoutineRun and clean up its container."""
    _forbid_agent_mcp_mutation()
    rr = await get_routine_run(session, actor, run_id)
    routine = await session.get(Routine, rr.routine_id)
    if routine is None:
        raise NotFound("Routine not found")
    project = await _require_routine_write_access(session, actor, routine.project_id)

    if rr.status not in ROUTINE_RUN_ACTIVE_STATUSES:
        return rr

    now = datetime.now(UTC)
    if rr.compute_backend_id and rr.container_id:
        backend = await session.get(Backend, rr.compute_backend_id)
        if backend is not None:
            logs = await fetch_docker_container_logs(backend, rr.container_id)
            if logs:
                out = dict(rr.output or {})
                out["_log_tail"] = logs[-64000:]
                rr.output = out
            try:
                await stop_and_remove_docker_container(
                    backend, rr.container_id, run_id=rr.id
                )
            except TypeError:
                await stop_and_remove_docker_container(backend, rr.container_id)
            rr.container_id = None

    await finalize_routine_run_litellm_key(
        session, rr, routine, project, delete_key=True
    )
    rr.status = RoutineRunStatus.CANCELLED
    rr.cancelled_by = actor.id
    rr.finished_at = now
    rr.updated_at = now
    routine.last_run_at = now
    routine.last_run_status = RoutineRunStatus.CANCELLED
    routine.updated_at = now

    record(
        session,
        type=ActivityType.ROUTINE_RUN_CANCELLED,
        actor_type=ActorType.USER,
        actor_id=actor.id,
        project_id=routine.project_id,
        data={
            "routine_id": routine.id,
            "routine_name": routine.name,
            "routine_run_id": rr.id,
        },
    )
    await session.commit()
    await session.refresh(rr)
    return rr


async def promote_seed_from_routine_run(
    session: AsyncSession,
    actor: User,
    run_id: str,
    req: PromoteRoutineSeedRequest,
) -> Seed:
    """Create a governed Seed from a RoutineRun finding/proposal and record provenance."""
    _forbid_agent_mcp_mutation()
    rr = await get_routine_run(session, actor, run_id)
    routine = await session.get(Routine, rr.routine_id)
    if routine is None:
        raise NotFound("Routine not found")

    target_project_id = (
        req.project_id.strip()
        if req.project_id and req.project_id.strip()
        else routine.project_id
    )
    if not target_project_id:
        raise Invalid("A target project_id is required to plant a Seed from an org-wide routine")

    if req.staged is not None:
        resolved_staged: bool | None = req.staged
    elif routine.seed_start_mode == RoutineSeedStartMode.STAGED:
        resolved_staged = True
    elif routine.seed_start_mode == RoutineSeedStartMode.AUTO_START:
        resolved_staged = False
    else:
        resolved_staged = None

    seed = await seeds_service.create_seed(
        session,
        actor,
        project_id=target_project_id,
        title=req.title,
        description=req.description,
        specification=req.specification,
        acceptance_criteria=req.acceptance_criteria,
        tags=req.tags,
        fast_track=req.fast_track,
        autonomy=SeedAutonomy.SUPERVISED,
        staged=resolved_staged,
    )

    out = dict(rr.output or {})
    created_ids = [
        str(sid)
        for sid in (out.get("created_seed_ids") or [])
        if isinstance(sid, str) and sid
    ]
    if seed.id not in created_ids:
        created_ids.append(seed.id)
    out["created_seed_ids"] = created_ids

    if req.finding_index is not None:
        findings = out.get("findings") if isinstance(out.get("findings"), list) else []
        if 0 <= req.finding_index < len(findings):
            planted_map = (
                dict(out["planted_finding_seeds"])
                if isinstance(out.get("planted_finding_seeds"), dict)
                else {}
            )
            planted_map[str(req.finding_index)] = seed.id
            out["planted_finding_seeds"] = planted_map
            if _all_run_findings_resolved(out):
                out["findings_acknowledged"] = True
                if await _is_latest_run_for_routine(session, routine.id, rr.id):
                    wm = dict(routine.state_watermark or {})
                    wm["findings_acknowledged"] = True
                    wm["acknowledged_run_id"] = rr.id
                    routine.state_watermark = wm
                    routine.updated_at = datetime.now(UTC)

    rr.output = out
    rr.updated_at = datetime.now(UTC)
    await session.commit()
    await session.refresh(seed)
    return seed


def _extract_ignored_indices(out: dict[str, Any]) -> set[int]:
    raw = out.get("ignored_finding_indices")
    if not isinstance(raw, list):
        return set()
    indices: set[int] = set()
    for item in raw:
        if isinstance(item, int) and not isinstance(item, bool) and item >= 0:
            indices.add(item)
        elif isinstance(item, str) and item.isdigit():
            indices.add(int(item))
    return indices


def _extract_planted_indices(out: dict[str, Any]) -> set[int]:
    raw = out.get("planted_finding_seeds")
    if not isinstance(raw, dict):
        return set()
    return {
        int(k)
        for k, v in raw.items()
        if str(k).isdigit() and isinstance(v, str) and bool(v.strip())
    }


def _all_run_findings_resolved(out: dict[str, Any]) -> bool:
    findings = out.get("findings") if isinstance(out.get("findings"), list) else []
    if not findings:
        return True
    handled = _extract_ignored_indices(out) | _extract_planted_indices(out)
    return all(idx in handled for idx in range(len(findings)))


async def _is_latest_run_for_routine(
    session: AsyncSession, routine_id: str, run_id: str
) -> bool:
    latest_id = await session.scalar(
        select(RoutineRun.id)
        .where(RoutineRun.routine_id == routine_id)
        .order_by(col(RoutineRun.created_at).desc())
        .limit(1)
    )
    return str(latest_id or "") == run_id


async def set_routine_finding_ignored(
    session: AsyncSession,
    actor: User,
    run_id: str,
    finding_index: int,
    *,
    ignored: bool,
) -> RoutineRun:
    """Ignore or un-ignore a single finding on a RoutineRun and sync routine attention state."""
    _forbid_agent_mcp_mutation()
    rr = await get_routine_run(session, actor, run_id)
    routine = await session.get(Routine, rr.routine_id)
    if routine is None:
        raise NotFound("Routine not found")
    await _require_routine_write_access(session, actor, routine.project_id)

    out = dict(rr.output or {})
    findings = out.get("findings") if isinstance(out.get("findings"), list) else []
    if finding_index < 0 or finding_index >= len(findings):
        raise Invalid("Finding index out of range")

    ignored_set = _extract_ignored_indices(out)
    if ignored:
        ignored_set.add(finding_index)
    else:
        ignored_set.discard(finding_index)
    out["ignored_finding_indices"] = sorted(ignored_set)

    finding_item = findings[finding_index]
    finding_title = (
        str(finding_item.get("title") or "").strip()
        if isinstance(finding_item, dict)
        else ""
    )
    wm = dict(routine.state_watermark or {})
    ignored_titles = [
        str(t).strip()
        for t in (wm.get("ignored_findings") or [])
        if str(t).strip()
    ]
    if finding_title:
        if ignored and finding_title not in ignored_titles:
            ignored_titles = [*ignored_titles, finding_title][-30:]
        elif not ignored and finding_title in ignored_titles:
            ignored_titles = [t for t in ignored_titles if t != finding_title]
        wm["ignored_findings"] = ignored_titles

    all_resolved = _all_run_findings_resolved(out)
    out["findings_acknowledged"] = all_resolved
    if await _is_latest_run_for_routine(session, routine.id, rr.id):
        wm["findings_acknowledged"] = all_resolved
        if all_resolved:
            wm["acknowledged_run_id"] = rr.id
        else:
            wm.pop("acknowledged_run_id", None)

    now = datetime.now(UTC)
    routine.state_watermark = wm
    routine.updated_at = now
    rr.output = out
    rr.updated_at = now
    await session.commit()
    await session.refresh(rr)
    return rr


async def acknowledge_routine_run_findings(
    session: AsyncSession,
    actor: User,
    run_id: str,
    *,
    acknowledged: bool = True,
    ignore_remaining: bool = False,
) -> RoutineRun:
    """Mark a RoutineRun's findings reviewed/dismissed (clearing Routine `Needs Attention`)."""
    _forbid_agent_mcp_mutation()
    rr = await get_routine_run(session, actor, run_id)
    routine = await session.get(Routine, rr.routine_id)
    if routine is None:
        raise NotFound("Routine not found")
    await _require_routine_write_access(session, actor, routine.project_id)

    out = dict(rr.output or {})
    findings = out.get("findings") if isinstance(out.get("findings"), list) else []
    wm = dict(routine.state_watermark or {})

    if acknowledged and ignore_remaining and findings:
        planted = _extract_planted_indices(out)
        ignored_set = _extract_ignored_indices(out)
        ignored_titles = [
            str(t).strip()
            for t in (wm.get("ignored_findings") or [])
            if str(t).strip()
        ]
        for idx, f_item in enumerate(findings):
            if idx not in planted:
                ignored_set.add(idx)
                title = (
                    str(f_item.get("title") or "").strip()
                    if isinstance(f_item, dict)
                    else ""
                )
                if title and title not in ignored_titles:
                    ignored_titles.append(title)
        out["ignored_finding_indices"] = sorted(ignored_set)
        wm["ignored_findings"] = ignored_titles[-30:]

    out["findings_acknowledged"] = bool(acknowledged)
    if await _is_latest_run_for_routine(session, routine.id, rr.id):
        wm["findings_acknowledged"] = bool(acknowledged)
        if acknowledged:
            wm["acknowledged_run_id"] = rr.id
        else:
            wm.pop("acknowledged_run_id", None)

    now = datetime.now(UTC)
    routine.state_watermark = wm
    routine.updated_at = now
    rr.output = out
    rr.updated_at = now
    await session.commit()
    await session.refresh(rr)
    return rr


async def list_routine_run_artifacts(
    session: AsyncSession,
    actor: User,
    run_id: str,
) -> list[dict[str, Any]]:
    """Verify read access and list stored output artifact metadata for a RoutineRun."""
    rr = await get_routine_run(session, actor, run_id)
    out = rr.output if isinstance(rr.output, dict) else {}
    artifacts = out.get("artifacts") if isinstance(out.get("artifacts"), list) else []
    base_dir = (Path(settings.ARTIFACTS_DIR) / "routine-runs" / rr.id).resolve()
    available: list[dict[str, Any]] = []
    for item in artifacts:
        if not isinstance(item, dict) or not item.get("rel_path"):
            continue
        rel = str(item["rel_path"])
        target = (base_dir / rel).resolve()
        if target.is_relative_to(base_dir) and target.is_file():
            available.append(dict(item))
    return available


async def resolve_routine_run_artifact_path(
    session: AsyncSession,
    actor: User,
    run_id: str,
    artifact_path: str,
) -> tuple[Path, str, str]:
    """Verify read access and resolve a stored RoutineRun artifact on disk."""
    rr = await get_routine_run(session, actor, run_id)
    clean_rel = PurePosixPath(
        artifact_path.replace("\\", "/").strip().lstrip("/")
    ).as_posix()
    if not clean_rel or ".." in PurePosixPath(clean_rel).parts:
        raise Invalid("Invalid artifact path")

    out = rr.output if isinstance(rr.output, dict) else {}
    artifacts = out.get("artifacts") if isinstance(out.get("artifacts"), list) else []
    matched = next(
        (
            a
            for a in artifacts
            if isinstance(a, dict)
            and (a.get("rel_path") == clean_rel or a.get("name") == clean_rel)
        ),
        None,
    )
    if matched is None:
        raise NotFound("Routine artifact not found")

    base_dir = (Path(settings.ARTIFACTS_DIR) / "routine-runs" / rr.id).resolve()
    target = (base_dir / str(matched["rel_path"])).resolve()
    if not target.is_relative_to(base_dir) or not target.is_file():
        raise NotFound("Routine artifact file is no longer available on disk")

    filename = str(matched.get("name") or target.name)
    mime_type = str(matched.get("mime_type") or "application/octet-stream")
    return target, filename, mime_type
