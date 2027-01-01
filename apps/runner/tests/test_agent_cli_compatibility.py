"""Behaviour of the runtime adapters that depends on how current agent CLIs work."""

from __future__ import annotations

import json
import shutil
import subprocess
import tomllib
from pathlib import Path
from typing import Any

import pytest
from gitseed_runner import adapters as adapters_mod
from gitseed_runner import main as main_mod
from gitseed_runner.adapters import (
    RuntimeAdapter,
    classify_stream_turn_boundary,
    create_runtime_adapter,
)
from gitseed_runner.main import _format_cli_stream_line

OPENCODE_AUTH = ".local/share/opencode/auth.json"


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    home_dir = tmp_path / "home"
    home_dir.mkdir()
    monkeypatch.setattr(Path, "home", lambda: home_dir)
    return home_dir


def _adapter(tmp_path: Path, runtime: str, **ctx: Any) -> RuntimeAdapter:
    work = tmp_path / "workspace"
    work.mkdir(exist_ok=True)
    return create_runtime_adapter(
        ctx={"runtime": runtime, "model": "default", **ctx},
        working_dir=work,
        output_file=work / ".gitseed" / "output.json",
    )


def _oauth(bundle: dict[str, Any]) -> dict[str, Any]:
    return {
        "auth_mode": "cli_oauth",
        "cli_auth_bundle": {k: json.dumps(v) for k, v in bundle.items()},
    }


# --- Antigravity events -------------------------------------------------------------------------


def _agy(kind: str, **body: Any) -> str:
    return json.dumps({"event": kind, kind: body})


def _reply(state: str, text: str, usage: dict[str, int] | None = None) -> str:
    extra = {"usage": usage} if usage else {}
    return _agy("step_update", step_type="agent_response", state=state, text_delta=text, **extra)


USAGE = {"input_tokens": 60, "output_tokens": 15, "thinking_tokens": 5, "cache_read_tokens": 40}


def test_antigravity_events_become_readable_logs_and_token_counts(
    tmp_path: Path, home: Path
) -> None:
    adapter = _adapter(tmp_path, "antigravity")
    adapter.begin_invocation()
    tool = {"name": "run_command", "parameters": {"CommandLine": "ls -la"}}
    lines = [
        _agy("init", model="gemini-x"),
        _agy("step_update", step_type="user_input", state="DONE"),
        _agy("step_update", step_type="agent_response", state="DONE", usage=USAGE),
        _agy(
            "step_update", step_type="tool", state="ACTIVE", tool_name="run_command", tool_info=tool
        ),
        _agy(
            "step_update",
            step_type="tool",
            state="DONE",
            tool_name="run_command",
            tool_info={**tool, "output": "exit 0\nfile.txt\r\n"},
        ),
        _reply("ACTIVE", "Part one. "),
        _reply("ACTIVE", "Part two."),
        _reply("DONE", "\n", USAGE),
        # A resumed conversation reports earlier runs here too; it must not be counted again.
        _agy(
            "result",
            status="SUCCESS",
            response="Part one. Part two.\n",
            usage={"input_tokens": 9000, "output_tokens": 900},
        ),
    ]
    log = "".join(_format_cli_stream_line(line, adapter) for line in lines)
    assert log == (
        "[agent] Session initialized (runtime=agy, model=gemini-x)\n"
        "[tool] run_command command=ls -la\n"
        "[tool:ok] run_command -> exit 0 file.txt\n"
        "Part one. Part two.\n"
        "[agent] Turn completed.\n"
    )
    assert (adapter.input_tokens, adapter.output_tokens) == (128, 30)
    assert adapter.cached_input_tokens == 80
    assert adapter.context_tokens == 115
    assert adapter.turn_count == 2
    assert [b for line in lines if (b := classify_stream_turn_boundary(line))] == [
        "start",
        "finish",
        "start",
    ]


def test_antigravity_result_without_steps_and_errors(tmp_path: Path, home: Path) -> None:
    adapter = _adapter(tmp_path, "antigravity")
    adapter.begin_invocation()
    line = _agy("result", status="SUCCESS", response="Done.", usage=USAGE)
    assert _format_cli_stream_line(line, adapter) == "Done.\n"
    assert (adapter.input_tokens, adapter.output_tokens) == (64, 15)

    error = _agy("result", status="ERROR", error="model is not recognized")
    assert _format_cli_stream_line(error, adapter) == "[agent:error] model is not recognized\n"


# --- Grok -----------------------------------------------------------------------------------------


