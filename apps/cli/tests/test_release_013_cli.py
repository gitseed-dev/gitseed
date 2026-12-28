from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest
from gitseed_cli import config as cli_config
from gitseed_cli.client import GitSeedClient
from gitseed_cli.main import app
from typer.testing import CliRunner

runner = CliRunner()
NOW_ISO = datetime(2026, 12, 12, 12, 0, 0, tzinfo=UTC).isoformat()


def _stage_policy_payload(stage: str = "ideate", agent_id: str = "agt_ideator") -> dict[str, Any]:
    return {
        "stage": stage,
        "enabled": True,
        "agent_id": agent_id,
        "requires_approval": True,
        "min_approvers": 1,
        "min_approver_role": "developer",
        "allow_auto_approve": True,
        "allow_self_approval": True,
        "allow_second_opinions": True,
        "max_attempts": 3,
        "timeout_minutes": 30,
        "overridden_fields": [],
        "updated_at": NOW_ISO,
        "updated_by": "usr_admin",
    }


def _policy_definition_payload(
    policy_id: str,
    slug: str,
    name: str,
    *,
    is_org_default: bool = False,
) -> dict[str, Any]:
    return {
        "id": policy_id,
        "slug": slug,
        "name": name,
        "description": f"{name} SDLC stage policy",
        "is_org_default": is_org_default,
        "source_backend_id": None,
        "project_count": 1,
        "stages": [_stage_policy_payload("ideate")],
        "archived_at": None,
        "created_at": NOW_ISO,
        "created_by": "usr_admin",
        "updated_at": NOW_ISO,
        "updated_by": "usr_admin",
    }


