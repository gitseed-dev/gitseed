"""Verify vendor CLI npm versions are exact-pinned in agent-clis/package.json."""

from __future__ import annotations

import json
import re
from pathlib import Path

_RUNNER_DIR = Path(__file__).resolve().parents[1]
_EXACT_SEMVER_RE = re.compile(r"^\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?$")
_EXPECTED_PACKAGES = (
    "@anthropic-ai/claude-code",
    "@google/gemini-cli",
    "@openai/codex",
    "@opencode/cli",
)


def test_agent_clis_package_json_uses_exact_pins() -> None:
    pkg_path = _RUNNER_DIR / "agent-clis" / "package.json"
    doc = json.loads(pkg_path.read_text(encoding="utf-8"))
    deps = doc.get("dependencies")
    assert isinstance(deps, dict)
    for name in _EXPECTED_PACKAGES:
        version = deps.get(name)
        assert isinstance(version, str), f"Missing dependency {name}"
        assert _EXACT_SEMVER_RE.match(version), (
            f"{name} version {version!r} must be an exact semver pin (no range operators)"
        )


def test_runner_dockerfile_reads_pinned_agent_clis() -> None:
    dockerfile = (_RUNNER_DIR / "Dockerfile").read_text(encoding="utf-8")
    assert "COPY agent-clis/package.json /tmp/agent-clis-package.json" in dockerfile
    for name in _EXPECTED_PACKAGES:
        assert name in dockerfile
