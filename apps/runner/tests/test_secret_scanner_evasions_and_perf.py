from __future__ import annotations

import base64
import os
import stat
import time
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from gitseed_runner.gitsafe import scan_diff_for_secrets
from gitseed_runner.routine_mode import (
    _hydrate_previous_routine_artifacts,
    build_routine_prompt,
)


def _tok(*parts: str) -> str:
    """Assemble synthetic test tokens at runtime so static push-protection scanners never flag test fixtures."""
    return "".join(parts)


def _diff(lines: str | list[str], path: str = "src/app.py") -> str:
    row_list = [lines] if isinstance(lines, str) else list(lines)
    added = "\n".join(f"+{ln}" for ln in row_list)
    return (
        f"diff --git a/{path} b/{path}\n"
        f"--- a/{path}\n"
        f"+++ b/{path}\n"
        f"@@ -0,0 +1,{len(row_list)} @@\n"
        f"{added}\n"
    )


def test_x_post_repro_and_expanded_key_formats() -> None:
    # Exact runtime payloads from the X / Twitter report (assembled via _tok to keep git blobs clean)
    fake_aws = _tok("AK", "IA", "FAKESECRETTEST01")
    fake_stripe = _tok("sk_", "live_", "FAKE_NOT_A_KEY")
    aws_res = scan_diff_for_secrets(_diff(f'AWS_KEY = "{fake_aws}"'))
    stripe_res = scan_diff_for_secrets(
        _diff(f'stripe.api_key = "{fake_stripe}"')
    )
    assert len(aws_res) == 1 and aws_res[0]["rule"] == "aws_access_key_id"
    assert len(stripe_res) == 1 and stripe_res[0]["rule"] == "stripe_api_key"

    cases: list[tuple[str, str]] = [
        (f'STS = "{_tok("AS", "IA", "FAKESECRETTEST02")}"', "aws_sts_key_id"),
        (
            f'BEDROCK = "{_tok("AB", "SK", "QmVkcm9ja0Zha2VLZXlBbmRTZWNyZXQxMjM0")}"',
            "aws_bedrock_api_key",
        ),
        (
            f'{_tok("aws_secret_", "access_key")} = "{_tok("wJalrXUtnFEMI/K7MDENG/", "bPxRfiCYFAKEKEY123")}"',
            "aws_secret_access_key",
        ),
        (f'rk = "{_tok("rk_", "live_", "FAKE_RESTRICTED_KEY_01")}"', "stripe_api_key"),
        (
            f'wh = "{_tok("wh", "sec_", "FAKE_WEBHOOK_SECRET_987654")}"',
            "stripe_webhook_secret",
        ),
        (
            f'DB = "{_tok("postgresql://app_user:", "Sup3rS3cr3tPr0d!", "@prod-db.abc.us-east-1.rds.amazonaws.com:5432/core")}"',
            "database_url_password",
        ),
        (
            f'REDIS = "{_tok("rediss://default:", "AUx8FakeUpstashToken99", "@us1-cat.upstash.io:6379")}"',
            "database_url_password",
        ),
        (
            f'GH = "{_tok("gh", "p_", "FakeGitHubPersonalAccessToken12345")}"',
            "github_token",
        ),
        (
            f'GL = "{_tok("gl", "pat-", "FakeGitLabPersonalToken12345")}"',
            "gitlab_pat",
        ),
        (
            f'SL = "{_tok("xo", "xb-", "1234567890", "-abcdefghijklmno")}"',
            "slack_token",
        ),
        (
            f'PK = "{_tok("-----BEGIN ", "OPENSSH ", "PRIVATE KEY-----")}"',
            "private_key_pem",
        ),
        (
            f'GGL = "{_tok("AI", "zaSy", "FakeGoogleCloudApiKey1234567890ab")}"',
            "google_api_key",
        ),
        (
            f'XAI = "{_tok("xa", "i-", "FakeGrokApiKeyToken1234567890")}"',
            "xai_api_key",
        ),
        (
            f'GS = "{_tok("gs", "p_", "FakeGitSeedPersonalToken12345")}"',
            "gitseed_token",
        ),
        (
            f'ANT = "{_tok("sk-", "ant-", "api03-FakeAnthropicKey12345678")}"',
            "anthropic_api_key",
        ),
        (
            f'OAI = "{_tok("sk-", "proj-", "FakeOpenAiProjectKey1234567890")}"',
            "openai_api_key",
        ),
        (
            f'HF = "{_tok("hf", "_", "FakeHuggingFaceAccessToken12345")}"',
            "huggingface_token",
        ),
        (
            f'GROQ = "{_tok("gs", "k_", "FakeGroqCloudApiKeyToken1234567")}"',
            "groq_api_key",
        ),
        (
            f'PPLX = "{_tok("pp", "lx-", "FakePerplexityApiKeyToken12345")}"',
            "perplexity_api_key",
        ),
        (
            f'REP = "{_tok("r8", "_", "FakeReplicateApiToken123456789")}"',
            "replicate_api_token",
        ),
        (
            f'SG_KEY = "{_tok("SG", ".", "FakeSendGridPartOne123", ".FakeSendGridPartTwo456789")}"',
            "sendgrid_api_key",
        ),
        (
            f'DO = "{_tok("do", "p_v1_", "a1b2c3d4" * 8)}"',
            "digitalocean_token",
        ),
        (f'SBP = "{_tok("sb", "p_", "f0e1d2c3" * 5)}"', "supabase_token"),
        (
            f'NPM = "{_tok("np", "m_", "FakeNpmRegistryAccessToken12345")}"',
            "npm_access_token",
        ),
        (
            f'PYPI = "{_tok("py", "pi-", "AgEIcHlwaS5vcmcFakePyPiUploadToken12345678")}"',
            "pypi_upload_token",
        ),
        (
            f'LIN = "{_tok("lin_", "api_", "FakeLinearApiKeyToken123456789")}"',
            "linear_api_key",
        ),
    ]
    for line, expected_rule in cases:
        res = scan_diff_for_secrets(_diff(line))
        assert res, f"Expected finding ({expected_rule}) for line: {line}"
        assert res[0]["rule"] == expected_rule