def test_cli_013_tracks_policies_and_members(monkeypatch: pytest.MonkeyPatch) -> None:
    recorded: list[tuple[str, str, str, Any]] = []

    def handler(req: httpx.Request) -> httpx.Response:
        body: Any = json.loads(req.content.decode("utf-8")) if req.content else None
        recorded.append((req.method, req.url.path, req.url.query.decode("utf-8"), body))

        if req.url.path in ("/api/v1/projects/api", "/api/v1/projects/prj_01hapi") and req.method == "GET":
            return httpx.Response(
                200,
                json={
                    "id": "prj_01hapi",
                    "slug": "api",
                    "name": "Core API",
                    "description": "",
                    "visibility": "private",
                    "monthly_budget": "500.00",
                    "seed_budget_cap": "25.00",
                    "seed_counter": 10,
                    "archived_at": None,
                    "my_role": "maintainer",
                    "created_at": NOW_ISO,
                    "updated_at": NOW_ISO,
                },
            )
        if req.url.path in (
            "/api/v1/projects/api/policies",
            "/api/v1/projects/prj_01hapi/policies",
        ) and req.method == "GET":
            return httpx.Response(
                200,
                json=[
                    {
                        "policy_id": "plc_default00000",
                        "policy_slug": "default",
                        "policy_name": "Default",
                        "is_default": True,
                        "position": 0,
                    },
                    {
                        "policy_id": "plc_frontier0000",
                        "policy_slug": "frontier",
                        "policy_name": "Frontier",
                        "is_default": False,
                        "position": 1,
                    },
                ],
            )
        if req.url.path == "/api/v1/policies/definitions" and req.method == "GET":
            return httpx.Response(
                200,
                json=[
                    _policy_definition_payload("plc_default00000", "default", "Default", is_org_default=True),
                    _policy_definition_payload("plc_frontier0000", "frontier", "Frontier"),
                ],
            )
        if req.url.path == "/api/v1/policies/projects/api" and req.method == "GET":
            return httpx.Response(
                200,
                json=[_stage_policy_payload("ideate", "agt_frontier_ideator")],
            )
        if req.url.path == "/api/v1/agents" and req.method == "GET":
            return httpx.Response(
                200,
                json=[
                    {
                        "id": "agt_frontier_ideator",
                        "handle": "frontier-ideator",
                        "name": "Frontier Ideator",
                        "kind": "stage",
                        "template": "ideator",
                        "instructions": "Ideate.",
                        "runtime": "claude-code",
                        "model": "claude-opus-4-6",
                        "skills": [],
                        "tools": [],
                        "enabled": True,
                        "archived_at": None,
                        "created_at": NOW_ISO,
                        "updated_at": NOW_ISO,
                    }
                ],
            )
        if req.url.path == "/api/v1/seeds" and req.method == "POST":
            return httpx.Response(
                201,
                json={
                    "id": "sed_013new",
                    "project_id": "prj_01hapi",
                    "number": 11,
                    "title": body["title"],
                    "description": body.get("description", ""),
                    "specification": body.get("specification", ""),
                    "acceptance_criteria": body.get("acceptance_criteria", []),
                    "stage": body.get("stage") or "ideate",
                    "status": "queued",
                    "autonomy": body.get("autonomy", "supervised"),
                    "workflow_track": body.get("workflow_track", "streamlined"),
                    "policy_id": body.get("policy_id"),
                    "policy_name": "Frontier",
                    "budget_cap": None,
                    "spent": "0.00",
                    "checkpoint_approved_through": "0.00",
                    "tags": [],
                    "created_by": "usr_admin",
                    "created_at": NOW_ISO,
                    "updated_at": NOW_ISO,
                },
            )
        if req.url.path == "/api/v1/users" and req.method == "GET":
            return httpx.Response(
                200,
                json=[
                    {
                        "id": "usr_designer1",
                        "email": "designer@gitseed.dev",
                        "name": "Dana Designer",
                        "preferred_name": "Dana",
                        "org_role": "member",
                        "status": "active",
                        "preferences": {},
                        "last_active_at": NOW_ISO,
                        "created_at": NOW_ISO,
                    }
                ],
            )
        if req.url.path == "/api/v1/projects/api/members" and req.method == "GET":
            return httpx.Response(
                200,
                json=[
                    {
                        "id": 1,
                        "project_id": "prj_01hapi",
                        "user_id": "usr_designer1",
                        "email": "designer@gitseed.dev",
                        "name": "Dana Designer",
                        "preferred_name": "Dana",
                        "role": "developer",
                        "role_preset": "product_designer",
                        "allowed_stages": ["ideate"],
                        "approvable_stages": ["ideate"],
                        "created_at": NOW_ISO,
                        "created_by": "usr_admin",
                        "updated_at": NOW_ISO,
                    }
                ],
            )
        if req.url.path == "/api/v1/projects/api/members" and req.method == "POST":
            return httpx.Response(
                201,
                json={
                    "id": 1,
                    "project_id": "prj_01hapi",
                    "user_id": body["user_id"],
                    "email": "designer@gitseed.dev",
                    "name": "Dana Designer",
                    "preferred_name": "Dana",
                    "role": body["role"],
                    "role_preset": body.get("role_preset"),
                    "allowed_stages": body.get("allowed_stages", ["ideate"]),
                    "approvable_stages": body.get("allowed_stages", ["ideate"]),
                    "created_at": NOW_ISO,
                    "created_by": "usr_admin",
                    "updated_at": NOW_ISO,
                },
            )
        if req.url.path == "/api/v1/projects/api/members/usr_designer1" and req.method == "PATCH":
            return httpx.Response(
                200,
                json={
                    "id": 1,
                    "project_id": "prj_01hapi",
                    "user_id": "usr_designer1",
                    "email": "designer@gitseed.dev",
                    "name": "Dana Designer",
                    "preferred_name": "Dana",
                    "role": body["role"],
                    "role_preset": body.get("role_preset"),
                    "allowed_stages": body.get("allowed_stages"),
                    "approvable_stages": body.get("allowed_stages") or [],
                    "created_at": NOW_ISO,
                    "created_by": "usr_admin",
                    "updated_at": NOW_ISO,
                },
            )
        if req.url.path == "/api/v1/projects/api/members/usr_designer1" and req.method == "DELETE":
            return httpx.Response(204)

        return httpx.Response(404, json={"detail": f"Not found: {req.method} {req.url.path}"})

    mock_client = GitSeedClient(
        "http://api.test",
        token="gsp_test",
        default_project="api",
        transport=httpx.MockTransport(handler),
    )
    monkeypatch.setattr(cli_config, "make_client", lambda _ctx: mock_client)
    monkeypatch.setattr("gitseed_cli.commands.member.make_client", lambda _ctx: mock_client)
    monkeypatch.setattr("gitseed_cli.commands.resources.make_client", lambda _ctx: mock_client)

    # 1. Create seed with --track streamlined --policy frontier
    res_create = runner.invoke(
        app,
        [
            "create",
            "seed",
            "Add Bedrock provider",
            "-p",
            "api",
            "--track",
            "streamlined",
            "--policy",
            "frontier",
        ],
    )
    assert res_create.exit_code == 0, res_create.output
    seed_posts = [r for r in recorded if r[0] == "POST" and r[1] == "/api/v1/seeds"]
    assert len(seed_posts) == 1
    assert seed_posts[0][3]["workflow_track"] == "streamlined"
    assert seed_posts[0][3]["policy_id"] == "plc_frontier0000"

    # 2. List top-level Named Policies and inspect stage policies for --policy frontier
    res_poldefs = runner.invoke(app, ["get", "policy-definitions"])
    assert res_poldefs.exit_code == 0, res_poldefs.output
    assert "frontier" in res_poldefs.output
    assert "Default" in res_poldefs.output

    res_pol = runner.invoke(app, ["get", "policies", "--policy", "frontier", "-p", "api"])
    assert res_pol.exit_code == 0, res_pol.output
    assert "@frontier-ideator" in res_pol.output
    pol_gets = [r for r in recorded if r[0] == "GET" and r[1] == "/api/v1/policies/projects/api"]
    assert pol_gets[-1][2] == "policy_id=plc_frontier0000"

    # 3. Manage project members and per-gate approval scopes
    res_mem_list = runner.invoke(app, ["member", "list", "-p", "api"])
    assert res_mem_list.exit_code == 0, res_mem_list.output
    assert "product_designer" in res_mem_list.output

    res_mem_add = runner.invoke(
        app,
        ["member", "add", "designer@gitseed.dev", "-p", "api", "--preset", "product_designer"],
    )
    assert res_mem_add.exit_code == 0, res_mem_add.output
    mem_posts = [r for r in recorded if r[0] == "POST" and r[1] == "/api/v1/projects/api/members"]
    assert mem_posts[-1][3] == {
        "user_id": "usr_designer1",
        "role": "developer",
        "role_preset": "product_designer",
    }

    res_mem_upd = runner.invoke(
        app,
        ["member", "update", "designer@gitseed.dev", "-p", "api", "--stages", "ideate,plan,review"],
    )
    assert res_mem_upd.exit_code == 0, res_mem_upd.output
    mem_patches = [
        r for r in recorded if r[0] == "PATCH" and r[1] == "/api/v1/projects/api/members/usr_designer1"
    ]
    assert mem_patches[-1][3] == {
        "role": "developer",
        "role_preset": "custom",
        "allowed_stages": ["ideate", "plan", "review"],
    }

    res_mem_reset = runner.invoke(
        app,
        ["member", "update", "designer@gitseed.dev", "-p", "api", "--reset-scopes"],
    )
    assert res_mem_reset.exit_code == 0, res_mem_reset.output
    mem_patches = [
        r for r in recorded if r[0] == "PATCH" and r[1] == "/api/v1/projects/api/members/usr_designer1"
    ]
    assert mem_patches[-1][3] == {
        "role": "developer",
        "role_preset": None,
        "allowed_stages": None,
    }

    res_mem_rm = runner.invoke(app, ["member", "remove", "designer@gitseed.dev", "-p", "api"])
    assert res_mem_rm.exit_code == 0, res_mem_rm.output

