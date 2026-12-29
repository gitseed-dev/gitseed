#!/usr/bin/env python3
"""Exercise the receipt action's real `uv run ... gitseed receipt verify` invocation."""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
from pathlib import Path

os.environ.setdefault("GITSEED_ALLOW_INSECURE_DEFAULTS", "true")

from gitseed_core.services import receipts  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
REPO = "acme/api"
COMMIT = "a" * 40
BASE = "main"


def _run_verify_cli(
    venv_dir: Path,
    receipt_file: Path,
    key_file: Path,
) -> tuple[int, dict[str, object]]:
    env = {**os.environ, "UV_PROJECT_ENVIRONMENT": str(venv_dir)}
    proc = subprocess.run(
        [
            "uv",
            "run",
            "--frozen",
            "--no-dev",
            "--project",
            str(ROOT),
            "--package",
            "gitseed-cli",
            "gitseed",
            "-o",
            "json",
            "receipt",
            "verify",
            str(receipt_file),
            "--offline",
            "--public-key-file",
            str(key_file),
            "--repository",
            REPO,
            "--commit",
            COMMIT,
            "--base",
            BASE,
        ],
        env=env,
        capture_output=True,
        text=True,
    )
    try:
        parsed = json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        raise RuntimeError(
            f"gitseed receipt verify did not emit JSON (rc={proc.returncode}): "
            f"stdout={proc.stdout!r} stderr={proc.stderr!r}"
        ) from exc
    return proc.returncode, parsed


def main() -> int:
    secret = "ci-receipt-action-test-signing-key-32-chars-minimum"
    payload = {
        "schema_version": "gitseed.receipt.v1",
        "seed": {
            "id": "sed_ci_test",
            "number": 1,
            "title": "CI action verification test",
            "project_id": "prj_ci",
            "project_slug": "api",
            "status": "awaiting_approval",
            "stage": "merge",
            "branch_name": "gitseed/api/seed-1",
            "pr_url": None,
        },
        "policy": {
            "autonomy": "supervised",
            "min_approver_role": "maintainer",
            "prevent_self_approval": True,
            "blocked_paths": [],
        },
        "runs": [],
        "approvals": [],
        "reviewed_commits": [
            {"repository": REPO, "commit_sha": COMMIT, "base_branch": BASE}
        ],
        "generated_at": "2026-12-29T00:00:00+00:00",
    }
    envelope = receipts.sign_governance_receipt(payload, secret_key=secret)
    pub_pem = receipts.get_receipt_signing_public_key_info(secret)["public_key_pem"]

    with tempfile.TemporaryDirectory(prefix="gitseed-receipt-action-ci-") as tmp:
        tmp_path = Path(tmp)
        venv_dir = tmp_path / "venv"
        key_file = tmp_path / "public-key.pem"
        valid_file = tmp_path / "valid.json"
        tampered_file = tmp_path / "tampered.json"

        key_file.write_text(pub_pem, encoding="utf-8")
        valid_file.write_text(json.dumps(envelope, indent=2), encoding="utf-8")

        tampered = json.loads(json.dumps(envelope))
        tampered["receipt"]["seed"]["title"] = "Tampered title"
        tampered_file.write_text(json.dumps(tampered, indent=2), encoding="utf-8")

        rc_ok, out_ok = _run_verify_cli(venv_dir, valid_file, key_file)
        if rc_ok != 0 or out_ok.get("valid") is not True or out_ok.get("signature_valid") is not True:
            raise AssertionError(f"Expected valid receipt to pass: rc={rc_ok} out={out_ok}")

        rc_bad, out_bad = _run_verify_cli(venv_dir, tampered_file, key_file)
        if rc_bad == 0 or out_bad.get("valid") is not False or out_bad.get("signature_valid") is not False:
            raise AssertionError(f"Expected tampered receipt to fail: rc={rc_bad} out={out_bad}")

    print("Verified real `uv run ... gitseed receipt verify` command (valid passed, tampered failed).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
