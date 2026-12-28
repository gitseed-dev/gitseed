import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from gitseed_common.enums import (
    ActivityType,
    ActorType,
    AgentKind,
    ProjectRole,
    SeedAutonomy,
    SeedStage,
    SeedStatus,
)
from sqlalchemy import delete, func, or_
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select

from gitseed_core.models.agent import Agent
from gitseed_core.models.policy import (
    DEFAULT_POLICY_DEFINITION_ID,
    Policy,
    PolicyDefinition,
    ProjectPolicy,
)
from gitseed_core.models.project import Project
from gitseed_core.models.seed import Seed
from gitseed_core.models.user import User
from gitseed_core.services.activity import record
from gitseed_core.services.errors import Conflict, Invalid, NotFound
from gitseed_core.services.projects import get_project, require_project_maintainer

STAGE_ORDER: tuple[SeedStage, ...] = (
    SeedStage.IDEATE,
    SeedStage.PLAN,
    SeedStage.EXECUTE,
    SeedStage.REVIEW,
    SeedStage.MERGE,
)

POLICY_OVERRIDE_FIELDS: tuple[str, ...] = (
    "enabled",
    "agent_id",
    "requires_approval",
    "min_approvers",
    "min_approver_role",
    "allow_auto_approve",
    "allow_self_approval",
    "allow_second_opinions",
    "max_attempts",
    "timeout_minutes",
    "min_acceptance_criteria",
    "max_acceptance_criteria",
    "max_tasks",
)

DEFAULT_ORG_STAGE_POLICIES: dict[SeedStage, dict[str, Any]] = {
    SeedStage.IDEATE: {
        "enabled": True,
        "requires_approval": True,
        "min_approvers": 1,
        "min_approver_role": ProjectRole.DEVELOPER,
        "allow_auto_approve": True,
        "allow_self_approval": True,
        "allow_second_opinions": True,
        "max_attempts": 3,
        "timeout_minutes": 30,
        "min_acceptance_criteria": 1,
        "max_acceptance_criteria": 6,
    },
    SeedStage.PLAN: {
        "enabled": True,
        "requires_approval": True,
        "min_approvers": 1,
        "min_approver_role": ProjectRole.DEVELOPER,
        "allow_auto_approve": True,
        "allow_self_approval": True,
        "allow_second_opinions": True,
        "max_attempts": 3,
        "timeout_minutes": 30,
        "max_tasks": 5,
    },
    SeedStage.EXECUTE: {
        "enabled": True,
        "requires_approval": False,
        "min_approvers": 1,
        "min_approver_role": ProjectRole.DEVELOPER,
        "allow_auto_approve": True,
        "allow_self_approval": True,
        "allow_second_opinions": False,
        "max_attempts": 3,
        "timeout_minutes": 60,
    },
    SeedStage.REVIEW: {
        "enabled": True,
        "requires_approval": True,
        "min_approvers": 1,
        "min_approver_role": ProjectRole.MAINTAINER,
        "allow_auto_approve": True,
        "allow_self_approval": True,
        "allow_second_opinions": True,
        "max_attempts": 2,
        "timeout_minutes": 30,
    },
    SeedStage.MERGE: {
        "enabled": True,
        "requires_approval": True,
        "min_approvers": 1,
        "min_approver_role": ProjectRole.MAINTAINER,
        "allow_auto_approve": False,
        "allow_self_approval": True,
        "allow_second_opinions": False,
        "max_attempts": 1,
        "timeout_minutes": 15,
    },
}

_POLICY_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,62}$")


