#!/usr/bin/env python3
"""Verify that all lockstep GitSeed package, chart, compose, web, and doc versions match."""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


def _extract_single(rel: str, pattern: str, label: str) -> str:
    match = re.search(pattern, _read(rel), flags=re.MULTILINE)
    if not match:
        raise ValueError(f"Could not find {label} in {rel}")
    return match.group(1)


def _extract_all_unique(rel: str, pattern: str, label: str) -> str:
    matches = sorted(set(re.findall(pattern, _read(rel), flags=re.MULTILINE)))
    if not matches:
        raise ValueError(f"Could not find {label} in {rel}")
    return ", ".join(matches)


def collect_versions() -> dict[str, str]:
    found: dict[str, str] = {
        "charts/gitseed/Chart.yaml (version)": _extract_single(
            "charts/gitseed/Chart.yaml",
            r'^version:\s*"?([^"\s]+)"?\s*$',
            "version",
        ),
        "charts/gitseed/Chart.yaml (appVersion)": _extract_single(
            "charts/gitseed/Chart.yaml",
            r'^appVersion:\s*"?([^"\s]+)"?\s*$',
            "appVersion",
        ),
        "packages/common/src/gitseed_common/__init__.py": _extract_single(
            "packages/common/src/gitseed_common/__init__.py",
            r'^__version__\s*=\s*"([^"]+)"',
            "__version__",
        ),
        "apps/web/package.json": str(
            json.loads(_read("apps/web/package.json"))["version"]
        ),
        "apps/web/src/utils/format.ts (fallback)": _extract_single(
            "apps/web/src/utils/format.ts",
            r"VITE_GITSEED_VERSION[^\n]*\|\|\s*'([^']+)'",
            "DEFAULT_APP_VERSION fallback",
        ),
        "docs/receipt-check.md (action tag)": _extract_single(
            "docs/receipt-check.md",
            r"uses:\s*gitseed-dev/gitseed/\.github/actions/verify-receipt@v([^\s]+)",
            "verify-receipt action tag",
        ),
        "docs/configuration.md (attestation verify tags)": _extract_all_unique(
            "docs/configuration.md",
            r"oci://ghcr\.io/gitseed-dev/(?:gitseed|runner|charts/gitseed):([^\s]+)",
            "attestation verify tags",
        ),
        "charts/gitseed/README.md (chart & image tags)": _extract_all_unique(
            "charts/gitseed/README.md",
            r"(?:--version\s+|runnerImage\.tag=|ghcr\.io/gitseed-dev/\{gitseed,runner\}:)([^\s)]+)",
            "Helm chart and image tags",
        ),
        "apps/runner/README.md (runner image tags)": _extract_all_unique(
            "apps/runner/README.md",
            r"ghcr\.io/gitseed-dev/runner:([^\s]+)",
            "runner image tags",
        ),
        ".env.example (GITSEED_VERSION example)": _extract_all_unique(
            ".env.example",
            r"#\s*GITSEED_VERSION=([^\s]+)",
            "GITSEED_VERSION example",
        ),
    }

    for pyproject in (
        "packages/common/pyproject.toml",
        "apps/core/pyproject.toml",
        "apps/runner/pyproject.toml",
        "apps/cli/pyproject.toml",
        "apps/mcp/pyproject.toml",
    ):
        found[pyproject] = _extract_single(
            pyproject,
            r'^version\s*=\s*"([^"]+)"',
            "version",
        )

    found["compose.yaml (GITSEED_VERSION default)"] = _extract_all_unique(
        "compose.yaml",
        r"\$\{GITSEED_VERSION:-([^}]+)\}",
        "GITSEED_VERSION defaults",
    )

    return found


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    versions = collect_versions()
    expected = (
        args[0].lstrip("v").strip()
        if args and args[0].strip()
        else versions["charts/gitseed/Chart.yaml (version)"]
    )
    mismatches = [
        f"  - {name}: {actual!r} (expected {expected!r})"
        for name, actual in versions.items()
        if actual != expected
    ]
    if mismatches:
        print(
            f"Release version mismatch (expected {expected!r}):\n" + "\n".join(mismatches),
            file=sys.stderr,
        )
        return 1
    print(f"All {len(versions)} release version references match {expected}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
