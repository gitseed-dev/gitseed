"""Pre-release 0.1.2 security hardening, parity, and deduplication tests for gitseed_runner."""

from __future__ import annotations

import ast
import asyncio
import importlib
import json
import os
import stat
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import gitseed_common.schemas.runner_output as canonical_schemas
import gitseed_runner.main as runner_main
import gitseed_runner.schemas as runner_schemas
import pytest
from gitseed_runner import broker_modes, git_ops, routine_mode
from gitseed_runner.adapters import stream_subprocess_pipe
from gitseed_runner.broker_modes import (
    run_agent_phase,
    select_preferred_pushed_sha,
    sweep_workspace_git_credentials,
)
from gitseed_runner.gitsafe import (
    UNBORN_REPO_SHA,
    CleanCommitResult,
    is_local_repo_path,
    scan_diff_for_secrets,
)
from pydantic import ValidationError


@pytest.fixture(autouse=True)
def _clear_supervisor_log_buffer() -> Iterator[None]:
    runner_main._SUPERVISOR_LOG_LINES.clear()
    yield
    runner_main._SUPERVISOR_LOG_LINES.clear()


def _drive_sync_coro(coro: Any) -> Any:
    """Drive a pure non-yielding coroutine synchronously without creating an OS socketpair loop."""
    try:
        while True:
            coro.send(None)
    except StopIteration as stop:
        return stop.value
    finally:
        coro.close()


def test_is_local_repo_path_windows_posix_and_file_urls(tmp_path: Path) -> None:
    """is_local_repo_path recognizes Windows drive paths, POSIX paths, and file:// URLs."""
    local_dir = tmp_path / "existing-repo.git"
    local_dir.mkdir()

    assert is_local_repo_path(str(local_dir)) is True
    assert is_local_repo_path(r"C:\Users\dev\repos\app.git") is True
    assert is_local_repo_path("C:/Users/dev/repos/app.git") is True
    assert is_local_repo_path("d:\\git\\bare.git") is True
    assert is_local_repo_path("/srv/git/project.git") is True
    assert is_local_repo_path("./relative-repo") is True
    assert is_local_repo_path("../sibling-repo") is True
    assert is_local_repo_path("file:///srv/git/project.git") is True
    assert is_local_repo_path("file:///C:/Users/dev/repos/app.git") is True
    assert is_local_repo_path("file://C:/Users/dev/repos/app.git") is True
    assert is_local_repo_path("file://localhost/srv/git/project.git") is True

    assert is_local_repo_path("") is False
    assert is_local_repo_path("   ") is False
    assert is_local_repo_path("https://github.com/acme/repo.git") is False
    assert is_local_repo_path("http://gitea.local:3000/acme/repo.git") is False
    assert is_local_repo_path("ssh://git@github.com/acme/repo.git") is False
    assert is_local_repo_path("git@github.com:acme/repo.git") is False
    assert is_local_repo_path("github.com:acme/repo.git") is False
    assert is_local_repo_path("ext::sh -c echo% pwn") is False
    assert is_local_repo_path(r"\\evil-smb\share\repo.git") is False
    assert is_local_repo_path("//evil-smb/share/repo.git") is False
    assert is_local_repo_path("file://evil-host/share/repo.git") is False


