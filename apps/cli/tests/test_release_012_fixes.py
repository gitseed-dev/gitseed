from __future__ import annotations

import json
import tempfile
from datetime import UTC, datetime
from io import StringIO
from pathlib import Path
from typing import Any
from urllib.parse import unquote

import click
import httpx
import pytest
from gitseed_cli import config as cli_config
from gitseed_cli import formatting
from gitseed_cli.client import CLIError, GitSeedClient
from gitseed_cli.commands import resources as resources_pkg
from gitseed_cli.main import app
from gitseed_cli.tui import TUIController, TUIState, render_tui_frame, run_tui
from gitseed_cli.tui import state as tui_state_mod
from gitseed_cli.tui import views as tui_views_mod
from gitseed_common.schemas import (
    ApprovalResponse,
    RoutineRecentRunSummary,
    RoutineResponse,
    RoutineRunResponse,
    RunResponse,
    SeedChangesResponse,
    SeedCommentResponse,
    SeedResponse,
)
from rich.console import Console
from typer.testing import CliRunner

runner = CliRunner()
NOW_ISO = datetime(2026, 12, 6, 12, 0, 0, tzinfo=UTC).isoformat()


def _render_plain(state: TUIState, width: int = 160, height: int = 42) -> str:
    buf = StringIO()
    con = Console(file=buf, width=width, height=height, force_terminal=False, color_system=None)
    con.print(render_tui_frame(state))
    return buf.getvalue()


