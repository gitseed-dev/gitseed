from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any

import httpx
import pytest
from gitseed_runner import main as runner_main
from gitseed_runner import routine_mode
from gitseed_runner.gitsafe import CleanCommitResult


def test_build_routine_prompt_and_output_coercion(tmp_path: Path) -> None:
    out_file = tmp_path / "output.json"
    ctx: dict[str, Any] = {
        "routine_name": "Nightly Security Sweep",
        "agent_handle": "reviewer",
        "agent_instructions": "Audit dependencies carefully.",
        "prompt": "Check lockfiles for CVEs.",
        "workspace_mode": "read_only",
        "inputs": {"severity": "high"},
        "routine_context": {
            "last_successful_run_at": "2026-12-04T02:00:00Z",
            "last_repo_heads": {"acme/api": "abc1234"},
            "carryover_note": "CVE-2026-0001 already patched on main.",
        },
        "skills": [{"name": "Security Playbook", "content": "Prefer minimal bumps."}],
    }
    prompt = routine_mode.build_routine_prompt(ctx, out_file)
    assert "Nightly Security Sweep" in prompt
    assert "2026-12-04T02:00:00Z" in prompt
    assert "CVE-2026-0001 already patched on main." in prompt
    assert '"severity": "high"' in prompt
    assert "Security Playbook" in prompt
    assert "Read-only inspection" in prompt

    # 1. Valid output.json auto-upgrades nominal -> findings when findings exist
    out_file.write_text(
        json.dumps(
            {
                "outcome": "nominal",
                "summary_markdown": "## Sweep\nFound 1 outdated package.",
                "findings": [
                    {
                        "title": "Upgrade urllib3",
                        "severity": "high",
                        "file_path": "uv.lock",
                        "detail": "Pin >=2.3.0",
                    }
                ],
                "proposed_seeds": [],
            }
        ),
        encoding="utf-8",
    )
    coerced = routine_mode._coerce_or_synthesize_routine_output(out_file, "")
    assert coerced is not None
    assert coerced["outcome"] == "findings"
    assert len(coerced["findings"]) == 1

    # 2. Fallback to narrative stdout when output.json is missing and exit_code == 0
    out_file.unlink()
    fallback = routine_mode._coerce_or_synthesize_routine_output(
        out_file,
        "[thinking] inspecting files...\nAll lockfiles are clean and up to date with zero advisories.\n",
        exit_code=0,
    )
    assert fallback is not None
    assert fallback["outcome"] == "nominal"
    assert "All lockfiles are clean" in fallback["summary_markdown"]

    # 3. Invalid model / structured ERROR JSON / non-zero exit_code MUST fail instead of synthesizing "nominal"
    agy_err_logs = (
        'error: invalid model selection (--model "gemini-4-argon" --effort ""): '
        "model gemini-4-argon is not recognized as a known model or custom model in settings\n"
        "Available models:\n  Gemini 4 Neon (High)\n"
        '{"conversationId": "", "status": "ERROR", "response": "", '
        '"error": "invalid model selection (--model \\"gemini-4-argon\\" --effort \\"\\"): model gemini-4-argon is not recognized as a known model", '
        '"finishedReason": "error"}\n'
    )
    assert routine_mode.detect_fatal_agent_error(agy_err_logs) is not None
    assert "gemini-4-argon" in (routine_mode.detect_fatal_agent_error(agy_err_logs) or "")
    assert (
        routine_mode._coerce_or_synthesize_routine_output(
            out_file, agy_err_logs, exit_code=1
        )
        is None
    )
    assert (
        routine_mode._coerce_or_synthesize_routine_output(
            out_file, agy_err_logs, exit_code=0
        )
        is None
    )


