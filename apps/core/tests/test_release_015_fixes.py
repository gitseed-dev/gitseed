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
