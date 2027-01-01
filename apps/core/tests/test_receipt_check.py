"""The receipt check: GitSeed keeps the receipt current, and the GitHub Action enforces it."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock

import httpx
import pytest
from gitseed_common.enums import OrgRole, SeedStage, SeedStatus
from gitseed_core.models.seed import Seed
from gitseed_core.services import git_merge, git_pr_providers, receipts, scheduler, seeds, webhooks
from test_approval_integrity import BRANCH, REPO, World, remote, world  # noqa: F401

from conftest import _now

ACTION = Path(__file__).parents[3] / ".github/actions/verify-receipt/verify.cjs"
MARKER = git_pr_providers.GOVERNANCE_RECEIPT_MARKER

# Runs the action's script against a fake GitHub, with the real CLI from this environment.
DRIVER = """
const { spawnSync } = require('node:child_process')
const input = JSON.parse(require('node:fs').readFileSync(0, 'utf8'))
const statuses = []
const github = {
  paginate: async () => input.comments.map((body) => ({ body })),
  rest: {
    issues: { listComments: null },
    pulls: { get: async () => ({ data: input.pr }) },
    repos: { createCommitStatus: async (s) => statuses.push(s) },
  },
}
const exec = {
  getExecOutput: async (_uv, args) => {
    const cli = args.slice(args.indexOf('gitseed') + 1)
    return spawnSync(input.python, ['-m', 'gitseed_cli.main', ...cli], { encoding: 'utf8' })
  },
}
const [owner, repo] = input.repository.split('/')
const context = { repo: { owner, repo }, payload: { issue: { number: 7 } }, serverUrl: 'https://github.test', runId: 1 }
const core = { info() {}, warning: (m) => console.error(m) }
require(input.action).run({ github, context, core, exec }).then(() => console.log(JSON.stringify(statuses)))
"""


def _run_action(
    world: World,  # noqa: F811
    comments: list[str],
    *,
    base: str = "main",
    head: str | None = None,
    public_key: str | None = None,
) -> tuple[str, str]:
    """Run the action on a pull request with `comments`; return the status it sets."""
    head = head or world.remote.head(BRANCH)
    key = public_key or receipts.get_receipt_signing_public_key_info()["public_key_pem"]
    action_env = {
        "PUBLIC_KEY": key,
        "PATH": "/usr/bin:/bin",
        "RUNNER_TEMP": str(world.remote.work.parent),
    }
    if os.name == "nt":
        for win_key in ("SystemRoot", "TEMP", "TMP"):
            if os.environ.get(win_key):
                action_env[win_key] = os.environ[win_key]
    result = subprocess.run(
        [shutil.which("node") or "node", "-e", DRIVER],
        input=json.dumps(
            {
                "action": str(ACTION),
                "python": sys.executable,
                "repository": REPO,
                "comments": comments,
                "pr": {
                    "state": "open",
                    "head": {"ref": BRANCH, "sha": head},
                    "base": {"ref": base},
                    "number": 7,
                },
            }
        ),
        env=action_env,
        capture_output=True,
        text=True,
        check=True,
    )
    [status] = json.loads(result.stdout)
    assert status["sha"] == head
    assert status["context"] == git_pr_providers.RECEIPT_CHECK_NAME
    return status["state"], status["description"]


async def _comment(world: World) -> str:  # noqa: F811
    envelope = await receipts.build_seed_governance_receipt(world.session, world.seed.id)
    return git_pr_providers.format_governance_receipt_comment(envelope)


@pytest.mark.skipif(shutil.which("node") is None, reason="needs Node.js")
class TestAction:
    @pytest.mark.asyncio
    async def test_passes_for_the_reviewed_commit_only(self, world: World) -> None:  # noqa: F811
        world.add_run(SeedStage.REVIEW, world.remote.head(BRANCH))
        comment = await _comment(world)

        assert _run_action(world, ["Nice work!", comment]) == (
            "success",
            _run_action(world, [comment])[1],
        )
        assert _run_action(world, [comment], base="production") == (
            "failure",
            "Reviewed for merging into main, not production.",
        )

        world.remote.push(BRANCH, "sneaky.py")
        state, detail = _run_action(world, [comment])
        assert state == "failure"
        assert "hasn't passed Review" in detail

    @pytest.mark.asyncio
    async def test_fails_without_a_genuine_receipt(self, world: World) -> None:  # noqa: F811
        head = world.remote.head(BRANCH)
        world.add_run(SeedStage.REVIEW, "a" * 40)
        comment = await _comment(world)
        forged = comment.replace("a" * 40, head)

        assert _run_action(world, ["LGTM"]) == (
            "failure",
            "No receipt found on this pull request.",
        )
        assert _run_action(world, [forged])[0] == "failure"
        assert "Tamper detected" in _run_action(world, [forged])[1]
        # A forged receipt can't replace, or block, the genuine one
        assert "aaaaaaa" in _run_action(world, [forged, comment])[1]

    @pytest.mark.asyncio
    async def test_fails_with_another_servers_key(self, world: World) -> None:  # noqa: F811
        world.add_run(SeedStage.REVIEW, world.remote.head(BRANCH))
        comment = await _comment(world)
        own = receipts.get_receipt_signing_public_key_info()["public_key_pem"]
        other = receipts.get_receipt_signing_public_key_info("another-server-key" * 3)[
            "public_key_pem"
        ]
        assert _run_action(world, [comment], public_key=other)[0] == "failure"
        # Both keys can be pinned while the signing key is being changed
        assert _run_action(world, [comment], public_key=other + own)[0] == "success"

    @pytest.mark.asyncio
    async def test_older_receipt_cannot_override_a_newer_one(
        self, world: World  # noqa: F811
    ) -> None:
        world.add_run(SeedStage.REVIEW, world.remote.head(BRANCH))
        approved = await _comment(world)
        world.seed.stage = SeedStage.EXECUTE
        sent_back = await _comment(world)
        for comments in ([approved, sent_back], [sent_back, approved]):
            assert _run_action(world, comments) == (
                "failure",
                "This change hasn't passed Review yet.",
            )

    @pytest.mark.asyncio
    async def test_forged_comment_flood_cannot_eclipse_genuine_receipt(
        self, world: World  # noqa: F811
    ) -> None:
        """25+ spoofed comments with future or missing generated_at must not crowd out the signed receipt."""
        world.add_run(SeedStage.REVIEW, world.remote.head(BRANCH))
        genuine = await _comment(world)
        forged_future = [
            f'{MARKER}\n```json\n'
            + json.dumps(
                {
                    "receipt": {
                        "seed": {"branch_name": BRANCH},
                        "generated_at": f"9999-12-31T23:59:{i:02d}Z",
                    },
                    "canonical_json": "{}",
                    "signature": "A" * 86,
                }
            )
            + "\n```"
            for i in range(25)
        ]
        forged_missing_ts = (
            f'{MARKER}\n```json\n'
            + json.dumps(
                {
                    "receipt": {"seed": {"branch_name": BRANCH}},
                    "canonical_json": "{}",
                    "signature": "B" * 86,
                }
            )
            + "\n```"
        )
        state, _detail = _run_action(world, [*forged_future, forged_missing_ts, genuine])
        assert state == "success"

    @pytest.mark.asyncio
    async def test_compacted_receipt_and_replayed_tampered_envelope_do_not_fail_check(
        self, world: World  # noqa: F811
    ) -> None:
        """Compacted receipts (no canonical_json) still rank as verified, and earlier tampered replays cannot shadow genuine receipts."""
        world.add_run(SeedStage.REVIEW, "a" * 40)
        older_uncompacted = await _comment(world)

        world.add_run(SeedStage.REVIEW, world.remote.head(BRANCH))
        envelope = await receipts.build_seed_governance_receipt(world.session, world.seed.id)
        compacted_env = {k: v for k, v in envelope.items() if k != "canonical_json"}
        compacted_comment = (
            f"{MARKER}\n<details>\n\n```json\n"
            + json.dumps(compacted_env, separators=(",", ":"), sort_keys=True)
            + "\n```\n</details>"
        )

        # Compacted newer receipt must win over an older uncompacted receipt AND forged flood
        forged_flood = [
            f"{MARKER}\n```json\n"
            + json.dumps(
                {
                    "receipt": {
                        "seed": {"branch_name": BRANCH},
                        "generated_at": f"9999-12-31T23:59:{i:02d}Z",
                    },
                    "signature": "A" * 86,
                }
            )
            + "\n```"
            for i in range(25)
        ]
        state, _detail = _run_action(
            world, [older_uncompacted, *forged_flood, compacted_comment]
        )
        assert state == "success"

        # Earlier comment replaying the genuine signature with a tampered key_id or algorithm
        # must not deduplicate out GitSeed's genuine comment later in the thread.
        tampered_key_id = {**envelope, "key_id": "deadbeefdeadbeef"}
        tampered_alg = {**envelope, "algorithm": "RSA"}
        replay_key_comment = f"{MARKER}\n```json\n{json.dumps(tampered_key_id)}\n```"
        replay_alg_comment = f"{MARKER}\n```json\n{json.dumps(tampered_alg)}\n```"
        genuine_comment = git_pr_providers.format_governance_receipt_comment(envelope)
        state2, _detail2 = _run_action(
            world, [replay_key_comment, replay_alg_comment, genuine_comment]
        )
        assert state2 == "success"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("stage", "status", "listed"),
    [
        (SeedStage.REVIEW, SeedStatus.AWAITING_APPROVAL, False),
        (SeedStage.MERGE, SeedStatus.AWAITING_APPROVAL, True),
        (SeedStage.MERGE, SeedStatus.MERGED, True),
        (SeedStage.MERGE, SeedStatus.CLOSED, False),
        (SeedStage.EXECUTE, SeedStatus.QUEUED, False),
    ],
)
async def test_receipt_lists_reviewed_commits_only_after_review(
    world: World, stage: SeedStage, status: SeedStatus, listed: bool  # noqa: F811
) -> None:
    head = world.remote.head(BRANCH)
    world.add_run(SeedStage.REVIEW, head)
    world.seed.stage, world.seed.status = stage, status
    envelope = await receipts.build_seed_governance_receipt(world.session, world.seed.id)
    assert envelope["receipt"]["reviewed_commits"] == (
        [{"repository": REPO, "commit_sha": head, "base_branch": "main"}] if listed else []
    )


@pytest.mark.asyncio
async def test_rejected_review_advanced_to_merge_does_not_pass_review(
    world: World,  # noqa: F811
) -> None:
    """A Review run that returned approved=False must not count as passed Review after advance_seed."""
    head = world.remote.head(BRANCH)
    world.seed.stage = SeedStage.REVIEW
    world.seed.status = SeedStatus.AWAITING_APPROVAL
    review_run = world.add_run(SeedStage.REVIEW, head)
    review_run.output["approved"] = False

    admin = world.users["usr_a"]
    admin.org_role = OrgRole.ADMIN
    await seeds.advance_seed(world.session, admin, world.seed.id, target_stage=SeedStage.MERGE)

    assert world.seed.stage == SeedStage.MERGE
    envelope = await receipts.build_seed_governance_receipt(world.session, world.seed.id)
    assert envelope["receipt"]["reviewed_commits"] == []


@pytest.mark.asyncio
async def test_skipping_enabled_review_to_merge_does_not_pass_review(
    world: World,  # noqa: F811
) -> None:
    """Skipping an enabled Review with advance_seed and running Merge must not count as passed Review."""
    head = world.remote.head(BRANCH)
    world.seed.stage = SeedStage.EXECUTE
    world.seed.status = SeedStatus.AWAITING_APPROVAL
    world.add_run(SeedStage.EXECUTE, head)

    admin = world.users["usr_a"]
    admin.org_role = OrgRole.ADMIN
    await seeds.advance_seed(world.session, admin, world.seed.id, target_stage=SeedStage.MERGE)
    world.add_run(SeedStage.MERGE, head)

    assert world.seed.stage == SeedStage.MERGE
    envelope = await receipts.build_seed_governance_receipt(world.session, world.seed.id)
    assert envelope["receipt"]["reviewed_commits"] == []


@pytest.fixture
def receipt_sync(world: World, monkeypatch: pytest.MonkeyPatch) -> Iterator[AsyncMock]:  # noqa: F811
    monkeypatch.setattr(scheduler, "_LAST_RECEIPT_SYNC_AT", None)
    monkeypatch.setattr(scheduler, "_EXTERNAL_PR_CHECK_INTERVAL", _now() - _now())
    monkeypatch.setattr(scheduler, "_POSTED_RECEIPTS", {})
    monkeypatch.setattr(scheduler, "_RECEIPT_RETRY_AT", {})
    world.rows[Seed] = [world.seed]
    sync = AsyncMock(return_value=True)
    monkeypatch.setattr(scheduler, "sync_seed_receipt_comments", sync)
    yield sync


@pytest.mark.asyncio
async def test_receipt_is_posted_again_only_when_it_says_something_new(
    world: World, receipt_sync: AsyncMock  # noqa: F811
) -> None:
    head = world.remote.head(BRANCH)
    world.add_run(SeedStage.REVIEW, head).finished_at = _now()
    running = world.add_run(SeedStage.MERGE, head)
    running.finished_at = None
    await scheduler._sync_receipt_comments(world.session)
    assert receipt_sync.await_count == 1

    # A running stage's spend changes all the time
    running.input_tokens = 5000
    await scheduler._sync_receipt_comments(world.session)
    assert receipt_sync.await_count == 1

    # Sent back to Execute: the receipt must stop vouching for the commit
    world.seed.stage = SeedStage.EXECUTE
    await scheduler._sync_receipt_comments(world.session)
    assert receipt_sync.await_count == 2
    assert receipt_sync.await_args is not None
    assert receipt_sync.await_args.kwargs["envelope"]["receipt"]["reviewed_commits"] == []


@pytest.mark.asyncio
async def test_failed_receipt_post_is_tried_again_later(
    world: World, receipt_sync: AsyncMock  # noqa: F811
) -> None:
    receipt_sync.return_value = False
    await scheduler._sync_receipt_comments(world.session)
    await scheduler._sync_receipt_comments(world.session)
    assert receipt_sync.await_count == 1

    scheduler._RECEIPT_RETRY_AT[world.seed.id] = _now()
    receipt_sync.return_value = True
    await scheduler._sync_receipt_comments(world.session)
    assert receipt_sync.await_count == 2


@pytest.mark.asyncio
async def test_sync_posts_to_the_pull_request(
    world: World, monkeypatch: pytest.MonkeyPatch  # noqa: F811
) -> None:
    world.backend.provider = "github"
    post = AsyncMock(return_value={"id": "1"})
    monkeypatch.setattr(git_merge, "sync_seed_governance_receipt_comment", post)
    monkeypatch.setattr(git_merge, "resolve_git_backend_token", AsyncMock(return_value="tok"))
    monkeypatch.setattr(git_merge, "decrypt_secrets", lambda _: {})
    status = AsyncMock(return_value={"number": 7, "provider": "github"})
    monkeypatch.setattr(git_merge, "check_seed_pull_request_status", status)

    assert await git_merge.sync_seed_receipt_comments(world.session, world.seed, world.project)
    assert post.await_args is not None
    assert post.await_args.kwargs["pr_number"] == 7

    post.return_value = None
    assert not await git_merge.sync_seed_receipt_comments(world.session, world.seed, world.project)
    status.return_value = {"number": None}
    assert not await git_merge.sync_seed_receipt_comments(world.session, world.seed, world.project)


@pytest.mark.asyncio
async def test_receipt_comment_skips_comments_it_cannot_edit(world: World) -> None:  # noqa: F811
    """Someone else's comment with the marker must not make GitSeed post a new receipt every time."""
    edited: list[str] = []

    def _github(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(200, json=[{"id": i, "body": MARKER} for i in (1, 2)])
        edited.append(f"{request.method} {request.url.path.rsplit('/', 1)[-1]}")
        return httpx.Response(403 if request.url.path.endswith("/1") else 200, json={"id": 2})

    async with httpx.AsyncClient(transport=httpx.MockTransport(_github)) as client:
        result = await git_pr_providers.sync_seed_governance_receipt_comment(
            client,
            provider="github",
            backend=world.backend,
            repo=(await world.session.execute(_select_repo())).scalars().all()[0],
            token="t",
            pr_number=7,
            envelope={"receipt": {}},
        )
    assert result == {"id": "2", "updated": True, "provider": "github"}
    assert edited == ["PATCH 1", "PATCH 2"]


@pytest.mark.asyncio
async def test_receipt_comment_paginates_across_github_gitlab_and_bitbucket(
    world: World,  # noqa: F811
) -> None:
    """Receipt comments past the first 100 comments are found and updated in place on every host."""
    repo = (await world.session.execute(_select_repo())).scalars().all()[0]

    # GitHub: Link header pagination
    gh_calls: list[str] = []

    def _github(request: httpx.Request) -> httpx.Response:
        gh_calls.append(f"{request.method} {request.url.path}?{request.url.query.decode()}")
        if request.method == "GET":
            if "page=2" not in str(request.url):
                next_link = f'<https://api.github.com/repos/{REPO}/issues/7/comments?per_page=100&page=2>; rel="next"'
                return httpx.Response(
                    200,
                    json=[{"id": i, "body": "chatter"} for i in range(1, 101)],
                    headers={"Link": next_link},
                )
            return httpx.Response(200, json=[{"id": 105, "body": MARKER}])
        return httpx.Response(200, json={"id": 105})

    async with httpx.AsyncClient(transport=httpx.MockTransport(_github)) as client:
        res = await git_pr_providers.sync_seed_governance_receipt_comment(
            client,
            provider="github",
            backend=world.backend,
            repo=repo,
            token="t",
            pr_number=7,
            envelope={"receipt": {}},
        )
    assert res == {"id": "105", "updated": True, "provider": "github"}
    assert not any(c.startswith("POST ") for c in gh_calls)

    # GitLab: X-Next-Page pagination + skip uneditable marker comment
    gl_edits: list[str] = []

    def _gitlab(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            page = request.url.params.get("page", "1")
            if page == "1":
                return httpx.Response(
                    200,
                    json=[{"id": 1, "body": MARKER}],
                    headers={"X-Next-Page": "2"},
                )
            return httpx.Response(200, json=[{"id": 202, "body": MARKER}])
        gl_edits.append(f"{request.method} {request.url.path.rsplit('/', 1)[-1]}")
        return httpx.Response(403 if request.url.path.endswith("/1") else 200, json={"id": 202})

    async with httpx.AsyncClient(transport=httpx.MockTransport(_gitlab)) as client:
        res_gl = await git_pr_providers.sync_seed_governance_receipt_comment(
            client,
            provider="gitlab",
            backend=world.backend,
            repo=repo,
            token="t",
            pr_number=7,
            envelope={"receipt": {}},
        )
    assert res_gl == {"id": "202", "updated": True, "provider": "gitlab"}
    assert gl_edits == ["PUT 1", "PUT 202"]

    # Bitbucket: next URL pagination + skip uneditable marker comment
    bb_edits: list[str] = []

    def _bitbucket(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            if "page=2" not in str(request.url):
                return httpx.Response(
                    200,
                    json={
                        "values": [{"id": 1, "content": {"raw": MARKER}}],
                        "next": f"https://api.bitbucket.org/2.0/repositories/{REPO}/pullrequests/7/comments?pagelen=100&page=2",
                    },
                )
            return httpx.Response(
                200,
                json={"values": [{"id": 303, "content": {"raw": MARKER}}]},
            )
        bb_edits.append(f"{request.method} {request.url.path.rsplit('/', 1)[-1]}")
        return httpx.Response(403 if request.url.path.endswith("/1") else 200, json={"id": 303})

    async with httpx.AsyncClient(transport=httpx.MockTransport(_bitbucket)) as client:
        res_bb = await git_pr_providers.sync_seed_governance_receipt_comment(
            client,
            provider="bitbucket",
            backend=world.backend,
            repo=repo,
            token="t",
            pr_number=7,
            envelope={"receipt": {}},
        )
    assert res_bb == {"id": "303", "updated": True, "provider": "bitbucket"}
    assert bb_edits == ["PUT 1", "PUT 303"]


@pytest.mark.asyncio
async def test_oversized_receipt_rejection_logs_specific_reason(
    world: World,  # noqa: F811
    caplog: pytest.LogCaptureFixture,
) -> None:
    """When GitHub rejects an oversized receipt comment, GitSeed logs that specific reason."""
    repo = (await world.session.execute(_select_repo())).scalars().all()[0]

    def _github(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(200, json=[])
        return httpx.Response(
            422,
            json={"message": "Validation Failed: Body is too long (maximum is 65536 characters)"},
        )

    huge_envelope = {
        "receipt": {"note": "x" * 70_000},
        "signature": "sig",
        "key_id": "kid",
        "algorithm": "Ed25519",
    }
    with caplog.at_level("WARNING", logger="uvicorn.error"):
        async with httpx.AsyncClient(transport=httpx.MockTransport(_github)) as client:
            res = await git_pr_providers.sync_seed_governance_receipt_comment(
                client,
                provider="github",
                backend=world.backend,
                repo=repo,
                token="t",
                pr_number=7,
                envelope=huge_envelope,
            )
    assert res is None
    assert any("too large" in rec.message for rec in caplog.records)
    assert any("required receipt check cannot pass" in rec.message for rec in caplog.records)


def _select_repo() -> Any:
    from gitseed_core.models.project import ProjectRepository
    from sqlmodel import select

    return select(ProjectRepository)


@pytest.mark.asyncio
async def test_long_receipt_fits_in_a_github_comment(world: World) -> None:  # noqa: F811
    world.add_run(SeedStage.REVIEW, world.remote.head(BRANCH))
    for i in range(70):
        run = world.add_run(SeedStage.EXECUTE, "")
        run.id = f"run_{i:040}"
    comment = await _comment(world)
    assert len(comment) < 65_536
    envelope = json.loads(comment.split("```json\n")[1].split("\n```")[0])
    key = receipts.get_receipt_signing_public_key_info()["public_key_pem"]
    assert receipts.verify_governance_receipt(envelope, key)


def _checks(state: str, ci: str) -> tuple[list[dict[str, Any]], list[str], int, int, int]:
    name = git_pr_providers.RECEIPT_CHECK_NAME
    done = {"status": "completed", "conclusion": "failure"}
    return git_pr_providers._parse_github_checks(
        status_resp=httpx.Response(
            200, json={"statuses": [{"context": name, "state": state, "description": "Why"}]}
        ),
        checks_resp=httpx.Response(
            200, json={"check_runs": [{"name": f"{name} job", **done}, {**done, "name": "t", "conclusion": ci}]}
        ),
    )


def test_receipt_check_blocks_merging_but_is_not_ci() -> None:
    items, failing_checks, failing, passing, pending = _checks("failure", "success")
    assert (failing_checks, failing, passing, pending) == ([], 0, 1, 0)

    def _ready(items: list[dict[str, Any]]) -> tuple[str | None, bool]:
        return git_pr_providers._github_merge_readiness(
            pr={},
            pr_number=7,
            is_merged=False,
            state_raw="open",
            changes_requested_by=[],
            ci_status="passing",
            ci_summary=None,
            mergeable_state="blocked" if items[-1]["status"] != "passed" else "clean",
            has_conflicts=False,
            review_status="none",
            receipt_check=items[-1],
        )

    reason, ready = _ready(items)
    assert not ready
    assert "receipt check hasn't passed on GitHub PR #7: Why." in str(reason)
    assert _ready(_checks("success", "success")[0]) == (None, True)
    # Real CI failures still count
    assert _checks("success", "failure")[2] == 1


@pytest.mark.asyncio
async def test_failed_receipt_check_does_not_start_a_repair_run(
    world: World, monkeypatch: pytest.MonkeyPatch  # noqa: F811
) -> None:
    monkeypatch.setattr(
        webhooks, "_find_seed_by_number_or_tag", AsyncMock(return_value=world.seed)
    )
    repair = AsyncMock(return_value="ci_remediation_queued")
    monkeypatch.setattr(webhooks, "_handle_ci_failure_remediation", repair)

    async def _deliver(name: str) -> str:
        response = await webhooks._handle_github_ci_event(
            world.session,
            world.project,
            payload={"workflow_run": {"name": name, "conclusion": "failure", "head_branch": BRANCH}},
            event="workflow_run",
            wh={},
        )
        return str(response.action)

    for name in (git_pr_providers.RECEIPT_CHECK_NAME, "GitSeed receipt job"):
        assert await _deliver(name) == "ignored_receipt_check"
    repair.assert_not_awaited()
    await _deliver("CI")
    repair.assert_awaited_once()


@pytest.mark.asyncio
async def test_receipt_comment_is_not_delivered_to_the_seed(
    world: World, monkeypatch: pytest.MonkeyPatch  # noqa: F811
) -> None:
    sync = AsyncMock(return_value="comment_synced")
    monkeypatch.setattr(webhooks, "_sync_webhook_comment_to_seed", sync)
    monkeypatch.setattr(
        webhooks, "_find_seed_by_number_or_tag", AsyncMock(return_value=world.seed)
    )

    async def _deliver(body: str) -> str:
        response = await webhooks._deliver_comment_to_seed(
            world.session,
            world.project,
            provider="github",
            event="issue_comment",
            seed_number=1,
            issue_tag=None,
            sender="gitseed",
            comment_body=body,
            html_url=None,
        )
        return str(response.action)

    assert await _deliver(f'{MARKER}\n"comment": "@coder please fix this"') == "ignored_receipt"
    sync.assert_not_awaited()
    await _deliver("@coder please fix this")
    sync.assert_awaited_once()


@pytest.mark.asyncio
async def test_receipt_comment_does_not_overwrite_spoofed_marker_or_duplicate_on_list_error(
    world: World,  # noqa: F811
) -> None:
    """When syncing a signed receipt, GitSeed skips spoofed marker comments and aborts if GET fails."""
    world.add_run(SeedStage.REVIEW, world.remote.head(BRANCH))
    envelope = await receipts.build_seed_governance_receipt(world.session, world.seed.id)
    repo = (await world.session.execute(_select_repo())).scalars().all()[0]

    # 1. Spoofed marker comment posted before GitSeed's first sync must be skipped, not PATCHed
    methods: list[str] = []

    def _github_spoofed(request: httpx.Request) -> httpx.Response:
        methods.append(f"{request.method} {request.url.path}")
        if request.method == "GET":
            return httpx.Response(
                200,
                json=[{"id": 1, "body": f"{MARKER}\n```json\n{{\"receipt\": {{}}}}\n```"}],
            )
        return httpx.Response(201, json={"id": 99})

    async with httpx.AsyncClient(transport=httpx.MockTransport(_github_spoofed)) as client:
        res = await git_pr_providers.sync_seed_governance_receipt_comment(
            client,
            provider="github",
            backend=world.backend,
            repo=repo,
            token="t",
            pr_number=7,
            envelope=envelope,
        )
    assert res == {"id": "99", "updated": False, "provider": "github"}
    assert not any(m.startswith("PATCH ") for m in methods)
    assert any(m.startswith("POST ") for m in methods)

    # 2. Failed GET list request must abort rather than POSTing a duplicate receipt comment
    post_called = False

    def _github_500(request: httpx.Request) -> httpx.Response:
        nonlocal post_called
        if request.method == "POST":
            post_called = True
        return httpx.Response(500, json={"message": "Internal error"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(_github_500)) as client:
        res_err = await git_pr_providers.sync_seed_governance_receipt_comment(
            client,
            provider="github",
            backend=world.backend,
            repo=repo,
            token="t",
            pr_number=7,
            envelope=envelope,
        )
    assert res_err is None
    assert post_called is False


@pytest.mark.asyncio
async def test_receipt_comment_skips_foreign_user_replaying_valid_receipt(
    world: World,  # noqa: F811
) -> None:
    """A third-party PR comment copying GitSeed's signed receipt must not be PATCHed in place."""
    world.add_run(SeedStage.REVIEW, world.remote.head(BRANCH))
    envelope = await receipts.build_seed_governance_receipt(world.session, world.seed.id)
    genuine_body = git_pr_providers.format_governance_receipt_comment(envelope)
    repo = (await world.session.execute(_select_repo())).scalars().all()[0]

    # 1. PAT token: GET /user returns gitseed-bot, so comment by attacker is skipped
    patched_ids: list[str] = []

    def _github_pat(request: httpx.Request) -> httpx.Response:
        if request.method == "GET" and request.url.path == "/user":
            return httpx.Response(200, json={"login": "gitseed-bot"})
        if request.method == "GET":
            return httpx.Response(
                200,
                json=[
                    {"id": 10, "user": {"login": "attacker", "type": "User"}, "body": genuine_body},
                    {"id": 11, "user": {"login": "gitseed-bot", "type": "User"}, "body": genuine_body},
                ],
            )
        if request.method == "PATCH":
            patched_ids.append(request.url.path.rsplit("/", 1)[-1])
            return httpx.Response(200, json={"id": 11})
        return httpx.Response(201, json={"id": 99})

    async with httpx.AsyncClient(transport=httpx.MockTransport(_github_pat)) as client:
        res = await git_pr_providers.sync_seed_governance_receipt_comment(
            client,
            provider="github",
            backend=world.backend,
            repo=repo,
            token="t",
            pr_number=7,
            envelope=envelope,
        )
    assert res == {"id": "11", "updated": True, "provider": "github"}
    assert patched_ids == ["11"]

    # 2. GitHub App token: human User comment is skipped, Bot comment is updated
    patched_ids.clear()

    def _github_app(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(
                200,
                json=[
                    {"id": 20, "user": {"login": "attacker", "type": "User"}, "body": genuine_body},
                    {"id": 21, "user": {"login": "gitseed[bot]", "type": "Bot"}, "body": genuine_body},
                ],
            )
        if request.method == "PATCH":
            patched_ids.append(request.url.path.rsplit("/", 1)[-1])
            return httpx.Response(200, json={"id": 21})
        return httpx.Response(201, json={"id": 99})

    async with httpx.AsyncClient(transport=httpx.MockTransport(_github_app)) as client:
        res_app = await git_pr_providers.sync_seed_governance_receipt_comment(
            client,
            provider="github-app",
            backend=world.backend,
            repo=repo,
            token="t",
            pr_number=7,
            envelope=envelope,
        )
    assert res_app == {"id": "21", "updated": True, "provider": "github"}
    assert patched_ids == ["21"]
