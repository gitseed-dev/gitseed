from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import logging
import time
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Query, Request, Security
from fastapi.responses import StreamingResponse
from fastapi.security import HTTPAuthorizationCredentials
from gitseed_common.enums import ActivityType, OrgRole, UserStatus
from pydantic import BaseModel

from gitseed_core.api.deps import CurrentUser, DBSession, bearer_scheme, cookie_scheme
from gitseed_core.db import AsyncSessionLocal
from gitseed_core.models.user import User
from gitseed_core.security import derive_domain_hmac_key, derive_domain_hmac_keys
from gitseed_core.services import auth as auth_service
from gitseed_core.services.errors import Forbidden, Unauthorized
from gitseed_core.services.events import format_sse_message, subscribe_events
from gitseed_core.services.queries import visible_project_ids

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/events", tags=["Realtime Events (SSE)"])

_ORIG_SESSION_FACTORY = AsyncSessionLocal
async_session_factory = AsyncSessionLocal


def _get_session_factory() -> Any:
    if async_session_factory is not _ORIG_SESSION_FACTORY:
        return async_session_factory
    return AsyncSessionLocal

SSE_STREAM_TOKEN_PREFIX = "gssse_"
SSE_STREAM_TOKEN_TTL_SECONDS = 60
_SSE_STREAM_TOKEN_HKDF_INFO = b"gitseed-sse-stream-token-v1"


class StreamTokenResponse(BaseModel):
    token: str
    expires_in: int = SSE_STREAM_TOKEN_TTL_SECONDS


def create_sse_stream_token(
    user_id: str,
    *,
    ttl_seconds: int = SSE_STREAM_TOKEN_TTL_SECONDS,
) -> str:
    """Create a short-lived HMAC-SHA256 signed SSE stream token (`gssse_...`)."""
    exp = int(time.time()) + ttl_seconds
    payload = f"sse:{user_id}:{exp}".encode()
    payload_b64 = base64.urlsafe_b64encode(payload).rstrip(b"=").decode("ascii")
    hmac_key = derive_domain_hmac_key(_SSE_STREAM_TOKEN_HKDF_INFO)
    sig = hmac.new(
        hmac_key,
        payload_b64.encode("ascii"),
        hashlib.sha256,
    ).hexdigest()
    return f"{SSE_STREAM_TOKEN_PREFIX}{payload_b64}.{sig}"


def verify_sse_stream_token(token: str) -> str | None:
    """Verify a short-lived `gssse_...` stream token and return `user_id` if valid."""
    if not token or not token.startswith(SSE_STREAM_TOKEN_PREFIX):
        return None
    body = token[len(SSE_STREAM_TOKEN_PREFIX) :]
    if "." not in body:
        return None
    payload_b64, sig = body.split(".", 1)
    sig_valid = False
    for hmac_key in derive_domain_hmac_keys(_SSE_STREAM_TOKEN_HKDF_INFO):
        expected_sig = hmac.new(
            hmac_key,
            payload_b64.encode("ascii"),
            hashlib.sha256,
        ).hexdigest()
        if hmac.compare_digest(sig, expected_sig):
            sig_valid = True
            break
    if not sig_valid:
        return None
    pad = "=" * (-len(payload_b64) % 4)
    try:
        decoded = base64.urlsafe_b64decode(payload_b64 + pad).decode()
        prefix, user_id, exp_s = decoded.split(":", 2)
        if prefix != "sse" or not user_id:
            return None
        if int(time.time()) > int(exp_s):
            return None
        return user_id
    except Exception:
        return None

_ORG_ADMIN_ONLY_EVENT_TYPES = {
    str(ActivityType.USER_INVITED),
    str(ActivityType.USER_ACTIVATED),
    str(ActivityType.USER_SUSPENDED),
    str(ActivityType.USER_REACTIVATED),
    str(ActivityType.BACKEND_GRANTED),
    str(ActivityType.BACKEND_REVOKED),
    str(ActivityType.BACKEND_SECRET_UPDATED),
    str(ActivityType.PAT_CREATED),
    str(ActivityType.PAT_REVOKED),
}
_VISIBILITY_MUTATING_EVENT_TYPES = {
    str(ActivityType.PROJECT_CREATED),
    str(getattr(ActivityType, "PROJECT_UPDATED", "project.updated")),
    str(ActivityType.PROJECT_ARCHIVED),
    str(ActivityType.PROJECT_RESTORED),
    str(ActivityType.MEMBER_ADDED),
    str(ActivityType.MEMBER_ROLE_CHANGED),
    str(ActivityType.MEMBER_REMOVED),
    str(ActivityType.SETTINGS_UPDATED),
}


