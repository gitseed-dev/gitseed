import re
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from gitseed_common.enums import (
    ActivityType,
    ActorType,
    BackendType,
    OrgRole,
    ProjectRole,
    ProjectRolePreset,
    ProjectVisibility,
    SeedStage,
    WorkflowTrack,
)
from sqlalchemy import func, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select

from gitseed_core.models.backend import Backend
from gitseed_core.models.policy import (
    DEFAULT_POLICY_DEFINITION_ID,
    PolicyDefinition,
    ProjectPolicy,
)
from gitseed_core.models.project import (
    Project,
    ProjectBackend,
    ProjectMember,
    ProjectRepository,
)
from gitseed_core.models.user import User
from gitseed_core.security import get_active_agent_mcp_claims
from gitseed_core.services.activity import record
from gitseed_core.services.errors import Conflict, Forbidden, Invalid, NotFound
from gitseed_core.services.queries import only_visible_projects

_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,62}$")
_ALLOWED_AVATAR_COLORS: frozenset[str] = frozenset(
    {"teal", "sky", "indigo", "violet", "emerald", "amber", "rose", "slate"}
)
_AVATAR_DATA_URL_RE = re.compile(
    r"^data:image/(?:png|jpeg|webp);base64,[A-Za-z0-9+/=]+$"
)
_MAX_AVATAR_DATA_URL_CHARS = 120_000

ORDERED_SEED_STAGES: tuple[SeedStage, ...] = (
    SeedStage.IDEATE,
    SeedStage.PLAN,
    SeedStage.EXECUTE,
    SeedStage.REVIEW,
    SeedStage.MERGE,
)

ROLE_PRESET_STAGE_MAP: dict[str, list[str]] = {
    ProjectRolePreset.PRODUCT_DESIGNER.value: [SeedStage.IDEATE.value],
    ProjectRolePreset.PRODUCT_ARCHITECT.value: [
        SeedStage.IDEATE.value,
        SeedStage.PLAN.value,
    ],
    ProjectRolePreset.PRODUCT_ENGINEER.value: [
        SeedStage.EXECUTE.value,
        SeedStage.REVIEW.value,
        SeedStage.MERGE.value,
    ],
    ProjectRolePreset.FEEDER.value: [],
}


def normalize_member_role_and_scopes(
    role: ProjectRole,
    *,
    role_preset: str | None = None,
    allowed_stages: list[SeedStage] | list[str] | None = None,
    preset_specified: bool = False,
    stages_specified: bool = False,
    existing_preset: str | None = None,
    existing_stages: list[str] | None = None,
) -> tuple[ProjectRole, str | None, list[str] | None]:
    """Validate and normalize `(role, role_preset, allowed_stages)` for a ProjectMember."""
    if role in (ProjectRole.MAINTAINER, ProjectRole.VIEWER):
        return role, None, None

    eff_preset: str | None = (
        (role_preset.strip().lower() or None)
        if preset_specified and role_preset is not None
        else (None if preset_specified else existing_preset)
    )
    if eff_preset in ("developer", "maintainer", "viewer"):
        eff_preset = None
        if not stages_specified:
            return role, None, None

    valid_presets = {p.value for p in ProjectRolePreset}
    if eff_preset is not None and eff_preset not in valid_presets:
        raise Invalid(
            f"Invalid role_preset '{eff_preset}'. Must be one of: {', '.join(sorted(valid_presets))}"
        )

    eff_stages: list[str] | None
    if stages_specified:
        if allowed_stages is None:
            eff_stages = None
        else:
            valid_stage_vals = {s.value for s in ORDERED_SEED_STAGES}
            raw_vals = [
                str(getattr(s, "value", s)).strip().lower()
                for s in allowed_stages
                if str(getattr(s, "value", s)).strip()
            ]
            for val in raw_vals:
                if val not in valid_stage_vals:
                    raise Invalid(f"Invalid stage '{val}' in allowed_stages")
            eff_stages = [s.value for s in ORDERED_SEED_STAGES if s.value in set(raw_vals)]
    elif preset_specified and eff_preset in ROLE_PRESET_STAGE_MAP:
        eff_stages = list(ROLE_PRESET_STAGE_MAP[eff_preset])
    elif preset_specified and eff_preset is None:
        eff_stages = None
    else:
        eff_stages = list(existing_stages) if existing_stages is not None else None

    if eff_stages is None:
        return role, None, None

    matched_preset = next(
        (preset for preset, st_list in ROLE_PRESET_STAGE_MAP.items() if st_list == eff_stages),
        None,
    )
    if eff_preset in ROLE_PRESET_STAGE_MAP and ROLE_PRESET_STAGE_MAP[eff_preset] == eff_stages:
        final_preset = eff_preset
    elif matched_preset is not None:
        final_preset = matched_preset
    else:
        final_preset = ProjectRolePreset.CUSTOM.value

    return role, final_preset, eff_stages


def compute_approvable_stages(
    role: ProjectRole | None,
    allowed_stages: list[str] | None = None,
    stage_policies: list[Any] | None = None,
    *,
    is_org_admin: bool = False,
) -> list[SeedStage]:
    """Compute which SDLC stage gates a member is authorized to decide."""
    if is_org_admin or role == ProjectRole.MAINTAINER:
        return list(ORDERED_SEED_STAGES)
    if role is None or role == ProjectRole.VIEWER:
        return []
    if allowed_stages is not None:
        allowed_set = {str(s).strip().lower() for s in allowed_stages}
        return [s for s in ORDERED_SEED_STAGES if s.value in allowed_set]
    if stage_policies:
        result: list[SeedStage] = []
        for pol in stage_policies:
            st = getattr(pol, "stage", None)
            min_role = getattr(pol, "min_approver_role", None)
            if st is not None and min_role != ProjectRole.MAINTAINER:
                result.append(SeedStage(st))
        return [s for s in ORDERED_SEED_STAGES if s in set(result)]
    return [SeedStage.IDEATE, SeedStage.PLAN, SeedStage.EXECUTE]


