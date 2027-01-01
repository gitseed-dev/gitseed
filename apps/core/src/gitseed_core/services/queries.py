"""Queries shared by several services.

Only models may be imported here, so that any service can use this module
without creating an import cycle.
"""

from datetime import UTC, datetime
from typing import Any

from gitseed_common.coerce import as_dict
from gitseed_common.enums import (
    ROUTINE_RUN_ACTIVE_STATUSES,
    ActivityType,
    ApprovalDecision,
    BackendType,
    OrgRole,
    ProjectVisibility,
    RunStatus,
    SeedStage,
)
from sqlalchemy import or_
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select

from gitseed_core.models.activity import Activity
from gitseed_core.models.approval import Approval
from gitseed_core.models.backend import Backend
from gitseed_core.models.project import (
    Project,
    ProjectBackend,
    ProjectMember,
    ProjectRepository,
)
from gitseed_core.models.routine import RoutineRun
from gitseed_core.models.run import Run
from gitseed_core.models.seed import Seed
from gitseed_core.models.skill import Skill
from gitseed_core.models.user import User


def only_visible_projects(stmt: Any, user_id: str) -> Any:
    """Limit a select over `Project` to public projects and ones the user belongs to.

    Org admins can see every project; callers handle that case themselves.
    """
    return stmt.outerjoin(
        ProjectMember,
        (col(ProjectMember.project_id) == col(Project.id))
        & (col(ProjectMember.user_id) == user_id),
    ).where(
        or_(
            col(Project.visibility) == ProjectVisibility.PUBLIC,
            col(ProjectMember.user_id).is_not(None),
        )
    )


def visible_project_ids(user_id: str, *, include_archived: bool = False) -> Any:
    """Select the ids of the projects a non-admin user can see."""
    stmt = select(Project.id)
    if not include_archived:
        stmt = stmt.where(col(Project.archived_at).is_(None))
    return only_visible_projects(stmt, user_id)


async def list_visible_projects(session: AsyncSession, actor: User) -> list[Project]:
    """Return the unarchived projects the user can see."""
    stmt = select(Project).where(col(Project.archived_at).is_(None))
    if actor.org_role != OrgRole.ADMIN:
        stmt = only_visible_projects(stmt, actor.id)
    return list((await session.execute(stmt)).scalars().all())


async def granted_backend_ids(session: AsyncSession, project_id: str) -> set[str]:
    """Return the backends a project with `backends_restricted` may use."""
    stmt = select(ProjectBackend.backend_id).where(
        ProjectBackend.project_id == project_id
    )
    return set((await session.execute(stmt)).scalars().all())


async def list_enabled_backends(
    session: AsyncSession, backend_type: BackendType
) -> list[Backend]:
    """Return the enabled backends of one type, oldest first."""
    stmt = (
        select(Backend)
        .where(Backend.type == backend_type, col(Backend.enabled).is_(True))
        .order_by(col(Backend.created_at).asc())
    )
    return list((await session.execute(stmt)).scalars().all())


async def list_active_routine_runs(
    session: AsyncSession, routine_id: str
) -> list[RoutineRun]:
    """Return a routine's queued and running runs."""
    stmt = select(RoutineRun).where(
        RoutineRun.routine_id == routine_id,
        col(RoutineRun.status).in_([s.value for s in ROUTINE_RUN_ACTIVE_STATUSES]),
    )
    return list((await session.execute(stmt)).scalars().all())


async def list_project_repositories(
    session: AsyncSession, project_id: str
) -> list[ProjectRepository]:
    """Return a project's repositories, primary first."""
    stmt = (
        select(ProjectRepository)
        .where(ProjectRepository.project_id == project_id)
        .order_by(
            col(ProjectRepository.is_primary).desc(), col(ProjectRepository.id).asc()
        )
    )
    return list((await session.execute(stmt)).scalars().all())


async def list_skills(
    session: AsyncSession, refs: list[str], *, include_archived: bool = False
) -> list[Skill]:
    """Return the skills matching any of the given ids or slugs."""
    if not refs:
        return []
    stmt = select(Skill).where(col(Skill.id).in_(refs) | col(Skill.slug).in_(refs))
    if not include_archived:
        stmt = stmt.where(col(Skill.archived_at).is_(None))
    return list((await session.execute(stmt)).scalars().all())


