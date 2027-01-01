from __future__ import annotations

import asyncio
import importlib
from collections.abc import Sequence
from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock

import pytest
from gitseed_common.enums import (
    AgentKind,
    AgentRuntime,
    ApprovalDecision,
    BackendType,
    OrgRole,
    ProjectRole,
    ProjectRolePreset,
    ProjectVisibility,
    RunStatus,
    SeedAutonomy,
    SeedStage,
    SeedStatus,
    WorkflowTrack,
)
from gitseed_common.schemas.agent import CoordinatorChatMessage, CoordinatorChatRequest
from gitseed_core.api.deps import _AGENT_MCP_READ_ALLOWED_RE
from gitseed_core.models.agent import Agent
from gitseed_core.models.approval import Approval
from gitseed_core.models.backend import Backend
from gitseed_core.models.policy import (
    DEFAULT_POLICY_DEFINITION_ID,
    PolicyDefinition,
)
from gitseed_core.models.project import Project, ProjectMember
from gitseed_core.models.run import Run
from gitseed_core.models.seed import Seed
from gitseed_core.models.user import User
from gitseed_core.security import encrypt_secrets
from gitseed_core.services import backends as backends_svc
from gitseed_core.services import coordinator as coordinator_svc
from gitseed_core.services import gateway as gateway_svc
from gitseed_core.services import policies as policies_svc
from gitseed_core.services import projects as projects_svc
from gitseed_core.services import runs as runs_svc
from gitseed_core.services import seeds as seeds_svc
from gitseed_core.services.errors import Conflict, Forbidden, Invalid


def _user(uid: str = "usr_1", org_role: OrgRole = OrgRole.MEMBER) -> User:
    return User(
        id=uid,
        email=f"{uid}@example.com",
        name=uid,
        org_role=org_role,
    )


def _exec_result(
    *,
    scalar_one_or_none: object = None,
    scalars_all: Sequence[object] | None = None,
    scalars_first: object = None,
    rows_all: list[object] | None = None,
) -> MagicMock:
    res = MagicMock()
    res.scalar_one_or_none.return_value = scalar_one_or_none
    res.all.return_value = list(rows_all or [])
    scalars = MagicMock()
    items = list(scalars_all or [])
    scalars.all.return_value = items
    scalars.first.return_value = (
        scalars_first if scalars_first is not None else (items[0] if items else None)
    )
    res.scalars.return_value = scalars
    return res


