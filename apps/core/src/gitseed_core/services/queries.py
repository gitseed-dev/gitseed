"""Queries shared by several services.

Only models may be imported here, so that any service can use this module
without creating an import cycle.
"""

from typing import Any

from gitseed_common.enums import (
    ROUTINE_RUN_ACTIVE_STATUSES,
    BackendType,
    OrgRole,
    ProjectVisibility,
)
from sqlalchemy import or_
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select

from gitseed_core.models.backend import Backend
from gitseed_core.models.project import (
    Project,
    ProjectBackend,
    ProjectMember,
    ProjectRepository,
)
from gitseed_core.models.routine import RoutineRun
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
