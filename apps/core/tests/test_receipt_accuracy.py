"""Tests that signed governance receipts attest only to what was actually enforced."""

from __future__ import annotations

import dataclasses
from datetime import timedelta
from decimal import Decimal
from typing import Any
from unittest.mock import AsyncMock

import pytest
from gitseed_common.enums import (
    AgentRuntime,
    ApprovalDecision,
    BackendType,
    OrgRole,
    ProjectRole,
    RunStatus,
    SeedStage,
    SeedStatus,
)
from gitseed_common.schemas.receipt import GovernanceReceiptPayload
from gitseed_core.models.approval import Approval
from gitseed_core.models.backend import Backend
from gitseed_core.models.routine import Routine, RoutineRun
from gitseed_core.services import (
    git_merge,
    git_pr_providers,
    receipts,
    seeds,
)
from test_approval_integrity import BRANCH, REPO, World, remote, world  # noqa: F401

from conftest import (
    _exec_result,
    _make_policy,
    _make_project,
    _make_session,
    _now,
)


@pytest.mark.asyncio
async def test_gate_skip_is_recorded_with_actor_and_auth_not_as_review_approval(
    world: World,  # noqa: F811
) -> None:
    """advance_seed gate skips appear in receipt.gate_skips with actor & auth, never as approvals."""
    head = world.remote.head(BRANCH)
    world.seed.stage = SeedStage.EXECUTE
    world.seed.status = SeedStatus.AWAITING_APPROVAL
    world.add_run(SeedStage.EXECUTE, head)

    admin = world.users["usr_a"]
    admin.org_role = OrgRole.ADMIN
    admin.name = "Alice Maintainer"
    admin.preferred_name = None
    await seeds.advance_seed(
        world.session,
        admin,
        world.seed.id,
        target_stage=SeedStage.MERGE,
        authenticated_with="access_token",
    )
    world.add_run(SeedStage.MERGE, head)

    envelope = await receipts.build_seed_governance_receipt(world.session, world.seed.id)
    rec = envelope["receipt"]
    assert rec["reviewed_commits"] == []
    assert rec["approvals"] == []
    assert len(rec["gate_skips"]) == 1
    skip = rec["gate_skips"][0]
    assert skip["from_stage"] == "execute"
    assert skip["to_stage"] == "merge"
    assert "review" in skip["skipped_stages"]
    assert skip["actor_user_id"] == admin.id
    assert skip["actor_name"] == "Alice Maintainer"
    assert skip["authenticated_with"] == "access_token"

    md = git_pr_providers.format_governance_receipt_comment(envelope)
    assert "Gate skips (manual advance, not Review approval)" in md
    assert "Alice Maintainer via `access_token`" in md
    assert "none yet" in md

    # Automatic merge must also refuse because Review was skipped
    world.allow_automatic_merge()
    world.seed.status = SeedStatus.AWAITING_APPROVAL
    assert not await git_merge.maybe_auto_merge_ready_pr(
        world.session, world.seed, world.project, pr_info=world.pr_info
    )


@pytest.mark.asyncio
async def test_human_review_approval_overrides_rejected_review_and_disabled_review_uses_merge(
    world: World,  # noqa: F811
) -> None:
    """Human Review approval passes Review; disabling Review allows Merge run fallback."""
    head = world.remote.head(BRANCH)
    world.seed.stage = SeedStage.REVIEW
    world.seed.status = SeedStatus.AWAITING_APPROVAL
    review_run = world.add_run(SeedStage.REVIEW, head, approved=False)
    review_run.created_at = _now() - timedelta(minutes=2)

    # Without human approval, advancing to Merge does not pass Review
    admin = world.users["usr_a"]
    admin.org_role = OrgRole.ADMIN
    await seeds.advance_seed(world.session, admin, world.seed.id, target_stage=SeedStage.MERGE)
    world.add_run(SeedStage.MERGE, head)
    env_unapproved = await receipts.build_seed_governance_receipt(world.session, world.seed.id)
    assert env_unapproved["receipt"]["reviewed_commits"] == []

    # With Review disabled in the seed's policy, Merge run's commit is used
    world.disable_review()
    env_disabled = await receipts.build_seed_governance_receipt(world.session, world.seed.id)
    assert env_disabled["receipt"]["reviewed_commits"] == [
        {"repository": REPO, "commit_sha": head, "base_branch": "main"}
    ]

    # Re-enable Review and record a human Review APPROVED approval after the rejected run
    world.stage_policies.pop(SeedStage.REVIEW, None)
    human_review = Approval(
        id="apr_rev_human",
        seed_id=world.seed.id,
        stage=SeedStage.REVIEW,
        snapshot={"commit_heads": {REPO: head}, "authenticated_with": "web_session"},
        decision=ApprovalDecision.APPROVED,
        automatic=False,
        decided_by=world.users["usr_b"].id,
        approver_role=ProjectRole.MAINTAINER,
        created_at=_now(),
    )
    world.rows.setdefault(Approval, []).append(human_review)
    env_human = await receipts.build_seed_governance_receipt(world.session, world.seed.id)
    assert env_human["receipt"]["reviewed_commits"] == [
        {"repository": REPO, "commit_sha": head, "base_branch": "main"}
    ]