def test_role_presets_and_gate_permissions() -> None:
    # 1. Presets normalize cleanly onto ProjectRole.DEVELOPER + allowed_stages
    role, preset, stages = projects_svc.normalize_member_role_and_scopes(
        ProjectRole.DEVELOPER,
        role_preset=ProjectRolePreset.PRODUCT_DESIGNER.value,
        preset_specified=True,
    )
    assert role == ProjectRole.DEVELOPER
    assert preset == "product_designer"
    assert stages == ["ideate"]

    role, preset, stages = projects_svc.normalize_member_role_and_scopes(
        ProjectRole.DEVELOPER,
        role_preset=ProjectRolePreset.PRODUCT_ARCHITECT.value,
        preset_specified=True,
    )
    assert preset == "product_architect"
    assert stages == ["ideate", "plan"]

    role, preset, stages = projects_svc.normalize_member_role_and_scopes(
        ProjectRole.DEVELOPER,
        role_preset=ProjectRolePreset.PRODUCT_ENGINEER.value,
        preset_specified=True,
    )
    assert preset == "product_engineer"
    assert stages == ["execute", "review", "merge"]

    role, preset, stages = projects_svc.normalize_member_role_and_scopes(
        ProjectRole.DEVELOPER,
        role_preset=ProjectRolePreset.FEEDER.value,
        preset_specified=True,
    )
    assert preset == "feeder"
    assert stages == []

    # Custom stage combination maps to role_preset == 'custom'
    role, preset, stages = projects_svc.normalize_member_role_and_scopes(
        ProjectRole.DEVELOPER,
        allowed_stages=[SeedStage.MERGE, SeedStage.PLAN],
        stages_specified=True,
    )
    assert preset == "custom"
    assert stages == ["plan", "merge"]

    # Maintainer and Viewer clear scoped presets (full project owner vs read-only)
    _, m_preset, m_stages = projects_svc.normalize_member_role_and_scopes(
        ProjectRole.MAINTAINER,
        role_preset="product_designer",
        preset_specified=True,
    )
    assert m_preset is None
    assert m_stages is None

    # 2. Gate & sandbox checks
    actor = _user("usr_eng", OrgRole.MEMBER)
    product_eng = ProjectMember(
        project_id="prj_1",
        user_id=actor.id,
        role=ProjectRole.DEVELOPER,
        role_preset="product_engineer",
        allowed_stages=["execute", "review", "merge"],
    )
    # Product Engineer CAN decide Review and Merge even when min_approver_role == MAINTAINER
    assert projects_svc.can_member_decide_stage(
        actor, product_eng, ProjectRole.DEVELOPER, SeedStage.MERGE, ProjectRole.MAINTAINER
    )
    assert not projects_svc.can_member_decide_stage(
        actor, product_eng, ProjectRole.DEVELOPER, SeedStage.PLAN, ProjectRole.DEVELOPER
    )
    assert projects_svc.can_member_use_code_sandbox(
        actor, product_eng, ProjectRole.DEVELOPER
    )

    designer = ProjectMember(
        project_id="prj_1",
        user_id="usr_des",
        role=ProjectRole.DEVELOPER,
        role_preset="product_designer",
        allowed_stages=["ideate"],
    )
    des_user = _user("usr_des", OrgRole.MEMBER)
    assert projects_svc.can_member_decide_stage(
        des_user, designer, ProjectRole.DEVELOPER, SeedStage.IDEATE, ProjectRole.DEVELOPER
    )
    assert not projects_svc.can_member_decide_stage(
        des_user, designer, ProjectRole.DEVELOPER, SeedStage.PLAN, ProjectRole.DEVELOPER
    )
    assert not projects_svc.can_member_use_code_sandbox(
        des_user, designer, ProjectRole.DEVELOPER
    )

    feeder = ProjectMember(
        project_id="prj_1",
        user_id="usr_feed",
        role=ProjectRole.DEVELOPER,
        role_preset="feeder",
        allowed_stages=[],
    )
    feed_user = _user("usr_feed", OrgRole.MEMBER)
    assert projects_svc.compute_approvable_stages(
        ProjectRole.DEVELOPER, feeder.allowed_stages
    ) == []
    assert not projects_svc.can_member_refine_stage(
        feed_user, feeder, ProjectRole.DEVELOPER, SeedStage.IDEATE
    )
    # Staged creator exception allows Feeder to polish their own staged draft before start
    assert projects_svc.can_member_refine_stage(
        feed_user,
        feeder,
        ProjectRole.DEVELOPER,
        SeedStage.IDEATE,
        is_staged_creator=True,
    )

    # Legacy 0.1.2 Developer (allowed_stages=None) keeps exact 0.1.2 behavior
    legacy_dev = ProjectMember(
        project_id="prj_1",
        user_id="usr_dev",
        role=ProjectRole.DEVELOPER,
        role_preset=None,
        allowed_stages=None,
    )
    dev_user = _user("usr_dev", OrgRole.MEMBER)
    assert projects_svc.can_member_decide_stage(
        dev_user, legacy_dev, ProjectRole.DEVELOPER, SeedStage.PLAN, ProjectRole.DEVELOPER
    )
    assert not projects_svc.can_member_decide_stage(
        dev_user, legacy_dev, ProjectRole.DEVELOPER, SeedStage.MERGE, ProjectRole.MAINTAINER
    )
    assert projects_svc.can_member_use_code_sandbox(
        dev_user, legacy_dev, ProjectRole.DEVELOPER
    )


