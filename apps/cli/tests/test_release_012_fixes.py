from __future__ import annotations

import json
import tempfile
from datetime import UTC, datetime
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
from typer.testing import CliRunner

runner = CliRunner()
NOW_ISO = datetime(2026, 12, 6, 12, 0, 0, tzinfo=UTC).isoformat()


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

    # Rich markup in an invalid -o flag is escaped without MarkupError
    bad_fmt = runner.invoke(app, ["get", "seeds", "-o", "[/div]"])
    assert bad_fmt.exit_code == 2
    assert "[/div]" in bad_fmt.output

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

    # 6. Verify dead attributes/methods were removed
    assert not hasattr(unscoped, "_http_client")
