from datetime import datetime
from typing import Literal

from fastapi import APIRouter, status
from gitseed_common.schemas.seed import SeedResponse
from pydantic import BaseModel

from gitseed_core.api.deps import CurrentUser, DBSession
from gitseed_core.services import follow_ups as follow_ups_service
from gitseed_core.services import seed_links as links_service

router = APIRouter(prefix="/seeds", tags=["Seed links"])


class SeedLinkCreateRequest(BaseModel):
    target_seed_id: str
    kind: Literal["related", "follow_up"] = "related"


class SeedLinkItemResponse(BaseModel):
    id: str
    seed_id: str
    number: int
    title: str
    status: str
    stage: str
    relation: Literal["related", "follow_up_of", "followed_up_by"]
    created_by: str | None = None
    created_at: datetime | None = None


class FollowUpSuggestionItemResponse(BaseModel):
    index: int
    title: str
    description: str = ""
    rationale: str | None = None
    priority: Literal["low", "medium", "high"] = "medium"
    source_stage: str
    run_id: str
    dismissed: bool = False
    planted_seed_id: str | None = None
    planted_seed_number: int | None = None
    planted_seed_status: str | None = None


class FollowUpSuggestionsResponse(BaseModel):
    items: list[FollowUpSuggestionItemResponse]
    mode: Literal["off", "suggest", "auto_stage", "auto_chain"] = "suggest"
    max_per_seed: int = 2
    max_chain_depth: int = 2
    chain_depth: int = 0


class PlantFollowUpRequest(BaseModel):
    start: bool = False


@router.get("/{seed_id}/links", response_model=list[SeedLinkItemResponse])
async def list_seed_links(
    seed_id: str, current_user: CurrentUser, session: DBSession
) -> list[SeedLinkItemResponse]:
    """Seeds linked to this seed (related or follow-up in either direction)."""
    items = await links_service.list_links(session, current_user, seed_id)
    return [SeedLinkItemResponse(**it) for it in items]


@router.post(
    "/{seed_id}/links",
    response_model=SeedLinkItemResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_seed_link(
    seed_id: str,
    payload: SeedLinkCreateRequest,
    current_user: CurrentUser,
    session: DBSession,
) -> SeedLinkItemResponse:
    """Link `seed_id` to `target_seed_id` in the same project."""
    item = await links_service.add_link(
        session,
        current_user,
        seed_id,
        target_seed_id=payload.target_seed_id,
        kind=payload.kind,
    )
    return SeedLinkItemResponse(**item)


@router.delete("/{seed_id}/links/{link_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_seed_link(
    seed_id: str, link_id: str, current_user: CurrentUser, session: DBSession
) -> None:
    await links_service.delete_link(session, current_user, seed_id, link_id)


@router.get(
    "/{seed_id}/follow-up-suggestions",
    response_model=FollowUpSuggestionsResponse,
)
async def get_seed_follow_up_suggestions(
    seed_id: str, current_user: CurrentUser, session: DBSession
) -> FollowUpSuggestionsResponse:
    """Return agent-suggested follow-up seeds and project follow-up automation state."""
    data = await follow_ups_service.get_seed_follow_up_suggestions(
        session, current_user, seed_id
    )
    return FollowUpSuggestionsResponse(
        items=[FollowUpSuggestionItemResponse(**it) for it in data["items"]],
        mode=data["mode"],
        max_per_seed=data["max_per_seed"],
        max_chain_depth=data["max_chain_depth"],
        chain_depth=data["chain_depth"],
    )


@router.post(
    "/{seed_id}/follow-up-suggestions/{index}/plant",
    response_model=SeedResponse,
    status_code=status.HTTP_201_CREATED,
)
async def plant_seed_follow_up_suggestion(
    seed_id: str,
    index: int,
    current_user: CurrentUser,
    session: DBSession,
    payload: PlantFollowUpRequest | None = None,
) -> SeedResponse:
    """Create a linked follow-up seed from a suggestion (draft or immediately queued)."""
    seed = await follow_ups_service.plant_follow_up_suggestion(
        session,
        current_user,
        seed_id,
        index,
        start=bool(payload.start) if payload is not None else False,
    )
    return SeedResponse.model_validate(seed)


@router.post(
    "/{seed_id}/follow-up-suggestions/{index}/dismiss",
    response_model=FollowUpSuggestionsResponse,
)
async def dismiss_seed_follow_up_suggestion(
    seed_id: str,
    index: int,
    current_user: CurrentUser,
    session: DBSession,
) -> FollowUpSuggestionsResponse:
    """Dismiss a follow-up suggestion on this seed."""
    data = await follow_ups_service.dismiss_follow_up_suggestion(
        session, current_user, seed_id, index
    )
    return FollowUpSuggestionsResponse(
        items=[FollowUpSuggestionItemResponse(**it) for it in data["items"]],
        mode=data["mode"],
        max_per_seed=data["max_per_seed"],
        max_chain_depth=data["max_chain_depth"],
        chain_depth=data["chain_depth"],
    )

