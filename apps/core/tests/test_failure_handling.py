"""Failures in permission, locking and budget lookups stop the operation instead of being ignored."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from gitseed_common.enums import ActivityType, OrgRole, RunStatus
from gitseed_core.api.v1 import events as events_api
from gitseed_core.services import gateway as gateway_service
from gitseed_core.services import scheduler as scheduler_service
from sqlalchemy.ext.asyncio import AsyncSession

from conftest import _make_run, _make_session, _make_user


@pytest.mark.asyncio
async def test_event_stream_closes_when_visibility_refresh_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A removed member must not keep receiving events under their old permissions."""
    member = _make_user("usr_member1", OrgRole.MEMBER)

    async def fake_subscribe() -> AsyncIterator[dict[str, Any]]:
        yield {"type": "seed.updated", "project_id": "prj_a", "id": "before"}
        yield {"type": str(ActivityType.MEMBER_REMOVED), "project_id": "prj_a", "id": "removal"}
        yield {"type": "seed.updated", "project_id": "prj_a", "id": "after"}

    refresh_session = MagicMock()
    refresh_session.return_value.__aenter__ = AsyncMock()
    refresh_session.return_value.__aexit__ = AsyncMock(return_value=False)
    monkeypatch.setattr(events_api, "_get_session_factory", lambda: refresh_session)
    monkeypatch.setattr(events_api, "_authenticate_sse_request", AsyncMock(return_value=member))
    monkeypatch.setattr(
        events_api,
        "_resolve_user_visible_project_ids",
        AsyncMock(side_effect=[{"prj_a"}, RuntimeError("database unavailable")]),
    )
    monkeypatch.setattr(events_api, "subscribe_events", fake_subscribe)
    request = MagicMock()
    request.is_disconnected = AsyncMock(return_value=False)

    response = await events_api.stream_events(
        request,
        _make_session(),
        token=None,
        project_id=None,
        seed_id=None,
        max_events=None,
        heartbeat_seconds=15.0,
    )
    body = "".join([str(chunk) async for chunk in response.body_iterator])

    assert '"before"' in body
    assert '"after"' not in body


@pytest.mark.asyncio
async def test_scheduler_skips_run_when_row_lock_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    run = _make_run()
    run.status = RunStatus.RUNNING
    session = AsyncSession()
    get_mock = AsyncMock(return_value=run)
    monkeypatch.setattr(session, "get", get_mock)
    assert await scheduler_service._lock_active_run_for_update(session, run) is run

    get_mock.side_effect = RuntimeError("lock timeout")
    assert await scheduler_service._lock_active_run_for_update(session, run) is None


@pytest.mark.asyncio
async def test_budget_enforcement_lookup_failure_is_not_reported_as_enforced() -> None:
    session = _make_session()
    session.execute = AsyncMock(side_effect=RuntimeError("database unavailable"))
    with pytest.raises(RuntimeError, match="database unavailable"):
        await gateway_service.resolve_org_or_seed_budget_enforcement(session)
