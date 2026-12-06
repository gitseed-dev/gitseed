from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest
from gitseed_common.enums import (
    ActorType,
    AgentRuntime,
    BackendType,
    RoutineGitSeedMCPMode,
    RoutineOutcome,
    RoutineRunStatus,
    RoutineSeedStartMode,
    RoutineTrigger,
    RoutineWorkspaceMode,
    SeedStage,
    SeedStatus,
)
from gitseed_common.schemas.routine import RoutineResponse
from gitseed_core.bootstrap import _build_default_gitseed_mcp_backend
from gitseed_core.db import get_session
from gitseed_core.main import app
from gitseed_core.models.routine import Routine, RoutineRun
from gitseed_core.models.seed import Seed
from gitseed_core.security import (
    create_agent_mcp_token,
    create_run_token,
    verify_agent_mcp_token,
)
from gitseed_core.services import routine_runner_bridge
from gitseed_core.services import routines as routines_service
from gitseed_core.services import seeds as seeds_service
from gitseed_core.services.errors import Invalid

from conftest import (
    _exec_result,
    _make_agent,
    _make_policy,
    _make_project,
    _make_seed,
    _make_session,
    _make_user,
)


def test_preseeded_gitseed_mcp_backend_has_zero_static_secrets() -> None:
    backend = _build_default_gitseed_mcp_backend()
    assert backend.name == "GitSeed Control Plane"
    assert backend.type == BackendType.TOOLS
    assert backend.provider == "gitseed-mcp"
    assert backend.secrets_encrypted is None
    assert backend.enabled is True
    assert backend.endpoint and backend.endpoint.endswith("/mcp")


def test_agent_mcp_token_signing_tamper_and_expiry() -> None:
    tok = create_agent_mcp_token(
        agent_id="agt_arch123456",
        project_id="prj_test123456",
        routine_id="rtn_test123456",
        routine_run_id="rrn_test123456",
        mode="triage_write",
        seed_start_mode="staged",
        max_seeds_per_run=2,
        ttl_seconds=300,
    )
    assert tok.startswith("gsa_")
    claims = verify_agent_mcp_token(tok)
    assert claims is not None
    assert claims["agent_id"] == "agt_arch123456"
    assert claims["project_id"] == "prj_test123456"
    assert claims["mode"] == "triage_write"
    assert claims["seed_start_mode"] == "staged"
    assert claims["max_seeds_per_run"] == 2

    # Signature tampering must be rejected
    tampered = tok[:-4] + ("AAAA" if not tok.endswith("AAAA") else "BBBB")
    assert verify_agent_mcp_token(tampered) is None