@pytest.mark.asyncio
async def test_differing_review_and_merge_policies_and_current_cycle_approval_snapshots(
    world: World,  # noqa: F811
) -> None:
    """Receipt policy.stages captures each stage accurately; CHANGES_REQUESTED resets prior approval snapshots."""
    review_pol = dataclasses.replace(
        _make_policy(SeedStage.REVIEW, world.project.id),
        policy_name="Frontier Strict",
        requires_approval=True,
        min_approvers=1,
        min_approver_role=ProjectRole.DEVELOPER,
        allow_self_approval=True,
    )
    merge_pol = dataclasses.replace(
        _make_policy(SeedStage.MERGE, world.project.id),
        policy_name="Frontier Strict",
        requires_approval=True,
        min_approvers=2,
        min_approver_role=ProjectRole.MAINTAINER,
        allow_self_approval=False,
    )
    world.stage_policies[SeedStage.REVIEW] = review_pol
    world.stage_policies[SeedStage.MERGE] = merge_pol

    t0 = _now() - timedelta(minutes=10)
    # Earlier cycle Review approval with stale policy (min_approvers=3), followed by CHANGES_REQUESTED
    old_app = Approval(
        id="apr_old",
        seed_id=world.seed.id,
        stage=SeedStage.REVIEW,
        snapshot={
            "policy_snapshot": {
                "stage": "review",
                "policy_name": "Old Policy",
                "enabled": True,
                "requires_approval": True,
                "min_approvers": 3,
                "min_approver_role": "maintainer",
                "prevent_self_approval": True,
            }
        },
        decision=ApprovalDecision.APPROVED,
        automatic=False,
        decided_by=world.users["usr_a"].id,
        created_at=t0,
    )
    reset_app = Approval(
        id="apr_reset",
        seed_id=world.seed.id,
        stage=SeedStage.REVIEW,
        snapshot={},
        decision=ApprovalDecision.CHANGES_REQUESTED,
        automatic=False,
        decided_by=world.users["usr_a"].id,
        created_at=t0 + timedelta(minutes=2),
    )
    world.rows[Approval] = [old_app, reset_app]

    rev_run = world.add_run(SeedStage.REVIEW, world.remote.head(BRANCH))
    rev_run.created_at = t0 + timedelta(minutes=4)
    rev_run.output["_broker"]["policy_snapshot"] = {
        "stage": "review",
        "policy_name": "Frontier Strict",
        "enabled": True,
        "requires_approval": True,
        "min_approvers": 1,
        "min_approver_role": "developer",
        "prevent_self_approval": False,
    }

    envelope = await receipts.build_seed_governance_receipt(world.session, world.seed.id)
    pol = envelope["receipt"]["policy"]
    assert pol["name"] == "Frontier Strict"
    # Top-level fields come from Merge, NOT from the last run (Review)
    assert pol["min_approver_role"] == "maintainer"
    assert pol["prevent_self_approval"] is True

    stages = {s["stage"]: s for s in pol["stages"]}
    # Old cycle approval snapshot was cleared by CHANGES_REQUESTED, so Review uses the new run snapshot
    assert stages["review"]["min_approvers"] == 1
    assert stages["review"]["min_approver_role"] == "developer"
    assert stages["review"]["prevent_self_approval"] is False
    # Merge reflects Merge policy
    assert stages["merge"]["min_approvers"] == 2
    assert stages["merge"]["min_approver_role"] == "maintainer"
    assert stages["merge"]["prevent_self_approval"] is True

    md = git_pr_providers.format_governance_receipt_comment(envelope)
    assert "`Frontier Strict`" in md
    assert "merge min approvers `2`" in md
    assert "merge min role `maintainer`" in md


