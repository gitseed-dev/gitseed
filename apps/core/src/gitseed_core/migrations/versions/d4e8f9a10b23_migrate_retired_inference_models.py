"""migrate retired inference model slugs in backend and agent records

Revision ID: d4e8f9a10b23
Revises: c7f4a812b901
Create Date: 2026-12-05 17:20:00.000000

"""

from __future__ import annotations

import json
from collections.abc import Sequence
from typing import Any

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "d4e8f9a10b23"
down_revision: str | Sequence[str] | None = "c7f4a812b901"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_RETIRED_REPLACEMENTS: dict[str, str] = {
    "gemini-4-argon": "gemini-4-neon",
    "gemini-3.5-flash": "gemini-3.8-flash",
    "gemini-3.1-flash-lite": "gemini-3.5-flash-lite",
    "gemini-3.1-pro": "gemini-4-neon",
}

_ANTIGRAVITY_UNSUPPORTED_IDS: frozenset[str] = frozenset(
    {
        "gemini-4-argon",
        "gemini-3.8-flash",
        "gemini-3.5-flash",
        "gemini-3.5-flash-lite",
        "gemini-3.1-pro",
        "gemini-3.1-flash-lite",
    }
)


def _migrate_runtime_model(runtime: str, model: str) -> str | None:
    """Return replacement model slug for `agent.model` / `agent_session.model`, or None."""
    cleaned_model = (model or "").strip()
    if not cleaned_model:
        return None
    low = cleaned_model.lower()
    norm_runtime = (runtime or "").strip().lower()
    new_model: str | None = None
    if norm_runtime == "antigravity" and low in _ANTIGRAVITY_UNSUPPORTED_IDS:
        new_model = "gemini-4-neon"
    elif low in _RETIRED_REPLACEMENTS:
        new_model = _RETIRED_REPLACEMENTS[low]
    return new_model if (new_model and new_model != cleaned_model) else None


def _migrate_backend_config(raw_cfg: Any, *, is_antigravity: bool) -> tuple[dict[str, Any], bool]:
    if isinstance(raw_cfg, str):
        try:
            loaded = json.loads(raw_cfg)
            cfg: dict[str, Any] = dict(loaded) if isinstance(loaded, dict) else {}
        except Exception:
            return {}, False
    elif isinstance(raw_cfg, dict):
        cfg = dict(raw_cfg)
    else:
        return {}, False

    changed = False
    raw_models = cfg.get("models")
    if isinstance(raw_models, list) and raw_models:
        new_models: list[dict[str, Any]] = []
        seen_ids: set[str] = set()
        for item in raw_models:
            if not isinstance(item, dict):
                continue
            mid = str(item.get("id") or "").strip()
            if not mid:
                continue
            low = mid.lower()
            if is_antigravity and low in _ANTIGRAVITY_UNSUPPORTED_IDS:
                if low in ("gemini-4-argon", "gemini-3.1-pro") and "gemini-4-neon" not in seen_ids:
                    seen_ids.add("gemini-4-neon")
                    new_models.append({**item, "id": "gemini-4-neon"})
                changed = True
                continue
            replacement = _RETIRED_REPLACEMENTS.get(low)
            if replacement:
                changed = True
                if replacement.lower() not in seen_ids:
                    seen_ids.add(replacement.lower())
                    new_models.append({**item, "id": replacement})
            elif low not in seen_ids:
                seen_ids.add(low)
                new_models.append(item)

        if changed:
            if new_models:
                if not any(
                    bool(m.get("is_default")) and m.get("enabled", True) for m in new_models
                ):
                    for m in new_models:
                        if m.get("enabled", True):
                            m["is_default"] = True
                            break
                cfg["models"] = new_models
                cfg["discovered_models"] = [
                    str(m["id"]) for m in new_models if m.get("enabled", True)
                ]
            elif is_antigravity:
                cfg["models"] = [
                    {
                        "id": "gemini-4-neon",
                        "name": "Gemini 4 Neon",
                        "enabled": True,
                        "is_default": True,
                    }
                ]
                cfg["discovered_models"] = ["gemini-4-neon"]
            else:
                cfg["models"] = []
                cfg["discovered_models"] = []
    else:
        raw_discovered = cfg.get("discovered_models")
        if isinstance(raw_discovered, list) and raw_discovered:
            new_discovered: list[str] = []
            seen_disc: set[str] = set()
            disc_changed = False
            for entry in raw_discovered:
                mid = (
                    str(entry.get("id") or "").strip()
                    if isinstance(entry, dict)
                    else str(entry or "").strip()
                )
                if not mid:
                    continue
                low = mid.lower()
                if is_antigravity and low in _ANTIGRAVITY_UNSUPPORTED_IDS:
                    disc_changed = True
                    if low in ("gemini-4-argon", "gemini-3.1-pro") and "gemini-4-neon" not in seen_disc:
                        seen_disc.add("gemini-4-neon")
                        new_discovered.append("gemini-4-neon")
                    continue
                replacement = _RETIRED_REPLACEMENTS.get(low)
                if replacement:
                    disc_changed = True
                    if replacement.lower() not in seen_disc:
                        seen_disc.add(replacement.lower())
                        new_discovered.append(replacement)
                elif low not in seen_disc:
                    seen_disc.add(low)
                    new_discovered.append(mid)
            if disc_changed:
                if not new_discovered and is_antigravity:
                    new_discovered = ["gemini-4-neon"]
                cfg["discovered_models"] = new_discovered
                changed = True

    default_mod = str(cfg.get("default_model") or "").strip()
    if default_mod:
        def_low = default_mod.lower()
        if def_low in _RETIRED_REPLACEMENTS or (
            is_antigravity and def_low in _ANTIGRAVITY_UNSUPPORTED_IDS
        ):
            cfg["default_model"] = (
                "gemini-4-neon"
                if is_antigravity
                else _RETIRED_REPLACEMENTS.get(def_low, "gemini-4-neon")
            )
            changed = True

    return cfg, changed