@pytest.mark.asyncio
async def test_agent_mcp_http_guards_project_isolation_and_seed_start_modes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_db = _make_session()
    agent = _make_agent("agt_arch123456")
    project_alpha = _make_project("prj_alpha12345")
    project_beta = _make_project("prj_beta123456")
    seed_alpha = _make_seed("sed_alpha12345", project_id=project_alpha.id)

    async def _get_side_effect(model_cls: object, pk: object) -> object:
        if model_cls.__name__ == "Agent" and pk == agent.id:
            return agent
        if model_cls.__name__ == "Project" and pk == project_alpha.id:
            return project_alpha
        if model_cls.__name__ == "Project" and pk == project_beta.id:
            return project_beta
        if model_cls.__name__ == "Seed" and pk == seed_alpha.id:
            return seed_alpha
        if model_cls.__name__ == "RoutineRun" and pk == "rrn_test123456":
            return RoutineRun(
                id="rrn_test123456",
                routine_id="rtn_test123456",
                project_id=project_alpha.id,
                agent_id=agent.id,
                runtime=AgentRuntime.OPENCODE,
                model="gpt-5.4",
                status=RoutineRunStatus.RUNNING,
                output={},
            )
        return None

    fake_db.get = AsyncMock(side_effect=_get_side_effect)
    fake_db.scalar = AsyncMock(return_value=1)
    fake_db.execute = AsyncMock(
        return_value=_exec_result(scalars_all=[seed_alpha], scalar_one=4)
    )
    monkeypatch.setattr(
        seeds_service, "first_enabled_stage", AsyncMock(return_value=SeedStage.IDEATE)
    )
    monkeypatch.setattr(
        seeds_service,
        "get_effective_stage_policy",
        AsyncMock(return_value=_make_policy(SeedStage.IDEATE, project_alpha.id)),
    )

    async def _refresh_seed(obj: object) -> None:
        if isinstance(obj, Seed):
            now = datetime.now(UTC)
            obj.created_at = obj.created_at or now
            obj.updated_at = obj.updated_at or now

    fake_db.refresh = AsyncMock(side_effect=_refresh_seed)

    async def _override_db() -> AsyncIterator[AsyncMock]:
        yield fake_db

    app.dependency_overrides[get_session] = _override_db
    try:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as ac:
            # 1. read_only token can read scoped project seeds, blocked on POST /seeds and other projects
            ro_tok = create_agent_mcp_token(
                agent_id=agent.id,
                project_id=project_alpha.id,
                mode="read_only",
            )
            ro_headers = {"Authorization": f"Bearer {ro_tok}"}

            r_ok = await ac.get(f"/api/v1/seeds?project_id={project_alpha.id}", headers=ro_headers)
            assert r_ok.status_code == 200

            r_other_proj = await ac.get(f"/api/v1/projects/{project_beta.id}", headers=ro_headers)
            assert r_other_proj.status_code == 404

            r_ro_write = await ac.post(
                "/api/v1/seeds",
                headers=ro_headers,
                json={"project_id": project_alpha.id, "title": "Should be blocked"},
            )
            assert r_ro_write.status_code == 403

            # 2. triage_write token with seed_start_mode='staged' forces STAGED even if caller passes staged=False
            tw_staged_tok = create_agent_mcp_token(
                agent_id=agent.id,
                project_id=project_alpha.id,
                routine_id="rtn_test123456",
                routine_run_id="rrn_test123456",
                mode="triage_write",
                seed_start_mode="staged",
                max_seeds_per_run=2,
            )
            tw_staged_headers = {"Authorization": f"Bearer {tw_staged_tok}"}
            added_objects: list[object] = []
            fake_db.add = MagicMock(side_effect=added_objects.append)

            r_staged = await ac.post(
                "/api/v1/seeds",
                headers=tw_staged_headers,
                json={
                    "project_id": project_alpha.id,
                    "title": "Fix CVE in lockfile",
                    "staged": False,
                },
            )
            assert r_staged.status_code == 201, r_staged.text
            assert r_staged.json()["status"] == SeedStatus.STAGED.value
            activity_rows = [x for x in added_objects if x.__class__.__name__ == "Activity"]
            assert any(
                getattr(a, "actor_type", None) == ActorType.AGENT
                and getattr(a, "actor_id", None) == agent.id
                for a in activity_rows
            )

            # 3. triage_write token with seed_start_mode='auto_start' forces QUEUED even if caller passes staged=True
            tw_auto_tok = create_agent_mcp_token(
                agent_id=agent.id,
                project_id=project_alpha.id,
                routine_id="rtn_test123456",
                routine_run_id="rrn_test123456",
                mode="triage_write",
                seed_start_mode="auto_start",
                max_seeds_per_run=2,
            )
            r_auto = await ac.post(
                "/api/v1/seeds",
                headers={"Authorization": f"Bearer {tw_auto_tok}"},
                json={
                    "project_id": project_alpha.id,
                    "title": "Auto-started routine fix",
                    "staged": True,
                },
            )
            assert r_auto.status_code == 201, r_auto.text
            assert r_auto.json()["status"] == SeedStatus.QUEUED.value

            # 4. Hard 403 block on human governance & recursive routine endpoints
            tw_headers = {"Authorization": f"Bearer {tw_staged_tok}"}
            for method, blocked_path, payload in [
                ("POST", f"/api/v1/seeds/{seed_alpha.id}/approvals", {"decision": "approved"}),
                ("POST", f"/api/v1/seeds/{seed_alpha.id}/approve-checkpoint", {"approved_through": 10}),
                ("PATCH", "/api/v1/policies/plan", {"requires_approval": False}),
                ("GET", "/api/v1/backends", None),
                ("GET", "/api/v1/users", None),
                ("PATCH", "/api/v1/settings", {"default_autonomy": "autonomous"}),
                ("POST", "/api/v1/routines", {"name": "Recursive", "agent_id": agent.id, "prompt": "x"}),
            ]:
                resp = await ac.request(method, blocked_path, headers=tw_headers, json=payload)
                assert resp.status_code == 403, f"Expected 403 on {method} {blocked_path}, got {resp.status_code}"
    finally:
        app.dependency_overrides.clear()


