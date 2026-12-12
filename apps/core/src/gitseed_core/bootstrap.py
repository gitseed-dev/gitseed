import asyncio
import logging
import os
import secrets
from contextlib import AsyncExitStack, suppress
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from gitseed_common.enums import (
    AgentSessionStatus,
    BackendHealth,
    BackendType,
    OrgRole,
    UserStatus,
)
from sqlalchemy import func, inspect, select, text, update
from sqlmodel import SQLModel, col

import gitseed_core.models  # noqa: F401
from gitseed_core.config import settings
from gitseed_core.db import AsyncSessionLocal, engine
from gitseed_core.models.agent import Agent
from gitseed_core.models.agent_session import AgentSession
from gitseed_core.models.backend import Backend
from gitseed_core.models.settings import OrgSettings
from gitseed_core.models.user import User
from gitseed_core.security import hash_password
from gitseed_core.services.backends import provision_sdlc_agents_for_backend
from gitseed_core.services.compute_runtime import (
    INCLUSTER_TOKEN_PATH,
    read_incluster_k8s_namespace,
)
from gitseed_core.services.policies import (
    ensure_default_policy_definition,
    ensure_org_policies,
)

logger = logging.getLogger("uvicorn.error")


def _build_default_compute_backend() -> Backend | None:
    """Build the default compute backend (Local Docker or In-Cluster Kubernetes)."""
    mode = (settings.GITSEED_BOOTSTRAP_COMPUTE_PROVIDER or "auto").strip().lower()
    if mode == "none":
        return None

    in_k8s_cluster = bool(
        os.environ.get("KUBERNETES_SERVICE_HOST") or INCLUSTER_TOKEN_PATH.is_file()
    )
    has_docker_sock = os.path.exists("/var/run/docker.sock")
    use_k8s = mode in ("kubernetes", "k8s") or (
        mode == "auto" and in_k8s_cluster and not has_docker_sock
    )

    if use_k8s:
        runner_ns = settings.RUNNER_K8S_NAMESPACE.strip() or read_incluster_k8s_namespace("default")
        isolation = settings.K8S_NAMESPACE_ISOLATION.strip().lower() or "workload"
        if isolation not in ("shared", "workload", "project"):
            isolation = "workload"
        sandbox_ns = settings.SANDBOX_K8S_NAMESPACE.strip() or (
            f"{runner_ns}-sandboxes" if isolation in ("workload", "project") else runner_ns
        )
        k8s_cfg: dict[str, str] = {
            "namespace": runner_ns,
            "sandbox_namespace": sandbox_ns,
            "namespace_isolation": isolation,
        }
        if settings.RUNNER_K8S_SERVICE_ACCOUNT.strip():
            k8s_cfg["service_account"] = settings.RUNNER_K8S_SERVICE_ACCOUNT.strip()
        return Backend(
            name="In-Cluster Kubernetes",
            type=BackendType.COMPUTE,
            provider="kubernetes",
            endpoint=(settings.K8S_API_URL or "https://kubernetes.default.svc").strip(),
            config=k8s_cfg,
            capacity=4,
            access_restricted=False,
            health=BackendHealth.HEALTHY,
            enabled=True,
        )

    return Backend(
        name="Local Docker",
        type=BackendType.COMPUTE,
        provider="docker",
        endpoint="unix:///var/run/docker.sock",
        capacity=2,
        access_restricted=False,
        health=BackendHealth.HEALTHY,
        enabled=True,
    )


def _build_default_gitseed_mcp_backend() -> Backend:
    """Build the pre-seeded built-in GitSeed Control Plane MCP tools backend."""
    raw_ep = (
        getattr(settings, "RUNNER_MCP_URL", "")
        or f"http://mcp:{getattr(settings, 'MCP_PORT', 8422)}/mcp"
    ).strip()
    return Backend(
        name="GitSeed Control Plane",
        type=BackendType.TOOLS,
        provider="gitseed-mcp",
        endpoint=raw_ep,
        config={"builtin": True, "auth_mode": "ephemeral_agent_token"},
        access_restricted=False,
        health=BackendHealth.HEALTHY,
        enabled=True,
    )