@pytest.mark.asyncio
async def test_routine_prepare_agent_and_finalize_modes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ws_dir = tmp_path / "workspace"
    ctl_dir = tmp_path / "ctl"
    secrets_dir = tmp_path / "secrets"
    ws_dir.mkdir()
    ctl_dir.mkdir()
    secrets_dir.mkdir()

    monkeypatch.setenv("GITSEED_WORKSPACE", str(ws_dir))
    monkeypatch.setenv("GITSEED_CTL_DIR", str(ctl_dir))
    monkeypatch.setenv("GITSEED_SECRETS_DIR", str(secrets_dir))
    monkeypatch.setenv("GITSEED_API_URL", "http://api.test")
    monkeypatch.setenv("GITSEED_RUN_ID", "rrn_test1234")

    repo_dir = ws_dir / "api"
    repo_dir.mkdir()

    raw_ctx: dict[str, Any] = {
        "run_id": "rrn_test1234",
        "routine_id": "rtn_sweep",
        "routine_name": "Branch Fixer",
        "routine_slug": "branch-fixer",
        "workspace_mode": "branch_pr",
        "runtime": "opencode",
        "model": "gpt-5.4",
        "project_slug": "api",
        "agent_handle": "coder",
        "agent_instructions": "Fix lint issues.",
        "prompt": "Run formatter.",
        "inputs": {},
        "routine_context": {"last_successful_run_at": None},
        "skills": [],
        "repositories": [
            {
                "id": 1,
                "provider": "github",
                "full_name": "acme/api",
                "default_branch": "main",
                "is_primary": True,
                "clone_url": "https://x-access-token:SECRET_CLONE_TOK@github.com/acme/api.git",
                "clean_remote_url": "https://github.com/acme/api.git",
            }
        ],
        "mcp_servers": [],
        "sandbox_config": {},
        "gateway": {
            "base_url": "http://litellm:4000/v1",
            "anthropic_base_url": "http://litellm:4000",
            "api_key": "sk-virtual",
            "model": "gpt-5.4",
            "provider": "openai",
            "auth_mode": "api_key",
        },
    }

    completed_payloads: list[tuple[str, dict[str, Any]]] = []

    async def fake_fetch_ctx(_api_url: str, _token: str) -> dict[str, Any]:
        return raw_ctx

    async def fake_post_complete(_api_url: str, token: str, payload: dict[str, Any]) -> None:
        completed_payloads.append((token, payload))

    monkeypatch.setattr(routine_mode, "_fetch_routine_context", fake_fetch_ctx)
    monkeypatch.setattr(routine_mode, "_post_routine_complete", fake_post_complete)
    monkeypatch.setattr(
        routine_mode,
        "clone_project_repositories",
        lambda *_a, **_kw: (repo_dir, {"acme/api": repo_dir}),
    )
    monkeypatch.setattr(routine_mode, "neutralize_git_repo", lambda _d, **_kw: None)
    monkeypatch.setattr(routine_mode, "sanitize_git_dir", lambda _d: None)
    monkeypatch.setattr(routine_mode, "get_repo_heads", lambda _d: {"acme/api": "1111aaaa"})

    class _DummyAsyncClient:
        def __init__(self, **_kw: Any) -> None:
            pass

        async def __aenter__(self) -> _DummyAsyncClient:
            return self

        async def __aexit__(self, *_a: Any) -> None:
            return None

        async def post(self, url: str, **_kw: Any) -> Any:
            class _Resp:
                status_code = 200

                def raise_for_status(self) -> None:
                    return None

                def json(self) -> dict[str, Any]:
                    if url.endswith("/routine-git-push-token"):
                        return {
                            "push_url": "https://github.com/acme/api.git",
                            "username": "x-access-token",
                            "push_token": "ghs_push_tok",
                        }
                    return {"should_abort": False}

            return _Resp()

        async def get(self, url: str, **_kw: Any) -> Any:
            class _Resp:
                status_code = 200

                def raise_for_status(self) -> None:
                    return None

                def json(self) -> dict[str, Any]:
                    assert url.endswith("/routine-finalize-context")
                    return {
                        "run_id": "rrn_test1234",
                        "routine_slug": "branch-fixer",
                        "routine_branch": "gitseed/api/routine-branch-fixer-test1234",
                        "base_heads": {"acme/api": "1111aaaa"},
                        "blocked_paths": [".github/**"],
                        "blocked_paths_action": "fail",
                        "repositories": [
                            {
                                "full_name": "acme/api",
                                "default_branch": "main",
                                "is_primary": True,
                                "clean_remote_url": "https://github.com/acme/api.git",
                            }
                        ],
                    }

            return _Resp()

    monkeypatch.setattr(routine_mode.httpx, "AsyncClient", _DummyAsyncClient)

    # Phase 1: routine_prepare scrubs clone token before writing agent-context.json
    monkeypatch.setenv("GITSEED_RUN_TOKEN", "prep_tok_secret")
    prep_rc = await routine_mode.run_routine_prepare_mode()
    assert prep_rc == 0
    agent_ctx_raw = (ctl_dir / "agent-context.json").read_text(encoding="utf-8")
    assert "SECRET_CLONE_TOK" not in agent_ctx_raw
    assert (ctl_dir / "rrn_test1234.prepared").is_file()

    # Phase 2: routine_agent runs subprocess without GITSEED_RUN_TOKEN in env
    class _FakeAdapter:
        binary_name = "python"
        input_tokens = 120
        output_tokens = 45
        context_tokens = 165
        peak_context_tokens = 165
        turn_count = 1

        def prepare_workspace(self) -> dict[str, str]:
            return dict(os.environ)

        def is_binary_available(self) -> bool:
            return True

        def begin_invocation(self) -> None:
            return None

        def build_command(self, _prompt: str, *, continue_session: bool = False) -> list[str]:
            out_path = (ws_dir / ".gitseed" / "output.json").as_posix()
            code = (
                "import json, os; "
                "assert 'GITSEED_RUN_TOKEN' not in os.environ; "
                f"open('{out_path}', 'w', encoding='utf-8').write(json.dumps({{"
                "'outcome': 'action_taken', 'summary_markdown': 'Formatted 2 files.', "
                "'findings': [], 'proposed_seeds': []}))"
            )
            return [sys.executable, "-c", code]

        def finish_invocation(self) -> None:
            return None

        def cleanup_workspace(self) -> None:
            return None

        def collect_updated_cli_auth_bundle(self, *, strict_runtime: bool = True) -> dict[str, str]:
            return {}

    monkeypatch.setattr(routine_mode, "create_runtime_adapter", lambda **_kw: _FakeAdapter())
    monkeypatch.setenv("GITSEED_RUN_TOKEN", "agent_tok_secret")
    monkeypatch.setenv("GITSEED_EXPECT_PREPARE", "1")
    agent_rc = await routine_mode.run_routine_agent_mode(lambda line, _ad: line)
    assert agent_rc == 0
    assert "GITSEED_RUN_TOKEN" not in os.environ
    assert (ctl_dir / "rrn_test1234.agent-done").is_file()
    assert (ctl_dir / "rrn_test1234.routine-result.json").is_file()

    # Phase 3: routine_finalize verifies clean commit and pushes branch
    monkeypatch.setattr(
        "gitseed_runner.broker_modes._clone_clean_repo_for_finalize",
        lambda **_kw: (True, ""),
    )
    monkeypatch.setattr(
        routine_mode,
        "construct_clean_commit_and_verify_policy",
        lambda **_kw: CleanCommitResult(
            ok=True, has_changes=True, commit_sha="2222bbbb"
        ),
    )
    monkeypatch.setattr(
        routine_mode,
        "push_with_askpass",
        lambda **_kw: (True, ""),
    )
    monkeypatch.setenv("GITSEED_RUN_TOKEN", "fin_tok_secret")
    fin_rc = await routine_mode.run_routine_finalize_mode()
    assert fin_rc == 0
    assert len(completed_payloads) == 1
    tok_used, final_body = completed_payloads[0]
    assert tok_used == "fin_tok_secret"
    assert final_body["status"] == "succeeded"
    assert final_body["commit_sha"] == "2222bbbb"
    assert final_body["branch_name"] == "gitseed/api/routine-branch-fixer-test1234"


