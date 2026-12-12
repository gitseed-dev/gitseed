"""add named policies, workflow tracks, member gate scopes, and routine artifact continuity

Revision ID: e5a1c3f70912
Revises: d4e8f9a10b23
Create Date: 2026-12-12 09:00:00.000000

"""

from __future__ import annotations

import json
from collections.abc import Sequence
from typing import Any

import sqlalchemy as sa
import sqlmodel
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "e5a1c3f70912"
down_revision: str | Sequence[str] | None = "d4e8f9a10b23"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

DEFAULT_POLICY_ID = "plc_default00000"

_RETIRED_MODEL_REPLACEMENTS_013: dict[str, str] = {
    # Anthropic Nov 23 / Nov 30, 2026 retirements & deprecations
    "claude-sonnet-4-5": "claude-sonnet-5-5",
    "claude-sonnet-4-5-20250929": "claude-sonnet-5-5",
    "claude-opus-4-5": "claude-opus-5-5",
    "claude-opus-4-5-20251101": "claude-opus-5-5",
    "claude-opus-4-8-fast": "claude-opus-5-5",
    "claude-3-7-sonnet-20250219": "claude-sonnet-5-5",
    "claude-3-5-sonnet-20241022": "claude-sonnet-5-5",
    "claude-3-5-haiku-20241022": "claude-haiku-5-5",
    # OpenAI Dec 11, 2026 API shutdowns
    "gpt-5": "gpt-6.2-sol",
    "gpt-5-pro": "gpt-6.2-sol",
    "gpt-5-mini": "gpt-6.1-terra",
    "gpt-5-nano": "gpt-6-luna",
    "o3": "gpt-6.2-sol",
    "o3-pro": "gpt-6.2-sol",
    "o3-mini": "gpt-6.1-terra",
    "o4-mini": "gpt-6.1-terra",
    # Google Gemini Dec 1 / Dec 15, 2026 reroutes & retirements
    "gemini-4-argon": "gemini-4-neon",
    "gemini-2.5-pro": "gemini-3.8-flash",
    "gemini-2.5-flash": "gemini-3.5-flash-lite",
    "gemini-2.5-flash-lite": "gemini-3.5-flash-lite",
    # xAI legacy slugs
    "grok-code-fast-1": "grok-4.7",
    "grok-3": "grok-4.7",
    "grok-3-mini": "grok-4.7",
    # Amazon Bedrock legacy Claude 3.x slugs
    "us.anthropic.claude-3-7-sonnet-20250219-v1:0": "us.anthropic.claude-sonnet-5-5",
    "anthropic.claude-3-7-sonnet-20250219-v1:0": "us.anthropic.claude-sonnet-5-5",
    "us.anthropic.claude-3-5-sonnet-20241022-v2:0": "us.anthropic.claude-sonnet-5-5",
}


def _remap_retired_model_013(model: str) -> str | None:
    cleaned = (model or "").strip()
    if not cleaned:
        return None
    low = cleaned.lower()
    if low in _RETIRED_MODEL_REPLACEMENTS_013:
        target = _RETIRED_MODEL_REPLACEMENTS_013[low]
        return target if target != cleaned else None
    if "/" in cleaned:
        prefix, bare = cleaned.split("/", 1)
        bare_target = _RETIRED_MODEL_REPLACEMENTS_013.get(bare.lower())
        if bare_target:
            combined = f"{prefix}/{bare_target}"
            return combined if combined != cleaned else None
    return None


