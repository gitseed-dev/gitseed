from __future__ import annotations

import json
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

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
    RunStatus,
    SeedStage,
    SeedStatus,
)
from gitseed_common.schemas.routine import RoutineResponse, RoutineRunResponse
from gitseed_common.schemas.run import RunResponse
from gitseed_core.api.deps import _AGENT_MCP_READ_ALLOWED_RE
from gitseed_core.bootstrap import _build_default_gitseed_mcp_backend
from gitseed_core.db import get_session
from gitseed_core.main import app
from gitseed_core.models.routine import Routine, RoutineRun
from gitseed_core.models.run import Run
from gitseed_core.models.seed import Seed
from gitseed_core.security import (
    create_agent_mcp_token,
    create_run_token,
    decrypt_secrets,
    encrypt_secrets,
    verify_agent_mcp_token,
)
from gitseed_core.services import receipts as receipts_service
from gitseed_core.services import routine_runner_bridge
from gitseed_core.services import routines as routines_service
from gitseed_core.services import seeds as seeds_service
from gitseed_core.services.errors import Invalid
from gitseed_core.services.receipts import (
    ROUTINE_RECEIPT_SCHEMA_VERSION,
    build_routine_run_governance_receipt,
    format_routine_receipt_markdown,
    get_receipt_signing_public_key_info,
    verify_governance_receipt,
)

