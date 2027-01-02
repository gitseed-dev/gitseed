"""Regression tests for v0.1.5 Core, SSE, and Kubernetes/Helm hardening."""

from __future__ import annotations

import asyncio
import io
import json
from collections.abc import AsyncIterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import AsyncMock

import httpx
import pytest
from gitseed_common.enums import (
    ActivityType,
    ActorType,
    BackendType,
    OrgRole,
    ProjectRole,
    RunStatus,
    SeedStage,
    SeedStatus,
    UserStatus,
)
from gitseed_core.api.v1 import events as events_api
from gitseed_core.config import settings
from gitseed_core.models.backend import Backend
from gitseed_core.services import activity, compute_runtime, runs, sandboxes, seeds
from gitseed_core.services import events as events_svc
from gitseed_core.services.errors import Invalid
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from conftest import (
    _exec_result,
    _make_project,
    _make_run,
    _make_sandbox,
    _make_seed,
    _make_session,
    _make_user,
    _now,
)


def _init_sqlite_seed_and_activity_tables() -> Any:
    engine = create_engine("sqlite:///:memory:")
    with engine.begin() as conn:
        conn.connection.create_function("now", 0, lambda: "2027-01-01T00:00:00+00:00")
        conn.execute(
            text(
                "CREATE TABLE seed ("
                "id TEXT PRIMARY KEY, project_id TEXT NOT NULL, number INTEGER NOT NULL, "
                "title TEXT NOT NULL, description TEXT NOT NULL, specification TEXT NOT NULL, "
                "acceptance_criteria TEXT NOT NULL, plan TEXT, tags TEXT NOT NULL, "
                "stage TEXT NOT NULL, status TEXT NOT NULL, autonomy TEXT NOT NULL, "
                "workflow_track TEXT NOT NULL, policy_id TEXT, stage_entered_at DATETIME, "
                "blocked_reason TEXT, budget_cap NUMERIC, spent NUMERIC NOT NULL, "
                "checkpoint_approved_through NUMERIC NOT NULL, merged_at DATETIME, "
                "closed_at DATETIME, closed_by TEXT, created_at DATETIME, "
                "created_by TEXT, updated_at DATETIME)"
            )
        )
        conn.execute(
            text(
                "CREATE TABLE activity ("
                "id INTEGER PRIMARY KEY AUTOINCREMENT, occurred_at DATETIME NOT NULL, "
                "project_id TEXT, seed_id TEXT, actor_type TEXT NOT NULL, "
                "actor_id TEXT, type TEXT NOT NULL, data TEXT NOT NULL)"
            )
        )
    return engine


@pytest.mark.asyncio
async def test_reconcile_and_resume_clear_blocked_reason_and_before_flush_enforces_invariant() -> None:
    """Leaving `awaiting_approval`/`blocked` clears `seed.blocked_reason` in service paths and `before_flush`."""
    now = _now()
    project = _make_project("prj_015_blk")

    # 1. `_reconcile_seed_after_non_succeeded_run` -> QUEUED (e.g. `cancel_run`) clears `blocked_reason`
    seed_cancel = _make_seed("sed_015_cancel", project.id)
    seed_cancel.stage = SeedStage.MERGE
    seed_cancel.status = SeedStatus.AWAITING_APPROVAL
    seed_cancel.blocked_reason = (
        "Existing Merge approval does not cover the current branch commit; re-approve to merge."
    )
    run_cancel = _make_run("run_015_cancel", seed_cancel.id)
    run_cancel.stage = SeedStage.MERGE
    session = _make_session()
    session.execute.return_value = _exec_result(scalars_all=[])

    await runs._reconcile_seed_after_non_succeeded_run(
        session,
        seed_cancel,
        run_cancel,
        now,
        fallback_status=SeedStatus.QUEUED,
    )
    assert seed_cancel.status == SeedStatus.QUEUED
    assert seed_cancel.blocked_reason is None

    # 2. `_reconcile_seed_after_non_succeeded_run` -> RUNNING (active sibling run) clears `blocked_reason`
    seed_sib = _make_seed("sed_015_sib", project.id)
    seed_sib.stage = SeedStage.REVIEW
    seed_sib.status = SeedStatus.AWAITING_APPROVAL
    seed_sib.blocked_reason = "Waiting for review gate"
    run_cancelled = _make_run("run_015_sib_1", seed_sib.id)
    run_cancelled.stage = SeedStage.REVIEW
    active_sibling = _make_run("run_015_sib_2", seed_sib.id)
    active_sibling.stage = SeedStage.REVIEW
    active_sibling.status = RunStatus.RUNNING
    session_sib = _make_session()
    session_sib.execute.return_value = _exec_result(scalars_all=[active_sibling])

    await runs._reconcile_seed_after_non_succeeded_run(
        session_sib,
        seed_sib,
        run_cancelled,
        now,
        fallback_status=SeedStatus.QUEUED,
    )
    assert seed_sib.status == SeedStatus.RUNNING
    assert seed_sib.blocked_reason is None

    # 3. SQLAlchemy `before_flush` listener clears stale `blocked_reason` on real ORM sessions
    sync_engine = _init_sqlite_seed_and_activity_tables()
    with Session(sync_engine) as orm_sess:
        db_seed = _make_seed("sed_015_orm", project.id)
        db_seed.status = SeedStatus.AWAITING_APPROVAL
        db_seed.blocked_reason = "CI check pending"
        orm_sess.add(db_seed)
        orm_sess.commit()
        assert db_seed.blocked_reason == "CI check pending"

        # Transitioning out of awaiting_approval without manually clearing blocked_reason
        # is normalized automatically during flush.
        db_seed.status = SeedStatus.RUNNING
        orm_sess.commit()
        assert db_seed.blocked_reason is None


@pytest.mark.asyncio
async def test_activity_record_flushes_sse_only_after_commit_and_discards_on_rollback() -> None:
    """`activity.record` buffers SSE fanout until `Session.commit()` and drops events on `rollback()`."""
    sync_engine = _init_sqlite_seed_and_activity_tables()

    queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=32)
    events_svc._subscribers.add(queue)
    try:
        # 1. Rolled-back transaction must NOT emit phantom SSE events
        with Session(sync_engine) as sess_rb:
            activity.record(
                sess_rb,  # type: ignore[arg-type]
                type=ActivityType.MEMBER_REMOVED,
                actor_type=ActorType.USER,
                actor_id="usr_admin",
                project_id="prj_secret",
                data={"user_id": "usr_removed"},
            )
            assert queue.empty(), "SSE event must not be emitted before commit"
            sess_rb.rollback()
            assert queue.empty(), "Rolled-back transaction must discard queued SSE events"

        # 2. Committed transaction flushes SSE event right after commit
        with Session(sync_engine) as sess_ok:
            activity.record(
                sess_ok,  # type: ignore[arg-type]
                type=ActivityType.MEMBER_REMOVED,
                actor_type=ActorType.USER,
                actor_id="usr_admin",
                project_id="prj_secret",
                data={"user_id": "usr_removed"},
            )
            assert queue.empty(), "SSE event must remain buffered until commit completes"
            sess_ok.commit()

        assert not queue.empty(), "Committed transaction must flush buffered SSE event"
        emitted = queue.get_nowait()
        assert emitted["type"] == str(ActivityType.MEMBER_REMOVED)
        assert emitted["project_id"] == "prj_secret"
    finally:
        events_svc._subscribers.discard(queue)