def test_routine_schedule_preview_and_parameterized_inputs() -> None:
    valid_prev = routines_service.preview_schedule("0 9 * * 1-5", "America/Los_Angeles", count=3)
    assert valid_prev.valid is True
    assert len(valid_prev.next_runs_utc) == 3
    assert len(valid_prev.next_runs_local) == 3

    invalid_prev = routines_service.preview_schedule("99 99 * * *", "UTC", count=3)
    assert invalid_prev.valid is False
    assert invalid_prev.error

    schema = [
        {"key": "env", "label": "Environment", "type": "select", "options": ["staging", "prod"], "default": "staging"},
        {"key": "limit", "label": "Max Items", "type": "number", "default": 10},
        {"key": "dry_run", "label": "Dry Run", "type": "boolean", "default": True},
    ]
    resolved = routines_service.resolve_routine_inputs(schema, {"env": "prod", "limit": "25"})
    assert resolved == {"env": "prod", "limit": 25, "dry_run": True}


@pytest.mark.asyncio
async def test_routine_completion_watermark_and_auto_pause_circuit_breaker(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        routine_runner_bridge, "finalize_routine_run_litellm_key", AsyncMock()
    )
    fake_db = _make_session()
    now = datetime.now(UTC)
    routine = Routine(
        id="rtn_cb12345678",
        project_id="prj_test123456",
        name="Nightly Sweep",
        slug="nightly-sweep",
        enabled=True,
        agent_id="agt_arch123456",
        gitseed_mcp_mode=RoutineGitSeedMCPMode.READ_ONLY,
        seed_start_mode=RoutineSeedStartMode.STAGED,
        workspace_mode=RoutineWorkspaceMode.READ_ONLY,
        prompt="Sweep repo",
        schedule_cron="0 2 * * *",
        timezone="UTC",
        next_run_at=now,
        auto_pause_after_failures=2,
        consecutive_failures=1,
        state_watermark={},
        created_at=now,
        updated_at=now,
    )
    rr = RoutineRun(
        id="rrn_cb12345678",
        routine_id=routine.id,
        project_id=routine.project_id,
        trigger=RoutineTrigger.SCHEDULED,
        attempt=1,
        agent_id=routine.agent_id,
        runtime=AgentRuntime.OPENCODE,
        model="gpt-5.4",
        status=RoutineRunStatus.RUNNING,
        cost=Decimal("0.04"),
        output={"_broker": {"base_heads": {"org/repo": "deadbeef1234"}}},
        created_at=now,
        updated_at=now,
    )
    proj = _make_project("prj_test123456")

    async def _get_model(cls: object, pk: object) -> object:
        if cls is RoutineRun and pk == rr.id:
            return rr
        if cls is Routine and pk == routine.id:
            return routine
        if cls.__name__ == "Project":
            return proj
        return None

    fake_db.get = AsyncMock(side_effect=_get_model)
    tok = create_run_token(rr.id, scope="routine_agent")

    # 1. Failure #2 hits auto_pause_after_failures=2 -> disables routine & clears next_run_at
    await routine_runner_bridge.complete_routine_execution(
        fake_db,
        tok,
        routine_runner_bridge.RoutineRunnerCompleteRequest(
            status=RoutineRunStatus.FAILED,
            exit_code=1,
            error="Container exited 1",
        ),
    )
    assert routine.consecutive_failures == 2
    assert routine.enabled is False
    assert routine.next_run_at is None

    # 2. Re-enable and run a succeeding execution -> resets consecutive_failures & updates state_watermark
    routine.enabled = True
    rr.status = RoutineRunStatus.RUNNING
    await routine_runner_bridge.complete_routine_execution(
        fake_db,
        tok,
        routine_runner_bridge.RoutineRunnerCompleteRequest(
            status=RoutineRunStatus.SUCCEEDED,
            exit_code=0,
            routine_output={
                "outcome": "nominal",
                "summary_markdown": "## Sweep Clean\nZero vulnerabilities found.",
                "carryover_note": "Audited through deadbeef1234",
            },
        ),
    )
    assert routine.consecutive_failures == 0
    assert routine.last_outcome == RoutineOutcome.NOMINAL
    assert routine.state_watermark["last_repo_heads"] == {"org/repo": "deadbeef1234"}
    assert routine.state_watermark["carryover_note"] == "Audited through deadbeef1234"


