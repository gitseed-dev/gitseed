"""Real PostgreSQL Integration Tests for Scheduler Concurrency & Locking (W5).

Verifies against a live PostgreSQL 16 instance (spawned as a throwaway Docker container
from `postgres:16-alpine` or via `TEST_DATABASE_URL`):
1. `SELECT ... FOR UPDATE SKIP LOCKED` concurrent run claiming (zero double-spawns).
2. `pg_try_advisory_xact_lock` transaction-level scheduler tick mutual exclusion and release on commit.
3. Commit-before-spawn visibility so an immediate runner `/api/v1/runner/context` request sees
   `RunStatus.STARTING` rather than stale `RunStatus.QUEUED`.
"""

from __future__ import annotations

import asyncio
import dataclasses
import json
import os
import subprocess
import time
from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock
from urllib.parse import urlsplit
from uuid import uuid4

import gitseed_core.models  # noqa: F401
import pytest
import pytest_asyncio
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from gitseed_common.enums import (
    AgentKind,
    AgentRuntime,
    ApprovalDecision,
    BackendHealth,
    BackendType,
    OrgRole,
    ProjectRole,
    ProjectRolePreset,
    ProjectVisibility,
    RoutineWorkspaceMode,
    RunStatus,
    SeedAutonomy,
    SeedStage,
    SeedStatus,
    UserStatus,
    WorkflowTrack,
)
from gitseed_common.schemas.policy import (
    PolicyDefinitionResponse,
    StagePolicyResponse,
)
from gitseed_common.schemas.routine import CreateRoutineRequest, RoutineResponse
from gitseed_core import bootstrap as bootstrap_module
from gitseed_core.api.v1 import projects as projects_api
from gitseed_core.api.v1 import seeds as seeds_api
from gitseed_core.config import settings as core_settings
from gitseed_core.models.agent import Agent
from gitseed_core.models.backend import Backend
from gitseed_core.models.policy import DEFAULT_POLICY_DEFINITION_ID
from gitseed_core.models.project import Project, ProjectRepository
from gitseed_core.models.run import Run
from gitseed_core.models.seed import Seed
from gitseed_core.models.user import User
from gitseed_core.security import create_run_token
from gitseed_core.services import backends as backends_service
from gitseed_core.services import git_merge, queries
from gitseed_core.services import policies as policies_service
from gitseed_core.services import projects as projects_service
from gitseed_core.services import receipts as receipts_service
from gitseed_core.services import routines as routines_service
from gitseed_core.services import runs as runs_service
from gitseed_core.services import scheduler as scheduler_service
from gitseed_core.services import seeds as seeds_service
from gitseed_core.services.errors import Conflict, Forbidden
from gitseed_core.services.runner_bridge import _authenticate_active_run
from gitseed_core.services.scheduler import _SCHEDULER_ADVISORY_LOCK_ID
from sqlalchemy import create_engine, text
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlmodel import SQLModel, select

from conftest import _make_policy, _make_user

pytestmark = pytest.mark.integration


def _start_ephemeral_postgres_container() -> tuple[str, str]:
    """Start a throwaway `postgres:16-alpine` container on an ephemeral localhost port.

    Returns `(container_id, async_database_url)`.
    """
    docker_reachable = False
    for cmd in (
        ["docker", "version", "--format", "{{.Server.Os}}"],
        ["docker", "info", "--format", "{{.OSType}}"],
    ):
        for _attempt in range(2):
            try:
                docker_info = subprocess.run(
                    cmd, capture_output=True, text=True, timeout=20, check=False
                )
            except FileNotFoundError:
                pytest.skip("Docker daemon is not reachable and TEST_DATABASE_URL is not set")
            except subprocess.TimeoutExpired:
                continue
            except OSError:
                pytest.skip("Docker daemon is not reachable and TEST_DATABASE_URL is not set")
            if docker_info.returncode == 0 and docker_info.stdout.strip():
                docker_reachable = True
                break
            break
        if docker_reachable:
            break
    if not docker_reachable:
        pytest.skip("Docker daemon is not reachable and TEST_DATABASE_URL is not set")

    try:
        img_check = subprocess.run(
            ["docker", "image", "inspect", "postgres:16-alpine"],
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
        )
    except (FileNotFoundError, subprocess.TimeoutExpired, OSError):
        pytest.skip("postgres:16-alpine image inspect timed out or Docker unavailable")
    if img_check.returncode != 0:
        pytest.skip("postgres:16-alpine image is not available locally")

    container_name = f"gitseed-test-pg-{uuid4().hex[:10]}"
    run_proc = subprocess.run(
        [
            "docker",
            "run",
            "-d",
            "--rm",
            "--name",
            container_name,
            "-e",
            "POSTGRES_USER=gitseed",
            "-e",
            "POSTGRES_PASSWORD=gitseed_test_pw",
            "-e",
            "POSTGRES_DB=gitseed_test",
            "-p",
            "127.0.0.1::5432",
            "postgres:16-alpine",
        ],
        capture_output=True,
        text=True,
        timeout=20,
        check=True,
    )
    container_id = run_proc.stdout.strip()

    try:
        port_proc = subprocess.run(
            ["docker", "port", container_id, "5432/tcp"],
            capture_output=True,
            text=True,
            timeout=10,
            check=True,
        )
        host_port = port_proc.stdout.strip().splitlines()[0].rsplit(":", 1)[-1]
        db_url = f"postgresql+psycopg://gitseed:gitseed_test_pw@127.0.0.1:{host_port}/gitseed_test"

        # Wait for postgres inside the container to accept connections
        deadline = time.monotonic() + 25.0
        while time.monotonic() < deadline:
            ready = subprocess.run(
                [
                    "docker",
                    "exec",
                    container_id,
                    "pg_isready",
                    "-U",
                    "gitseed",
                    "-d",
                    "gitseed_test",
                ],
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
            )
            if ready.returncode == 0:
                break
            time.sleep(0.25)
        else:
            raise RuntimeError("Timed out waiting for throwaway PostgreSQL container")

        return container_id, db_url
    except Exception:
        subprocess.run(
            ["docker", "rm", "-f", container_id],
            capture_output=True,
            timeout=10,
            check=False,
        )
        raise


