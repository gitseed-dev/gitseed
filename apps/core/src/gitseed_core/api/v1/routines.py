from fastapi import APIRouter, Query, Request, status
from fastapi.responses import FileResponse
from gitseed_common.enums import RoutineOutcome, RoutineRunStatus, RoutineTrigger
from gitseed_common.schemas.receipt import GovernanceReceiptEnvelopeResponse
from gitseed_common.schemas.routine import (
    AcknowledgeRoutineRunRequest,
    CreateRoutineRequest,
    PreviewScheduleRequest,
    PreviewScheduleResponse,
    PromoteRoutineSeedRequest,
    RoutineArtifactItem,
    RoutineResponse,
    RoutineRunLogsResponse,
    RoutineRunResponse,
    TriggerRoutineRunRequest,
    UpdateRoutineFindingStateRequest,
    UpdateRoutineRequest,
)
from gitseed_common.schemas.seed import SeedResponse

from gitseed_core.api.deps import CurrentUser, DBSession
from gitseed_core.services import routines as routines_service
from gitseed_core.services.receipts import (
    build_routine_run_governance_receipt,
    format_routine_receipt_markdown,
)

router = APIRouter(tags=["routines"])


@router.post("/routines/preview-schedule", response_model=PreviewScheduleResponse)
async def preview_routine_schedule(
    body: PreviewScheduleRequest,
) -> PreviewScheduleResponse:
    return routines_service.preview_schedule(
        body.schedule_cron,
        body.timezone,
        count=body.count,
    )