@pytest.mark.asyncio
async def test_spend_enforcement_ollama_mixed_disabled_unknown_and_unstarted(
    world: World,  # noqa: F811
) -> None:
    """Receipts handle unpriced Ollama, mixed spend, disabled/unknown backends, and unstarted runs."""
    enforced_backend = Backend(
        id="bnd_anthropic",
        name="Anthropic",
        type=BackendType.INFERENCE,
        provider="anthropic",
        enabled=True,
    )
    disabled_ollama = Backend(
        id="bnd_ollama",
        name="Local Ollama",
        type=BackendType.INFERENCE,
        provider="ollama",
        enabled=False,  # Disabled after the run!
    )
    world.rows[Backend] = [enforced_backend, disabled_ollama]

    # 1. Ollama-only run on a disabled backend + an unstarted queued run
    ollama_run = world.add_run(SeedStage.EXECUTE, world.remote.head(BRANCH))
    ollama_run.started_at = _now()
    ollama_run.output["models_backend_id"] = disabled_ollama.id

    queued_run = world.add_run(SeedStage.MERGE, "")
    queued_run.status = RunStatus.QUEUED
    queued_run.started_at = None
    queued_run.output["models_backend_id"] = "bnd_deleted"

    env_ollama = await receipts.build_seed_governance_receipt(world.session, world.seed.id)
    runs_by_id = {r["id"]: r for r in env_ollama["receipt"]["runs"]}
    assert runs_by_id[ollama_run.id]["cost_enforcement"] == "unpriced"
    # Deleted/missing backend without saved cost_enforcement is labeled estimated, never enforced
    assert runs_by_id[queued_run.id]["cost_enforcement"] == "estimated"
    # Unstarted queued run is excluded from headline -> headline says unpriced, not enforced/estimated
    md_ollama = git_pr_providers.format_governance_receipt_comment(env_ollama)
    assert "(**unpriced**)" in md_ollama

    # 2. Add an enforced started run -> mixed headline
    cloud_run = world.add_run(SeedStage.REVIEW, world.remote.head(BRANCH))
    cloud_run.started_at = _now()
    cloud_run.output["models_backend_id"] = enforced_backend.id
    env_mixed = await receipts.build_seed_governance_receipt(world.session, world.seed.id)
    assert "(**mixed**)" in git_pr_providers.format_governance_receipt_comment(env_mixed)

    # 3. Unknown backend on a started run -> estimated (never falls back to oldest enabled backend)
    unknown_run = world.add_run(SeedStage.PLAN, "")
    unknown_run.started_at = _now()
    unknown_run.output["models_backend_id"] = "bnd_missing"
    env_unknown = await receipts.build_seed_governance_receipt(world.session, world.seed.id)
    unknown_by_id = {r["id"]: r for r in env_unknown["receipt"]["runs"]}
    assert unknown_by_id[unknown_run.id]["cost_enforcement"] == "estimated"
    assert "(**estimated**)" in git_pr_providers.format_governance_receipt_comment(env_unknown)


