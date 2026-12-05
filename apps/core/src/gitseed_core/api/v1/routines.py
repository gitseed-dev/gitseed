from fastapi import APIRouter, Query, status
from gitseed_common.enums import RoutineOutcome, RoutineRunStatus
from gitseed_common.schemas.routine import (
    CreateRoutineRequest,
    PreviewScheduleRequest,
    PreviewScheduleResponse,
    PromoteRoutineSeedRequest,
    RoutineResponse,
    RoutineRunLogsResponse,
    RoutineRunResponse,
    TriggerRoutineRunRequest,
    UpdateRoutineRequest,
)
from gitseed_common.schemas.seed import SeedResponse

from gitseed_core.api.deps import CurrentUser, DBSession
from gitseed_core.services import routines as routines_service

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
    session: DBSession,
    current_user: CurrentUser,
    body: TriggerRoutineRunRequest | None = None,
) -> RoutineRunResponse:
    rr = await routines_service.trigger_routine_run(
        session,
        current_user,
        routine_id,
        inputs=body.inputs if body is not None else None,
        ref_override=body.ref_override if body is not None else None,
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