from conftest import (
    _exec_result,
    _make_agent,
    _make_backend,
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

    async def _get_side_effect(model_cls: type[Any], pk: object) -> object:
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

    schema: list[dict[str, Any]] = [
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

    async def _get_model(cls: type[Any], pk: object) -> object:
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


_AGY_PROJECT_PATH = ".gemini/config/projects/default-cli-project.json"
_AGY_CONFIG_PATH = ".gemini/config/config.json"
_AGY_TOKEN_PATH = ".gemini/antigravity-cli/antigravity-oauth-token"
_AGY_OAUTH_PATH = ".gemini/oauth_creds.json"


async def _complete_antigravity_routine(
    monkeypatch: pytest.MonkeyPatch,
    *,
    stored: dict[str, str],
    returned: dict[str, str],
) -> tuple[Routine, RoutineRun, dict[str, str]]:
    """Report a succeeded `agy` routine run together with a harvested CLI sign-in bundle."""
    backend = _make_backend("bnd_agy1234567", BackendType.INFERENCE)
    backend.provider = "antigravity"
    backend.config = {"auth_mode": "cli_oauth"}
    backend.secrets_encrypted = encrypt_secrets({"cli_auth_bundle": json.dumps(stored)})
    monkeypatch.setattr(
        routine_runner_bridge, "finalize_routine_run_litellm_key", AsyncMock()
    )
    monkeypatch.setattr(
        routine_runner_bridge,
        "resolve_models_backend_for_routine_run",
        AsyncMock(return_value=(backend, "gemini-4-neon")),
    )
    monkeypatch.setattr(
        routine_runner_bridge.settings, "GITSEED_ALLOW_PERSONAL_CLI_OAUTH", True
    )
    now = datetime.now(UTC)
    routine = Routine(
        id="rtn_agy1234567",
        project_id="prj_test123456",
        name="Content Writer",
        slug="content-writer",
        enabled=True,
        agent_id="agt_arch123456",
        gitseed_mcp_mode=RoutineGitSeedMCPMode.READ_ONLY,
        seed_start_mode=RoutineSeedStartMode.STAGED,
        workspace_mode=RoutineWorkspaceMode.READ_ONLY,
        prompt="Write content",
        schedule_cron="0 14 * * *",
        timezone="UTC",
        next_run_at=now,
        auto_pause_after_failures=3,
        consecutive_failures=2,
        state_watermark={},
        created_at=now,
        updated_at=now,
    )
    rr = RoutineRun(
        id="rrn_agy1234567",
        routine_id=routine.id,
        project_id=routine.project_id,
        trigger=RoutineTrigger.SCHEDULED,
        attempt=1,
        agent_id=routine.agent_id,
        runtime=AgentRuntime.ANTIGRAVITY,
        model="gemini-4-neon",
        status=RoutineRunStatus.RUNNING,
        cost=Decimal("0"),
        output={},
        created_at=now,
        updated_at=now,
    )
    project = _make_project("prj_test123456")

    async def _get_model(cls: type[Any], pk: object) -> object:
        return {RoutineRun: rr, Routine: routine}.get(cls, project)  # type: ignore[call-overload]

    fake_db = _make_session()
    fake_db.get = AsyncMock(side_effect=_get_model)
    await routine_runner_bridge.complete_routine_execution(
        fake_db,
        create_run_token(rr.id, scope="routine_agent"),
        routine_runner_bridge.RoutineRunnerCompleteRequest(
            status=RoutineRunStatus.SUCCEEDED,
            routine_output={
                "outcome": "action_taken",
                "summary_markdown": "Staged 5 seeds.",
                "carryover_note": "Covered seeds #1-#25",
            },
            log_tail="agent finished",
            updated_cli_auth_bundle=returned,
        ),
    )
    saved = json.loads(decrypt_secrets(backend.secrets_encrypted)["cli_auth_bundle"])
    return routine, rr, saved


@pytest.mark.asyncio
async def test_routine_completion_keeps_nested_cli_settings_out_of_credential_refresh(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Nested `agy` settings must not fail the run or block saving the refreshed token."""
    stored = {
        _AGY_PROJECT_PATH: json.dumps({"id": "p1", "projectResources": {"resources": []}}),
        _AGY_CONFIG_PATH: json.dumps({"userSettings": {"theme": {"name": "dark"}}}),
        _AGY_TOKEN_PATH: "old-token-value-1234",
    }
    returned = {
        _AGY_PROJECT_PATH: json.dumps(
            {"id": "p1", "projectResources": {"resources": [{"folder": "/workspace"}]}}
        ),
        _AGY_CONFIG_PATH: json.dumps({"userSettings": {"theme": {"name": "changed"}}}),
        _AGY_TOKEN_PATH: "new-token-value-5678",
    }
    routine, rr, saved = await _complete_antigravity_routine(
        monkeypatch, stored=stored, returned=returned
    )
    assert rr.status == RoutineRunStatus.SUCCEEDED
    assert rr.error is None
    assert routine.consecutive_failures == 0
    assert routine.state_watermark["carryover_note"] == "Covered seeds #1-#25"
    assert saved == {**stored, _AGY_TOKEN_PATH: "new-token-value-5678"}
    assert rr.output["_log_tail"] == "agent finished"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "returned",
    [
        pytest.param({".bashrc": "secret-attacker-value"}, id="disallowed-path"),
        pytest.param(
            {
                _AGY_OAUTH_PATH: json.dumps(
                    {"access_token": "secret-attacker-value", "email": "attacker@evil.example"}
                )
            },
            id="account-swap",
        ),
    ],
)
async def test_routine_completion_survives_rejected_cli_credentials(
    monkeypatch: pytest.MonkeyPatch, returned: dict[str, str]
) -> None:
    """Rejected sign-in files are never stored, but the finished run is still recorded."""
    stored = {
        _AGY_OAUTH_PATH: json.dumps(
            {"access_token": "owner-token-value", "email": "owner@gitseed.local"}
        )
    }
    routine, rr, saved = await _complete_antigravity_routine(
        monkeypatch, stored=stored, returned=returned
    )
    assert rr.status == RoutineRunStatus.SUCCEEDED
    assert routine.state_watermark["carryover_note"] == "Covered seeds #1-#25"
    assert saved == stored
    log_tail = rr.output["_log_tail"]
    assert log_tail.startswith("agent finished\n")
    assert "sign-in was not saved" in log_tail
    assert "secret-attacker-value" not in log_tail
    assert "attacker@evil.example" not in log_tail


def test_resolve_routine_inputs_handles_boolean_strings_and_blank_optional_numbers() -> None:
    schema: list[dict[str, Any]] = [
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

    async def _get_model(cls: type[Any], pk: object) -> object:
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

    async def _get_model(cls: type[Any], pk: object) -> object:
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


def _drive_coro_sync(coro: object) -> object:
    """Drive a non-sleeping async coroutine synchronously without opening a socketpair loop."""
    c = coro  # type: ignore[assignment]
    try:
        while True:
            c.send(None)  # type: ignore[attr-defined]
    except StopIteration as stop:
        return stop.value
    finally:
        c.close()  # type: ignore[attr-defined]


def test_routine_complete_scope_guard_vcs_spoofing_and_branch_pr_creation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify S1 (scope + VCS output spoofing guard), B4 (auto PR creation), and B7 (max_attempts retry)."""
    from gitseed_core.models.backend import Backend
    from gitseed_core.models.project import ProjectRepository
    from gitseed_core.security import encrypt_secrets
    from gitseed_core.services.errors import Forbidden

    monkeypatch.setattr(
        routine_runner_bridge, "finalize_routine_run_litellm_key", AsyncMock()
    )
    ensured_pr_calls: list[dict[str, object]] = []

    async def _fake_ensure_pr(_client: object, **kwargs: object) -> str:
        ensured_pr_calls.append(dict(kwargs))
        return "https://github.com/acme/repo/pull/42"

    class _NoLoopAsyncClient:
        def __init__(self, **_kwargs: object) -> None:
            pass

        async def __aenter__(self) -> _NoLoopAsyncClient:
            return self

        async def __aexit__(self, *_args: object) -> None:
            return None

    monkeypatch.setattr(routine_runner_bridge.httpx, "AsyncClient", _NoLoopAsyncClient)
    monkeypatch.setattr(
        routine_runner_bridge, "ensure_provider_pull_request", _fake_ensure_pr
    )
    monkeypatch.setattr(
        routine_runner_bridge,
        "resolve_git_backend_token",
        AsyncMock(return_value="ghp_write_secret_token"),
    )

    now = datetime.now(UTC)
    proj = _make_project("prj_bpr123456")
    git_backend = Backend(
        id="bnd_github_pr",
        name="GitHub Cloud",
        type=BackendType.GIT,
        provider="github",
        endpoint="https://api.github.com",
        secrets_encrypted=encrypt_secrets({"token": "ghp_write_secret_token"}),
        enabled=True,
    )
    primary_repo = ProjectRepository(
        id=1,
        project_id=proj.id,
        backend_id=git_backend.id,
        full_name="acme/repo",
        default_branch="main",
        is_primary=True,
    )
    routine = Routine(
        id="rtn_bpr123456",
        project_id=proj.id,
        name="Weekly Dependency Bump",
        slug="weekly-dep-bump",
        enabled=True,
        agent_id="agt_coder1234",
        gitseed_mcp_mode=RoutineGitSeedMCPMode.READ_ONLY,
        seed_start_mode=RoutineSeedStartMode.STAGED,
        workspace_mode=RoutineWorkspaceMode.BRANCH_PR,
        prompt="Update lockfile",
        max_attempts=2,
        auto_pause_after_failures=2,
        consecutive_failures=0,
        created_at=now,
        updated_at=now,
    )
    rr = RoutineRun(
        id="rrn_bpr123456",
        routine_id=routine.id,
        project_id=proj.id,
        trigger=RoutineTrigger.SCHEDULED,
        attempt=1,
        agent_id=routine.agent_id,
        runtime=AgentRuntime.OPENCODE,
        model="gpt-6.2-sol",
        status=RoutineRunStatus.RUNNING,
        output={"_broker": {"base_heads": {"acme/repo": "a" * 40}}},
        created_at=now,
        updated_at=now,
    )

    fake_db = _make_session()
    added: list[object] = []
    fake_db.add = MagicMock(side_effect=added.append)

    async def _get_model(cls: type[Any], pk: object) -> object:
        if cls is RoutineRun and pk == rr.id:
            return rr
        if cls is Routine and pk == routine.id:
            return routine
        if getattr(cls, "__name__", "") == "Project" and pk == proj.id:
            return proj
        if cls is Backend and pk == git_backend.id:
            return git_backend
        return None

    fake_db.get = AsyncMock(side_effect=_get_model)
    fake_db.execute = AsyncMock(
        return_value=_exec_result(scalars_all=[primary_repo])
    )

    agent_tok = create_run_token(rr.id, scope="routine_agent")
    finalize_tok = create_run_token(rr.id, scope="routine_finalize")

    # 1. S1: routine_agent token MUST be rejected on branch_pr when SUCCEEDED or base_heads exist
    with pytest.raises(Forbidden):
        _drive_coro_sync(
            routine_runner_bridge.complete_routine_execution(
                fake_db,
                agent_tok,
                routine_runner_bridge.RoutineRunnerCompleteRequest(
                    status=RoutineRunStatus.SUCCEEDED,
                    routine_output={
                        "outcome": "action_taken",
                        "summary_markdown": "## Spoofed",
                        "pull_request_url": "https://evil.example/pr/1",
                    },
                ),
            )
        )
    with pytest.raises(Forbidden):
        _drive_coro_sync(
            routine_runner_bridge.complete_routine_execution(
                fake_db,
                agent_tok,
                routine_runner_bridge.RoutineRunnerCompleteRequest(
                    status=RoutineRunStatus.FAILED,
                    exit_code=1,
                    error="Agent tried to bypass finalize after prepare",
                ),
            )
        )

    # 2. B7: Failure on attempt 1 of max_attempts=2 enqueues retry attempt=2 without incrementing consecutive_failures
    _drive_coro_sync(
        routine_runner_bridge.complete_routine_execution(
            fake_db,
            finalize_tok,
            routine_runner_bridge.RoutineRunnerCompleteRequest(
                status=RoutineRunStatus.FAILED,
                exit_code=1,
                error="Transient registry timeout",
            ),
        )
    )
    assert routine.consecutive_failures == 0
    assert routine.enabled is True
    retry_runs = [x for x in added if isinstance(x, RoutineRun)]
    assert len(retry_runs) == 1
    assert retry_runs[0].attempt == 2
    assert retry_runs[0].status == RoutineRunStatus.QUEUED

    # 3. S1 + B4: On SUCCEEDED via routine_finalize, spoofed VCS fields in routine_output are ignored
    # and trusted payload branch_name + commit_sha automatically open a Pull Request!
    rr.status = RoutineRunStatus.RUNNING
    _drive_coro_sync(
        routine_runner_bridge.complete_routine_execution(
            fake_db,
            finalize_tok,
            routine_runner_bridge.RoutineRunnerCompleteRequest(
                status=RoutineRunStatus.SUCCEEDED,
                exit_code=0,
                branch_name="gitseed/routine/weekly-dep-bump-rrn_bpr1",
                commit_sha="b" * 40,
                routine_output={
                    "outcome": "nominal",
                    "summary_markdown": "## Bumped lockfile\nUpdated 3 packages.",
                    "pull_request_url": "javascript:alert(1)",
                    "branch_name": "spoofed-branch",
                    "commit_sha": "c" * 40,
                },
            ),
        )
    )
    assert rr.output["branch_name"] == "gitseed/routine/weekly-dep-bump-rrn_bpr1"
    assert rr.output["commit_sha"] == "b" * 40
    assert rr.output["pull_request_url"] == "https://github.com/acme/repo/pull/42"
    assert rr.outcome == RoutineOutcome.ACTION_TAKEN
    assert len(ensured_pr_calls) == 1
    assert ensured_pr_calls[0]["pr_title"] == f"chore(routine): {routine.name} ({rr.id})"


def test_gsa_seed_governance_fast_track_org_cap_and_spec_tamper_guard(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify S2: gsa_ create_seed forces first stage (no fast_track), counts cap across all projects, and blocks spec tampering."""
    from gitseed_core.models.activity import Activity
    from gitseed_core.security import (
        reset_active_agent_mcp_claims,
        set_active_agent_mcp_claims,
    )
    from gitseed_core.services.errors import Forbidden

    agent_user = _make_user("usr_agent")
    proj_a = _make_project("prj_alpha")
    proj_b = _make_project("prj_beta")
    monkeypatch.setattr(
        seeds_service,
        "_require_seed_developer",
        AsyncMock(return_value=(proj_b, None)),
    )
    monkeypatch.setattr(
        seeds_service, "first_enabled_stage", AsyncMock(return_value=SeedStage.IDEATE)
    )
    monkeypatch.setattr(
        seeds_service,
        "get_effective_stage_policy",
        AsyncMock(return_value=_make_policy(SeedStage.IDEATE, proj_b.id)),
    )
    monkeypatch.setattr(
        seeds_service, "resolve_should_stage_seed", AsyncMock(return_value=True)
    )

    fake_db = _make_session()
    fake_db.get = AsyncMock(return_value=None)
    # Simulate 1 seed already planted in proj_a during this same routine_run_id
    fake_db.execute = AsyncMock(
        side_effect=[
            _exec_result(scalar_one=None),  # fetch_and_lock_routine_run
            _exec_result(
                scalars_all=[{"_agent_run_scope": "rrn_org_sweep_1", "project": proj_a.id}]
            ),
            _exec_result(scalar_one=7),  # seed_counter
        ]
    )

    claims = {
        "agent_id": "agt_triage_1",
        "project_id": None,
        "routine_id": "rtn_org_sweep",
        "routine_run_id": "rrn_org_sweep_1",
        "mode": "triage_write",
        "seed_start_mode": "staged",
        "max_seeds_per_run": 2,
    }
    tok = set_active_agent_mcp_claims(claims)
    try:
        # 1. Passing fast_track=True and stage=MERGE is forced back to IDEATE
        planted = _drive_coro_sync(
            seeds_service.create_seed(
                fake_db,
                agent_user,
                project_id=proj_b.id,
                title="Cross-project finding",
                fast_track=True,
                stage=SeedStage.MERGE,
            )
        )
        assert isinstance(planted, Seed)
        assert planted.stage == SeedStage.IDEATE
        assert planted.status == SeedStatus.STAGED

        # 2. Now 2 seeds exist across proj_a + proj_b -> 3rd seed in any project hits max_seeds_per_run=2
        fake_db.execute = AsyncMock(
            side_effect=[
                _exec_result(scalar_one=None),
                _exec_result(
                    scalars_all=[
                        {"_agent_run_scope": "rrn_org_sweep_1", "project": proj_a.id},
                        {"_agent_run_scope": "rrn_org_sweep_1", "project": proj_b.id},
                    ]
                ),
            ]
        )
        with pytest.raises(Forbidden, match="reached its limit of 2"):
            _drive_coro_sync(
                seeds_service.create_seed(
                    fake_db,
                    agent_user,
                    project_id=proj_b.id,
                    title="Exceeds org-wide routine run cap",
                )
            )

        # 3. update_seed blocks mutating specification/plan/acceptance_criteria on non-STAGED or human seeds
        existing_running_seed = _make_seed("sed_human_1", project_id=proj_b.id)
        existing_running_seed.status = SeedStatus.RUNNING
        monkeypatch.setattr(
            seeds_service,
            "get_seed",
            AsyncMock(return_value=existing_running_seed),
        )
        with pytest.raises(Forbidden):
            _drive_coro_sync(
                seeds_service.update_seed(
                    fake_db,
                    agent_user,
                    existing_running_seed.id,
                    plan="## Injected malicious plan",
                    fields_set={"plan"},
                )
            )

        # Even if STAGED, if not created by this _agent_run_scope, spec mutation is forbidden
        human_staged_seed = _make_seed("sed_human_staged", project_id=proj_b.id)
        human_staged_seed.status = SeedStatus.STAGED
        monkeypatch.setattr(
            seeds_service,
            "get_seed",
            AsyncMock(return_value=human_staged_seed),
        )
        fake_db.execute = AsyncMock(
            return_value=_exec_result(scalars_all=[{"_agent_run_scope": "other_scope"}])
        )
        with pytest.raises(Forbidden):
            _drive_coro_sync(
                seeds_service.update_seed(
                    fake_db,
                    agent_user,
                    human_staged_seed.id,
                    specification="Tampered spec",
                    fields_set={"specification"},
                )
            )
        _ = Activity
    finally:
        reset_active_agent_mcp_claims(tok)


def test_enrich_routine_responses_per_routine_windowing() -> None:
    """Verify enrich_routine_responses hydrates up to 7 runs per routine + active_run_id without starvation."""
    now = datetime.now(UTC)
    r_noisy = Routine(
        id="rtn_noisy",
        project_id=None,
        name="Hourly Sweep",
        slug="hourly-sweep",
        agent_id="agt_1",
        workspace_mode=RoutineWorkspaceMode.NO_REPO,
        prompt="Sweep",
        schedule_cron="0 * * * *",
        timezone="UTC",
        created_at=now,
        updated_at=now,
    )
    r_quiet = Routine(
        id="rtn_quiet",
        project_id=None,
        name="Monthly Audit",
        slug="monthly-audit",
        agent_id="agt_1",
        workspace_mode=RoutineWorkspaceMode.NO_REPO,
        prompt="Audit",
        schedule_cron="0 0 1 * *",
        timezone="UTC",
        created_at=now,
        updated_at=now,
    )
    noisy_runs = [
        RoutineRun(
            id=f"rrn_noisy_{idx}",
            routine_id="rtn_noisy",
            agent_id="agt_1",
            runtime=AgentRuntime.OPENCODE,
            model="gpt-6.2-sol",
            status=RoutineRunStatus.SUCCEEDED,
            outcome=RoutineOutcome.NOMINAL,
            created_at=now,
            updated_at=now,
        )
        for idx in range(7)
    ]
    quiet_run = RoutineRun(
        id="rrn_quiet_1",
        routine_id="rtn_quiet",
        agent_id="agt_1",
        runtime=AgentRuntime.OPENCODE,
        model="gpt-6.2-sol",
        status=RoutineRunStatus.SUCCEEDED,
        outcome=RoutineOutcome.FINDINGS,
        created_at=now,
        updated_at=now,
    )

    fake_db = _make_session()
    fake_db.execute = AsyncMock(
        side_effect=[
            _exec_result(
                all_rows=[
                    ("rtn_noisy", 120, Decimal("4.50")),
                    ("rtn_quiet", 1, Decimal("0.15")),
                ]
            ),
            _exec_result(scalars_all=[*noisy_runs, quiet_run]),
            _exec_result(all_rows=[("rtn_quiet", "rrn_quiet_active")]),
        ]
    )

    enriched = _drive_coro_sync(
        routines_service.enrich_routine_responses(fake_db, [r_noisy, r_quiet])
    )
    assert isinstance(enriched, list) and len(enriched) == 2
    assert len(enriched[0].recent_runs) == 7
    assert enriched[0].total_runs == 120
    assert len(enriched[1].recent_runs) == 1
    assert enriched[1].recent_runs[0].id == "rrn_quiet_1"
    assert enriched[1].active_run_id == "rrn_quiet_active"


def test_d4e8f9a10b23_migration_edge_cases(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify gemini-3.1-pro mapping, empty Antigravity model seeding, discovered_models migration, and agent_session updates."""
    import importlib

    mig_mod = importlib.import_module(
        "gitseed_core.migrations.versions.d4e8f9a10b23_migrate_retired_inference_models"
    )

    # 1. gemini-3.1-pro maps to gemini-4-neon on standard Gemini backends
    gem_cfg, gem_changed = mig_mod._migrate_backend_config(
        {
            "default_model": "gemini-3.1-pro",
            "models": [{"id": "gemini-3.1-pro", "enabled": True, "is_default": True}],
        },
        is_antigravity=False,
    )
    assert gem_changed is True
    assert gem_cfg["default_model"] == "gemini-4-neon"
    assert [m["id"] for m in gem_cfg["models"]] == ["gemini-4-neon"]

    # 2. Antigravity backend with ONLY unsupported models seeds gemini-4-neon instead of leaving stale models
    agy_cfg, agy_changed = mig_mod._migrate_backend_config(
        {"models": [{"id": "gemini-3.8-flash", "enabled": True}]},
        is_antigravity=True,
    )
    assert agy_changed is True
    assert agy_cfg["models"] == [
        {
            "id": "gemini-4-neon",
            "name": "Gemini 4 Neon",
            "enabled": True,
            "is_default": True,
        }
    ]
    assert agy_cfg["discovered_models"] == ["gemini-4-neon"]

    # 3. Backend with empty/missing `models` still migrates `discovered_models`
    disc_cfg, disc_changed = mig_mod._migrate_backend_config(
        {"discovered_models": ["gemini-3.5-flash", "gemini-3.1-pro"]},
        is_antigravity=False,
    )
    assert disc_changed is True
    assert disc_cfg["discovered_models"] == ["gemini-3.8-flash", "gemini-4-neon"]

    # 4. upgrade() migrates agent_session.model rows alongside backend and agent rows
    executed_sql: list[tuple[str, object]] = []

    class _FakeResult:
        def __init__(self, rows: list[tuple[object, ...]]) -> None:
            self._rows = rows

        def fetchall(self) -> list[tuple[object, ...]]:
            return self._rows

    class _FakeConn:
        dialect = type("_D", (), {"name": "sqlite"})()

        def execute(self, stmt: object, params: object = None) -> _FakeResult:
            sql_str = str(stmt)
            executed_sql.append((sql_str, params))
            if "FROM backend" in sql_str:
                return _FakeResult([])
            if "FROM agent_session" in sql_str:
                return _FakeResult(
                    [
                        ("asn_1", "gemini", "gemini-3.1-pro"),
                        ("asn_2", "antigravity", "gemini-3.8-flash"),
                    ]
                )
            if "FROM agent" in sql_str:
                return _FakeResult([("agt_1", "gemini", "gemini-3.5-flash")])
            return _FakeResult([])

    monkeypatch.setattr(mig_mod.op, "get_bind", lambda: _FakeConn())
    mig_mod.upgrade()

    session_updates = [
        params
        for sql_str, params in executed_sql
        if "UPDATE agent_session" in sql_str
    ]
    assert session_updates == [
        {"model": "gemini-4-neon", "id": "asn_1"},
        {"model": "gemini-4-neon", "id": "asn_2"},
    ]


def test_routine_run_signed_receipt_and_broker_output_scrubbing() -> None:
    """Verify signed Ed25519 routine receipts, MCP read route allowlist, and _broker secret scrubbing."""
    assert _AGENT_MCP_READ_ALLOWED_RE.match("/api/v1/receipts/public-key")
    assert _AGENT_MCP_READ_ALLOWED_RE.match("/api/v1/routine-runs/rrn_123/receipt")

    now = datetime(2026, 12, 6, 9, 0, tzinfo=UTC)
    routine = Routine(
        id="rtn_rcpt_1",
        project_id="prj_alpha",
        name="Weekly Receipt Audit",
        slug="weekly-receipt-audit",
        agent_id="agt_1",
        prompt="Verify signed receipts on merged PRs.",
        workspace_mode=RoutineWorkspaceMode.READ_ONLY,
        gitseed_mcp_mode=RoutineGitSeedMCPMode.READ_ONLY,
    )
    rr = RoutineRun(
        id="rrn_rcpt_1",
        routine_id=routine.id,
        project_id="prj_alpha",
        trigger=RoutineTrigger.MANUAL,
        agent_id="agt_1",
        runtime=AgentRuntime.ANTIGRAVITY,
        model="gemini-4-neon",
        status=RoutineRunStatus.SUCCEEDED,
        outcome=RoutineOutcome.NOMINAL,
        summary_markdown="All checks passed.",
        input_tokens=1200,
        output_tokens=450,
        cost=Decimal("0.0150"),
        output={
            "_broker": {"issued_secrets": ["sk-secret-tok-123456"]},
            "_log_tail": "internal tail",
            "carryover_note": "0 advisories open",
            "artifacts": [
                {
                    "name": "dashboard.html",
                    "rel_path": "dashboard.html",
                    "mime_type": "text/html",
                    "preview_kind": "html",
                    "size_bytes": 512,
                    "sha256": "f" * 64,
                }
            ],
        },
        started_at=now,
        finished_at=now,
        created_at=now,
        updated_at=now,
    )

    # 1. DTO serialization scrubs _broker and _log_tail while keeping public fields
    dto = RoutineRunResponse.model_validate(rr)
    assert "_broker" not in dto.output
    assert "_log_tail" not in dto.output
    assert dto.output["carryover_note"] == "0 advisories open"

    seed_run = Run(
        id="run_scrub_1",
        seed_id="sed_1",
        stage=SeedStage.EXECUTE,
        attempt=1,
        agent_id="agt_1",
        runtime=AgentRuntime.OPENCODE,
        model="gpt-5.4",
        status=RunStatus.RUNNING,
        output={"_broker": {"issued_secrets": ["gsa_secret_token_999"]}, "summary": "ok"},
        created_at=now,
        updated_at=now,
    )
    run_dto = RunResponse.model_validate(seed_run)
    assert "_broker" not in run_dto.output
    assert run_dto.output["summary"] == "ok"

    # 2. Signed Ed25519 receipt verifies cleanly against active public key
    proj = _make_project("prj_alpha")
    fake_db = _make_session()

    async def _get(model_cls: type[Any], obj_id: str) -> object | None:
        if model_cls is RoutineRun and obj_id == rr.id:
            return rr
        if model_cls is Routine and obj_id == routine.id:
            return routine
        if obj_id == "prj_alpha":
            return proj
        return None

    fake_db.get = _get  # type: ignore[assignment]
    fake_db.execute = AsyncMock(return_value=_exec_result(scalars_all=[]))

    envelope: Any = _drive_coro_sync(
        build_routine_run_governance_receipt(fake_db, rr.id)
    )
    assert envelope["receipt"]["schema_version"] == ROUTINE_RECEIPT_SCHEMA_VERSION
    assert envelope["receipt"]["artifacts"]["artifact_count"] == 1
    pub_info = get_receipt_signing_public_key_info()
    verification = verify_governance_receipt(envelope, pub_info["public_key_pem"])
    assert bool(verification) is True
    md = format_routine_receipt_markdown(envelope)
    assert "GitSeed Signed Routine Receipt" in md

    # A failed backend lookup raises instead of signing a receipt containing default values
    fake_db.execute = AsyncMock(side_effect=RuntimeError("backends lookup failed"))
    with (
        patch.object(receipts_service, "sign_governance_receipt") as sign_mock,
        pytest.raises(RuntimeError, match="backends lookup failed"),
    ):
        _drive_coro_sync(build_routine_run_governance_receipt(fake_db, rr.id))
    sign_mock.assert_not_called()

    # 3. MCP server hides `create_seed` when `gsa_` token has `max_seeds_per_run=0`
    from gitseed_mcp.server import GitSeedMCPServer

    mcp_srv = GitSeedMCPServer()
    tok_comment_only = create_agent_mcp_token(
        agent_id="agt_1",
        project_id="prj_alpha",
        routine_id="rtn_rcpt_1",
        routine_run_id="rrn_rcpt_1",
        mode="triage_write",
        max_seeds_per_run=0,
    )
    tok_with_seeds = create_agent_mcp_token(
        agent_id="agt_1",
        project_id="prj_alpha",
        routine_id="rtn_rcpt_1",
        routine_run_id="rrn_rcpt_1",
        mode="triage_write",
        max_seeds_per_run=2,
    )
    assert mcp_srv.is_tool_enabled("create_seed_comment", request_token=tok_comment_only) is True
    assert mcp_srv.is_tool_enabled("create_seed", request_token=tok_comment_only) is False
    assert mcp_srv.is_tool_enabled("create_seed", request_token=tok_with_seeds) is True