@pytest.mark.asyncio
async def test_streamlined_workflow_track_lifecycle(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    now = datetime.now(UTC)
    session = MagicMock()
    session.add = MagicMock()
    session.flush = AsyncMock()
    session.commit = AsyncMock()
    session.refresh = AsyncMock()

    seed = Seed(
        id="sed_stream1",
        project_id="prj_1",
        number=1,
        title="Streamlined feature",
        description="Test streamlined flow",
        specification="Initial spec",
        acceptance_criteria=["Criterion 1"],
        plan="Initial plan",
        stage=SeedStage.IDEATE,
        status=SeedStatus.RUNNING,
        autonomy=SeedAutonomy.SUPERVISED,
        workflow_track=WorkflowTrack.STREAMLINED,
        stage_entered_at=now,
        created_at=now,
        updated_at=now,
    )

    ideate_pol = policies_svc.EffectiveStagePolicy(
        id="pol_i",
        project_id="prj_1",
        stage=SeedStage.IDEATE,
        enabled=True,
        agent_id="agt_i",
        requires_approval=True,
        min_approvers=1,
        min_approver_role=ProjectRole.DEVELOPER,
        allow_auto_approve=True,
        allow_self_approval=True,
        max_attempts=3,
        timeout_minutes=30,
    )
    plan_pol = policies_svc.EffectiveStagePolicy(
        id="pol_p",
        project_id="prj_1",
        stage=SeedStage.PLAN,
        enabled=True,
        agent_id="agt_p",
        requires_approval=True,
        min_approvers=1,
        min_approver_role=ProjectRole.DEVELOPER,
        allow_auto_approve=True,
        allow_self_approval=True,
        max_attempts=3,
        timeout_minutes=30,
    )
    review_pol = policies_svc.EffectiveStagePolicy(
        id="pol_r",
        project_id="prj_1",
        stage=SeedStage.REVIEW,
        enabled=True,
        agent_id="agt_r",
        requires_approval=True,
        min_approvers=1,
        min_approver_role=ProjectRole.MAINTAINER,
        allow_auto_approve=True,
        allow_self_approval=True,
        max_attempts=2,
        timeout_minutes=30,
    )
    merge_pol = policies_svc.EffectiveStagePolicy(
        id="pol_m",
        project_id="prj_1",
        stage=SeedStage.MERGE,
        enabled=True,
        agent_id="agt_m",
        requires_approval=True,
        min_approvers=1,
        min_approver_role=ProjectRole.MAINTAINER,
        allow_auto_approve=False,
        allow_self_approval=True,
        max_attempts=1,
        timeout_minutes=15,
    )

    next_map = {
        SeedStage.IDEATE: SeedStage.PLAN,
        SeedStage.PLAN: SeedStage.EXECUTE,
        SeedStage.EXECUTE: SeedStage.REVIEW,
        SeedStage.REVIEW: SeedStage.MERGE,
        SeedStage.MERGE: None,
    }
    monkeypatch.setattr(
        runs_svc,
        "next_enabled_stage",
        AsyncMock(side_effect=lambda _s, _p, st, **_kw: next_map[st]),
    )
    monkeypatch.setattr(
        runs_svc,
        "build_stage_approval_snapshot",
        AsyncMock(return_value={"title": seed.title}),
    )

    # 1. Ideate succeeds under Supervised + Streamlined -> auto-advances to Plan
    ideate_run = Run(
        id="run_i1",
        seed_id=seed.id,
        stage=SeedStage.IDEATE,
        attempt=1,
        agent_id="agt_i",
        runtime=AgentRuntime.OPENCODE,
        model="default",
        status=RunStatus.SUCCEEDED,
        output={},
    )
    await runs_svc.advance_seed_after_succeeded_run(
        session, seed, ideate_run, ideate_pol, now
    )
    assert seed.stage == SeedStage.PLAN
    assert seed.status == SeedStatus.QUEUED
    added_objs = [c.args[0] for c in session.add.call_args_list]
    assert any(
        isinstance(obj, Approval)
        and obj.stage == SeedStage.IDEATE
        and obj.automatic is True
        and obj.decision == ApprovalDecision.APPROVED
        for obj in added_objs
    )

    # 2. Plan succeeds under Supervised + Streamlined -> pauses at combined Spec & Plan gate!
    plan_run = Run(
        id="run_p1",
        seed_id=seed.id,
        stage=SeedStage.PLAN,
        attempt=1,
        agent_id="agt_p",
        runtime=AgentRuntime.OPENCODE,
        model="default",
        status=RunStatus.SUCCEEDED,
        output={},
    )
    await runs_svc.advance_seed_after_succeeded_run(
        session, seed, plan_run, plan_pol, now
    )
    assert seed.stage == SeedStage.PLAN
    assert str(seed.status) == SeedStatus.AWAITING_APPROVAL.value

    # While paused at Plan gate on Streamlined track, specification IS still editable!
    proj = Project(
        id="prj_1",
        name="Alpha",
        slug="alpha",
        visibility=ProjectVisibility.PUBLIC,
    )
    actor = _user("usr_arch", OrgRole.MEMBER)
    monkeypatch.setattr(seeds_svc, "get_seed", AsyncMock(return_value=seed))
    monkeypatch.setattr(
        seeds_svc,
        "_require_seed_developer",
        AsyncMock(return_value=(proj, ProjectRole.DEVELOPER)),
    )
    monkeypatch.setattr(
        seeds_svc,
        "get_project_member",
        AsyncMock(
            return_value=ProjectMember(
                project_id=proj.id,
                user_id=actor.id,
                role=ProjectRole.DEVELOPER,
                role_preset="product_architect",
                allowed_stages=["ideate", "plan"],
            )
        ),
    )
    await seeds_svc.update_seed(
        session,
        actor,
        seed.id,
        specification="Refined spec at combined Spec & Plan gate",
        plan="Refined plan",
        fields_set={"specification", "plan"},
    )
    assert seed.specification == "Refined spec at combined Spec & Plan gate"

    # Once past Plan (in Execute), specification is locked even on Streamlined track
    seed.stage = SeedStage.EXECUTE
    with pytest.raises(Conflict):
        await seeds_svc.update_seed(
            session,
            _user("usr_admin", OrgRole.ADMIN),
            seed.id,
            specification="Late mutation",
            fields_set={"specification"},
        )

    monkeypatch.setattr(runs_svc, "get_reviewed_commit_heads", AsyncMock(return_value={}))
    # 3. Review succeeds with approved=True under Supervised + Streamlined -> auto-advances to Merge
    seed.stage = SeedStage.REVIEW
    seed.status = SeedStatus.RUNNING
    review_run = Run(
        id="run_r1",
        seed_id=seed.id,
        stage=SeedStage.REVIEW,
        attempt=1,
        agent_id="agt_r",
        runtime=AgentRuntime.OPENCODE,
        model="default",
        status=RunStatus.SUCCEEDED,
        output={"approved": True, "summary_comment": "All checks clean"},
    )
    await runs_svc.advance_seed_after_succeeded_run(
        session, seed, review_run, review_pol, now
    )
    assert seed.stage == SeedStage.MERGE
    assert seed.status == SeedStatus.QUEUED

    # 4. Merge succeeds -> ALWAYS pauses for human Merge approval
    merge_run = Run(
        id="run_m1",
        seed_id=seed.id,
        stage=SeedStage.MERGE,
        attempt=1,
        agent_id="agt_m",
        runtime=AgentRuntime.OPENCODE,
        model="default",
        status=RunStatus.SUCCEEDED,
        output={},
    )
    await runs_svc.advance_seed_after_succeeded_run(
        session, seed, merge_run, merge_pol, now
    )
    assert seed.stage == SeedStage.MERGE
    assert str(seed.status) == SeedStatus.AWAITING_APPROVAL.value


@pytest.mark.asyncio
async def test_scoped_member_approval_and_named_policy_validation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    now = datetime.now(UTC)
    session = MagicMock()
    session.add = MagicMock()
    session.flush = AsyncMock()
    session.commit = AsyncMock()
    session.refresh = AsyncMock()

    proj = Project(
        id="prj_1",
        name="Alpha",
        slug="alpha",
        visibility=ProjectVisibility.PUBLIC,
    )
    seed = Seed(
        id="sed_gate1",
        project_id=proj.id,
        number=2,
        title="Merge gate check",
        stage=SeedStage.REVIEW,
        status=SeedStatus.AWAITING_APPROVAL,
        autonomy=SeedAutonomy.SUPERVISED,
        policy_id="plc_local123456",
        stage_entered_at=now,
        created_at=now,
        updated_at=now,
    )
    review_pol = policies_svc.EffectiveStagePolicy(
        id="pol_rev",
        project_id=proj.id,
        stage=SeedStage.REVIEW,
        enabled=True,
        agent_id="agt_local_rev",
        requires_approval=True,
        min_approvers=1,
        min_approver_role=ProjectRole.MAINTAINER,
        allow_auto_approve=True,
        allow_self_approval=True,
        max_attempts=2,
        timeout_minutes=30,
        policy_id="plc_local123456",
        policy_slug="local",
        policy_name="Local",
    )

    monkeypatch.setattr(seeds_svc, "get_seed", AsyncMock(return_value=seed))
    monkeypatch.setattr(
        seeds_svc,
        "_require_seed_developer",
        AsyncMock(return_value=(proj, ProjectRole.DEVELOPER)),
    )
    monkeypatch.setattr(
        seeds_svc,
        "get_effective_stage_policy",
        AsyncMock(return_value=review_pol),
    )
    monkeypatch.setattr(
        seeds_svc,
        "next_enabled_stage",
        AsyncMock(return_value=SeedStage.MERGE),
    )
    monkeypatch.setattr(
        seeds_svc,
        "build_stage_approval_snapshot",
        AsyncMock(return_value={"title": seed.title, "commit_heads": {}}),
    )
    monkeypatch.setattr(seeds_svc, "read_seed_branch_heads", AsyncMock(return_value={}))

    # Product Designer (allowed_stages=['ideate']) is rejected at Review gate
    designer_user = _user("usr_des", OrgRole.MEMBER)
    monkeypatch.setattr(
        seeds_svc,
        "get_project_member",
        AsyncMock(
            return_value=ProjectMember(
                project_id=proj.id,
                user_id=designer_user.id,
                role=ProjectRole.DEVELOPER,
                role_preset="product_designer",
                allowed_stages=["ideate"],
            )
        ),
    )
    with pytest.raises(Forbidden):
        await seeds_svc.create_approval(
            session, designer_user, seed.id, decision=ApprovalDecision.APPROVED
        )

    # Product Engineer (allowed_stages=['execute','review','merge']) IS authorized at Review gate!
    eng_user = _user("usr_eng", OrgRole.MEMBER)
    monkeypatch.setattr(
        seeds_svc,
        "get_project_member",
        AsyncMock(
            return_value=ProjectMember(
                project_id=proj.id,
                user_id=eng_user.id,
                role=ProjectRole.DEVELOPER,
                role_preset="product_engineer",
                allowed_stages=["execute", "review", "merge"],
            )
        ),
    )
    recorded_approvals: list[Approval] = []

    def _capture_add(obj: object) -> None:
        if isinstance(obj, Approval):
            recorded_approvals.append(obj)

    session.add.side_effect = _capture_add
    session.execute = AsyncMock(
        side_effect=lambda *_a, **_kw: _exec_result(scalars_all=recorded_approvals)
    )
    approval = await seeds_svc.create_approval(
        session, eng_user, seed.id, decision=ApprovalDecision.APPROVED
    )
    assert approval.decision == ApprovalDecision.APPROVED
    assert approval.snapshot.get("gate_scope_authorized") is True
    assert approval.snapshot.get("approver_role_preset") == "product_engineer"
    assert seed.stage == SeedStage.MERGE
    assert seed.status == SeedStatus.QUEUED

    # Named Policy validation rejects unattached policy on project
    local_def = PolicyDefinition(
        id="plc_local123456",
        name="Local",
        slug="local",
        is_org_default=False,
    )
    monkeypatch.setattr(
        policies_svc,
        "resolve_policy_definition",
        AsyncMock(return_value=local_def),
    )
    monkeypatch.setattr(
        policies_svc,
        "_is_live_async_session",
        lambda _s: True,
    )
    monkeypatch.setattr(
        policies_svc,
        "list_project_attached_policies_map",
        AsyncMock(
            return_value={
                proj.id: [
                    {
                        "policy_id": DEFAULT_POLICY_DEFINITION_ID,
                        "policy_slug": "default",
                        "policy_name": "Default",
                        "is_default": True,
                        "position": 0,
                    }
                ]
            }
        ),
    )
    with pytest.raises(Invalid):
        await policies_svc.validate_project_policy_for_seed(
            session, proj.id, "local"
        )


def test_amazon_bedrock_backend_and_routine_artifact_mcp_guard() -> None:
    # 1. Bedrock auth validation: bearer_token, iam_keys, iam_ambient
    fake_bedrock_key = "".join(("AB", "SK", "FakeBedrockBearerKey123456"))
    fake_aws_ak = "".join(("AK", "IA", "IOSFODNN7EXAMPLE"))
    fake_aws_sk = "".join(("wJalrXUtnFEMI/K7MDENG/", "bPxRfiCYEXAMPLEKEY"))
    cleaned_bearer = backends_svc._validate_provider_and_secrets(
        BackendType.INFERENCE,
        "bedrock",
        {"api_key": fake_bedrock_key},
        config={"aws_region": "us-west-2", "bedrock_auth_mode": "bearer_token"},
    )
    assert cleaned_bearer == {"api_key": fake_bedrock_key}

    with pytest.raises(Invalid):
        backends_svc._validate_provider_and_secrets(
            BackendType.INFERENCE,
            "bedrock",
            {"aws_access_key_id": "AK" + "IA123"},
            config={"aws_region": "us-east-1", "bedrock_auth_mode": "iam_keys"},
        )

    cleaned_ambient = backends_svc._validate_provider_and_secrets(
        BackendType.INFERENCE,
        "bedrock",
        {},
        config={"aws_region": "eu-west-1", "bedrock_auth_mode": "iam_ambient"},
    )
    assert cleaned_ambient == {}

    # 2. LiteLLM upstream param construction & pricing enforcement
    bedrock_iam_backend = Backend(
        id="bnd_bedrock1",
        name="Amazon Bedrock",
        type=BackendType.INFERENCE,
        provider="bedrock",
        config={
            "aws_region": "us-west-2",
            "bedrock_auth_mode": "iam_keys",
            "aws_role_arn": "arn:aws:iam::123456789012:role/BedrockInvoke",
        },
        enabled=True,
    )
    params = gateway_svc._upstream_litellm_params(
        bedrock_iam_backend,
        {
            "aws_access_key_id": fake_aws_ak,
            "aws_secret_access_key": fake_aws_sk,
        },
        "bedrock/us.anthropic.claude-sonnet-4-6-v1",
    )
    assert params["model"] == "bedrock/us.anthropic.claude-sonnet-4-6-v1"
    assert params["aws_region_name"] == "us-west-2"
    assert params["aws_role_name"] == "arn:aws:iam::123456789012:role/BedrockInvoke"
    assert params["aws_access_key_id"] == fake_aws_ak
    assert not gateway_svc.is_unpriced_backend(
        bedrock_iam_backend, "us.anthropic.claude-sonnet-4-6-v1"
    )

    # 3. SigV4 deterministic header generation & SDLC profile
    sig_headers = backends_svc._build_aws_sigv4_headers(
        "GET",
        "https://bedrock.us-east-1.amazonaws.com/foundation-models?byOutputModality=TEXT",
        region="us-east-1",
        service="bedrock",
        access_key=fake_aws_ak,
        secret_key=fake_aws_sk,
        now=datetime(2026, 12, 12, 12, 0, 0, tzinfo=UTC),
    )
    assert sig_headers["Authorization"].startswith(
        f"AWS4-HMAC-SHA256 Credential={fake_aws_ak}/20261212/us-east-1/bedrock/aws4_request"
    )
    prefix, display, rt, def_model = backends_svc.resolve_provider_sdlc_profile(
        bedrock_iam_backend
    )
    assert (prefix, display, rt) == ("bedrock", "Bedrock", AgentRuntime.OPENCODE)
    assert def_model == "us.anthropic.claude-sonnet-5-5"

    # 4. Agent MCP read allowlist permits reading routine run artifacts
    assert _AGENT_MCP_READ_ALLOWED_RE.match(
        "/api/v1/routine-runs/rrn_abc123/artifacts"
    )
    assert _AGENT_MCP_READ_ALLOWED_RE.match(
        "/api/v1/routine-runs/rrn_abc123/artifacts/reports/metrics.json"
    )

    # 5. Alembic 0.1.3 retired model migration helper upgrades Nov/Dec 2026 retired slugs
    mig_013 = importlib.import_module(
        "gitseed_core.migrations.versions.e5a1c3f70912_add_policies_tracks_gate_scopes_0_1_3"
    )
    assert mig_013._remap_retired_model_013("claude-sonnet-4-5") == "claude-sonnet-5-5"
    assert mig_013._remap_retired_model_013("anthropic/claude-opus-4-5-20251101") == "anthropic/claude-opus-5-5"
    assert mig_013._remap_retired_model_013("gpt-5") == "gpt-6.2-sol"
    assert mig_013._remap_retired_model_013("gpt-5-mini") == "gpt-6.1-terra"
    assert (
        mig_013._remap_retired_model_013("us.anthropic.claude-3-7-sonnet-20250219-v1:0")
        == "us.anthropic.claude-sonnet-5-5"
    )
    migrated_cfg, changed = mig_013._migrate_backend_models_013(
        {
            "default_model": "claude-sonnet-4-5-20250929",
            "models": [
                {"id": "claude-sonnet-4-5-20250929", "enabled": True, "is_default": True},
                {"id": "claude-opus-4-5", "enabled": True},
            ],
        }
    )
    assert changed is True
    assert migrated_cfg["default_model"] == "claude-sonnet-5-5"
    assert [m["id"] for m in migrated_cfg["models"]] == ["claude-sonnet-5-5", "claude-opus-5-5"]


@pytest.mark.asyncio
async def test_coordinator_in_flight_cancellation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Cancelling an in-flight @coordinator request aborts upstream HTTP call and cleans up."""
    actor = _user("usr_coord")
    session = AsyncMock()
    coord_agent = Agent(
        id="agt_coord",
        name="Coordinator",
        handle="coordinator",
        kind=AgentKind.ASSISTANT,
        runtime=AgentRuntime.OPENCODE,
        model="us.anthropic.claude-sonnet-4-6-v1",
        skills=[],
    )
    backend = Backend(
        id="bnd_bedrock1",
        name="Amazon Bedrock",
        type=BackendType.INFERENCE,
        provider="bedrock",
        config={"aws_region": "us-east-1", "bedrock_auth_mode": "bearer_token"},
        enabled=True,
    )

    monkeypatch.setattr(coordinator_svc.settings, "REDIS_URL", "")
    monkeypatch.setattr(
        coordinator_svc,
        "_resolve_coordinator_agent",
        AsyncMock(return_value=coord_agent),
    )
    monkeypatch.setattr(
        coordinator_svc,
        "_build_workspace_snapshot",
        AsyncMock(return_value=("## Snapshot", "Fallback", None)),
    )
    monkeypatch.setattr(
        coordinator_svc,
        "_resolve_coordinator_model",
        AsyncMock(return_value=(backend, "us.anthropic.claude-sonnet-4-6-v1")),
    )
    monkeypatch.setattr(
        coordinator_svc,
        "sync_backend_to_litellm",
        AsyncMock(return_value=None),
    )

    started_event = asyncio.Event()

    class _SlowAsyncClient:
        def __init__(self, *args: object, **kwargs: object) -> None:
            pass

        async def __aenter__(self) -> _SlowAsyncClient:
            return self

        async def __aexit__(self, *exc: object) -> None:
            return None

        async def post(self, *args: object, **kwargs: object) -> object:
            started_event.set()
            await asyncio.sleep(10.0)
            raise AssertionError("Should have been cancelled before completing")

    monkeypatch.setattr(coordinator_svc.httpx, "AsyncClient", _SlowAsyncClient)

    req = CoordinatorChatRequest(
        messages=[CoordinatorChatMessage(role="user", content="Status check")],
        request_id="req_stop_123",
    )
    chat_task = asyncio.create_task(
        coordinator_svc.chat_with_coordinator(session, actor, req)
    )
    await asyncio.wait_for(started_event.wait(), timeout=2.0)
    assert ("usr_coord", "req_stop_123") in coordinator_svc._ACTIVE_COORDINATOR_TASKS

    cancel_res = await coordinator_svc.cancel_coordinator_requests(
        actor, request_id="req_stop_123"
    )
    assert cancel_res.cancelled == 1

    res = await asyncio.wait_for(chat_task, timeout=2.0)
    assert res.reply == "_Response stopped._"
    assert ("usr_coord", "req_stop_123") not in coordinator_svc._ACTIVE_COORDINATOR_TASKS


@pytest.mark.asyncio
async def test_bedrock_update_backend_validates_config_without_reentering_secrets(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Editing a Bedrock backend's config with secrets=None still validates region and auth mode against stored secrets."""
    admin = _user("usr_admin", org_role=OrgRole.ADMIN)
    session = AsyncMock()
    stored_backend = Backend(
        id="bnd_bedrock_edit",
        name="Amazon Bedrock",
        type=BackendType.INFERENCE,
        provider="bedrock",
        config={"aws_region": "us-east-1", "bedrock_auth_mode": "bearer_token"},
        secrets_encrypted=encrypt_secrets(
            {"api_key": "".join(("AB", "SK", "StoredBedrockBearerKey123456"))}
        ),
        enabled=True,
    )
    monkeypatch.setattr(
        backends_svc, "get_backend", AsyncMock(return_value=stored_backend)
    )
    monkeypatch.setattr(
        backends_svc, "sync_backend_to_litellm", AsyncMock(return_value=None)
    )
    monkeypatch.setattr(
        backends_svc,
        "maybe_auto_provision_sdlc_agents",
        AsyncMock(return_value=None),
    )

    # 1. Invalid region with secrets=None is rejected
    with pytest.raises(Invalid, match="Invalid AWS region"):
        await backends_svc.update_backend(
            session,
            admin,
            stored_backend.id,
            config={"aws_region": "invalid-region", "bedrock_auth_mode": "bearer_token"},
            secrets=None,
        )

    # 2. Switching to iam_keys without stored/provided IAM keys is rejected
    with pytest.raises(Invalid, match="iam_keys"):
        await backends_svc.update_backend(
            session,
            admin,
            stored_backend.id,
            config={"aws_region": "us-west-2", "bedrock_auth_mode": "iam_keys"},
            secrets=None,
        )

    # 3. Updating valid region with secrets=None preserves bearer_token auth and normalizes region
    updated = await backends_svc.update_backend(
        session,
        admin,
        stored_backend.id,
        config={"aws_region": "  US-WEST-2  ", "bedrock_auth_mode": "bearer_token"},
        secrets=None,
    )
    assert updated.config["aws_region"] == "us-west-2"
    assert updated.config["bedrock_auth_mode"] == "bearer_token"


@pytest.mark.asyncio
async def test_delete_policy_definition_blocks_project_and_open_seed_references(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Deleting a Named Policy fails closed when attached to a project or active seed, soft-archives on historical seeds, and hard-deletes when unused."""
    admin = _user("usr_admin", org_role=OrgRole.ADMIN)
    frontier_def = PolicyDefinition(
        id="plc_frontier123",
        name="Frontier",
        slug="frontier",
        is_org_default=False,
    )
    monkeypatch.setattr(
        policies_svc,
        "resolve_policy_definition",
        AsyncMock(return_value=frontier_def),
    )

    core_proj = Project(
        id="prj_core",
        name="Core API",
        slug="core-api",
        visibility=ProjectVisibility.PRIVATE,
    )

    # 1. Blocked when attached to a project
    sess_proj = AsyncMock()
    sess_proj.add = MagicMock()
    sess_proj.execute = AsyncMock(
        side_effect=[
            _exec_result(scalars_all=[core_proj]),
            _exec_result(scalars_all=[]),
            _exec_result(rows_all=[]),
        ]
    )
    with pytest.raises(Conflict, match=r"1 project \(Core API\)"):
        await policies_svc.delete_policy_definition(
            sess_proj, admin, frontier_def.id
        )
    sess_proj.delete.assert_not_called()

    # 2. Blocked when referenced by an open/active seed
    sess_seed = AsyncMock()
    sess_seed.add = MagicMock()
    sess_seed.execute = AsyncMock(
        side_effect=[
            _exec_result(scalars_all=[]),
            _exec_result(scalars_all=[]),
            _exec_result(rows_all=[(12, "core-api")]),
        ]
    )
    with pytest.raises(Conflict, match=r"1 active seed \(core-api#12\)"):
        await policies_svc.delete_policy_definition(
            sess_seed, admin, frontier_def.id
        )
    sess_seed.delete.assert_not_called()

    # 3. Soft-archives when only historical merged/closed seeds reference it
    sess_hist = AsyncMock()
    sess_hist.add = MagicMock()
    sess_hist.execute = AsyncMock(
        side_effect=[
            _exec_result(scalars_all=[]),
            _exec_result(scalars_all=[]),
            _exec_result(rows_all=[]),
        ]
    )
    sess_hist.scalar = AsyncMock(return_value=2)
    await policies_svc.delete_policy_definition(sess_hist, admin, frontier_def.id)
    assert frontier_def.archived_at is not None
    assert frontier_def.archived_by == admin.id
    sess_hist.delete.assert_not_called()
    sess_hist.commit.assert_awaited_once()

    # 4. Hard-deletes when zero projects and zero seeds reference it
    unused_def = PolicyDefinition(
        id="plc_unused123",
        name="Unused",
        slug="unused",
        is_org_default=False,
    )
    monkeypatch.setattr(
        policies_svc,
        "resolve_policy_definition",
        AsyncMock(return_value=unused_def),
    )
    sess_unused = AsyncMock()
    sess_unused.add = MagicMock()
    sess_unused.execute = AsyncMock(
        side_effect=[
            _exec_result(scalars_all=[]),
            _exec_result(scalars_all=[]),
            _exec_result(rows_all=[]),
        ]
    )
    sess_unused.scalar = AsyncMock(return_value=0)
    await policies_svc.delete_policy_definition(sess_unused, admin, unused_def.id)
    sess_unused.delete.assert_awaited_once_with(unused_def)
    sess_unused.commit.assert_awaited_once()