def _migrate_backend_models_013(raw_cfg: Any) -> tuple[dict[str, Any], bool]:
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
        seen: set[str] = set()
        for item in raw_models:
            if not isinstance(item, dict):
                continue
            mid = str(item.get("id") or "").strip()
            if not mid:
                continue
            remapped = _remap_retired_model_013(mid)
            effective_id = remapped or mid
            if remapped:
                changed = True
            key = effective_id.lower()
            if key not in seen:
                seen.add(key)
                new_models.append(
                    {**item, "id": effective_id} if remapped else item
                )
        if changed:
            if new_models and not any(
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
    else:
        raw_disc = cfg.get("discovered_models")
        if isinstance(raw_disc, list) and raw_disc:
            new_disc: list[str] = []
            seen_disc: set[str] = set()
            for entry in raw_disc:
                mid = (
                    str(entry.get("id") or "").strip()
                    if isinstance(entry, dict)
                    else str(entry or "").strip()
                )
                if not mid:
                    continue
                remapped = _remap_retired_model_013(mid)
                effective_id = remapped or mid
                if remapped:
                    changed = True
                key = effective_id.lower()
                if key not in seen_disc:
                    seen_disc.add(key)
                    new_disc.append(effective_id)
            if changed:
                cfg["discovered_models"] = new_disc

    default_mod = str(cfg.get("default_model") or "").strip()
    if default_mod:
        remapped_def = _remap_retired_model_013(default_mod)
        if remapped_def:
            cfg["default_model"] = remapped_def
            changed = True

    return cfg, changed


def upgrade() -> None:
    """Upgrade schema from 0.1.2 to 0.1.3 preserving all existing deployments."""
    # 1. Named top-level Policies (`policy_definition`)
    op.create_table(
        "policy_definition",
        sa.Column("id", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("slug", sa.String(length=64), nullable=False),
        sa.Column("description", sa.Text(), server_default="", nullable=False),
        sa.Column(
            "is_org_default",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
        sa.Column("source_backend_id", sa.String(), nullable=True),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("archived_by", sa.String(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("created_by", sa.String(), nullable=True),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("updated_by", sa.String(), nullable=True),
        sa.CheckConstraint(
            "slug ~ '^[a-z0-9][a-z0-9-]{1,62}$'",
            name="ck_policy_definition_slug_format",
        ),
        sa.CheckConstraint(
            "archived_at IS NOT NULL OR archived_by IS NULL",
            name="ck_policy_definition_archived_by",
        ),
        sa.CheckConstraint(
            "NOT is_org_default OR archived_at IS NULL",
            name="ck_policy_definition_default_active",
        ),
        sa.ForeignKeyConstraint(
            ["archived_by"],
            ["user.id"],
            name=op.f("fk_policy_definition_archived_by_user"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["created_by"],
            ["user.id"],
            name=op.f("fk_policy_definition_created_by_user"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["source_backend_id"],
            ["backend.id"],
            name=op.f("fk_policy_definition_source_backend_id_backend"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["updated_by"],
            ["user.id"],
            name=op.f("fk_policy_definition_updated_by_user"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_policy_definition")),
    )
    op.create_index(
        "ux_policy_definition_slug_active",
        "policy_definition",
        ["slug"],
        unique=True,
        postgresql_where=sa.text("archived_at IS NULL"),
    )
    op.create_index(
        "ux_policy_definition_org_default",
        "policy_definition",
        ["is_org_default"],
        unique=True,
        postgresql_where=sa.text("is_org_default IS TRUE AND archived_at IS NULL"),
    )

    # 2. Project <-> Policy attachments (`project_policy`)
    op.create_table(
        "project_policy",
        sa.Column("project_id", sa.String(), nullable=False),
        sa.Column("policy_id", sa.String(), nullable=False),
        sa.Column(
            "is_default",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
        sa.Column(
            "position",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("created_by", sa.String(), nullable=True),
        sa.ForeignKeyConstraint(
            ["created_by"],
            ["user.id"],
            name=op.f("fk_project_policy_created_by_user"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["policy_id"],
            ["policy_definition.id"],
            name=op.f("fk_project_policy_policy_id_policy_definition"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["project.id"],
            name=op.f("fk_project_policy_project_id_project"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("project_id", "policy_id", name=op.f("pk_project_policy")),
    )
    op.create_index("ix_project_policy_policy", "project_policy", ["policy_id"], unique=False)
    op.create_index(
        "ux_project_policy_default",
        "project_policy",
        ["project_id"],
        unique=True,
        postgresql_where=sa.text("is_default IS TRUE"),
    )

    # 3. Seed the Default Policy and link existing `policy` stage rows + `project`s
    conn = op.get_bind()
    conn.execute(
        sa.text(
            "INSERT INTO policy_definition (id, name, slug, description, is_org_default) "
            "VALUES (:id, 'Default', 'default', "
            "'Organization default 5-stage SDLC policy', TRUE) "
            "ON CONFLICT (id) DO NOTHING"
        ),
        {"id": DEFAULT_POLICY_ID},
    )

    op.add_column(
        "policy",
        sa.Column("policy_definition_id", sa.String(), nullable=True),
    )
    op.create_foreign_key(
        op.f("fk_policy_policy_definition_id_policy_definition"),
        "policy",
        "policy_definition",
        ["policy_definition_id"],
        ["id"],
        ondelete="CASCADE",
    )
    conn.execute(
        sa.text(
            "UPDATE policy SET policy_definition_id = :id WHERE policy_definition_id IS NULL"
        ),
        {"id": DEFAULT_POLICY_ID},
    )

    op.drop_index("ux_policy_org_stage", table_name="policy")
    op.drop_index("ux_policy_project_stage", table_name="policy")
    op.create_index(
        "ux_policy_org_def_stage",
        "policy",
        [sa.text("COALESCE(policy_definition_id, '__default__')"), "stage"],
        unique=True,
        postgresql_where=sa.text("project_id IS NULL"),
    )
    op.create_index(
        "ux_policy_project_def_stage",
        "policy",
        ["project_id", sa.text("COALESCE(policy_definition_id, '__default__')"), "stage"],
        unique=True,
        postgresql_where=sa.text("project_id IS NOT NULL"),
    )
    op.create_index(
        "ix_policy_definition",
        "policy",
        ["policy_definition_id"],
        unique=False,
        postgresql_where=sa.text("policy_definition_id IS NOT NULL"),
    )

    conn.execute(
        sa.text(
            "INSERT INTO project_policy (project_id, policy_id, is_default, position) "
            "SELECT id, :policy_id, TRUE, 0 FROM project "
            "ON CONFLICT (project_id, policy_id) DO NOTHING"
        ),
        {"policy_id": DEFAULT_POLICY_ID},
    )

    # 4. Granular per-gate member role presets and stage scopes (`project_member`)
    op.add_column(
        "project_member",
        sa.Column("role_preset", sa.String(length=40), nullable=True),
    )
    op.add_column(
        "project_member",
        sa.Column(
            "allowed_stages",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=True,
        ),
    )

    # 5. Workflow Tracks on `org_settings` (existing <= 0.1.2 rows preserve 'full';
    #    fresh installs default to 'streamlined') and `seed` (`workflow_track` + `policy_id`)
    op.add_column(
        "org_settings",
        sa.Column(
            "default_workflow_track",
            sa.String(length=32),
            server_default="full",
            nullable=False,
        ),
    )
    op.create_check_constraint(
        "ck_org_settings_workflow_track",
        "org_settings",
        "default_workflow_track IN ('full', 'streamlined', 'fast_track')",
    )
    op.alter_column(
        "org_settings",
        "default_workflow_track",
        server_default="streamlined",
    )

    op.add_column(
        "seed",
        sa.Column(
            "workflow_track",
            sa.String(length=32),
            server_default="full",
            nullable=False,
        ),
    )
    op.create_check_constraint(
        "ck_seed_workflow_track",
        "seed",
        "workflow_track IN ('full', 'streamlined', 'fast_track')",
    )
    op.add_column(
        "seed",
        sa.Column("policy_id", sa.String(), nullable=True),
    )
    op.create_foreign_key(
        op.f("fk_seed_policy_id_policy_definition"),
        "seed",
        "policy_definition",
        ["policy_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(
        "ix_seed_policy",
        "seed",
        ["policy_id"],
        unique=False,
        postgresql_where=sa.text("policy_id IS NOT NULL"),
    )

    # 6. Routine artifact continuity toggle (`routine.include_previous_artifacts`)
    op.add_column(
        "routine",
        sa.Column(
            "include_previous_artifacts",
            sa.Boolean(),
            server_default=sa.text("true"),
            nullable=False,
        ),
    )

    # 7. Migrate late-Nov / Dec 2026 retired inference model slugs in existing DB rows
    is_postgres = conn.dialect.name == "postgresql"
    backend_rows = conn.execute(
        sa.text("SELECT id, config FROM backend WHERE type = 'inference'")
    ).fetchall()
    for row in backend_rows:
        updated_cfg, cfg_changed = _migrate_backend_models_013(row[1])
        if not cfg_changed:
            continue
        serialized = json.dumps(updated_cfg)
        if is_postgres:
            conn.execute(
                sa.text(
                    "UPDATE backend SET config = CAST(:cfg AS jsonb) WHERE id = :id"
                ),
                {"cfg": serialized, "id": row[0]},
            )
        else:
            conn.execute(
                sa.text("UPDATE backend SET config = :cfg WHERE id = :id"),
                {"cfg": serialized, "id": row[0]},
            )

    for tbl in ("agent", "agent_session"):
        try:
            has_tbl = sa.inspect(conn).has_table(tbl)
        except Exception:
            has_tbl = True
        if not has_tbl:
            continue
        rows = conn.execute(sa.text(f"SELECT id, model FROM {tbl}")).fetchall()
        for row in rows:
            remapped = _remap_retired_model_013(str(row[1] or ""))
            if remapped:
                conn.execute(
                    sa.text(f"UPDATE {tbl} SET model = :model WHERE id = :id"),
                    {"model": remapped, "id": row[0]},
                )


def downgrade() -> None:
    """Downgrade schema back to 0.1.2."""
    op.drop_column("routine", "include_previous_artifacts")

    op.drop_index("ix_seed_policy", table_name="seed")
    op.drop_constraint(op.f("fk_seed_policy_id_policy_definition"), "seed", type_="foreignkey")
    op.drop_column("seed", "policy_id")
    op.drop_constraint("ck_seed_workflow_track", "seed", type_="check")
    op.drop_column("seed", "workflow_track")

    op.drop_constraint("ck_org_settings_workflow_track", "org_settings", type_="check")
    op.drop_column("org_settings", "default_workflow_track")

    op.drop_column("project_member", "allowed_stages")
    op.drop_column("project_member", "role_preset")

    conn = op.get_bind()
    conn.execute(
        sa.text(
            "DELETE FROM policy WHERE policy_definition_id IS NOT NULL "
            "AND policy_definition_id <> :id"
        ),
        {"id": DEFAULT_POLICY_ID},
    )

    op.drop_index("ix_policy_definition", table_name="policy")
    op.drop_index("ux_policy_project_def_stage", table_name="policy")
    op.drop_index("ux_policy_org_def_stage", table_name="policy")
    op.create_index(
        "ux_policy_org_stage",
        "policy",
        ["stage"],
        unique=True,
        postgresql_where=sa.text("project_id IS NULL"),
    )
    op.create_index(
        "ux_policy_project_stage",
        "policy",
        ["project_id", "stage"],
        unique=True,
        postgresql_where=sa.text("project_id IS NOT NULL"),
    )
    op.drop_constraint(
        op.f("fk_policy_policy_definition_id_policy_definition"),
        "policy",
        type_="foreignkey",
    )
    op.drop_column("policy", "policy_definition_id")

    op.drop_index("ux_project_policy_default", table_name="project_policy")
    op.drop_index("ix_project_policy_policy", table_name="project_policy")
    op.drop_table("project_policy")

    op.drop_index("ux_policy_definition_org_default", table_name="policy_definition")
    op.drop_index("ux_policy_definition_slug_active", table_name="policy_definition")
    op.drop_table("policy_definition")