@pytest.fixture(scope="module")
def pg_database_url() -> Iterator[str]:
    """Start a throwaway `postgres:16-alpine` container for the module and tear it down on exit."""
    external_url = os.environ.get("TEST_DATABASE_URL", "").strip()
    if external_url:
        yield external_url
        return

    container_id, db_url = _start_ephemeral_postgres_container()
    try:
        yield db_url
    finally:
        subprocess.run(
            ["docker", "rm", "-f", container_id],
            capture_output=True,
            timeout=15,
            check=False,
        )


@pytest_asyncio.fixture
async def pg_session_factory(
    pg_database_url: str,
) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    """Yield an async_sessionmaker connected to a real PostgreSQL 16 database with all SQLModel tables."""
    engine = create_async_engine(
        pg_database_url, pool_pre_ping=True, pool_size=5, max_overflow=5
    )
    try:
        # Retry initial connection briefly while PostgreSQL finishes initdb startup
        for attempt in range(25):
            try:
                async with engine.begin() as conn:
                    await conn.run_sync(SQLModel.metadata.create_all)
                break
            except Exception:
                if attempt == 24:
                    raise
                await asyncio.sleep(0.3)

        factory = async_sessionmaker(
            engine,
            class_=AsyncSession,
            expire_on_commit=False,
        )
        yield factory
    finally:
        await engine.dispose()


async def _seed_prerequisite_rows(
    session: AsyncSession,
    *,
    suffix: str,
    run_status: RunStatus = RunStatus.QUEUED,
) -> tuple[Project, Seed, Agent, Run]:
    """Insert valid User, Project, Agent, Seed, and Run rows into PostgreSQL."""
    now = datetime.now(UTC)
    user = User(
        id=f"usr_{suffix}",
        email=f"admin-{suffix}@gitseed.local",
        name="Test Admin",
        org_role=OrgRole.ADMIN,
        status=UserStatus.ACTIVE,
        password_hash="argon2id$test",
        preferences={},
        created_at=now,
        updated_at=now,
    )
    project = Project(
        id=f"prj_{suffix}",
        name=f"Project {suffix}",
        slug=f"proj-{suffix}",
        description="Integration test project",
        tags=[],
        visibility=ProjectVisibility.PRIVATE,
        seed_counter=1,
        backends_restricted=False,
        sandbox_config={},
        created_by=user.id,
        created_at=now,
        updated_at=now,
    )
    agent = Agent(
        id=f"agt_{suffix}",
        handle=f"coder-{suffix}",
        name="Coder Agent",
        kind=AgentKind.STAGE,
        instructions="Write clean code",
        runtime=AgentRuntime.OPENCODE,
        model="default",
        skills=[],
        tools=[],
        enabled=True,
        created_by=user.id,
        created_at=now,
        updated_at=now,
    )
    seed = Seed(
        id=f"sed_{suffix}",
        project_id=project.id,
        number=1,
        title="Test concurrent claiming",
        description="Verify Postgres locking",
        specification="Spec",
        acceptance_criteria=["No double spawn"],
        tags=[],
        stage=SeedStage.EXECUTE,
        status=SeedStatus.QUEUED,
        autonomy=SeedAutonomy.SUPERVISED,
        stage_entered_at=now,
        spent=Decimal("0"),
        checkpoint_approved_through=Decimal("0"),
        created_by=user.id,
        created_at=now,
        updated_at=now,
    )
    run = Run(
        id=f"run_{suffix}",
        seed_id=seed.id,
        stage=SeedStage.EXECUTE,
        attempt=1,
        agent_id=agent.id,
        runtime=AgentRuntime.OPENCODE,
        model="default",
        status=run_status,
        input_tokens=0,
        output_tokens=0,
        cost=Decimal("0"),
        output={},
        created_at=now,
        updated_at=now,
    )
    session.add(user)
    await session.flush()
    session.add_all([project, agent])
    await session.flush()
    session.add(seed)
    await session.flush()
    session.add(run)
    await session.commit()
    return project, seed, agent, run