def _event_target_user_id(event: dict[str, Any]) -> str:
    data = event.get("data")
    data_dict = data if isinstance(data, dict) else {}
    return str(
        data_dict.get("user_id")
        or data_dict.get("id")
        or event.get("user_id")
        or event.get("target_user_id")
        or ""
    ).strip()


def _is_user_suspension_event(event: dict[str, Any], user_id: str) -> bool:
    ev_type = str(event.get("type") or "").strip()
    data = event.get("data")
    data_dict = data if isinstance(data, dict) else {}
    target_uid = _event_target_user_id(event)
    if target_uid != user_id:
        return False
    if ev_type == str(ActivityType.USER_SUSPENDED):
        return True
    if ev_type in ("user.updated", str(getattr(ActivityType, "USER_UPDATED", "user.updated"))):
        status_val = str(data_dict.get("status") or "").strip().lower()
        if status_val == str(UserStatus.SUSPENDED).lower():
            return True
    return False


async def _authenticate_sse_request(
    request: Request,
    session: DBSession,
    bearer: Annotated[HTTPAuthorizationCredentials | None, Security(bearer_scheme)] = None,
    session_cookie: Annotated[str | None, Security(cookie_scheme)] = None,
    token: str | None = Query(
        default=None,
        description="Short-lived SSE stream token (`gssse_...`) from POST /api/v1/events/stream-token",
    ),
) -> User:
    if bearer is not None and bearer.credentials:
        user = await auth_service.authenticate_token(session, bearer.credentials)
        if user.status != UserStatus.ACTIVE:
            raise Forbidden("User account is not active")
        request.state.user = user
        return user

    if token:
        if not token.startswith(SSE_STREAM_TOKEN_PREFIX):
            raise Unauthorized(
                "Personal access tokens cannot be passed in query strings; exchange for a short-lived stream token via POST /api/v1/events/stream-token"
            )
        user_id = verify_sse_stream_token(token)
        if not user_id:
            raise Unauthorized("Invalid or expired SSE stream token")
        token_user = await session.get(User, user_id)
        if token_user is None:
            raise Unauthorized("User not found for SSE stream token")
        if token_user.status == UserStatus.SUSPENDED:
            raise Forbidden("Account is suspended")
        if token_user.status != UserStatus.ACTIVE:
            raise Forbidden("User account is not active")
        request.state.user = token_user
        return token_user

    if session_cookie:
        session_user = await auth_service.authenticate_session_cookie(session, session_cookie)
        if session_user is not None:
            if session_user.status != UserStatus.ACTIVE:
                raise Forbidden("User account is not active")
            request.state.user = session_user
            return session_user

    raise Unauthorized("Not authenticated")


@router.post("/stream-token", response_model=StreamTokenResponse)
async def issue_stream_token(current_user: CurrentUser) -> StreamTokenResponse:
    """Issue a short-lived (60s) HMAC-signed token (`gssse_...`) for authenticating an EventSource connection."""
    return StreamTokenResponse(
        token=create_sse_stream_token(
            current_user.id, ttl_seconds=SSE_STREAM_TOKEN_TTL_SECONDS
        ),
        expires_in=SSE_STREAM_TOKEN_TTL_SECONDS,
    )


async def _load_visible_project_ids(session: Any, user: User) -> set[str]:
    stmt = visible_project_ids(user.id, include_archived=True)
    rows = (await session.execute(stmt)).scalars().all()
    return set(rows)


async def _resolve_user_visible_project_ids(session: Any, user: User) -> set[str]:
    return await _load_visible_project_ids(session, user)