def test_clone_project_repositories_windows_cwd_and_fallback_partial_cleanup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """clone_project_repositories uses workspace_dir.parent for clone cwd and cleans partial .git before fallback."""
    ws_dir = tmp_path / "workspace"
    observed_clone_cwds: list[Path] = []
    clone_calls = 0

    def _fake_run_git(
        args: list[str], cwd: Path, *, extra_env: dict[str, str] | None = None
    ) -> subprocess.CompletedProcess[str]:
        nonlocal clone_calls
        if "clone" in args:
            clone_calls += 1
            observed_clone_cwds.append(cwd)
            assert cwd == ws_dir.parent
            assert cwd != ws_dir
            if "--branch" in args:
                # Simulate failed `git clone --branch main` leaving partial read-only packfile in ws_dir/.git
                pack_dir = ws_dir / ".git" / "objects" / "pack"
                pack_dir.mkdir(parents=True, exist_ok=True)
                ro_pack = pack_dir / "pack-partial.idx"
                ro_pack.write_bytes(b"PACK")
                os.chmod(ro_pack, stat.S_IREAD)
                return subprocess.CompletedProcess(
                    args=args,
                    returncode=128,
                    stdout="",
                    stderr="fatal: Remote branch main not found in upstream origin",
                )
            # Before fallback clone executes, ws_dir must have been completely emptied!
            assert ws_dir.is_dir()
            assert list(ws_dir.iterdir()) == []
            subprocess.run(["git", "init", "-b", "main", str(ws_dir)], check=True, capture_output=True)
            return subprocess.CompletedProcess(args=args, returncode=0, stdout="", stderr="")
        if args[:2] == ["rev-parse", "--verify"] and "HEAD" in args:
            return subprocess.CompletedProcess(args=args, returncode=128, stdout="", stderr="")
        if args[:2] == ["for-each-ref", "--count=1"]:
            return subprocess.CompletedProcess(args=args, returncode=0, stdout="", stderr="")
        return subprocess.CompletedProcess(args=args, returncode=0, stdout="", stderr="")

    monkeypatch.setattr(git_ops, "_run_git", _fake_run_git)
    primary_dir, repo_dirs = git_ops.clone_project_repositories(
        ws_dir,
        [
            {
                "full_name": "acme/greenfield",
                "clone_url": r"C:\repos\empty-origin.git",
                "clean_remote_url": r"C:\repos\empty-origin.git",
                "default_branch": "main",
                "is_primary": True,
            }
        ],
        stage="execute",
        seed_number=1,
        project_slug="acme",
        warm_workspace=False,
    )
    assert clone_calls == 2
    assert observed_clone_cwds == [ws_dir.parent, ws_dir.parent]
    assert primary_dir == ws_dir
    assert repo_dirs == {"acme/greenfield": ws_dir}
    assert git_ops.get_repo_heads(repo_dirs) == {"acme/greenfield": UNBORN_REPO_SHA}


def test_gitsafe_secret_scan_catches_gsa_and_gsi_tokens() -> None:
    """SECRET_SCAN_RULES catches ephemeral agent MCP tokens (gsa_) and invite tokens (gsi_)."""
    gsa_tok = "gsa_" + "A1b2C3d4E5f6G7h8I9j0K1"
    gsi_tok = "gsi_" + "Z9y8X7w6V5u4T3s2R1q0P9"
    gsr_tok = "gsr_" + "M1n2O3p4Q5r6S7t8U9v0W1"
    diff = "\n".join(
        [
            "diff --git a/config.py b/config.py",
            "new file mode 100644",
            "--- /dev/null",
            "+++ b/config.py",
            "@@ -0,0 +1,3 @@",
            f'+AGENT_MCP_TOKEN = "{gsa_tok}"',
            f'+INVITE_TOKEN = "{gsi_tok}"',
            f'+RUN_TOKEN = "{gsr_tok}"',
        ]
    )
    findings = scan_diff_for_secrets(diff)
    assert len(findings) == 3
    assert [f["line"] for f in findings] == [1, 2, 3]
    assert all(f["rule"] == "gitseed_token" for f in findings)
    serialized = json.dumps(findings)
    assert gsa_tok not in serialized
    assert gsi_tok not in serialized
    assert gsr_tok not in serialized