def _resolve_alembic_head_revisions() -> tuple[str, ...]:
    """Dynamically resolve the current Alembic head revision ID(s) from `migrations/`."""
    migrations_dir = Path(__file__).resolve().parent / "migrations"
    script_dir = ScriptDirectory(str(migrations_dir))
    try:
        head = script_dir.get_current_head()
        if head:
            return (head,)
    except Exception:
        pass
    return tuple(h for h in script_dir.get_heads() if h)


_BOOTSTRAP_ADVISORY_LOCK_ID = 748291045


def _build_alembic_config() -> Config:
    migrations_dir = Path(__file__).resolve().parent / "migrations"
    alembic_cfg = Config()
    alembic_cfg.set_main_option("script_location", str(migrations_dir))
    alembic_cfg.set_main_option("sqlalchemy.url", settings.DATABASE_URL_SYNC)
    return alembic_cfg


async def bootstrap_database() -> None:
    """Idempotently seed OrgSettings, policies, initial Admin, Docker compute, and Agents."""
    if settings.GITSEED_AUTO_MIGRATE:
        head_revisions = _resolve_alembic_head_revisions()
        needs_alembic_upgrade = False

        def _create_if_unmigrated(sync_conn: object, *, is_postgres: bool) -> None:
            nonlocal needs_alembic_upgrade
            if not inspect(sync_conn).has_table("alembic_version"):  # type: ignore[arg-type]
                SQLModel.metadata.create_all(sync_conn)  # type: ignore[arg-type]
                try:
                    with sync_conn.begin_nested():  # type: ignore[attr-defined]
                        sync_conn.execute(  # type: ignore[attr-defined]
                            text(
                                "CREATE TABLE IF NOT EXISTS alembic_version ("
                                "version_num VARCHAR(64) NOT NULL, "
                                "CONSTRAINT alembic_version_pkc PRIMARY KEY (version_num))"
                            )
                        )
                        for head_rev in head_revisions:
                            sync_conn.execute(  # type: ignore[attr-defined]
                                text(
                                    "INSERT INTO alembic_version (version_num) "
                                    "VALUES (:version_num)"
                                ).bindparams(version_num=head_rev)
                            )
                except Exception:
                    pass
            elif (
                is_postgres
                or getattr(getattr(sync_conn, "dialect", None), "name", None)
                == "postgresql"
            ):
                needs_alembic_upgrade = True

        async with AsyncExitStack() as lock_stack:
            lock_conn = None
            session_locked = False
            connect_fn = getattr(engine, "connect", None)
            if callable(connect_fn):
                lock_conn = await lock_stack.enter_async_context(connect_fn())
                if (
                    getattr(getattr(lock_conn, "dialect", None), "name", None)
                    == "postgresql"
                ):
                    await lock_conn.execute(
                        text("SELECT pg_advisory_lock(:lock_id)").bindparams(
                            lock_id=_BOOTSTRAP_ADVISORY_LOCK_ID
                        )
                    )
                    with suppress(Exception):
                        await lock_conn.commit()
                    session_locked = True

            try:
                async with engine.begin() as conn:
                    conn_is_pg = (
                        session_locked
                        or getattr(getattr(conn, "dialect", None), "name", None)
                        == "postgresql"
                    )
                    await conn.run_sync(
                        lambda sc: _create_if_unmigrated(sc, is_postgres=conn_is_pg)
                    )

                if needs_alembic_upgrade:
                    alembic_cfg = _build_alembic_config()
                    await asyncio.to_thread(command.upgrade, alembic_cfg, "head")
            finally:
                if session_locked and lock_conn is not None:
                    with suppress(Exception):
                        await lock_conn.execute(
                            text("SELECT pg_advisory_unlock(:lock_id)").bindparams(
                                lock_id=_BOOTSTRAP_ADVISORY_LOCK_ID
                            )
                        )
                        await lock_conn.commit()

    async with AsyncSessionLocal() as session:
        bind = getattr(session, "bind", None)
        dialect_name = getattr(getattr(bind, "dialect", None), "name", None)
        if dialect_name == "postgresql" or (
            dialect_name is None and engine.dialect.name == "postgresql"
        ):
            try:
                await session.execute(
                    text("SELECT pg_advisory_xact_lock(:lock_id)").bindparams(
                        lock_id=_BOOTSTRAP_ADVISORY_LOCK_ID
                    )
                )
            except Exception:
                pass
        # 1. Ensure singleton OrgSettings(id=1) exists
        org_settings = await session.get(OrgSettings, 1)
        if org_settings is None:
            session.add(OrgSettings(id=1))

        # 2. Ensure default named Policy and all 5 org-default stage policies exist
        await ensure_default_policy_definition(session)
        await ensure_org_policies(session)

        # 3. Ensure initial admin user exists if the user table is empty
        user_count = await session.scalar(select(func.count()).select_from(User))
        generated_password: str | None = None
        created_admin = False

        if not user_count:
            raw_password = settings.GITSEED_ADMIN_PASSWORD
            if not raw_password:
                raw_password = secrets.token_urlsafe(16)
                generated_password = raw_password

            admin = User(
                email=settings.GITSEED_ADMIN_EMAIL.strip().lower(),
                name=settings.GITSEED_ADMIN_NAME.strip(),
                org_role=OrgRole.ADMIN,
                status=UserStatus.ACTIVE,
                password_hash=hash_password(raw_password),
            )
            session.add(admin)
            created_admin = True
        else:
            admin_email = settings.GITSEED_ADMIN_EMAIL.strip().lower()
            bootstrap_admin = (
                await session.execute(
                    select(User).where(func.lower(User.email) == admin_email)
                )
            ).scalar_one_or_none()
            if bootstrap_admin is not None and bootstrap_admin.org_role != OrgRole.ADMIN:
                bootstrap_admin.org_role = OrgRole.ADMIN

        # 4. Ensure default compute backend exists if none is registered
        compute_count = await session.scalar(
            select(func.count())
            .select_from(Backend)
            .where(Backend.type == BackendType.COMPUTE)
        )
        if not compute_count:
            default_compute = _build_default_compute_backend()
            if default_compute is not None:
                session.add(default_compute)

        # 4b. Ensure built-in GitSeed Control Plane MCP tools backend exists
        existing_gitseed_mcp = (
            await session.execute(
                select(Backend)
                .where(
                    Backend.type == BackendType.TOOLS,
                    Backend.provider == "gitseed-mcp",
                )
                .limit(1)
            )
        ).scalar_one_or_none()
        default_mcp_backend = _build_default_gitseed_mcp_backend()
        if existing_gitseed_mcp is None:
            session.add(default_mcp_backend)
        elif (
            existing_gitseed_mcp.endpoint == "http://mcp:8422/mcp"
            and default_mcp_backend.endpoint != "http://mcp:8422/mcp"
        ):
            existing_gitseed_mcp.endpoint = default_mcp_backend.endpoint

        # 5. If an inference backend is registered on startup, ensure default SDLC agents exist.
        # On a fresh deployment with no inference backends, stage agents are seeded during
        # onboarding as soon as the user connects their first inference provider.
        agent_count = await session.scalar(select(func.count()).select_from(Agent))
        if not agent_count:
            first_inference = (
                await session.execute(
                    select(Backend)
                    .where(
                        Backend.type == BackendType.INFERENCE,
                        Backend.enabled.is_(True),  # type: ignore[union-attr]
                    )
                    .order_by(Backend.created_at.asc())  # type: ignore[arg-type]
                    .limit(1)
                )
            ).scalar_one_or_none()
            if first_inference is not None:
                await provision_sdlc_agents_for_backend(
                    session, first_inference, force_switch=False
                )

        # 6. Recover any interactive AgentSession rows stranded in `running_turn` across an API restart
        await session.execute(
            update(AgentSession)
            .where(col(AgentSession.status) == AgentSessionStatus.RUNNING_TURN)
            .values(status=AgentSessionStatus.IDLE)
        )

        await session.commit()

        if created_admin:
            if generated_password is not None:
                logger.warning(
                    "\n"
                    "======================================================================\n"
                    "  GitSeed Initial Admin Created\n"
                    f"  Email:    {settings.GITSEED_ADMIN_EMAIL}\n"
                    f"  Password: {generated_password}\n"
                    "  (Set GITSEED_ADMIN_PASSWORD in .env to specify initial password)\n"
                    "======================================================================"
                )
            else:
                logger.info(
                    "\n"
                    "======================================================================\n"
                    "  GitSeed Initial Admin Created\n"
                    f"  Email:    {settings.GITSEED_ADMIN_EMAIL}\n"
                    "  Password: (from GITSEED_ADMIN_PASSWORD in .env)\n"
                    "======================================================================"
                )