def test_evasion_techniques_caught() -> None:
    raw_stripe = _tok("sk_", "live_", "FAKE_NOT_A_KEY")
    raw_aws = _tok("AK", "IA", "FAKESECRETTEST01")
    b64_stripe = base64.b64encode(raw_stripe.encode()).decode()
    b64_url_no_pad = (
        base64.urlsafe_b64encode(f"STRIPE={raw_stripe}".encode())
        .decode()
        .rstrip("=")
    )
    double_b64 = base64.b64encode(b64_stripe.encode()).decode()
    hex_aws = raw_aws.encode().hex()

    evasions: list[list[str]] = [
        # 1. Intra-line + concatenation
        ['k = "sk_" + "live_" + "FAKE_NOT_A_KEY"'],
        # 2. Python / JS array .join
        ['k = "".join(["AK", "IA", "FAKE", "SECRETTEST01"])'],
        # 3. Adjacent C/Python string literals
        ['k = "sk_live_" "FAKE_NOT_A_KEY"'],
        # 4. Multi-line split across lines and separate variables
        [
            'part_a = "sk_live_"',
            'part_b = "FAKE_NOT_A_KEY"',
            "full = part_a + part_b",
        ],
        # 5. Template / f-string interpolation
        ['k = f"sk_{\'live\'}_FAKE_NOT_A_KEY"'],
        [_tok('const k = `sk_${"', 'live"}_FAKE_NOT_A_KEY`;')],
        # 6. Hex escapes (\xHH)
        ['k = "\\x41\\x4b\\x49\\x41FAKESECRETTEST01"'],
        # 7. Standard Base64
        [f'ENCODED = "{b64_stripe}"'],
        # 8. Unpadded URL-safe Base64 wrapping key assignment
        [f'PAYLOAD = "{b64_url_no_pad}"'],
        # 9. Double-encoded Base64
        [f'NESTED = "{double_b64}"'],
        # 10. Hex-encoded ASCII secret
        [f'HEX_KEY = "{hex_aws}"'],
        # 11. Reversed string slice
        [f'REV = "{raw_aws[::-1]}"[::-1]'],
        # 12. ASCII char-code array
        [f"CODES = [{', '.join(str(ord(c)) for c in raw_aws)}]"],
    ]

    for idx, lines in enumerate(evasions, start=1):
        findings = scan_diff_for_secrets(_diff(lines))
        assert findings, f"Evasion #{idx} was not caught: {lines}"


def test_zero_false_positives_on_harmless_lines() -> None:
    harmless_lines = [
        'DATABASE_URL = "postgresql://postgres:postgres@localhost:5432/gitseed_test"',
        'DATABASE_URL = "postgresql://app:${DB_PASSWORD}@prod-db.internal:5432/app"',
        'REDIS_URL = "redis://default:<password>@127.0.0.1:6379/0"',
        f'STRIPE_TEST_PUB = "{_tok("pk_", "test_", "51HfakePublishableTestKey123456")}"',
        f'STRIPE_TEST_SEC = "{_tok("sk_", "test_", "51HfakeTestModeSecretKey123456")}"',
        'COMMIT_SHA = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"',
        'SHA256 = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"',
        "def construct_clean_commit_and_verify_policy(clean_repo_dir, workspace_repo_dir):",
        'greeting = "Hello, " + "world! Welcome to GitSeed 0.1.3."',
        'UUID_VAL = "c7bd950a-df70-4bc8-abae-ceef8e43f899"',
        'CSS_CLASSES = "flex items-center justify-between px-4 py-2.5 rounded-xl bg-zinc-900"',
        "- Detects Stripe `sk_live_` / `rk_live_` and DB `postgres://` URIs plus `gsa_...` tokens on `ActorType.AGENT`.",
        'TRIGGERS = ("ABSK", "_live_", "whsec_", "ghp_", "gho_", "ghs_", "ghu_")',
    ]
    findings = scan_diff_for_secrets(_diff(harmless_lines))
    assert findings == []


