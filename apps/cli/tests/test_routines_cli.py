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
NOW_ISO = datetime(2026, 12, 5, 18, 0, 0, tzinfo=UTC).isoformat()


def _routine_payload(enabled: bool = True) -> dict[str, Any]:
    return {
        "id": "rtn_01hsweep1234",
        "project_id": "prj_01hapi",
        "name": "Nightly Security Sweep",
        "slug": "nightly-security-sweep",
        "description": "Audit lockfiles",
        "enabled": enabled,
        "agent_id": "agt_01harchitect",
        "additional_skills": [],
        "additional_tools": [],
        "gitseed_mcp_mode": "read_only",
        "seed_start_mode": "staged",
        "max_seeds_per_run": 3,
        "workspace_mode": "read_only",
        "ref": "main",
        "skip_if_repo_unchanged": True,
        "prompt": "Audit lockfiles",
        "input_schema": [],
        "schedule_cron": "0 2 * * 1-5",
        "schedule_summary": "At 02:00, Monday through Friday",
        "timezone": "America/Los_Angeles",
        "next_run_at": NOW_ISO,
        "overlap_policy": "skip",
        "timeout_minutes": 30,
        "max_attempts": 1,
        "max_cost_per_run": "2.00",
        "auto_pause_after_failures": 5,
        "consecutive_failures": 0,
        "last_run_at": NOW_ISO,
        "last_run_status": "succeeded",
        "last_outcome": "nominal",
        "state_watermark": {},
        "active_run_id": None,
        "recent_runs": [],
        "total_runs": 4,
        "total_cost": "0.18",
        "created_by": "usr_01hadmin",
        "archived_at": None,
        "archived_by": None,
        "created_at": NOW_ISO,
        "updated_at": NOW_ISO,
    }


def _routine_run_payload(status: str = "queued") -> dict[str, Any]:
    return {
        "id": "rrn_01hrun123456",
        "routine_id": "rtn_01hsweep1234",
        "project_id": "prj_01hapi",
        "trigger": "manual",
        "triggered_by": "usr_01hadmin",
        "attempt": 1,
        "agent_id": "agt_01harchitect",
        "runtime": "opencode",
        "model": "gpt-5.4",
        "compute_backend_id": "bnd_comp",
        "inputs": {"env": "prod"},
        "ref": "release/v1",
        "status": status,
        "outcome": "nominal" if status == "succeeded" else None,
        "summary_markdown": "## Summary\nAll clean.",
        "container_id": None,
        "input_tokens": 120,
        "output_tokens": 40,
        "cost": "0.03",
        "cost_enforcement": "enforced",
        "enforcement": "enforced",
        "enforcement_detail": None,
        "output": {},
        "exit_code": 0 if status == "succeeded" else None,
        "error": None,
        "log_path": None,
        "started_at": NOW_ISO,
        "finished_at": NOW_ISO if status == "succeeded" else None,
        "cancelled_by": None,
        "created_at": NOW_ISO,
        "updated_at": NOW_ISO,
    }