def can_member_decide_stage(
    actor: User,
    member: ProjectMember | None,
    actor_role: ProjectRole | None,
    stage: SeedStage | str,
    min_approver_role: ProjectRole | str,
) -> bool:
    """Return True if `actor` can approve / request-changes / reject `stage`."""
    if actor.org_role == OrgRole.ADMIN or actor_role == ProjectRole.MAINTAINER:
        return True
    if actor_role is None or actor_role == ProjectRole.VIEWER:
        return False
    raw_allowed = getattr(member, "allowed_stages", None) if member is not None else None
    if isinstance(raw_allowed, list):
        return str(stage).strip().lower() in {str(s).strip().lower() for s in raw_allowed}
    return min_approver_role != ProjectRole.MAINTAINER


def can_member_refine_stage(
    actor: User,
    member: ProjectMember | None,
    actor_role: ProjectRole | None,
    stage: SeedStage | str,
    *,
    is_staged_creator: bool = False,
) -> bool:
    """Return True if `actor` can refine artifacts or steer the agent on `stage`."""
    if actor.org_role == OrgRole.ADMIN or actor_role == ProjectRole.MAINTAINER:
        return True
    if actor_role is None or actor_role == ProjectRole.VIEWER:
        return False
    if is_staged_creator:
        return True
    raw_allowed = getattr(member, "allowed_stages", None) if member is not None else None
    if isinstance(raw_allowed, list):
        return str(stage).strip().lower() in {str(s).strip().lower() for s in raw_allowed}
    return actor_role == ProjectRole.DEVELOPER


def can_member_use_code_sandbox(
    actor: User,
    member: ProjectMember | None,
    actor_role: ProjectRole | None,
) -> bool:
    """Return True if `actor` may launch interactive code sandboxes / live agent sessions."""
    if actor.org_role == OrgRole.ADMIN or actor_role == ProjectRole.MAINTAINER:
        return True
    if actor_role != ProjectRole.DEVELOPER:
        return False
    raw_allowed = getattr(member, "allowed_stages", None) if member is not None else None
    if isinstance(raw_allowed, list):
        return SeedStage.EXECUTE.value in {str(s).strip().lower() for s in raw_allowed}
    return True