def _slugify_policy_name(value: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", value.strip().lower()).strip("-")
    if not slug:
        slug = "policy"
    if len(slug) == 1:
        slug = f"{slug}-policy"
    return slug[:63].rstrip("-")


def _validate_policy_slug(slug: str) -> str:
    cleaned = slug.strip().lower()
    if not _POLICY_SLUG_RE.match(cleaned):
        raise Invalid(
            "Policy slug must be 2-63 characters, start with a lowercase letter or digit, "
            "and contain only lowercase letters, digits, and hyphens"
        )
    return cleaned


def _is_live_async_session(session: AsyncSession) -> bool:
    return isinstance(session, AsyncSession)


@dataclass(frozen=True)
class EffectiveStagePolicy:
    id: str | None
    project_id: str | None
    stage: SeedStage
    enabled: bool
    agent_id: str | None
    requires_approval: bool
    min_approvers: int
    min_approver_role: ProjectRole
    allow_auto_approve: bool
    allow_self_approval: bool
    max_attempts: int
    timeout_minutes: int
    allow_second_opinions: bool = False
    min_acceptance_criteria: int | None = None
    max_acceptance_criteria: int | None = None
    max_tasks: int | None = None
    overridden_fields: list[str] = field(default_factory=list)
    instructions: str | None = None
    inherited_instructions: str | None = None
    updated_at: datetime | None = None
    updated_by: str | None = None
    policy_id: str | None = None
    policy_slug: str | None = None
    policy_name: str | None = None

    def needs_human_gate(self, autonomy: SeedAutonomy, *, streamlined: bool) -> bool:
        """Return whether a person must approve this stage at the given autonomy level.

        `streamlined` lets a supervised seed on the streamlined track skip the gate.
        """
        if autonomy == SeedAutonomy.MANUAL:
            return True
        if not self.requires_approval:
            return False
        if autonomy == SeedAutonomy.SUPERVISED:
            return not streamlined
        return autonomy == SeedAutonomy.AUTONOMOUS and not self.allow_auto_approve

    @property
    def combined_instructions(self) -> str | None:
        """Org stage instructions followed by the project's (both optional)."""
        parts = [
            p.strip()
            for p in (self.inherited_instructions, self.instructions)
            if p and p.strip()
        ]
        return "\n\n".join(parts) or None


def _validate_policy_rules(
    stage: SeedStage,
    *,
    enabled: bool | None,
    min_approver_role: ProjectRole | None,
    allow_second_opinions: bool | None = None,
    min_acceptance_criteria: int | None = None,
    max_acceptance_criteria: int | None = None,
    max_tasks: int | None = None,
) -> None:
    if stage in (SeedStage.EXECUTE, SeedStage.MERGE) and enabled is False:
        raise Invalid(f"Stage '{str(stage)}' is required and cannot be disabled")
    if stage in (SeedStage.EXECUTE, SeedStage.MERGE) and allow_second_opinions is True:
        raise Invalid(
            f"Second opinions are only supported on 'ideate', 'plan', and 'review' (not '{str(stage)}')"
        )
    if min_approver_role == ProjectRole.VIEWER:
        raise Invalid("min_approver_role must be 'maintainer' or 'developer'")
    if stage != SeedStage.IDEATE and (
        min_acceptance_criteria is not None or max_acceptance_criteria is not None
    ):
        raise Invalid(
            "min_acceptance_criteria and max_acceptance_criteria only apply to the 'ideate' stage"
        )
    if stage != SeedStage.PLAN and max_tasks is not None:
        raise Invalid("max_tasks only applies to the 'plan' stage")
    if (
        min_acceptance_criteria is not None
        and max_acceptance_criteria is not None
        and min_acceptance_criteria > max_acceptance_criteria
    ):
        raise Invalid("min_acceptance_criteria cannot exceed max_acceptance_criteria")


async def find_active_agent(session: AsyncSession, id_or_handle: str) -> Agent:
    """Return an unarchived agent by id or `@handle`."""
    agent = await session.get(Agent, id_or_handle)
    if agent is None and not id_or_handle.startswith("agt_"):
        clean_handle = id_or_handle.strip().lstrip("@").lower()
        if clean_handle:
            agent = (
                await session.execute(
                    select(Agent).where(
                        col(Agent.archived_at).is_(None),
                        col(Agent.handle) == clean_handle,
                    )
                )
            ).scalars().first()
    if agent is None or agent.archived_at is not None:
        raise NotFound("Agent not found")
    return agent


async def _validate_stage_agent(
    session: AsyncSession, agent_id: str | None
) -> str | None:
    if agent_id is None:
        return None
    agent = await find_active_agent(session, agent_id)
    if agent.kind != AgentKind.STAGE:
        raise Invalid("Only stage agents (kind='stage') can be assigned to stage policies")
    return agent.id


async def ensure_default_policy_definition(
    session: AsyncSession, *, commit_if_created: bool = False
) -> PolicyDefinition:
    """Idempotently ensure the org-default named Policy (`Default`) exists."""
    existing_default = (
        await session.execute(
            select(PolicyDefinition)
            .where(
                col(PolicyDefinition.archived_at).is_(None),
                PolicyDefinition.is_org_default.is_(True),  # type: ignore[attr-defined]
            )
            .limit(1)
        )
    ).scalar_one_or_none()
    if isinstance(existing_default, PolicyDefinition):
        return existing_default

    by_id_or_slug = (
        await session.execute(
            select(PolicyDefinition)
            .where(
                or_(
                    col(PolicyDefinition.id) == DEFAULT_POLICY_DEFINITION_ID,
                    col(PolicyDefinition.slug) == "default",
                )
            )
            .order_by(col(PolicyDefinition.archived_at).asc().nulls_first())
            .limit(1)
        )
    ).scalars().first()

    now = datetime.now(UTC)
    if isinstance(by_id_or_slug, PolicyDefinition):
        by_id_or_slug.archived_at = None
        by_id_or_slug.archived_by = None
        by_id_or_slug.is_org_default = True
        by_id_or_slug.updated_at = now
        if commit_if_created:
            await session.commit()
        else:
            await session.flush()
        return by_id_or_slug

    if not _is_live_async_session(session) and by_id_or_slug is not None:
        return PolicyDefinition(
            id=DEFAULT_POLICY_DEFINITION_ID,
            name="Default",
            slug="default",
            description="Organization default 5-stage SDLC policy",
            is_org_default=True,
            created_at=now,
            updated_at=now,
        )

    created = PolicyDefinition(
        id=DEFAULT_POLICY_DEFINITION_ID,
        name="Default",
        slug="default",
        description="Organization default 5-stage SDLC policy",
        is_org_default=True,
        created_at=now,
        updated_at=now,
    )
    session.add(created)
    if commit_if_created:
        await session.commit()
    else:
        await session.flush()
    return created


async def resolve_policy_definition(
    session: AsyncSession, policy_id_or_slug: str | None
) -> PolicyDefinition:
    """Resolve an active PolicyDefinition by ID, slug, or default when None."""
    if not policy_id_or_slug or policy_id_or_slug.strip().lower() in (
        "default",
        DEFAULT_POLICY_DEFINITION_ID.lower(),
    ):
        if not policy_id_or_slug:
            return await ensure_default_policy_definition(session)
        cleaned = policy_id_or_slug.strip()
        stmt = select(PolicyDefinition).where(
            col(PolicyDefinition.archived_at).is_(None),
            or_(
                col(PolicyDefinition.id) == cleaned,
                col(PolicyDefinition.slug) == cleaned.lower(),
            ),
        )
        found = (await session.execute(stmt)).scalars().first()
        if isinstance(found, PolicyDefinition):
            return found
        return await ensure_default_policy_definition(session)

    cleaned = policy_id_or_slug.strip()
    if cleaned.startswith("plc_"):
        pdef = await session.get(PolicyDefinition, cleaned)
        if isinstance(pdef, PolicyDefinition) and pdef.archived_at is None:
            return pdef
    stmt = select(PolicyDefinition).where(
        col(PolicyDefinition.archived_at).is_(None),
        or_(
            col(PolicyDefinition.id) == cleaned,
            col(PolicyDefinition.slug) == cleaned.lower(),
        ),
    )
    pdef = (await session.execute(stmt)).scalars().first()
    if not isinstance(pdef, PolicyDefinition):
        raise NotFound(f"Policy '{cleaned}' not found")
    return pdef


async def _resolve_org_default_policy_meta(
    session: AsyncSession,
) -> tuple[str, str, str]:
    """Return `(id, slug, name)` for the active Org Default Policy."""
    if not _is_live_async_session(session):
        return (DEFAULT_POLICY_DEFINITION_ID, "default", "Default")
    pdef = await ensure_default_policy_definition(session)
    return (pdef.id, pdef.slug, pdef.name)


async def resolve_project_default_policy_id(
    session: AsyncSession, project_id: str
) -> str:
    """Return the `policy_id` marked `is_default=True` for `project_id`, falling back to Org Default."""
    if not _is_live_async_session(session):
        return DEFAULT_POLICY_DEFINITION_ID
    pid = (
        await session.execute(
            select(ProjectPolicy.policy_id)
            .join(
                PolicyDefinition,
                col(PolicyDefinition.id) == col(ProjectPolicy.policy_id),
            )
            .where(
                ProjectPolicy.project_id == project_id,
                col(PolicyDefinition.archived_at).is_(None),
            )
            .order_by(
                col(ProjectPolicy.is_default).desc(),
                col(ProjectPolicy.position).asc(),
            )
            .limit(1)
        )
    ).scalars().first()
    if isinstance(pid, str) and pid.startswith("plc_"):
        return pid
    org_id, _, _ = await _resolve_org_default_policy_meta(session)
    return org_id


async def _resolve_target_policy_meta(
    session: AsyncSession,
    *,
    project_id: str | None = None,
    policy_id: str | None = None,
    fallback_on_missing: bool = False,
) -> tuple[str | None, str | None, str | None]:
    """Resolve `(policy_definition_id, slug, name)` for org or project stage policy queries."""
    if policy_id is None and not _is_live_async_session(session):
        return (None, "default" if project_id is None else None, "Default" if project_id is None else None)
    eff_pid = (
        policy_id
        or (
            await resolve_project_default_policy_id(session, project_id)
            if project_id is not None
            else None
        )
    )
    try:
        pdef = await resolve_policy_definition(session, eff_pid)
    except NotFound:
        if not fallback_on_missing:
            raise
        pdef = await ensure_default_policy_definition(session)
    return (pdef.id, pdef.slug, pdef.name)


def _policy_def_where_clause(target_policy_id: str | None) -> Any:
    if not target_policy_id or target_policy_id == DEFAULT_POLICY_DEFINITION_ID:
        return or_(
            col(Policy.policy_definition_id).is_(None),
            col(Policy.policy_definition_id) == DEFAULT_POLICY_DEFINITION_ID,
        )
    return col(Policy.policy_definition_id) == target_policy_id


async def _get_project_stage_override(
    session: AsyncSession, project_id: str, stage: SeedStage, policy_def_id: str | None
) -> Policy | None:
    """Return the project's own policy row for a stage, if it has one."""
    stmt = select(Policy).where(
        Policy.project_id == project_id,
        Policy.stage == stage,
        _policy_def_where_clause(policy_def_id),
    )
    return (await session.execute(stmt)).scalar_one_or_none()


async def ensure_org_policies(
    session: AsyncSession,
    *,
    commit_if_created: bool = False,
    policy_definition_id: str | None = None,
) -> dict[SeedStage, Policy]:
    """Fetch all 5 org-level stage rows for a Policy, creating any missing defaults."""
    target_def_id = policy_definition_id
    if target_def_id is None and _is_live_async_session(session):
        pdef = await ensure_default_policy_definition(session)
        target_def_id = pdef.id

    rows = (
        await session.execute(
            select(Policy).where(
                col(Policy.project_id).is_(None),
                _policy_def_where_clause(target_def_id),
            )
        )
    ).scalars().all()
    by_stage: dict[SeedStage, Policy] = {
        r.stage: r for r in rows if isinstance(r, Policy) or hasattr(r, "stage")
    }

    created = False
    now = datetime.now(UTC)
    for stage in STAGE_ORDER:
        if stage not in by_stage:
            defaults = DEFAULT_ORG_STAGE_POLICIES[stage]
            pol = Policy(
                policy_definition_id=target_def_id,
                project_id=None,
                stage=stage,
                enabled=defaults["enabled"],
                agent_id=None,
                requires_approval=defaults["requires_approval"],
                min_approvers=defaults["min_approvers"],
                min_approver_role=defaults["min_approver_role"],
                allow_auto_approve=defaults["allow_auto_approve"],
                allow_self_approval=defaults["allow_self_approval"],
                allow_second_opinions=defaults["allow_second_opinions"],
                max_attempts=defaults["max_attempts"],
                timeout_minutes=defaults["timeout_minutes"],
                min_acceptance_criteria=defaults.get("min_acceptance_criteria"),
                max_acceptance_criteria=defaults.get("max_acceptance_criteria"),
                max_tasks=defaults.get("max_tasks"),
                created_at=now,
                updated_at=now,
            )
            session.add(pol)
            by_stage[stage] = pol
            created = True
        else:
            existing_pol = by_stage[stage]
            row_mutated = False
            if (
                target_def_id is not None
                and getattr(existing_pol, "policy_definition_id", None) is None
                and _is_live_async_session(session)
            ):
                existing_pol.policy_definition_id = target_def_id
                row_mutated = True
            if (
                existing_pol.updated_by is None
                and existing_pol.allow_self_approval is False
                and DEFAULT_ORG_STAGE_POLICIES[stage]["allow_self_approval"] is True
            ):
                existing_pol.allow_self_approval = True
                row_mutated = True
            if existing_pol.allow_second_opinions is None:
                existing_pol.allow_second_opinions = bool(
                    DEFAULT_ORG_STAGE_POLICIES[stage]["allow_second_opinions"]
                )
                row_mutated = True
            if row_mutated:
                existing_pol.updated_at = now
                created = True

    if created:
        if commit_if_created:
            await session.commit()
        else:
            await session.flush()

    return by_stage


def _merge_stage_policy(
    stage: SeedStage,
    org_pol: Policy,
    proj_pol: Policy | None,
    *,
    project_id: str | None = None,
    policy_id: str | None = None,
    policy_slug: str | None = None,
    policy_name: str | None = None,
) -> EffectiveStagePolicy:
    defaults = DEFAULT_ORG_STAGE_POLICIES[stage]
    overridden: list[str] = []

    def _pick(attr: str) -> Any:
        org_val = getattr(org_pol, attr)
        inherited = org_val if org_val is not None else defaults.get(attr)
        if proj_pol is not None and getattr(proj_pol, attr) is not None:
            val = getattr(proj_pol, attr)
            if _norm(val) != _norm(inherited):
                overridden.append(attr)
            return val
        return inherited

    enabled = bool(_pick("enabled"))
    agent_id: str | None = _pick("agent_id")
    requires_approval = bool(_pick("requires_approval"))
    min_approvers = int(_pick("min_approvers"))
    min_approver_role = ProjectRole(_pick("min_approver_role"))
    allow_auto_approve = bool(_pick("allow_auto_approve"))
    allow_self_approval = bool(_pick("allow_self_approval"))
    allow_second_opinions = (
        False
        if stage in (SeedStage.EXECUTE, SeedStage.MERGE)
        else bool(_pick("allow_second_opinions"))
    )
    max_attempts = int(_pick("max_attempts"))
    timeout_minutes = int(_pick("timeout_minutes"))
    min_acceptance_criteria: int | None = (
        int(_pick("min_acceptance_criteria")) if stage == SeedStage.IDEATE else None
    )
    max_acceptance_criteria: int | None = (
        int(_pick("max_acceptance_criteria")) if stage == SeedStage.IDEATE else None
    )
    max_tasks: int | None = (
        int(_pick("max_tasks")) if stage == SeedStage.PLAN else None
    )

    target_row = proj_pol if proj_pol is not None else org_pol
    eff_policy_id = policy_id or getattr(org_pol, "policy_definition_id", None)
    return EffectiveStagePolicy(
        id=target_row.id,
        project_id=project_id,
        stage=stage,
        enabled=enabled,
        agent_id=agent_id,
        requires_approval=requires_approval,
        min_approvers=min_approvers,
        min_approver_role=min_approver_role,
        allow_auto_approve=allow_auto_approve,
        allow_self_approval=allow_self_approval,
        allow_second_opinions=allow_second_opinions,
        max_attempts=max_attempts,
        timeout_minutes=timeout_minutes,
        min_acceptance_criteria=min_acceptance_criteria,
        max_acceptance_criteria=max_acceptance_criteria,
        max_tasks=max_tasks,
        overridden_fields=overridden,
        instructions=(
            proj_pol.instructions
            if proj_pol is not None
            else (None if project_id else org_pol.instructions)
        ),
        inherited_instructions=(org_pol.instructions if project_id else None),
        updated_at=target_row.updated_at,
        updated_by=target_row.updated_by,
        policy_id=eff_policy_id,
        policy_slug=policy_slug,
        policy_name=policy_name,
    )


def _norm(value: Any) -> Any:
    """Comparable form of a policy value (enums vs their string values)."""
    return getattr(value, "value", value)


async def get_effective_stage_policy(
    session: AsyncSession,
    project_id: str,
    stage: SeedStage,
    *,
    policy_id: str | None = None,
) -> EffectiveStagePolicy:
    """Resolve effective stage policy for a project, stage, and optional named Policy."""
    target_def_id, p_slug, p_name = await _resolve_target_policy_meta(
        session,
        project_id=project_id,
        policy_id=policy_id,
        fallback_on_missing=True,
    )

    rows = (
        await session.execute(
            select(Policy).where(
                Policy.stage == stage,
                _policy_def_where_clause(target_def_id),
                or_(
                    col(Policy.project_id).is_(None),
                    col(Policy.project_id) == project_id,
                ),
            )
        )
    ).scalars().all()

    org_pol = next((r for r in rows if r.project_id is None), None)
    if org_pol is None:
        org_map = await ensure_org_policies(
            session, policy_definition_id=target_def_id
        )
        org_pol = org_map[stage]
    proj_pol = next((r for r in rows if r.project_id == project_id), None)

    return _merge_stage_policy(
        stage,
        org_pol,
        proj_pol,
        project_id=project_id,
        policy_id=target_def_id,
        policy_slug=p_slug,
        policy_name=p_name,
    )


async def next_enabled_stage(
    session: AsyncSession,
    project_id: str,
    current_stage: SeedStage,
    *,
    policy_id: str | None = None,
) -> SeedStage | None:
    """Return the next enabled stage after `current_stage`, or None if at MERGE."""
    idx = STAGE_ORDER.index(current_stage)
    for candidate in STAGE_ORDER[idx + 1 :]:
        pol = await get_effective_stage_policy(
            session, project_id, candidate, policy_id=policy_id
        )
        if pol.enabled or candidate in (SeedStage.EXECUTE, SeedStage.MERGE):
            return candidate
    return None


async def first_enabled_stage(
    session: AsyncSession,
    project_id: str,
    *,
    policy_id: str | None = None,
) -> SeedStage:
    """Return the first enabled stage in `STAGE_ORDER` for a project (and optional policy)."""
    for candidate in STAGE_ORDER:
        pol = await get_effective_stage_policy(
            session, project_id, candidate, policy_id=policy_id
        )
        if pol.enabled or candidate in (SeedStage.EXECUTE, SeedStage.MERGE):
            return candidate
    return SeedStage.EXECUTE


async def list_org_policies(
    session: AsyncSession,
    *,
    policy_id: str | None = None,
) -> list[EffectiveStagePolicy]:
    """List all 5 organization stage policies for a named Policy (defaults to Org Default)."""
    target_def_id, p_slug, p_name = await _resolve_target_policy_meta(
        session, policy_id=policy_id
    )

    org_map = await ensure_org_policies(
        session,
        commit_if_created=True,
        policy_definition_id=target_def_id,
    )
    return [
        _merge_stage_policy(
            s,
            org_map[s],
            None,
            project_id=None,
            policy_id=target_def_id,
            policy_slug=p_slug,
            policy_name=p_name,
        )
        for s in STAGE_ORDER
    ]


async def update_org_policy(
    session: AsyncSession,
    admin: User,
    stage: SeedStage,
    *,
    policy_id: str | None = None,
    enabled: bool | None = None,
    agent_id: str | None = None,
    requires_approval: bool | None = None,
    min_approvers: int | None = None,
    min_approver_role: ProjectRole | None = None,
    allow_auto_approve: bool | None = None,
    allow_self_approval: bool | None = None,
    allow_second_opinions: bool | None = None,
    max_attempts: int | None = None,
    timeout_minutes: int | None = None,
    min_acceptance_criteria: int | None = None,
    max_acceptance_criteria: int | None = None,
    max_tasks: int | None = None,
    instructions: str | None = None,
    fields_set: set[str] | None = None,
) -> EffectiveStagePolicy:
    """Update a stage rule within a named Policy (defaults to Org Default) and record policy.updated."""
    fields = fields_set or set()
    _validate_policy_rules(
        stage,
        enabled=enabled,
        min_approver_role=min_approver_role,
        allow_second_opinions=allow_second_opinions,
        min_acceptance_criteria=min_acceptance_criteria,
        max_acceptance_criteria=max_acceptance_criteria,
        max_tasks=max_tasks,
    )

    stage_bound_fields = {"min_acceptance_criteria", "max_acceptance_criteria", "max_tasks"}
    non_nullable = set(POLICY_OVERRIDE_FIELDS) - {"agent_id"} - stage_bound_fields
    for field_name in fields & non_nullable:
        if locals().get(field_name) is None:
            raise Invalid(f"Organization default policy field '{field_name}' cannot be null")
    if stage == SeedStage.IDEATE:
        for field_name in fields & {"min_acceptance_criteria", "max_acceptance_criteria"}:
            if locals().get(field_name) is None:
                raise Invalid(f"Organization default policy field '{field_name}' cannot be null")
    if stage == SeedStage.PLAN and "max_tasks" in fields and max_tasks is None:
        raise Invalid("Organization default policy field 'max_tasks' cannot be null")

    if "agent_id" in fields:
        agent_id = await _validate_stage_agent(session, agent_id)

    target_def_id, p_slug, p_name = await _resolve_target_policy_meta(
        session, policy_id=policy_id
    )

    org_map = await ensure_org_policies(session, policy_definition_id=target_def_id)
    pol = org_map[stage]

    if stage == SeedStage.IDEATE:
        defaults = DEFAULT_ORG_STAGE_POLICIES[stage]
        eff_min = (
            min_acceptance_criteria
            if min_acceptance_criteria is not None
            else (
                pol.min_acceptance_criteria
                if pol.min_acceptance_criteria is not None
                else int(defaults["min_acceptance_criteria"])
            )
        )
        eff_max = (
            max_acceptance_criteria
            if max_acceptance_criteria is not None
            else (
                pol.max_acceptance_criteria
                if pol.max_acceptance_criteria is not None
                else int(defaults["max_acceptance_criteria"])
            )
        )
        if eff_min > eff_max:
            raise Invalid("min_acceptance_criteria cannot exceed max_acceptance_criteria")

    changed: dict[str, Any] = {}
    if enabled is not None:
        pol.enabled = enabled
        changed["enabled"] = enabled
    if "agent_id" in fields:
        pol.agent_id = agent_id
        changed["agent_id"] = agent_id
    if requires_approval is not None:
        pol.requires_approval = requires_approval
        changed["requires_approval"] = requires_approval
    if min_approvers is not None:
        pol.min_approvers = min_approvers
        changed["min_approvers"] = min_approvers
    if min_approver_role is not None:
        pol.min_approver_role = min_approver_role
        changed["min_approver_role"] = str(min_approver_role)
    if allow_auto_approve is not None:
        pol.allow_auto_approve = allow_auto_approve
        changed["allow_auto_approve"] = allow_auto_approve
    if allow_self_approval is not None:
        pol.allow_self_approval = allow_self_approval
        changed["allow_self_approval"] = allow_self_approval
    if allow_second_opinions is not None:
        pol.allow_second_opinions = allow_second_opinions
        changed["allow_second_opinions"] = allow_second_opinions
    if max_attempts is not None:
        pol.max_attempts = max_attempts
        changed["max_attempts"] = max_attempts
    if timeout_minutes is not None:
        pol.timeout_minutes = timeout_minutes
        changed["timeout_minutes"] = timeout_minutes
    if min_acceptance_criteria is not None and stage == SeedStage.IDEATE:
        pol.min_acceptance_criteria = min_acceptance_criteria
        changed["min_acceptance_criteria"] = min_acceptance_criteria
    if max_acceptance_criteria is not None and stage == SeedStage.IDEATE:
        pol.max_acceptance_criteria = max_acceptance_criteria
        changed["max_acceptance_criteria"] = max_acceptance_criteria
    if max_tasks is not None and stage == SeedStage.PLAN:
        pol.max_tasks = max_tasks
        changed["max_tasks"] = max_tasks
    if "instructions" in fields:
        new_text = (instructions or "").strip() or None
        if new_text != pol.instructions:
            pol.instructions = new_text
            changed["instructions"] = "updated" if new_text else "cleared"

    now = datetime.now(UTC)
    pol.updated_at = now
    pol.updated_by = admin.id

    if changed:
        activity_data: dict[str, Any] = {"stage": str(stage), "changes": changed}
        if target_def_id:
            activity_data["policy_id"] = target_def_id
        if p_slug:
            activity_data["policy_slug"] = p_slug
        record(
            session,
            type=ActivityType.POLICY_UPDATED,
            actor_type=ActorType.USER,
            actor_id=admin.id,
            project_id=None,
            data=activity_data,
        )

    await session.commit()
    await session.refresh(pol)
    return _merge_stage_policy(
        stage,
        pol,
        None,
        project_id=None,
        policy_id=target_def_id,
        policy_slug=p_slug,
        policy_name=p_name,
    )


async def list_project_policies(
    session: AsyncSession,
    actor: User,
    project_id_or_slug: str,
    *,
    policy_id: str | None = None,
) -> list[EffectiveStagePolicy]:
    """List all 5 stage policies for a project (effective values + overridden_fields)."""
    project = await get_project(session, actor, project_id_or_slug)
    target_def_id, p_slug, p_name = await _resolve_target_policy_meta(
        session, project_id=project.id, policy_id=policy_id
    )

    org_map = await ensure_org_policies(
        session,
        commit_if_created=True,
        policy_definition_id=target_def_id,
    )

    proj_rows = (
        await session.execute(
            select(Policy).where(
                Policy.project_id == project.id,
                _policy_def_where_clause(target_def_id),
            )
        )
    ).scalars().all()
    proj_map: dict[SeedStage, Policy] = {r.stage: r for r in proj_rows}

    return [
        _merge_stage_policy(
            s,
            org_map[s],
            proj_map.get(s),
            project_id=project.id,
            policy_id=target_def_id,
            policy_slug=p_slug,
            policy_name=p_name,
        )
        for s in STAGE_ORDER
    ]


async def update_project_policy(
    session: AsyncSession,
    actor: User,
    project_id_or_slug: str,
    stage: SeedStage,
    *,
    policy_id: str | None = None,
    enabled: bool | None = None,
    agent_id: str | None = None,
    requires_approval: bool | None = None,
    min_approvers: int | None = None,
    min_approver_role: ProjectRole | None = None,
    allow_auto_approve: bool | None = None,
    allow_self_approval: bool | None = None,
    allow_second_opinions: bool | None = None,
    max_attempts: int | None = None,
    timeout_minutes: int | None = None,
    min_acceptance_criteria: int | None = None,
    max_acceptance_criteria: int | None = None,
    max_tasks: int | None = None,
    instructions: str | None = None,
    fields_set: set[str] | None = None,
) -> EffectiveStagePolicy:
    """Create or update project-level policy overrides for a stage and record policy.updated."""
    project = await require_project_maintainer(session, actor, project_id_or_slug)
    fields = fields_set or set()

    _validate_policy_rules(
        stage,
        enabled=enabled,
        min_approver_role=min_approver_role,
        allow_second_opinions=allow_second_opinions,
        min_acceptance_criteria=min_acceptance_criteria,
        max_acceptance_criteria=max_acceptance_criteria,
        max_tasks=max_tasks,
    )
    if "agent_id" in fields and agent_id is not None:
        agent_id = await _validate_stage_agent(session, agent_id)

    target_def_id, p_slug, p_name = await _resolve_target_policy_meta(
        session, project_id=project.id, policy_id=policy_id
    )

    org_map = await ensure_org_policies(session, policy_definition_id=target_def_id)
    org_pol = org_map[stage]

    proj_pol = await _get_project_stage_override(
        session, project.id, stage, target_def_id
    )

    now = datetime.now(UTC)
    if proj_pol is None:
        proj_pol = Policy(
            policy_definition_id=target_def_id,
            project_id=project.id,
            stage=stage,
            created_by=actor.id,
            created_at=now,
            updated_at=now,
            updated_by=actor.id,
        )
        session.add(proj_pol)

    updates: dict[str, Any] = {
        "enabled": enabled,
        "agent_id": agent_id,
        "requires_approval": requires_approval,
        "min_approvers": min_approvers,
        "min_approver_role": min_approver_role,
        "allow_auto_approve": allow_auto_approve,
        "allow_self_approval": allow_self_approval,
        "allow_second_opinions": allow_second_opinions,
        "max_attempts": max_attempts,
        "timeout_minutes": timeout_minutes,
        "min_acceptance_criteria": min_acceptance_criteria,
        "max_acceptance_criteria": max_acceptance_criteria,
        "max_tasks": max_tasks,
    }

    changed: dict[str, Any] = {}
    defaults = DEFAULT_ORG_STAGE_POLICIES[stage]
    for attr in POLICY_OVERRIDE_FIELDS:
        if attr in fields:
            val = updates[attr]
            org_val = getattr(org_pol, attr)
            inherited = org_val if org_val is not None else defaults.get(attr)
            stored = None if val is not None and _norm(val) == _norm(inherited) else val
            if _norm(getattr(proj_pol, attr)) != _norm(stored):
                changed[attr] = str(val) if isinstance(val, ProjectRole) else val
            setattr(proj_pol, attr, stored)

    if stage == SeedStage.IDEATE:
        merged_preview = _merge_stage_policy(
            stage,
            org_pol,
            proj_pol,
            project_id=project.id,
            policy_id=target_def_id,
            policy_slug=p_slug,
            policy_name=p_name,
        )
        if (
            merged_preview.min_acceptance_criteria is not None
            and merged_preview.max_acceptance_criteria is not None
            and merged_preview.min_acceptance_criteria > merged_preview.max_acceptance_criteria
        ):
            raise Invalid("min_acceptance_criteria cannot exceed max_acceptance_criteria")

    if "instructions" in fields:
        new_text = (instructions or "").strip() or None
        if new_text != proj_pol.instructions:
            proj_pol.instructions = new_text
            changed["instructions"] = "updated" if new_text else "cleared"

    proj_pol.updated_at = now
    proj_pol.updated_by = actor.id

    if proj_pol.instructions is None and all(
        getattr(proj_pol, attr) is None for attr in POLICY_OVERRIDE_FIELDS
    ):
        await session.delete(proj_pol)
        proj_pol = None

    if changed:
        activity_data: dict[str, Any] = {"stage": str(stage), "changes": changed}
        if target_def_id:
            activity_data["policy_id"] = target_def_id
        if p_slug:
            activity_data["policy_slug"] = p_slug
        record(
            session,
            type=ActivityType.POLICY_UPDATED,
            actor_type=ActorType.USER,
            actor_id=actor.id,
            project_id=project.id,
            data=activity_data,
        )

    await session.commit()
    if proj_pol is not None:
        await session.refresh(proj_pol)

    return _merge_stage_policy(
        stage,
        org_pol,
        proj_pol,
        project_id=project.id,
        policy_id=target_def_id,
        policy_slug=p_slug,
        policy_name=p_name,
    )


async def reset_project_policy(
    session: AsyncSession,
    actor: User,
    project_id_or_slug: str,
    stage: SeedStage,
    *,
    policy_id: str | None = None,
) -> EffectiveStagePolicy:
    """Delete a project's stage policy override row so it inherits 100% from the named Policy."""
    project = await require_project_maintainer(session, actor, project_id_or_slug)
    target_def_id, p_slug, p_name = await _resolve_target_policy_meta(
        session, project_id=project.id, policy_id=policy_id
    )

    org_map = await ensure_org_policies(session, policy_definition_id=target_def_id)
    org_pol = org_map[stage]

    proj_pol = await _get_project_stage_override(
        session, project.id, stage, target_def_id
    )

    if proj_pol is not None:
        await session.delete(proj_pol)
        activity_data: dict[str, Any] = {
            "stage": str(stage),
            "reset_to_org_default": True,
        }
        if target_def_id:
            activity_data["policy_id"] = target_def_id
        record(
            session,
            type=ActivityType.POLICY_UPDATED,
            actor_type=ActorType.USER,
            actor_id=actor.id,
            project_id=project.id,
            data=activity_data,
        )
        await session.commit()

    return _merge_stage_policy(
        stage,
        org_pol,
        None,
        project_id=project.id,
        policy_id=target_def_id,
        policy_slug=p_slug,
        policy_name=p_name,
    )


# ---------------------------------------------------------------------------
# Named Higher-Level Policies (CRUD + Backend Auto-Provisioning + Projects)
# ---------------------------------------------------------------------------


async def _serialize_policy_definition(
    session: AsyncSession,
    pdef: PolicyDefinition,
    *,
    project_count_map: dict[str, int] | None = None,
) -> dict[str, Any]:
    org_map = await ensure_org_policies(
        session, policy_definition_id=pdef.id
    )
    stages = [
        _merge_stage_policy(
            s,
            org_map[s],
            None,
            project_id=None,
            policy_id=pdef.id,
            policy_slug=pdef.slug,
            policy_name=pdef.name,
        )
        for s in STAGE_ORDER
    ]
    if project_count_map is not None:
        proj_cnt = project_count_map.get(pdef.id, 0)
    else:
        proj_cnt = int(
            (
                await session.scalar(
                    select(func.count(func.distinct(ProjectPolicy.project_id)))
                    .select_from(ProjectPolicy)
                    .join(Project, col(Project.id) == col(ProjectPolicy.project_id))
                    .where(
                        ProjectPolicy.policy_id == pdef.id,
                        col(Project.archived_at).is_(None),
                    )
                )
            )
            or 0
        )
    return {
        "id": pdef.id,
        "slug": pdef.slug,
        "name": pdef.name,
        "description": pdef.description or "",
        "is_org_default": bool(pdef.is_org_default),
        "source_backend_id": pdef.source_backend_id,
        "project_count": proj_cnt,
        "stages": stages,
        "archived_at": pdef.archived_at,
        "created_at": pdef.created_at,
        "created_by": pdef.created_by,
        "updated_at": pdef.updated_at,
        "updated_by": pdef.updated_by,
    }


async def list_policy_definitions(
    session: AsyncSession,
    *,
    include_archived: bool = False,
) -> list[dict[str, Any]]:
    """List all named top-level Policies, ordered with Org Default first."""
    await ensure_default_policy_definition(session, commit_if_created=True)
    stmt = select(PolicyDefinition)
    if not include_archived:
        stmt = stmt.where(col(PolicyDefinition.archived_at).is_(None))
    stmt = stmt.order_by(
        col(PolicyDefinition.is_org_default).desc(),
        col(PolicyDefinition.created_at).asc(),
    )
    defs = list((await session.execute(stmt)).scalars().all())

    counts_rows = (
        await session.execute(
            select(
                ProjectPolicy.policy_id,
                func.count(func.distinct(ProjectPolicy.project_id)),
            )
            .join(Project, col(Project.id) == col(ProjectPolicy.project_id))
            .where(col(Project.archived_at).is_(None))
            .group_by(col(ProjectPolicy.policy_id))
        )
    ).all()
    count_map = {str(pid): int(cnt) for pid, cnt in counts_rows}

    result = [
        await _serialize_policy_definition(session, pdef, project_count_map=count_map)
        for pdef in defs
    ]
    await session.commit()
    return result


async def get_policy_definition_detail(
    session: AsyncSession,
    policy_id_or_slug: str,
) -> dict[str, Any]:
    pdef = await resolve_policy_definition(session, policy_id_or_slug)
    return await _serialize_policy_definition(session, pdef)


async def _ensure_policy_slug_available(
    session: AsyncSession,
    slug: str,
    *,
    exclude_id: str | None = None,
) -> None:
    stmt = select(PolicyDefinition).where(
        PolicyDefinition.slug == slug,
        col(PolicyDefinition.archived_at).is_(None),
    )
    if exclude_id is not None:
        stmt = stmt.where(PolicyDefinition.id != exclude_id)
    existing = (await session.execute(stmt)).scalars().first()
    if existing is not None:
        raise Conflict(f"An active policy with slug '{slug}' already exists")


async def create_policy_definition(
    session: AsyncSession,
    admin: User,
    *,
    name: str,
    slug: str | None = None,
    description: str = "",
    is_org_default: bool = False,
    clone_from_policy_id: str | None = None,
    stage_agents: dict[SeedStage, str | None] | None = None,
    source_backend_id: str | None = None,
) -> dict[str, Any]:
    """Create a new named Policy (cloning governance defaults and optionally setting stage agents)."""
    default_def = await ensure_default_policy_definition(session)
    resolved_slug = _validate_policy_slug(
        slug if slug else _slugify_policy_name(name)
    )
    await _ensure_policy_slug_available(session, resolved_slug)

    source_def = (
        await resolve_policy_definition(session, clone_from_policy_id)
        if clone_from_policy_id
        else default_def
    )
    source_stages = await ensure_org_policies(
        session, policy_definition_id=source_def.id
    )

    validated_agents: dict[SeedStage, str | None] = {}
    if stage_agents:
        for st, raw_aid in stage_agents.items():
            validated_agents[SeedStage(st)] = await _validate_stage_agent(
                session, raw_aid
            )

    now = datetime.now(UTC)
    if is_org_default:
        active_defaults = (
            await session.execute(
                select(PolicyDefinition).where(
                    col(PolicyDefinition.archived_at).is_(None),
                    PolicyDefinition.is_org_default.is_(True),  # type: ignore[attr-defined]
                )
            )
        ).scalars().all()
        for d in active_defaults:
            d.is_org_default = False
            d.updated_at = now
        await session.flush()

    pdef = PolicyDefinition(
        name=name.strip(),
        slug=resolved_slug,
        description=description.strip(),
        is_org_default=bool(is_org_default),
        source_backend_id=source_backend_id,
        created_by=admin.id,
        updated_by=admin.id,
        created_at=now,
        updated_at=now,
    )
    session.add(pdef)
    await session.flush()

    for stage in STAGE_ORDER:
        src = source_stages[stage]
        defaults = DEFAULT_ORG_STAGE_POLICIES[stage]
        assigned_agent = (
            validated_agents[stage]
            if stage in validated_agents
            else src.agent_id
        )
        session.add(
            Policy(
                policy_definition_id=pdef.id,
                project_id=None,
                stage=stage,
                enabled=src.enabled if src.enabled is not None else defaults["enabled"],
                agent_id=assigned_agent,
                requires_approval=(
                    src.requires_approval
                    if src.requires_approval is not None
                    else defaults["requires_approval"]
                ),
                min_approvers=(
                    src.min_approvers
                    if src.min_approvers is not None
                    else defaults["min_approvers"]
                ),
                min_approver_role=(
                    src.min_approver_role
                    if src.min_approver_role is not None
                    else defaults["min_approver_role"]
                ),
                allow_auto_approve=(
                    src.allow_auto_approve
                    if src.allow_auto_approve is not None
                    else defaults["allow_auto_approve"]
                ),
                allow_self_approval=(
                    src.allow_self_approval
                    if src.allow_self_approval is not None
                    else defaults["allow_self_approval"]
                ),
                allow_second_opinions=(
                    src.allow_second_opinions
                    if src.allow_second_opinions is not None
                    else defaults["allow_second_opinions"]
                ),
                max_attempts=(
                    src.max_attempts
                    if src.max_attempts is not None
                    else defaults["max_attempts"]
                ),
                timeout_minutes=(
                    src.timeout_minutes
                    if src.timeout_minutes is not None
                    else defaults["timeout_minutes"]
                ),
                min_acceptance_criteria=(
                    src.min_acceptance_criteria
                    if src.min_acceptance_criteria is not None
                    else defaults.get("min_acceptance_criteria")
                ),
                max_acceptance_criteria=(
                    src.max_acceptance_criteria
                    if src.max_acceptance_criteria is not None
                    else defaults.get("max_acceptance_criteria")
                ),
                max_tasks=(
                    src.max_tasks
                    if src.max_tasks is not None
                    else defaults.get("max_tasks")
                ),
                instructions=src.instructions,
                created_by=admin.id,
                updated_by=admin.id,
                created_at=now,
                updated_at=now,
            )
        )

    record(
        session,
        type=ActivityType.POLICY_UPDATED,
        actor_type=ActorType.USER,
        actor_id=admin.id,
        project_id=None,
        data={
            "action": "created",
            "policy_id": pdef.id,
            "policy_slug": pdef.slug,
            "policy_name": pdef.name,
            "is_org_default": pdef.is_org_default,
        },
    )
    await session.commit()
    await session.refresh(pdef)
    return await _serialize_policy_definition(session, pdef)


async def update_policy_definition(
    session: AsyncSession,
    admin: User,
    policy_id_or_slug: str,
    *,
    name: str | None = None,
    slug: str | None = None,
    description: str | None = None,
    is_org_default: bool | None = None,
) -> dict[str, Any]:
    """Update a named Policy's metadata or promote it to Org Default."""
    pdef = await resolve_policy_definition(session, policy_id_or_slug)
    now = datetime.now(UTC)
    changed: dict[str, Any] = {}

    if name is not None and name.strip() != pdef.name:
        pdef.name = name.strip()
        changed["name"] = pdef.name
    if slug is not None and slug.strip().lower() != pdef.slug:
        new_slug = _validate_policy_slug(slug)
        await _ensure_policy_slug_available(session, new_slug, exclude_id=pdef.id)
        pdef.slug = new_slug
        changed["slug"] = new_slug
    if description is not None and description.strip() != (pdef.description or ""):
        pdef.description = description.strip()
        changed["description"] = "updated"
    if is_org_default is not None and bool(is_org_default) != bool(pdef.is_org_default):
        if not is_org_default:
            raise Invalid(
                "Another policy must be promoted to organization default instead of unsetting the active default"
            )
        others = (
            await session.execute(
                select(PolicyDefinition).where(
                    col(PolicyDefinition.archived_at).is_(None),
                    PolicyDefinition.is_org_default.is_(True),  # type: ignore[attr-defined]
                    PolicyDefinition.id != pdef.id,
                )
            )
        ).scalars().all()
        for other in others:
            other.is_org_default = False
            other.updated_at = now
        await session.flush()
        pdef.is_org_default = True
        changed["is_org_default"] = True

    if changed:
        pdef.updated_at = now
        pdef.updated_by = admin.id
        record(
            session,
            type=ActivityType.POLICY_UPDATED,
            actor_type=ActorType.USER,
            actor_id=admin.id,
            project_id=None,
            data={
                "action": "updated",
                "policy_id": pdef.id,
                "policy_slug": pdef.slug,
                "changes": changed,
            },
        )
        await session.commit()
        await session.refresh(pdef)

    return await _serialize_policy_definition(session, pdef)


def _format_policy_reference_list(
    labels: list[str], singular: str, plural: str
) -> str:
    count = len(labels)
    preview = ", ".join(labels[:3]) + (
        f", +{count - 3} more" if count > 3 else ""
    )
    noun = f"1 {singular}" if count == 1 else f"{count} {plural}"
    return f"{noun} ({preview})"


async def delete_policy_definition(
    session: AsyncSession,
    admin: User,
    policy_id_or_slug: str,
) -> None:
    """Delete a non-default named Policy only when no project or active seed references it."""
    pdef = await resolve_policy_definition(session, policy_id_or_slug)
    if pdef.is_org_default or pdef.id == DEFAULT_POLICY_DEFINITION_ID:
        raise Invalid("The organization default policy cannot be deleted")

    attached_projects = list(
        (
            await session.execute(
                select(Project)
                .join(ProjectPolicy, col(ProjectPolicy.project_id) == col(Project.id))
                .where(ProjectPolicy.policy_id == pdef.id)
                .order_by(col(Project.name).asc())
            )
        )
        .scalars()
        .all()
    )
    override_projects = list(
        (
            await session.execute(
                select(Project)
                .join(Policy, col(Policy.project_id) == col(Project.id))
                .where(
                    col(Policy.project_id).is_not(None),
                    Policy.policy_definition_id == pdef.id,
                )
                .order_by(col(Project.name).asc())
            )
        )
        .scalars()
        .all()
    )

    seen_proj_ids: set[str] = set()
    project_labels: list[str] = []
    for proj in (*attached_projects, *override_projects):
        if proj.id in seen_proj_ids:
            continue
        seen_proj_ids.add(proj.id)
        label = (
            f"{proj.name} (archived)"
            if proj.archived_at is not None
            else proj.name
        )
        project_labels.append(label)

    terminal_statuses = (SeedStatus.MERGED.value, SeedStatus.CLOSED.value)
    open_seed_rows = (
        await session.execute(
            select(Seed.number, Project.slug)
            .join(Project, col(Project.id) == col(Seed.project_id))
            .where(
                Seed.policy_id == pdef.id,
                col(Seed.status).not_in(terminal_statuses),
            )
            .order_by(col(Seed.created_at).desc())
        )
    ).all()
    open_seed_labels = [
        f"{proj_slug}#{seed_num}" for seed_num, proj_slug in open_seed_rows
    ]

    if project_labels or open_seed_labels:
        reasons: list[str] = []
        if project_labels:
            reasons.append(
                _format_policy_reference_list(project_labels, "project", "projects")
            )
        if open_seed_labels:
            reasons.append(
                _format_policy_reference_list(
                    open_seed_labels, "active seed", "active seeds"
                )
            )
        guidance = (
            "Detach it in Project Settings → Policies and finish or reassign active seeds first."
            if (project_labels and open_seed_labels)
            else (
                "Detach it in Project Settings → Policies first."
                if project_labels
                else "Complete, close, or reassign those seeds first."
            )
        )
        raise Conflict(
            f"Cannot delete policy '{pdef.name}' because it is in use by "
            f"{' and '.join(reasons)}. {guidance}"
        )

    historical_seed_cnt = int(
        (
            await session.scalar(
                select(func.count())
                .select_from(Seed)
                .where(Seed.policy_id == pdef.id)
            )
        )
        or 0
    )

    record(
        session,
        type=ActivityType.POLICY_UPDATED,
        actor_type=ActorType.USER,
        actor_id=admin.id,
        project_id=None,
        data={
            "action": "deleted",
            "policy_id": pdef.id,
            "policy_slug": pdef.slug,
            "policy_name": pdef.name,
            "soft_archived": historical_seed_cnt > 0,
        },
    )
    if historical_seed_cnt > 0:
        now = datetime.now(UTC)
        pdef.archived_at = now
        pdef.archived_by = admin.id
        pdef.updated_at = now
        pdef.updated_by = admin.id
    else:
        await session.delete(pdef)
    await session.commit()


async def ensure_backend_policy_definition(
    session: AsyncSession,
    backend: Any,
    stage_agent_ids: dict[SeedStage, str],
    *,
    display_prefix: str = "",
) -> PolicyDefinition | None:
    """Idempotently create or update a named Policy for an auto-provisioned Inference Backend."""
    if not _is_live_async_session(session) or not stage_agent_ids:
        return None
    backend_id = str(getattr(backend, "id", "") or "").strip()
    if not backend_id:
        return None

    default_def = await ensure_default_policy_definition(session)
    existing = (
        await session.execute(
            select(PolicyDefinition)
            .where(
                PolicyDefinition.source_backend_id == backend_id,
                col(PolicyDefinition.archived_at).is_(None),
            )
            .limit(1)
        )
    ).scalars().first()

    now = datetime.now(UTC)
    if existing is None:
        raw_name = str(getattr(backend, "name", "") or display_prefix or "Provider").strip()
        base_slug = _slugify_policy_name(raw_name)
        candidate_slug = base_slug
        suffix = 2
        while candidate_slug == "default" or (
            await session.execute(
                select(PolicyDefinition.id).where(
                    PolicyDefinition.slug == candidate_slug,
                    col(PolicyDefinition.archived_at).is_(None),
                )
            )
        ).first() is not None:
            candidate_slug = f"{base_slug[:58]}-{suffix}"
            suffix += 1

        existing = PolicyDefinition(
            name=raw_name[:120],
            slug=candidate_slug,
            description=f"Auto-provisioned 5-stage SDLC policy for {raw_name}",
            is_org_default=False,
            source_backend_id=backend_id,
            created_at=now,
            updated_at=now,
        )
        session.add(existing)
        await session.flush()

    default_stages = await ensure_org_policies(
        session, policy_definition_id=default_def.id
    )
    target_stages = await ensure_org_policies(
        session, policy_definition_id=existing.id
    )
    for st in STAGE_ORDER:
        pol = target_stages[st]
        if pol.agent_id is None and st in stage_agent_ids:
            pol.agent_id = stage_agent_ids[st]
            pol.updated_at = now
        elif pol.updated_by is None and st in stage_agent_ids:
            pol.agent_id = stage_agent_ids[st]
            pol.updated_at = now
        if pol.instructions is None and default_stages[st].instructions:
            pol.instructions = default_stages[st].instructions
            pol.updated_at = now

    await session.flush()
    return existing


async def list_project_attached_policies_map(
    session: AsyncSession, project_ids: list[str]
) -> dict[str, list[dict[str, Any]]]:
    """Batch-load attached named Policies across projects (with implicit Org Default fallback)."""
    if not project_ids or not _is_live_async_session(session):
        return {
            pid: [
                {
                    "policy_id": DEFAULT_POLICY_DEFINITION_ID,
                    "policy_slug": "default",
                    "policy_name": "Default",
                    "is_default": True,
                    "position": 0,
                }
            ]
            for pid in project_ids
        }

    default_def = await ensure_default_policy_definition(session)
    rows = (
        await session.execute(
            select(ProjectPolicy, PolicyDefinition)
            .join(
                PolicyDefinition,
                col(PolicyDefinition.id) == col(ProjectPolicy.policy_id),
            )
            .where(
                col(ProjectPolicy.project_id).in_(project_ids),
                col(PolicyDefinition.archived_at).is_(None),
            )
            .order_by(
                col(ProjectPolicy.position).asc(),
                col(ProjectPolicy.is_default).desc(),
            )
        )
    ).all()

    result: dict[str, list[dict[str, Any]]] = {pid: [] for pid in project_ids}
    for pp, pdef in rows:
        result.setdefault(str(pp.project_id), []).append(
            {
                "policy_id": pdef.id,
                "policy_slug": pdef.slug,
                "policy_name": pdef.name,
                "is_default": bool(pp.is_default),
                "position": int(pp.position or 0),
            }
        )

    for pid in project_ids:
        items = result.get(pid) or []
        if not items:
            result[pid] = [
                {
                    "policy_id": default_def.id,
                    "policy_slug": default_def.slug,
                    "policy_name": default_def.name,
                    "is_default": True,
                    "position": 0,
                }
            ]
        elif not any(i["is_default"] for i in items):
            items[0]["is_default"] = True

    return result


async def list_project_attached_policies(
    session: AsyncSession,
    actor: User,
    project_id_or_slug: str,
) -> list[dict[str, Any]]:
    project = await get_project(session, actor, project_id_or_slug)
    mapping = await list_project_attached_policies_map(session, [project.id])
    return mapping.get(project.id, [])


async def update_project_attached_policies(
    session: AsyncSession,
    actor: User,
    project_id_or_slug: str,
    *,
    policy_ids: list[str],
    default_policy_id: str | None = None,
) -> list[dict[str, Any]]:
    """Replace a project's attached named Policies (must attach >= 1, with 1 marked default)."""
    project = await require_project_maintainer(session, actor, project_id_or_slug)
    cleaned_inputs = [p.strip() for p in policy_ids if p and p.strip()]
    if not cleaned_inputs:
        raise Invalid("At least one policy must be enabled for a project")

    resolved_defs: list[PolicyDefinition] = []
    seen_ids: set[str] = set()
    for raw_id in cleaned_inputs:
        pdef = await resolve_policy_definition(session, raw_id)
        if pdef.id not in seen_ids:
            seen_ids.add(pdef.id)
            resolved_defs.append(pdef)

    target_default_id: str
    if default_policy_id and default_policy_id.strip():
        default_pdef = await resolve_policy_definition(session, default_policy_id)
        if default_pdef.id not in seen_ids:
            resolved_defs.insert(0, default_pdef)
            seen_ids.add(default_pdef.id)
        target_default_id = default_pdef.id
    else:
        target_default_id = resolved_defs[0].id

    await session.execute(
        delete(ProjectPolicy).where(col(ProjectPolicy.project_id) == project.id)
    )
    await session.flush()

    now = datetime.now(UTC)
    for idx, pdef in enumerate(resolved_defs):
        session.add(
            ProjectPolicy(
                project_id=project.id,
                policy_id=pdef.id,
                is_default=(pdef.id == target_default_id),
                position=idx,
                created_by=actor.id,
                created_at=now,
            )
        )

    record(
        session,
        type=ActivityType.POLICY_UPDATED,
        actor_type=ActorType.USER,
        actor_id=actor.id,
        project_id=project.id,
        data={
            "action": "project_policies_updated",
            "policy_ids": [p.id for p in resolved_defs],
            "default_policy_id": target_default_id,
        },
    )
    await session.commit()
    mapping = await list_project_attached_policies_map(session, [project.id])
    return mapping.get(project.id, [])


async def validate_project_policy_for_seed(
    session: AsyncSession,
    project_id: str,
    policy_id_or_slug: str | None,
) -> PolicyDefinition | None:
    """Validate that an explicit `policy_id` on a Seed is attached to `project_id`."""
    if not policy_id_or_slug or not policy_id_or_slug.strip():
        return None
    pdef = await resolve_policy_definition(session, policy_id_or_slug)
    attached_map = await list_project_attached_policies_map(session, [project_id])
    allowed_ids = {item["policy_id"] for item in attached_map.get(project_id, [])}
    if allowed_ids and pdef.id not in allowed_ids:
        raise Invalid(
            f"Policy '{pdef.name}' ('{pdef.slug}') is not enabled for this project"
        )
    return pdef
