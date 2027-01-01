"""Approvals use the seed's own policy, cover exact commits, and are recorded in the receipt."""

from __future__ import annotations

import dataclasses
import subprocess
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest
from gitseed_common.enums import (
    ActivityType,
    ActorType,
    ApprovalDecision,
    BackendType,
    ProjectRole,
    RunStatus,
    SeedAutonomy,
    SeedStage,
    SeedStatus,
)
from gitseed_core.models.activity import Activity
from gitseed_core.models.approval import Approval
from gitseed_core.models.backend import Backend
from gitseed_core.models.project import Project, ProjectRepository
from gitseed_core.models.run import Run
from gitseed_core.models.seed import Seed
from gitseed_core.models.user import User
from gitseed_core.services import (
    git_merge,
    git_pr_providers,
    receipts,
    runner_bridge,
    runs,
    seeds,
    session_workspace,
)
from gitseed_core.services.errors import Conflict, Invalid
from gitseed_runner.gitsafe import SECRET_SCAN_RULES

from conftest import (
    _exec_result,
    _make_policy,
    _make_project,
    _make_run,
    _make_seed,
    _make_session,
    _make_user,
    _now,
)

BRANCH = "gitseed/alpha-project/seed-1"
REPO = "acme/alpha"
NAMED_POLICY = "plc_strict"


