"""Follow-up seed suggestions, 1-click planting, and bounded autonomous chaining."""

from __future__ import annotations

import logging
import re
from datetime import UTC, datetime
from typing import Any

from gitseed_common.enums import ActorType, RunStatus, SeedStage, SeedStatus
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select

from gitseed_core.models.project import Project
from gitseed_core.models.run import Run
from gitseed_core.models.seed import Seed, SeedComment
from gitseed_core.models.seed_link import SeedLink
from gitseed_core.models.user import User
from gitseed_core.services.errors import Invalid, NotFound
from gitseed_core.services.seed_links import list_links_for_seed
from gitseed_core.services.seeds import _require_seed_developer, create_seed, get_seed

logger = logging.getLogger("uvicorn.error")

VALID_FOLLOW_UP_MODES = frozenset({"off", "suggest", "auto_stage", "auto_chain"})
DEFAULT_FOLLOW_UP_MODE = "suggest"
DEFAULT_FOLLOW_UP_MAX_PER_SEED = 2
DEFAULT_FOLLOW_UP_MAX_CHAIN_DEPTH = 2

_STAGE_PRIORITY: tuple[SeedStage, ...] = (
    SeedStage.REVIEW,
    SeedStage.EXECUTE,
    SeedStage.PLAN,
)


_TITLE_STOPWORDS = frozenset(
    {
        "a",
        "an",
        "the",
        "and",
        "or",
        "for",
        "to",
        "of",
        "in",
        "on",
        "with",
        "by",
        "from",
        "via",
        "into",
        "add",
        "adding",
        "implement",
        "implementing",
        "create",
        "build",
        "update",
        "support",
        "improve",
        "refactor",
        "fix",
        "enable",
        "make",
        "new",
        "seed",
        "follow",
        "up",
    }
)


def _norm_title(value: str) -> str:
    return " ".join(value.strip().lower().split())


def _title_tokens(value: str) -> set[str]:
    raw = re.findall(r"[a-z0-9]+", value.lower())
    return {t for t in raw if len(t) >= 2 and t not in _TITLE_STOPWORDS}


def titles_substantially_match(a: str, b: str) -> bool:
    """Return True if two seed titles are identical or share >= 65% meaningful tokens."""
    na, nb = _norm_title(a), _norm_title(b)
    if not na or not nb:
        return False
    if na == nb:
        return True
    ta, tb = _title_tokens(a), _title_tokens(b)
    if len(ta) < 2 or len(tb) < 2:
        return False
    overlap = len(ta & tb)
    union = len(ta | tb)
    if union > 0 and (overlap / union) >= 0.65:
        return True
    smaller = min(len(ta), len(tb))
    larger = max(len(ta), len(tb))
    return smaller >= 2 and overlap == smaller and (smaller / larger) >= 0.6


async def list_existing_project_seed_summaries(
    session: AsyncSession,
    project_id: str,
    *,
    exclude_seed_id: str | None = None,
    limit: int = 25,
) -> list[dict[str, Any]]:
    """Return compact `{id, number, title, status}` rows for recent non-closed seeds in a project."""
    stmt = (
        select(Seed)
        .where(
            Seed.project_id == project_id,
            col(Seed.status) != SeedStatus.CLOSED,
        )
        .order_by(col(Seed.number).desc())
        .limit(limit)
    )
    if exclude_seed_id:
        stmt = stmt.where(Seed.id != exclude_seed_id)
    rows = (await session.execute(stmt)).scalars().all()
    return [
        {
            "seed_id": s.id,
            "number": s.number,
            "title": s.title,
            "status": str(s.status),
        }
        for s in rows
    ]


