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
                if low == "gemini-4-argon" and "gemini-4-neon" not in seen_ids:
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

        if changed and new_models:
            if not any(bool(m.get("is_default")) and m.get("enabled", True) for m in new_models):
                for m in new_models:
                    if m.get("enabled", True):
                        m["is_default"] = True
                        break
            cfg["models"] = new_models
            cfg["discovered_models"] = [
                str(m["id"]) for m in new_models if m.get("enabled", True)
            ]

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
    """Replace retired inference model slugs in persisted `backend.config` and `agent.model` rows."""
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
        runtime = str(row[1] or "").strip().lower()
        model = str(row[2] or "").strip()
        low = model.lower()
        new_model: str | None = None
        if runtime == "antigravity" and low in _ANTIGRAVITY_UNSUPPORTED_IDS:
            new_model = "gemini-4-neon"
        elif low in _RETIRED_REPLACEMENTS:
            new_model = _RETIRED_REPLACEMENTS[low]
        if new_model and new_model != model:
            conn.execute(
                sa.text("UPDATE agent SET model = :model WHERE id = :id"),
                {"model": new_model, "id": aid},
            )


def downgrade() -> None:
    """No-op downgrade: retired upstream model slugs remain invalid if restored."""
    pass