def _slugify(value: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", value.strip().lower()).strip("-")
    if len(slug) == 1:
        slug = f"{slug}-project"
    return slug[:63].rstrip("-")


def _validate_slug(slug: str) -> str:
    cleaned = slug.strip().lower()
    if not _SLUG_RE.match(cleaned):
        raise Invalid(
            "Project slug must be 2-63 characters, start with a lowercase letter or digit, "
            "and contain only lowercase letters, digits, and hyphens"
        )
    return cleaned


async def _ensure_active_slug_available(
    session: AsyncSession, slug: str, *, exclude_project_id: str | None = None
) -> None:
    stmt = select(Project).where(
        Project.slug == slug,
        col(Project.archived_at).is_(None),
    )
    if exclude_project_id is not None:
        stmt = stmt.where(Project.id != exclude_project_id)
    existing = (await session.execute(stmt)).scalar_one_or_none()
    if existing is not None:
        raise Conflict(f"An active project with slug '{slug}' already exists")


async def get_project_member(
    session: AsyncSession, project_id: str, user_id: str
) -> ProjectMember | None:
    """Fetch a user's full ProjectMember row (including `role_preset` and `allowed_stages`)."""
    if not isinstance(session, AsyncSession):
        return None
    res = await session.execute(
        select(ProjectMember).where(
            ProjectMember.project_id == project_id,
            ProjectMember.user_id == user_id,
        )
    )
    cand = res.scalar_one_or_none()
    return cand if isinstance(cand, ProjectMember) else None


async def get_project_members_map(
    session: AsyncSession, project_ids: list[str], user_id: str
) -> dict[str, ProjectMember]:
    """Batch-fetch a user's ProjectMember rows across multiple projects."""
    if not project_ids or not isinstance(session, AsyncSession):
        return {}
    res = await session.execute(
        select(ProjectMember).where(
            col(ProjectMember.project_id).in_(project_ids),
            ProjectMember.user_id == user_id,
        )
    )
    return {
        str(m.project_id): m
        for m in res.scalars().all()
        if isinstance(m, ProjectMember)
    }


async def get_member_role(
    session: AsyncSession, project_id: str, user_id: str
) -> ProjectRole | None:
    stmt = select(ProjectMember.role).where(
        ProjectMember.project_id == project_id,
        ProjectMember.user_id == user_id,
    )
    role_val = (await session.execute(stmt)).scalar_one_or_none()
    return ProjectRole(role_val) if role_val is not None else None


async def get_member_roles_map(
    session: AsyncSession, project_ids: list[str], user_id: str
) -> dict[str, ProjectRole]:
    """Batch-fetch a user's project role across multiple projects."""
    if not project_ids:
        return {}
    stmt = select(ProjectMember.project_id, ProjectMember.role).where(
        col(ProjectMember.project_id).in_(project_ids),
        ProjectMember.user_id == user_id,
    )
    return {
        str(pid): ProjectRole(role_val)
        for pid, role_val in (await session.execute(stmt)).all()
    }


async def get_allowed_backend_ids(
    session: AsyncSession, project_id: str
) -> list[str]:
    stmt = (
        select(ProjectBackend.backend_id)
        .where(ProjectBackend.project_id == project_id)
        .order_by(col(ProjectBackend.backend_id).asc())
    )
    return list((await session.execute(stmt)).scalars().all())


async def get_allowed_backend_ids_map(
    session: AsyncSession, project_ids: list[str]
) -> dict[str, list[str]]:
    """Batch-fetch allowed backend IDs across multiple projects."""
    if not project_ids:
        return {}
    stmt = (
        select(ProjectBackend.project_id, ProjectBackend.backend_id)
        .where(col(ProjectBackend.project_id).in_(project_ids))
        .order_by(col(ProjectBackend.backend_id).asc())
    )
    result: dict[str, list[str]] = {pid: [] for pid in project_ids}
    for project_id, backend_id in (await session.execute(stmt)).all():
        result.setdefault(str(project_id), []).append(str(backend_id))
    return result


async def get_project(
    session: AsyncSession,
    actor: User,
    project_id_or_slug: str,
) -> Project:
    """Resolve a project by ID or slug and verify the caller is allowed to view it."""
    if project_id_or_slug.startswith("prj_"):
        project = await session.get(Project, project_id_or_slug)
    else:
        stmt = (
            select(Project)
            .where(Project.slug == project_id_or_slug.strip().lower())
            .order_by(col(Project.archived_at).asc().nulls_first())
        )
        project = (await session.execute(stmt)).scalars().first()

    if project is None:
        raise NotFound("Project not found")

    agent_claims = get_active_agent_mcp_claims()
    if agent_claims is not None:
        scoped_pid = agent_claims.get("project_id")
        if scoped_pid and project.id != scoped_pid:
            raise NotFound("Project not found")
        if scoped_pid and not agent_claims.get("actor_user_id"):
            return project

    if actor.org_role != OrgRole.ADMIN and project.visibility != ProjectVisibility.PUBLIC:
        role = await get_member_role(session, project.id, actor.id)
        if role is None:
            raise NotFound("Project not found")

    return project


async def require_project_maintainer(
    session: AsyncSession,
    actor: User,
    project_id_or_slug: str,
) -> Project:
    """Resolve a project and verify the caller is an org admin or project maintainer."""
    project = await get_project(session, actor, project_id_or_slug)
    if actor.org_role == OrgRole.ADMIN:
        return project

    role = await get_member_role(session, project.id, actor.id)
    if role != ProjectRole.MAINTAINER:
        raise Forbidden("Project maintainer or organization admin privileges required")
    return project


async def require_project_contributor(
    session: AsyncSession,
    actor: User,
    project_id_or_slug: str,
) -> Project:
    """Resolve a project and verify the caller is an org admin, project maintainer, or project developer."""
    project = await get_project(session, actor, project_id_or_slug)
    agent_claims = get_active_agent_mcp_claims()
    if agent_claims is not None:
        if agent_claims.get("mode") != "triage_write":
            raise Forbidden("Agent MCP token is read-only")
        if not agent_claims.get("actor_user_id"):
            return project
    if actor.org_role == OrgRole.ADMIN:
        return project

    role = await get_member_role(session, project.id, actor.id)
    if role not in (ProjectRole.MAINTAINER, ProjectRole.DEVELOPER):
        raise Forbidden("Project developer or maintainer privileges required")
    return project


async def list_projects(
    session: AsyncSession,
    actor: User,
    *,
    include_archived: bool = False,
    tag: str | None = None,
    limit: int = 200,
    offset: int = 0,
) -> list[Project]:
    """List projects visible to the caller, ordered by name."""
    if limit < 1 or limit > 500:
        raise Invalid("Limit must be between 1 and 500")
    if offset < 0:
        raise Invalid("Offset must be non-negative")
    stmt = select(Project)

    if not include_archived:
        stmt = stmt.where(col(Project.archived_at).is_(None))

    agent_claims = get_active_agent_mcp_claims()
    scoped_pid = agent_claims.get("project_id") if agent_claims else None
    if scoped_pid:
        stmt = stmt.where(Project.id == str(scoped_pid))
    if agent_claims is not None and scoped_pid and not agent_claims.get("actor_user_id"):
        pass
    elif actor.org_role != OrgRole.ADMIN:
        stmt = only_visible_projects(stmt, actor.id)

    if tag and tag.strip():
        stmt = stmt.where(
            text(
                "EXISTS (SELECT 1 FROM jsonb_array_elements_text(project.tags) AS t "
                "WHERE lower(t) = :tag_val)"
            ).bindparams(tag_val=tag.strip().lower())
        )

    stmt = stmt.order_by(col(Project.name).asc()).offset(offset).limit(limit)
    return list((await session.execute(stmt)).scalars().all())


_ALLOWED_STACK_PRESETS: frozenset[str] = frozenset(
    {
        "auto",
        "python",
        "node",
        "java-maven",
        "java-gradle",
        "android",
        "dotnet",
        "go",
        "rust",
        "swift",
        "apple-ios",
        "custom",
    }
)


def resolve_project_session_idle_minutes(project: Project | None) -> int:
    """Resolve effective session idle sleep timeout in minutes (`0` = disabled / never auto-sleep)."""
    from gitseed_core.config import settings

    raw_cfg = getattr(project, "sandbox_config", None) if project is not None else None
    if isinstance(raw_cfg, dict):
        raw = raw_cfg.get("session_idle_minutes")
        if raw is not None and not isinstance(raw, bool):
            try:
                val = int(raw)
                return max(0, min(val, 1440))
            except (TypeError, ValueError):
                pass
    return max(0, int(settings.SESSION_IDLE_MINUTES))


def _sanitize_project_sandbox_config(
    actor: User,
    sandbox_config: dict[str, Any],
    existing_cfg: dict[str, Any],
) -> dict[str, Any]:
    """Sanitize and authorize mutations to `Project.sandbox_config`."""
    from gitseed_core.services.sandbox_detect import is_allowed_runner_image

    cleaned_cfg: dict[str, Any] = {}
    if isinstance(sandbox_config.get("image"), str) and sandbox_config["image"].strip():
        raw_img = sandbox_config["image"].strip()
        if not is_allowed_runner_image(raw_img):
            raise Invalid("Invalid container image reference")
        cleaned_cfg["image"] = raw_img

    if "stack_preset" in sandbox_config:
        raw_preset = str(sandbox_config.get("stack_preset") or "").strip().lower()
        if raw_preset and raw_preset != "auto":
            if raw_preset not in _ALLOWED_STACK_PRESETS:
                raise Invalid(f"Unsupported stack preset: {raw_preset}")
            cleaned_cfg["stack_preset"] = raw_preset
    elif isinstance(existing_cfg.get("stack_preset"), str) and existing_cfg["stack_preset"].strip():
        cleaned_cfg["stack_preset"] = existing_cfg["stack_preset"].strip().lower()

    old_runner = str(existing_cfg.get("runner_image") or "").strip()
    if "runner_image" in sandbox_config:
        new_runner = str(sandbox_config.get("runner_image") or "").strip()
        if new_runner != old_runner and actor.org_role != OrgRole.ADMIN:
            raise Forbidden("Only organization administrators can modify runner_image")
        if new_runner:
            if not is_allowed_runner_image(new_runner):
                raise Invalid("Invalid runner container image reference")
            cleaned_cfg["runner_image"] = new_runner
    elif old_runner:
        cleaned_cfg["runner_image"] = old_runner

    if isinstance(sandbox_config.get("setup_command"), str) and sandbox_config["setup_command"].strip():
        cleaned_cfg["setup_command"] = sandbox_config["setup_command"].strip()
    if isinstance(sandbox_config.get("run_command"), str) and sandbox_config["run_command"].strip():
        cleaned_cfg["run_command"] = sandbox_config["run_command"].strip()
    if isinstance(sandbox_config.get("test_command"), str) and sandbox_config["test_command"].strip():
        cleaned_cfg["test_command"] = sandbox_config["test_command"].strip()
    if isinstance(sandbox_config.get("artifact_globs"), list):
        cleaned_cfg["artifact_globs"] = [
            str(g).strip()
            for g in sandbox_config["artifact_globs"]
            if str(g).strip()
        ]
    for bool_key in (
        "require_tests_pass",
        "enable_dependency_cache",
        "enable_warm_workspace",
        "batch_execute_tasks",
        "strict_cli_execution",
        "auto_rebase_seed_branch",
        "auto_create_pr",
        "stage_seeds_by_default",
        "enforce_estimated_budgets",
        "auto_update_docs_and_adrs",
    ):
        if bool_key in sandbox_config and sandbox_config.get(bool_key) is not None:
            cleaned_cfg[bool_key] = bool(sandbox_config.get(bool_key))
        elif bool_key in sandbox_config and sandbox_config.get(bool_key) is None:
            pass
        elif bool_key in existing_cfg:
            cleaned_cfg[bool_key] = bool(existing_cfg.get(bool_key))

    if "git_clone_depth" in sandbox_config:
        try:
            depth = int(sandbox_config["git_clone_depth"])
            if depth >= 0:
                cleaned_cfg["git_clone_depth"] = depth
        except (TypeError, ValueError):
            pass
    elif "git_clone_depth" in existing_cfg:
        cleaned_cfg["git_clone_depth"] = existing_cfg["git_clone_depth"]

    if "session_idle_minutes" in sandbox_config:
        raw_idle = sandbox_config.get("session_idle_minutes")
        if raw_idle is not None:
            if isinstance(raw_idle, bool):
                raise Invalid("session_idle_minutes must be an integer between 0 and 1440")
            try:
                idle_val = int(raw_idle)
            except (TypeError, ValueError) as exc:
                raise Invalid(
                    "session_idle_minutes must be an integer between 0 and 1440"
                ) from exc
            if idle_val < 0 or idle_val > 1440:
                raise Invalid("session_idle_minutes must be between 0 and 1440")
            cleaned_cfg["session_idle_minutes"] = idle_val
    elif "session_idle_minutes" in existing_cfg and existing_cfg.get("session_idle_minutes") is not None:
        cleaned_cfg["session_idle_minutes"] = existing_cfg["session_idle_minutes"]

    if isinstance(sandbox_config.get("blocked_paths"), list):
        cleaned_cfg["blocked_paths"] = [
            str(p).strip()
            for p in sandbox_config["blocked_paths"]
            if str(p).strip()
        ]
    elif isinstance(existing_cfg.get("blocked_paths"), list):
        cleaned_cfg["blocked_paths"] = list(existing_cfg["blocked_paths"])

    if "default_workflow_track" in sandbox_config:
        raw_track = sandbox_config.get("default_workflow_track")
        if isinstance(raw_track, str) and raw_track.strip().lower() in {
            t.value for t in WorkflowTrack
        }:
            cleaned_cfg["default_workflow_track"] = raw_track.strip().lower()
    elif isinstance(existing_cfg.get("default_workflow_track"), str):
        cleaned_cfg["default_workflow_track"] = existing_cfg["default_workflow_track"]

    valid_follow_up_modes = {"off", "suggest", "auto_stage", "auto_chain"}
    if "follow_up_mode" in sandbox_config:
        raw_fu_mode = str(sandbox_config.get("follow_up_mode") or "").strip().lower()
        if raw_fu_mode:
            if raw_fu_mode not in valid_follow_up_modes:
                raise Invalid(
                    f"Unsupported follow_up_mode '{raw_fu_mode}'. "
                    "Must be one of: off, suggest, auto_stage, auto_chain"
                )
            cleaned_cfg["follow_up_mode"] = raw_fu_mode
    elif isinstance(existing_cfg.get("follow_up_mode"), str):
        cleaned_cfg["follow_up_mode"] = existing_cfg["follow_up_mode"]

    for int_key, min_v, max_v in (
        ("follow_up_max_per_seed", 1, 3),
        ("follow_up_max_chain_depth", 0, 20),
    ):
        if int_key in sandbox_config:
            raw_int = sandbox_config.get(int_key)
            if raw_int is not None:
                if isinstance(raw_int, bool):
                    raise Invalid(f"{int_key} must be an integer between {min_v} and {max_v}")
                try:
                    parsed_int = int(raw_int)
                except (TypeError, ValueError) as exc:
                    raise Invalid(
                        f"{int_key} must be an integer between {min_v} and {max_v}"
                    ) from exc
                if parsed_int < min_v or parsed_int > max_v:
                    raise Invalid(f"{int_key} must be between {min_v} and {max_v}")
                cleaned_cfg[int_key] = parsed_int
        elif int_key in existing_cfg and existing_cfg.get(int_key) is not None:
            cleaned_cfg[int_key] = existing_cfg[int_key]

    if "avatar_color" in sandbox_config:
        raw_color = str(sandbox_config.get("avatar_color") or "").strip().lower()
        if raw_color:
            if raw_color not in _ALLOWED_AVATAR_COLORS:
                raise Invalid(
                    f"Unsupported avatar_color '{raw_color}'. Must be one of: {', '.join(sorted(_ALLOWED_AVATAR_COLORS))}"
                )
            cleaned_cfg["avatar_color"] = raw_color
    elif isinstance(existing_cfg.get("avatar_color"), str) and existing_cfg["avatar_color"].strip():
        cleaned_cfg["avatar_color"] = existing_cfg["avatar_color"].strip().lower()

    if "avatar_data_url" in sandbox_config:
        raw_avatar = str(sandbox_config.get("avatar_data_url") or "").strip()
        if raw_avatar:
            if len(raw_avatar) > _MAX_AVATAR_DATA_URL_CHARS:
                raise Invalid("Project avatar image is too large (max ~90 KB encoded)")
            if not _AVATAR_DATA_URL_RE.match(raw_avatar):
                raise Invalid("Project avatar must be a base64 PNG, JPEG, or WebP data URL")
            cleaned_cfg["avatar_data_url"] = raw_avatar
    elif (
        isinstance(existing_cfg.get("avatar_data_url"), str)
        and existing_cfg["avatar_data_url"].strip()
    ):
        cleaned_cfg["avatar_data_url"] = existing_cfg["avatar_data_url"].strip()

    if isinstance(existing_cfg.get("webhook_config"), dict):
        wh_cfg = dict(existing_cfg["webhook_config"])
        if "auto_create_pr" in cleaned_cfg:
            wh_cfg["auto_create_pr"] = cleaned_cfg["auto_create_pr"]
        cleaned_cfg["webhook_config"] = wh_cfg

    return cleaned_cfg


async def create_project(
    session: AsyncSession,
    actor: User,
    *,
    name: str,
    slug: str | None = None,
    description: str = "",
    tags: list[str] | None = None,
    visibility: ProjectVisibility = ProjectVisibility.PRIVATE,
    monthly_budget: Decimal | None = None,
    seed_budget_cap: Decimal | None = None,
    spend_checkpoint: Decimal | None = None,
    max_concurrent_runs: int | None = None,
    backends_restricted: bool = False,
    sandbox_config: dict[str, Any] | None = None,
) -> Project:
    """Create a project, assign creator as MAINTAINER, and record project.created."""
    if actor.org_role != OrgRole.ADMIN:
        member_roles = list(
            (
                await session.execute(
                    select(ProjectMember.role).where(ProjectMember.user_id == actor.id)
                )
            )
            .scalars()
            .all()
        )
        if member_roles and all(
            ProjectRole(r) == ProjectRole.VIEWER for r in member_roles
        ):
            raise Forbidden("Read-only viewers cannot create new projects")

    resolved_slug = _validate_slug(slug if slug else _slugify(name))
    await _ensure_active_slug_available(session, resolved_slug)

    cleaned_tags = [t.strip() for t in (tags or []) if t and t.strip()]
    initial_sbx_cfg = (
        _sanitize_project_sandbox_config(actor, sandbox_config, {})
        if sandbox_config is not None
        else {}
    )
    now = datetime.now(UTC)

    project = Project(
        name=name.strip(),
        slug=resolved_slug,
        description=description.strip(),
        tags=cleaned_tags,
        visibility=visibility,
        monthly_budget=monthly_budget,
        seed_budget_cap=seed_budget_cap,
        spend_checkpoint=spend_checkpoint,
        max_concurrent_runs=max_concurrent_runs,
        backends_restricted=backends_restricted,
        sandbox_config=initial_sbx_cfg,
        created_by=actor.id,
        created_at=now,
        updated_at=now,
    )
    session.add(project)
    await session.flush()

    session.add(
        ProjectMember(
            project_id=project.id,
            user_id=actor.id,
            role=ProjectRole.MAINTAINER,
            created_by=actor.id,
            created_at=now,
            updated_at=now,
        )
    )
    default_policy_id = DEFAULT_POLICY_DEFINITION_ID
    if isinstance(session, AsyncSession):
        default_pol = (
            await session.execute(
                select(PolicyDefinition)
                .where(
                    col(PolicyDefinition.archived_at).is_(None),
                    PolicyDefinition.is_org_default.is_(True),  # type: ignore[attr-defined]
                )
                .limit(1)
            )
        ).scalar_one_or_none()
        if isinstance(default_pol, PolicyDefinition):
            default_policy_id = default_pol.id
    session.add(
        ProjectPolicy(
            project_id=project.id,
            policy_id=default_policy_id,
            is_default=True,
            position=0,
            created_by=actor.id,
            created_at=now,
        )
    )
    record(
        session,
        type=ActivityType.PROJECT_CREATED,
        actor_type=ActorType.USER,
        actor_id=actor.id,
        project_id=project.id,
        data={
            "name": project.name,
            "slug": project.slug,
            "visibility": str(project.visibility),
        },
    )
    await session.commit()
    await session.refresh(project)
    return project


async def update_project(
    session: AsyncSession,
    actor: User,
    project_id_or_slug: str,
    *,
    name: str | None = None,
    slug: str | None = None,
    description: str | None = None,
    tags: list[str] | None = None,
    visibility: ProjectVisibility | None = None,
    monthly_budget: Decimal | None = None,
    seed_budget_cap: Decimal | None = None,
    spend_checkpoint: Decimal | None = None,
    max_concurrent_runs: int | None = None,
    backends_restricted: bool | None = None,
    sandbox_config: dict[str, Any] | None = None,
    fields_set: set[str] | None = None,
) -> Project:
    """Update a project's metadata, visibility, or budget/concurrency overrides."""
    project = await require_project_maintainer(session, actor, project_id_or_slug)
    fields = fields_set or set()

    if name is not None:
        project.name = name.strip()

    if slug is not None and slug.strip().lower() != project.slug:
        old_slug = project.slug
        new_slug = _validate_slug(slug)
        if project.archived_at is None:
            await _ensure_active_slug_available(
                session, new_slug, exclude_project_id=project.id
            )
        project.slug = new_slug
        local_repos = (
            await session.execute(
                select(ProjectRepository).where(
                    ProjectRepository.project_id == project.id,
                    ProjectRepository.full_name == f"local/{old_slug}",
                )
            )
        ).scalars().all()
        for lr in local_repos:
            if isinstance(lr, ProjectRepository):
                lr.full_name = f"local/{new_slug}"

    if description is not None:
        project.description = description.strip()
    if tags is not None:
        project.tags = [t.strip() for t in tags if t and t.strip()]
    if visibility is not None:
        project.visibility = visibility
    if backends_restricted is not None:
        if backends_restricted != project.backends_restricted and actor.org_role != OrgRole.ADMIN:
            raise Forbidden("Only organization administrators can modify backends_restricted")
        project.backends_restricted = backends_restricted
    if sandbox_config is not None:
        project.sandbox_config = _sanitize_project_sandbox_config(
            actor, sandbox_config, dict(project.sandbox_config or {})
        )

    budget_raised: dict[str, str] = {}
    if "monthly_budget" in fields:
        if (
            monthly_budget is not None
            and project.monthly_budget is not None
            and monthly_budget > project.monthly_budget
        ):
            budget_raised["monthly_budget"] = str(monthly_budget)
        project.monthly_budget = monthly_budget

    if "seed_budget_cap" in fields:
        if (
            seed_budget_cap is not None
            and project.seed_budget_cap is not None
            and seed_budget_cap > project.seed_budget_cap
        ):
            budget_raised["seed_budget_cap"] = str(seed_budget_cap)
        project.seed_budget_cap = seed_budget_cap

    if "spend_checkpoint" in fields:
        project.spend_checkpoint = spend_checkpoint

    if "max_concurrent_runs" in fields:
        project.max_concurrent_runs = max_concurrent_runs

    if budget_raised:
        record(
            session,
            type=ActivityType.BUDGET_RAISED,
            actor_type=ActorType.USER,
            actor_id=actor.id,
            project_id=project.id,
            data=budget_raised,
        )

    project.updated_at = datetime.now(UTC)
    await session.commit()
    await session.refresh(project)
    return project


async def import_project_avatar_from_repo(
    session: AsyncSession,
    actor: User,
    project_id_or_slug: str,
    *,
    repo_id: int | None = None,
) -> Project:
    """Import a project's avatar image from a connected remote Git repository."""
    from gitseed_core.services import git_browse

    project = await require_project_maintainer(session, actor, project_id_or_slug)
    repos = (
        await session.execute(
            select(ProjectRepository)
            .where(ProjectRepository.project_id == project.id)
            .order_by(col(ProjectRepository.is_primary).desc(), col(ProjectRepository.id).asc())
        )
    ).scalars().all()
    if not repos:
        raise Invalid("Connect a Git repository before importing a repository avatar")

    target_repo: ProjectRepository | None = None
    if repo_id is not None:
        target_repo = next((r for r in repos if r.id == repo_id), None)
        if target_repo is None:
            raise NotFound("Project repository not found")
    else:
        for candidate in repos:
            b = await session.get(Backend, candidate.backend_id)
            if b is not None and (b.provider or "").strip().lower() != "local":
                target_repo = candidate
                break
        if target_repo is None:
            raise Invalid("No remote Git repository connected (local Git repos do not have avatars)")

    if target_repo.id is None:
        raise NotFound("Project repository not found")

    data_url = await git_browse.fetch_repo_avatar_data_url(
        session, actor, project.id, target_repo.id
    )
    existing_cfg = dict(project.sandbox_config or {})
    project.sandbox_config = _sanitize_project_sandbox_config(
        actor,
        {**existing_cfg, "avatar_data_url": data_url},
        existing_cfg,
    )
    project.updated_at = datetime.now(UTC)
    await session.commit()
    await session.refresh(project)
    return project


async def archive_project(
    session: AsyncSession,
    actor: User,
    project_id_or_slug: str,
) -> Project:
    """Archive a project and record project.archived."""
    project = await require_project_maintainer(session, actor, project_id_or_slug)
    if project.archived_at is not None:
        return project

    now = datetime.now(UTC)
    project.archived_at = now
    project.archived_by = actor.id
    project.updated_at = now

    record(
        session,
        type=ActivityType.PROJECT_ARCHIVED,
        actor_type=ActorType.USER,
        actor_id=actor.id,
        project_id=project.id,
        data={"name": project.name, "slug": project.slug},
    )
    await session.commit()
    await session.refresh(project)
    return project


async def restore_project(
    session: AsyncSession,
    actor: User,
    project_id_or_slug: str,
) -> Project:
    """Restore an archived project (if its slug is free) and record project.restored."""
    project = await require_project_maintainer(session, actor, project_id_or_slug)
    if project.archived_at is None:
        return project

    await _ensure_active_slug_available(
        session, project.slug, exclude_project_id=project.id
    )

    now = datetime.now(UTC)
    project.archived_at = None
    project.archived_by = None
    project.updated_at = now

    record(
        session,
        type=ActivityType.PROJECT_RESTORED,
        actor_type=ActorType.USER,
        actor_id=actor.id,
        project_id=project.id,
        data={"name": project.name, "slug": project.slug},
    )
    await session.commit()
    await session.refresh(project)
    return project


# ---------------------------------------------------------------------------
# Project Members
# ---------------------------------------------------------------------------


async def _count_project_maintainers(session: AsyncSession, project_id: str) -> int:
    stmt = (
        select(func.count())
        .select_from(ProjectMember)
        .where(
            ProjectMember.project_id == project_id,
            ProjectMember.role == ProjectRole.MAINTAINER,
        )
    )
    return int(await session.scalar(stmt) or 0)


async def list_members(
    session: AsyncSession,
    actor: User,
    project_id_or_slug: str,
) -> list[tuple[ProjectMember, User]]:
    """List members of a project along with their User records."""
    project = await get_project(session, actor, project_id_or_slug)
    stmt = (
        select(ProjectMember, User)
        .join(User, col(ProjectMember.user_id) == col(User.id))
        .where(ProjectMember.project_id == project.id)
        .order_by(col(ProjectMember.created_at).asc())
    )
    return list((await session.execute(stmt)).all())


async def add_member(
    session: AsyncSession,
    actor: User,
    project_id_or_slug: str,
    *,
    user_id: str,
    role: ProjectRole,
    role_preset: str | None = None,
    allowed_stages: list[SeedStage] | list[str] | None = None,
    fields_set: set[str] | None = None,
) -> tuple[ProjectMember, User]:
    """Add a user to a project and record member.added."""
    project = await require_project_maintainer(session, actor, project_id_or_slug)
    target_user = await session.get(User, user_id)
    if target_user is None:
        raise NotFound("User not found")

    existing = (
        await session.execute(
            select(ProjectMember).where(
                ProjectMember.project_id == project.id,
                ProjectMember.user_id == target_user.id,
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        raise Conflict("User is already a member of this project")

    fields = fields_set or set()
    norm_role, norm_preset, norm_stages = normalize_member_role_and_scopes(
        role,
        role_preset=role_preset,
        allowed_stages=allowed_stages,
        preset_specified=("role_preset" in fields or role_preset is not None),
        stages_specified=("allowed_stages" in fields or allowed_stages is not None),
    )

    now = datetime.now(UTC)
    member = ProjectMember(
        project_id=project.id,
        user_id=target_user.id,
        role=norm_role,
        role_preset=norm_preset,
        allowed_stages=norm_stages,
        created_by=actor.id,
        created_at=now,
        updated_at=now,
    )
    session.add(member)
    await session.flush()

    added_data: dict[str, Any] = {
        "user_id": target_user.id,
        "email": target_user.email,
        "role": str(norm_role),
    }
    if norm_preset:
        added_data["role_preset"] = norm_preset
    if norm_stages is not None:
        added_data["allowed_stages"] = norm_stages

    record(
        session,
        type=ActivityType.MEMBER_ADDED,
        actor_type=ActorType.USER,
        actor_id=actor.id,
        project_id=project.id,
        data=added_data,
    )
    await session.commit()
    await session.refresh(member)
    return member, target_user


async def update_member_role(
    session: AsyncSession,
    actor: User,
    project_id_or_slug: str,
    target_user_id: str,
    *,
    role: ProjectRole | None = None,
    role_preset: str | None = None,
    allowed_stages: list[SeedStage] | list[str] | None = None,
    fields_set: set[str] | None = None,
) -> tuple[ProjectMember, User]:
    """Change a project member's role or gate scopes and record member.role_changed."""
    project = await require_project_maintainer(session, actor, project_id_or_slug)
    row = (
        await session.execute(
            select(ProjectMember, User)
            .join(User, col(ProjectMember.user_id) == col(User.id))
            .where(
                ProjectMember.project_id == project.id,
                ProjectMember.user_id == target_user_id,
            )
        )
    ).first()
    if row is None:
        raise NotFound("Project member not found")

    member, target_user = row
    fields = fields_set or set()
    target_role = role if role is not None else member.role
    norm_role, norm_preset, norm_stages = normalize_member_role_and_scopes(
        target_role,
        role_preset=role_preset,
        allowed_stages=allowed_stages,
        preset_specified=("role_preset" in fields or role_preset is not None),
        stages_specified=("allowed_stages" in fields or allowed_stages is not None),
        existing_preset=member.role_preset,
        existing_stages=member.allowed_stages,
    )

    if (
        member.role == norm_role
        and member.role_preset == norm_preset
        and member.allowed_stages == norm_stages
    ):
        return member, target_user

    if (
        member.role == ProjectRole.MAINTAINER
        and norm_role != ProjectRole.MAINTAINER
        and await _count_project_maintainers(session, project.id) <= 1
    ):
        raise Invalid("Cannot demote the last maintainer of a project")

    old_role = member.role
    old_preset = member.role_preset
    member.role = norm_role
    member.role_preset = norm_preset
    member.allowed_stages = norm_stages
    member.updated_at = datetime.now(UTC)

    role_data: dict[str, Any] = {
        "user_id": target_user.id,
        "from": str(old_role),
        "to": str(norm_role),
    }
    if old_preset or norm_preset:
        role_data["from_preset"] = old_preset
        role_data["to_preset"] = norm_preset
    if norm_stages is not None:
        role_data["allowed_stages"] = norm_stages

    record(
        session,
        type=ActivityType.MEMBER_ROLE_CHANGED,
        actor_type=ActorType.USER,
        actor_id=actor.id,
        project_id=project.id,
        data=role_data,
    )
    await session.commit()
    await session.refresh(member)
    return member, target_user


async def remove_member(
    session: AsyncSession,
    actor: User,
    project_id_or_slug: str,
    target_user_id: str,
) -> None:
    """Remove a user from a project and record member.removed."""
    project = await require_project_maintainer(session, actor, project_id_or_slug)
    member = (
        await session.execute(
            select(ProjectMember).where(
                ProjectMember.project_id == project.id,
                ProjectMember.user_id == target_user_id,
            )
        )
    ).scalar_one_or_none()
    if member is None:
        raise NotFound("Project member not found")

    if (
        member.role == ProjectRole.MAINTAINER
        and await _count_project_maintainers(session, project.id) <= 1
    ):
        raise Invalid("Cannot remove the last maintainer of a project")

    await session.delete(member)
    record(
        session,
        type=ActivityType.MEMBER_REMOVED,
        actor_type=ActorType.USER,
        actor_id=actor.id,
        project_id=project.id,
        data={"user_id": target_user_id},
    )
    await session.commit()


# ---------------------------------------------------------------------------
# Project Repositories
# ---------------------------------------------------------------------------


async def list_repositories(
    session: AsyncSession,
    actor: User,
    project_id_or_slug: str,
) -> list[ProjectRepository]:
    """List repositories attached to a project, primary first."""
    project = await get_project(session, actor, project_id_or_slug)
    stmt = (
        select(ProjectRepository)
        .where(ProjectRepository.project_id == project.id)
        .order_by(
            col(ProjectRepository.is_primary).desc(),
            col(ProjectRepository.created_at).asc(),
        )
    )
    rows = list((await session.execute(stmt)).scalars().all())
    if not rows:
        from gitseed_core.services.local_git import maybe_auto_attach_existing_local_workspace

        attached = await maybe_auto_attach_existing_local_workspace(session, project)
        if attached is not None:
            return [attached]
    return rows


async def add_repository(
    session: AsyncSession,
    actor: User,
    project_id_or_slug: str,
    *,
    backend_id: str,
    full_name: str,
    default_branch: str = "main",
    is_primary: bool | None = None,
) -> ProjectRepository:
    """Attach a Git repository to a project and record repository.added."""
    project = await require_project_maintainer(session, actor, project_id_or_slug)

    backend = await session.get(Backend, backend_id)
    if backend is None:
        raise NotFound("Backend not found")
    if backend.type != BackendType.GIT:
        raise Invalid("Repository backend must be of type 'git'")
    if project.backends_restricted:
        allowed_bids = await get_allowed_backend_ids(session, project.id)
        if backend.id not in allowed_bids:
            raise Forbidden(
                "This Git backend is not in the project's allowed backends list"
            )

    cleaned_name = full_name.strip().strip("/")
    if "/" not in cleaned_name:
        raise Invalid("Repository full_name must be in 'owner/repo' format")
    if (backend.provider or "").strip().lower() == "local":
        expected_local = f"local/{project.slug}"
        if cleaned_name != expected_local:
            raise Forbidden(
                f"Local Git repository full_name must match '{expected_local}' for this project"
            )

    existing = (
        await session.execute(
            select(ProjectRepository).where(
                ProjectRepository.project_id == project.id,
                ProjectRepository.backend_id == backend.id,
                ProjectRepository.full_name == cleaned_name,
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        raise Conflict("This repository is already attached to the project")

    existing_repos = (
        await session.execute(
            select(ProjectRepository).where(ProjectRepository.project_id == project.id)
        )
    ).scalars().all()

    make_primary = is_primary if is_primary is not None else (len(existing_repos) == 0)
    if make_primary:
        for r in existing_repos:
            if r.is_primary:
                r.is_primary = False
        await session.flush()

    now = datetime.now(UTC)
    repo = ProjectRepository(
        project_id=project.id,
        backend_id=backend.id,
        full_name=cleaned_name,
        default_branch=default_branch.strip() or "main",
        is_primary=make_primary,
        created_by=actor.id,
        created_at=now,
        updated_at=now,
    )
    session.add(repo)
    await session.flush()

    record(
        session,
        type=ActivityType.REPOSITORY_ADDED,
        actor_type=ActorType.USER,
        actor_id=actor.id,
        project_id=project.id,
        data={
            "repository_id": repo.id,
            "backend_id": backend.id,
            "full_name": repo.full_name,
            "is_primary": repo.is_primary,
        },
    )
    await session.commit()
    await session.refresh(repo)
    return repo


async def update_repository(
    session: AsyncSession,
    actor: User,
    project_id_or_slug: str,
    repo_id: int,
    *,
    default_branch: str | None = None,
    is_primary: bool | None = None,
) -> ProjectRepository:
    """Update a project repository's default branch or primary status."""
    project = await require_project_maintainer(session, actor, project_id_or_slug)
    repo = await session.get(ProjectRepository, repo_id)
    if repo is None or repo.project_id != project.id:
        raise NotFound("Project repository not found")

    if default_branch is not None:
        repo.default_branch = default_branch.strip() or "main"

    if is_primary is True and not repo.is_primary:
        others = (
            await session.execute(
                select(ProjectRepository).where(
                    ProjectRepository.project_id == project.id,
                    ProjectRepository.id != repo.id,
                    col(ProjectRepository.is_primary).is_(True),
                )
            )
        ).scalars().all()
        for other in others:
            other.is_primary = False
        await session.flush()
        repo.is_primary = True
    elif is_primary is False and repo.is_primary:
        raise Invalid(
            "Cannot unset the primary repository directly; "
            "promote another repository to primary instead"
        )

    repo.updated_at = datetime.now(UTC)
    await session.commit()
    await session.refresh(repo)
    return repo


async def remove_repository(
    session: AsyncSession,
    actor: User,
    project_id_or_slug: str,
    repo_id: int,
) -> None:
    """Detach a repository from a project and record repository.removed."""
    project = await require_project_maintainer(session, actor, project_id_or_slug)
    repo = await session.get(ProjectRepository, repo_id)
    if repo is None or repo.project_id != project.id:
        raise NotFound("Project repository not found")

    was_primary = repo.is_primary
    full_name = repo.full_name
    backend_id = repo.backend_id

    await session.delete(repo)
    await session.flush()

    if was_primary:
        next_repo = (
            await session.execute(
                select(ProjectRepository)
                .where(ProjectRepository.project_id == project.id)
                .order_by(col(ProjectRepository.created_at).asc())
            )
        ).scalars().first()
        if next_repo is not None:
            next_repo.is_primary = True

    record(
        session,
        type=ActivityType.REPOSITORY_REMOVED,
        actor_type=ActorType.USER,
        actor_id=actor.id,
        project_id=project.id,
        data={
            "repository_id": repo_id,
            "backend_id": backend_id,
            "full_name": full_name,
        },
    )
    await session.commit()


# ---------------------------------------------------------------------------
# Project Allowed Backends
# ---------------------------------------------------------------------------


async def allow_project_backend(
    session: AsyncSession,
    actor: User,
    project_id_or_slug: str,
    backend_id: str,
) -> list[str]:
    """Allow a project to use a specific backend when backends_restricted is enabled."""
    project = await require_project_maintainer(session, actor, project_id_or_slug)
    if actor.org_role != OrgRole.ADMIN:
        raise Forbidden(
            "Only organization administrators can modify project backend allowlists"
        )
    backend = await session.get(Backend, backend_id)
    if backend is None:
        raise NotFound("Backend not found")

    existing = await session.get(ProjectBackend, (project.id, backend.id))
    if existing is None:
        session.add(
            ProjectBackend(
                project_id=project.id,
                backend_id=backend.id,
                created_by=actor.id,
                created_at=datetime.now(UTC),
            )
        )
        await session.commit()

    return await get_allowed_backend_ids(session, project.id)


async def disallow_project_backend(
    session: AsyncSession,
    actor: User,
    project_id_or_slug: str,
    backend_id: str,
) -> list[str]:
    """Remove a backend from a project's allowed backend list."""
    project = await require_project_maintainer(session, actor, project_id_or_slug)
    if actor.org_role != OrgRole.ADMIN:
        raise Forbidden(
            "Only organization administrators can modify project backend allowlists"
        )
    existing = await session.get(ProjectBackend, (project.id, backend_id))
    if existing is not None:
        await session.delete(existing)
        await session.commit()

    return await get_allowed_backend_ids(session, project.id)