async def get_reviewed_commit_heads(
    session: AsyncSession,
    seed: Seed,
    *,
    review_enabled: bool = True,
) -> dict[str, str]:
    """Return the commits that passed Review, keyed by repository.

    Requires either a current succeeded Review run with `approved=True` (not superseded by a
    later rejecting Review run, human Review rejection/changes-requested, or manual Review
    gate skip) or a current human Review `APPROVED` approval, created at or after the latest
    Execute run and latest live-session code push. Falls back to the latest current Merge run
    only when the seed's policy has Review disabled (`review_enabled=False`).
    """

    def _as_utc(dt: datetime | None) -> datetime:
        if dt is None:
            return datetime.min.replace(tzinfo=UTC)
        return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)

    def _created(row: Run | Approval) -> datetime:
        return _as_utc(row.created_at)

    seed_runs = [
        r
        for r in (
            await session.execute(
                select(Run)
                .where(Run.seed_id == seed.id, Run.status == RunStatus.SUCCEEDED)
                .order_by(col(Run.created_at).desc())
            )
        ).scalars().all()
        if r.seed_id == seed.id and r.status == RunStatus.SUCCEEDED
    ]
    last_execute = next((r for r in seed_runs if r.stage == SeedStage.EXECUTE), None)
    last_execute_at = _created(last_execute) if last_execute is not None else None

    stage_events = [
        ev
        for ev in (
            await session.execute(
                select(Activity).where(
                    Activity.seed_id == seed.id,
                    Activity.type == ActivityType.STAGE_CHANGED,
                )
            )
        ).scalars().all()
        if ev.seed_id == seed.id and ev.type == ActivityType.STAGE_CHANGED
    ]
    code_edit_times = [
        _as_utc(ev.occurred_at)
        for ev in stage_events
        if as_dict(ev.data).get("reason") == "code_edited"
    ]
    last_code_edit_at = max(code_edit_times) if code_edit_times else None
    cycle_anchors = [ts for ts in (last_execute_at, last_code_edit_at) if ts is not None]
    cycle_start_at = max(cycle_anchors) if cycle_anchors else None

    def _is_current_ts(ts: datetime) -> bool:
        return cycle_start_at is None or ts >= cycle_start_at

    def _is_current(row: Run | Approval) -> bool:
        return _is_current_ts(_created(row))

    def _seen_by_run(run: Run) -> dict[str, str]:
        broker = as_dict(as_dict(run.output).get("_broker"))
        return {k: str(v) for k, v in as_dict(broker.get("remote_seed_heads")).items() if v}

    current_review_runs = [
        r for r in seed_runs if r.stage == SeedStage.REVIEW and _is_current(r)
    ]
    run_reject_times = [
        _created(r)
        for r in current_review_runs
        if as_dict(r.output).get("approved") is False
    ]

    review_approvals = [
        a
        for a in (
            await session.execute(
                select(Approval).where(
                    Approval.seed_id == seed.id,
                    Approval.stage == SeedStage.REVIEW,
                )
            )
        ).scalars().all()
        if a.seed_id == seed.id and a.stage == SeedStage.REVIEW and _is_current(a)
    ]
    human_reject_times = [
        _created(a)
        for a in review_approvals
        if a.decision in (ApprovalDecision.CHANGES_REQUESTED, ApprovalDecision.REJECTED)
    ]

    review_skip_times: list[datetime] = []
    for ev in stage_events:
        ev_ts = _as_utc(ev.occurred_at)
        if not _is_current_ts(ev_ts):
            continue
        data = as_dict(ev.data)
        if data.get("reason") != "manual_advance":
            continue
        raw_skipped = data.get("skipped_stages")
        skipped_set = (
            {str(s).strip().lower() for s in raw_skipped if str(s).strip()}
            if isinstance(raw_skipped, list)
            else set()
        )
        if SeedStage.REVIEW.value in skipped_set or str(data.get("from") or "").strip().lower() == SeedStage.REVIEW.value:
            review_skip_times.append(ev_ts)

    latest_run_reject_at = max(run_reject_times) if run_reject_times else None
    latest_human_reject_at = max(human_reject_times) if human_reject_times else None
    latest_review_skip_at = max(review_skip_times) if review_skip_times else None

    passing_candidates: list[tuple[datetime, dict[str, str]]] = [
        (_created(r), _seen_by_run(r))
        for r in current_review_runs
        if as_dict(r.output).get("approved") is True
        and _seen_by_run(r)
        and (latest_run_reject_at is None or _created(r) > latest_run_reject_at)
        and (latest_human_reject_at is None or _created(r) > latest_human_reject_at)
        and (latest_review_skip_at is None or _created(r) > latest_review_skip_at)
    ]

    for a in review_approvals:
        if a.decision != ApprovalDecision.APPROVED or getattr(a, "automatic", False):
            continue
        a_ts = _created(a)
        heads = {
            k: str(v)
            for k, v in as_dict(as_dict(a.snapshot).get("commit_heads")).items()
            if v
        }
        if (
            heads
            and (latest_run_reject_at is None or a_ts >= latest_run_reject_at)
            and (latest_human_reject_at is None or a_ts > latest_human_reject_at)
            and (latest_review_skip_at is None or a_ts >= latest_review_skip_at)
        ):
            passing_candidates.append((a_ts, heads))

    if passing_candidates:
        return max(passing_candidates, key=lambda item: item[0])[1]
    if not review_enabled:
        return next(
            (
                _seen_by_run(r)
                for r in seed_runs
                if r.stage == SeedStage.MERGE and _is_current(r) and _seen_by_run(r)
            ),
            {},
        )
    return {}