@router.get("/routines", response_model=list[RoutineResponse])
async def list_routines(
    session: DBSession,
    current_user: CurrentUser,
    project_id: str | None = Query(default=None),
    enabled: bool | None = Query(default=None),
    needs_attention: bool = Query(default=False),
    include_archived: bool = Query(default=False),
    limit: int = Query(default=200, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
) -> list[RoutineResponse]:
    rows = await routines_service.list_routines(
        session,
        current_user,
        project_id=project_id,
        enabled=enabled,
        needs_attention=needs_attention,
        include_archived=include_archived,
        limit=limit,
        offset=offset,
    )
    return await routines_service.enrich_routine_responses(session, rows)


@router.post(
    "/routines",
    response_model=RoutineResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_routine(
    body: CreateRoutineRequest,
    session: DBSession,
    current_user: CurrentUser,
) -> RoutineResponse:
    routine = await routines_service.create_routine(session, current_user, body)
    enriched = await routines_service.enrich_routine_responses(session, [routine])
    return enriched[0]


@router.get("/routines/{routine_id}", response_model=RoutineResponse)
async def get_routine(
    routine_id: str,
    session: DBSession,
    current_user: CurrentUser,
) -> RoutineResponse:
    routine = await routines_service.get_routine(session, current_user, routine_id)
    enriched = await routines_service.enrich_routine_responses(session, [routine])
    return enriched[0]


@router.patch("/routines/{routine_id}", response_model=RoutineResponse)
async def update_routine(
    routine_id: str,
    body: UpdateRoutineRequest,
    session: DBSession,
    current_user: CurrentUser,
) -> RoutineResponse:
    routine = await routines_service.update_routine(
        session, current_user, routine_id, body
    )
    enriched = await routines_service.enrich_routine_responses(session, [routine])
    return enriched[0]


@router.delete("/routines/{routine_id}", response_model=RoutineResponse)
async def archive_routine(
    routine_id: str,
    session: DBSession,
    current_user: CurrentUser,
) -> RoutineResponse:
    routine = await routines_service.archive_routine(session, current_user, routine_id)
    enriched = await routines_service.enrich_routine_responses(session, [routine])
    return enriched[0]


@router.post("/routines/{routine_id}/restore", response_model=RoutineResponse)
async def restore_routine(
    routine_id: str,
    session: DBSession,
    current_user: CurrentUser,
) -> RoutineResponse:
    routine = await routines_service.restore_routine(session, current_user, routine_id)
    enriched = await routines_service.enrich_routine_responses(session, [routine])
    return enriched[0]


@router.post(
    "/routines/{routine_id}/run",
    response_model=RoutineRunResponse,
    status_code=status.HTTP_201_CREATED,
)
async def trigger_routine_now(
    routine_id: str,
    request: Request,
    session: DBSession,
    current_user: CurrentUser,
    body: TriggerRoutineRunRequest | None = None,
) -> RoutineRunResponse:
    auth_hdr = (request.headers.get("authorization") or "").strip()
    trigger = (
        RoutineTrigger.API
        if auth_hdr.lower().startswith("bearer ")
        else RoutineTrigger.MANUAL
    )
    rr = await routines_service.trigger_routine_run(
        session,
        current_user,
        routine_id,
        inputs=body.inputs if body is not None else None,
        ref_override=body.ref_override if body is not None else None,
        trigger=trigger,
    )
    return RoutineRunResponse.model_validate(rr)


@router.get("/routines/{routine_id}/runs", response_model=list[RoutineRunResponse])
async def list_runs_for_routine(
    routine_id: str,
    session: DBSession,
    current_user: CurrentUser,
    status_filter: RoutineRunStatus | None = Query(default=None, alias="status"),
    outcome: RoutineOutcome | None = Query(default=None),
    active_only: bool = Query(default=False),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
) -> list[RoutineRunResponse]:
    rows = await routines_service.list_routine_runs(
        session,
        current_user,
        routine_id_or_slug=routine_id,
        status=status_filter,
        outcome=outcome,
        active_only=active_only,
        limit=limit,
        offset=offset,
    )
    return [RoutineRunResponse.model_validate(r) for r in rows]


@router.get("/routine-runs", response_model=list[RoutineRunResponse])
async def list_all_routine_runs(
    session: DBSession,
    current_user: CurrentUser,
    project_id: str | None = Query(default=None),
    routine_id: str | None = Query(default=None),
    status_filter: RoutineRunStatus | None = Query(default=None, alias="status"),
    outcome: RoutineOutcome | None = Query(default=None),
    active_only: bool = Query(default=False),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
) -> list[RoutineRunResponse]:
    rows = await routines_service.list_routine_runs(
        session,
        current_user,
        routine_id_or_slug=routine_id,
        project_id=project_id,
        status=status_filter,
        outcome=outcome,
        active_only=active_only,
        limit=limit,
        offset=offset,
    )
    return [RoutineRunResponse.model_validate(r) for r in rows]


@router.get("/routine-runs/{run_id}", response_model=RoutineRunResponse)
async def get_routine_run(
    run_id: str,
    session: DBSession,
    current_user: CurrentUser,
) -> RoutineRunResponse:
    rr = await routines_service.get_routine_run(session, current_user, run_id)
    return RoutineRunResponse.model_validate(rr)


@router.get("/routine-runs/{run_id}/logs", response_model=RoutineRunLogsResponse)
async def get_routine_run_logs(
    run_id: str,
    session: DBSession,
    current_user: CurrentUser,
    tail: int = Query(default=4000, ge=50, le=20000),
) -> RoutineRunLogsResponse:
    return await routines_service.get_routine_run_logs(
        session, current_user, run_id, tail=tail
    )


@router.post("/routine-runs/{run_id}/cancel", response_model=RoutineRunResponse)
async def cancel_routine_run(
    run_id: str,
    session: DBSession,
    current_user: CurrentUser,
) -> RoutineRunResponse:
    rr = await routines_service.cancel_routine_run(session, current_user, run_id)
    return RoutineRunResponse.model_validate(rr)


@router.post(
    "/routine-runs/{run_id}/promote-seed",
    response_model=SeedResponse,
    status_code=status.HTTP_201_CREATED,
)
async def promote_routine_run_seed(
    run_id: str,
    body: PromoteRoutineSeedRequest,
    session: DBSession,
    current_user: CurrentUser,
) -> SeedResponse:
    seed = await routines_service.promote_seed_from_routine_run(
        session, current_user, run_id, body
    )
    return SeedResponse.model_validate(seed)


@router.patch(
    "/routine-runs/{run_id}/findings/{finding_index}",
    response_model=RoutineRunResponse,
)
async def update_routine_run_finding_state(
    run_id: str,
    finding_index: int,
    body: UpdateRoutineFindingStateRequest,
    session: DBSession,
    current_user: CurrentUser,
) -> RoutineRunResponse:
    rr = await routines_service.set_routine_finding_ignored(
        session,
        current_user,
        run_id,
        finding_index,
        ignored=body.ignored,
    )
    return RoutineRunResponse.model_validate(rr)


@router.post(
    "/routine-runs/{run_id}/acknowledge",
    response_model=RoutineRunResponse,
)
async def acknowledge_routine_run(
    run_id: str,
    session: DBSession,
    current_user: CurrentUser,
    body: AcknowledgeRoutineRunRequest | None = None,
) -> RoutineRunResponse:
    rr = await routines_service.acknowledge_routine_run_findings(
        session,
        current_user,
        run_id,
        acknowledged=body.acknowledged if body is not None else True,
        ignore_remaining=body.ignore_remaining if body is not None else False,
    )
    return RoutineRunResponse.model_validate(rr)


@router.get(
    "/routine-runs/{run_id}/receipt",
    response_model=GovernanceReceiptEnvelopeResponse,
)
async def get_routine_run_receipt(
    run_id: str,
    session: DBSession,
    current_user: CurrentUser,
) -> GovernanceReceiptEnvelopeResponse:
    """Build and sign a canonical Ed25519 governance receipt for a RoutineRun."""
    rr = await routines_service.get_routine_run(session, current_user, run_id)
    envelope = await build_routine_run_governance_receipt(session, rr.id)
    markdown = format_routine_receipt_markdown(envelope)
    return GovernanceReceiptEnvelopeResponse.model_validate(
        {
            **envelope,
            "markdown": markdown,
        }
    )


@router.get(
    "/routine-runs/{run_id}/artifacts",
    response_model=list[RoutineArtifactItem],
)
async def list_routine_run_artifacts(
    run_id: str,
    session: DBSession,
    current_user: CurrentUser,
) -> list[RoutineArtifactItem]:
    items = await routines_service.list_routine_run_artifacts(
        session, current_user, run_id
    )
    return [RoutineArtifactItem.model_validate(item) for item in items]


@router.get("/routine-runs/{run_id}/artifacts/{artifact_path:path}")
async def download_routine_run_artifact(
    run_id: str,
    artifact_path: str,
    session: DBSession,
    current_user: CurrentUser,
) -> FileResponse:
    file_path, filename, _ = await routines_service.resolve_routine_run_artifact_path(
        session,
        current_user,
        run_id,
        artifact_path,
    )
    return FileResponse(
        path=str(file_path),
        filename=filename,
        media_type="application/octet-stream",
        headers={
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "sandbox; default-src 'none'",
        },
    )