@pytest.mark.asyncio
async def test_routine_receipt_uses_disabled_backend_and_estimates_missing_backend() -> None:
    """Routine receipts must also look up disabled backends and estimate missing ones."""
    project = _make_project("prj_rtn")
    routine = Routine(
        id="rtn_1",
        project_id=project.id,
        name="Nightly Audit",
        slug="nightly-audit",
        agent_id="agt_1",
        prompt="Audit repository",
    )
    disabled_ollama = Backend(
        id="bnd_ollama_off",
        name="Ollama",
        type=BackendType.INFERENCE,
        provider="ollama",
        enabled=False,
    )
    enabled_cloud = Backend(
        id="bnd_cloud_on",
        name="Anthropic",
        type=BackendType.INFERENCE,
        provider="anthropic",
        enabled=True,
    )
    rr_ollama = RoutineRun(
        id="rrn_1",
        routine_id=routine.id,
        project_id=project.id,
        agent_id="agt_1",
        runtime=AgentRuntime.OPENCODE,
        model="llama3",
        cost=Decimal("0"),
        output={"models_backend_id": disabled_ollama.id},
    )
    rr_missing = RoutineRun(
        id="rrn_2",
        routine_id=routine.id,
        project_id=project.id,
        agent_id="agt_1",
        runtime=AgentRuntime.OPENCODE,
        model="claude",
        cost=Decimal("0.10"),
        output={"models_backend_id": "bnd_gone"},
    )

    for rr, expected in ((rr_ollama, "unpriced"), (rr_missing, "estimated")):
        session = _make_session()
        session.get = AsyncMock(
            side_effect=lambda m, oid, _rr=rr: (
                _rr if m is RoutineRun else (routine if m is Routine else project)
            )
        )
        session.execute = AsyncMock(
            return_value=_exec_result(scalars_all=[enabled_cloud, disabled_ollama])
        )
        env = await receipts.build_routine_run_governance_receipt(session, rr.id)
        assert env["receipt"]["run"]["cost_enforcement"] == expected


@pytest.mark.asyncio
async def test_approval_auth_provenance_and_no_email_fallback(
    world: World,  # noqa: F811
) -> None:
    """Approvals record web_session vs access_token, and approver_name never falls back to email."""
    user_web = world.users["usr_a"]
    user_web.name = ""
    user_web.preferred_name = None
    user_web.email = "secret-alice@corp.example"

    user_pat = world.users["usr_b"]
    user_pat.name = "Bob Token"
    user_pat.preferred_name = None
    user_pat.email = "bob@corp.example"

    await seeds.create_approval(
        world.session,
        user_web,
        world.seed.id,
        decision=ApprovalDecision.APPROVED,
        authenticated_with="web_session",
    )
    await seeds.create_approval(
        world.session,
        user_pat,
        world.seed.id,
        decision=ApprovalDecision.APPROVED,
        authenticated_with="access_token",
    )

    envelope = await receipts.build_seed_governance_receipt(world.session, world.seed.id)
    approvals = envelope["receipt"]["approvals"]
    assert len(approvals) == 2
    by_uid = {a["approver_user_id"]: a for a in approvals}

    assert by_uid[user_web.id]["authenticated_with"] == "web_session"
    assert by_uid[user_web.id]["approver_name"] == user_web.id
    assert "secret-alice@corp.example" not in str(envelope)

    assert by_uid[user_pat.id]["authenticated_with"] == "access_token"
    assert by_uid[user_pat.id]["approver_name"] == "Bob Token"


def test_legacy_013_receipt_still_verifies_and_validates() -> None:
    """A 0.1.3-shaped receipt (without new optional 0.1.4 fields) still verifies cleanly."""
    legacy_payload: dict[str, Any] = {
        "schema_version": "gitseed.receipt.v1",
        "seed": {
            "id": "sed_013",
            "number": 42,
            "title": "Legacy 0.1.3 seed",
            "project_id": "prj_1",
            "project_slug": "alpha",
            "status": "merged",
            "stage": "merge",
            "branch_name": "gitseed/alpha/seed-42",
            "pr_url": "https://github.com/acme/alpha/pull/42",
        },
        "policy": {
            "autonomy": "supervised",
            "min_approver_role": "maintainer",
            "prevent_self_approval": True,
            "blocked_paths": [".github/workflows/**"],
        },
        "runs": [
            {
                "id": "run_1",
                "stage": "execute",
                "runtime": "opencode",
                "model": "claude-sonnet",
                "status": "succeeded",
                "cost_usd": "0.12",
                "cost_enforcement": "enforced",
                "input_tokens": 1000,
                "output_tokens": 500,
                "started_at": "2026-12-12T10:00:00+00:00",
                "completed_at": "2026-12-12T10:01:00+00:00",
                "trusted": None,
            }
        ],
        "approvals": [
            {
                "id": "apr_1",
                "stage": "merge",
                "status": "approved",
                "approver_user_id": "usr_1",
                "approver_name": "Alice",
                "comment": "LGTM",
                "decided_at": "2026-12-12T10:05:00+00:00",
            }
        ],
        "generated_at": "2026-12-12T10:06:00+00:00",
    }
    envelope = receipts.sign_governance_receipt(legacy_payload)
    pub_pem = receipts.get_receipt_signing_public_key_info()["public_key_pem"]
    assert receipts.verify_governance_receipt(envelope, pub_pem)
    parsed = GovernanceReceiptPayload.model_validate(envelope["receipt"])
    assert parsed.policy.name is None
    assert parsed.policy.stages is None
    assert parsed.gate_skips is None
    assert parsed.reviewed_commits is None
    assert parsed.approvals[0].authenticated_with is None