def get_project_follow_up_settings(project: Project | None) -> dict[str, Any]:
    """Return normalized follow-up settings from `project.sandbox_config`."""
    raw_sbx = getattr(project, "sandbox_config", None) if project is not None else None
    sbx = raw_sbx if isinstance(raw_sbx, dict) else {}
    raw_mode = str(sbx.get("follow_up_mode") or DEFAULT_FOLLOW_UP_MODE).strip().lower()
    mode = raw_mode if raw_mode in VALID_FOLLOW_UP_MODES else DEFAULT_FOLLOW_UP_MODE

    raw_max = sbx.get("follow_up_max_per_seed")
    max_per_seed = (
        max(1, min(3, int(raw_max)))
        if isinstance(raw_max, int) and not isinstance(raw_max, bool)
        else DEFAULT_FOLLOW_UP_MAX_PER_SEED
    )

    raw_depth = sbx.get("follow_up_max_chain_depth")
    max_chain_depth = (
        max(0, min(20, int(raw_depth)))
        if isinstance(raw_depth, int) and not isinstance(raw_depth, bool)
        else DEFAULT_FOLLOW_UP_MAX_CHAIN_DEPTH
    )

    return {
        "mode": mode,
        "max_per_seed": max_per_seed,
        "max_chain_depth": max_chain_depth,
    }


async def compute_follow_up_chain_depth(session: AsyncSession, seed_id: str) -> int:
    """Count how many `follow_up` hops separate `seed_id` from a root seed (cycle-safe)."""
    depth = 0
    current = seed_id
    visited: set[str] = {seed_id}
    for _ in range(20):
        parent_link = (
            await session.execute(
                select(SeedLink)
                .where(
                    SeedLink.source_seed_id == current,
                    SeedLink.kind == "follow_up",
                )
                .order_by(col(SeedLink.created_at).asc())
                .limit(1)
            )
        ).scalars().first()
        if parent_link is None or parent_link.target_seed_id in visited:
            break
        depth += 1
        current = parent_link.target_seed_id
        visited.add(current)
    return depth


async def _collect_raw_suggestions(
    session: AsyncSession, seed: Seed
) -> list[dict[str, Any]]:
    """Collect deduplicated `suggested_follow_ups` from the seed's latest succeeded stage runs."""
    runs = (
        await session.execute(
            select(Run)
            .where(
                Run.seed_id == seed.id,
                Run.status == RunStatus.SUCCEEDED,
                col(Run.stage).in_(list(_STAGE_PRIORITY)),
            )
            .order_by(col(Run.finished_at).desc(), col(Run.created_at).desc())
        )
    ).scalars().all()

    latest_by_stage: dict[SeedStage, Run] = {}
    for run in runs:
        if run.stage not in latest_by_stage:
            latest_by_stage[run.stage] = run

    links = await list_links_for_seed(session, seed.id)
    existing_candidates: list[dict[str, Any]] = [
        {
            "seed_id": lnk["seed_id"],
            "number": lnk["number"],
            "title": str(lnk.get("title") or ""),
            "status": str(lnk.get("status") or ""),
        }
        for lnk in links
        if lnk.get("relation") == "followed_up_by"
    ]
    seen_existing_ids = {str(c["seed_id"]) for c in existing_candidates}
    project_seeds = await list_existing_project_seed_summaries(
        session, seed.project_id, exclude_seed_id=seed.id, limit=100
    )
    for ps in project_seeds:
        if str(ps["seed_id"]) not in seen_existing_ids:
            existing_candidates.append(ps)
            seen_existing_ids.add(str(ps["seed_id"]))

    def _find_matching_existing(candidate_title: str) -> dict[str, Any] | None:
        for ex in existing_candidates:
            if titles_substantially_match(candidate_title, str(ex["title"])):
                return ex
        return None

    items: list[dict[str, Any]] = []
    seen_titles: set[str] = set()
    for stage in _STAGE_PRIORITY:
        stage_run = latest_by_stage.get(stage)
        if stage_run is None or not isinstance(stage_run.output, dict):
            continue
        raw_list = stage_run.output.get("suggested_follow_ups")
        if not isinstance(raw_list, list):
            continue
        dismissed_set = {
            _norm_title(str(x))
            for x in (stage_run.output.get("_dismissed_follow_ups") or [])
            if isinstance(x, str) and x.strip()
        }
        for entry in raw_list:
            if not isinstance(entry, dict):
                continue
            title = str(entry.get("title") or "").strip()[:200]
            if len(title) < 2:
                continue
            norm = _norm_title(title)
            if norm in seen_titles:
                continue
            seen_titles.add(norm)
            raw_prio = str(entry.get("priority") or "medium").strip().lower()
            priority = raw_prio if raw_prio in ("low", "medium", "high") else "medium"
            planted = _find_matching_existing(title)
            items.append(
                {
                    "index": len(items),
                    "title": title,
                    "description": str(entry.get("description") or "").strip(),
                    "rationale": (
                        str(entry.get("rationale")).strip()
                        if entry.get("rationale") is not None and str(entry.get("rationale")).strip()
                        else None
                    ),
                    "priority": priority,
                    "source_stage": stage.value,
                    "run_id": stage_run.id,
                    "dismissed": norm in dismissed_set,
                    "planted_seed_id": planted["seed_id"] if planted else None,
                    "planted_seed_number": planted["number"] if planted else None,
                    "planted_seed_status": planted["status"] if planted else None,
                }
            )
    return items


