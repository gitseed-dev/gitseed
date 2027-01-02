"""Regression tests for v0.1.5 Runner max_turns exit coercion and failure telemetry."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
from gitseed_runner.adapters import ClaudeCodeAdapter
from gitseed_runner.main import _run_cli_with_steering, _StageReporter


class _FakeTurnLimitProcess:
    """In-memory subprocess stub emitting turn boundaries that exceed `max_turns`."""

    def __init__(self, lines: list[bytes], exit_rc: int = -15) -> None:
        self.stdout = asyncio.StreamReader()
        for line in lines:
            self.stdout.feed_data(line)
        self.stdout.feed_eof()
        self.returncode: int | None = None
        self._exit_rc = exit_rc
        self.pid = 42424

    async def wait(self) -> int:
        await asyncio.sleep(0.02)
        if self.returncode is None:
            self.returncode = self._exit_rc
        return self.returncode


@pytest.mark.asyncio
async def test_turn_limit_hit_returns_nonzero_without_output_and_zero_with_output(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Hitting `max_turns` must return non-zero when `output.json` is absent, and `0` when written."""
    output_file = tmp_path / ".gitseed" / "output.json"
    adapter = ClaudeCodeAdapter(
        ctx={"model": "claude-sonnet-5-5", "max_turns": 1},
        working_dir=tmp_path,
        output_file=output_file,
    )
    turn_lines = [
        b'{"type":"assistant","message":{"usage":{"input_tokens":120,"output_tokens":30},"content":[{"type":"tool_use","name":"Bash"}]}}\n',
        b'{"type":"assistant","message":{"usage":{"input_tokens":140,"output_tokens":45},"content":[{"type":"text","text":"Still working"}]}}\n',
    ]

    async def _noop_kill(proc: Any) -> None:
        proc.returncode = -15

    monkeypatch.setattr("gitseed_runner.main._terminate_process_tree", _noop_kill)
    monkeypatch.setattr(
        "gitseed_runner.main._poll_steering",
        lambda *args, **kwargs: asyncio.sleep(0, result={}),
    )

    # 1. Without `output.json`, hitting `max_turns` returns non-zero so recovery does not synthesize fake success
    with (
        patch.object(adapter, "is_binary_available", return_value=True),
        patch(
            "asyncio.create_subprocess_exec",
            return_value=_FakeTurnLimitProcess(turn_lines, exit_rc=-15),
        ),
    ):
        rc_missing, _, err_missing = await _run_cli_with_steering(
            adapter=adapter,
            env={"PATH": "/usr/bin"},
            initial_prompt="Plan changes",
            api_url="http://api:8420",
            run_token="gsr_tok",
        )
    assert err_missing is None
    assert rc_missing != 0

    # 2. When `output.json` was written before hitting `max_turns`, exit code is normalized to `0`
    output_file.parent.mkdir(parents=True, exist_ok=True)
    output_file.write_text('{"specification": "done", "acceptance_criteria": ["ok"]}', encoding="utf-8")
    adapter_ok = ClaudeCodeAdapter(
        ctx={"model": "claude-sonnet-5-5", "max_turns": 1},
        working_dir=tmp_path,
        output_file=output_file,
    )
    with (
        patch.object(adapter_ok, "is_binary_available", return_value=True),
        patch(
            "asyncio.create_subprocess_exec",
            return_value=_FakeTurnLimitProcess(turn_lines, exit_rc=-15),
        ),
    ):
        rc_present, _, err_present = await _run_cli_with_steering(
            adapter=adapter_ok,
            env={"PATH": "/usr/bin"},
            initial_prompt="Plan changes",
            api_url="http://api:8420",
            run_token="gsr_tok",
        )
    assert err_present is None
    assert rc_present == 0