def _git(cwd: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-c", "user.name=T", "-c", "user.email=t@example.com", *args],
        cwd=cwd,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


class Remote:
    """A bare repository with `main` and a seed branch, plus a clone that pushes to it."""

    def __init__(self, root: Path) -> None:
        self.bare = root / "remote.git"
        self.work = root / "work"
        root.mkdir(exist_ok=True)
        _git(root, "init", "-q", "--bare", "--initial-branch=main", str(self.bare))
        _git(root, "clone", "-q", str(self.bare), str(self.work))
        _git(self.work, "checkout", "-q", "-B", "main")
        self.push("main", "README.md")
        _git(self.work, "checkout", "-q", "-b", BRANCH)
        self.push(BRANCH, "feature.py")

    def push(self, branch: str, name: str) -> str:
        (self.work / name).write_text(f"{name}\n", encoding="utf-8")
        _git(self.work, "add", "-A")
        _git(self.work, "commit", "-q", "-m", f"Add {name}")
        _git(self.work, "push", "-q", "origin", f"HEAD:refs/heads/{branch}")
        return self.head(branch)

    def head(self, branch: str) -> str:
        return _git(self.bare, "rev-parse", f"refs/heads/{branch}")

    def files_on_main(self) -> list[str]:
        return _git(self.bare, "ls-tree", "--name-only", "main").splitlines()


class World:
    """A seed waiting at Merge, whose session returns rows by the model each query selects."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, remote: Remote) -> None:
        self.remote = remote
        self.project = _make_project("prj_integrity")
        self.seed = _make_seed("sed_integrity", self.project.id)
        self.seed.number = 1
        self.seed.stage = SeedStage.MERGE
        self.seed.status = SeedStatus.AWAITING_APPROVAL
        self.seed.autonomy = SeedAutonomy.SUPERVISED
        self.seed.policy_id = NAMED_POLICY
        self.seed.stage_entered_at = _now() - timedelta(hours=1)
        self.backend = Backend(
            id="bnd_local", name="Local", type=BackendType.GIT, provider="local", enabled=True
        )
        repo = ProjectRepository(
            id=1,
            project_id=self.project.id,
            backend_id=self.backend.id,
            full_name=REPO,
            default_branch="main",
            is_primary=True,
        )
        self.users = {u: _make_user(u) for u in ("usr_a", "usr_b")}
        self.rows: dict[Any, list[Any]] = {ProjectRepository: [repo]}
        self.session = _make_session()
        self.session.execute = AsyncMock(side_effect=self._execute)
        self.session.get = AsyncMock(side_effect=self._get)
        self.session.add = MagicMock(side_effect=self._add)
        self.default_policy = dataclasses.replace(
            _make_policy(SeedStage.MERGE, self.project.id),
            requires_approval=True,
            min_approvers=1,
            allow_auto_approve=False,
            allow_self_approval=True,
        )
        self.named_policy = dataclasses.replace(self.default_policy, min_approvers=2)
        self.stage_policies: dict[SeedStage, Any] = {}

        async def _policy(
            _session: Any,
            _project_id: str,
            stage: SeedStage = SeedStage.MERGE,
            *,
            policy_id: str | None = None,
        ) -> Any:
            if stage in self.stage_policies:
                return self.stage_policies[stage]
            base = self.named_policy if policy_id == NAMED_POLICY else self.default_policy
            return dataclasses.replace(base, stage=stage)

        for module in (git_merge, seeds, runs, receipts):
            monkeypatch.setattr(module, "get_effective_stage_policy", _policy)
        monkeypatch.setattr(
            git_merge, "_build_authenticated_git_url", lambda *_: str(remote.bare)
        )
        ready = AsyncMock(return_value=self.pr_info)
        for module in (git_merge, seeds, runs):
            monkeypatch.setattr(module, "check_seed_pull_request_status", ready)
        monkeypatch.setattr(seeds, "get_seed", AsyncMock(return_value=self.seed))
        monkeypatch.setattr(
            seeds,
            "_require_seed_developer",
            AsyncMock(return_value=(self.project, ProjectRole.MAINTAINER)),
        )
        monkeypatch.setattr(seeds, "get_project_member", AsyncMock(return_value=None))

    @property
    def pr_info(self) -> dict[str, Any]:
        return {"state": "open", "ready_to_merge": True, "merged": False}

    def _add(self, row: Any) -> None:
        self.rows.setdefault(type(row), []).append(row)

    async def _execute(self, stmt: Any, *_: Any, **__: Any) -> Any:
        entity = stmt.column_descriptions[0]["entity"]
        rows = self.rows.get(entity, [])
        return _exec_result(scalars_all=list(rows), scalar_one_or_none=rows[-1] if rows else None)

    async def _get(self, model: Any, ident: Any) -> Any:
        return {
            Seed: self.seed,
            Project: self.project,
            Backend: self.backend,
            User: self.users.get(str(ident)),
        }.get(model)

    async def approve(self, user_id: str) -> Approval:
        return await seeds.create_approval(
            self.session, self.users[user_id], self.seed.id, decision=ApprovalDecision.APPROVED
        )

    def add_run(
        self,
        stage: SeedStage,
        head: str,
        *,
        approved: bool | None = None,
    ) -> Run:
        run = _make_run(f"run_{stage.value}", self.seed.id)
        run.stage = stage
        run.status = RunStatus.SUCCEEDED
        run.created_at = _now()
        run.output = {"_broker": {"remote_seed_heads": {REPO: head}}}
        if stage == SeedStage.REVIEW:
            run.output["approved"] = True if approved is None else approved
        # Newest first, like the queries under test
        self.rows.setdefault(Run, []).insert(0, run)
        return run

    def disable_review(self) -> None:
        self.stage_policies[SeedStage.REVIEW] = dataclasses.replace(
            self.named_policy, stage=SeedStage.REVIEW, enabled=False
        )

    def allow_automatic_merge(self) -> None:
        self.named_policy = dataclasses.replace(self.named_policy, requires_approval=False)


@pytest.fixture
def remote(tmp_path: Path) -> Remote:
    return Remote(tmp_path / "git")


@pytest.fixture
def world(monkeypatch: pytest.MonkeyPatch, remote: Remote) -> World:
    return World(monkeypatch, remote)


@pytest.mark.asyncio
async def test_auto_merge_uses_the_seeds_named_policy(world: World) -> None:
    await world.approve("usr_a")
    assert world.seed.status == SeedStatus.AWAITING_APPROVAL

    merged = await git_merge.maybe_auto_merge_ready_pr(
        world.session, world.seed, world.project, pr_info=world.pr_info
    )
    assert merged is False
    assert "feature.py" not in world.remote.files_on_main()

    await world.approve("usr_b")
    assert str(world.seed.status) == "merged"
    assert "feature.py" in world.remote.files_on_main()


@pytest.mark.asyncio
async def test_commit_pushed_after_approval_needs_approval_again(world: World) -> None:
    first = await world.approve("usr_a")
    assert first.snapshot["commit_heads"] == {REPO: world.remote.head(BRANCH)}

    world.remote.push(BRANCH, "sneaky.py")
    await world.approve("usr_b")
    assert world.seed.status == SeedStatus.AWAITING_APPROVAL
    assert "sneaky.py" not in world.remote.files_on_main()

    await world.approve("usr_a")
    assert str(world.seed.status) == "merged"
    assert "sneaky.py" in world.remote.files_on_main()


@pytest.mark.asyncio
async def test_commit_pushed_after_review_blocks_automatic_merge(world: World) -> None:
    world.allow_automatic_merge()
    reviewed = world.remote.head(BRANCH)
    world.add_run(SeedStage.REVIEW, reviewed)
    # The Merge run starts after the push, so it sees the new commit
    world.add_run(SeedStage.MERGE, world.remote.push(BRANCH, "sneaky.py"))

    merged = await git_merge.maybe_auto_merge_ready_pr(
        world.session, world.seed, world.project, pr_info=world.pr_info
    )
    assert merged is False
    assert world.seed.status == SeedStatus.AWAITING_APPROVAL
    assert "approve" in str(world.seed.blocked_reason).lower()
    assert world.remote.files_on_main() == ["README.md"]


@pytest.mark.asyncio
async def test_merge_run_does_not_merge_unreviewed_commit(world: World) -> None:
    world.allow_automatic_merge()
    world.add_run(SeedStage.REVIEW, world.remote.head(BRANCH))
    run = world.add_run(SeedStage.MERGE, world.remote.push(BRANCH, "sneaky.py"))
    world.seed.status = SeedStatus.RUNNING

    await runs.advance_seed_after_succeeded_run(
        world.session, seed=world.seed, run=run, pol=world.named_policy
    )
    assert world.seed.status == SeedStatus.AWAITING_APPROVAL
    assert "approve" in str(world.seed.blocked_reason).lower()
    assert world.remote.files_on_main() == ["README.md"]


@pytest.mark.asyncio
async def test_unchanged_branch_merges_automatically(world: World) -> None:
    world.allow_automatic_merge()
    head = world.remote.head(BRANCH)
    world.add_run(SeedStage.REVIEW, head)
    world.add_run(SeedStage.MERGE, head)

    assert await git_merge.maybe_auto_merge_ready_pr(
        world.session, world.seed, world.project, pr_info=world.pr_info
    )
    assert str(world.seed.status) == "merged"
    assert "feature.py" in world.remote.files_on_main()


@pytest.mark.asyncio
async def test_without_review_the_merge_run_commit_is_used(world: World) -> None:
    """When Review is enabled, a stale Review refuses auto-merge; when Review is disabled, Merge's commit is used."""
    world.allow_automatic_merge()
    world.add_run(SeedStage.REVIEW, world.remote.head(BRANCH))
    new_head = world.remote.push(BRANCH, "fix.py")
    world.add_run(SeedStage.EXECUTE, "")
    world.add_run(SeedStage.MERGE, new_head)

    # Review is still enabled, so Merge cannot bypass the missing Review
    assert not await git_merge.maybe_auto_merge_ready_pr(
        world.session, world.seed, world.project, pr_info=world.pr_info
    )
    assert "fix.py" not in world.remote.files_on_main()

    # When the seed's policy disables Review, the Merge run's commit is used
    world.disable_review()
    assert await git_merge.maybe_auto_merge_ready_pr(
        world.session, world.seed, world.project, pr_info=world.pr_info
    )
    assert "fix.py" in world.remote.files_on_main()


def test_cli_merge_refuses_a_different_commit(remote: Remote) -> None:
    approved = remote.head(BRANCH)
    newer = remote.push(BRANCH, "sneaky.py")
    with pytest.raises(Conflict, match="approve"):
        git_merge._merge_seed_branch_via_cli(
            str(remote.bare), "main", BRANCH, approved_head=approved
        )
    assert remote.head(BRANCH) == newer
    assert git_merge._merge_seed_branch_via_cli(
        str(remote.bare), "main", BRANCH, approved_head=newer
    )
    assert "sneaky.py" in remote.files_on_main()


APPROVED = "a" * 40
NEWER = "b" * 40


async def _merge_via_provider(
    provider: str, head: str, *, approved_head: str | None = APPROVED
) -> tuple[list[tuple[str, dict[str, Any]]], tuple[bool, str | None]]:
    """Merge an open pull request at `head`; return the merge requests sent and the result."""
    sent: list[tuple[str, dict[str, Any]]] = []
    listing: Any = {
        "github": [
            {
                "number": 7,
                "state": "open",
                "base": {"ref": "main"},
                "head": {"ref": BRANCH, "sha": head},
            }
        ],
        "gitlab": [{"iid": 7, "state": "opened", "target_branch": "main", "sha": head}],
        "bitbucket": {
            "values": [
                {
                    "id": 7,
                    "state": "OPEN",
                    "source": {"commit": {"hash": head[:12]}},
                    "destination": {"branch": {"name": "main"}},
                }
            ]
        },
    }[provider]

    def _handle(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(200, json=listing)
        if request.method == "DELETE":
            return httpx.Response(204)
        import json

        sent.append((request.url.path, json.loads(request.content)))
        return httpx.Response(200, json={"sha": "c" * 40, "merge_commit": {"hash": "c" * 40}})

    async with httpx.AsyncClient(transport=httpx.MockTransport(_handle)) as client:
        result = await git_pr_providers.merge_provider_pull_request(
            client,
            provider=provider,
            backend=Backend(id="b", name="b", type=BackendType.GIT, provider=provider),
            repo=ProjectRepository(
                project_id="p", backend_id="b", full_name=REPO, default_branch="main"
            ),
            token="tok",
            seed_branch=BRANCH,
            default_branch="main",
            merge_label=BRANCH,
            approved_head=approved_head,
        )
    return sent, result


@pytest.mark.asyncio
@pytest.mark.parametrize("provider", ["github", "gitlab", "bitbucket"])
async def test_provider_merge_is_limited_to_the_approved_commit(provider: str) -> None:
    sent, (merged, _) = await _merge_via_provider(provider, APPROVED)
    assert merged and len(sent) == 1
    if provider != "bitbucket":  # Bitbucket's merge API has no expected-commit field
        assert sent[0][1]["sha"] == APPROVED

    with pytest.raises(Conflict, match="approve"):
        await _merge_via_provider(provider, NEWER)
    with pytest.raises(Conflict, match="approve"):
        await _merge_via_provider(provider, APPROVED, approved_head=None)


def test_session_secret_rules_match_the_runner() -> None:
    session_rules = {n: p.pattern for n, p in session_workspace._SESSION_SECRET_SCAN_RULES}
    assert session_rules == {n: p.pattern for n, p in SECRET_SCAN_RULES}


def test_session_push_with_stripe_key_is_refused() -> None:
    key = "sk_" + "live_" + "4eC39HqLyjWDarjtT1zdp7dc"
    with pytest.raises(Invalid, match="stripe_api_key"):
        session_workspace._validate_session_push_governance(
            [{"path": "src/pay.py", "status": "modified"}],
            {"src/pay.py": f'KEY = "{key}"\n'.encode()},
        )


@pytest.mark.asyncio
async def test_receipt_lists_approved_and_merged_commits_and_session_pushes(
    world: World,
) -> None:
    head = world.remote.head(BRANCH)
    world.rows[Activity] = [
        Activity(
            id=1,
            type=ActivityType.STAGE_CHANGED,
            actor_type=ActorType.USER,
            actor_id="usr_a",
            project_id=world.project.id,
            seed_id=world.seed.id,
            data={"reason": "code_edited", "commit_sha": head, "changed_files": 3},
            occurred_at=_now() - timedelta(minutes=5),
        )
    ]
    await world.approve("usr_a")
    await world.approve("usr_b")
    envelope = await receipts.build_seed_governance_receipt(world.session, world.seed.id)
    receipt = envelope["receipt"]

    public_key = receipts.get_receipt_signing_public_key_info()["public_key_pem"]
    assert receipts.verify_governance_receipt(envelope, public_key)
    assert [a["commit_heads"] for a in receipt["approvals"]] == [{REPO: head}, {REPO: head}]
    assert receipt["merge"]["commit_heads"] == {REPO: head}
    assert receipt["merge"]["merge_commit_sha"] == world.remote.head("main")
    push = receipt["session_pushes"][0]
    assert (push["commit_sha"], push["changed_files"], push["pushed_by"]) == (head, 3, "usr_a")


@pytest.mark.asyncio
async def test_session_push_that_opens_a_seed_is_recorded(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        session_workspace.seeds_service, "create_seed", AsyncMock(return_value=world.seed)
    )
    monkeypatch.setattr(
        session_workspace, "_authenticated_push_url", AsyncMock(return_value=("url", "tok"))
    )
    monkeypatch.setattr(session_workspace, "push_changes_to_branch", lambda **_: APPROVED)
    monkeypatch.setattr(session_workspace, "is_auto_create_pr_enabled", lambda _: False)
    await session_workspace.push_session_to_seed(
        world.session,
        world.users["usr_a"],
        world.project,
        repository_id=None,
        base_ref="main",
        head_sha="",
        changes=[{"path": "a.py", "status": "added"}],
        files={"a.py": b"x = 1\n"},
        title="From session",
        summary="Adds a",
        acceptance_criteria=["a exists"],
        session_label="session",
    )
    pushes = [
        a.data for a in world.rows[Activity] if a.data and a.data.get("reason") == "code_edited"
    ]
    assert [p["commit_sha"] for p in pushes] == [APPROVED]


@pytest.mark.asyncio
async def test_policy_lookups_pass_the_seeds_policy(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    lookup = AsyncMock(return_value=SimpleNamespace(agent_id="agt_named"))
    monkeypatch.setattr(git_merge, "get_effective_stage_policy", lookup)
    author = await git_merge._resolve_automated_comment_author(
        world.session, world.seed, world.project, SeedStage.MERGE
    )
    assert author == (ActorType.AGENT, "agt_named")
    assert lookup.await_args is not None
    assert lookup.await_args.kwargs["policy_id"] == NAMED_POLICY


class _PolicyLookup(Exception):
    """Raised by the stubbed lookup, so a test ends once it knows which policy was asked for."""


@pytest.mark.asyncio
@pytest.mark.parametrize("caller", ["ci_remediation", "finalize_context", "session_push"])
async def test_stage_policy_lookup_uses_the_seeds_policy(
    world: World, monkeypatch: pytest.MonkeyPatch, caller: str
) -> None:
    async def _lookup(*_: Any, policy_id: str | None = None, **__: Any) -> Any:
        raise _PolicyLookup(policy_id)

    module = {
        "ci_remediation": git_merge,
        "finalize_context": runner_bridge,
        "session_push": session_workspace,
    }[caller]
    monkeypatch.setattr(module, "get_effective_stage_policy", _lookup)

    async def _call() -> None:
        if caller == "ci_remediation":
            await git_merge.remediate_seed_if_pr_ci_failing(
                world.session,
                world.seed,
                world.project,
                pr_info={
                    "state": "open",
                    "ci_status": "failing",
                    "head_sha": APPROVED,
                    "failing_checks": ["tests"],
                },
            )
        elif caller == "finalize_context":
            run = world.add_run(SeedStage.EXECUTE, "")
            run.compute_backend_id = None
            monkeypatch.setattr(runner_bridge, "_enforce_endpoint_token_scope", lambda *_: None)
            monkeypatch.setattr(
                runner_bridge,
                "_authenticate_active_run",
                AsyncMock(return_value=(run, world.seed, world.project, None)),
            )
            await runner_bridge.get_runner_finalize_context(world.session, "token")
        else:
            monkeypatch.setattr(
                session_workspace,
                "_authenticated_push_url",
                AsyncMock(return_value=("url", "tok")),
            )
            monkeypatch.setattr(session_workspace, "push_changes_to_branch", lambda **_: APPROVED)
            await session_workspace.push_session_to_seed(
                world.session,
                world.users["usr_a"],
                world.project,
                repository_id=None,
                base_ref="main",
                head_sha="",
                changes=[{"path": "a.py", "status": "added"}],
                files={"a.py": b"x = 1\n"},
                title="From session",
                summary="Adds a",
                acceptance_criteria=[],
                session_label="session",
                target_seed_id=world.seed.id,
            )

    with pytest.raises(_PolicyLookup, match=NAMED_POLICY):
        await _call()


@pytest.mark.asyncio
async def test_multirepo_merge_skips_untouched_repo_with_empty_head(
    world: World, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A multi-repo seed touching only one repo must merge it without failing on untouched repos."""
    untouched = tmp_path / "untouched.git"
    _git(tmp_path, "init", "-q", "--bare", "--initial-branch=main", str(untouched))
    untouched_repo = ProjectRepository(
        id=2,
        project_id=world.project.id,
        backend_id=world.backend.id,
        full_name="acme/untouched",
        default_branch="main",
        is_primary=False,
    )
    world.rows[ProjectRepository].append(untouched_repo)
    monkeypatch.setattr(
        git_merge,
        "_build_authenticated_git_url",
        lambda _b, full_name, _t: str(untouched if full_name == "acme/untouched" else world.remote.bare),
    )

    approved = await git_merge.read_seed_branch_heads(world.session, world.seed)
    assert approved == {REPO: world.remote.head(BRANCH), "acme/untouched": ""}

    merge_sha = await git_merge.merge_seed_branch_into_default(
        world.session, world.seed, approved_heads=approved
    )
    assert merge_sha
    assert "feature.py" in world.remote.files_on_main()


@pytest.mark.asyncio
async def test_gitlab_and_bitbucket_403_merge_rejection_raises_conflict_instead_of_cli_fallback(
    world: World,
) -> None:
    """Non-2xx merge API rejections (e.g. 403) must raise Conflict instead of pushing directly via CLI."""
    repo = world.rows[ProjectRepository][0]
    head = world.remote.head(BRANCH)

    def _gitlab(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(
                200,
                json=[{"iid": 9, "state": "opened", "target_branch": "main", "sha": head}],
            )
        return httpx.Response(403, json={"message": "Forbidden by branch protection"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(_gitlab)) as client:
        with pytest.raises(Conflict, match="GitLab MR !9"):
            await git_pr_providers.merge_provider_pull_request(
                client,
                provider="gitlab",
                backend=world.backend,
                repo=repo,
                token="tok",
                default_branch="main",
                seed_branch=BRANCH,
                merge_label=BRANCH,
                approved_head=head,
            )

    def _bitbucket(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(
                200,
                json={
                    "values": [
                        {
                            "id": 11,
                            "state": "OPEN",
                            "destination": {"branch": {"name": "main"}},
                            "source": {"commit": {"hash": head}},
                        }
                    ]
                },
            )
        return httpx.Response(403, json={"error": {"message": "Merge check failed"}})

    async with httpx.AsyncClient(transport=httpx.MockTransport(_bitbucket)) as client:
        with pytest.raises(Conflict, match="Bitbucket PR #11"):
            await git_pr_providers.merge_provider_pull_request(
                client,
                provider="bitbucket",
                backend=world.backend,
                repo=repo,
                token="tok",
                default_branch="main",
                seed_branch=BRANCH,
                merge_label=BRANCH,
                approved_head=head,
            )


@pytest.mark.asyncio
async def test_legacy_unpinned_merge_approval_sets_blocked_reason_and_unreadable_remote_fails_approval(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Pre-0.1.4 unpinned approvals surface a blocked_reason; unreachable remotes fail closed."""
    world.named_policy = dataclasses.replace(world.named_policy, min_approvers=1)
    world.rows[Approval] = [
        Approval(
            id="apr_legacy_013",
            seed_id=world.seed.id,
            stage=SeedStage.MERGE,
            snapshot={"title": world.seed.title},  # no commit_heads (0.1.3 upgrade)
            decision=ApprovalDecision.APPROVED,
            automatic=False,
            decided_by=world.users["usr_a"].id,
            approver_role=ProjectRole.MAINTAINER,
            created_at=_now(),
        )
    ]
    merged = await git_merge.maybe_auto_merge_ready_pr(
        world.session, world.seed, world.project, pr_info=world.pr_info
    )
    assert merged is False
    assert world.seed.blocked_reason is not None
    assert "re-approve" in world.seed.blocked_reason

    monkeypatch.setattr(git_merge, "_ls_remote_branch", lambda *_a, **_kw: None)
    with pytest.raises(Conflict, match="Could not read branch"):
        await seeds.create_approval(
            world.session,
            world.users["usr_a"],
            world.seed.id,
            decision=ApprovalDecision.APPROVED,
        )


@pytest.mark.asyncio
async def test_multi_repo_auto_merge_skips_untouched_repo_via_reviewed_heads(
    world: World, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Automatic merge (approved_heads from get_reviewed_commit_heads, which omits untouched repos) skips untouched repos cleanly."""
    untouched = tmp_path / "untouched-auto.git"
    _git(tmp_path, "init", "-q", "--bare", "--initial-branch=main", str(untouched))
    untouched_repo = ProjectRepository(
        id=2,
        project_id=world.project.id,
        backend_id=world.backend.id,
        full_name="acme/untouched-auto",
        default_branch="main",
        is_primary=False,
    )
    world.rows[ProjectRepository].append(untouched_repo)
    monkeypatch.setattr(
        git_merge,
        "_build_authenticated_git_url",
        lambda _b, full_name, _t: str(untouched if full_name == "acme/untouched-auto" else world.remote.bare),
    )

    head = world.remote.head(BRANCH)
    world.add_run(SeedStage.REVIEW, head)
    world.named_policy = dataclasses.replace(
        world.named_policy, requires_approval=False, allow_auto_approve=True
    )

    # get_reviewed_commit_heads omits acme/untouched-auto (not even "")
    reviewed_heads = await git_merge.get_reviewed_commit_heads(
        world.session, world.seed, review_enabled=True
    )
    assert reviewed_heads == {REPO: head}
    assert "acme/untouched-auto" not in reviewed_heads

    merge_sha = await git_merge.merge_seed_branch_into_default(
        world.session, world.seed, approved_heads=reviewed_heads
    )
    assert merge_sha is not None
    assert "feature.py" in world.remote.files_on_main()


@pytest.mark.asyncio
async def test_tasks_cannot_be_mutated_on_merged_or_closed_seeds(
    world: World,
) -> None:
    """Merged and closed seeds lock task creation, edits, and deletion to preserve receipt integrity."""
    from gitseed_core.models.seed import SeedTask

    task = SeedTask(
        id="tsk_locked_1",
        seed_id=world.seed.id,
        position=0,
        title="Original task",
        description="Do work",
    )
    world.rows[SeedTask] = [task]
    for terminal_status in (SeedStatus.MERGED, SeedStatus.CLOSED):
        world.seed.status = terminal_status
        with pytest.raises(Conflict, match="Cannot add tasks"):
            await seeds.create_task(
                world.session, world.users["usr_a"], world.seed.id, title="Post-merge task"
            )
        with pytest.raises(Conflict, match="Cannot modify tasks"):
            await seeds.update_task(
                world.session,
                world.users["usr_a"],
                world.seed.id,
                task.id,
                title="Tampered title",
            )
        with pytest.raises(Conflict, match="Cannot delete tasks"):
            await seeds.delete_task(
                world.session, world.users["usr_a"], world.seed.id, task.id
            )
