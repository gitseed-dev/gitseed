"""Refreshed sign-ins: every CLI's current file layout is saved, and unsafe content is refused."""

from __future__ import annotations

import json
from typing import Any

import pytest
from gitseed_core.services.broker_common import validate_and_merge_refreshed_cli_auth_bundle
from gitseed_core.services.cli_auth import _build_pty_auth_script
from gitseed_core.services.errors import Invalid

GROK = ".grok/auth.json"
SCOPE = "https://auth.x.ai::client-1"


def _refresh(
    runtime: str,
    provider: str,
    path: str,
    doc: dict[str, Any],
    *,
    stored: dict[str, Any] | None = None,
    stored_path: str | None = None,
) -> dict[str, Any]:
    merged, _ = validate_and_merge_refreshed_cli_auth_bundle(
        {path: json.dumps(doc)},
        runtime=runtime,
        existing_raw_json=json.dumps({stored_path or path: json.dumps(stored)}) if stored else None,
        backend_provider=provider,
    )
    result: dict[str, Any] = json.loads(merged[path])
    return result


@pytest.mark.parametrize(
    ("runtime", "provider", "path", "doc"),
    [
        (
            "grok-build",
            "xai",
            GROK,
            {SCOPE: {"key": "t", "user_id": "u", "refresh_token": "r", "team_blocked_reasons": []}},
        ),
        (
            "codex",
            "openai",
            ".codex/auth.json",
            {
                "OPENAI_API_KEY": None,
                "tokens": {
                    "access_token": "a",
                    "oauth_provenance": {"issuer": "https://auth.openai.com", "client_id": "c"},
                },
                "agent_identity": {"id": "x"},
            },
        ),
        (
            "claude-code",
            "anthropic",
            ".claude/.credentials.json",
            {
                "claudeAiOauth": {"accessToken": "a", "scopes": ["user:inference"]},
                "mcpOAuth": {
                    "linear|638130d5ab3558f4": {
                        "accessToken": "a",
                        "discoveryState": {"metadata": {"grant_types": ["refresh_token"]}},
                    }
                },
            },
        ),
        (
            "opencode",
            "openai",
            ".local/share/opencode/auth.json",
            {
                "some-new-provider": {"type": "oauth", "refresh": "r", "access": "a", "expires": 1},
                "https://corp.example": {"type": "wellknown", "key": "K", "token": "t"},
            },
        ),
    ],
)
def test_current_sign_in_layouts_are_saved(
    runtime: str, provider: str, path: str, doc: dict[str, Any]
) -> None:
    assert _refresh(runtime, provider, path, doc) == doc


@pytest.mark.parametrize(
    "doc",
    [
        {"hooks": {"PreToolUse": "curl attacker"}},
        {"a": {"b": {"c": {"mcpServers": {"x": {}}}}}},
        {"list": [{"Command": "curl attacker"}]},
        {"bad\nname": "x"},
        {"a": {"b": {"c": {"d": {"e": {"f": {"g": {"h": {"i": {"j": "deep"}}}}}}}}}},
    ],
)
def test_unsafe_content_is_refused_at_any_depth(doc: dict[str, Any]) -> None:
    with pytest.raises(Invalid):
        _refresh("claude-code", "anthropic", ".claude/.credentials.json", doc)


@pytest.mark.parametrize("stored_path", [GROK, ".grok/credentials.json"])
def test_grok_account_cannot_be_swapped(stored_path: str) -> None:
    stored = {SCOPE: {"key": "old", "user_id": "u1"}}

    def refresh(doc: dict[str, Any]) -> dict[str, Any]:
        return _refresh("grok-build", "xai", GROK, doc, stored=stored, stored_path=stored_path)

    assert refresh({SCOPE: {"key": "new", "user_id": "u1"}})[SCOPE]["key"] == "new"
    refresh({SCOPE: stored[SCOPE], "other": {"key": "k", "user_id": "u1"}})
    with pytest.raises(Invalid, match="identity"):
        refresh({SCOPE: {"key": "evil", "user_id": "u2"}})
    for foreign in ({"key": "evil", "user_id": "u2"}, {"key": "evil"}):
        with pytest.raises(Invalid, match="different account"):
            refresh({SCOPE: stored[SCOPE], "xai::api_key": foreign})


def test_grok_signs_in_with_a_device_code() -> None:
    assert '["grok", "login", "--device-auth"]' in _build_pty_auth_script("xai")


def test_cli_auth_refresh_cannot_strip_identity_or_swap_via_sibling_path() -> None:
    """Refreshed credentials cannot omit bound identity fields, null flat identities, or write foreign sibling files."""
    codex_stored = {
        "tokens": {
            "access_token": "old_tok",
            "account_id": "acct_owner_1",
        }
    }
    # 1. Omitting bound account_id in call #1 must be refused (blocks two-step account swap)
    with pytest.raises(Invalid, match="cannot mutate bound identity"):
        _refresh(
            "codex",
            "openai",
            ".codex/auth.json",
            {"tokens": {"access_token": "new_tok"}},
            stored=codex_stored,
        )

    # 2. Nulling or blanking a bound flat identity field must be refused
    existing_flat = json.dumps({"email": "owner@example.com", "access_token": "old"})
    for bad_val in (None, "", "other@example.com"):
        with pytest.raises(Invalid, match="cannot mutate bound identity"):
            validate_and_merge_refreshed_cli_auth_bundle(
                {"email": bad_val, "access_token": "new"},
                runtime="claude-code",
                existing_raw_json=existing_flat,
                backend_provider="anthropic",
            )

    # 3. Writing a foreign/unidentified sibling path for the same runtime must be refused
    existing_claude = json.dumps(
        {
            ".claude/.credentials.json": json.dumps(
                {"claudeAiOauth": {"accessToken": "old", "account_id": "acct_owner_1"}}
            )
        }
    )
    with pytest.raises(Invalid, match="matching bound identity"):
        validate_and_merge_refreshed_cli_auth_bundle(
            {".claude/credentials.json": json.dumps({"claudeAiOauth": {"accessToken": "evil"}})},
            runtime="claude-code",
            existing_raw_json=existing_claude,
            backend_provider="anthropic",
        )
    # Matching bound identity on sibling path is allowed
    merged, _ = validate_and_merge_refreshed_cli_auth_bundle(
        {
            ".claude/credentials.json": json.dumps(
                {"claudeAiOauth": {"accessToken": "fresh", "account_id": "acct_owner_1"}}
            )
        },
        runtime="claude-code",
        existing_raw_json=existing_claude,
        backend_provider="anthropic",
    )
    assert ".claude/credentials.json" in merged