def upgrade() -> None:
    """Replace retired inference model slugs in persisted `backend.config`, `agent.model`, and `agent_session.model` rows."""
    conn = op.get_bind()
    is_postgres = conn.dialect.name == "postgresql"

    backend_rows = conn.execute(
        sa.text("SELECT id, provider, config FROM backend WHERE type = 'inference'")
    ).fetchall()
    for row in backend_rows:
        bid = row[0]
        provider = str(row[1] or "").strip().lower()
        updated_cfg, changed = _migrate_backend_config(
            row[2], is_antigravity=(provider == "antigravity")
        )
        if not changed:
            continue
        serialized = json.dumps(updated_cfg)
        if is_postgres:
            conn.execute(
                sa.text(
                    "UPDATE backend SET config = CAST(:cfg AS jsonb) WHERE id = :id"
                ),
                {"cfg": serialized, "id": bid},
            )
        else:
            conn.execute(
                sa.text("UPDATE backend SET config = :cfg WHERE id = :id"),
                {"cfg": serialized, "id": bid},
            )

    agent_rows = conn.execute(sa.text("SELECT id, runtime, model FROM agent")).fetchall()
    for row in agent_rows:
        aid = row[0]
        new_model = _migrate_runtime_model(str(row[1] or ""), str(row[2] or ""))
        if new_model:
            conn.execute(
                sa.text("UPDATE agent SET model = :model WHERE id = :id"),
                {"model": new_model, "id": aid},
            )

    try:
        has_agent_session = sa.inspect(conn).has_table("agent_session")
    except Exception:
        has_agent_session = True
    if has_agent_session:
        session_rows = conn.execute(
            sa.text("SELECT id, runtime, model FROM agent_session")
        ).fetchall()
        for row in session_rows:
            sid = row[0]
            new_model = _migrate_runtime_model(str(row[1] or ""), str(row[2] or ""))
            if new_model:
                conn.execute(
                    sa.text("UPDATE agent_session SET model = :model WHERE id = :id"),
                    {"model": new_model, "id": sid},
                )


def downgrade() -> None:
    """No-op downgrade: retired upstream model slugs remain invalid if restored."""
    pass