@pytest.mark.asyncio
async def test_sse_token_key_rotation_and_revoked_project_stream_closes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`verify_sse_stream_token` honors `GITSEED_SECRET_PREVIOUS_KEYS`, and project-scoped SSE closes on revocation."""
    old_key = "old-secret-key-for-015-rotation-test-32chars"
    new_key = "new-secret-key-for-015-rotation-test-32chars"
    monkeypatch.setattr(settings, "GITSEED_SECRET_KEY", old_key)
    monkeypatch.setattr(settings, "GITSEED_SECRET_PREVIOUS_KEYS", "")
    tok = events_api.create_sse_stream_token("usr_rot_1")
    assert events_api.verify_sse_stream_token(tok) == "usr_rot_1"

    monkeypatch.setattr(settings, "GITSEED_SECRET_KEY", new_key)
    assert events_api.verify_sse_stream_token(tok) is None

    monkeypatch.setattr(settings, "GITSEED_SECRET_PREVIOUS_KEYS", old_key)
    assert events_api.verify_sse_stream_token(tok) == "usr_rot_1"

    # Project-scoped SSE stream (`?project_id=prj_revoked`) closes immediately when access is revoked
    member = _make_user("usr_member_sse", org_role=OrgRole.MEMBER, status=UserStatus.ACTIVE)

    class _FakeFactoryCtx:
        async def __aenter__(self) -> Any:
            s = _make_session()
            s.get = AsyncMock(return_value=member)
            return s

        async def __aexit__(self, *args: Any) -> None:
            return None

    visibility_calls = 0

    async def _fake_visible_projects(_db: Any, _user: Any) -> set[str]:
        nonlocal visibility_calls
        visibility_calls += 1
        return {"prj_revoked"} if visibility_calls == 1 else set()

    monkeypatch.setattr(events_api, "async_session_factory", lambda: _FakeFactoryCtx())
    monkeypatch.setattr(events_api, "_resolve_user_visible_project_ids", _fake_visible_projects)

    req = SimpleNamespace(
        headers={},
        cookies={},
        is_disconnected=AsyncMock(return_value=False),
    )
    monkeypatch.setattr(
        events_api,
        "_authenticate_sse_request",
        AsyncMock(return_value=member),
    )

    resp = await events_api.stream_events(
        request=req,  # type: ignore[arg-type]
        session=_make_session(),
        project_id="prj_revoked",
        seed_id=None,
        token=tok,
        bearer=None,
        session_cookie=None,
        max_events=None,
        heartbeat_seconds=15.0,
    )
    body_iter = cast(AsyncIterator[str | bytes], resp.body_iterator.__aiter__())
    first_chunk = await body_iter.__anext__()
    assert "stream.connected" in str(first_chunk)

    async def _next_chunk() -> str | bytes:
        return await body_iter.__anext__()

    next_chunk_task: asyncio.Task[str | bytes] = asyncio.create_task(_next_chunk())
    await asyncio.sleep(0.02)

    # Emit member.removed -> stream refreshes visibility, sees prj_revoked is gone, and terminates!
    events_svc.emit_from_sync(
        type=str(ActivityType.MEMBER_REMOVED),
        actor_type="user",
        actor_id="usr_admin",
        project_id="prj_revoked",
        data={"user_id": member.id},
    )
    with pytest.raises(StopAsyncIteration):
        await asyncio.wait_for(next_chunk_task, timeout=2.0)

    # Demoting an Org Admin via `user.updated` also immediately closes an unauthorized `?project_id=...` stream
    admin_initial = _make_user("usr_admin_demote", org_role=OrgRole.ADMIN, status=UserStatus.ACTIVE)
    admin_demoted = _make_user("usr_admin_demote", org_role=OrgRole.MEMBER, status=UserStatus.ACTIVE)

    class _DemotedFactoryCtx:
        async def __aenter__(self) -> Any:
            s = _make_session()
            s.get = AsyncMock(return_value=admin_demoted)
            return s

        async def __aexit__(self, *args: Any) -> None:
            return None

    monkeypatch.setattr(events_api, "async_session_factory", lambda: _DemotedFactoryCtx())
    monkeypatch.setattr(events_api, "_authenticate_sse_request", AsyncMock(return_value=admin_initial))
    monkeypatch.setattr(
        events_api, "_resolve_user_visible_project_ids", AsyncMock(return_value=set())
    )

    resp_admin = await events_api.stream_events(
        request=req,  # type: ignore[arg-type]
        session=_make_session(),
        project_id="prj_private_only",
        seed_id=None,
        token=tok,
        bearer=None,
        session_cookie=None,
        max_events=None,
        heartbeat_seconds=15.0,
    )
    admin_iter = cast(AsyncIterator[str | bytes], resp_admin.body_iterator.__aiter__())
    assert "stream.connected" in str(await admin_iter.__anext__())

    async def _next_admin_chunk() -> str | bytes:
        return await admin_iter.__anext__()

    admin_task: asyncio.Task[str | bytes] = asyncio.create_task(_next_admin_chunk())
    await asyncio.sleep(0.02)
    events_svc.emit_from_sync(
        type="user.updated",
        actor_type="user",
        actor_id="usr_superadmin",
        project_id=None,
        data={"user_id": admin_initial.id, "org_role": "member"},
    )
    with pytest.raises(StopAsyncIteration):
        await asyncio.wait_for(admin_task, timeout=2.0)


@pytest.mark.asyncio
async def test_k8s_dns_scoping_fsgroup_root_sandbox_guard_and_helm_templates(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify K8s port-53 kube-system scoping, fsGroup=1000, root sandbox guard, and Helm templates."""
    # 1. Default K8s egress NetworkPolicy scopes port 53 to kube-system
    np = compute_runtime._build_k8s_default_egress_network_policy("gitseed-runners", "gitseed")
    dns_rule = np["spec"]["egress"][0]
    assert dns_rule["ports"] == [
        {"protocol": "UDP", "port": 53},
        {"protocol": "TCP", "port": 53},
    ]
    assert dns_rule["to"] == [
        {
            "namespaceSelector": {
                "matchLabels": {"kubernetes.io/metadata.name": "kube-system"}
            }
        }
    ]

    # 2. Spawned K8s Runner Job and Sandbox Pod include fsGroup: 1000
    posted_manifests: list[dict[str, Any]] = []

    def _k8s_handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(200, json={"status": {"phase": "Running"}})
        if request.method == "DELETE":
            return httpx.Response(200, json={})
        if request.method in ("POST", "PUT"):
            body = json.loads(request.content.decode("utf-8"))
            if body.get("kind") in ("Job", "Pod"):
                posted_manifests.append(body)
            return httpx.Response(201, json=body)
        return httpx.Response(500)

    k8s_backend = Backend(
        id="bnd_k8s_015",
        name="K8s",
        type=BackendType.COMPUTE,
        provider="kubernetes",
        endpoint="https://k8s.local",
        config={"namespace": "gitseed-runners", "sandbox_namespace": "gitseed-sandboxes"},
    )
    monkeypatch.setattr(
        compute_runtime,
        "_k8s_client_for_backend",
        lambda _b: (
            httpx.AsyncClient(transport=httpx.MockTransport(_k8s_handler)),
            "https://k8s.local",
            "gitseed-runners",
        ),
    )

    project = _make_project("prj_k8s_015")
    seed = _make_seed("sed_k8s_015", project.id)
    run = _make_run("run_k8s_015", seed.id)
    await compute_runtime._spawn_k8s_runner_job(
        backend=k8s_backend,
        run=run,
        seed=seed,
        project=project,
        run_token="gsr_unused",
        image="ghcr.io/gitseed-dev/runner:0.1.4",
        cpus=1.0,
        memory_mb=1024,
        env_map={},
    )
    await compute_runtime.spawn_k8s_pod(
        backend=k8s_backend,
        pod_name="sbx-015",
        image="ghcr.io/gitseed-dev/runner:0.1.4",
        command=["sh", "-c", "true"],
        wait_running_seconds=0.1,
    )
    job_sec = posted_manifests[0]["spec"]["template"]["spec"]["securityContext"]
    pod_sec = posted_manifests[1]["spec"]["securityContext"]
    assert job_sec["fsGroup"] == 1000
    assert pod_sec["fsGroup"] == 1000

    # 3. Root sandboxes are rejected on Kubernetes restricted namespaces unless allow_root_sandboxes=True
    root_sbx = _make_sandbox()
    root_sbx.as_root = True
    with pytest.raises(Invalid, match="allow_root_sandboxes"):
        await sandboxes._start_sandbox_pod(
            session=_make_session(),
            compute_backend=k8s_backend,
            sandbox=root_sbx,
            project_slug="alpha",
            container_name="sbx-root-blocked",
            cpus=1.0,
            memory_mb=1024,
            full_script="id",
            wrapped_buf=io.BytesIO(b""),
            sbx_env_map={},
        )

    # 4. Helm templates include scheduler Recreate strategy and port-53 kube-system to: selector
    repo_root = Path(__file__).resolve().parents[3]
    sched_tpl = (
        repo_root / "charts" / "gitseed" / "templates" / "deployment-scheduler.yaml"
    ).read_text(encoding="utf-8")
    assert "strategy:\n    type: Recreate" in sched_tpl

    np_tpl = (
        repo_root / "charts" / "gitseed" / "templates" / "networkpolicy.yaml"
    ).read_text(encoding="utf-8")
    assert np_tpl.count("kubernetes.io/metadata.name: kube-system") == 2

    # 5. `seeds.resume_seed` clears stale `blocked_reason`
    stopped_seed = _make_seed("sed_015_resume", project.id)
    stopped_seed.status = SeedStatus.STOPPED
    stopped_seed.blocked_reason = "Stale reason"
    admin = _make_user("usr_admin_resume", org_role=OrgRole.ADMIN)
    res_session = _make_session()
    monkeypatch.setattr(seeds, "get_seed", AsyncMock(return_value=stopped_seed))
    monkeypatch.setattr(
        seeds,
        "_require_seed_developer",
        AsyncMock(return_value=(project, ProjectRole.MAINTAINER)),
    )
    monkeypatch.setattr(seeds, "get_project_member", AsyncMock(return_value=None))
    resumed = await seeds.resume_seed(res_session, admin, stopped_seed.id)
    assert resumed.status == SeedStatus.QUEUED
    assert resumed.blocked_reason is None