@pytest.mark.asyncio
async def test_review_gate_skip_human_changes_requested_and_session_push_invalidate_reviewed_commits(
    world: World,  # noqa: F811
) -> None:
    """Manual Review gate skips, human CHANGES_REQUESTED, and live-session pushes clear reviewed_commits."""
    from gitseed_common.enums import ActivityType, ActorType
    from gitseed_core.models.activity import Activity

    head = world.remote.head(BRANCH)
    admin = world.users["usr_a"]
    admin.org_role = OrgRole.ADMIN

    # 1. Passing AI Review run followed by manual advance_seed skipping the human Review gate
    world.seed.stage = SeedStage.REVIEW
    world.seed.status = SeedStatus.AWAITING_APPROVAL
    rev_run = world.add_run(SeedStage.REVIEW, head, approved=True)
    rev_run.created_at = _now() - timedelta(minutes=5)
    await seeds.advance_seed(world.session, admin, world.seed.id, target_stage=SeedStage.MERGE)
    env_skipped = await receipts.build_seed_governance_receipt(world.session, world.seed.id)
    assert env_skipped["receipt"]["reviewed_commits"] == []

    # 2. Human Review approval followed later by human CHANGES_REQUESTED revokes Review
    world.rows.setdefault(Activity, []).clear()
    t0 = _now() - timedelta(minutes=3)
    world.rows[Approval] = [
        Approval(
            id="apr_rev_ok",
            seed_id=world.seed.id,
            stage=SeedStage.REVIEW,
            snapshot={"commit_heads": {REPO: head}},
            decision=ApprovalDecision.APPROVED,
            automatic=False,
            decided_by=world.users["usr_b"].id,
            approver_role=ProjectRole.MAINTAINER,
            created_at=t0,
        ),
        Approval(
            id="apr_rev_changes",
            seed_id=world.seed.id,
            stage=SeedStage.REVIEW,
            snapshot={},
            decision=ApprovalDecision.CHANGES_REQUESTED,
            automatic=False,
            decided_by=admin.id,
            approver_role=ProjectRole.MAINTAINER,
            created_at=t0 + timedelta(minutes=1),
        ),
    ]
    env_revoked = await receipts.build_seed_governance_receipt(world.session, world.seed.id)
    assert env_revoked["receipt"]["reviewed_commits"] == []

    # 3. Passing AI Review run invalidated by a subsequent live-session code_edited push
    world.rows[Approval] = []
    rev_run.created_at = _now() - timedelta(minutes=2)
    world.rows.setdefault(Activity, []).append(
        Activity(
            id=99,
            type=ActivityType.STAGE_CHANGED,
            actor_type=ActorType.USER,
            actor_id=admin.id,
            project_id=world.project.id,
            seed_id=world.seed.id,
            data={"from": "merge", "to": "review", "reason": "code_edited", "commit_sha": head},
            occurred_at=_now() - timedelta(minutes=1),
        )
    )
    env_edited = await receipts.build_seed_governance_receipt(world.session, world.seed.id)
    assert env_edited["receipt"]["reviewed_commits"] == []