@router.get("/stream")
async def stream_events(
    request: Request,
    session: DBSession,
    bearer: Annotated[HTTPAuthorizationCredentials | None, Security(bearer_scheme)] = None,
    session_cookie: Annotated[str | None, Security(cookie_scheme)] = None,
    token: str | None = Query(default=None),
    project_id: str | None = Query(default=None),
    seed_id: str | None = Query(default=None),
    max_events: int | None = Query(default=None, ge=1, le=100),
    heartbeat_seconds: float = Query(default=15.0, ge=0.5, le=60.0),
) -> StreamingResponse:
    """Server-Sent Events (SSE) stream for real-time seed, run, comment, and log updates."""
    user = await _authenticate_sse_request(
        request=request,
        session=session,
        bearer=bearer,
        session_cookie=session_cookie,
        token=token,
    )
    is_admin = user.org_role == OrgRole.ADMIN
    visible_projects = (
        set()
        if is_admin
        else await _resolve_user_visible_project_ids(session, user)
    )
    try:
        await session.close()
    except Exception:
        pass

    async def _event_generator() -> AsyncIterator[str]:
        nonlocal user, is_admin, visible_projects
        # Emit initial handshake event so client knows stream is live
        yield format_sse_message(
            {
                "id": "connected",
                "type": "stream.connected",
                "user_id": user.id,
                "timestamp": datetime.now(UTC).isoformat(),
            },
            event_name="connected",
        )

        delivered = 0
        sub_iter = subscribe_events().__aiter__()
        try:
            while True:
                if await request.is_disconnected():
                    break
                try:
                    event: dict[str, Any] = await asyncio.wait_for(
                        sub_iter.__anext__(),
                        timeout=heartbeat_seconds,
                    )
                except TimeoutError:
                    try:
                        async with _get_session_factory()() as hb_db:
                            hb_user = await hb_db.get(User, user.id)
                            if hb_user is None or hb_user.status != UserStatus.ACTIVE:
                                break
                            user = hb_user
                            is_admin = hb_user.org_role == OrgRole.ADMIN
                            if not is_admin:
                                visible_projects = await _resolve_user_visible_project_ids(
                                    hb_db, hb_user
                                )
                                if project_id and project_id not in visible_projects:
                                    break
                    except Exception as err:
                        logger.warning(
                            "Closing event stream after heartbeat permission check failed: %s",
                            type(err).__name__,
                        )
                        break
                    yield f": heartbeat {datetime.now(UTC).isoformat()}\n\n"
                    continue
                except StopAsyncIteration:
                    break

                ev_type = str(event.get("type") or "")
                ev_proj = event.get("project_id")
                ev_seed = event.get("seed_id")

                if _is_user_suspension_event(event, user.id):
                    break

                if ev_type in (
                    "user.updated",
                    str(getattr(ActivityType, "USER_UPDATED", "user.updated")),
                ) and _event_target_user_id(event) == user.id:
                    try:
                        async with _get_session_factory()() as check_db:
                            db_user = await check_db.get(User, user.id)
                            if db_user is None or db_user.status != UserStatus.ACTIVE:
                                break
                            user = db_user
                            is_admin = db_user.org_role == OrgRole.ADMIN
                            visible_projects = (
                                set()
                                if is_admin
                                else await _resolve_user_visible_project_ids(
                                    check_db, db_user
                                )
                            )
                            if not is_admin and project_id and project_id not in visible_projects:
                                break
                    except Exception:
                        break

                # Enforce RBAC visibility (dynamically refresh membership on project/member changes)
                if not is_admin:
                    if ev_type in _VISIBILITY_MUTATING_EVENT_TYPES:
                        try:
                            async with _get_session_factory()() as refresh_session:
                                visible_projects = await _resolve_user_visible_project_ids(
                                    refresh_session, user
                                )
                        except Exception as err:
                            # Close the stream rather than filter by stale permissions; clients reconnect.
                            logger.warning(
                                "Closing event stream after visibility refresh failed: %s",
                                type(err).__name__,
                            )
                            break
                        if project_id and project_id not in visible_projects:
                            break
                    if ev_type in _ORG_ADMIN_ONLY_EVENT_TYPES:
                        continue
                    if (
                        ev_type == str(ActivityType.SETTINGS_UPDATED)
                        and not ev_proj
                    ):
                        continue
                    if not ev_proj or ev_proj not in visible_projects:
                        continue

                # Optional client-side scope filters
                if project_id and ev_proj != project_id:
                    continue
                if seed_id and ev_seed != seed_id:
                    continue

                yield format_sse_message(event, event_name="gitseed_event")
                delivered += 1
                if max_events is not None and delivered >= max_events:
                    break
        finally:
            await sub_iter.aclose()  # type: ignore[attr-defined]

    return StreamingResponse(
        _event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )

