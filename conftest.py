"""Repository-wide pytest setup.

Settings fail closed on default/weak secrets. Unit tests run against throwaway
in-memory fakes, so opt into the documented escape hatch *before* any test module
imports ``gitseed_core.config`` (the developer's local .env may hold defaults).
"""

import os
from collections.abc import Generator

import pytest

os.environ.setdefault("GITSEED_ALLOW_INSECURE_DEFAULTS", "true")


@pytest.hookimpl(wrapper=True)
def pytest_runtest_makereport(
    item: pytest.Item, call: pytest.CallInfo[None]
) -> Generator[None, pytest.TestReport, pytest.TestReport]:
    """Turn skipped `integration` tests into failures when CI requires them to run."""
    report = yield
    if (
        report.skipped
        and os.environ.get("GITSEED_REQUIRE_INTEGRATION_TESTS") == "1"
        and item.get_closest_marker("integration") is not None
    ):
        report.outcome = "failed"
        report.longrepr = f"Required integration test was skipped: {report.longrepr}"
    return report
