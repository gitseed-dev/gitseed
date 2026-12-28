import importlib
import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from gitseed_common.enums import (
    AgentRuntime,
    BackendType,
    QueueStrategy,
    RunStatus,
    SeedStage,
)
from gitseed_core.models.backend import Backend
from gitseed_core.models.project import Project
from gitseed_core.models.run import Run
from gitseed_core.models.seed import Seed
from gitseed_core.security import create_run_token, encrypt_secrets, verify_run_token
from gitseed_core.services.agents import get_runtime_model_compatibility_warning
from gitseed_core.services.backends import (
    _DEFAULT_CLOUD_MODELS,
    _merge_discovered_models,
)
from gitseed_core.services.cli_auth import (
    _build_pty_auth_script,
    _extract_claude_oauth_token,
    _strip_ansi,
)
from gitseed_core.services.gateway import (
    build_litellm_model_payloads,
    derive_litellm_virtual_key,
    estimate_model_token_cost,
    extract_enabled_model_ids,
    resolve_backend_default_model,
    resolve_model_context_limit,
)
from gitseed_core.services.scheduler import _order_candidates_by_strategy
from gitseed_core.services.seeds import extract_agent_mentions
from gitseed_runner.adapters import create_runtime_adapter
from gitseed_runner.schemas import validate_stage_output_data
from pydantic import ValidationError


def test_run_token_signing_and_expiry() -> None:
    token = create_run_token("run_abc123456789", ttl_seconds=600)
    assert token.startswith("gsr_")
    assert verify_run_token(token) == "run_abc123456789"
    assert verify_run_token("gsr_tampered") is None
    assert verify_run_token("invalid") is None

    expired = create_run_token("run_expired12345", ttl_seconds=-10)
    assert verify_run_token(expired) is None


def test_soft_runtime_model_compatibility_warning() -> None:
    # Cloud providers return no warning
    assert (
        get_runtime_model_compatibility_warning(
            AgentRuntime.CLAUDE_CODE, "anthropic", "claude-sonnet-5-5"
        )
        is None
    )
    assert (
        get_runtime_model_compatibility_warning(
            AgentRuntime.CODEX, "openai", "gpt-5.4"
        )
        is None
    )

    # Local providers return a soft warning rather than blocking save
    warning_cc_ollama = get_runtime_model_compatibility_warning(
        AgentRuntime.CLAUDE_CODE, "ollama", "qwen2.5-coder:32b"
    )
    assert warning_cc_ollama is not None
    assert "LiteLLM" in warning_cc_ollama

    warning_opencode_ollama = get_runtime_model_compatibility_warning(
        AgentRuntime.OPENCODE, "ollama", "qwen2.5-coder:32b"
    )
    assert warning_opencode_ollama is not None
    assert "tool calling" in warning_opencode_ollama

    warning_gemini_ollama = get_runtime_model_compatibility_warning(
        AgentRuntime.GEMINI, "ollama", "qwen2.5-coder:32b"
    )
    assert warning_gemini_ollama is not None
    assert "LiteLLM" in warning_gemini_ollama

    warning_grok_ollama = get_runtime_model_compatibility_warning(
        AgentRuntime.GROK_BUILD, "ollama", "qwen2.5-coder:32b"
    )
    assert warning_grok_ollama is not None
    assert "LiteLLM" in warning_grok_ollama