async def get_seed_follow_up_suggestions(
    session: AsyncSession, actor: User, seed_id: str
) -> dict[str, Any]:
    """Return follow-up suggestions and project follow-up policy state for a seed."""
    seed = await get_seed(session, actor, seed_id)
    project = await session.get(Project, seed.project_id)
    cfg = get_project_follow_up_settings(project)
    items = await _collect_raw_suggestions(session, seed)
    depth = await compute_follow_up_chain_depth(session, seed.id)
    return {
        "items": items,
        "mode": cfg["mode"],
        "max_per_seed": cfg["max_per_seed"],
        "max_chain_depth": cfg["max_chain_depth"],
        "chain_depth": depth,
    }


async def _create_linked_follow_up_seed(
    session: AsyncSession,
    *,
    parent_seed: Seed,
    actor: User,
    suggestion: dict[str, Any],
    staged: bool,
) -> Seed:
    desc_parts: list[str] = []
    if suggestion.get("description"):
        desc_parts.append(str(suggestion["description"]))
    if suggestion.get("rationale"):
        desc_parts.append(f"**Rationale (from #{parent_seed.number})**: {suggestion['rationale']}")
    description = "\n\n".join(desc_parts).strip() or f"Follow-up from seed #{parent_seed.number}."

    child = await create_seed(
        session,
        actor,
        project_id=parent_seed.project_id,
        title=str(suggestion["title"]),
        description=description,
        tags=list(parent_seed.tags or []),
        workflow_track=parent_seed.workflow_track,
        policy_id=parent_seed.policy_id,
        autonomy=parent_seed.autonomy,
        staged=staged,
    )
    link = SeedLink(
        project_id=parent_seed.project_id,
        source_seed_id=child.id,
        target_seed_id=parent_seed.id,
        kind="follow_up",
        created_by=actor.id,
        created_at=datetime.now(UTC),
    )
    session.add(link)
    await session.flush()
    return child


async def plant_follow_up_suggestion(
    session: AsyncSession,
    actor: User,
    seed_id: str,
    index: int,
    *,
    start: bool = False,
) -> Seed:
    """Create a linked follow-up seed from suggestion `index` (staged or immediately queued)."""
    seed = await get_seed(session, actor, seed_id)
    await _require_seed_developer(session, actor, seed)
    items = await _collect_raw_suggestions(session, seed)
    if index < 0 or index >= len(items):
        raise NotFound("Follow-up suggestion not found")
    item = items[index]
    if item.get("planted_seed_id"):
        existing = await session.get(Seed, str(item["planted_seed_id"]))
        if existing is not None:
            return existing
    child = await _create_linked_follow_up_seed(
        session,
        parent_seed=seed,
        actor=actor,
        suggestion=item,
        staged=not start,
    )
    await session.commit()
    await session.refresh(child)
    return child


