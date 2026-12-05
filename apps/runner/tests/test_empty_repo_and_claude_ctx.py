"""Regression tests for 0-commit (empty/unborn) repositories and Claude Code stream-json context tracking."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
from gitseed_runner.adapters import ClaudeCodeAdapter
from gitseed_runner.broker_modes import (
    _clone_clean_repo_for_finalize,
    prepare_unborn_base_commit,
    run_finalize_mode,
)
from gitseed_runner.git_ops import clone_project_repositories, get_repo_heads
from gitseed_runner.gitsafe import (
    UNBORN_REPO_SHA,
    construct_clean_commit_and_verify_policy,
    is_unborn_repo_sha,
    run_safe_git,
)
from gitseed_runner.main import _format_cli_stream_line


def test_empty_repo_prepare_and_orphan_policy_commit(tmp_path: Path) -> None:
    """Cloning a 0-commit bare repository yields UNBORN_REPO_SHA and supports clean commit verification."""
    bare_remote = tmp_path / "empty-origin.git"
    subprocess.run(
        ["git", "init", "--bare", "--initial-branch=main", str(bare_remote)],
        check=True,
        capture_output=True,
    )

    ws_dir = tmp_path / "workspace"
    _, repo_dirs = clone_project_repositories(
        ws_dir,
        [
            {
                "full_name": "acme/greenfield",
                "clone_url": str(bare_remote),
                "clean_remote_url": str(bare_remote),
                "default_branch": "main",
                "is_primary": True,
            }
        ],
        stage="execute",
        seed_number=1,
        project_slug="acme",
        warm_workspace=False,
    )
    assert "acme/greenfield" in repo_dirs
    heads = get_repo_heads(repo_dirs)
    assert heads == {"acme/greenfield": UNBORN_REPO_SHA}
    assert is_unborn_repo_sha(heads["acme/greenfield"])

    # Agent writes new starter files into /workspace
    (ws_dir / "README.md").write_text("# Greenfield Project\n", encoding="utf-8")
    (ws_dir / "src").mkdir()
    (ws_dir / "src" / "app.py").write_text("print('hello')\n", encoding="utf-8")
    (ws_dir / ".env").write_text("TOP_SECRET=1\n", encoding="utf-8")

    # Direct orphan mode with blocked_paths_action='revert' strips .env and commits clean files
    clean_dir = tmp_path / "clean-direct"
    ok, err = _clone_clean_repo_for_finalize(
        clean_repo_dir=clean_dir,
        full_name="acme/greenfield",
        remote_url=str(bare_remote),
        default_branch="main",
        base_sha=UNBORN_REPO_SHA,
    )
    assert ok, err

    res = construct_clean_commit_and_verify_policy(
        clean_repo_dir=clean_dir,
        workspace_repo_dir=ws_dir,
        base_sha=UNBORN_REPO_SHA,
        seed_branch="gitseed/acme/seed-1",
        commit_message="feat(seed-1): bootstrap greenfield app",
        blocked_paths_action="revert",
    )
    assert res.ok, res.error
    assert res.has_changes is True
    assert res.commit_sha is not None
    assert ".env" in res.blocked_paths_violations
    assert res.diff_stats["files"] == 2


@pytest.mark.asyncio
async def test_finalize_bootstraps_empty_repo_default_branch_and_pushes_seed_branch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """run_finalize_mode on an empty 0-commit repo initializes origin/main (--allow-empty) and pushes seed branch."""
    bare_remote = tmp_path / "remote-empty.git"
    subprocess.run(
        ["git", "init", "--bare", "--initial-branch=main", str(bare_remote)],
        check=True,
        capture_output=True,
    )

    ws_dir = tmp_path / "workspace"
    ctl_dir = tmp_path / "ctl"
    sec_dir = tmp_path / "secrets"
    ws_dir.mkdir()
    ctl_dir.mkdir()
    sec_dir.mkdir()

    # Prepare workspace as an empty repo + agent-authored files
    clone_project_repositories(
        ws_dir,
        [
            {
                "full_name": "acme/empty-app",
                "clone_url": str(bare_remote),
                "clean_remote_url": str(bare_remote),
                "default_branch": "main",
                "is_primary": True,
            }
        ],
        stage="execute",
        seed_number=1,
        project_slug="acme",
        warm_workspace=False,
    )
    (ws_dir / "index.ts").write_text("export const ready = true;\n", encoding="utf-8")

    run_id = "run_empty123456"
    (ctl_dir / "agent-result.json").write_text(
        json.dumps(
            {
                "status": "succeeded",
                "exit_code": 0,
                "input_tokens": 1200,
                "output_tokens": 400,
                "context_tokens": 1600,
                "peak_context_tokens": 1600,
                "context_window_max": 1_000_000,
                "turn_count": 2,
                "stage_output": {
                    "summary_comment": "Created initial TypeScript entrypoint",
                    "files_modified": ["index.ts"],
                },
            }
        ),
        encoding="utf-8",
    )
    (ctl_dir / f"{run_id}.agent-done").write_text(
        json.dumps({"exit_code": 0}), encoding="utf-8"
    )

    monkeypatch.setenv("GITSEED_WORKSPACE", str(ws_dir))
    monkeypatch.setenv("GITSEED_CTL_DIR", str(ctl_dir))
    monkeypatch.setenv("GITSEED_SECRETS_DIR", str(sec_dir))
    monkeypatch.setenv("GITSEED_RUN_ID", run_id)
    monkeypatch.setenv("GITSEED_RUN_TOKEN", "gsr_finalize_token_value_123456")
    monkeypatch.setenv("GITSEED_API_URL", "http://core.local")

    fin_ctx = {
        "run_id": run_id,
        "seed_id": "sed_1",
        "seed_number": 1,
        "project_id": "prj_1",
        "project_slug": "acme",
        "stage": "execute",
        "runtime": "claude-code",
        "model": "claude-opus-4-6",
        "seed_branch": "gitseed/acme/seed-1",
        "base_heads": {"acme/empty-app": UNBORN_REPO_SHA},
        "remote_seed_heads": {"acme/empty-app": ""},
        "blocked_paths": [],
        "blocked_paths_action": "fail",
        "repositories": [
            {
                "id": 1,
                "backend_id": "bnd_git",
                "provider": "local",
                "full_name": "acme/empty-app",
                "default_branch": "main",
                "is_primary": True,
                "clone_url": str(bare_remote),
                "clean_remote_url": str(bare_remote),
            }
        ],
    }

    reported: dict[str, Any] = {}

    async def _fake_report_complete(api_url: str, tok: str, **kwargs: Any) -> None:
        reported.update(kwargs)

    with (
        patch("gitseed_runner.broker_modes.fetch_finalize_context", return_value=fin_ctx),
        patch(
            "gitseed_runner.broker_modes.request_git_push_credential",
            return_value={
                "repository_full_name": "acme/empty-app",
                "push_url": str(bare_remote),
                "clean_remote_url": str(bare_remote),
                "username": "git",
                "push_token": "",
            },
        ),
    ):
        rc = await run_finalize_mode(report_complete_fn=_fake_report_complete)

    assert rc == 0, reported
    assert reported["status"] == "succeeded"
    assert reported["context_window_max"] == 1_000_000
    trusted = reported["trusted"]
    assert trusted["pushed"] is True
    assert trusted["commit_sha"]
    root_sha = trusted["base_heads"]["acme/empty-app"]
    assert root_sha and not is_unborn_repo_sha(root_sha)

    # Verify remote now has an empty `main` branch AND `gitseed/acme/seed-1` parented on `main`!
    rc_main, out_main, _ = run_safe_git(["rev-parse", "refs/heads/main"], bare_remote)
    assert rc_main == 0 and out_main == root_sha
    rc_ls_main, ls_main, _ = run_safe_git(["ls-tree", "-r", "refs/heads/main"], bare_remote)
    assert rc_ls_main == 0 and ls_main == ""

    rc_seed, out_seed, _ = run_safe_git(
        ["rev-parse", "refs/heads/gitseed/acme/seed-1"], bare_remote
    )
    assert rc_seed == 0 and out_seed == trusted["commit_sha"]
    rc_diff, diff_names, _ = run_safe_git(
        ["diff", "--name-only", "refs/heads/main..refs/heads/gitseed/acme/seed-1"],
        bare_remote,
    )
    assert rc_diff == 0 and diff_names.strip() == "index.ts"

    # Second run against now-initialized remote reuses remote `main` without pushing another root commit
    clean2 = tmp_path / "clean2"
    ok2, _ = _clone_clean_repo_for_finalize(
        clean_repo_dir=clean2,
        full_name="acme/empty-app",
        remote_url=str(bare_remote),
        default_branch="main",
        base_sha=UNBORN_REPO_SHA,
    )
    assert ok2
    b_ok, eff_sha, needs_push, _ = prepare_unborn_base_commit(
        clean2, default_branch="main", base_sha=UNBORN_REPO_SHA
    )
    assert b_ok and eff_sha == root_sha and needs_push is False


def test_claude_stream_json_result_does_not_inflate_per_turn_context(tmp_path: Path) -> None:
    """Claude `result` summary events must not overwrite single-turn context_tokens with cumulative sums."""
    adapter = ClaudeCodeAdapter(
        ctx={"model": "claude-opus-4-6", "gateway": {"auth_mode": "cli_oauth"}},
        working_dir=tmp_path,
        output_file=tmp_path / "output.json",
    )
    adapter.begin_invocation()

    # Turn 1: 42k context
    _format_cli_stream_line(
        json.dumps(
            {
                "type": "assistant",
                "message": {
                    "role": "assistant",
                    "usage": {
                        "input_tokens": 500,
                        "cache_creation_input_tokens": 1500,
                        "cache_read_input_tokens": 40_000,
                        "output_tokens": 300,
                    },
                },
            }
        ),
        adapter,
    )
    # Turn 2: 55k context
    _format_cli_stream_line(
        json.dumps(
            {
                "type": "assistant",
                "message": {
                    "role": "assistant",
                    "usage": {
                        "input_tokens": 400,
                        "cache_creation_input_tokens": 600,
                        "cache_read_input_tokens": 53_000,
                        "output_tokens": 1000,
                    },
                },
            }
        ),
        adapter,
    )
    assert adapter.context_tokens == 55_000
    assert adapter.peak_context_tokens == 55_000
    assert adapter.turn_count == 2

    # Final Claude Code `result` summary event with cumulative 480k cache_read across 10 tool calls + 1M contextWindow
    _format_cli_stream_line(
        json.dumps(
            {
                "type": "result",
                "subtype": "success",
                "num_turns": 10,
                "usage": {
                    "input_tokens": 3200,
                    "cache_creation_input_tokens": 14_000,
                    "cache_read_input_tokens": 480_000,
                    "output_tokens": 6500,
                },
                "modelUsage": {
                    "claude-opus-4-6": {
                        "inputTokens": 3200,
                        "outputTokens": 6500,
                        "contextWindow": 1_000_000,
                    }
                },
            }
        ),
        adapter,
    )

    # Single-turn context stays at real 55k (NOT cumulative 503.7k!), while 1M contextWindow & cumulative billed tokens are captured!
    assert adapter.context_tokens == 55_000
    assert adapter.peak_context_tokens == 55_000
    assert adapter.context_window_max == 1_000_000
    assert adapter.input_tokens == 3200 + 14_000 + (480_000 // 10)
    assert adapter.output_tokens == 6500