def test_litellm_model_sync_payloads_and_virtual_key() -> None:
    backend = Backend(
        id="bnd_ollama123",
        name="Local Ollama",
        type=BackendType.INFERENCE,
        provider="ollama",
        endpoint="http://localhost:11434",
        config={
            "models": [
                {"id": "qwen2.5-coder:32b", "enabled": True},
                {"id": "nomic-embed-text", "enabled": False},
            ],
            "input_cost_per_million": 0.25,
            "output_cost_per_million": 0.75,
        },
        secrets_encrypted=encrypt_secrets({}),
        enabled=True,
    )
    payloads = build_litellm_model_payloads(backend)
    assert len(payloads) == 1
    entry = payloads[0]
    assert entry["model_name"] == "qwen2.5-coder:32b"
    assert entry["litellm_params"]["model"] == "ollama_chat/qwen2.5-coder:32b"
    assert entry["litellm_params"]["api_base"] == "http://host.docker.internal:11434"
    assert entry["litellm_params"]["input_cost_per_token"] == pytest.approx(0.25 / 1_000_000)
    assert entry["model_info"]["id"] == "bnd_ollama123:qwen2.5-coder:32b"
    assert entry["model_info"]["metadata"]["backend_id"] == "bnd_ollama123"

    gemini_backend = Backend(
        id="bnd_gemini123",
        name="Google Gemini",
        type=BackendType.INFERENCE,
        provider="gemini",
        endpoint="https://generativelanguage.googleapis.com/v1beta",
        config={
            "models": [{"id": "gemini-4-neon", "enabled": True}],
        },
        secrets_encrypted=encrypt_secrets({"api_key": "AIzaSyTestKey"}),
        enabled=True,
    )
    gemini_payloads = build_litellm_model_payloads(gemini_backend)
    assert len(gemini_payloads) == 1
    assert gemini_payloads[0]["litellm_params"]["model"] == "gemini/gemini-4-neon"
    assert gemini_payloads[0]["litellm_params"]["api_key"] == "AIzaSyTestKey"

    xai_backend = Backend(
        id="bnd_xai123",
        name="xAI Grok",
        type=BackendType.INFERENCE,
        provider="xai",
        endpoint="https://api.x.ai/v1",
        config={
            "models": [{"id": "grok-4.7", "enabled": True}],
        },
        secrets_encrypted=encrypt_secrets({"api_key": "xai-test-key"}),
        enabled=True,
    )
    xai_payloads = build_litellm_model_payloads(xai_backend)
    assert len(xai_payloads) == 1
    assert xai_payloads[0]["litellm_params"]["model"] == "openai/grok-4.7"
    assert xai_payloads[0]["litellm_params"]["api_base"] == "https://api.x.ai/v1"
    assert xai_payloads[0]["litellm_params"]["api_key"] == "xai-test-key"

    vk = derive_litellm_virtual_key("run_test999")
    assert vk.startswith("sk-gsr-run_test999-")
    assert derive_litellm_virtual_key("run_test999") == vk