# ==============================================================================
# Test 1: FOR UPDATE SKIP LOCKED concurrent run claiming
# ==============================================================================
@pytest.mark.asyncio
async def test_postgres_for_update_skip_locked_concurrent_run_claiming(
    pg_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """Two concurrent scheduler coroutines attempting to claim the same QUEUED Run result in exactly one claim."""
    async with pg_session_factory() as setup_session:
        _, _, _, run = await _seed_prerequisite_rows(setup_session, suffix="skiplock01")
        target_run_id = run.id

    first_locked_event = asyncio.Event()
    second_checked_event = asyncio.Event()

    async def _worker_1() -> str | None:
        async with pg_session_factory() as s1:
            claimed = (
                await s1.execute(
                    select(Run)
                    .where(Run.id == target_run_id, Run.status == RunStatus.QUEUED)
                    .with_for_update(skip_locked=True)
                )
            ).scalar_one_or_none()
            first_locked_event.set()
            # Hold the row lock until worker 2 has executed its SKIP LOCKED query
            await asyncio.wait_for(second_checked_event.wait(), timeout=10.0)
            if claimed is not None:
                claimed.status = RunStatus.STARTING
                await s1.commit()
                return claimed.id
            return None

    async def _worker_2() -> str | None:
        await asyncio.wait_for(first_locked_event.wait(), timeout=10.0)
        try:
            async with pg_session_factory() as s2:
                claimed = (
                    await s2.execute(
                        select(Run)
                        .where(Run.id == target_run_id, Run.status == RunStatus.QUEUED)
                        .with_for_update(skip_locked=True)
                    )
                ).scalar_one_or_none()
                if claimed is not None:
                    claimed.status = RunStatus.STARTING
                    await s2.commit()
                    return claimed.id
                return None
        finally:
            second_checked_event.set()

    res1, res2 = await asyncio.gather(_worker_1(), _worker_2())
    claimed_ids = [r for r in (res1, res2) if r is not None]
    assert claimed_ids == [target_run_id], (
        f"Expected exactly one worker to claim {target_run_id}, got res1={res1}, res2={res2}"
    )
    assert (res1 is None) ^ (res2 is None)

    async with pg_session_factory() as verify_session:
        db_run = await verify_session.get(Run, target_run_id)
        assert db_run is not None
        assert db_run.status == RunStatus.STARTING


# ==============================================================================
# Test 2: PostgreSQL transaction-level advisory lock (pg_try_advisory_xact_lock)
# ==============================================================================
@pytest.mark.asyncio
async def test_postgres_advisory_xact_lock_mutual_exclusion(
    pg_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """Two concurrent sessions contend on pg_try_advisory_xact_lock; second succeeds only after first commits."""
    lock_stmt = text("SELECT pg_try_advisory_xact_lock(:lock_id)").bindparams(
        lock_id=_SCHEDULER_ADVISORY_LOCK_ID
    )

    async with pg_session_factory() as session_a, pg_session_factory() as session_b:
        # Session A acquires the transaction-level advisory lock
        locked_a = await session_a.scalar(lock_stmt)
        assert locked_a is True

        # While Session A's transaction is open, Session B cannot acquire the same advisory lock
        locked_b_while_a_open = await session_b.scalar(lock_stmt)
        assert locked_b_while_a_open is False

        # Once Session A commits its transaction, the xact lock is automatically released
        await session_a.commit()

        # Now Session B can acquire the advisory lock
        locked_b_after_a_commit = await session_b.scalar(lock_stmt)
        assert locked_b_after_a_commit is True
        await session_b.commit()


# ==============================================================================
# Test 3: Commit-before-spawn visibility for immediate runner /context requests
# ==============================================================================
@pytest.mark.asyncio
async def test_postgres_commit_before_spawn_visibility(
    pg_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """Committing RunStatus.STARTING before container spawn makes the run immediately visible to /runner/context."""
    async with pg_session_factory() as scheduler_session:
        _, _, _, run = await _seed_prerequisite_rows(
            scheduler_session, suffix="vis03", run_status=RunStatus.QUEUED
        )
        run_id = run.id
        prepare_token = create_run_token(run_id, scope="prepare")

        # Before scheduler marks STARTING and commits, runner authentication rejects QUEUED run
        async with pg_session_factory() as early_runner_session:
            with pytest.raises(Exception, match="is not active"):
                await _authenticate_active_run(early_runner_session, prepare_token)

        # Scheduler claims the run, transitions to STARTING, and commits BEFORE spawning the container
        locked_run = (
            await scheduler_session.execute(
                select(Run)
                .where(Run.id == run_id, Run.status == RunStatus.QUEUED)
                .with_for_update(skip_locked=True)
            )
        ).scalar_one()
        locked_run.status = RunStatus.STARTING
        locked_run.updated_at = datetime.now(UTC)
        await scheduler_session.commit()

        # Concurrent session (simulating runner container calling GET /api/v1/runner/context immediately on startup)
        # immediately observes RunStatus.STARTING
        async with pg_session_factory() as runner_session:
            authed_run, authed_seed, authed_project, authed_agent = (
                await _authenticate_active_run(runner_session, prepare_token)
            )
            assert authed_run.id == run_id
            assert authed_run.status == RunStatus.STARTING
            assert authed_seed.id == run.seed_id
            assert authed_project.slug == "proj-vis03"
            assert authed_agent.handle == "coder-vis03"


# ==============================================================================
# Test 4: Real PostgreSQL 0.1.2 -> 0.1.3 Alembic Upgrade, Downgrade & Live Services
# ==============================================================================
@pytest.mark.asyncio
async def test_postgres_alembic_012_to_013_upgrade_downgrade_and_live_services(
    pg_database_url: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify full Alembic upgrade from 0.1.2 (`d4e8f9a10b23`) to 0.1.3 (`head`), downgrade, re-upgrade, and live async 0.1.3 service queries on PostgreSQL 16."""
    mig_db_name = f"gitseed_mig_{uuid4().hex[:8]}"
    base_admin_url = pg_database_url.rsplit("/", 1)[0] + "/postgres"
    mig_url = pg_database_url.rsplit("/", 1)[0] + f"/{mig_db_name}"
    parsed_mig = urlsplit(mig_url)
    monkeypatch.setattr(core_settings, "POSTGRES_HOST", parsed_mig.hostname or "127.0.0.1")
    monkeypatch.setattr(core_settings, "POSTGRES_PORT", int(parsed_mig.port or 5432))
    monkeypatch.setattr(core_settings, "POSTGRES_USER", parsed_mig.username or "gitseed")
    monkeypatch.setattr(
        core_settings, "POSTGRES_PASSWORD", parsed_mig.password or "gitseed_test_pw"
    )
    monkeypatch.setattr(core_settings, "POSTGRES_DB", mig_db_name)

    admin_sync_engine = create_engine(base_admin_url, isolation_level="AUTOCOMMIT")
    try:
        with admin_sync_engine.connect() as conn:
            conn.execute(text(f'CREATE DATABASE "{mig_db_name}"'))
    finally:
        admin_sync_engine.dispose()

    migrations_dir = (
        Path(gitseed_core.models.__file__).resolve().parent.parent / "migrations"
    )
    alembic_cfg = Config()
    alembic_cfg.set_main_option("script_location", str(migrations_dir))
    alembic_cfg.set_main_option("sqlalchemy.url", mig_url)

    try:
        # 1. Migrate clean PostgreSQL 16 DB to 0.1.2 (`d4e8f9a10b23`) and seed realistic 0.1.2 state
        await asyncio.to_thread(command.upgrade, alembic_cfg, "d4e8f9a10b23")

        sync_eng = create_engine(mig_url)
        try:
            with sync_eng.begin() as conn:
                conn.execute(
                    text(
                        "INSERT INTO org_settings (id, default_autonomy) VALUES (1, 'supervised')"
                    )
                )
                conn.execute(
                    text(
                        "INSERT INTO \"user\" (id, email, name, org_role, status, password_hash) "
                        "VALUES ('usr_pg_admin', 'admin@pg.test', 'PG Admin', 'admin', 'active', 'hash'), "
                        "('usr_pg_arch', 'arch@pg.test', 'PG Architect', 'member', 'active', 'hash'), "
                        "('usr_pg_eng', 'eng@pg.test', 'PG Engineer', 'member', 'active', 'hash')"
                    )
                )
                conn.execute(
                    text(
                        "INSERT INTO project (id, name, slug, visibility, seed_counter, created_by) "
                        "VALUES ('prj_pg_012', 'Legacy 012 Project', 'legacy-012', 'private', 2, 'usr_pg_admin')"
                    )
                )
                conn.execute(
                    text(
                        "INSERT INTO project_member (project_id, user_id, role, created_by) "
                        "VALUES ('prj_pg_012', 'usr_pg_admin', 'maintainer', 'usr_pg_admin')"
                    )
                )
                conn.execute(
                    text(
                        "INSERT INTO agent (id, handle, name, kind, runtime, model, enabled) "
                        "VALUES ('agt_pg_stage', 'coder-pg', 'Coder PG', 'stage', 'opencode', 'claude-sonnet-4-5', TRUE)"
                    )
                )
                conn.execute(
                    text(
                        "INSERT INTO policy (id, project_id, stage, enabled, agent_id, requires_approval, "
                        "min_approvers, min_approver_role, allow_auto_approve, allow_self_approval, "
                        "max_attempts, timeout_minutes) "
                        "VALUES ('pol_012_plan', NULL, 'plan', TRUE, 'agt_pg_stage', TRUE, 1, 'developer', TRUE, TRUE, 3, 30)"
                    )
                )
                retired_cfg = json.dumps(
                    {
                        "default_model": "claude-sonnet-4-5-20250929",
                        "models": [
                            {
                                "id": "claude-sonnet-4-5-20250929",
                                "enabled": True,
                                "is_default": True,
                            },
                            {"id": "gpt-5", "enabled": True},
                        ],
                    }
                )
                conn.execute(
                    text(
                        "INSERT INTO backend (id, name, type, provider, config, health, enabled) "
                        "VALUES ('bnd_pg_012', 'Anthropic 012', 'inference', 'anthropic', CAST(:cfg AS jsonb), 'healthy', TRUE)"
                    ),
                    {"cfg": retired_cfg},
                )
                conn.execute(
                    text(
                        "INSERT INTO seed (id, project_id, number, title, description, specification, stage, status, autonomy, blocked_reason, created_by) "
                        "VALUES "
                        "('sed_pg_012', 'prj_pg_012', 1, 'Legacy Seed', 'Desc', 'Spec', 'plan', 'awaiting_approval', 'supervised', NULL, 'usr_pg_admin'), "
                        "('sed_pg_012_blocked', 'prj_pg_012', 2, 'Legacy Blocked Seed', 'Desc', 'Spec', 'execute', 'blocked', 'supervised', 'Waiting on spend checkpoint', 'usr_pg_admin')"
                    )
                )
        finally:
            sync_eng.dispose()

        # 2. Upgrade 0.1.2 -> 0.1.3 (`head`)
        await asyncio.to_thread(command.upgrade, alembic_cfg, "head")

        # 3. Verify 0.1.2 backwards-compatibility invariants & model retirement remapping on real PostgreSQL
        mig_async_engine = create_async_engine(mig_url, pool_pre_ping=True)
        mig_factory = async_sessionmaker(
            mig_async_engine, class_=AsyncSession, expire_on_commit=False
        )
        try:
            async with mig_factory() as session:
                track_val = await session.scalar(
                    text("SELECT default_workflow_track FROM org_settings WHERE id = 1")
                )
                assert track_val == "full"

                agent_model = await session.scalar(
                    text("SELECT model FROM agent WHERE id = 'agt_pg_stage'")
                )
                assert agent_model == "claude-sonnet-5-5"

                bnd_cfg = await session.scalar(
                    text("SELECT config FROM backend WHERE id = 'bnd_pg_012'")
                )
                assert bnd_cfg["default_model"] == "claude-sonnet-5-5"
                assert [m["id"] for m in bnd_cfg["models"]] == [
                    "claude-sonnet-5-5",
                    "gpt-6.2-sol",
                ]

                # Exercise live 0.1.3 Named Policies, Project Policies, Presets, and Approvals
                admin_user = await session.get(User, "usr_pg_admin")
                arch_user = await session.get(User, "usr_pg_arch")
                eng_user = await session.get(User, "usr_pg_eng")
                assert admin_user and arch_user and eng_user

                defs = await policies_service.list_policy_definitions(session)
                assert len(defs) == 1
                assert defs[0]["id"] == DEFAULT_POLICY_DEFINITION_ID
                assert defs[0]["is_org_default"] is True

                frontier = await policies_service.create_policy_definition(
                    session,
                    admin_user,
                    name="Frontier",
                    description="Frontier models policy",
                    stage_agents={SeedStage.PLAN: "agt_pg_stage"},
                )
                assert frontier["slug"] == "frontier"

                attached = await policies_service.update_project_attached_policies(
                    session,
                    admin_user,
                    "prj_pg_012",
                    policy_ids=[DEFAULT_POLICY_DEFINITION_ID, frontier["id"]],
                    default_policy_id=DEFAULT_POLICY_DEFINITION_ID,
                )
                assert len(attached) == 2

                # Create a new project on live AsyncSession -> auto-attaches Org Default Policy
                new_proj = await projects_service.create_project(
                    session, admin_user, name="Fresh 013 Project"
                )
                new_proj_policies = await policies_service.list_project_attached_policies(
                    session, admin_user, new_proj.id
                )
                assert len(new_proj_policies) == 1
                assert new_proj_policies[0]["policy_id"] == DEFAULT_POLICY_DEFINITION_ID

                # Add Product Architect & Product Engineer members and verify per-gate enforcement
                pm_arch, _ = await projects_service.add_member(
                    session,
                    admin_user,
                    "prj_pg_012",
                    user_id=arch_user.id,
                    role=ProjectRole.DEVELOPER,
                    role_preset=ProjectRolePreset.PRODUCT_ARCHITECT.value,
                )
                assert pm_arch.role_preset == "product_architect"
                assert pm_arch.allowed_stages == ["ideate", "plan"]

                pm_eng, _ = await projects_service.add_member(
                    session,
                    admin_user,
                    "prj_pg_012",
                    user_id=eng_user.id,
                    role=ProjectRole.DEVELOPER,
                    role_preset=ProjectRolePreset.PRODUCT_ENGINEER.value,
                )
                assert pm_eng.role_preset == "product_engineer"
                assert pm_eng.allowed_stages == ["execute", "review", "merge"]

                # Create a Streamlined seed attached to the Frontier policy
                streamlined_seed = await seeds_service.create_seed(
                    session,
                    arch_user,
                    project_id="prj_pg_012",
                    title="Streamlined Frontier Seed",
                    description="End-to-end PG check",
                    workflow_track=WorkflowTrack.STREAMLINED,
                    policy_id="frontier",
                )
                assert streamlined_seed.workflow_track == WorkflowTrack.STREAMLINED
                assert streamlined_seed.policy_id == frontier["id"]

                # Product Engineer cannot refine or approve Plan gate; Product Architect CAN refine and approve Plan gate
                with pytest.raises(Forbidden):
                    await seeds_service.update_seed(
                        session,
                        eng_user,
                        "sed_pg_012",
                        plan="Unauthorized plan edit",
                        fields_set={"plan"},
                    )

                refined_seed = await seeds_service.update_seed(
                    session,
                    arch_user,
                    "sed_pg_012",
                    plan="1. Architect-approved plan",
                    fields_set={"plan"},
                )
                assert refined_seed.plan == "1. Architect-approved plan"

                with pytest.raises(Forbidden):
                    await seeds_service.create_approval(
                        session,
                        eng_user,
                        "sed_pg_012",
                        decision=ApprovalDecision.APPROVED,
                    )

                plan_approval = await seeds_service.create_approval(
                    session,
                    arch_user,
                    "sed_pg_012",
                    decision=ApprovalDecision.APPROVED,
                )
                assert plan_approval.decision == ApprovalDecision.APPROVED
                assert plan_approval.snapshot.get("approver_role_preset") == "product_architect"

                # Verify API DTO serialization against real PostgreSQL ORM rows
                legacy_proj = await session.get(Project, "prj_pg_012")
                assert legacy_proj is not None
                proj_resp_arch = await projects_api._to_project_response(
                    session, legacy_proj, arch_user
                )
                assert proj_resp_arch.my_role_preset == "product_architect"
                assert [str(s) for s in (proj_resp_arch.my_approvable_stages or [])] == [
                    "ideate",
                    "plan",
                ]
                mem_resp_eng = projects_api._to_member_response(pm_eng, eng_user)
                assert [str(s) for s in mem_resp_eng.approvable_stages] == [
                    "execute",
                    "review",
                    "merge",
                ]
                serialized_seeds = await seeds_api._serialize_seeds(
                    session, [streamlined_seed]
                )
                assert serialized_seeds[0].policy_slug == "frontier"
                assert serialized_seeds[0].workflow_track == WorkflowTrack.STREAMLINED

                # Verify Amazon Bedrock backend auto-provisions 5 stage agents + named Bedrock Policy on live PostgreSQL
                bedrock_bnd = Backend(
                    id="bnd_pg_bedrock",
                    name="Amazon Bedrock Prod",
                    type=BackendType.INFERENCE,
                    provider="bedrock",
                    config={
                        "aws_region": "us-east-1",
                        "bedrock_auth_mode": "iam_ambient",
                    },
                    health=BackendHealth.HEALTHY,
                    enabled=True,
                )
                session.add(bedrock_bnd)
                await session.commit()
                await session.refresh(bedrock_bnd)

                provisioned = await backends_service.provision_sdlc_agents_for_backend(
                    session, bedrock_bnd, assign_policies=False
                )
                assert any(a.handle == "bedrock-coder" for a in provisioned)

                all_defs = [
                    PolicyDefinitionResponse.model_validate(d)
                    for d in await policies_service.list_policy_definitions(session)
                ]
                assert any(d.source_backend_id == "bnd_pg_bedrock" for d in all_defs)

                # Verify project-level stage policy override & reset + policy deletion reassignment
                overridden_stage = StagePolicyResponse.model_validate(
                    await policies_service.update_project_policy(
                        session,
                        admin_user,
                        "prj_pg_012",
                        SeedStage.REVIEW,
                        policy_id=frontier["id"],
                        timeout_minutes=45,
                        fields_set={"timeout_minutes"},
                    )
                )
                assert "timeout_minutes" in overridden_stage.overridden_fields

                reset_stage = StagePolicyResponse.model_validate(
                    await policies_service.reset_project_policy(
                        session,
                        admin_user,
                        "prj_pg_012",
                        SeedStage.REVIEW,
                        policy_id=frontier["id"],
                    )
                )
                assert reset_stage.overridden_fields == []

                # Deleting an in-use Named Policy is blocked while attached to prj_pg_012 / active seed
                with pytest.raises(Conflict):
                    await policies_service.delete_policy_definition(
                        session, admin_user, frontier["id"]
                    )

                await policies_service.update_project_attached_policies(
                    session,
                    admin_user,
                    "prj_pg_012",
                    policy_ids=[DEFAULT_POLICY_DEFINITION_ID],
                    default_policy_id=DEFAULT_POLICY_DEFINITION_ID,
                )
                streamlined_seed.policy_id = DEFAULT_POLICY_DEFINITION_ID
                await session.commit()

                await policies_service.delete_policy_definition(
                    session, admin_user, frontier["id"]
                )

                # Verify Routine `include_previous_artifacts` persistence & DTO validation on live PostgreSQL
                created_routine = await routines_service.create_routine(
                    session,
                    admin_user,
                    CreateRoutineRequest(
                        name="Nightly Drift Audit",
                        project_id="prj_pg_012",
                        agent_id="agt_pg_stage",
                        workspace_mode=RoutineWorkspaceMode.NO_REPO,
                        include_previous_artifacts=False,
                        prompt="Compare metrics against previous run.",
                    ),
                )
                routine_resp = RoutineResponse.model_validate(created_routine)
                assert routine_resp.include_previous_artifacts is False
        finally:
            await mig_async_engine.dispose()

        # 4. Verify downgrade back to 0.1.2 and clean re-upgrade to 0.1.3 head, with reasons
        # the old schema can't hold
        reason_engine = create_engine(mig_url)
        try:
            with reason_engine.begin() as conn:
                updated = conn.execute(
                    text(
                        "UPDATE seed SET status = 'awaiting_approval', merged_at = NULL, "
                        "closed_at = NULL, closed_by = NULL, blocked_reason = repeat('x', 300) "
                        "WHERE id <> 'sed_pg_012_blocked'"
                    )
                )
                assert updated.rowcount > 0
        finally:
            reason_engine.dispose()
        await asyncio.to_thread(command.downgrade, alembic_cfg, "d4e8f9a10b23")
        await asyncio.to_thread(command.upgrade, alembic_cfg, "head")

        verify_engine = create_engine(mig_url)
        try:
            with verify_engine.connect() as conn:
                row = conn.execute(
                    text("SELECT status, blocked_reason FROM seed WHERE id = 'sed_pg_012_blocked'")
                ).one()
                assert row == ("blocked", "Waiting on spend checkpoint")
        finally:
            verify_engine.dispose()
    finally:
        cleanup_engine = create_engine(base_admin_url, isolation_level="AUTOCOMMIT")
        try:
            with cleanup_engine.connect() as conn:
                conn.execute(
                    text(
                        "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                        "WHERE datname = :db AND pid <> pg_backend_pid()"
                    ),
                    {"db": mig_db_name},
                )
                conn.execute(text(f'DROP DATABASE IF EXISTS "{mig_db_name}"'))
        finally:
            cleanup_engine.dispose()


@pytest.mark.asyncio
async def test_postgres_bootstrap_creates_and_stamps_a_fresh_database(
    pg_database_url: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Bootstrapping an empty database stamps the Alembic head, and a second start is a no-op."""
    base_url = pg_database_url.rsplit("/", 1)[0]
    db_name = f"gitseed_boot_{uuid4().hex[:8]}"
    parsed = urlsplit(pg_database_url)
    monkeypatch.setattr(core_settings, "POSTGRES_HOST", parsed.hostname or "127.0.0.1")
    monkeypatch.setattr(core_settings, "POSTGRES_PORT", int(parsed.port or 5432))
    monkeypatch.setattr(core_settings, "POSTGRES_USER", parsed.username or "gitseed")
    monkeypatch.setattr(core_settings, "POSTGRES_PASSWORD", parsed.password or "gitseed_test_pw")
    monkeypatch.setattr(core_settings, "POSTGRES_DB", db_name)
    monkeypatch.setattr(core_settings, "GITSEED_AUTO_MIGRATE", True)

    admin_engine = create_engine(f"{base_url}/postgres", isolation_level="AUTOCOMMIT")
    engine = create_async_engine(f"{base_url}/{db_name}")
    monkeypatch.setattr(bootstrap_module, "engine", engine)
    monkeypatch.setattr(
        bootstrap_module,
        "AsyncSessionLocal",
        async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False),
    )
    try:
        with admin_engine.connect() as conn:
            conn.execute(text(f'CREATE DATABASE "{db_name}"'))
        for _ in range(2):
            await bootstrap_module.bootstrap_database()
            async with engine.connect() as conn:
                stamped = (
                    await conn.execute(text("SELECT version_num FROM alembic_version"))
                ).scalars().all()
                org_rows = await conn.scalar(text("SELECT count(*) FROM org_settings"))
            assert tuple(stamped) == bootstrap_module._resolve_alembic_head_revisions()
            assert org_rows == 1
    finally:
        await engine.dispose()
        with admin_engine.connect() as conn:
            conn.execute(text(f'DROP DATABASE IF EXISTS "{db_name}" WITH (FORCE)'))
        admin_engine.dispose()


@pytest.mark.asyncio
async def test_postgres_models_and_migrations_match(
    pg_database_url: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A clean `alembic upgrade head` database matches SQLModel.metadata with no schema drift."""
    base_url = pg_database_url.rsplit("/", 1)[0]
    db_name = f"gitseed_parity_{uuid4().hex[:8]}"
    parity_url = f"{base_url}/{db_name}"
    parsed = urlsplit(parity_url)
    monkeypatch.setattr(core_settings, "POSTGRES_HOST", parsed.hostname or "127.0.0.1")
    monkeypatch.setattr(core_settings, "POSTGRES_PORT", int(parsed.port or 5432))
    monkeypatch.setattr(core_settings, "POSTGRES_USER", parsed.username or "gitseed")
    monkeypatch.setattr(
        core_settings, "POSTGRES_PASSWORD", parsed.password or "gitseed_test_pw"
    )
    monkeypatch.setattr(core_settings, "POSTGRES_DB", db_name)

    migrations_dir = (
        Path(gitseed_core.models.__file__).resolve().parent.parent / "migrations"
    )
    alembic_cfg = Config()
    alembic_cfg.set_main_option("script_location", str(migrations_dir))
    alembic_cfg.set_main_option("sqlalchemy.url", parity_url)

    admin_engine = create_engine(f"{base_url}/postgres", isolation_level="AUTOCOMMIT")
    try:
        with admin_engine.connect() as conn:
            conn.execute(text(f'CREATE DATABASE "{db_name}"'))

        await asyncio.to_thread(command.upgrade, alembic_cfg, "head")

        check_engine = create_engine(parity_url)
        try:
            with check_engine.connect() as conn:
                mc = MigrationContext.configure(
                    conn,
                    opts={"compare_type": True},
                )
                diffs = compare_metadata(mc, SQLModel.metadata)
        finally:
            check_engine.dispose()
        assert diffs == [], f"SQLModel metadata differs from Alembic head: {diffs}"
    finally:
        with admin_engine.connect() as conn:
            conn.execute(text(f'DROP DATABASE IF EXISTS "{db_name}" WITH (FORCE)'))
        admin_engine.dispose()


@pytest.mark.asyncio
async def test_approvals_and_receipt_cover_exact_commits_postgres(
    pg_session_factory: async_sessionmaker[AsyncSession],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Two approvals are needed for the same commit, and the receipt names what was merged."""
    from test_approval_integrity import BRANCH, REPO, Remote

    remote = Remote(tmp_path / "git")
    monkeypatch.setattr(git_merge, "_build_authenticated_git_url", lambda *_: str(remote.bare))
    ready = AsyncMock(return_value={"state": "open", "ready_to_merge": True, "merged": False})
    monkeypatch.setattr(seeds_service, "check_seed_pull_request_status", ready)
    policy = dataclasses.replace(
        _make_policy(SeedStage.MERGE), min_approvers=2, allow_self_approval=True
    )
    for module in (seeds_service, git_merge, receipts_service):
        monkeypatch.setattr(module, "get_effective_stage_policy", AsyncMock(return_value=policy))

    suffix = uuid4().hex[:8]
    async with pg_session_factory() as session:
        project, seed, _, run = await _seed_prerequisite_rows(
            session, suffix=suffix
        )
        first = await session.get(User, f"usr_{suffix}")
        assert first is not None
        second = _make_user(f"usr_b{suffix}")
        backend = Backend(
            id=f"bnd_{suffix}",
            name=f"Local {suffix}",
            type=BackendType.GIT,
            provider="local",
            enabled=True,
        )
        session.add_all([second, backend])
        await session.flush()
        session.add(
            ProjectRepository(
                project_id=project.id,
                backend_id=backend.id,
                full_name=REPO,
                default_branch="main",
                is_primary=True,
            )
        )
        run.output = {"branch_name": BRANCH}
        run.status = RunStatus.SUCCEEDED
        run.started_at = run.finished_at = datetime.now(UTC)
        seed.stage = SeedStage.MERGE
        seed.status = SeedStatus.AWAITING_APPROVAL
        await session.commit()

        async def _approve(user: User) -> str:
            await seeds_service.create_approval(
                session, user, seed.id, decision=ApprovalDecision.APPROVED
            )
            await session.refresh(seed)
            return str(seed.status)

        assert await _approve(first) == "awaiting_approval"
        head = remote.push(BRANCH, "late.py")
        assert await _approve(second) == "awaiting_approval"
        assert not await git_merge.maybe_auto_merge_ready_pr(
            session, seed, project, pr_info=ready.return_value
        )
        assert await _approve(first) == "merged"

        envelope = await receipts_service.build_seed_governance_receipt(session, seed.id)
        merge = envelope["receipt"]["merge"]
        assert merge["commit_heads"] == {REPO: head}
        assert merge["merge_commit_sha"] == remote.head("main")
        assert [a["commit_heads"][REPO] == head for a in envelope["receipt"]["approvals"]] == [
            False,
            True,
            True,
        ]


@pytest.mark.asyncio
@pytest.mark.parametrize("case", ["not_ready", "refused_after_run", "refused_on_schedule"])
async def test_seed_waiting_to_merge_keeps_the_reason_postgres(
    pg_session_factory: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
    case: str,
) -> None:
    """Why an automatic merge is waiting is saved while the seed awaits approval."""
    # Longer than 200 characters, like a receipt check's reason
    reason = "GitHub PR #42 cannot be merged yet: " + "branch is out of date. " * 10
    pr_info = {"state": "open", "ready_to_merge": case != "not_ready", "block_reason": reason}
    policy = dataclasses.replace(_make_policy(SeedStage.MERGE), requires_approval=False)
    monkeypatch.setattr(
        runs_service, "check_seed_pull_request_status", AsyncMock(return_value=pr_info)
    )
    monkeypatch.setattr(
        git_merge, "get_effective_stage_policy", AsyncMock(return_value=policy)
    )
    for module in (runs_service, git_merge):
        monkeypatch.setattr(
            module, "merge_seed_branch_into_default", AsyncMock(side_effect=Conflict(reason))
        )

    async with pg_session_factory() as session:
        project, seed, _, run = await _seed_prerequisite_rows(session, suffix=uuid4().hex[:8])
        run.stage = seed.stage = SeedStage.MERGE
        run.status = RunStatus.SUCCEEDED
        run.started_at = run.finished_at = datetime.now(UTC)
        seed.autonomy = SeedAutonomy.AUTONOMOUS
        if case == "refused_on_schedule":
            seed.status = SeedStatus.AWAITING_APPROVAL
            await session.commit()
            assert not await git_merge.maybe_auto_merge_ready_pr(
                session, seed, project, pr_info=pr_info
            )
        else:
            await runs_service.advance_seed_after_succeeded_run(session, seed, run, policy)
            await session.commit()

        await session.refresh(seed)
        await session.refresh(run)
        assert run.status == RunStatus.SUCCEEDED
        assert seed.status == SeedStatus.AWAITING_APPROVAL
        assert seed.blocked_reason == reason


@pytest.mark.asyncio
async def test_reviewed_commit_heads_postgres(
    pg_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """The latest Review counts only if it came after the latest Execute run."""
    suffix = uuid4().hex[:8]
    async with pg_session_factory() as session:
        _, seed, agent, execute = await _seed_prerequisite_rows(
            session, suffix=suffix
        )
        start = datetime.now(UTC)
        execute.stage = SeedStage.EXECUTE
        execute.created_at = start
        execute.status = RunStatus.SUCCEEDED
        execute.started_at = execute.finished_at = start

        async def _add(
            stage: SeedStage,
            minutes: int,
            head: str,
            *,
            approved: bool | None = None,
        ) -> None:
            output: dict[str, Any] = {"_broker": {"remote_seed_heads": {"acme/alpha": head}}}
            if stage == SeedStage.REVIEW and approved is not None:
                output["approved"] = approved
            session.add(
                Run(
                    id=f"run_{stage.value}{minutes}{suffix}",
                    seed_id=seed.id,
                    stage=stage,
                    attempt=1,
                    agent_id=agent.id,
                    runtime=AgentRuntime.OPENCODE,
                    model="default",
                    status=RunStatus.SUCCEEDED,
                    output=output,
                    created_at=start + timedelta(minutes=minutes),
                    updated_at=start,
                    started_at=start,
                    finished_at=start,
                )
            )
            await session.flush()

        await _add(SeedStage.REVIEW, -5, "old-review", approved=True)
        await _add(SeedStage.MERGE, 10, "merge-run")
        # Review is enabled by default, so Merge does not count when Review is stale
        assert await queries.get_reviewed_commit_heads(session, seed) == {}
        # When Review is disabled in policy, Merge's commit is used
        assert await queries.get_reviewed_commit_heads(
            session, seed, review_enabled=False
        ) == {"acme/alpha": "merge-run"}
        # A rejecting Review does not pass
        await _add(SeedStage.REVIEW, 3, "rejected-review", approved=False)
        assert await queries.get_reviewed_commit_heads(session, seed) == {}
        # A newer approving Review passes
        await _add(SeedStage.REVIEW, 5, "new-review", approved=True)
        assert await queries.get_reviewed_commit_heads(session, seed) == {
            "acme/alpha": "new-review"
        }


@pytest.mark.asyncio
async def test_receipt_sync_selects_seeds_postgres(
    pg_session_factory: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Seeds in Review, sent back from it, or just merged are synced; others are not."""
    posted: list[str] = []

    async def _post(_session: AsyncSession, seed: Seed, _project: Any, **_: Any) -> bool:
        posted.append(seed.id)
        return True

    monkeypatch.setattr(scheduler_service, "sync_seed_receipt_comments", _post)
    monkeypatch.setattr(scheduler_service, "_POSTED_RECEIPTS", {})
    monkeypatch.setattr(scheduler_service, "_RECEIPT_RETRY_AT", {})
    async with pg_session_factory() as session:
        _, seed, _, run = await _seed_prerequisite_rows(session, suffix=uuid4().hex[:8])

        async def _is_posted(
            stage: SeedStage, run_stage: SeedStage, status: SeedStatus, age: timedelta
        ) -> bool:
            posted.clear()
            scheduler_service._POSTED_RECEIPTS.clear()
            scheduler_service._LAST_RECEIPT_SYNC_AT = None
            seed.stage, seed.status, run.stage = stage, status, run_stage
            seed.updated_at = datetime.now(UTC) - age
            seed.merged_at = seed.updated_at if status == SeedStatus.MERGED else None
            await session.flush()
            await scheduler_service._sync_receipt_comments(session)
            return seed.id in posted

        new, old = timedelta(0), timedelta(hours=2)
        execute, review, merge = SeedStage.EXECUTE, SeedStage.REVIEW, SeedStage.MERGE
        queued, merged = SeedStatus.QUEUED, SeedStatus.MERGED
        assert not await _is_posted(execute, execute, queued, new)
        assert await _is_posted(execute, review, queued, old)
        assert await _is_posted(review, execute, queued, old)
        assert await _is_posted(merge, merge, merged, new)
        assert not await _is_posted(merge, merge, merged, old)
        await session.rollback()
    scheduler_service._LAST_RECEIPT_SYNC_AT = None