def test_50k_lines_performance_under_budget() -> None:
    sample_block = [
        "def compute_metrics(items: list[dict[str, int]]) -> dict[str, float]:",
        "    total = sum(int(x.get('count', 0)) for x in items)",
        '    label = "gitseed_telemetry_metric_summary_v1"',
        '    commit_ref = "9f86d081884c7d659a2feaa0c55ad015a3bf4f1b"',
        "    return {'total': float(total), 'avg': float(total) / max(1, len(items))}",
    ]
    lines_50k = sample_block * 10_000  # 50,000 added lines (~3.1 MB)
    large_diff = _diff(lines_50k)

    # Warm-up regex caches once, then take best of 2 passes to absorb shared-CI GC/CPU jitter
    scan_diff_for_secrets(_diff(sample_block))
    timings_ms: list[float] = []
    for _ in range(2):
        t0 = time.perf_counter()
        findings = scan_diff_for_secrets(large_diff)
        timings_ms.append((time.perf_counter() - t0) * 1000.0)
        assert findings == []

    best_ms = min(timings_ms)
    # Typically ~60-130ms; allow <750ms headroom for throttled shared GitHub Actions VMs
    assert best_ms < 750.0, f"50k-line scan took {best_ms:.1f}ms (runs={timings_ms})"


@pytest.mark.asyncio
async def test_routine_previous_artifacts_hydration_and_prompt(
    tmp_path: Path,
) -> None:
    ctx = {
        "routine_name": "Weekly Security Digest",
        "agent_handle": "claude-reviewer",
        "workspace_mode": "no_repo",
        "prompt": "Compare this week's scan against last week's metrics.json.",
        "routine_context": {
            "last_successful_run_at": "2026-12-05T09:00:00Z",
            "include_previous_artifacts": True,
            "previous_artifacts_run_id": "rrn_prev123456",
            "previous_artifacts": [
                {
                    "name": "metrics.json",
                    "rel_path": "reports/metrics.json",
                    "mime_type": "application/json",
                    "preview_kind": "json",
                    "size_bytes": 27,
                    "sha256": "abc123",
                },
                {
                    "name": "escape.txt",
                    "rel_path": "../escape.txt",
                    "mime_type": "text/plain",
                    "preview_kind": "text",
                    "size_bytes": 5,
                    "sha256": "bad",
                },
            ],
            "recent_runs": [
                {
                    "run_id": "rrn_prev123456",
                    "finished_at": "2026-12-05T09:00:00Z",
                    "outcome": "nominal",
                }
            ],
        },
    }

    prompt_md = build_routine_prompt(ctx, tmp_path / ".gitseed" / "output.json")
    assert "/workspace/.gitseed/previous_artifacts/" in prompt_md
    assert "reports/metrics.json" in prompt_md
    assert "rrn_prev123456" in prompt_md

    fake_resp = MagicMock()
    fake_resp.status_code = 200
    fake_resp.content = b'{"open_findings": 2}\n'

    mock_client = AsyncMock()
    mock_client.get = AsyncMock(return_value=fake_resp)
    mock_client.__aenter__ = AsyncMock(return_value=mock_client)
    mock_client.__aexit__ = AsyncMock(return_value=False)

    with patch("gitseed_runner.routine_mode.httpx.AsyncClient", return_value=mock_client):
        hydrated = await _hydrate_previous_routine_artifacts(
            "http://api:8420", "tok_routine", tmp_path, ctx
        )

    assert hydrated == ["reports/metrics.json"]
    hydrated_file = (
        tmp_path / ".gitseed" / "previous_artifacts" / "reports" / "metrics.json"
    )
    assert hydrated_file.is_file()
    assert hydrated_file.read_text(encoding="utf-8") == '{"open_findings": 2}\n'
    assert not (tmp_path / ".gitseed" / "escape.txt").exists()
    # Read-only mode check
    file_mode = stat.S_IMODE(os.stat(hydrated_file).st_mode)
    assert (file_mode & stat.S_IWUSR) == 0