def test_runner_adapter_uses_litellm_virtual_key_not_run_token(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_home = tmp_path / "home"
    fake_home.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("HOME", str(fake_home))
    monkeypatch.setenv("USERPROFILE", str(fake_home))
    ctx = {
        "runtime": "opencode",
        "model": "qwen2.5-coder:32b",
        "gateway": {
            "base_url": "http://litellm:4000/v1",
            "anthropic_base_url": "http://litellm:4000",
            "api_key": "sk-gsr-run_123-virtualkey",
            "model": "qwen2.5-coder:32b",
            "provider": "ollama",
        },
    }
    output_file = tmp_path / ".gitseed" / "output.json"
    adapter = create_runtime_adapter(
        ctx=ctx,
        working_dir=tmp_path,
        output_file=output_file,
    )
    env = adapter.prepare_workspace()
    assert env["OPENAI_API_KEY"] == "sk-gsr-run_123-virtualkey"
    assert env["OPENAI_BASE_URL"] == "http://litellm:4000/v1"
    assert "gsr_" not in env["OPENAI_API_KEY"]
    assert (tmp_path / "opencode.json").exists()

    # Verify Antigravity headless CLI adapter (`agy -p ... --dangerously-skip-permissions`)
    agy_ctx = {**ctx, "runtime": "antigravity"}
    agy_adapter = create_runtime_adapter(
        ctx=agy_ctx,
        working_dir=tmp_path,
        output_file=output_file,
    )
    assert agy_adapter.binary_name == "agy"
    assert agy_adapter.build_command("Refine spec") == [
        "agy",
        "-p",
        "Refine spec",
        "--output-format",
        "stream-json",
        "--dangerously-skip-permissions",
        "--model",
        "qwen2.5-coder:32b",
    ]
    assert agy_adapter.build_command("Steering update", continue_session=True) == [
        "agy",
        "-p",
        "Steering update",
        "--output-format",
        "stream-json",
        "--dangerously-skip-permissions",
        "--model",
        "qwen2.5-coder:32b",
        "--continue",
    ]

    # Verify Claude Code adapter (`claude -p`) uses ANTHROPIC_AUTH_TOKEN against LiteLLM
    cc_ctx = {**ctx, "runtime": "claude-code"}
    cc_adapter = create_runtime_adapter(
        ctx=cc_ctx,
        working_dir=tmp_path,
        output_file=output_file,
    )
    assert cc_adapter.binary_name == "claude"
    cc_env = cc_adapter.prepare_workspace()
    assert cc_env["ANTHROPIC_BASE_URL"] == "http://litellm:4000"
    assert cc_env["ANTHROPIC_AUTH_TOKEN"] == "sk-gsr-run_123-virtualkey"
    assert "ANTHROPIC_API_KEY" not in cc_env
    claude_cfg = json.loads((fake_home / ".claude.json").read_text(encoding="utf-8"))
    assert claude_cfg["projects"]["/workspace"]["hasTrustDialogAccepted"] is True
    assert claude_cfg["projects"][str(tmp_path)]["hasTrustDialogAccepted"] is True

    # Verify Codex adapter (`codex exec`)
    codex_ctx = {**ctx, "runtime": "codex"}
    codex_adapter = create_runtime_adapter(
        ctx=codex_ctx,
        working_dir=tmp_path,
        output_file=output_file,
    )
    assert codex_adapter.binary_name == "codex"
    assert codex_adapter.build_command("Implement feature") == [
        "codex",
        "exec",
        "--json",
        "--dangerously-bypass-approvals-and-sandbox",
        "--skip-git-repo-check",
        "-m",
        "qwen2.5-coder:32b",
        "Implement feature",
    ]

    # Verify Gemini CLI adapter (`gemini -p ... --yolo`)
    gemini_ctx = {**ctx, "runtime": "gemini"}
    gemini_adapter = create_runtime_adapter(
        ctx=gemini_ctx,
        working_dir=tmp_path,
        output_file=output_file,
    )
    assert gemini_adapter.binary_name == "gemini"
    gemini_env = gemini_adapter.prepare_workspace()
    assert gemini_env["GEMINI_API_KEY"] == "sk-gsr-run_123-virtualkey"
    gemini_settings = json.loads(
        (fake_home / ".gemini" / "settings.json").read_text(encoding="utf-8")
    )
    assert gemini_settings["security"]["auth"]["selectedType"] == "gemini-api-key"
    assert gemini_adapter.build_command("Refine spec") == [
        "gemini",
        "-p",
        "Refine spec",
        "--output-format",
        "stream-json",
        "--yolo",
        "--model",
        "qwen2.5-coder:32b",
    ]
    assert gemini_adapter.build_command("Steering update", continue_session=True) == [
        "gemini",
        "-p",
        "Steering update",
        "--output-format",
        "stream-json",
        "--yolo",
        "--model",
        "qwen2.5-coder:32b",
        "--resume",
        "latest",
    ]

    # Verify Grok Build CLI adapter (`grok -p ... --always-approve`)
    grok_ctx = {**ctx, "runtime": "grok-build"}
    grok_adapter = create_runtime_adapter(
        ctx=grok_ctx,
        working_dir=tmp_path,
        output_file=output_file,
    )
    assert grok_adapter.binary_name == "grok"
    grok_env = grok_adapter.prepare_workspace()
    assert grok_env["XAI_API_KEY"] == "sk-gsr-run_123-virtualkey"
    assert grok_adapter.build_command("Implement feature") == [
        "grok",
        "-p",
        "Implement feature",
        "--always-approve",
        "--output-format",
        "streaming-messages-json",
        "--model",
        "qwen2.5-coder:32b",
    ]
    assert grok_adapter.build_command("Steering update", continue_session=True) == [
        "grok",
        "-p",
        "Steering update",
        "--always-approve",
        "--output-format",
        "streaming-messages-json",
        "--model",
        "qwen2.5-coder:32b",
        "--continue",
    ]


def test_fifo_and_fair_share_queue_ordering() -> None:
    now = datetime.now(UTC)
    proj_a = Project(id="prj_a", name="Alpha", slug="alpha")
    proj_b = Project(id="prj_b", name="Beta", slug="beta")

    seed_a1 = Seed(id="sed_a1", project_id="prj_a", number=1, title="A1")
    seed_a2 = Seed(id="sed_a2", project_id="prj_a", number=2, title="A2")
    seed_b1 = Seed(id="sed_b1", project_id="prj_b", number=1, title="B1")

    run_a1 = Run(
        id="run_a1",
        seed_id="sed_a1",
        stage=SeedStage.IDEATE,
        agent_id="agt_1",
        runtime=AgentRuntime.OPENCODE,
        model="default",
        status=RunStatus.QUEUED,
        created_at=now - timedelta(seconds=30),
    )
    run_a2 = Run(
        id="run_a2",
        seed_id="sed_a2",
        stage=SeedStage.IDEATE,
        agent_id="agt_1",
        runtime=AgentRuntime.OPENCODE,
        model="default",
        status=RunStatus.QUEUED,
        created_at=now - timedelta(seconds=20),
    )
    run_b1 = Run(
        id="run_b1",
        seed_id="sed_b1",
        stage=SeedStage.IDEATE,
        agent_id="agt_1",
        runtime=AgentRuntime.OPENCODE,
        model="default",
        status=RunStatus.QUEUED,
        created_at=now - timedelta(seconds=10),
    )

    candidates = [
        (run_a1, seed_a1, proj_a),
        (run_a2, seed_a2, proj_a),
        (run_b1, seed_b1, proj_b),
    ]

    # FIFO: strictly ordered by created_at (run_a1, run_a2, run_b1)
    fifo_order = _order_candidates_by_strategy(
        candidates, QueueStrategy.FIFO, {"prj_a": 1, "prj_b": 0}
    )
    assert [r.id for r, _, _ in fifo_order] == ["run_a1", "run_a2", "run_b1"]

    # Fair-Share when prj_a already has 1 active run and prj_b has 0:
    # prj_b gets prioritized first (run_b1), then prj_a (run_a1, run_a2)
    fair_order = _order_candidates_by_strategy(
        candidates, QueueStrategy.FAIR_SHARE, {"prj_a": 1, "prj_b": 0}
    )
    assert [r.id for r, _, _ in fair_order] == ["run_b1", "run_a1", "run_a2"]


def test_stage_output_json_validation() -> None:
    valid_ideate = validate_stage_output_data(
        "ideate",
        {
            "specification": "## Auth Service\nRefine OAuth and session handling.",
            "acceptance_criteria": [
                "Users can sign in with session cookies",
                "Expired tokens return 401",
            ],
            "summary_comment": "Refined specification and added 2 acceptance criteria.",
        },
    )
    assert len(valid_ideate["acceptance_criteria"]) == 2

    with pytest.raises(ValidationError):
        validate_stage_output_data(
            "ideate",
            {
                "specification": "too short",
                "acceptance_criteria": [],
                "summary_comment": "ok",
            },
        )


def test_extract_agent_mentions() -> None:
    mentions = extract_agent_mentions(
        "Hey @architect please also include rate limiting, cc @coder!"
    )
    assert mentions == {"architect", "coder"}
    assert extract_agent_mentions("Looks good to me, LGTM!") == set()
    assert Decimal("0.01") > Decimal("0")


def test_backend_default_model_and_context_limits() -> None:
    backend = Backend(
        id="bkd_gemini",
        name="Gemini Cloud",
        type=BackendType.INFERENCE,
        provider="gemini",
        config={
            "models": [
                {"id": "gemini-4-neon", "enabled": True},
                {"id": "gemini-4-hydrogen", "enabled": True, "is_default": True},
                {"id": "gemini-4-carbon", "enabled": False},
                {"id": "gemini-3.8-flash", "enabled": True},
            ],
            "default_model": "gemini-4-hydrogen",
        },
        secrets_encrypted=None,
    )
    assert resolve_backend_default_model(backend) == "gemini-4-hydrogen"
    assert extract_enabled_model_ids(backend) == [
        "gemini-4-hydrogen",
        "gemini-4-neon",
        "gemini-3.8-flash",
    ]
    assert resolve_model_context_limit("gemini-4-hydrogen") is None
    assert resolve_model_context_limit("gemini-4-hydrogen", reported_max_tokens=1_000_000) == 1_000_000
    assert resolve_model_context_limit("claude-sonnet-4-6[1m]") == 1_000_000

    # Verify late-2026 catalogs omit retired models and prune deprecated defaults on refresh
    gemini_ids = [m["id"] for m in _DEFAULT_CLOUD_MODELS["gemini"]]
    assert "gemini-4-neon" in gemini_ids
    assert "gemini-3.5-flash-lite" in gemini_ids
    assert "gemini-4-argon" not in gemini_ids
    assert "gemini-3.5-flash" not in gemini_ids

    agy_ids = [m["id"] for m in _DEFAULT_CLOUD_MODELS["antigravity"]]
    assert "gemini-4-neon" in agy_ids
    assert "Orchestrator (Neon)" in agy_ids
    assert "claude-sonnet-5-5" in agy_ids
    assert "gemini-4-argon" not in agy_ids
    assert "gemini-3.8-flash" not in agy_ids
    assert "gemini-3.5-flash-lite" not in agy_ids
    openai_ids = [m["id"] for m in _DEFAULT_CLOUD_MODELS["openai"]]
    assert "gpt-6.2-sol" in openai_ids
    assert "gpt-6.3-astra" in openai_ids
    assert "gpt-6.2-astra" in openai_ids
    assert "gpt-5.2" not in openai_ids
    assert any(m["id"] == "claude-fable-5-2" for m in _DEFAULT_CLOUD_MODELS["anthropic"])
    assert not any("claude-sonnet-4-5" in m["id"] for m in _DEFAULT_CLOUD_MODELS["anthropic"])
    assert not any("claude-opus-4-5" in m["id"] for m in _DEFAULT_CLOUD_MODELS["anthropic"])

    bedrock_ids = [m["id"] for m in _DEFAULT_CLOUD_MODELS["bedrock"]]
    assert "us.anthropic.claude-sonnet-5-5" in bedrock_ids
    assert "amazon.ergo-1.0" in bedrock_ids
    assert "us.amazon.nova-2-lite-v1:0" in bedrock_ids
    assert "deepseek.v3.2" in bedrock_ids
    assert not any("claude-3-7" in mid for mid in bedrock_ids)

    refreshed = _merge_discovered_models(
        [{"id": "gemini-4-argon", "enabled": True, "is_default": True}],
        ["gemini-3.5-flash"],
        _DEFAULT_CLOUD_MODELS["gemini"],
        preferred_default="gemini-4-argon",
    )
    refreshed_ids = [m["id"] for m in refreshed]
    assert "gemini-4-argon" not in refreshed_ids
    assert "gemini-3.5-flash" not in refreshed_ids
    assert refreshed[0]["id"] == "gemini-4-neon"
    assert refreshed[0]["is_default"] is True

    assert estimate_model_token_cost("gpt-6.2-sol", 1_000_000, 1_000_000) == Decimal("12.0000")
    assert estimate_model_token_cost("gpt-6.3-astra", 1_000_000, 1_000_000) == Decimal("60.0000")
    assert estimate_model_token_cost("amazon.ergo-1.0", 1_000_000, 1_000_000) == Decimal("6.0000")
    assert estimate_model_token_cost("claude-fable-5-2", 1_000_000, 1_000_000) == Decimal("48.0000")
    assert estimate_model_token_cost("gemini-4-neon", 1_000_000, 1_000_000) == Decimal("18.0000")

    # Verify Alembic data migration helper upgrades retired `gemini-4-argon` configs cleanly
    mig_mod = importlib.import_module(
        "gitseed_core.migrations.versions.d4e8f9a10b23_migrate_retired_inference_models"
    )
    migrated_cfg, did_change = mig_mod._migrate_backend_config(
        {
            "default_model": "gemini-4-argon",
            "models": [
                {"id": "gemini-4-argon", "enabled": True, "is_default": True},
                {"id": "gemini-3.8-flash", "enabled": True},
            ],
        },
        is_antigravity=True,
    )
    assert did_change is True
    assert migrated_cfg["default_model"] == "gemini-4-neon"
    assert [m["id"] for m in migrated_cfg["models"]] == ["gemini-4-neon"]


def test_claude_cli_auth_ansi_and_token_extraction() -> None:

    ink_prompt = "Paste\x1b[1Ccode\x1b[1Chere\x1b[1Cif\x1b[1Cprompted\x1b[1C>"
    assert _strip_ansi(ink_prompt) == "Paste code here if prompted >"

    token_part1 = "sk-ant-oat01-abcdefghijklmnopqrstuvwxyz0123456789"
    token_part2 = "ABCDEFGHIJKLMNOPQRSTUVWXYZ_abcdefghijk-0123456789AA"
    full_token = token_part1 + token_part2
    wrapped_output = (
        "✓ Long-lived authentication token created successfully!\n\n"
        "Your OAuth token (valid for 1 year):\n\n"
        f"{token_part1}\n{token_part2}\n\n"
        "Store this token securely.\n"
    )
    assert _extract_claude_oauth_token(wrapped_output) == full_token

    pty_script = _build_pty_auth_script(["claude", "setup-token"])
    assert ".gitseed_pty_v2" in pty_script
    assert "pending_enters" in pty_script
    assert ".credentials.json" in pty_script