@pytest.mark.asyncio
async def test_stage_reporter_fail_preserves_token_and_turn_telemetry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`_StageReporter.fail()` records accumulated token and turn metrics in `agent-result.json`."""
    ctl_dir = tmp_path / "ctl"
    ws_dir = tmp_path / "ws"
    ws_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("GITSEED_CTL_DIR", str(ctl_dir))

    adapter = ClaudeCodeAdapter(
        ctx={"model": "claude-sonnet-5-5"},
        working_dir=ws_dir,
        output_file=ws_dir / ".gitseed" / "output.json",
    )
    adapter.input_tokens = 4200
    adapter.output_tokens = 850
    adapter.context_tokens = 3900
    adapter.peak_context_tokens = 4100
    adapter.context_window_max = 200000
    adapter.turn_count = 7

    reporter = _StageReporter(
        adapter=adapter,
        is_broker_agent_mode=True,
        run_id="run_015_telemetry",
        api_url="http://api:8420",
        run_token="",
    )
    await reporter.fail(
        "Verification test command failed with exit code 1",
        exit_code=1,
        logs="FAILED tests/test_app.py",
        refresh_credentials=False,
    )

    result_data = json.loads((ctl_dir / "agent-result.json").read_text(encoding="utf-8"))
    assert result_data["status"] == "failed"
    assert result_data["input_tokens"] == 4200
    assert result_data["output_tokens"] == 850
    assert result_data["context_tokens"] == 3900
    assert result_data["peak_context_tokens"] == 4100
    assert result_data["context_window_max"] == 200000
    assert result_data["turn_count"] == 7


@pytest.mark.asyncio
async def test_parallel_sub_worktrees_skipped_for_multi_repo_workspaces(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Multi-repo workspaces execute disjoint tasks sequentially instead of single-repo sub-worktrees."""
    from gitseed_runner.main import _run_remaining_tasks

    repo_a = tmp_path / "repo_a"
    repo_b = tmp_path / "repo_b"
    (repo_a / ".git").mkdir(parents=True)
    (repo_b / ".git").mkdir(parents=True)
    out_file = repo_a / ".gitseed" / "output.json"

    adapter = ClaudeCodeAdapter(
        ctx={"model": "claude-sonnet-5-5"},
        working_dir=repo_a,
        output_file=out_file,
    )

    worktree_calls: list[Path] = []
    sequential_prompts: list[str] = []

    def _fake_create_worktree(_primary: Path, wt: Path, _br: str) -> bool:
        worktree_calls.append(wt)
        return True

    monkeypatch.setattr(
        "gitseed_runner.main.create_task_worktree",
        _fake_create_worktree,
    )
    monkeypatch.setattr(
        "gitseed_runner.main._poll_steering",
        lambda *args, **kwargs: asyncio.sleep(0, result={}),
    )

    async def _fake_seq_cli(**kwargs: Any) -> tuple[int, str, str | None]:
        sequential_prompts.append(str(kwargs.get("initial_prompt") or ""))
        out_file.parent.mkdir(parents=True, exist_ok=True)
        out_file.write_text(
            json.dumps({"summary_comment": "Completed sequential multi-repo task"}),
            encoding="utf-8",
        )
        return 0, "ok\n", None

    monkeypatch.setattr("gitseed_runner.main._run_cli_with_steering", _fake_seq_cli)

    tasks = [
        {"id": "t1", "title": "Active", "position": 0, "status": "done", "target_files": ["a.py"]},
        {"id": "t2", "title": "Task 2", "position": 1, "status": "pending", "target_files": ["repo_a/x.py"]},
        {"id": "t3", "title": "Task 3", "position": 2, "status": "pending", "target_files": ["repo_b/y.py"]},
    ]
    completed_ids = ["t1"]
    await _run_remaining_tasks(
        adapter,
        ctx={"model": "claude-sonnet-5-5"},
        child_env={"PATH": "/usr/bin"},
        api_url="http://api:8420",
        run_token="gsr_tok",
        stage="execute",
        seed_number=1,
        workspace_root=tmp_path,
        primary_dir=repo_a,
        repo_dirs={"acme/repo_a": repo_a, "acme/repo_b": repo_b},
        output_file=out_file,
        cli_kwargs={},
        logs="",
        policy_bounds_kwargs={},
        validated_output={"summary_comment": "init"},
        active_task_id="t1",
        completed_task_ids=completed_ids,
        parallel_execute=True,
        raw_tasks=tasks,
    )
    assert worktree_calls == []
    assert len(sequential_prompts) == 2
    assert completed_ids == ["t1", "t2", "t3"]