def test_tui_safe_console_and_views_terminal_sanitization(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    esc_payload = "clean\x1b]52;c;ZWNobyBoYWNr\x07\x1b[2J\x07\x1b_APC\x1b\\text"

    seed = SeedResponse.model_validate(
        {
            "id": "sed_01",
            "project_id": "prj_01",
            "number": 1,
            "title": f"Title {esc_payload}",
            "description": f"Summary {esc_payload}",
            "specification": f"Spec {esc_payload}",
            "acceptance_criteria": [f"Criterion {esc_payload}"],
            "plan": f"Plan {esc_payload}",
            "blocked_reason": f"Blocked {esc_payload}",
            "stage": "execute",
            "status": "blocked",
            "autonomy": "supervised",
            "budget_cap": "10.00",
            "spent": "1.00",
            "checkpoint_approved_through": "0.00",
            "tags": [],
            "created_by": "usr_01",
            "created_at": NOW_ISO,
            "updated_at": NOW_ISO,
        }
    )
    changes = SeedChangesResponse.model_validate(
        {
            "seed_id": "sed_01",
            "seed_number": 1,
            "repository_id": 1,
            "repository_full_name": "org/repo",
            "base_ref": "main",
            "head_ref": "gitseed/seed-1",
            "total_commits": 1,
            "total_files": 1,
            "total_additions": 2,
            "total_deletions": 0,
            "commits": [],
            "files": [
                {
                    "path": "src/app.py",
                    "status": "modified",
                    "additions": 2,
                    "deletions": 0,
                    "patch": f"@@ -1 +1,2 @@\n+x = '{esc_payload}'\n",
                }
            ],
        }
    )
    approval = ApprovalResponse.model_validate(
        {
            "id": "apr_01",
            "seed_id": "sed_01",
            "stage": "ideate",
            "decision": "approved",
            "decided_by": "usr_01",
            "comment": f"Approved {esc_payload}",
            "created_at": NOW_ISO,
        }
    )
    comment = SeedCommentResponse.model_validate(
        {
            "id": "cmt_01",
            "seed_id": "sed_01",
            "author_type": "user",
            "author_id": "usr_01",
            "stage": "execute",
            "body": f"Comment {esc_payload}",
            "created_at": NOW_ISO,
        }
    )
    run = RunResponse.model_validate(
        {
            "id": "run_01",
            "seed_id": "sed_01",
            "agent_id": "agt_01",
            "stage": "execute",
            "attempt": 1,
            "runtime": "opencode",
            "model": "gpt-5.4",
            "status": "running",
            "output": {"log_tail": f"Run log {esc_payload}"},
            "created_at": NOW_ISO,
        }
    )

    state = TUIState(
        seeds=[seed],
        runs=[run],
        seed_changes=changes,
        seed_approvals=[approval],
        seed_comments=[comment],
        coordinator_reply=f"Coord {esc_payload}",
    )

    for tab in ("overview", "diff", "timeline", "logs"):
        state.active_view = "seeds"
        state.inspector_tab = tab
        out = _render_plain(state)
        assert "\x1b" not in out
        assert "cleantext" in out

    state.active_view = "runs"
    runs_out = _render_plain(state)
    assert "\x1b" not in runs_out
    assert "cleantext" in runs_out
    # Coordinator reply banner renders even when active_view == "runs"
    assert "Coord cleantext" in runs_out

    # Verify run_tui(..., once=True) instantiates SafeConsole when console=None
    used_consoles: list[Any] = []
    orig_safe_init = formatting.SafeConsole.__init__

    def spy_safe_init(self: Any, *args: Any, **kwargs: Any) -> None:
        used_consoles.append(self)
        orig_safe_init(self, *args, **kwargs)

    monkeypatch.setattr(formatting.SafeConsole, "__init__", spy_safe_init)
    dummy_client = GitSeedClient(
        "http://api.test",
        transport=httpx.MockTransport(lambda _r: httpx.Response(200, json=[])),
    )
    run_tui(dummy_client, once=True)
    assert len(used_consoles) == 1
    assert isinstance(used_consoles[0], formatting.SafeConsole)


def test_routine_ref_resolution_org_create_and_cancel_logs_parity(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen_paths: list[tuple[str, str, str, Any]] = []

    rtn_api = {
        "id": "rtn_api_sweep",
        "project_id": "prj_api",
        "name": "API Sweep",
        "slug": "nightly-sweep",
        "description": "",
        "enabled": True,
        "agent_id": "agt_01",
        "gitseed_mcp_mode": "read_only",
        "seed_start_mode": "staged",
        "max_seeds_per_run": 3,
        "workspace_mode": "read_only",
        "prompt": "Audit API",
        "schedule_summary": "Daily",
        "timezone": "UTC",
        "active_run_id": "rrn_active_01",
        "recent_runs": [],
        "total_runs": 1,
        "total_cost": "0.10",
        "created_at": NOW_ISO,
        "updated_at": NOW_ISO,
    }
    rtn_web = {
        **rtn_api,
        "id": "rtn_web_sweep",
        "project_id": "prj_web",
        "name": "Web Sweep",
        "slug": "nightly-sweep",
        "active_run_id": None,
    }
    rrn_active = {
        "id": "rrn_active_01",
        "routine_id": "rtn_api_sweep",
        "project_id": "prj_api",
        "trigger": "manual",
        "attempt": 1,
        "agent_id": "agt_01",
        "runtime": "opencode",
        "model": "gpt-5.4",
        "status": "running",
        "summary_markdown": None,
        "cost": "0.02",
        "created_at": NOW_ISO,
        "updated_at": NOW_ISO,
    }

    def handler(req: httpx.Request) -> httpx.Response:
        raw_path = req.url.raw_path.decode("ascii")
        assert "%2F" not in raw_path and "%2f" not in raw_path
        body: Any = json.loads(req.content.decode("utf-8")) if req.content else None
        seen_paths.append((req.method, req.url.path, str(req.url.params), body))

        if req.method == "GET" and req.url.path == "/api/v1/routines":
            pid = req.url.params.get("project_id")
            if pid == "api":
                return httpx.Response(200, json=[rtn_api])
            if pid == "web":
                return httpx.Response(200, json=[rtn_web])
            if pid == "empty":
                return httpx.Response(200, json=[])
            return httpx.Response(200, json=[rtn_api, rtn_web])
        if req.method == "GET" and req.url.path == "/api/v1/routines/rtn_api_sweep":
            return httpx.Response(200, json=rtn_api)
        if req.method == "POST" and req.url.path == "/api/v1/routines":
            created = {
                **rtn_api,
                "id": "rtn_org_01",
                "project_id": body.get("project_id"),
                "workspace_mode": body.get("workspace_mode") or "no_repo",
                "name": body["name"],
                "slug": "org-audit",
            }
            return httpx.Response(201, json=created)
        if req.method == "GET" and req.url.path == "/api/v1/agents/architect":
            return httpx.Response(
                200,
                json={
                    "id": "agt_01",
                    "handle": "architect",
                    "name": "Architect",
                    "kind": "stage",
                    "runtime": "opencode",
                    "model": "gpt-5.4",
                    "enabled": True,
                    "created_at": NOW_ISO,
                    "updated_at": NOW_ISO,
                },
            )
        if req.method == "GET" and req.url.path == "/api/v1/routine-runs/rrn_active_01/logs":
            tail_val = int(req.url.params.get("tail", "4000"))
            assert 50 <= tail_val <= 20000
            return httpx.Response(
                200,
                json={
                    "run_id": "rrn_active_01",
                    "status": "succeeded",
                    "log_tail": f"Clamped tail={tail_val}\n",
                },
            )
        if req.method == "POST" and req.url.path == "/api/v1/routine-runs/rrn_active_01/cancel":
            return httpx.Response(200, json={**rrn_active, "status": "cancelled"})
        return httpx.Response(200, json=[])

    client = GitSeedClient(
        "http://api.test",
        token="gsp_test",
        default_project="api",
        transport=httpx.MockTransport(handler),
    )
    monkeypatch.setattr(cli_config, "make_client", lambda _ctx: client)
    monkeypatch.setattr("gitseed_cli.commands.routine.make_client", lambda _ctx: client)
    monkeypatch.setattr("gitseed_cli.commands.resources.make_client", lambda _ctx: client)
    monkeypatch.setattr("gitseed_cli.commands.workflow.make_client", lambda _ctx: client)

    # 1. rtn_... returns with 0 HTTP calls
    seen_paths.clear()
    assert client.resolve_routine_ref("rtn_direct") == "rtn_direct"
    assert seen_paths == []

    # 2. proj/slug resolves without ever sending %2F
    assert client.resolve_routine_ref("web/nightly-sweep") == "rtn_web_sweep"
    with pytest.raises(CLIError):
        client.resolve_routine_ref("empty/missing-rtn")

    # 3. Ambiguous bare slug across projects raises CLIError when unscoped
    unscoped_client = GitSeedClient(
        "http://api.test",
        token="gsp_test",
        transport=httpx.MockTransport(handler),
    )
    with pytest.raises(CLIError, match="Ambiguous routine slug"):
        unscoped_client.resolve_routine_ref("nightly-sweep")

    # 4. routine create --org ignores default_project="api" and sets workspace_mode="no_repo"
    res_org = runner.invoke(
        app,
        [
            "routine",
            "create",
            "Org Audit",
            "--org",
            "-a",
            "@architect",
            "--prompt",
            "Check org policies",
            "-o",
            "json",
        ],
    )
    assert res_org.exit_code == 0, res_org.output
    created_json = json.loads(res_org.output)
    assert created_json["project_id"] is None
    assert created_json["workspace_mode"] == "no_repo"

    # Rejects --org combined with explicit -p
    res_org_bad = runner.invoke(
        app,
        ["routine", "create", "Bad", "--org", "-p", "api", "-a", "@architect", "--prompt", "x"],
    )
    assert res_org_bad.exit_code == 1

    # 5. routine logs & top-level logs clamp tail to 50..20000 and accept routine ref
    res_rlogs = runner.invoke(app, ["routine", "logs", "api/nightly-sweep", "--tail", "99999"])
    assert res_rlogs.exit_code == 0, res_rlogs.output
    assert "Clamped tail=20000" in res_rlogs.output

    res_tlogs = runner.invoke(app, ["logs", "nightly-sweep", "--tail", "5", "-o", "json"])
    assert res_tlogs.exit_code == 0, res_tlogs.output
    assert json.loads(res_tlogs.output)["log_tail"] == "Clamped tail=50\n"

    # 6. routine cancel <slug> and top-level `gitseed cancel <slug>` cancel active routine run
    res_rcancel = runner.invoke(app, ["routine", "cancel", "api/nightly-sweep"])
    assert res_rcancel.exit_code == 0, res_rcancel.output
    assert "rrn_active_01" in res_rcancel.output

    res_wcancel = runner.invoke(app, ["cancel", "nightly-sweep", "-o", "json"])
    assert res_wcancel.exit_code == 0, res_wcancel.output
    assert json.loads(res_wcancel.output)["status"] == "cancelled"


def test_log_streaming_single_poll_partial_lines_fallback_and_ctrl_c(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    polls = [
        {"run_id": "rrn_stream", "status": "running", "log_tail": "Step 1..."},
        {"run_id": "rrn_stream", "status": "succeeded", "log_tail": "Step 1... done!\nAll good.\n"},
    ]
    calls: list[str] = []

    def handler(req: httpx.Request) -> httpx.Response:
        calls.append(req.url.path)
        if req.url.path == "/api/v1/routine-runs/rrn_stream/logs":
            payload = polls.pop(0) if polls else {"run_id": "rrn_stream", "status": "succeeded", "log_tail": ""}
            return httpx.Response(200, json=payload)
        if req.url.path == "/api/v1/routine-runs/rrn_empty/logs":
            return httpx.Response(
                200, json={"run_id": "rrn_empty", "status": "failed", "log_tail": ""}
            )
        if req.url.path == "/api/v1/routine-runs/rrn_empty":
            return httpx.Response(
                200,
                json={
                    "id": "rrn_empty",
                    "routine_id": "rtn_1",
                    "trigger": "manual",
                    "attempt": 1,
                    "agent_id": "agt_1",
                    "runtime": "opencode",
                    "model": "gpt-5.4",
                    "status": "failed",
                    "summary_markdown": "## Summary\nFallback report.",
                    "error": "Container OOMKilled",
                    "created_at": NOW_ISO,
                    "updated_at": NOW_ISO,
                },
            )
        return httpx.Response(404, json={"detail": "unexpected call"})

    client = GitSeedClient(
        "http://api.test", token="gsp_test", transport=httpx.MockTransport(handler)
    )
    monkeypatch.setattr("gitseed_cli.commands.routine.make_client", lambda _ctx: client)
    monkeypatch.setattr("gitseed_cli.commands.resources.make_client", lambda _ctx: client)

    # 1. Follow mode makes ONLY 1 HTTP call per poll (never calls /api/v1/routine-runs/rrn_stream)
    res_follow = runner.invoke(
        app, ["routine", "logs", "rrn_stream", "-f", "--poll-interval", "0.001"]
    )
    assert res_follow.exit_code == 0, res_follow.output
    assert "Step 1... done!\nAll good." in res_follow.output
    assert calls == [
        "/api/v1/routine-runs/rrn_stream/logs",
        "/api/v1/routine-runs/rrn_stream/logs",
    ]

    # 2. Empty container log falls back to summary_markdown + error
    res_fb = runner.invoke(app, ["routine", "logs", "rrn_empty"])
    assert res_fb.exit_code == 0, res_fb.output
    assert "Fallback report." in res_fb.output
    assert "ERROR: Container OOMKilled" in res_fb.output

    # 3. KeyboardInterrupt during `logs -f` and `events -w` exits cleanly with code 0
    polls.append({"run_id": "rrn_stream", "status": "running", "log_tail": "partial"})
    monkeypatch.setattr(
        "gitseed_cli.commands.log_stream.time.sleep",
        lambda _s: (_ for _ in ()).throw(KeyboardInterrupt()),
    )
    res_intr = runner.invoke(app, ["logs", "rrn_stream", "-f"])
    assert res_intr.exit_code == 0
    assert "Stopped following logs." in res_intr.output


def test_json_output_parity_edit_delete_receipt_and_md_fallback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        if req.method == "GET" and req.url.path == "/api/v1/skills/my-skill":
            return httpx.Response(
                200,
                json={
                    "id": "skl_1",
                    "slug": "my-skill",
                    "name": "My Skill",
                    "description": "Desc",
                    "content": "Body",
                    "created_at": NOW_ISO,
                    "updated_at": NOW_ISO,
                },
            )
        if req.method == "DELETE" and req.url.path == "/api/v1/auth/tokens/tok_1":
            return httpx.Response(204)
        if req.method == "GET" and req.url.path.endswith("/receipt"):
            return httpx.Response(
                200,
                json={
                    "receipt": {
                        "schema_version": "gitseed.receipt.v1",
                        "seed": {
                            "id": "sed_1",
                            "number": 5,
                            "title": "Empty MD Seed",
                            "project_id": "prj_1",
                            "project_slug": "api",
                            "status": "merged",
                            "stage": "merge",
                        },
                        "policy": {
                            "autonomy": "supervised",
                            "min_approver_role": "maintainer",
                            "prevent_self_approval": True,
                        },
                        "runs": [],
                        "approvals": [],
                        "generated_at": NOW_ISO,
                    },
                    "canonical_json": "{}",
                    "signature": "sig_abc",
                    "algorithm": "Ed25519",
                    "key_id": "kid_1",
                    "public_key_pem": "pem",
                    "markdown": "",
                },
            )
        return httpx.Response(404, json={"detail": "not found"})

    client = GitSeedClient(
        "http://api.test",
        token="gsp_test",
        default_project="api",
        transport=httpx.MockTransport(handler),
    )
    monkeypatch.setattr(cli_config, "make_client", lambda _ctx: client)
    monkeypatch.setattr("gitseed_cli.commands.resources.make_client", lambda _ctx: client)
    monkeypatch.setattr("gitseed_cli.commands.receipt.make_client", lambda _ctx: client)

    # 1. edit_cmd with click.edit neither allocates NamedTemporaryFile nor breaks -o json
    monkeypatch.delenv("VISUAL", raising=False)
    monkeypatch.delenv("EDITOR", raising=False)
    tempfile_called = False
    orig_ntf = tempfile.NamedTemporaryFile

    def spy_ntf(*args: Any, **kwargs: Any) -> Any:
        nonlocal tempfile_called
        tempfile_called = True
        return orig_ntf(*args, **kwargs)

    monkeypatch.setattr(tempfile, "NamedTemporaryFile", spy_ntf)
    monkeypatch.setattr(click, "edit", lambda _text, extension=".md": None)

    edit_cancel = runner.invoke(app, ["edit", "skill", "my-skill", "-o", "json"])
    assert edit_cancel.exit_code == 0, edit_cancel.output
    assert tempfile_called is False
    assert json.loads(edit_cancel.output)["edited"] is False
    assert json.loads(edit_cancel.output)["reason"] == "cancelled"

    # 2. delete_cmd -o json
    del_json = runner.invoke(app, ["delete", "token", "tok_1", "-o", "json"])
    assert del_json.exit_code == 0, del_json.output
    assert json.loads(del_json.output) == {"deleted": "tok_1", "resource": "token"}

    # 3. receipt verify -o json on all failure branches
    bad_file = tmp_path / "corrupt.json"
    bad_file.write_text("{not-json", encoding="utf-8")
    for args, stdin_data in [
        (["receipt", "verify", str(bad_file), "-o", "json"], None),
        (["receipt", "verify", "-", "-o", "json"], "{bad"),
        (["receipt", "verify", str(tmp_path / "missing.json"), "-o", "json"], None),
        (["receipt", "verify", "--offline", "--public-key", "KEY", "api#5", "-o", "json"], None),
        (
            [
                "receipt",
                "verify",
                "--public-key-file",
                str(tmp_path / "missing.pem"),
                "api#5",
                "-o",
                "json",
            ],
            None,
        ),
    ]:
        vr = runner.invoke(app, args, input=stdin_data)
        assert vr.exit_code == 1
        parsed = json.loads(vr.output)
        assert parsed["valid"] is False
        assert parsed["detail"]

    # 4. receipt get -o md with empty envelope.markdown outputs clean fallback Markdown
    md_res = runner.invoke(app, ["receipt", "get", "api#5", "-o", "md"])
    assert md_res.exit_code == 0, md_res.output
    assert "### GitSeed Governance Receipt — api#5" in md_res.output


def test_cli_polish_dash_bullet_args_seed_project_scope_session_discovery_and_keyring(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("GITSEED_CONFIG_DIR", str(tmp_path))
    recorded_queries: list[tuple[str, dict[str, str], Any]] = []

    def handler(req: httpx.Request) -> httpx.Response:
        path = unquote(req.url.path)
        body: Any = json.loads(req.content.decode("utf-8")) if req.content else None
        recorded_queries.append((path, dict(req.url.params), body))

        if path == "/api/v1/projects/api":
            return httpx.Response(
                200,
                json={
                    "id": "prj_api",
                    "slug": "api",
                    "name": "API",
                    "visibility": "private",
                    "seed_counter": 12,
                    "created_at": NOW_ISO,
                    "updated_at": NOW_ISO,
                },
            )
        if path == "/api/v1/seeds/web#5":
            return httpx.Response(
                200,
                json={
                    "id": "sed_web5",
                    "project_id": "prj_web",
                    "number": 5,
                    "title": "Web Seed",
                    "stage": "ideate",
                    "status": "running",
                    "autonomy": "supervised",
                    "created_by": "usr_1",
                    "created_at": NOW_ISO,
                    "updated_at": NOW_ISO,
                },
            )
        if path == "/api/v1/activity":
            return httpx.Response(200, json=[])
        if path == "/api/v1/agents/coordinator/chat":
            return httpx.Response(
                200,
                json={
                    "agent_handle": "coordinator",
                    "reply": "OK",
                    "model": "gpt-5.4",
                    "input_tokens": 1,
                    "output_tokens": 1,
                },
            )
        if path == "/api/v1/seeds/api#12/comments" and req.method == "POST":
            return httpx.Response(
                201,
                json={
                    "id": "cmt_bullet",
                    "seed_id": "sed_12",
                    "author_type": "user",
                    "author_id": "usr_1",
                    "stage": "ideate",
                    "body": body["body"],
                    "created_at": NOW_ISO,
                },
            )
        if path == "/api/v1/sessions/chat/asn_auto":
            return httpx.Response(
                200,
                json={
                    "kind": "chat",
                    "id": "asn_auto",
                    "project_id": "prj_discovered",
                    "project_slug": "disc",
                    "project_name": "Discovered",
                    "name": "Chat",
                    "ref": "main",
                    "status": "idle",
                    "is_running": False,
                },
            )
        if path == "/api/v1/projects/prj_discovered/agent-sessions/asn_auto/stop":
            return httpx.Response(
                200,
                json={
                    "id": "asn_auto",
                    "project_id": "prj_discovered",
                    "ref": "main",
                    "agent_id": "agt_1",
                    "runtime": "opencode",
                    "model": "gpt-5.4",
                    "title": "Chat",
                    "status": "stopped",
                    "messages": [],
                },
            )
        if path == "/api/v1/agents/benchmarks":
            return httpx.Response(200, json={"entries": [], "insights": []})
        return httpx.Response(404, json={"detail": f"Unhandled {path}"})

    # 1. "bench" resource alias works & dump_json handles bare str without splitting chars
    assert resources_pkg.normalize_resource("bench") == "benchmark"
    formatting.dump_json("plain-string")
    assert json.loads(capsys.readouterr().out) == "plain-string"

    # Rich markup in invalid -o and --view flags is escaped without MarkupError
    bad_fmt = runner.invoke(app, ["get", "seeds", "-o", "[/div]"])
    assert bad_fmt.exit_code == 2
    assert "[/div]" in bad_fmt.output
    bad_view = runner.invoke(app, ["tui", "--once", "--view", "[/div]"])
    assert bad_view.exit_code == 2
    assert "[/div]" in bad_view.output

    client_default_api = GitSeedClient(
        "http://api.test",
        token="gsp_test",
        default_project="api",
        transport=httpx.MockTransport(handler),
    )
    monkeypatch.setattr(cli_config, "make_client", lambda _ctx: client_default_api)
    monkeypatch.setattr("gitseed_cli.commands.resources.make_client", lambda _ctx: client_default_api)
    monkeypatch.setattr("gitseed_cli.commands.workflow.make_client", lambda _ctx: client_default_api)

    assert runner.invoke(app, ["get", "bench", "-o", "json"]).exit_code == 0

    # 2. Positional argument starting with "- " (like "- bullet") is not misparsed as short flags
    res_bullet = runner.invoke(
        app, ["comment", "api#12", "- bullet point one\n- bullet two", "-o", "json"]
    )
    assert res_bullet.exit_code == 0, res_bullet.output
    assert json.loads(res_bullet.output)["body"].startswith("- bullet point one")

    # 3. events --seed web#5 and ask --seed web#5 use sd.project_id ("prj_web"), not default_project ("api")
    recorded_queries.clear()
    assert runner.invoke(app, ["events", "--seed", "web#5", "-o", "json"]).exit_code == 0
    act_call = next(q for q in recorded_queries if q[0] == "/api/v1/activity")
    assert act_call[1]["project_id"] == "prj_web"

    recorded_queries.clear()
    assert runner.invoke(app, ["ask", "- check web#5", "--seed", "web#5", "-o", "json"]).exit_code == 0
    coord_call = next(q for q in recorded_queries if q[0] == "/api/v1/agents/coordinator/chat")
    assert coord_call[2]["project_id"] == "prj_web"

    # 4. session stop auto-discovers project when default_project and -p are unset
    unscoped = GitSeedClient(
        "http://api.test", token="gsp_test", transport=httpx.MockTransport(handler)
    )
    monkeypatch.setattr("gitseed_cli.commands.sandbox.make_client", lambda _ctx: unscoped)
    res_stop = runner.invoke(app, ["session", "stop", "asn_auto"])
    assert res_stop.exit_code == 0, res_stop.output
    assert "asn_auto" in res_stop.output

    # 5. store_token deletes stale fallback token in credentials.json after keyring succeeds
    monkeypatch.setenv("GITSEED_DISABLE_KEYRING", "1")
    assert cli_config.store_token("prod", "gsp_stale_file_tok") == "file"
    assert cli_config._load_file_credentials().get("prod") == "gsp_stale_file_tok"

    class _FakeKeyring:
        store: dict[tuple[str, str], str] = {}

        def set_password(self, svc: str, ctx_name: str, secret: str) -> None:
            self.store[(svc, ctx_name)] = secret

        def get_password(self, svc: str, ctx_name: str) -> str | None:
            return self.store.get((svc, ctx_name))

    monkeypatch.delenv("GITSEED_DISABLE_KEYRING", raising=False)
    monkeypatch.setattr(cli_config, "keyring", _FakeKeyring())
    assert cli_config.store_token("prod", "gsp_fresh_keyring_tok") == "keyring"
    assert "prod" not in cli_config._load_file_credentials()
    assert cli_config.load_token("prod") == "gsp_fresh_keyring_tok"

    # 6. Verify dead attributes/methods were removed & public re-exports remain intact
    assert not hasattr(unscoped, "_http_client")
    assert not hasattr(TUIController, "_fetch_context_details_sync")
    assert not hasattr(TUIController, "_handle_input_mode")
    assert hasattr(tui_state_mod, "AUTONOMY_CHOICES")
    assert hasattr(tui_state_mod, "compute_list_viewport")
    assert hasattr(tui_views_mod, "_render_overview_tab")
    assert hasattr(tui_views_mod, "_render_diff_tab")


def test_tui_view_scoping_hitboxes_routines_order_worker_resilience_and_runs_logs() -> None:
    coord_payloads: list[dict[str, Any]] = []
    fail_once = {"tasks": True}

    def handler(req: httpx.Request) -> httpx.Response:
        path = unquote(req.url.path)
        body = json.loads(req.content.decode("utf-8")) if req.content else {}
        if path == "/api/v1/projects":
            return httpx.Response(
                200,
                json=[
                    {
                        "id": "prj_api",
                        "slug": "api",
                        "name": "API",
                        "visibility": "private",
                        "seed_counter": 1,
                        "created_at": NOW_ISO,
                        "updated_at": NOW_ISO,
                    },
                    {
                        "id": "prj_web",
                        "slug": "web",
                        "name": "Web",
                        "visibility": "private",
                        "seed_counter": 0,
                        "created_at": NOW_ISO,
                        "updated_at": NOW_ISO,
                    },
                ],
            )
        if path == "/api/v1/seeds":
            return httpx.Response(
                200,
                json=[
                    {
                        "id": "sed_12",
                        "project_id": "prj_api",
                        "number": 12,
                        "title": "Rate limit",
                        "stage": "ideate",
                        "status": "awaiting_approval",
                        "autonomy": "supervised",
                        "created_by": "usr_1",
                        "created_at": NOW_ISO,
                        "updated_at": NOW_ISO,
                    }
                ],
            )
        if path == "/api/v1/seeds/sed_12/tasks":
            if fail_once["tasks"]:
                fail_once["tasks"] = False
                raise RuntimeError("Simulated unexpected non-CLIError crash")
            return httpx.Response(200, json=[])
        if path == "/api/v1/runs":
            return httpx.Response(
                200,
                json=[
                    {
                        "id": "run_live",
                        "seed_id": "sed_12",
                        "agent_id": "agt_1",
                        "stage": "ideate",
                        "attempt": 1,
                        "runtime": "opencode",
                        "model": "gpt-5.4",
                        "status": "running",
                        "output": {},
                        "created_at": NOW_ISO,
                    }
                ],
            )
        if path == "/api/v1/runs/run_live/logs":
            return httpx.Response(
                200,
                json={
                    "run_id": "run_live",
                    "status": "running",
                    "log_tail": "Streaming live container output...",
                },
            )
        if path == "/api/v1/projects/prj_api/sandboxes":
            return httpx.Response(200, json=[])
        if path == "/api/v1/agents/coordinator/chat":
            coord_payloads.append(body)
            return httpx.Response(
                200,
                json={
                    "agent_handle": "coordinator",
                    "reply": "Web project status nominal.",
                    "model": "gpt-5.4",
                    "input_tokens": 10,
                    "output_tokens": 5,
                },
            )
        return httpx.Response(200, json=[])

    client = GitSeedClient(
        "http://api.test", token="gsp_test", transport=httpx.MockTransport(handler)
    )
    ctrl = TUIController(client)
    ctrl.refresh_data()
    # Non-CLIError RuntimeError inside _fetch_details_for did not leave detail_loading=True
    assert ctrl.state.detail_loading is False

    # 1. INPUT_PROMPTS includes target seed ref (api#12)
    ctrl.handle_key("a")
    assert ctrl.state.input_mode == "approve"
    footer_txt = _render_plain(ctrl.state)
    assert "Approve api#12" in footer_txt
    ctrl.handle_key("Escape")

    # 2. Header tab [4] vs [5] mouse click boundary at col 85
    ctrl.handle_key("MOUSE_CLICK:84:3")
    assert ctrl.state.active_view == "backends"
    ctrl.handle_key("MOUSE_CLICK:85:3")
    assert ctrl.state.active_view == "routines"

    # 3. Seed-only keys are guarded when active_view != "seeds"
    prev_tab = ctrl.state.inspector_tab
    for seed_only_key in ("a", "x", "X", "c", "C", "TAB", "[", "]", "o", "t", "l", "d", "m"):
        ctrl.handle_key(seed_only_key)
        assert ctrl.state.input_mode is None
        assert ctrl.state.inspector_tab == prev_tab

    # 4. Routines footer shows [r]Run [e]Pause/Resume [z]Cancel
    rtn_frame = _render_plain(ctrl.state)
    assert "[r]Run" in rtn_frame
    assert "[e]Pause/Resume" in rtn_frame
    assert "[z]Cancel" in rtn_frame

    # 5. Switching to View [3] Runs & Sandboxes loads live run_logs when output["log_tail"] is empty
    ctrl.invalidate_cache()
    ctrl.handle_key("3")
    assert ctrl.state.active_view == "runs"
    runs_txt = _render_plain(ctrl.state)
    assert "Streaming live container output..." in runs_txt

    # 6. @coordinator (K) in Projects view uses selected project's ID (prj_web) & Esc dismisses reply
    ctrl.handle_key("2")
    ctrl.handle_key("j")  # select 'web'
    assert ctrl.state.selected_project is not None
    assert ctrl.state.selected_project.id == "prj_web"
    ctrl.handle_key("K")
    ctrl.handle_key("How is web?")
    ctrl.handle_key("Enter")
    assert coord_payloads[-1]["project_id"] == "prj_web"
    assert coord_payloads[-1].get("seed_id") is None
    assert "Web project status nominal." in _render_plain(ctrl.state)

    ctrl.handle_key("Escape")
    assert ctrl.state.coordinator_reply is None

    # 7. render_routines_view: reverses recent_runs, surfaces error, and keeps previous summary while active
    rtn_model = RoutineResponse.model_validate(
        {
            "id": "rtn_1",
            "project_id": "prj_api",
            "name": "Sweep",
            "slug": "sweep",
            "enabled": True,
            "agent_id": "agt_1",
            "prompt": "Check",
            "recent_runs": [
                RoutineRecentRunSummary.model_validate(
                    {
                        "id": "rrn_older",
                        "status": "succeeded",
                        "trigger": "scheduled",
                        "created_at": NOW_ISO,
                    }
                ),
                RoutineRecentRunSummary.model_validate(
                    {
                        "id": "rrn_newer",
                        "status": "failed",
                        "trigger": "manual",
                        "created_at": NOW_ISO,
                    }
                ),
            ],
        }
    )
    st_rtn = TUIState(active_view="routines", routines=[rtn_model])
    saved_offsets = dict(st_rtn.list_scroll_offsets)
    st_rtn.list_scroll_offsets["routines"] = 99
    rendered_recent = _render_plain(st_rtn)
    # render_routines_view does NOT mutate list_scroll_offsets
    assert st_rtn.list_scroll_offsets["routines"] == 99
    st_rtn.list_scroll_offsets = saved_offsets
    # Reversed recent_runs puts rrn_newer before rrn_older and surfaces failure banner
    assert rendered_recent.index("rrn_newer") < rendered_recent.index("rrn_older")
    assert "Latest Run Failed (rrn_newer)" in rendered_recent

    # Active newest run without summary_markdown displays live status + previous completed run's summary
    st_rtn.routine_runs = [
        RoutineRunResponse.model_validate(
            {
                "id": "rrn_running_now",
                "routine_id": "rtn_1",
                "trigger": "manual",
                "agent_id": "agt_1",
                "runtime": "opencode",
                "model": "gpt-5.4",
                "status": "running",
                "summary_markdown": None,
            }
        ),
        RoutineRunResponse.model_validate(
            {
                "id": "rrn_prev_done",
                "routine_id": "rtn_1",
                "trigger": "scheduled",
                "agent_id": "agt_1",
                "runtime": "opencode",
                "model": "gpt-5.4",
                "status": "succeeded",
                "summary_markdown": "Previous completed report content.",
            }
        ),
    ]
    rendered_active = _render_plain(st_rtn)
    assert "Active Execution" in rendered_active
    assert "Previous Report (rrn_prev_done)" in rendered_active
    assert "Previous completed report content." in rendered_active

    # 8. _max_inspector_scroll_offset computes real content upper bounds (never 10000)
    ctrl.handle_key("1")
    for tab in ("overview", "tasks", "logs", "diff", "timeline"):
        ctrl.state.inspector_tab = tab
        ctrl.state.scroll_offset = 0
        upper = ctrl._max_inspector_scroll_offset()
        assert 0 <= upper < 100
        ctrl._scroll_inspector(500)
        assert ctrl.state.scroll_offset == upper