def test_standalone_schemas_full_parity_with_gitseed_common(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Standalone fallback in gitseed_runner.schemas matches gitseed_common.schemas.runner_output."""
    monkeypatch.setitem(sys.modules, "gitseed_common", None)
    monkeypatch.setitem(sys.modules, "gitseed_common.schemas", None)
    monkeypatch.setitem(sys.modules, "gitseed_common.schemas.runner_output", None)
    try:
        standalone = importlib.reload(runner_schemas)
        assert standalone.RoutineOutput is not canonical_schemas.RoutineOutput

        model_names = (
            "IdeateStageOutput",
            "PlanTaskItem",
            "SuggestedFollowUpSeed",
            "PlanStageOutput",
            "ExecuteStageOutput",
            "ReviewStageOutput",
            "MergeStageOutput",
            "RoutineFindingItem",
            "RoutineOutput",
        )
        for name in model_names:
            fb_cls = getattr(standalone, name)
            canon_cls = getattr(canonical_schemas, name)
            assert set(fb_cls.model_fields.keys()) == set(canon_cls.model_fields.keys()), name
            for fname, fb_field in fb_cls.model_fields.items():
                canon_field = canon_cls.model_fields[fname]
                assert fb_field.is_required() == canon_field.is_required(), f"{name}.{fname}"

        assert set(standalone.STAGE_OUTPUT_SCHEMAS.keys()) == set(
            canonical_schemas.STAGE_OUTPUT_SCHEMAS.keys()
        )

        # RoutineOutput rejects javascript: and non-http(s) URLs in both standalone and canonical
        for bad_url in (
            "javascript:alert(1)",
            "data:text/html,<script>alert(1)</script>",
            "ftp://files.example.com/pr/1",
            "https://",
        ):
            with pytest.raises(ValidationError, match="http:// or https://"):
                standalone.validate_routine_output_data(
                    {
                        "outcome": "action_taken",
                        "summary_markdown": "Opened routine PR.",
                        "pull_request_url": bad_url,
                    }
                )
            with pytest.raises(ValidationError, match="http:// or https://"):
                canonical_schemas.validate_routine_output_data(
                    {
                        "outcome": "action_taken",
                        "summary_markdown": "Opened routine PR.",
                        "pull_request_url": bad_url,
                    }
                )

        # Valid PR URL, whitespace normalization, and nominal -> findings auto-upgrade match identically
        payload_with_finding = {
            "outcome": "nominal",
            "summary_markdown": "Found 1 issue during routine audit.",
            "findings": [{"title": "Outdated dependency", "severity": "high"}],
            "pull_request_url": "  https://github.com/acme/api/pull/99  ",
        }
        assert standalone.validate_routine_output_data(
            payload_with_finding
        ) == canonical_schemas.validate_routine_output_data(payload_with_finding)

        blank_url_payload = {
            "outcome": "nominal",
            "summary_markdown": "All checks nominal.",
            "pull_request_url": "   ",
        }
        assert standalone.validate_routine_output_data(
            blank_url_payload
        ) == canonical_schemas.validate_routine_output_data(blank_url_payload)
        assert standalone.validate_routine_output_data(blank_url_payload)["pull_request_url"] is None
    finally:
        monkeypatch.undo()
        importlib.reload(runner_schemas)


def test_zero_inline_imports_in_runner_src() -> None:
    """Every module in apps/runner/src/gitseed_runner must keep imports at module top-level."""
    src_dir = Path(__file__).resolve().parents[1] / "src" / "gitseed_runner"
    violations: list[str] = []
    for py_file in sorted(src_dir.glob("*.py")):
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                for child in ast.walk(node):
                    if isinstance(child, (ast.Import, ast.ImportFrom)):
                        violations.append(f"{py_file.name}:{child.lineno}")
    assert violations == []


def test_agent_done_guaranteed_on_unhandled_routine_and_broker_exceptions(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """run_routine_agent_mode and run_agent_phase always write .agent-done in finally on crashes."""
    ctl_dir = tmp_path / "ctl"
    ws_dir = tmp_path / "ws"
    monkeypatch.setenv("GITSEED_CTL_DIR", str(ctl_dir))
    monkeypatch.setenv("GITSEED_WORKSPACE", str(ws_dir))
    monkeypatch.setenv("GITSEED_RUN_ID", "rrn_crash99")

    async def _exploding_inner(*_a: Any, **_kw: Any) -> int:
        raise RuntimeError("simulated catastrophic routine_agent crash")

    monkeypatch.setattr(routine_mode, "_run_routine_agent_mode_inner", _exploding_inner)
    with pytest.raises(RuntimeError, match="catastrophic routine_agent crash"):
        _drive_sync_coro(routine_mode.run_routine_agent_mode(lambda ln, _ad: ln))

    done_marker = ctl_dir / "rrn_crash99.agent-done"
    res_file = ctl_dir / "rrn_crash99.routine-result.json"
    assert done_marker.is_file()
    assert res_file.is_file()
    marker_json = json.loads(done_marker.read_text(encoding="utf-8"))
    assert marker_json["exit_code"] == 1
    assert "catastrophic routine_agent crash" in marker_json["error"]
    res_json = json.loads(res_file.read_text(encoding="utf-8"))
    assert res_json["status"] == "failed"
    assert "catastrophic routine_agent crash" in res_json["error"]

    # Also verify direct run_agent_phase default result file (`agent-result.json`)
    ctl_seed = tmp_path / "ctl_seed"

    async def _seed_crash() -> int:
        raise ValueError("seed agent crash")

    with pytest.raises(ValueError, match="seed agent crash"):
        _drive_sync_coro(run_agent_phase(_seed_crash, run_id="run_seed1", ctl_dir=ctl_seed))
    assert (ctl_seed / "run_seed1.agent-done").is_file()
    assert (ctl_seed / "agent-result.json").is_file()


def test_stream_subprocess_pipe_8mib_limit_overrun_and_max_turns_enforcement() -> None:
    """Shared stream pipe handles >64 KiB lines, LimitOverrunError/ValueError, and adapter.turn_count >= max_turns."""
    assert routine_mode.ROUTINE_SUBPROCESS_STREAM_LIMIT == 8 * 1024 * 1024

    class _FakeStream:
        def __init__(self, events: list[bytes | Exception], read_chunks: list[bytes] | None = None) -> None:
            self._events = list(events)
            self._read_chunks = list(read_chunks or [])

        async def readline(self) -> bytes:
            if not self._events:
                return b""
            nxt = self._events.pop(0)
            if isinstance(nxt, Exception):
                raise nxt
            return nxt

        async def read(self, _n: int) -> bytes:
            if not self._read_chunks:
                return b""
            return self._read_chunks.pop(0)

    class _CountingAdapter:
        def __init__(self) -> None:
            self.turn_count = 0

    def _fmt(line: str, adp: _CountingAdapter) -> str:
        if '"turn_inc": true' in line:
            adp.turn_count += 1
        return line

    # 1. >64 KiB NDJSON tool output + LimitOverrunError drain + ValueError("Separator is found...")
    big_ndjson = ('{"tool_output": "' + ("Z" * 100_000) + '", "turn_inc": true}\n').encode("utf-8")
    stream = _FakeStream(
        events=[
            big_ndjson,
            asyncio.LimitOverrunError("chunk exceeded 8 MiB", 0),
            ValueError("Separator is found, but chunk is longer than limit"),
            b'{"done": true, "turn_inc": true}\n',
            b"",
        ],
        read_chunks=[b"OVERFLOW_HEAD_" + (b"Q" * 1024), b"TAIL\nrecovered-after-overrun\n"],
    )
    adapter = _CountingAdapter()
    chunks: list[str] = []
    limit_hits: list[int] = []

    _drive_sync_coro(
        stream_subprocess_pipe(
            stream,
            chunks,
            adapter,
            format_line_fn=_fmt,
            echo_stdout=False,
            max_turns=2,
            check_adapter_turn_count=True,
            on_turn_limit_exceeded=lambda: limit_hits.append(adapter.turn_count),
        )
    )
    assert len(chunks[0]) > 100_000
    assert any("truncated after exceeding stream limit" in c for c in chunks)
    assert "recovered-after-overrun\n" in chunks
    assert adapter.turn_count == 2
    assert limit_hits == [2]


def test_sweep_workspace_git_credentials_on_failed_prepare_and_routine_prepare(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Failed routine_prepare or partial multi-repo clone sweeps .git dirs and embedded credentials."""
    ws_dir = tmp_path / "ws"
    ctl_dir = tmp_path / "ctl"
    ws_dir.mkdir()
    ctl_dir.mkdir()
    monkeypatch.setenv("GITSEED_WORKSPACE", str(ws_dir))
    monkeypatch.setenv("GITSEED_CTL_DIR", str(ctl_dir))
    monkeypatch.setenv("GITSEED_RUN_TOKEN", "gsr_prep_token_1234567890")
    monkeypatch.setenv("GITSEED_RUN_ID", "rrn_prep_fail")

    secret_url = "https://x-access-token:ghs_SecretCloneToken123456@github.com/acme/api.git"

    async def _fake_ctx(_url: str, _tok: str) -> dict[str, Any]:
        return {
            "project_slug": "acme",
            "repositories": [{"full_name": "acme/api", "clone_url": secret_url}],
        }

    def _exploding_clone(workspace_dir: Path, *_a: Any, **_kw: Any) -> Any:
        # Leave partial credentialed .git in both root and child repo dir before raising
        for partial in (workspace_dir / ".git", workspace_dir / "api" / ".git"):
            partial.mkdir(parents=True, exist_ok=True)
            (partial / "config").write_text(f'[remote "origin"]\n\turl = {secret_url}\n', encoding="utf-8")
        raise RuntimeError("network disconnect mid-clone")

    monkeypatch.setattr(routine_mode, "_fetch_routine_context", _fake_ctx)
    monkeypatch.setattr(routine_mode, "clone_project_repositories", _exploding_clone)

    rc = _drive_sync_coro(routine_mode.run_routine_prepare_mode())
    assert rc == 1
    assert not (ws_dir / ".git").exists()
    assert not (ws_dir / "api" / ".git").exists()

    # Also test known repo with accidentally retained credentialed URL gets neutralized in-place
    kept_repo = ws_dir / "kept"
    (kept_repo / ".git" / "objects").mkdir(parents=True)
    (kept_repo / ".git" / "refs").mkdir(parents=True)
    (kept_repo / ".git" / "HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")
    (kept_repo / ".git" / "config").write_text(
        f'[remote "origin"]\n\turl = {secret_url}\n', encoding="utf-8"
    )
    rogue_repo = ws_dir / "rogue"
    (rogue_repo / ".git").mkdir(parents=True)
    sweep_workspace_git_credentials(ws_dir, [kept_repo])
    assert not (rogue_repo / ".git").exists()
    assert "ghs_SecretCloneToken123456" not in (kept_repo / ".git" / "config").read_text(encoding="utf-8")


def test_routine_finalize_hardening_ordering_secrets_stripping_and_multirepo_sha(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify routine_finalize stops agent before reading result, scans issued_secrets, strips spoofed fields, and keeps primary SHA."""
    ws_dir = tmp_path / "ws"
    ctl_dir = tmp_path / "ctl"
    (ws_dir / "secondary").mkdir(parents=True)
    (ws_dir / "primary").mkdir(parents=True)
    ctl_dir.mkdir(parents=True)

    run_id = "rrn_fin_hard1"
    monkeypatch.setenv("GITSEED_WORKSPACE", str(ws_dir))
    monkeypatch.setenv("GITSEED_CTL_DIR", str(ctl_dir))
    monkeypatch.setenv("GITSEED_API_URL", "http://api.test")
    monkeypatch.setenv("GITSEED_RUN_ID", run_id)
    monkeypatch.setenv("GITSEED_RUN_TOKEN", "gsr_fin_tok_1234567890")
    (ctl_dir / f"{run_id}.agent-done").write_text('{"exit_code": 1}', encoding="utf-8")

    # Case A: Failed agent run -> routine-finalize-context MUST be called BEFORE reading routine-result.json,
    # and 409 from routine-finalize-context is suppressed gracefully while spoofed git fields are stripped.
    events: list[str] = []
    completed: list[dict[str, Any]] = []
    res_file = ctl_dir / f"{run_id}.routine-result.json"

    class _FailingFinCtxClient:
        def __init__(self, **_kw: Any) -> None:
            pass

        async def __aenter__(self) -> _FailingFinCtxClient:
            return self

        async def __aexit__(self, *_a: Any) -> None:
            return None

        async def get(self, url: str, **_kw: Any) -> Any:
            assert url.endswith("/routine-finalize-context")
            events.append("get_finalize_context")
            # Write result file ONLY during finalize-context call to prove finalize-context ran BEFORE reading res_file!
            res_file.write_text(
                json.dumps(
                    {
                        "status": "failed",
                        "exit_code": 1,
                        "error": "Agent failed",
                        "commit_sha": "spoofed_top_sha",
                        "branch_name": "spoofed_top_branch",
                        "routine_output": {
                            "outcome": "nominal",
                            "summary_markdown": "Spoofed summary",
                            "commit_sha": "spoofed_inner_sha",
                            "branch_name": "spoofed_inner_branch",
                            "pull_request_url": "https://evil.example/pr/1",
                        },
                    }
                ),
                encoding="utf-8",
            )
            raise RuntimeError("409 Conflict: routine already cancelled")

    async def _record_complete(_url: str, _tok: str, payload: dict[str, Any]) -> None:
        events.append("post_routine_complete")
        completed.append(payload)

    monkeypatch.setattr(routine_mode.httpx, "AsyncClient", _FailingFinCtxClient)
    monkeypatch.setattr(routine_mode, "_post_routine_complete", _record_complete)

    rc_fail = _drive_sync_coro(routine_mode.run_routine_finalize_mode())
    assert rc_fail == 1
    assert events == ["get_finalize_context", "post_routine_complete"]
    assert completed[-1]["status"] == "failed"
    assert "commit_sha" not in completed[-1]
    assert "branch_name" not in completed[-1]
    assert "commit_sha" not in completed[-1]["routine_output"]
    assert "pull_request_url" not in completed[-1]["routine_output"]

    # Case B: Succeeded multi-repo run -> issued_secrets passed, spoofed fields stripped,
    # primary repo's SHA preserved even when secondary repo pushes before OR after primary,
    # and updated_cli_auth_bundle preserved!
    completed.clear()
    res_file.write_text(
        json.dumps(
            {
                "status": "succeeded",
                "exit_code": 0,
                "updated_cli_auth_bundle": {".codex/auth.json": '{"token":"refreshed"}'},
                "routine_output": {
                    "outcome": "action_taken",
                    "summary_markdown": "Updated primary and secondary repos.",
                    "findings": [],
                    "proposed_seeds": [],
                    "commit_sha": "agent_spoofed_sha",
                    "branch_name": "agent_spoofed_branch",
                    "pull_request_url": "https://spoofed.example/pr/9",
                },
            }
        ),
        encoding="utf-8",
    )

    observed_extra_secrets: list[list[str]] = []

    class _MultiRepoClient:
        def __init__(self, **_kw: Any) -> None:
            pass

        async def __aenter__(self) -> _MultiRepoClient:
            return self

        async def __aexit__(self, *_a: Any) -> None:
            return None

        async def get(self, url: str, **_kw: Any) -> Any:
            class _Resp:
                def raise_for_status(self) -> None:
                    return None

                def json(self) -> dict[str, Any]:
                    return {
                        "run_id": run_id,
                        "routine_slug": "multi-sweep",
                        "routine_branch": "gitseed/acme/routine-multi-sweep",
                        "base_heads": {
                            "acme/secondary": "base_sec_111",
                            "acme/primary": "base_pri_222",
                        },
                        "issued_secrets": ["sk-litellm-virtual-secret", "gsa_ephemeral_mcp_secret_12345"],
                        "blocked_paths": [],
                        "blocked_paths_action": "fail",
                        "repositories": [
                            {
                                "full_name": "acme/primary",
                                "default_branch": "main",
                                "is_primary": True,
                                "clean_remote_url": "https://github.com/acme/primary.git",
                            },
                            {
                                "full_name": "acme/secondary",
                                "default_branch": "main",
                                "is_primary": False,
                                "clean_remote_url": "https://github.com/acme/secondary.git",
                            },
                        ],
                    }

            return _Resp()

        async def post(self, url: str, **kw: Any) -> Any:
            repo_name = kw["json"]["repository_full_name"]

            class _Resp:
                def raise_for_status(self) -> None:
                    return None

                def json(self) -> dict[str, Any]:
                    return {
                        "push_url": f"https://github.com/{repo_name}.git",
                        "username": "x-access-token",
                        "push_token": f"ghs_push_{repo_name.replace('/', '_')}",
                    }

            return _Resp()

    def _fake_commit_policy(**kw: Any) -> CleanCommitResult:
        observed_extra_secrets.append(list(kw.get("extra_secrets") or []))
        ws_repo: Path = kw["workspace_repo_dir"]
        sha = "sha_primary_aaa111" if ws_repo.name == "primary" else "sha_secondary_bbb222"
        return CleanCommitResult(ok=True, has_changes=True, commit_sha=sha)

    monkeypatch.setattr(routine_mode.httpx, "AsyncClient", _MultiRepoClient)
    monkeypatch.setattr(
        broker_modes, "_clone_clean_repo_for_finalize", lambda **_kw: (True, "")
    )
    monkeypatch.setattr(routine_mode, "construct_clean_commit_and_verify_policy", _fake_commit_policy)
    monkeypatch.setattr(routine_mode, "push_with_askpass", lambda **_kw: (True, ""))

    rc_ok = _drive_sync_coro(routine_mode.run_routine_finalize_mode())
    assert rc_ok == 0
    assert len(observed_extra_secrets) == 2
    for secret_list in observed_extra_secrets:
        assert "sk-litellm-virtual-secret" in secret_list
        assert "gsa_ephemeral_mcp_secret_12345" in secret_list
        assert "gsr_fin_tok_1234567890" in secret_list
    assert "ghs_push_acme_primary" in observed_extra_secrets[0]
    assert "ghs_push_acme_secondary" in observed_extra_secrets[1]

    final_payload = completed[-1]
    assert final_payload["status"] == "succeeded"
    assert final_payload["commit_sha"] == "sha_primary_aaa111"
    assert final_payload["branch_name"] == "gitseed/acme/routine-multi-sweep"
    assert final_payload["updated_cli_auth_bundle"] == {
        ".codex/auth.json": '{"token":"refreshed"}'
    }
    assert "commit_sha" not in final_payload["routine_output"]
    assert "branch_name" not in final_payload["routine_output"]
    assert "pull_request_url" not in final_payload["routine_output"]

    # Unit check select_preferred_pushed_sha when secondary pushes first and primary pushes second
    s1, p1 = select_preferred_pushed_sha(
        None, candidate_sha="sha_sec", is_primary=False, primary_already_pushed=False
    )
    assert (s1, p1) == ("sha_sec", False)
    s2, p2 = select_preferred_pushed_sha(
        s1, candidate_sha="sha_pri", is_primary=True, primary_already_pushed=p1
    )
    assert (s2, p2) == ("sha_pri", True)
    s3, p3 = select_preferred_pushed_sha(
        s2, candidate_sha="sha_sec2", is_primary=False, primary_already_pushed=p2
    )
    assert (s3, p3) == ("sha_pri", True)


@pytest.mark.asyncio
async def test_async_routine_agent_terminates_process_tree_and_forwards_auth_bundle(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Async verification: routine_agent enforces 8 MiB limit, terminates proc on stream error, and forwards updated_cli_auth_bundle."""
    ws_dir = tmp_path / "ws"
    ctl_dir = tmp_path / "ctl"
    ws_dir.mkdir()
    ctl_dir.mkdir()

    monkeypatch.setenv("GITSEED_WORKSPACE", str(ws_dir))
    monkeypatch.setenv("GITSEED_CTL_DIR", str(ctl_dir))
    monkeypatch.setenv("GITSEED_API_URL", "http://api.test")
    monkeypatch.setenv("GITSEED_RUN_ID", "rrn_async_proc")
    monkeypatch.setenv("GITSEED_RUN_TOKEN", "gsr_agent_tok_123456")
    monkeypatch.setenv("GITSEED_MAX_TURNS", "2")

    async def _fake_fetch(_url: str, _tok: str) -> dict[str, Any]:
        return {
            "run_id": "rrn_async_proc",
            "routine_name": "Async Guard",
            "workspace_mode": "read_only",
            "runtime": "codex",
            "model": "gpt-5.4",
            "prompt": "Audit repo.",
            "repositories": [],
        }

    terminated_procs: list[Any] = []
    refreshed_bundles: list[dict[str, str]] = []
    completed_payloads: list[dict[str, Any]] = []
    observed_limits: list[Any] = []

    class _MockStdout:
        async def readline(self) -> bytes:
            raise RuntimeError("broken stdout pipe")

    class _MockProc:
        returncode: int | None = None
        stdout = _MockStdout()

        async def wait(self) -> int:
            self.returncode = -15
            return -15

    mock_proc = _MockProc()

    async def _fake_exec(*_argv: Any, **kw: Any) -> _MockProc:
        observed_limits.append(kw.get("limit"))
        return mock_proc

    async def _fake_terminate(proc: Any, **_kw: Any) -> None:
        terminated_procs.append(proc)
        proc.returncode = -15

    async def _fake_refresh(_url: str, _tok: str, bundle: dict[str, str]) -> bool:
        refreshed_bundles.append(bundle)
        return True

    async def _fake_complete(_url: str, _tok: str, payload: dict[str, Any]) -> None:
        completed_payloads.append(payload)

    class _MockAdapter:
        binary_name = "codex"
        input_tokens = 10
        output_tokens = 5
        context_tokens = 15
        peak_context_tokens = 15
        turn_count = 0

        def prepare_workspace(self) -> dict[str, str]:
            return {"PATH": os.environ.get("PATH", "")}

        def is_binary_available(self) -> bool:
            return True

        def begin_invocation(self) -> None:
            return None

        def build_command(self, _p: str, *, continue_session: bool = False) -> list[str]:
            return ["codex", "exec"]

        def finish_invocation(self) -> None:
            return None

        def cleanup_workspace(self) -> None:
            return None

        def collect_updated_cli_auth_bundle(self, *, strict_runtime: bool = True) -> dict[str, str]:
            return {".codex/auth.json": '{"access_token":"fresh"}'}

    monkeypatch.setattr(routine_mode, "_fetch_routine_context", _fake_fetch)
    monkeypatch.setattr(routine_mode, "create_runtime_adapter", lambda **_kw: _MockAdapter())
    monkeypatch.setattr(routine_mode.asyncio, "create_subprocess_exec", _fake_exec)
    monkeypatch.setattr(routine_mode, "terminate_process_tree", _fake_terminate)
    monkeypatch.setattr(routine_mode, "post_cli_auth_refresh", _fake_refresh)
    monkeypatch.setattr(routine_mode, "_post_routine_complete", _fake_complete)

    rc = await routine_mode.run_routine_agent_mode(lambda ln, _ad: ln)
    assert rc == 1
    assert observed_limits == [8 * 1024 * 1024]
    assert terminated_procs == [mock_proc]
    assert refreshed_bundles == [{".codex/auth.json": '{"access_token":"fresh"}'}]
    assert completed_payloads[-1]["updated_cli_auth_bundle"] == {
        ".codex/auth.json": '{"access_token":"fresh"}'
    }
    assert (ctl_dir / "rrn_async_proc.agent-done").is_file()