def test_routine_cli_subcommands(monkeypatch: pytest.MonkeyPatch) -> None:
    recorded: list[tuple[str, str, Any]] = []

    def handler(req: httpx.Request) -> httpx.Response:
        body: Any = json.loads(req.content.decode("utf-8")) if req.content else None
        recorded.append((req.method, req.url.path, body))
        if req.url.path == "/api/v1/projects/api" and req.method == "GET":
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
                    "seed_counter": 1,
                    "archived_at": None,
                    "my_role": "maintainer",
                    "created_at": NOW_ISO,
                    "updated_at": NOW_ISO,
                },
            )
        if req.url.path in ("/api/v1/agents", "/api/v1/agents/architect") and req.method == "GET":
            ag = {
                "id": "agt_01harchitect",
                "handle": "architect",
                "name": "Architect",
                "kind": "stage",
                "template": "architect",
                "instructions": "You are @architect.",
                "runtime": "opencode",
                "model": "gpt-5.4",
                "skills": [],
                "tools": [],
                "enabled": True,
                "archived_at": None,
                "created_at": NOW_ISO,
                "updated_at": NOW_ISO,
            }
            return httpx.Response(
                200,
                json=[ag] if req.url.path == "/api/v1/agents" else ag,
            )
        if req.url.path == "/api/v1/projects" and req.method == "GET":
            return httpx.Response(200, json=[])
        if req.url.path == "/api/v1/routines" and req.method == "GET":
            return httpx.Response(200, json=[_routine_payload(True)])
        if req.url.path == "/api/v1/routines" and req.method == "POST":
            return httpx.Response(201, json=_routine_payload(bool(body.get("enabled", True))))
        if req.url.path == "/api/v1/routines/rtn_01hsweep1234" and req.method == "GET":
            return httpx.Response(200, json=_routine_payload(True))
        if req.url.path == "/api/v1/routines/rtn_01hsweep1234" and req.method == "PATCH":
            enabled = bool(body.get("enabled")) if isinstance(body, dict) else True
            return httpx.Response(200, json=_routine_payload(enabled))
        if req.url.path == "/api/v1/routines/rtn_01hsweep1234" and req.method == "DELETE":
            archived = _routine_payload(False)
            archived["archived_at"] = NOW_ISO
            return httpx.Response(200, json=archived)
        if req.url.path == "/api/v1/routines/rtn_01hsweep1234/restore" and req.method == "POST":
            return httpx.Response(200, json=_routine_payload(False))
        if req.url.path == "/api/v1/routines/rtn_01hsweep1234/run" and req.method == "POST":
            return httpx.Response(202, json=_routine_run_payload("queued"))
        if req.url.path == "/api/v1/routines/rtn_01hsweep1234/runs" and req.method == "GET":
            return httpx.Response(200, json=[_routine_run_payload("succeeded")])
        if req.url.path == "/api/v1/routine-runs/rrn_01hrun123456" and req.method == "GET":
            return httpx.Response(200, json=_routine_run_payload("succeeded"))
        if req.url.path == "/api/v1/routine-runs/rrn_01hrun123456/logs" and req.method == "GET":
            return httpx.Response(
                200,
                json={
                    "run_id": "rrn_01hrun123456",
                    "status": "succeeded",
                    "log_tail": "Audit completed cleanly.",
                },
            )
        if req.url.path == "/api/v1/routine-runs/rrn_01hrun123456/cancel" and req.method == "POST":
            return httpx.Response(200, json=_routine_run_payload("cancelled"))
        return httpx.Response(404, json={"detail": "Not found"})

    mock_client = GitSeedClient(
        "http://api.test",
        token="gsp_test",
        default_project="api",
        transport=httpx.MockTransport(handler),
    )
    monkeypatch.setattr(cli_config, "make_client", lambda _ctx: mock_client)
    monkeypatch.setattr("gitseed_cli.commands.routine.make_client", lambda _ctx: mock_client)
    monkeypatch.setattr("gitseed_cli.commands.resources.make_client", lambda _ctx: mock_client)
    monkeypatch.setattr("gitseed_cli.commands.workflow.make_client", lambda _ctx: mock_client)

    res_list = runner.invoke(app, ["routine", "list"])
    assert res_list.exit_code == 0, res_list.output
    assert "rtn_01hsweep1234" in res_list.output
    assert "Nightly" in res_list.output

    res_get = runner.invoke(app, ["routine", "get", "rtn_01hsweep1234", "-o", "json"])
    assert res_get.exit_code == 0
    assert json.loads(res_get.output)["slug"] == "nightly-security-sweep"

    res_run = runner.invoke(
        app,
        [
            "routine",
            "run",
            "rtn_01hsweep1234",
            "--input",
            "env=prod",
            "--input",
            "dry_run=true",
            "--ref",
            "release/v1",
        ],
    )
    assert res_run.exit_code == 0, res_run.output
    assert "rrn_01hrun123456" in res_run.output
    _, _, run_body = next(x for x in recorded if x[1].endswith("/run"))
    assert run_body == {"inputs": {"env": "prod", "dry_run": True}, "ref_override": "release/v1"}

    assert runner.invoke(app, ["routine", "pause", "rtn_01hsweep1234"]).exit_code == 0
    assert runner.invoke(app, ["routine", "resume", "rtn_01hsweep1234"]).exit_code == 0
    assert runner.invoke(app, ["routine", "runs", "rtn_01hsweep1234"]).exit_code == 0

    res_logs = runner.invoke(app, ["routine", "logs", "rrn_01hrun123456"])
    assert res_logs.exit_code == 0
    assert "Audit completed cleanly." in res_logs.output

    res_cancel = runner.invoke(app, ["routine", "cancel", "rrn_01hrun123456"])
    assert res_cancel.exit_code == 0

    # Create, archive, restore via `gitseed routine ...`
    res_create = runner.invoke(
        app,
        [
            "routine",
            "create",
            "Nightly Security Sweep",
            "--agent",
            "@architect",
            "--prompt",
            "Audit lockfiles",
            "--cron",
            "0 2 * * 1-5",
            "--mcp-mode",
            "triage_write",
            "--seed-start-mode",
            "staged",
            "--paused",
        ],
    )
    assert res_create.exit_code == 0, res_create.output
    _, _, create_body = next(x for x in recorded if x[0] == "POST" and x[1] == "/api/v1/routines")
    assert create_body["enabled"] is False
    assert create_body["gitseed_mcp_mode"] == "triage_write"
    assert create_body["seed_start_mode"] == "staged"

    assert runner.invoke(app, ["routine", "archive", "rtn_01hsweep1234"]).exit_code == 0
    assert runner.invoke(app, ["routine", "restore", "rtn_01hsweep1234"]).exit_code == 0

    # Top-level kubectl-style verb parity: get, describe, archive, restore, delete hint, logs, cancel
    res_k_get = runner.invoke(app, ["get", "routines"])
    assert res_k_get.exit_code == 0, res_k_get.output
    assert "Nightly" in res_k_get.output

    res_k_get_wide = runner.invoke(app, ["get", "routines", "-o", "wide"])
    assert res_k_get_wide.exit_code == 0, res_k_get_wide.output
    assert "SLUG" in res_k_get_wide.output and "RUNS" in res_k_get_wide.output

    res_k_desc = runner.invoke(app, ["describe", "routine", "rtn_01hsweep1234"])
    assert res_k_desc.exit_code == 0, res_k_desc.output
    assert "Recent Executions" in res_k_desc.output

    assert runner.invoke(app, ["archive", "routine", "rtn_01hsweep1234"]).exit_code == 0
    assert runner.invoke(app, ["restore", "routine", "rtn_01hsweep1234"]).exit_code == 0

    res_del = runner.invoke(app, ["delete", "routine", "rtn_01hsweep1234"])
    assert res_del.exit_code == 1
    assert "gitseed archive routine" in res_del.output

    res_top_logs = runner.invoke(app, ["logs", "rrn_01hrun123456"])
    assert res_top_logs.exit_code == 0, res_top_logs.output
    assert "Audit completed cleanly." in res_top_logs.output

    res_top_cancel = runner.invoke(app, ["cancel", "rrn_01hrun123456"])
    assert res_top_cancel.exit_code == 0, res_top_cancel.output
    assert "Cancelled routine run" in res_top_cancel.output