def test_grok_personal_sign_in_uses_the_file_the_cli_reads(
    tmp_path: Path, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("XAI_API_KEY", "from-image")
    sign_in = {"https://auth.x.ai::client": {"key": "grok-token", "user_id": "u1"}}
    adapter = _adapter(
        tmp_path,
        "grok-build",
        model="xai/grok-5",
        max_turns=7,
        gateway=_oauth({".grok/credentials.json": sign_in}),
        mcp_servers=[
            {"slug": "local", "transport": "stdio", "endpoint": "npx -y srv"},
            {"slug": "events", "transport": "sse", "endpoint": "http://mcp/sse"},
        ],
    )
    env = adapter.prepare_workspace()

    assert json.loads((home / ".grok" / "auth.json").read_text(encoding="utf-8")) == sign_in
    assert "XAI_API_KEY" not in env
    config = tomllib.loads((home / ".grok" / "config.toml").read_text(encoding="utf-8"))
    assert config["models"]["default"] == "grok-5"
    assert "model" not in config  # no gateway endpoint in personal mode
    assert config["mcp_servers"]["local"]["command"] == "npx"
    assert config["mcp_servers"]["events"]["type"] == "sse"
    argv = adapter.build_command("Go")
    assert argv[argv.index("--max-turns") + 1] == "7"
    assert argv[argv.index("--model") + 1] == "grok-5"

    # A token refreshed by an earlier run is not replaced by the old pasted copy.
    (home / ".grok" / "auth.json").write_text('{"s": {"key": "newer"}}', encoding="utf-8")
    adapter.prepare_workspace()
    assert "newer" in (home / ".grok" / "auth.json").read_text(encoding="utf-8")


# --- OpenCode -------------------------------------------------------------------------------------


def _row(provider: str, value: dict[str, Any], *, active: bool = True) -> dict[str, Any]:
    return {"id": "c", "integrationID": provider, "active": active, "value": value}


def _opencode_after_run(tmp_path: Path, home: Path, stored: dict[str, Any]) -> RuntimeAdapter:
    adapter = _adapter(tmp_path, "opencode", gateway=_oauth({OPENCODE_AUTH: stored}))
    adapter.restore_cli_auth_bundle()
    (home / ".local/share/opencode/opencode.db").write_bytes(b"db")
    return adapter


def test_opencode_refreshed_tokens_are_read_back_from_its_database(
    tmp_path: Path, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    wellknown = {"type": "wellknown", "key": "CORP_TOKEN", "token": "wk"}
    adapter = _opencode_after_run(
        tmp_path,
        home,
        {
            "openai": {"type": "oauth", "refresh": "old", "access": "old", "expires": 1},
            "xai": {"type": "oauth", "refresh": "keep", "access": "keep", "expires": 1},
            "https://corp.example": wellknown,
        },
    )
    fresh = {
        "type": "oauth",
        "refresh": "new-r",
        "access": "new-a",
        "expires": 99,
        "metadata": {"accountID": "acc"},
    }
    rows = [
        _row("openai", fresh),
        _row("openai", {**fresh, "refresh": "inactive"}, active=False),
        _row("xai", {**fresh, "metadata": {"rejected": True}}),
        _row("groq", {"type": "key", "key": "gk"}),
        _row("https://corp.example", {"type": "key", "key": "wk"}),
    ]
    seen: dict[str, Any] = {}

    def fake_run(argv: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        seen.update(argv=argv, env=kwargs["env"])
        return subprocess.CompletedProcess(argv, 0, stdout=json.dumps(rows), stderr="")

    monkeypatch.setenv("GITSEED_RUN_TOKEN", "run-token")
    monkeypatch.setattr(adapters_mod.subprocess, "run", fake_run)
    bundle = adapter.collect_updated_cli_auth_bundle(strict_runtime=True)

    assert bundle is not None
    assert json.loads(bundle[OPENCODE_AUTH]) == {
        "openai": {
            "type": "oauth",
            "refresh": "new-r",
            "access": "new-a",
            "expires": 99,
            "accountId": "acc",
        },
        "xai": {"type": "oauth", "refresh": "keep", "access": "keep", "expires": 1},
        "https://corp.example": wellknown,
        "groq": {"type": "api", "key": "gk"},
    }
    assert seen["argv"] == ["opencode", "auth", "export", "--standalone"]
    assert "GITSEED_RUN_TOKEN" not in seen["env"]


def test_opencode_export_failure_keeps_the_file_and_logs_no_secret(
    tmp_path: Path,
    home: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    stored = {"openai": {"type": "oauth", "refresh": "old", "access": "a", "expires": 1}}
    adapter = _opencode_after_run(tmp_path, home, stored)

    def fake_run(argv: list[str], **_: Any) -> subprocess.CompletedProcess[str]:
        raise subprocess.CalledProcessError(1, argv, output="secret-token")

    monkeypatch.setattr(adapters_mod.subprocess, "run", fake_run)
    bundle = adapter.collect_updated_cli_auth_bundle(strict_runtime=True)
    assert bundle is not None and json.loads(bundle[OPENCODE_AUTH]) == stored
    assert "Could not read OpenCode sign-ins back" in caplog.text
    assert "secret-token" not in caplog.text


# --- Stage runs -----------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_failed_stage_still_returns_the_refreshed_sign_in(
    tmp_path: Path, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Refresh tokens rotate, so losing one because the stage failed would break later runs."""
    reported: list[dict[str, Any]] = []

    async def fake_context(*_: Any) -> dict[str, Any]:
        return {
            "stage": "ideate",
            "seed_number": 1,
            "runtime": "codex",
            "model": "default",
            "gateway": _oauth({".codex/auth.json": {"tokens": {"refresh_token": "old"}}}),
            "sandbox_config": {"strict_cli_execution": True},
            "repositories": [],
        }

    async def fake_cli(**_: Any) -> tuple[int, str, None]:
        (home / ".codex" / "auth.json").write_text(
            '{"tokens": {"refresh_token": "rotated"}}', encoding="utf-8"
        )
        return 1, "no usable output", None

    async def fake_report(*_: Any, **kwargs: Any) -> None:
        reported.append(kwargs)

    monkeypatch.setenv("GITSEED_API_URL", "http://api:8420")
    monkeypatch.setenv("GITSEED_RUN_TOKEN", "gsr_token")
    monkeypatch.setenv("GITSEED_WORKSPACE", str(tmp_path / "ws"))
    monkeypatch.setattr(main_mod, "_fetch_context", fake_context)
    monkeypatch.setattr(main_mod, "_run_cli_with_steering", fake_cli)
    monkeypatch.setattr(main_mod, "_report_complete", fake_report)
    monkeypatch.setattr(RuntimeAdapter, "is_binary_available", lambda _self: True)

    assert await main_mod.run_container_job() == 1
    assert reported[-1]["status"] == "failed"
    assert "rotated" in reported[-1]["updated_cli_auth_bundle"][".codex/auth.json"]


def test_worktree_homes_do_not_copy_cli_binaries(tmp_path: Path) -> None:
    source = tmp_path / "home" / ".grok"
    for rel in ("bin/grok", "downloads/grok-1", "auth.json", "skills/bin/tool"):
        (source / rel).parent.mkdir(parents=True, exist_ok=True)
        (source / rel).write_text("x", encoding="utf-8")
    target = tmp_path / "copy"
    shutil.copytree(source, target, ignore=main_mod._ignore_cli_binaries)
    copied = {p.relative_to(target).as_posix() for p in target.rglob("*") if p.is_file()}
    assert copied == {"auth.json", "skills/bin/tool"}


def test_grok_api_key_mode_writes_gateway_base_url_for_default_model(
    tmp_path: Path, home: Path
) -> None:
    adapter = _adapter(
        tmp_path,
        "grok-build",
        model="default",
        gateway={
            "auth_mode": "api_key",
            "api_key": "sk-gsr-test",
            "base_url": "http://litellm:4000/v1",
        },
    )
    adapter.prepare_workspace()
    config = tomllib.loads((home / ".grok" / "config.toml").read_text(encoding="utf-8"))
    assert config["models"]["default"] == "default"
    assert config["model"]["default"]["base_url"] == "http://litellm:4000/v1"
    assert config["model"]["default"]["env_key"] == "XAI_API_KEY"


def test_gemini_adapter_parses_agy_events_when_backed_by_antigravity_oauth(
    tmp_path: Path, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(adapters_mod.shutil, "which", lambda name: "/usr/bin/agy" if name == "agy" else None)
    adapter = _adapter(
        tmp_path,
        "gemini",
        gateway=_oauth({".gemini/antigravity-oauth-token.json": {"access_token": "tok"}}),
    )
    assert adapter.binary_name == "agy"
    adapter.begin_invocation()
    out = "".join(
        _format_cli_stream_line(line, adapter)
        for line in (
            _agy("init", model="gemini-pro"),
            _reply("ACTIVE", "Hello "),
            _reply("DONE", "world.", USAGE),
        )
    )
    assert "Session initialized (runtime=agy, model=gemini-pro)" in out
    assert "Hello world." in out
    assert (adapter.input_tokens, adapter.output_tokens) == (64, 15)