@pytest.mark.asyncio
async def test_multi_repo_pr_status_aggregation_and_external_merge_guard(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`check_seed_pull_request_status` aggregates across all touched repos instead of short-circuiting on Repo 1."""
    from gitseed_core.models.project import ProjectRepository
    from gitseed_core.services import git_merge

    project = _make_project("prj_multi_pr")
    seed = _make_seed("sed_multi_pr", project.id)
    seed.stage = SeedStage.MERGE
    seed.status = SeedStatus.AWAITING_APPROVAL

    repo1 = ProjectRepository(
        id=1,
        project_id=project.id,
        backend_id="bnd_gh",
        full_name="acme/frontend",
        default_branch="main",
        is_primary=True,
    )
    repo2 = ProjectRepository(
        id=2,
        project_id=project.id,
        backend_id="bnd_gh",
        full_name="acme/backend",
        default_branch="main",
        is_primary=False,
    )
    gh_backend = Backend(
        id="bnd_gh",
        name="GitHub",
        type=BackendType.GIT,
        provider="github",
        enabled=True,
    )

    session = _make_session()
    session.get = AsyncMock(
        side_effect=lambda model, ident: project if ident == project.id else gh_backend
    )
    monkeypatch.setattr(
        git_merge, "list_project_repositories", AsyncMock(return_value=[repo1, repo2])
    )
    monkeypatch.setattr(git_merge, "decrypt_secrets", lambda _enc: {"token": "ghp_tok"})
    monkeypatch.setattr(
        git_merge, "resolve_git_backend_token", AsyncMock(return_value="ghp_tok")
    )

    # Case 1: Repo 1 PR is green/ready, Repo 2 PR has failing CI -> aggregate is NOT ready_to_merge
    pr_states: dict[str, dict[str, Any] | None] = {
        "acme/frontend": {
            "pull_request_url": "https://github.com/acme/frontend/pull/10",
            "number": 10,
            "repository_full_name": "acme/frontend",
            "provider": "github",
            "state": "open",
            "merged": False,
            "has_conflicts": False,
            "ci_status": "passing",
            "failing_checks": [],
            "checks": [{"name": "web-ci", "status": "completed", "conclusion": "success"}],
            "review_status": "approved",
            "ready_to_merge": True,
            "block_reason": None,
        },
        "acme/backend": {
            "pull_request_url": "https://github.com/acme/backend/pull/11",
            "number": 11,
            "repository_full_name": "acme/backend",
            "provider": "github",
            "state": "open",
            "merged": False,
            "has_conflicts": False,
            "ci_status": "failing",
            "failing_checks": ["pytest"],
            "checks": [{"name": "pytest", "status": "completed", "conclusion": "failure"}],
            "review_status": "approved",
            "ready_to_merge": False,
            "block_reason": "Required check pytest is failing.",
        },
    }

    async def _fake_inspect_gh(
        _client: Any, *, repo: ProjectRepository, **_kw: Any
    ) -> dict[str, Any] | None:
        return pr_states.get(repo.full_name)

    monkeypatch.setattr(git_merge, "inspect_github_pr_status", _fake_inspect_gh)

    agg1 = await git_merge.check_seed_pull_request_status(session, seed, project)
    assert agg1["ready_to_merge"] is False
    assert agg1["ci_status"] == "failing"
    assert "acme/backend" in str(agg1["block_reason"])
    assert "acme/backend: pytest" in agg1["failing_checks"]

    # Case 2: Repo 1 PR is merged externally while Repo 2 PR is still open -> seed must NOT reconcile as MERGED
    assert pr_states["acme/frontend"] is not None
    assert pr_states["acme/backend"] is not None
    pr_states["acme/frontend"]["state"] = "merged"
    pr_states["acme/frontend"]["merged"] = True
    pr_states["acme/backend"]["ready_to_merge"] = True
    pr_states["acme/backend"]["ci_status"] = "passing"
    pr_states["acme/backend"]["block_reason"] = None

    agg2 = await git_merge.check_seed_pull_request_status(session, seed, project)
    assert agg2["merged"] is False
    assert agg2["state"] == "open"
    reconciled = await git_merge.reconcile_seed_if_pr_merged_externally(session, seed, project)
    assert reconciled is False
    assert seed.status == SeedStatus.AWAITING_APPROVAL

    # Case 3: Both PRs merged -> aggregate reports merged=True
    pr_states["acme/backend"]["state"] = "merged"
    pr_states["acme/backend"]["merged"] = True
    agg3 = await git_merge.check_seed_pull_request_status(session, seed, project)
    assert agg3["merged"] is True
    assert agg3["state"] == "merged"


@pytest.mark.asyncio
async def test_session_push_to_seed_advances_to_merge_when_review_disabled(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """When a project/seed policy disables Review, pushing a live session targets Merge instead of failing or parking on Review."""
    import dataclasses

    from gitseed_core.models.project import ProjectRepository
    from gitseed_core.models.seed import Seed
    from gitseed_core.services import session_workspace

    from conftest import _make_policy

    project = _make_project("prj_no_rev")
    actor = _make_user("usr_dev_push", org_role=OrgRole.ADMIN)
    repo = ProjectRepository(
        id=1,
        project_id=project.id,
        backend_id="bnd_git_1",
        full_name="acme/app",
        default_branch="main",
        is_primary=True,
    )
    git_backend = Backend(
        id="bnd_git_1",
        name="GitHub",
        type=BackendType.GIT,
        provider="github",
        enabled=True,
    )

    disabled_review = dataclasses.replace(_make_policy(SeedStage.REVIEW, project.id), enabled=False)
    disabled_merge = dataclasses.replace(_make_policy(SeedStage.MERGE, project.id), enabled=False)

    async def _fake_stage_pol(
        _sess: Any, _proj_id: str, stage: SeedStage, *, policy_id: str | None = None
    ) -> Any:
        del policy_id
        return disabled_review if stage == SeedStage.REVIEW else disabled_merge

    monkeypatch.setattr(session_workspace, "get_effective_stage_policy", _fake_stage_pol)
    monkeypatch.setattr(
        session_workspace,
        "_authenticated_push_url",
        AsyncMock(return_value=("https://example.invalid/repo.git", "tok")),
    )
    monkeypatch.setattr(
        session_workspace,
        "push_changes_to_branch",
        lambda **_kw: "c" * 40,
    )
    monkeypatch.setattr(session_workspace, "is_auto_create_pr_enabled", lambda _p: False)

    # 1. Pushing to a NEW seed creates it at MERGE (not disabled REVIEW) and sets AWAITING_APPROVAL
    created_stages: list[SeedStage] = []
    new_seed = _make_seed("sed_new_push", project.id)
    new_seed.stage = SeedStage.MERGE
    new_seed.status = SeedStatus.STAGED

    async def _fake_create_seed(_sess: Any, _actor: Any, **kwargs: Any) -> Seed:
        created_stages.append(kwargs["stage"])
        new_seed.stage = kwargs["stage"]
        return new_seed

    monkeypatch.setattr(session_workspace.seeds_service, "create_seed", _fake_create_seed)
    session = _make_session()
    session.get = AsyncMock(
        side_effect=lambda model, ident: repo if ident == 1 else git_backend
    )

    res_new = await session_workspace.push_session_to_seed(
        session,
        actor,
        project,
        repository_id=1,
        base_ref="main",
        head_sha="b" * 40,
        changes=[{"path": "app.py", "status": "modified"}],
        files={"app.py": b"print('ok')\n"},
        title="Hotfix from terminal",
        summary="Updated app.py",
        acceptance_criteria=["Works cleanly"],
        session_label="sandbox terminal",
    )
    assert created_stages == [SeedStage.MERGE]
    assert new_seed.stage == SeedStage.MERGE
    assert new_seed.status == SeedStatus.AWAITING_APPROVAL
    assert res_new["commit_sha"] == "c" * 40

    # 2. Pushing to an EXISTING seed with Review disabled moves it to MERGE, not disabled REVIEW
    existing_seed = _make_seed("sed_exist_push", project.id)
    existing_seed.stage = SeedStage.EXECUTE
    existing_seed.status = SeedStatus.RUNNING
    existing_seed.policy_id = "plc_no_review"
    session.get = AsyncMock(
        side_effect=lambda _model, ident: (
            repo
            if ident == 1
            else existing_seed
            if ident == existing_seed.id
            else git_backend
        )
    )

    await session_workspace.push_session_to_seed(
        session,
        actor,
        project,
        repository_id=1,
        base_ref="main",
        head_sha="b" * 40,
        changes=[{"path": "app.py", "status": "modified"}],
        files={"app.py": b"print('ok2')\n"},
        title="Hotfix 2",
        summary="Updated app.py again",
        acceptance_criteria=["Works cleanly"],
        session_label="sandbox terminal",
        target_seed_id=existing_seed.id,
    )
    assert existing_seed.stage == SeedStage.MERGE
    assert existing_seed.status == SeedStatus.AWAITING_APPROVAL


def test_receipt_pr_url_replay_protection_in_cli_and_verify_action() -> None:
    """Receipts bound to PR #7 must be rejected when replayed onto PR #8 on the same branch."""
    import shutil
    import subprocess

    from gitseed_cli.commands.receipt import check_receipt_covers_commit
    from gitseed_core.services import git_pr_providers, receipts

    commit_sha = "d" * 40
    payload_pr7 = {
        "schema_version": "gitseed.receipt.v1",
        "seed": {
            "id": "sed_replay_1",
            "number": 1,
            "title": "Add auth check",
            "project_id": "prj_1",
            "project_slug": "alpha",
            "status": "awaiting_approval",
            "stage": "merge",
            "branch_name": "gitseed/alpha/seed-1",
            "pr_url": "https://github.com/acme/alpha/pull/7",
        },
        "policy": {
            "autonomy": "supervised",
            "min_approver_role": "maintainer",
            "prevent_self_approval": True,
            "blocked_paths": [],
        },
        "runs": [],
        "approvals": [],
        "reviewed_commits": [
            {"repository": "acme/alpha", "commit_sha": commit_sha, "base_branch": "main"}
        ],
        "generated_at": "2027-01-01T01:00:00+00:00",
    }

    # 1. CLI helper accepts matching PR URL (ignoring trailing slash / host case) and rejects PR #8
    ok_match, _ = check_receipt_covers_commit(
        payload_pr7,
        repository="acme/alpha",
        commit=commit_sha,
        base="main",
        pr_url="https://GITHUB.com/acme/alpha/pull/7/",
    )
    assert ok_match is True

    ok_replay, detail_replay = check_receipt_covers_commit(
        payload_pr7,
        repository="acme/alpha",
        commit=commit_sha,
        base="main",
        pr_url="https://github.com/acme/alpha/pull/8",
    )
    assert ok_replay is False
    assert "pull/7" in detail_replay and "pull/8" in detail_replay

    # 2. Node.js `verify.cjs` rejects PR #7 receipt replayed onto PR #8, and never lets a newer
    #    foreign-PR receipt shadow PR #8's own genuine receipt.
    node_bin = shutil.which("node")
    if node_bin is None:
        pytest.skip("Node.js not available")

    secret = "015-pr-url-replay-test-signing-key-32-chars"
    env_pr7_newer = receipts.sign_governance_receipt(
        {**payload_pr7, "generated_at": "2027-01-01T02:00:00+00:00"},
        secret_key=secret,
    )
    env_pr8_genuine = receipts.sign_governance_receipt(
        {
            **payload_pr7,
            "seed": {
                **payload_pr7["seed"],  # type: ignore[dict-item]
                "pr_url": "https://github.com/acme/alpha/pull/8",
            },
            "generated_at": "2027-01-01T01:00:00+00:00",
        },
        secret_key=secret,
    )
    pub_pem = receipts.get_receipt_signing_public_key_info(secret)["public_key_pem"]
    comment_pr7 = git_pr_providers.format_governance_receipt_comment(env_pr7_newer)
    comment_pr8 = git_pr_providers.format_governance_receipt_comment(env_pr8_genuine)

    repo_root = Path(__file__).resolve().parents[3]
    action_js = (repo_root / ".github" / "actions" / "verify-receipt" / "verify.cjs").as_posix()
    driver = """
const fs = require('node:fs');
const input = JSON.parse(fs.readFileSync(0, 'utf8'));
const action = require(input.action);
(async () => {
  const statuses = [];
  process.env.PUBLIC_KEY = input.publicKey;
  await action.run({
    github: {
      paginate: async (_fn, _opts) => input.comments.map((body, id) => ({ id, body })),
      rest: {
        issues: { listComments: async () => ({ data: [] }) },
        pulls: { get: async () => ({ data: input.pr }) },
        repos: { createCommitStatus: async (s) => { statuses.push(s); } },
      },
    },
    context: { repo: { owner: 'acme', repo: 'alpha' }, payload: { pull_request: { number: 8 } }, serverUrl: 'https://github.com', runId: 1 },
    core: { info: () => {}, warning: () => {} },
    exec: {},
    verify: async ({ file, args }) => {
      const env = JSON.parse(fs.readFileSync(file, 'utf8'));
      const prIdx = args.indexOf('--pr-url');
      const expectedPr = prIdx >= 0 ? args[prIdx + 1] : '';
      const recPr = env.receipt?.seed?.pr_url || '';
      if (expectedPr && recPr && recPr !== expectedPr) {
        return { valid: false, signature_valid: true, detail: `Receipt belongs to pull request ${recPr}, not ${expectedPr}.` };
      }
      return { valid: true, signature_valid: true, detail: 'Verified' };
    },
  });
  process.stdout.write(JSON.stringify(statuses));
})();
"""
    # Replay only PR #7 receipt onto PR #8 -> failure
    proc_replay = subprocess.run(
        [node_bin, "-e", driver],
        input=json.dumps(
            {
                "action": action_js,
                "publicKey": pub_pem,
                "comments": [comment_pr7],
                "pr": {
                    "state": "open",
                    "number": 8,
                    "html_url": "https://github.com/acme/alpha/pull/8",
                    "head": {"ref": "gitseed/alpha/seed-1", "sha": commit_sha},
                    "base": {"ref": "main"},
                },
            }
        ),
        capture_output=True,
        text=True,
        check=True,
    )
    [st_replay] = json.loads(proc_replay.stdout)
    assert st_replay["state"] == "failure"
    assert "pull/7" in st_replay["description"]

    # Newer PR #7 receipt + genuine PR #8 receipt -> PR #8 genuine receipt wins (success)!
    proc_both = subprocess.run(
        [node_bin, "-e", driver],
        input=json.dumps(
            {
                "action": action_js,
                "publicKey": pub_pem,
                "comments": [comment_pr7, comment_pr8],
                "pr": {
                    "state": "open",
                    "number": 8,
                    "html_url": "https://github.com/acme/alpha/pull/8",
                    "head": {"ref": "gitseed/alpha/seed-1", "sha": commit_sha},
                    "base": {"ref": "main"},
                },
            }
        ),
        capture_output=True,
        text=True,
        check=True,
    )
    [st_both] = json.loads(proc_both.stdout)
    assert st_both["state"] == "success"

    # 3. Multi-repo seed (`acme/alpha` primary PR #10 + `acme/beta` secondary PR #42):
    #    verifying `acme/beta` PR #42 accepts `seed.pr_url` pointing to sibling `acme/alpha/pull/10`,
    #    while still rejecting same-repo replay (`acme/alpha/pull/11`) or unattested repo URLs.
    commit_beta = "e" * 40
    multi_payload = {
        **payload_pr7,
        "seed": {
            **payload_pr7["seed"],  # type: ignore[dict-item]
            "pr_url": "https://github.com/acme/alpha/pull/10",
        },
        "reviewed_commits": [
            {"repository": "acme/alpha", "commit_sha": commit_sha, "base_branch": "main"},
            {"repository": "acme/beta", "commit_sha": commit_beta, "base_branch": "main"},
        ],
    }
    ok_secondary, _ = check_receipt_covers_commit(
        multi_payload,
        repository="acme/beta",
        commit=commit_beta,
        base="main",
        pr_url="https://github.com/acme/beta/pull/42",
    )
    assert ok_secondary is True

    ok_primary_replay, _ = check_receipt_covers_commit(
        multi_payload,
        repository="acme/alpha",
        commit=commit_sha,
        base="main",
        pr_url="https://github.com/acme/alpha/pull/11",
    )
    assert ok_primary_replay is False

    unattested_pr_payload = {
        **multi_payload,
        "seed": {
            **multi_payload["seed"],  # type: ignore[dict-item]
            "pr_url": "https://github.com/evil/unlisted/pull/10",
        },
    }
    ok_unlisted, _ = check_receipt_covers_commit(
        unattested_pr_payload,
        repository="acme/beta",
        commit=commit_beta,
        base="main",
        pr_url="https://github.com/acme/beta/pull/42",
    )
    assert ok_unlisted is False

    # Also verify `verify.cjs` accepts the multi-repo receipt on `acme/beta` PR #42 end-to-end
    import sys

    env_multi = receipts.sign_governance_receipt(multi_payload, secret_key=secret)
    comment_multi = git_pr_providers.format_governance_receipt_comment(env_multi)
    real_cli_driver = """
const { spawnSync } = require('node:child_process');
const fs = require('node:fs');
const input = JSON.parse(fs.readFileSync(0, 'utf8'));
const action = require(input.action);
(async () => {
  const statuses = [];
  process.env.PUBLIC_KEY = input.publicKey;
  await action.run({
    github: {
      paginate: async () => input.comments.map((body, id) => ({ id, body })),
      rest: {
        issues: { listComments: async () => ({ data: [] }) },
        pulls: { get: async () => ({ data: input.pr }) },
        repos: { createCommitStatus: async (s) => { statuses.push(s); } },
      },
    },
    context: { repo: input.repo, payload: { pull_request: { number: input.pr.number } }, serverUrl: 'https://github.com', runId: 1 },
    core: { info: () => {}, warning: () => {} },
    exec: {
      getExecOutput: async (_uv, args) => {
        const cli = args.slice(args.indexOf('gitseed') + 1);
        return spawnSync(input.python, ['-m', 'gitseed_cli.main', ...cli], { encoding: 'utf8' });
      },
    },
  });
  process.stdout.write(JSON.stringify(statuses));
})();
"""
    proc_multi = subprocess.run(
        [node_bin, "-e", real_cli_driver],
        input=json.dumps(
            {
                "action": action_js,
                "python": sys.executable,
                "publicKey": pub_pem,
                "repo": {"owner": "acme", "repo": "beta"},
                "comments": [comment_multi],
                "pr": {
                    "state": "open",
                    "number": 42,
                    "html_url": "https://github.com/acme/beta/pull/42",
                    "head": {"ref": "gitseed/alpha/seed-1", "sha": commit_beta},
                    "base": {"ref": "main"},
                },
            }
        ),
        capture_output=True,
        text=True,
        check=True,
    )
    [st_multi] = json.loads(proc_multi.stdout)
    assert st_multi["state"] == "success"


@pytest.mark.asyncio
async def test_personal_mode_spend_estimation_and_billed_only_budget_gating() -> None:
    """`cli_oauth` per-model usage prices Haiku/Opus 4.6 accurately and does not consume billed API budgets."""
    from datetime import UTC, datetime
    from decimal import Decimal

    from gitseed_core.security import encrypt_secrets
    from gitseed_core.services import gateway

    # 1. Opus 4.5 / 4.6 uses $5 / $25 per MTok (not legacy Claude 3 Opus $15 / $75)
    opus_46_cost = gateway.estimate_model_token_cost(
        "claude-opus-4-6",
        1_000_000,
        1_000_000,
    )
    assert opus_46_cost == Decimal("30.0000")

    # 2. `estimate_model_usage_cost` prices Haiku sub-calls separately from Opus/Sonnet main calls
    mixed_usage_cost = gateway.estimate_model_usage_cost(
        {
            "claude-opus-4-6": {"input_tokens": 100_000, "output_tokens": 20_000},
            "claude-haiku-4-5-20251001": {"input_tokens": 500_000, "output_tokens": 50_000},
        },
        fallback_model="claude-opus-4-6",
        input_tokens=600_000,
        output_tokens=70_000,
    )
    # Opus 4.6: 0.1M * $5 + 0.02M * $25 = $0.50 + $0.50 = $1.00
    # Haiku 4.5: 0.5M * $0.80 + 0.05M * $4.00 = $0.40 + $0.20 = $0.60 -> Total $1.60 (vs $4.75 if all Opus!)
    assert mixed_usage_cost == Decimal("1.6000")

    # 3. `_compute_project_monthly_spent` excludes `cli_oauth` / `estimated` runs, routines & sessions on real SQLite
    now_iso = datetime.now(UTC).strftime("%Y-%m-%d %H:%M:%S")
    sync_engine = create_engine("sqlite:///:memory:")
    with sync_engine.begin() as conn:
        conn.execute(text("CREATE TABLE seed (id TEXT PRIMARY KEY, project_id TEXT NOT NULL)"))
        conn.execute(
            text(
                "CREATE TABLE backend ("
                "id TEXT PRIMARY KEY, type TEXT NOT NULL, provider TEXT NOT NULL, config JSON NOT NULL)"
            )
        )
        conn.execute(
            text(
                "CREATE TABLE run ("
                "id TEXT PRIMARY KEY, seed_id TEXT NOT NULL, cost NUMERIC NOT NULL, "
                "output JSON NOT NULL, created_at DATETIME NOT NULL)"
            )
        )
        conn.execute(
            text(
                "CREATE TABLE routine_run ("
                "id TEXT PRIMARY KEY, project_id TEXT, cost NUMERIC NOT NULL, "
                "output JSON NOT NULL, created_at DATETIME NOT NULL)"
            )
        )
        conn.execute(
            text(
                "CREATE TABLE agent_session ("
                "id TEXT PRIMARY KEY, project_id TEXT NOT NULL, models_backend_id TEXT, "
                "total_cost NUMERIC NOT NULL, created_at DATETIME NOT NULL)"
            )
        )
        conn.execute(
            text("INSERT INTO seed (id, project_id) VALUES ('sed_spend_1', 'prj_spend_1')")
        )
        conn.execute(
            text(
                "INSERT INTO backend (id, type, provider, config) VALUES "
                "('bck_oauth_1', 'inference', 'anthropic', '{\"auth_mode\": \"cli_oauth\"}'), "
                "('bck_api_1', 'inference', 'anthropic', '{\"auth_mode\": \"api_key\"}')"
            )
        )
        conn.execute(
            text(
                "INSERT INTO run (id, seed_id, cost, output, created_at) VALUES "
                "('run_billed_1', 'sed_spend_1', 3.25, '{\"cost_enforcement\": \"enforced\", \"auth_mode\": \"api_key\"}', :ts), "
                "('run_sub_1', 'sed_spend_1', 42.00, '{\"cost_enforcement\": \"estimated\", \"auth_mode\": \"cli_oauth\"}', :ts)"
            ),
            {"ts": now_iso},
        )
        conn.execute(
            text(
                "INSERT INTO routine_run (id, project_id, cost, output, created_at) VALUES "
                "('rrn_billed_1', 'prj_spend_1', 0.50, '{\"cost_enforcement\": \"enforced\"}', :ts), "
                "('rrn_sub_1', 'prj_spend_1', 9.50, '{\"cost_enforcement\": \"estimated\"}', :ts)"
            ),
            {"ts": now_iso},
        )
        conn.execute(
            text(
                "INSERT INTO agent_session (id, project_id, models_backend_id, total_cost, created_at) VALUES "
                "('ags_billed_1', 'prj_spend_1', 'bck_api_1', 1.50, :ts), "
                "('ags_sub_1', 'prj_spend_1', 'bck_oauth_1', 7.75, :ts)"
            ),
            {"ts": now_iso},
        )

    class _AsyncSqliteAdapter:
        def __init__(self, sync_sess: Session) -> None:
            self._s = sync_sess

        async def scalar(self, stmt: Any) -> Any:
            return self._s.scalar(stmt)

        async def get(self, _model: Any, _pk: Any) -> Any:
            return None

    with Session(sync_engine) as sync_db:
        db = _AsyncSqliteAdapter(sync_db)
        monthly_billed = await gateway._compute_project_monthly_spent(
            db,
            "prj_spend_1",
        )
        # Billed only: 3.25 (run) + 0.50 (routine_run) + 1.50 (agent_session) = 5.25 (excludes 42 + 9.50 + 7.75 sub)
        assert Decimal(str(monthly_billed)).quantize(Decimal("0.0001")) == Decimal("5.2500")

        # 4. `_compute_remaining_budget` skips blocking Personal Mode `cli_oauth` backends unless opted in
        seed = _make_seed("sed_spend_1", "prj_spend_1")
        seed.spent = Decimal("45.25")
        seed.budget_cap = Decimal("25.00")
        project = _make_project("prj_spend_1")
        project.monthly_budget = Decimal("20.00")

        oauth_backend = Backend(
            id="bck_oauth_1",
            name="Claude Personal",
            type=BackendType.INFERENCE,
            provider="anthropic",
            endpoint="https://api.anthropic.com",
            enabled=True,
            config={"auth_mode": "cli_oauth"},
            secrets_encrypted=encrypt_secrets({"cli_oauth_token": "tok_test"}),
        )
        api_backend = Backend(
            id="bck_api_1",
            name="Anthropic API",
            type=BackendType.INFERENCE,
            provider="anthropic",
            endpoint="https://api.anthropic.com",
            enabled=True,
            config={"auth_mode": "api_key"},
            secrets_encrypted=encrypt_secrets({"api_key": "sk-ant-test"}),
        )

        # Personal Mode `cli_oauth` run is NOT blocked even though `seed.spent` ($45.25) > `seed.budget_cap` ($25)
        rem_oauth, reason_oauth, act_oauth = await gateway._compute_remaining_budget(
            db,  # type: ignore[arg-type]
            seed,
            project,
            backend=oauth_backend,
        )
        assert rem_oauth is None
        assert reason_oauth is None
        assert act_oauth is None

        # Metered API key run IS enforced against seed cap
        rem_api, reason_api, _ = await gateway._compute_remaining_budget(
            db,  # type: ignore[arg-type]
            seed,
            project,
            backend=api_backend,
        )
        assert rem_api == Decimal("0")
        assert reason_api is not None and "Seed budget cap" in reason_api

        # Opting into `enforce_estimated_budgets` on `project.sandbox_config` re-enables hard budget cap on `cli_oauth`
        project.sandbox_config = {"enforce_estimated_budgets": True}
        rem_opted_in, reason_opted_in, _ = await gateway._compute_remaining_budget(
            db,  # type: ignore[arg-type]
            seed,
            project,
            backend=oauth_backend,
        )
        assert rem_opted_in == Decimal("0")
        assert reason_opted_in is not None


@pytest.mark.asyncio
async def test_stack_detection_maven_dotnet_android_xcode_and_runner_image_rbac() -> None:
    """`sandbox_detect` identifies Maven, .NET, Android vs Java Gradle, and Xcode, and `runner_image` enforces Org Admin RBAC."""
    from gitseed_core.services import projects as projects_svc
    from gitseed_core.services import sandbox_detect
    from gitseed_core.services.errors import Forbidden

    async def _empty_reader(_path: str) -> str:
        return ""

    # 1. Maven (without & with mvnw)
    maven_det = await sandbox_detect._detect_stack(
        {"pom.xml"}, "", "main", _empty_reader
    )
    assert maven_det["detected_stack"] == "java-maven"
    assert maven_det["image"] == "maven:3.9-eclipse-temurin-21"
    assert maven_det["test_command"] == "mvn test"

    mvnw_det = await sandbox_detect._detect_stack(
        {"pom.xml", "mvnw"}, "", "main", _empty_reader
    )
    assert mvnw_det["detected_stack"] == "java-maven"
    assert mvnw_det["test_command"] == "./mvnw test"

    # 2. .NET
    dotnet_det = await sandbox_detect._detect_stack(
        {"Payments.sln", "Api.csproj"}, "", "main", _empty_reader
    )
    assert dotnet_det["detected_stack"] == "dotnet"
    assert dotnet_det["image"] == "mcr.microsoft.com/dotnet/sdk:9.0"
    assert dotnet_det["test_command"] == "dotnet test"

    # 3. Android Gradle vs plain Java/Kotlin Gradle
    async def _android_reader(_path: str) -> str:
        return 'plugins { id("com.android.application") }'

    android_det = await sandbox_detect._detect_stack(
        {"build.gradle.kts"}, "", "main", _android_reader
    )
    assert android_det["detected_stack"] == "android"
    assert "Android SDK" in str(android_det.get("environment_note") or "")

    async def _kotlin_jvm_reader(_path: str) -> str:
        return 'plugins { kotlin("jvm") version "2.1.0" }'

    java_gradle_det = await sandbox_detect._detect_stack(
        {"build.gradle.kts"}, "", "main", _kotlin_jvm_reader
    )
    assert java_gradle_det["detected_stack"] == "java-gradle"
    assert java_gradle_det["test_command"] == "./gradlew test"

    # 4. Apple Xcode vs SwiftPM
    xcode_det = await sandbox_detect._detect_stack(
        {"MyIosApp.xcodeproj"}, "", "main", _empty_reader
    )
    assert xcode_det["detected_stack"] == "apple-ios"
    assert "macOS" in str(xcode_det.get("environment_note") or "")

    swift_det = await sandbox_detect._detect_stack(
        {"Package.swift"}, "", "main", _empty_reader
    )
    assert swift_det["detected_stack"] == "swift"
    assert swift_det["test_command"] == "swift test"

    # 5. `_sanitize_project_sandbox_config` RBAC for `runner_image` & preset persistence
    admin = _make_user("usr_admin_sbx", org_role=OrgRole.ADMIN)
    maintainer = _make_user("usr_maint_sbx", org_role=OrgRole.MEMBER)

    admin_cfg = projects_svc._sanitize_project_sandbox_config(
        admin,
        {
            "stack_preset": "java-maven",
            "image": "maven:3.9-eclipse-temurin-21",
            "runner_image": "gitseed-custom/payments-runner:0.1.5",
            "test_command": "mvn -B test",
        },
        {},
    )
    assert admin_cfg["stack_preset"] == "java-maven"
    assert admin_cfg["runner_image"] == "gitseed-custom/payments-runner:0.1.5"

    # Non-admin maintainer CANNOT mutate `runner_image`
    with pytest.raises(Forbidden):
        projects_svc._sanitize_project_sandbox_config(
            maintainer,
            {"runner_image": "evil/custom-runner:latest"},
            admin_cfg,
        )

    # Non-admin maintainer CAN update `test_command` / `stack_preset` while preserving admin's `runner_image`
    maint_cfg = projects_svc._sanitize_project_sandbox_config(
        maintainer,
        {"stack_preset": "java-maven", "test_command": "mvn -B verify"},
        admin_cfg,
    )
    assert maint_cfg["test_command"] == "mvn -B verify"
    assert maint_cfg["runner_image"] == "gitseed-custom/payments-runner:0.1.5"

    # Invalid container image syntax is rejected
    with pytest.raises(Invalid):
        projects_svc._sanitize_project_sandbox_config(
            admin,
            {"runner_image": "../bad image;rm -rf /"},
            {},
        )


def test_antigravity_cli_1_6_unified_oauth_bundle_harvest_and_refresh() -> None:
    """Antigravity CLI 1.6+ unified OAuth token and user-scope files survive filtering, refresh, and secret extraction."""
    from gitseed_core.services import broker_common, cli_auth

    unified_payload = json.dumps(
        {
            "token": {
                "access_token": "ya29.unified-access-token-secret",
                "token_type": "Bearer",
                "refresh_token": "1//unified-refresh-token-secret",
                "expiry": "2027-01-01T23:30:00Z",
            },
            "auth_method": "oauth",
            "unified": True,
            "id_token_email": "dev@example.com",
        }
    )
    raw_bundle = {
        ".gemini/antigravity-cli/antigravity-oauth-token-unified": unified_payload,
        ".config/antigravity/credential-user-scope": "dev@example.com",
        ".gemini/antigravity-cli/jetski_state.pbtxt": 'installation_id: "abc"\n',
        ".gemini/config/config.json": '{"version": 1}',
    }

    assert cli_auth._has_verified_provider_credentials("antigravity", raw_bundle) is True
    filtered = cli_auth.validate_and_filter_cli_auth_bundle(
        raw_bundle, provider="antigravity", strict=False
    )
    assert ".gemini/antigravity-cli/antigravity-oauth-token-unified" in filtered
    assert ".config/antigravity/credential-user-scope" in filtered
    assert cli_auth._has_verified_provider_credentials("antigravity", filtered) is True

    # Refresh merge preserves `.config/antigravity/credential-user-scope` and accepts refreshed unified token
    merged, updated_paths = broker_common.validate_and_merge_refreshed_cli_auth_bundle(
        {
            ".gemini/antigravity-cli/antigravity-oauth-token-unified": unified_payload.replace(
                "ya29.unified-access-token-secret", "ya29.refreshed-access-token-secret"
            ),
        },
        runtime="antigravity",
        existing_raw_json=json.dumps(filtered),
        backend_provider="antigravity",
    )
    assert ".gemini/antigravity-cli/antigravity-oauth-token-unified" in updated_paths
    assert merged[".config/antigravity/credential-user-scope"] == "dev@example.com"

    # Secret extraction captures real OAuth tokens without treating user email or expiry timestamp as leaked secrets
    secrets = broker_common.extract_cli_auth_secrets(merged)
    assert "ya29.refreshed-access-token-secret" in secrets
    assert "1//unified-refresh-token-secret" in secrets
    assert "dev@example.com" not in secrets
    assert "2027-01-01T23:30:00Z" not in secrets

    pty_script = cli_auth._build_pty_auth_script("antigravity")
    assert 'env["AGY_CLI_FORCE_FILE_TOKEN_STORAGE"] = "1"' in pty_script


@pytest.mark.asyncio
async def test_antigravity_harvest_preserves_zero_byte_unified_session_flag_and_mirrors_ls_token(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`_harvest_credentials_from_container` keeps 0-byte `antigravity-unified-session` markers and mirrors `jetski-standalone-oauth-token-unified`."""
    import io
    import tarfile

    from gitseed_core.models.backend import Backend
    from gitseed_core.services import cli_auth

    unified_payload = json.dumps(
        {
            "token": {
                "access_token": "ya29.live-unified-access",
                "token_type": "Bearer",
                "refresh_token": "1//live-unified-refresh",
                "expiry": "2027-01-02T01:00:00Z",
            },
            "auth_method": "oauth",
            "unified": True,
            "id_token_email": "dev@example.com",
        }
    )

    tar_buf = io.BytesIO()
    with tarfile.open(fileobj=tar_buf, mode="w") as tf:
        tok_bytes = unified_payload.encode("utf-8")
        tok_info = tarfile.TarInfo(name=".gemini/antigravity-cli/antigravity-oauth-token-unified")
        tok_info.size = len(tok_bytes)
        tf.addfile(tok_info, io.BytesIO(tok_bytes))

        # `markUnifiedFlag` in agy 1.6+ creates a 0-byte marker file via os.OpenFile + Close
        flag_info = tarfile.TarInfo(name=".gemini/antigravity-unified-session")
        flag_info.size = 0
        tf.addfile(flag_info, io.BytesIO(b""))

    archive_bytes = tar_buf.getvalue()

    class _FakeResp:
        def __init__(self, status_code: int, content: bytes) -> None:
            self.status_code = status_code
            self.content = content

    class _FakeClient:
        async def __aenter__(self) -> _FakeClient:
            return self

        async def __aexit__(self, *_: Any) -> None:
            return None

        async def get(self, _url: str, *, params: dict[str, str], **_: Any) -> _FakeResp:
            if params.get("path") == "/home/runner/.gemini":
                return _FakeResp(200, archive_bytes)
            return _FakeResp(404, b"")

    monkeypatch.setattr(
        cli_auth,
        "_docker_client_for_backend",
        lambda _b: (_FakeClient(), "http://docker"),
    )

    compute_backend = Backend(
        id="bnd_docker",
        name="Docker",
        type=BackendType.COMPUTE,
        provider="docker",
    )
    harvested = await cli_auth._harvest_credentials_from_container(
        compute_backend, "gitseed-cli-auth-test", "antigravity"
    )
    assert harvested[".gemini/antigravity-cli/antigravity-oauth-token-unified"] == unified_payload
    assert harvested[".gemini/jetski-standalone-oauth-token-unified"] == unified_payload
    assert harvested[".gemini/antigravity-unified-session"] == "1"
    assert harvested[".gemini/jetski-standalone-oauth-token-unified-session"] == "1"
    assert harvested[".gemini/antigravity-cli/antigravity-oauth-token-unified-session"] == "1"


def test_antigravity_zero_byte_session_marker_is_not_verified_credential() -> None:
    """0-byte *-oauth-token-unified-session markers alone must not satisfy credential verification."""
    from gitseed_core.services.cli_auth import _has_verified_provider_credentials

    marker_only = {
        ".gemini/antigravity-unified-session": "1",
        ".gemini/antigravity-cli/antigravity-oauth-token-unified-session": "1",
        ".gemini/jetski-standalone-oauth-token-unified-session": "1",
    }
    assert _has_verified_provider_credentials("antigravity", marker_only) is False

    with_token = {
        **marker_only,
        ".gemini/antigravity-cli/antigravity-oauth-token-unified": '{"token":{"access_token":"ya29.ok"}}',
    }
    assert _has_verified_provider_credentials("antigravity", with_token) is True


@pytest.mark.asyncio
async def test_project_sandbox_runner_image_override_used_at_spawn(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Org-Admin project `sandbox_config.runner_image` overrides compute backend default on spawn."""
    from gitseed_common.enums import AgentRuntime, RoutineRunStatus
    from gitseed_core.models.project import Project
    from gitseed_core.models.routine import Routine, RoutineRun
    from gitseed_core.models.run import Run
    from gitseed_core.models.seed import Seed
    from gitseed_core.services import compute_runtime

    captured_images: list[str] = []

    async def _fake_k8s_stage_job(
        backend: Backend,
        *,
        run: Any,
        seed: Any,
        project: Any,
        image: str,
        **_: Any,
    ) -> str:
        del backend, run, seed, project
        captured_images.append(image)
        return "k8s-job-stage"

    async def _fake_k8s_routine_job(
        backend: Backend,
        *,
        routine_run: Any,
        routine: Any,
        project: Any,
        image: str,
        **_: Any,
    ) -> str:
        del backend, routine_run, routine, project
        captured_images.append(image)
        return "k8s-job-routine"

    monkeypatch.setattr(compute_runtime, "_spawn_k8s_runner_job", _fake_k8s_stage_job)
    monkeypatch.setattr(compute_runtime, "_spawn_k8s_routine_job", _fake_k8s_routine_job)

    compute_backend = Backend(
        id="bnd_k8s",
        name="K8s",
        type=BackendType.COMPUTE,
        provider="kubernetes",
        config={"runner_image": "ghcr.io/gitseed-dev/runner:0.1.5"},
    )
    project = Project(
        id="prj_custom_img",
        name="Java App",
        slug="java-app",
        sandbox_config={"runner_image": "gitseed-custom/java-app-runner:0.1.5"},
    )
    seed = Seed(
        id="sed_custom_img",
        project_id=project.id,
        number=1,
        title="Build Maven app",
        description="Test runner image override",
    )
    run = Run(
        id="run_custom_img",
        seed_id=seed.id,
        agent_id="agt_custom_img",
        stage=SeedStage.EXECUTE,
        runtime=AgentRuntime.OPENCODE,
        model="gpt-6.2-sol",
        status=RunStatus.QUEUED,
    )
    routine = Routine(
        id="rtn_custom_img",
        project_id=project.id,
        name="Nightly check",
        slug="nightly-check",
        agent_id="agt_custom_img",
        prompt="Run checks",
    )
    routine_run = RoutineRun(
        id="rrn_custom_img",
        routine_id=routine.id,
        project_id=project.id,
        agent_id="agt_custom_img",
        runtime=AgentRuntime.OPENCODE,
        model="gpt-6.2-sol",
        status=RoutineRunStatus.QUEUED,
    )

    await compute_runtime.spawn_docker_runner_container(
        backend=compute_backend, run=run, seed=seed, project=project
    )
    await compute_runtime.spawn_docker_routine_container(
        backend=compute_backend, routine_run=routine_run, routine=routine, project=project
    )

    assert captured_images == [
        "gitseed-custom/java-app-runner:0.1.5",
        "gitseed-custom/java-app-runner:0.1.5",
    ]


def test_model_catalog_and_pricing_015_updates() -> None:
    """Verify Claude 5.6, Gemini Helium, deprecated exclusions, and updated Personal Mode rates."""
    from decimal import Decimal

    from gitseed_core.services.backends import (
        _DEFAULT_CLOUD_MODELS,
        _DEPRECATED_CLOUD_MODEL_IDS,
    )
    from gitseed_core.services.gateway import (
        PROVIDER_DEFAULT_MODELS,
        estimate_model_token_cost,
    )

    assert PROVIDER_DEFAULT_MODELS["anthropic"] == "claude-sonnet-5-6"
    assert PROVIDER_DEFAULT_MODELS["bedrock"] == "us.anthropic.claude-sonnet-5-6"
    assert any(m["id"] == "claude-opus-5-6" for m in _DEFAULT_CLOUD_MODELS["anthropic"])
    assert any(m["id"] == "gemini-helium" for m in _DEFAULT_CLOUD_MODELS["gemini"])
    assert any(m["id"] == "gemini-helium" for m in _DEFAULT_CLOUD_MODELS["antigravity"])
    assert "gpt-5.4-nano" in _DEPRECATED_CLOUD_MODEL_IDS
    assert "grok-build-0.1" in _DEPRECATED_CLOUD_MODEL_IDS

    # GPT-6.3 Astra ($8 / $40 per MTok)
    assert estimate_model_token_cost("gpt-6.3-astra", 1_000_000, 1_000_000) == Decimal("48.0000")
    # Gemini Helium & Gemini 3.8 Flash ($1.50 / $7.50 per MTok)
    assert estimate_model_token_cost("gemini-helium", 1_000_000, 1_000_000) == Decimal("9.0000")
    assert estimate_model_token_cost("gemini-3.8-flash", 1_000_000, 1_000_000) == Decimal("9.0000")


def test_project_session_idle_minutes_sanitization_and_resolution() -> None:
    """Per-project `session_idle_minutes` supports custom minutes or 0 (disabled)."""
    from gitseed_core.models.project import Project
    from gitseed_core.models.user import User
    from gitseed_core.services.errors import Invalid
    from gitseed_core.services.projects import (
        _sanitize_project_sandbox_config,
        resolve_project_session_idle_minutes,
    )

    admin = User(
        id="usr_idle_admin",
        email="idle@example.com",
        name="Admin",
        org_role=OrgRole.ADMIN,
    )
    disabled_cfg = _sanitize_project_sandbox_config(admin, {"session_idle_minutes": 0}, {})
    assert disabled_cfg["session_idle_minutes"] == 0
    assert (
        resolve_project_session_idle_minutes(
            Project(id="p1", name="P1", slug="p1", sandbox_config=disabled_cfg)
        )
        == 0
    )

    custom_cfg = _sanitize_project_sandbox_config(admin, {"session_idle_minutes": 90}, {})
    assert custom_cfg["session_idle_minutes"] == 90
    assert (
        resolve_project_session_idle_minutes(
            Project(id="p2", name="P2", slug="p2", sandbox_config=custom_cfg)
        )
        == 90
    )

    with pytest.raises(Invalid):
        _sanitize_project_sandbox_config(admin, {"session_idle_minutes": -5}, {})
    with pytest.raises(Invalid):
        _sanitize_project_sandbox_config(admin, {"session_idle_minutes": 2000}, {})


@pytest.mark.asyncio
async def test_resume_sandbox_session_reattaches_workspace_and_respects_idle_setting(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`resume_sandbox_session` wakes sleeping terminal sandboxes with `reuse_existing_volume=True`."""
    from gitseed_common.enums import SandboxStatus
    from gitseed_core.models.project import Project
    from gitseed_core.models.sandbox import SandboxSession
    from gitseed_core.models.user import User
    from gitseed_core.services import sandboxes as sandboxes_service
    from gitseed_core.services.errors import Invalid

    admin = User(
        id="usr_sbx_resume",
        email="resume@example.com",
        name="Dev",
        org_role=OrgRole.ADMIN,
    )
    project = Project(
        id="prj_sbx_resume",
        name="Resume Proj",
        slug="resume-proj",
        sandbox_config={"session_idle_minutes": 0},
    )
    compute_backend = Backend(
        id="bnd_sbx_docker",
        name="Docker",
        type=BackendType.COMPUTE,
        provider="docker",
        enabled=True,
    )
    sbx = SandboxSession(
        id="sbx_sleep_1",
        project_id=project.id,
        ref="main",
        image="python:3.12-slim",
        command="",
        kind="terminal",
        status=SandboxStatus.STOPPED,
        compute_backend_id=compute_backend.id,
        error="Sleeping after 30 minutes of inactivity",
    )
    job_sbx = SandboxSession(
        id="sbx_job_1",
        project_id=project.id,
        ref="main",
        image="python:3.12-slim",
        command="pytest",
        kind="job",
        status=SandboxStatus.STOPPED,
    )

    class _FakeSession:
        def __init__(self) -> None:
            self.committed = False

        async def get(self, model: Any, obj_id: Any) -> Any:
            if model is SandboxSession:
                return sbx if obj_id == sbx.id else (job_sbx if obj_id == job_sbx.id else None)
            if model is Backend and obj_id == compute_backend.id:
                return compute_backend
            return None

        async def commit(self) -> None:
            self.committed = True

        async def refresh(self, _obj: Any) -> None:
            return None

    spawn_calls: list[dict[str, Any]] = []

    async def _fake_require_dev(_session: Any, _actor: Any, _pid: str) -> Project:
        return project

    async def _fake_spawn(**kwargs: Any) -> str:
        spawn_calls.append(kwargs)
        return "docker-resumed-ctr-1"

    monkeypatch.setattr(sandboxes_service, "_require_project_developer", _fake_require_dev)
    monkeypatch.setattr(sandboxes_service, "_spawn_sandbox_container", _fake_spawn)

    fake_db = _FakeSession()
    resumed = await sandboxes_service.resume_sandbox_session(
        fake_db,  # type: ignore[arg-type]
        admin,
        project.id,
        sbx.id,
    )
    assert resumed.status == SandboxStatus.RUNNING
    assert resumed.container_id == "docker-resumed-ctr-1"
    assert resumed.error is None
    assert resumed.stopped_at is None
    assert resumed.expires_at is None  # session_idle_minutes == 0 disables auto-sleep/TTL
    assert len(spawn_calls) == 1
    assert spawn_calls[0]["reuse_existing_volume"] is True

    with pytest.raises(Invalid):
        await sandboxes_service.resume_sandbox_session(
            fake_db,  # type: ignore[arg-type]
            admin,
            project.id,
            job_sbx.id,
        )


@pytest.mark.asyncio
async def test_project_avatar_sanitization_and_repo_import(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`sandbox_config` validates `avatar_color` / `avatar_data_url` and repo avatar import strips auth headers on third-party image hosts."""
    from gitseed_core.models.project import ProjectRepository
    from gitseed_core.services import git_browse
    from gitseed_core.services import projects as projects_svc

    admin = _make_user("usr_avatar_admin", org_role=OrgRole.ADMIN)
    valid_png = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+ip1sAAAAASUVORK5CYII="

    cleaned = projects_svc._sanitize_project_sandbox_config(
        admin,
        {
            "avatar_color": "indigo",
            "avatar_data_url": valid_png,
            "auto_update_docs_and_adrs": False,
        },
        {},
    )
    assert cleaned["avatar_color"] == "indigo"
    assert cleaned["avatar_data_url"] == valid_png
    assert cleaned["auto_update_docs_and_adrs"] is False

    # Clearing removes keys
    cleared = projects_svc._sanitize_project_sandbox_config(
        admin,
        {"avatar_color": "", "avatar_data_url": ""},
        cleaned,
    )
    assert "avatar_color" not in cleared
    assert "avatar_data_url" not in cleared

    # Rejects SVG (XSS risk) and unsupported colors
    with pytest.raises(Invalid):
        projects_svc._sanitize_project_sandbox_config(
            admin,
            {"avatar_data_url": "data:image/svg+xml;base64,PHN2Zz48L3N2Zz4="},
            {},
        )
    with pytest.raises(Invalid):
        projects_svc._sanitize_project_sandbox_config(
            admin,
            {"avatar_color": "neon-magenta"},
            {},
        )

    # Repo avatar import fetches owner.avatar_url and does NOT send Authorization header to CDN host
    fake_repo = ProjectRepository(
        id=42,
        project_id="prj_av",
        backend_id="bck_gh",
        full_name="acme/widget",
        default_branch="main",
        is_primary=True,
    )
    fake_backend = Backend(
        id="bck_gh",
        name="GitHub",
        type=BackendType.GIT,
        provider="github",
        endpoint="https://api.github.com",
    )

    monkeypatch.setattr(
        git_browse,
        "_resolve_repo_and_backend",
        AsyncMock(return_value=(fake_repo, fake_backend, {"token": "ghp_secret_123"})),
    )
    monkeypatch.setattr(
        git_browse,
        "resolve_git_backend_token",
        AsyncMock(return_value="ghp_secret_123"),
    )

    seen_requests: list[tuple[str, dict[str, str]]] = []

    class _FakeResp:
        def __init__(self, status_code: int, *, json_body: Any = None, content: bytes = b"", headers: dict[str, str] | None = None) -> None:
            self.status_code = status_code
            self._json = json_body
            self.content = content
            self.headers = headers or {}

        def json(self) -> Any:
            return self._json

    class _FakeHttpClient:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass

        async def __aenter__(self) -> _FakeHttpClient:
            return self

        async def __aexit__(self, *args: Any) -> None:
            return None

        async def get(self, url: str, headers: dict[str, str] | None = None) -> _FakeResp:
            seen_requests.append((url, dict(headers or {})))
            if "api.github.com/repos/" in url:
                return _FakeResp(
                    200,
                    json_body={"owner": {"avatar_url": "https://avatars.githubusercontent.com/u/99?v=4"}},
                    content=b"{}",
                )
            return _FakeResp(
                200,
                content=b"\x89PNG\r\n\x1a\nfake",
                headers={"content-type": "image/png"},
            )

    monkeypatch.setattr(git_browse.httpx, "AsyncClient", _FakeHttpClient)

    data_url = await git_browse.fetch_repo_avatar_data_url(
        _make_session(), admin, "prj_av", 42
    )
    assert data_url.startswith("data:image/png;base64,")
    assert len(seen_requests) == 2
    assert "Authorization" in seen_requests[0][1]
    assert seen_requests[1][0].endswith("&s=128")
    assert "Authorization" not in seen_requests[1][1]


@pytest.mark.asyncio
async def test_follow_up_seed_config_schema_and_bounded_chaining(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Follow-up settings sanitize cleanly, stage schemas accept suggestions, and auto_chain honors depth caps."""
    from gitseed_common.schemas.runner_output import (
        ExecuteStageOutput,
        ReviewStageOutput,
        SuggestedFollowUpSeed,
    )
    from gitseed_core.services import follow_ups
    from gitseed_core.services.errors import Invalid
    from gitseed_core.services.projects import _sanitize_project_sandbox_config

    admin = _make_user("usr_fu_admin", org_role=OrgRole.ADMIN)

    # 1. Config sanitization & validation
    cleaned = _sanitize_project_sandbox_config(
        admin,
        {
            "follow_up_mode": "auto_chain",
            "follow_up_max_per_seed": 3,
            "follow_up_max_chain_depth": 2,
        },
        {},
    )
    assert cleaned["follow_up_mode"] == "auto_chain"
    assert cleaned["follow_up_max_per_seed"] == 3
    assert cleaned["follow_up_max_chain_depth"] == 2

    with pytest.raises(Invalid):
        _sanitize_project_sandbox_config(admin, {"follow_up_mode": "infinite"}, {})
    with pytest.raises(Invalid):
        _sanitize_project_sandbox_config(admin, {"follow_up_max_per_seed": 5}, {})
    with pytest.raises(Invalid):
        _sanitize_project_sandbox_config(admin, {"follow_up_max_chain_depth": 25}, {})

    # 0 = unlimited chain depth is explicitly allowed
    unlimited_cfg = _sanitize_project_sandbox_config(
        admin, {"follow_up_max_chain_depth": 0}, {}
    )
    assert unlimited_cfg["follow_up_max_chain_depth"] == 0

    # Project-wide fuzzy title deduplication catches reworded sibling follow-ups without false positives
    assert follow_ups.titles_substantially_match(
        "Add CSV and JSON export", "CSV / JSON export support"
    )
    assert not follow_ups.titles_substantially_match(
        "Add CSV and JSON export", "Add OAuth PKCE authentication"
    )

    # 2. ExecuteStageOutput & ReviewStageOutput accept suggested_follow_ups with priority
    rev = ReviewStageOutput(
        approved=True,
        findings=[],
        summary_comment="Looks good with one follow-up idea.",
        suggested_follow_ups=[
            SuggestedFollowUpSeed(
                title="Add rate-limit metrics",
                description="Expose Prometheus counters for 429 responses.",
                rationale="Helps alert on abuse without bloating this PR.",
                priority="high",
            )
        ],
    )
    assert len(rev.suggested_follow_ups) == 1
    assert rev.suggested_follow_ups[0].priority == "high"

    exe = ExecuteStageOutput(
        summary_comment="Implemented feature cleanly.",
        suggested_follow_ups=[SuggestedFollowUpSeed(title="Refactor legacy helper")],
    )
    assert exe.suggested_follow_ups[0].priority == "medium"

    # 3. process_completed_seed_follow_ups respects auto_chain depth cap
    project = _make_project("prj_fu")
    project.sandbox_config = {
        "follow_up_mode": "auto_chain",
        "follow_up_max_per_seed": 1,
        "follow_up_max_chain_depth": 2,
    }
    seed = _make_seed("sed_fu_parent", project.id)
    seed.status = SeedStatus.MERGED
    seed.created_by = admin.id

    session = _make_session()
    session.get = AsyncMock(
        side_effect=lambda _model, ident: project if ident == project.id else admin
    )
    monkeypatch.setattr(
        follow_ups,
        "_collect_raw_suggestions",
        AsyncMock(
            return_value=[
                {
                    "index": 0,
                    "title": "Add rate-limit metrics",
                    "description": "Expose counters",
                    "rationale": "Observability",
                    "priority": "high",
                    "source_stage": "review",
                    "run_id": "run_1",
                    "dismissed": False,
                    "planted_seed_id": None,
                    "planted_seed_number": None,
                    "planted_seed_status": None,
                },
                {
                    "index": 1,
                    "title": "Second suggestion beyond max_per_seed",
                    "description": "Should be skipped",
                    "rationale": None,
                    "priority": "low",
                    "source_stage": "review",
                    "run_id": "run_1",
                    "dismissed": False,
                    "planted_seed_id": None,
                    "planted_seed_number": None,
                    "planted_seed_status": None,
                },
            ]
        ),
    )

    recorded_staged_flags: list[bool] = []

    async def _fake_create_child(
        _sess: Any,
        *,
        parent_seed: Any,
        actor: Any,
        suggestion: dict[str, Any],
        staged: bool,
    ) -> Any:
        del parent_seed, actor
        recorded_staged_flags.append(staged)
        child = _make_seed("sed_fu_child", project.id)
        child.number = 42
        child.title = str(suggestion["title"])
        child.status = SeedStatus.STAGED if staged else SeedStatus.QUEUED
        return child

    monkeypatch.setattr(follow_ups, "_create_linked_follow_up_seed", _fake_create_child)

    # Depth 0 < 2 -> auto_chain queues (staged=False), capped at max_per_seed=1
    monkeypatch.setattr(
        follow_ups, "compute_follow_up_chain_depth", AsyncMock(return_value=0)
    )
    created_chain = await follow_ups.process_completed_seed_follow_ups(session, seed)
    assert len(created_chain) == 1
    assert recorded_staged_flags == [False]

    # Depth 2 >= 2 -> depth cap reached -> falls back to staged=True (no runaway loop)
    recorded_staged_flags.clear()
    monkeypatch.setattr(
        follow_ups, "compute_follow_up_chain_depth", AsyncMock(return_value=2)
    )
    created_capped = await follow_ups.process_completed_seed_follow_ups(session, seed)
    assert len(created_capped) == 1
    assert recorded_staged_flags == [True]

    # Depth 5 with follow_up_max_chain_depth=0 (unlimited) -> still auto-chains (staged=False)
    project.sandbox_config["follow_up_max_chain_depth"] = 0
    recorded_staged_flags.clear()
    monkeypatch.setattr(
        follow_ups, "compute_follow_up_chain_depth", AsyncMock(return_value=5)
    )
    created_unlimited = await follow_ups.process_completed_seed_follow_ups(session, seed)
    assert len(created_unlimited) == 1
    assert recorded_staged_flags == [False]








