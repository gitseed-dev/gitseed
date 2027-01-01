from datetime import UTC, datetime
from typing import Any

from gitseed_common.enums import ActivityType, ActorType, OrgRole, ProjectVisibility
from sqlalchemy import event as sa_event
from sqlalchemy import or_
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session
from sqlmodel import col, select

from gitseed_core.models.activity import Activity
from gitseed_core.models.project import Project, ProjectMember
from gitseed_core.models.seed import Seed
from gitseed_core.models.user import User
from gitseed_core.security import get_active_agent_mcp_claims
from gitseed_core.services import events as events_service
from gitseed_core.services.errors import Invalid, NotFound
from gitseed_core.services.queries import visible_project_ids

_PENDING_SSE_EVENTS_KEY = "_pending_sse_events"


@sa_event.listens_for(Session, "after_commit")
def _flush_post_commit_sse_events(session: Session) -> None:
    """Broadcast queued SSE/push-relay events only after the database transaction commits."""
    pending: list[dict[str, Any]] = session.info.pop(_PENDING_SSE_EVENTS_KEY, [])
    for envelope in pending:
        events_service.dispatch_envelope(envelope)


@sa_event.listens_for(Session, "after_rollback")
def _discard_rolled_back_sse_events(session: Session) -> None:
    """Drop uncommitted SSE/push-relay events when a transaction rolls back."""
    session.info.pop(_PENDING_SSE_EVENTS_KEY, None)


@sa_event.listens_for(Session, "after_transaction_end")
def _cleanup_top_level_sse_events(session: Session, transaction: Any) -> None:
    if getattr(transaction, "parent", None) is None:
        session.info.pop(_PENDING_SSE_EVENTS_KEY, None)


def record(
    session: AsyncSession,
    *,
    type: ActivityType,
    actor_type: ActorType,
    actor_id: str | None = None,
    project_id: str | None = None,
    seed_id: str | None = None,
    data: dict[str, Any] | None = None,
) -> Activity:
    """Append an event to the activity audit log and broadcast SSE after transaction commit."""
    event = Activity(
        occurred_at=datetime.now(UTC),
        type=type,
        actor_type=actor_type,
        actor_id=actor_id,
        project_id=project_id,
        seed_id=seed_id,
        data=data or {},
    )
    session.add(event)
    sync_sess = (
        session
        if isinstance(session, Session)
        else getattr(session, "sync_session", None)
    )
    if isinstance(sync_sess, Session):
        envelope = events_service._build_event_envelope(
            type=str(type),
            actor_type=str(actor_type),
            actor_id=actor_id,
            project_id=project_id,
            seed_id=seed_id,
            data=data or {},
        )
        sync_sess.info.setdefault(_PENDING_SSE_EVENTS_KEY, []).append(envelope)
    else:
        events_service.emit_from_sync(
            type=str(type),
            actor_type=str(actor_type),
            actor_id=actor_id,
            project_id=project_id,
            seed_id=seed_id,
            data=data or {},
        )
    return event


async def _resolve_visible_project(
    session: AsyncSession, user: User, project_id_or_slug: str
) -> Project | None:
    if project_id_or_slug.startswith("prj_"):
        project = await session.get(Project, project_id_or_slug)
    else:
        stmt_p = (
            select(Project)
            .where(Project.slug == project_id_or_slug.strip().lower())
            .order_by(col(Project.archived_at).asc().nulls_first())
        )
        project = (await session.execute(stmt_p)).scalars().first()
    if project is None:
        return None
    agent_claims = get_active_agent_mcp_claims()
    if agent_claims is not None:
        scoped_pid = agent_claims.get("project_id")
        if scoped_pid and project.id != scoped_pid:
            return None
        if scoped_pid and not agent_claims.get("actor_user_id"):
            return project
    if user.org_role == OrgRole.ADMIN or project.visibility == ProjectVisibility.PUBLIC:
        return project
    stmt = select(ProjectMember.id).where(
        ProjectMember.project_id == project.id,
        ProjectMember.user_id == user.id,
    )
    return project if (await session.scalar(stmt)) is not None else None


async def _can_view_project(
    session: AsyncSession, user: User, project_id: str
) -> bool:
    return (await _resolve_visible_project(session, user, project_id)) is not None


async def list_activity(
    session: AsyncSession,
    user: User,
    *,
    project_id: str | None = None,
    seed_id: str | None = None,
    actor_type: ActorType | None = None,
    actor_id: str | None = None,
    type: ActivityType | None = None,
    before_id: int | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[Activity]:
    """List activity events visible to the user, newest first, with cursor pagination."""
    if limit < 1 or limit > 500:
        raise Invalid("Limit must be between 1 and 500")
    if offset < 0:
        raise Invalid("Offset must be non-negative")

    stmt = select(Activity)

    org_admin_only_types = (
        ActivityType.USER_INVITED,
        ActivityType.USER_ACTIVATED,
        ActivityType.USER_SUSPENDED,
        ActivityType.USER_REACTIVATED,
        ActivityType.BACKEND_GRANTED,
        ActivityType.BACKEND_REVOKED,
        ActivityType.BACKEND_SECRET_UPDATED,
        ActivityType.PAT_CREATED,
        ActivityType.PAT_REVOKED,
    )

    agent_claims = get_active_agent_mcp_claims()
    if (
        agent_claims is not None
        and agent_claims.get("project_id")
        and project_id is None
    ):
        project_id = str(agent_claims["project_id"])

    if project_id is not None:
        project = await _resolve_visible_project(session, user, project_id)
        if project is None:
            raise NotFound("Project not found")
        stmt = stmt.where(Activity.project_id == project.id)
    elif user.org_role != OrgRole.ADMIN:
        visible_projects = visible_project_ids(user.id, include_archived=True)
        stmt = stmt.where(col(Activity.project_id).in_(visible_projects))

    if user.org_role != OrgRole.ADMIN:
        stmt = stmt.where(
            col(Activity.type).not_in(org_admin_only_types),
            or_(
                col(Activity.type) != ActivityType.SETTINGS_UPDATED,
                col(Activity.project_id).is_not(None),
            ),
        )

    if seed_id is not None:
        seed = await session.get(Seed, seed_id)
        if seed is None or not await _can_view_project(session, user, seed.project_id):
            raise NotFound("Seed not found")
        stmt = stmt.where(Activity.seed_id == seed.id)
    if actor_type is not None:
        stmt = stmt.where(Activity.actor_type == actor_type)
    if actor_id is not None:
        stmt = stmt.where(Activity.actor_id == actor_id)
    if type is not None:
        stmt = stmt.where(Activity.type == type)
    if before_id is not None:
        stmt = stmt.where(col(Activity.id) < before_id)

    stmt = stmt.order_by(col(Activity.id).desc()).offset(offset).limit(limit)
    return list((await session.execute(stmt)).scalars().all())
