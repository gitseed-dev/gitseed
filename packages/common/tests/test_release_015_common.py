"""Regression tests for v0.1.5 Common schemas and cron UTC handling."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from gitseed_common.cron import compute_next_runs
from gitseed_common.schemas.receipt import GovernanceReceiptEnvelopeResponse
from gitseed_common.schemas.routine import (
    CreateRoutineRequest,
    TriggerRoutineRunRequest,
    UpdateRoutineRequest,
)
from pydantic import ValidationError


def test_compacted_receipt_envelope_allows_omitted_canonical_json() -> None:
    """Compacted >65 KB PR receipt envelopes omit `canonical_json` and must validate cleanly."""
    env = GovernanceReceiptEnvelopeResponse.model_validate(
        {
            "receipt": {"schema_version": "gitseed.receipt.v1"},
            "signature": "abc123",
            "key_id": "0123456789abcdef",
            "public_key_pem": "-----BEGIN PUBLIC KEY-----\n...\n-----END PUBLIC KEY-----",
        }
    )
    assert env.canonical_json is None


def test_routine_ref_and_ref_override_enforce_validate_refname() -> None:
    """`CreateRoutineRequest.ref`, `UpdateRoutineRequest.ref`, and `TriggerRoutineRunRequest.ref_override` reject invalid git refs."""
    for bad_ref in ("--upload-pack=evil", "-q", "a..b", "branch.lock", "a@{0}", "a\\b", "a\x00b"):
        with pytest.raises(ValidationError):
            CreateRoutineRequest(
                name="Sweep",
                agent_id="agt_1",
                prompt="Audit repo",
                ref=bad_ref,
            )
        with pytest.raises(ValidationError):
            UpdateRoutineRequest(ref=bad_ref)
        with pytest.raises(ValidationError):
            TriggerRoutineRunRequest(ref_override=bad_ref)

    valid_create = CreateRoutineRequest(
        name="Sweep",
        agent_id="agt_1",
        prompt="Audit repo",
        ref="  release/0.1.5  ",
    )
    assert valid_create.ref == "release/0.1.5"
    assert CreateRoutineRequest(name="Sweep", agent_id="agt_1", prompt="Audit", ref="   ").ref is None
    assert TriggerRoutineRunRequest(ref_override="main").ref_override == "main"


def test_compute_next_runs_treats_naive_datetime_as_utc() -> None:
    """A naive `after` datetime must be treated as UTC rather than host local time."""
    naive_noon = datetime(2027, 1, 1, 12, 0, 0)
    aware_noon = datetime(2027, 1, 1, 12, 0, 0, tzinfo=UTC)
    assert compute_next_runs("15 * * * *", "UTC", after=naive_noon, count=2) == compute_next_runs(
        "15 * * * *", "UTC", after=aware_noon, count=2
    )