async def dismiss_follow_up_suggestion(
    session: AsyncSession,
    actor: User,
    seed_id: str,
    index: int,
) -> dict[str, Any]:
    """Mark a follow-up suggestion as dismissed on its originating Run.output."""
    seed = await get_seed(session, actor, seed_id)
    await _require_seed_developer(session, actor, seed)
    items = await _collect_raw_suggestions(session, seed)
    if index < 0 or index >= len(items):
        raise NotFound("Follow-up suggestion not found")
    item = items[index]
    run = await session.get(Run, str(item["run_id"]))
    if run is None:
        raise Invalid("Originating run not found")
    out = dict(run.output) if isinstance(run.output, dict) else {}
    dismissed = [
        str(x) for x in (out.get("_dismissed_follow_ups") or []) if isinstance(x, str) and x.strip()
    ]
    norm = _norm_title(str(item["title"]))
    if norm not in {_norm_title(x) for x in dismissed}:
        dismissed.append(norm)
    out["_dismissed_follow_ups"] = dismissed
    run.output = out
    session.add(run)
    await session.commit()
    return await get_seed_follow_up_suggestions(session, actor, seed_id)


async def process_completed_seed_follow_ups(
    session: AsyncSession,
    seed: Seed,
    *,
    actor_user_id: str | None = None,
) -> list[Seed]:
    """Auto-stage or auto-chain follow-up seeds when `seed` reaches `MERGED`."""
    if seed.status != SeedStatus.MERGED:
        return []
    project = await session.get(Project, seed.project_id)
    cfg = get_project_follow_up_settings(project)
    mode = str(cfg["mode"])
    if mode not in ("auto_stage", "auto_chain"):
        return []

    items = await _collect_raw_suggestions(session, seed)
    pending = [
        it for it in items if not it.get("dismissed") and not it.get("planted_seed_id")
    ][: int(cfg["max_per_seed"])]
    if not pending:
        return []

    actor: User | None = None
    for candidate_id in (actor_user_id, seed.created_by):
        if candidate_id:
            u = await session.get(User, candidate_id)
            if u is not None and u.suspended_at is None:
                actor = u
                break
    if actor is None:
        return []

    depth = await compute_follow_up_chain_depth(session, seed.id)
    max_depth = int(cfg["max_chain_depth"])
    auto_start = mode == "auto_chain" and (max_depth == 0 or depth < max_depth)
    depth_capped = mode == "auto_chain" and max_depth > 0 and depth >= max_depth

    created: list[Seed] = []
    for item in pending:
        child = await _create_linked_follow_up_seed(
            session,
            parent_seed=seed,
            actor=actor,
            suggestion=item,
            staged=not auto_start,
        )
        created.append(child)

    if created:
        action_label = (
            "Auto-chained and queued"
            if auto_start
            else (
                f"Auto-staged (chain depth limit {max_depth} reached; awaiting manual start)"
                if depth_capped
                else "Auto-staged as draft"
            )
        )
        bullet_lines = "\n".join(
            f"- **#{c.number} {c.title}** (`{c.status}`)" for c in created
        )
        session.add(
            SeedComment(
                seed_id=seed.id,
                stage=SeedStage.MERGE,
                author_type=ActorType.SYSTEM,
                author_id="system",
                body=f"{action_label} {len(created)} follow-up seed(s):\n{bullet_lines}",
            )
        )
        await session.flush()

    return created


async def safe_process_completed_seed_follow_ups(
    session: AsyncSession,
    seed: Seed,
    *,
    actor_user_id: str | None = None,
) -> list[Seed]:
    """Best-effort wrapper around `process_completed_seed_follow_ups` so merges never fail."""
    try:
        return await process_completed_seed_follow_ups(
            session, seed, actor_user_id=actor_user_id
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "Follow-up seed processing failed for seed %s: %s",
            seed.id,
            type(exc).__name__,
        )
        return []