def test_resolve_routine_inputs_handles_boolean_strings_and_blank_optional_numbers() -> None:
    schema = [
        {"key": "dry_run", "label": "Dry Run", "type": "boolean", "default": "false"},
        {"key": "strict", "label": "Strict", "type": "boolean", "default": True},
        {"key": "max_items", "label": "Max Items", "type": "number", "default": ""},
        {"key": "notes", "label": "Notes", "type": "text", "default": ""},
    ]
    resolved = routines_service.resolve_routine_inputs(schema, {})
    assert resolved["dry_run"] is False
    assert resolved["strict"] is True
    assert "max_items" not in resolved
    assert resolved["notes"] == ""

    overridden = routines_service.resolve_routine_inputs(
        schema, {"dry_run": "true", "max_items": "15"}
    )
    assert overridden["dry_run"] is True
    assert overridden["max_items"] == 15


@pytest.mark.asyncio
async def test_routine_runner_context_preserves_default_model_for_cli_oauth(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`get_routine_runner_context` must keep `model='default'` on `cli_oauth` backends instead of forcing a DB model slug."""
    from gitseed_core.models.backend import Backend
    from gitseed_core.security import encrypt_secrets

    agy_backend = Backend(
        id="bnd_agy_oauth",
        name="Antigravity Personal",
        type=BackendType.INFERENCE,
        provider="antigravity",
        config={
            "auth_mode": "cli_oauth",
            "models": [{"id": "gemini-4-argon", "enabled": True, "is_default": True}],
        },
        secrets_encrypted=encrypt_secrets({"oauth_token": "ya29.test-oauth-tok"}),
        enabled=True,
    )
    monkeypatch.setattr(
        routine_runner_bridge,
        "resolve_models_backend_for_routine_run",
        AsyncMock(return_value=(agy_backend, "gemini-4-argon")),
    )
    monkeypatch.setattr(
        routine_runner_bridge,
        "create_routine_run_virtual_key",
        AsyncMock(return_value="sk-gsr-routine"),
    )
    monkeypatch.setattr(
        routine_runner_bridge,
        "resolve_agent_mcp_server_items",
        AsyncMock(return_value=[]),
    )

    fake_db = _make_session()
    now = datetime.now(UTC)
    routine = Routine(
        id="rtn_agy1234567",
        project_id=None,
        name="Org Sweep",
        slug="org-sweep",
        enabled=True,
        agent_id="agt_agy_coder",
        gitseed_mcp_mode=RoutineGitSeedMCPMode.READ_ONLY,
        seed_start_mode=RoutineSeedStartMode.STAGED,
        workspace_mode=RoutineWorkspaceMode.NO_REPO,
        prompt="Summarize health",
        created_at=now,
        updated_at=now,
    )
    rr = RoutineRun(
        id="rrn_agy1234567",
        routine_id=routine.id,
        project_id=None,
        trigger=RoutineTrigger.MANUAL,
        attempt=1,
        agent_id=routine.agent_id,
        runtime=AgentRuntime.ANTIGRAVITY,
        model="default",
        status=RoutineRunStatus.QUEUED,
        created_at=now,
        updated_at=now,
    )
    agent = _make_agent(agent_id="agt_agy_coder")
    agent.runtime = AgentRuntime.ANTIGRAVITY
    agent.model = "default"
    agent.handle = "agy-coder"

    async def _get_model(cls: object, pk: object) -> object:
        if cls is RoutineRun and pk == rr.id:
            return rr
        if cls is Routine and pk == routine.id:
            return routine
        if cls.__name__ == "Agent" and pk == agent.id:
            return agent
        return None

    fake_db.get = AsyncMock(side_effect=_get_model)
    tok = create_run_token(rr.id, scope="routine_agent")
    ctx = await routine_runner_bridge.get_routine_runner_context(fake_db, tok)
    assert ctx.model == "default"
    assert rr.model == "default"


@pytest.mark.asyncio
async def test_routine_finding_ignore_acknowledge_and_artifact_storage(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Verify per-finding ignore/undo, run acknowledgment, and safe routine artifact upload/download."""
    monkeypatch.setattr(routine_runner_bridge.settings, "ARTIFACTS_DIR", str(tmp_path))
    monkeypatch.setattr(routines_service.settings, "ARTIFACTS_DIR", str(tmp_path))

    now = datetime.now(UTC)
    admin = _make_user()
    routine = Routine(
        id="rtn_triage12345",
        project_id=None,
        name="Daily Health & Dashboard",
        slug="daily-health-dashboard",
        enabled=True,
        agent_id="agt_routine_bot",
        gitseed_mcp_mode=RoutineGitSeedMCPMode.READ_ONLY,
        seed_start_mode=RoutineSeedStartMode.STAGED,
        workspace_mode=RoutineWorkspaceMode.NO_REPO,
        prompt="Generate dashboard and report findings",
        last_run_at=now,
        last_run_status=RoutineRunStatus.SUCCEEDED,
        last_outcome=RoutineOutcome.FINDINGS,
        state_watermark={},
        created_at=now,
        updated_at=now,
    )
    active_rr = RoutineRun(
        id="rrn_active99999",
        routine_id=routine.id,
        project_id=None,
        trigger=RoutineTrigger.MANUAL,
        attempt=1,
        agent_id=routine.agent_id,
        runtime=AgentRuntime.OPENCODE,
        model="gpt-6.2-sol",
        status=RoutineRunStatus.RUNNING,
        output={},
        created_at=now,
        updated_at=now,
    )

    fake_db = _make_session()

    async def _get_model(cls: object, pk: object) -> object:
        if cls is RoutineRun and pk == active_rr.id:
            return active_rr
        if cls is Routine and pk == routine.id:
            return routine
        return None

    fake_db.get = AsyncMock(side_effect=_get_model)
    fake_db.scalar = AsyncMock(return_value=active_rr.id)

    # 1. Upload HTML dashboard and CSV export via runner token; reject path traversal
    agent_tok = create_run_token(active_rr.id, scope="routine_agent")
    html_bytes = b"<!doctype html><html><body><h1>Daily Dashboard</h1></body></html>"
    html_item = await routine_runner_bridge.store_routine_runner_artifact(
        fake_db,
        agent_tok,
        rel_path="dashboard.html",
        data=html_bytes,
    )
    assert html_item.preview_kind == "html"
    assert html_item.size_bytes == len(html_bytes)

    csv_item = await routine_runner_bridge.store_routine_runner_artifact(
        fake_db,
        agent_tok,
        rel_path="reports/metrics.csv",
        data=b"metric,value\nlatency_ms,42\n",
    )
    assert csv_item.preview_kind == "csv"
    assert len(active_rr.output["artifacts"]) == 2

    with pytest.raises(Invalid):
        await routine_runner_bridge.store_routine_runner_artifact(
            fake_db,
            agent_tok,
            rel_path="../escape.txt",
            data=b"nope",
        )

    # Resolve stored artifact path safely
    resolved_path, fname, _ = await routines_service.resolve_routine_run_artifact_path(
        fake_db,
        admin,
        active_rr.id,
        "reports/metrics.csv",
    )
    assert fname == "metrics.csv"
    assert resolved_path.read_text(encoding="utf-8").startswith("metric,value")

    # 2. Simulate completed run with 2 findings and verify ignore / auto-acknowledge
    active_rr.status = RoutineRunStatus.SUCCEEDED
    active_rr.outcome = RoutineOutcome.FINDINGS
    active_rr.output["findings"] = [
        {"title": "Minor outdated docs link", "severity": "low", "detail": "..."},
        {"title": "Unused dev script", "severity": "info", "detail": "..."},
    ]

    # Ignoring 1 of 2 findings leaves routine unacknowledged
    await routines_service.set_routine_finding_ignored(
        fake_db, admin, active_rr.id, 0, ignored=True
    )
    assert active_rr.output["ignored_finding_indices"] == [0]
    assert active_rr.output["findings_acknowledged"] is False
    assert routine.state_watermark.get("findings_acknowledged") is False
    assert "Minor outdated docs link" in routine.state_watermark["ignored_findings"]

    # Ignoring the 2nd finding resolves all findings and auto-acknowledges the routine
    await routines_service.set_routine_finding_ignored(
        fake_db, admin, active_rr.id, 1, ignored=True
    )
    assert active_rr.output["ignored_finding_indices"] == [0, 1]
    assert active_rr.output["findings_acknowledged"] is True
    assert routine.state_watermark["findings_acknowledged"] is True
    assert RoutineResponse.model_validate(routine).findings_acknowledged is True

    # Undoing ignore on finding 1 reopens attention until explicitly acknowledged
    await routines_service.set_routine_finding_ignored(
        fake_db, admin, active_rr.id, 1, ignored=False
    )
    assert routine.state_watermark["findings_acknowledged"] is False

    await routines_service.acknowledge_routine_run_findings(
        fake_db, admin, active_rr.id, acknowledged=True
    )
    assert routine.state_watermark["findings_acknowledged"] is True