@pytest.mark.asyncio
async def test_claude_code_cli_oauth_skips_small_fast_model_pin_and_tracks_per_model_usage(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`cli_oauth` does not force `ANTHROPIC_SMALL_FAST_MODEL`, weights cache writes at 1.25x, and records `modelUsage`."""
    from gitseed_runner.main import _format_cli_stream_line

    ws_oauth = tmp_path / "ws_oauth"
    home_oauth = tmp_path / "home_oauth"
    ws_oauth.mkdir(parents=True, exist_ok=True)
    home_oauth.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("HOME", str(home_oauth))
    monkeypatch.setenv("USERPROFILE", str(home_oauth))
    monkeypatch.delenv("ANTHROPIC_SMALL_FAST_MODEL", raising=False)

    oauth_adapter = ClaudeCodeAdapter(
        ctx={
            "model": "claude-opus-4-6",
            "gateway": {"auth_mode": "cli_oauth"},
        },
        working_dir=ws_oauth,
        output_file=ws_oauth / ".gitseed" / "output.json",
    )
    env_oauth = oauth_adapter.prepare_workspace()
    assert env_oauth.get("ANTHROPIC_MODEL") == "claude-opus-4-6"
    assert "ANTHROPIC_SMALL_FAST_MODEL" not in env_oauth

    # In `api_key` (LiteLLM) mode, `ANTHROPIC_SMALL_FAST_MODEL` stays pinned to the provisioned model
    ws_api = tmp_path / "ws_api"
    ws_api.mkdir(parents=True, exist_ok=True)
    api_adapter = ClaudeCodeAdapter(
        ctx={
            "model": "claude-opus-4-6",
            "gateway": {"auth_mode": "api_key", "url": "http://litellm:4000", "api_key": "sk-gsr-1"},
        },
        working_dir=ws_api,
        output_file=ws_api / ".gitseed" / "output.json",
    )
    env_api = api_adapter.prepare_workspace()
    assert env_api.get("ANTHROPIC_SMALL_FAST_MODEL") == "claude-opus-4-6"

    # `_format_cli_stream_line` weights cache_creation at 1.25x, cache_read at 0.1x, and extracts `modelUsage`
    oauth_adapter.begin_invocation()
    result_line = json.dumps(
        {
            "type": "result",
            "usage": {
                "input_tokens": 1000,
                "cache_creation_input_tokens": 4000,
                "cache_read_input_tokens": 10000,
                "output_tokens": 500,
            },
            "modelUsage": {
                "claude-opus-4-6": {
                    "inputTokens": 1000,
                    "cacheCreationInputTokens": 4000,
                    "cacheReadInputTokens": 10000,
                    "outputTokens": 500,
                },
                "claude-haiku-4-5-20251001": {
                    "inputTokens": 2000,
                    "cacheCreationInputTokens": 0,
                    "cacheReadInputTokens": 5000,
                    "outputTokens": 300,
                },
            },
        }
    )
    _format_cli_stream_line(result_line, oauth_adapter)
    oauth_adapter.finish_invocation()

    # `input_tokens` keeps v0.1.4 token-count semantics (1000 + 4000 + 1000 = 6000),
    # while `model_usage` applies 1.25x cache-write & 0.1x cache-read API pricing weights (7000).
    assert oauth_adapter.input_tokens == 6000
    assert oauth_adapter.output_tokens == 500
    assert oauth_adapter.model_usage == {
        "claude-opus-4-6": {"input_tokens": 7000, "output_tokens": 500},
        "claude-haiku-4-5-20251001": {"input_tokens": 2500, "output_tokens": 300},
    }

    ctl_dir = tmp_path / "ctl_usage"
    monkeypatch.setenv("GITSEED_CTL_DIR", str(ctl_dir))
    reporter = _StageReporter(
        adapter=oauth_adapter,
        is_broker_agent_mode=True,
        run_id="run_015_model_usage",
        api_url="http://api:8420",
        run_token="",
    )
    await reporter.fail("stop", exit_code=1, logs="log", refresh_credentials=False)
    saved = json.loads((ctl_dir / "agent-result.json").read_text(encoding="utf-8"))
    assert saved["model_usage"] == oauth_adapter.model_usage


def test_antigravity_unified_oauth_session_flags_and_language_server_token_sync(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`AntigravityAdapter` mirrors unified CLI OAuth tokens to `jetski-standalone-oauth-token-unified` and writes unified session flag files."""
    import time

    from gitseed_runner.adapters import AntigravityAdapter

    home_dir = tmp_path / "home"
    ws_dir = tmp_path / "ws"
    home_dir.mkdir(parents=True)
    ws_dir.mkdir(parents=True)
    monkeypatch.setenv("HOME", str(home_dir))
    monkeypatch.setenv("USERPROFILE", str(home_dir))

    unified_v1 = json.dumps(
        {
            "token": {
                "access_token": "ya29.unified-v1",
                "refresh_token": "1//unified-refresh",
            },
            "auth_method": "oauth",
            "unified": True,
            "id_token_email": "dev@example.com",
        }
    )
    adapter = AntigravityAdapter(
        ctx={
            "runtime": "antigravity",
            "provider": "antigravity",
            "model": "gemini-4-neon",
            "gateway": {
                "auth_mode": "cli_oauth",
                "cli_auth_bundle": {
                    ".gemini/antigravity-cli/antigravity-oauth-token-unified": unified_v1,
                },
            },
        },
        working_dir=ws_dir,
        output_file=ws_dir / ".gitseed" / "output.json",
    )
    env = adapter.prepare_workspace()
    assert env.get("AGY_CLI_FORCE_FILE_TOKEN_STORAGE") == "1"

    gem_dir = home_dir / ".gemini"
    agy_dir = gem_dir / "antigravity-cli"
    assert (gem_dir / "jetski-standalone-oauth-token-unified").read_text(
        encoding="utf-8"
    ).strip() == unified_v1
    assert (gem_dir / "antigravity-unified-session").is_file()
    assert (gem_dir / "jetski-standalone-oauth-token-unified-session").is_file()
    assert (agy_dir / "antigravity-oauth-token-unified-session").is_file()
    assert not (gem_dir / "jetski-standalone-oauth-token").exists()

    # Simulate language server refreshing `jetski-standalone-oauth-token-unified` and writing a 0-byte marker file
    unified_v2 = unified_v1.replace("ya29.unified-v1", "ya29.unified-v2")
    time.sleep(0.02)
    (gem_dir / "jetski-standalone-oauth-token-unified").write_text(unified_v2, encoding="utf-8")
    (gem_dir / "antigravity-unified-session").write_bytes(b"")

    collected = adapter.collect_updated_cli_auth_bundle(strict_runtime=True)
    assert collected is not None
    assert collected[".gemini/jetski-standalone-oauth-token-unified"] == unified_v2
    assert collected[".gemini/antigravity-cli/antigravity-oauth-token-unified"] == unified_v2
    assert collected[".gemini/antigravity-unified-session"] == "1"


def test_build_stage_prompt_injects_repo_specs_and_adrs_by_default(tmp_path: Path) -> None:
    """`build_stage_prompt` discovers `AGENTS.md`, `docs/adr/`, and `docs/specs/` and injects stage-specific ADR/spec sync guidance unless opted out."""
    from gitseed_runner.prompts import build_stage_prompt

    ws = tmp_path / "repo"
    (ws / "docs" / "adr").mkdir(parents=True)
    (ws / "docs" / "specs").mkdir(parents=True)
    (ws / "AGENTS.md").write_text("# Agents\n", encoding="utf-8")
    (ws / "docs" / "adr" / "0001-broker.md").write_text("# ADR 1\n", encoding="utf-8")
    (ws / "docs" / "specs" / "auth.md").write_text("# Auth Spec\n", encoding="utf-8")

    out_file = ws / ".gitseed" / "output.json"
    for stage, expected_phrase in (
        ("ideate", "supersedes an existing ADR"),
        ("plan", "docs/adr/NNNN-<slug>.md"),
        ("execute", "merge atomically"),
        ("review", "contradict accepted ADRs"),
    ):
        prompt = build_stage_prompt(
            {
                "stage": stage,
                "project_slug": "acme",
                "seed_number": 7,
                "title": "Add OAuth PKCE",
                "description": "Support PKCE",
                "sandbox_config": {},
            },
            out_file,
            workspace_dir=ws,
        )
        assert "## Repository Specs, Invariants & ADRs (Living Truth)" in prompt
        assert "`AGENTS.md`" in prompt
        assert "`docs/adr/0001-broker.md`" in prompt
        assert "`docs/specs/auth.md`" in prompt
        assert expected_phrase in prompt

    # Opt-out (`auto_update_docs_and_adrs: False`) omits the section
    disabled_prompt = build_stage_prompt(
        {
            "stage": "plan",
            "project_slug": "acme",
            "seed_number": 7,
            "title": "Add OAuth PKCE",
            "description": "Support PKCE",
            "sandbox_config": {"auto_update_docs_and_adrs": False},
        },
        out_file,
        workspace_dir=ws,
    )
    assert "## Repository Specs, Invariants & ADRs (Living Truth)" not in disabled_prompt


def test_build_stage_prompt_injects_follow_up_guidance_and_honors_off_mode(
    tmp_path: Path,
) -> None:
    """Execute and Review prompts include follow-up guidance by default and omit it when follow_up_mode='off'."""
    from gitseed_runner.prompts import build_stage_prompt

    ws = tmp_path / "workspace"
    ws.mkdir()
    out_file = ws / ".gitseed" / "output.json"

    for stage in ("execute", "review"):
        prompt = build_stage_prompt(
            {
                "stage": stage,
                "project_slug": "acme",
                "seed_number": 9,
                "title": "Add webhooks",
                "description": "Add webhook delivery",
                "sandbox_config": {"follow_up_max_per_seed": 3},
                "existing_project_seeds": [
                    {"number": 4, "title": "Add CSV/JSON export", "status": "staged"},
                ],
            },
            out_file,
            workspace_dir=ws,
        )
        assert "## Optional Follow-Up Seed Suggestions (`suggested_follow_ups`)" in prompt
        assert "at most **3** item(s)" in prompt
        assert "Avoid duplicates" in prompt
        assert "#4 Add CSV/JSON export (`staged`)" in prompt

    off_prompt = build_stage_prompt(
        {
            "stage": "review",
            "project_slug": "acme",
            "seed_number": 9,
            "title": "Add webhooks",
            "description": "Add webhook delivery",
            "sandbox_config": {"follow_up_mode": "off"},
        },
        out_file,
        workspace_dir=ws,
    )
    assert "## Optional Follow-Up Seed Suggestions (`suggested_follow_ups`)" not in off_prompt






