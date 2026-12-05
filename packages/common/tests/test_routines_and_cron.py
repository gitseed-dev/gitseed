from __future__ import annotations

from datetime import UTC, datetime

import pytest
from gitseed_common.cron import (
    CronExpressionError,
    compute_next_run_at,
    compute_next_runs,
    describe_cron_schedule,
    parse_cron,
)
from gitseed_common.enums import RoutineOutcome
from gitseed_common.schemas.runner_output import validate_routine_output_data


def test_cronsim_parsing_macros_extended_syntax_and_descriptions() -> None:
    weekdays = parse_cron("0 9 * * 1-5")
    assert weekdays.normalized == "0 9 * * 1-5"
    summary = describe_cron_schedule("0 9 * * 1-5", "America/Los_Angeles")
    assert "09:00" in summary
    assert "America/Los_Angeles" in summary

    step = parse_cron("*/15 * * * *")
    assert "15" in step.explanation

    macro = parse_cron("@daily")
    assert macro.normalized == "0 0 * * *"

    # Extended cronsim features: last day of month (`L`) and nth weekday (`MON#1`)
    last_dom = compute_next_run_at(
        "0 9 L * *", "UTC", after=datetime(2026, 2, 1, tzinfo=UTC)
    )
    assert last_dom == datetime(2026, 2, 28, 9, 0, tzinfo=UTC)

    first_mon = compute_next_run_at(
        "0 9 * * MON#1", "UTC", after=datetime(2026, 3, 1, tzinfo=UTC)
    )
    assert first_mon == datetime(2026, 3, 2, 9, 0, tzinfo=UTC)
    assert "first Monday" in describe_cron_schedule("0 9 * * MON#1", "UTC")


def test_cron_rejects_invalid_expressions_and_impossible_dates() -> None:
    with pytest.raises(CronExpressionError):
        parse_cron("0 25 * * *")

    with pytest.raises(CronExpressionError):
        parse_cron("* * * *")

    # Feb 31st never occurs
    with pytest.raises(CronExpressionError):
        compute_next_run_at("0 9 31 2 *", "UTC", after=datetime(2026, 1, 1, tzinfo=UTC))


def test_cron_dst_spring_forward_and_fall_back_america_los_angeles() -> None:
    # 2026 US DST Spring Forward: Sunday 2026-03-08 at 02:00 PST jumps to 03:00 PDT.
    after_sat = datetime(2026, 3, 7, 16, 0, tzinfo=UTC)  # 08:00 PST Saturday
    runs = compute_next_runs("0 9 * * *", "America/Los_Angeles", count=2, after=after_sat)
    assert len(runs) == 2
    assert runs[0] == datetime(2026, 3, 7, 17, 0, tzinfo=UTC)  # 09:00 PST (UTC-8)
    assert runs[1] == datetime(2026, 3, 8, 16, 0, tzinfo=UTC)  # 09:00 PDT (UTC-7)

    # 2026 US DST Fall Back: Sunday 2026-11-01 switches from PDT (UTC-7) back to PST (UTC-8).
    after_oct31 = datetime(2026, 10, 31, 15, 0, tzinfo=UTC)  # 08:00 PDT Saturday
    fall_runs = compute_next_runs("0 9 * * *", "America/Los_Angeles", count=2, after=after_oct31)
    assert fall_runs[0] == datetime(2026, 10, 31, 16, 0, tzinfo=UTC)  # 09:00 PDT (UTC-7)
    assert fall_runs[1] == datetime(2026, 11, 1, 17, 0, tzinfo=UTC)  # 09:00 PST (UTC-8)


def test_validate_routine_output_data() -> None:
    parsed = validate_routine_output_data(
        {
            "outcome": "findings",
            "summary_markdown": "## Nightly Audit\nFound 1 outdated dependency.",
            "findings": [
                {
                    "title": "Upgrade urllib3",
                    "severity": "high",
                    "file_path": "uv.lock",
                    "detail": "CVE-2026-0001 fixed in 2.4.0",
                }
            ],
            "proposed_seeds": [
                {
                    "title": "Bump urllib3 to 2.4.0",
                    "description": "Update lockfile and run regression suite.",
                }
            ],
            "carryover_note": "Checked commits through abc1234",
        }
    )
    assert parsed["outcome"] == RoutineOutcome.FINDINGS.value
    assert len(parsed["findings"]) == 1
    assert parsed["findings"][0]["severity"] == "high"
    assert len(parsed["proposed_seeds"]) == 1
    assert parsed["carryover_note"] == "Checked commits through abc1234"
