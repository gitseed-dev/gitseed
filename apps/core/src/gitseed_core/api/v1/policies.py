from fastapi import APIRouter, Query, Response, status
from gitseed_common.enums import SeedStage
from gitseed_common.schemas.policy import (
    CreatePolicyDefinitionRequest,
    PolicyDefinitionResponse,
    StagePolicyResponse,
    UpdateOrgPolicyRequest,
    UpdatePolicyDefinitionRequest,
    UpdateProjectPolicyRequest,
)

from gitseed_core.api.deps import AdminUser, CurrentUser, DBSession
from gitseed_core.services import policies as policies_service

router = APIRouter(prefix="/policies", tags=["Policies"])


@router.get("/definitions", response_model=list[PolicyDefinitionResponse])
async def list_policy_definitions(
    _current_user: CurrentUser,
    session: DBSession,
    include_archived: bool = False,
) -> list[PolicyDefinitionResponse]:
    """List all named top-level Policies and their 5 stage configurations."""
    items = await policies_service.list_policy_definitions(
        session, include_archived=include_archived
    )
    return [PolicyDefinitionResponse.model_validate(item) for item in items]


@router.post(
    "/definitions",
    response_model=PolicyDefinitionResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_policy_definition(
    payload: CreatePolicyDefinitionRequest,
    admin: AdminUser,
    session: DBSession,
) -> PolicyDefinitionResponse:
    """Create a new named Policy (admin only)."""
    item = await policies_service.create_policy_definition(
        session,
        admin,
        name=payload.name,
        slug=payload.slug,
        description=payload.description,
        is_org_default=payload.is_org_default,
        clone_from_policy_id=payload.clone_from_policy_id,
        stage_agents=payload.stage_agents,
    )
    return PolicyDefinitionResponse.model_validate(item)


@router.get("/definitions/{policy_id}", response_model=PolicyDefinitionResponse)
async def get_policy_definition(
    policy_id: str,
    _current_user: CurrentUser,
    session: DBSession,
) -> PolicyDefinitionResponse:
    """Retrieve a single named Policy by ID or slug."""
    item = await policies_service.get_policy_definition_detail(session, policy_id)
    return PolicyDefinitionResponse.model_validate(item)


@router.patch("/definitions/{policy_id}", response_model=PolicyDefinitionResponse)
async def update_policy_definition(
    policy_id: str,
    payload: UpdatePolicyDefinitionRequest,
    admin: AdminUser,
    session: DBSession,
) -> PolicyDefinitionResponse:
    """Update a named Policy's metadata or set it as the organization default (admin only)."""
    item = await policies_service.update_policy_definition(
        session,
        admin,
        policy_id,
        name=payload.name,
        slug=payload.slug,
        description=payload.description,
        is_org_default=payload.is_org_default,
    )
    return PolicyDefinitionResponse.model_validate(item)


@router.delete("/definitions/{policy_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_policy_definition(
    policy_id: str,
    admin: AdminUser,
    session: DBSession,
) -> Response:
    """Delete a non-default named Policy (admin only)."""
    await policies_service.delete_policy_definition(session, admin, policy_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.patch(
    "/definitions/{policy_id}/stages/{stage}",
    response_model=StagePolicyResponse,
)
async def update_policy_definition_stage(
    policy_id: str,
    stage: SeedStage,
    payload: UpdateOrgPolicyRequest,
    admin: AdminUser,
    session: DBSession,
) -> StagePolicyResponse:
    """Update one stage rule inside a specific named Policy (admin only)."""
    policy = await policies_service.update_org_policy(
        session,
        admin,
        stage,
        policy_id=policy_id,
        enabled=payload.enabled,
        agent_id=payload.agent_id,
        requires_approval=payload.requires_approval,
        min_approvers=payload.min_approvers,
        min_approver_role=payload.min_approver_role,
        allow_auto_approve=payload.allow_auto_approve,
        allow_self_approval=payload.allow_self_approval,
        allow_second_opinions=payload.allow_second_opinions,
        max_attempts=payload.max_attempts,
        timeout_minutes=payload.timeout_minutes,
        min_acceptance_criteria=payload.min_acceptance_criteria,
        max_acceptance_criteria=payload.max_acceptance_criteria,
        max_tasks=payload.max_tasks,
        instructions=payload.instructions,
        fields_set=payload.model_fields_set,
    )
    return StagePolicyResponse.model_validate(policy)


@router.get("", response_model=list[StagePolicyResponse])
async def list_org_policies(
    _current_user: CurrentUser,
    session: DBSession,
    policy_id: str | None = Query(default=None),
) -> list[StagePolicyResponse]:
    """List the 5 stage policies for a named Policy (defaults to the Org Default Policy)."""
    policies = await policies_service.list_org_policies(session, policy_id=policy_id)
    return [StagePolicyResponse.model_validate(p) for p in policies]


@router.patch("/{stage}", response_model=StagePolicyResponse)
async def update_org_policy(
    stage: SeedStage,
    payload: UpdateOrgPolicyRequest,
    admin: AdminUser,
    session: DBSession,
    policy_id: str | None = Query(default=None),
) -> StagePolicyResponse:
    """Update the stage policy for a stage (defaults to the Org Default Policy)."""
    policy = await policies_service.update_org_policy(
        session,
        admin,
        stage,
        policy_id=policy_id,
        enabled=payload.enabled,
        agent_id=payload.agent_id,
        requires_approval=payload.requires_approval,
        min_approvers=payload.min_approvers,
        min_approver_role=payload.min_approver_role,
        allow_auto_approve=payload.allow_auto_approve,
        allow_self_approval=payload.allow_self_approval,
        allow_second_opinions=payload.allow_second_opinions,
        max_attempts=payload.max_attempts,
        timeout_minutes=payload.timeout_minutes,
        min_acceptance_criteria=payload.min_acceptance_criteria,
        max_acceptance_criteria=payload.max_acceptance_criteria,
        max_tasks=payload.max_tasks,
        instructions=payload.instructions,
        fields_set=payload.model_fields_set,
    )
    return StagePolicyResponse.model_validate(policy)


@router.get(
    "/projects/{project_id}",
    response_model=list[StagePolicyResponse],
)
async def list_project_policies(
    project_id: str,
    current_user: CurrentUser,
    session: DBSession,
    policy_id: str | None = Query(default=None),
) -> list[StagePolicyResponse]:
    """List effective stage policies for a project along with which fields are overridden."""
    policies = await policies_service.list_project_policies(
        session, current_user, project_id, policy_id=policy_id
    )
    return [StagePolicyResponse.model_validate(p) for p in policies]


@router.patch(
    "/projects/{project_id}/{stage}",
    response_model=StagePolicyResponse,
)
async def update_project_policy(
    project_id: str,
    stage: SeedStage,
    payload: UpdateProjectPolicyRequest,
    current_user: CurrentUser,
    session: DBSession,
    policy_id: str | None = Query(default=None),
) -> StagePolicyResponse:
    """Set or clear (via explicit null) project-level policy overrides for a stage."""
    policy = await policies_service.update_project_policy(
        session,
        current_user,
        project_id,
        stage,
        policy_id=policy_id,
        enabled=payload.enabled,
        agent_id=payload.agent_id,
        requires_approval=payload.requires_approval,
        min_approvers=payload.min_approvers,
        min_approver_role=payload.min_approver_role,
        allow_auto_approve=payload.allow_auto_approve,
        allow_self_approval=payload.allow_self_approval,
        allow_second_opinions=payload.allow_second_opinions,
        max_attempts=payload.max_attempts,
        timeout_minutes=payload.timeout_minutes,
        min_acceptance_criteria=payload.min_acceptance_criteria,
        max_acceptance_criteria=payload.max_acceptance_criteria,
        max_tasks=payload.max_tasks,
        instructions=payload.instructions,
        fields_set=payload.model_fields_set,
    )
    return StagePolicyResponse.model_validate(policy)


@router.delete(
    "/projects/{project_id}/{stage}",
    response_model=StagePolicyResponse,
)
async def reset_project_policy(
    project_id: str,
    stage: SeedStage,
    current_user: CurrentUser,
    session: DBSession,
    policy_id: str | None = Query(default=None),
) -> StagePolicyResponse:
    """Reset a project's stage policy to inherit all defaults from the named Policy."""
    policy = await policies_service.reset_project_policy(
        session, current_user, project_id, stage, policy_id=policy_id
    )
    return StagePolicyResponse.model_validate(policy)
