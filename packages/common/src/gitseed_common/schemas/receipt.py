from typing import Any, Literal

from pydantic import BaseModel, Field


class ReceiptPublicKeyResponse(BaseModel):
    key_id: str
    algorithm: Literal["Ed25519"] = "Ed25519"
    public_key_pem: str
    previous_public_keys: list[dict[str, str]] = Field(default_factory=list)


class GovernanceReceiptSeedInfo(BaseModel):
    id: str
    number: int
    title: str
    project_id: str
    project_slug: str
    status: str
    stage: str
    branch_name: str | None = None
    pr_url: str | None = None


class GovernanceReceiptStagePolicyInfo(BaseModel):
    stage: str
    enabled: bool = True
    requires_approval: bool = True
    min_approvers: int = 1
    min_approver_role: str = "developer"
    prevent_self_approval: bool = False


class GovernanceReceiptPolicyInfo(BaseModel):
    name: str | None = None
    autonomy: str
    min_approver_role: str
    prevent_self_approval: bool
    blocked_paths: list[str] = Field(default_factory=list)
    stages: list[GovernanceReceiptStagePolicyInfo] | None = None


class GovernanceReceiptRunItem(BaseModel):
    id: str
    stage: str
    runtime: str
    model: str
    status: str
    cost_usd: str
    cost_enforcement: Literal["enforced", "estimated", "unpriced"] = "enforced"
    input_tokens: int = 0
    output_tokens: int = 0
    started_at: str | None = None
    completed_at: str | None = None
    trusted: dict[str, Any] | None = None


class GovernanceReceiptApprovalItem(BaseModel):
    id: str
    stage: str
    status: str
    approver_user_id: str | None = None
    approver_name: str | None = None
    authenticated_with: Literal["web_session", "access_token"] | None = None
    comment: str | None = None
    decided_at: str | None = None
    commit_heads: dict[str, str] = Field(default_factory=dict)


class GovernanceReceiptStageSkipItem(BaseModel):
    """A manual `advance_seed` transition recorded separately from stage approvals."""

    from_stage: str
    to_stage: str
    skipped_stages: list[str] = Field(default_factory=list)
    fast_track: bool = False
    actor_user_id: str | None = None
    actor_name: str | None = None
    authenticated_with: Literal["web_session", "access_token"] | None = None
    occurred_at: str | None = None


class GovernanceReceiptTaskItem(BaseModel):
    id: str
    title: str
    status: str
    order_index: int = 0


class GovernanceReceiptArtifactsInfo(BaseModel):
    specification_sha256: str | None = None
    acceptance_criteria_sha256: str | None = None
    plan_sha256: str | None = None
    task_count: int = 0
    tasks: list[GovernanceReceiptTaskItem] = Field(default_factory=list)


class GovernanceReceiptReviewedCommit(BaseModel):
    """A commit that passed Review and may be merged into `base_branch`."""

    repository: str
    commit_sha: str
    base_branch: str


class GovernanceReceiptMergeInfo(BaseModel):
    merge_commit_sha: str | None = None
    commit_heads: dict[str, str] = Field(default_factory=dict)
    source: str
    merged_at: str | None = None


class GovernanceReceiptSessionPushItem(BaseModel):
    commit_sha: str | None = None
    changed_files: int = 0
    pushed_by: str | None = None
    pushed_at: str | None = None


class GovernanceReceiptPayload(BaseModel):
    schema_version: Literal["gitseed.receipt.v1"] = "gitseed.receipt.v1"
    seed: GovernanceReceiptSeedInfo
    policy: GovernanceReceiptPolicyInfo
    artifacts: GovernanceReceiptArtifactsInfo | None = None
    runs: list[GovernanceReceiptRunItem] = Field(default_factory=list)
    approvals: list[GovernanceReceiptApprovalItem] = Field(default_factory=list)
    gate_skips: list[GovernanceReceiptStageSkipItem] | None = None
    # None in receipts made before 0.1.4
    reviewed_commits: list[GovernanceReceiptReviewedCommit] | None = None
    merge: GovernanceReceiptMergeInfo | None = None
    session_pushes: list[GovernanceReceiptSessionPushItem] = Field(default_factory=list)
    generated_at: str


class GovernanceReceiptEnvelopeResponse(BaseModel):
    receipt: dict[str, Any]
    canonical_json: str | None = None
    signature: str
    algorithm: Literal["Ed25519"] = "Ed25519"
    key_id: str
    public_key_pem: str
    markdown: str | None = None
