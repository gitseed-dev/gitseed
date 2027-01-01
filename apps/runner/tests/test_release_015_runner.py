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