def test_collect_routine_workspace_artifacts_filters_hidden_and_collects_nested(
    tmp_path: Path,
) -> None:
    ws_dir = tmp_path / "ws"
    art_dir = ws_dir / ".gitseed" / "artifacts"
    (art_dir / "charts").mkdir(parents=True)
    (art_dir / "dashboard.html").write_text("<html><body>OK</body></html>", encoding="utf-8")
    (art_dir / "charts" / "trend.svg").write_text("<svg></svg>", encoding="utf-8")
    (art_dir / ".hidden_secret").write_text("ignore", encoding="utf-8")

    collected = dict(routine_mode.collect_routine_workspace_artifacts(ws_dir))
    assert set(collected.keys()) == {"dashboard.html", "charts/trend.svg"}
    assert b"OK" in collected["dashboard.html"]


def test_build_routine_prompt_includes_sparing_backticks_and_concise_summary_guidance(
    tmp_path: Path,
) -> None:
    prompt = routine_mode.build_routine_prompt(
        {"routine_name": "Dashboard Routine", "prompt": "Generate HTML report."},
        tmp_path / "output.json",
    )
    assert "use inline backticks sparingly" in prompt
    assert "concise 2–3 sentence executive summary" in prompt





@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["routine", "stage"])
async def test_rejected_completion_error_includes_server_reason(
    monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    """A rejected completion report must say why, not just `422 Unprocessable Entity`."""
    real_client = httpx.AsyncClient

    def _handler(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(422, json={"detail": "Credential field 'x' is invalid" + "y" * 5000})

    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda **_kw: real_client(transport=httpx.MockTransport(_handler)),
    )
    with pytest.raises(httpx.HTTPStatusError) as excinfo:
        if kind == "routine":
            await routine_mode._post_routine_complete("http://api:8420", "tok", {})
        else:
            await runner_main._report_complete(
                "http://api:8420", "tok", status="failed", exit_code=1
            )
    message = str(excinfo.value)
    assert "422" in message
    assert "Credential field 'x' is invalid" in message
    assert len(message) < 1200
    assert excinfo.value.response.status_code == 422
