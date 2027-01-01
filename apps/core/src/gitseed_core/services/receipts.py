"""Cryptographically signed governance receipts (`gitseed.receipt.v1`) per Seed / PR."""

from __future__ import annotations

import base64
import hashlib
import json
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from gitseed_common.coerce import as_dict
from gitseed_common.enums import (
    ActivityType,
    ApprovalDecision,
    BackendType,
    SeedStage,
    SeedStatus,
)
from gitseed_common.schemas.receipt import (
    GovernanceReceiptArtifactsInfo,
    GovernanceReceiptReviewedCommit,
    GovernanceReceiptStagePolicyInfo,
    GovernanceReceiptStageSkipItem,
    GovernanceReceiptTaskItem,
)
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select

from gitseed_core.config import settings
from gitseed_core.models.activity import Activity
from gitseed_core.models.approval import Approval
from gitseed_core.models.backend import Backend
from gitseed_core.models.project import Project
from gitseed_core.models.routine import Routine, RoutineRun
from gitseed_core.models.run import Run
from gitseed_core.models.seed import Seed, SeedTask
from gitseed_core.models.user import User
from gitseed_core.services.errors import NotFound
from gitseed_core.services.gateway import resolve_budget_enforcement
from gitseed_core.services.policies import STAGE_ORDER, get_effective_stage_policy
from gitseed_core.services.queries import (
    get_reviewed_commit_heads,
    list_project_repositories,
)

RECEIPT_SCHEMA_VERSION = "gitseed.receipt.v1"
ROUTINE_RECEIPT_SCHEMA_VERSION = "gitseed.routine_receipt.v1"
RECEIPT_ALGORITHM = "Ed25519"
_RECEIPT_HKDF_INFO = b"gitseed-receipt-signing-v1"


def _derive_ed25519_private_key(secret_key: str | None = None) -> Ed25519PrivateKey:
    """Derive a deterministic Ed25519 signing key from `GITSEED_RECEIPT_SIGNING_KEY` or `GITSEED_SECRET_KEY` via HKDF-SHA256."""
    if secret_key is not None:
        raw_secret = secret_key.encode("utf-8")
    else:
        dedicated = str(getattr(settings, "GITSEED_RECEIPT_SIGNING_KEY", "") or "").strip()
        raw_secret = (dedicated or settings.GITSEED_SECRET_KEY).encode("utf-8")
    seed_bytes = HKDF(
        algorithm=hashes.SHA256(),
        length=32,
        salt=None,
        info=_RECEIPT_HKDF_INFO,
    ).derive(raw_secret)
    return Ed25519PrivateKey.from_private_bytes(seed_bytes)


def compute_public_key_id(public_key: Ed25519PublicKey) -> str:
    """Return a 16-hex key identifier derived from SHA-256 of the raw Ed25519 public key bytes."""
    raw_pub = public_key.public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )
    return hashlib.sha256(raw_pub).hexdigest()[:16]


def _public_key_entry_for_secret(secret_key: str) -> dict[str, str]:
    priv = _derive_ed25519_private_key(secret_key)
    pub = priv.public_key()
    pem = pub.public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    ).decode("utf-8")
    return {
        "key_id": compute_public_key_id(pub),
        "algorithm": RECEIPT_ALGORITHM,
        "public_key_pem": pem,
    }


def get_receipt_signing_public_key_info(secret_key: str | None = None) -> dict[str, Any]:
    """Return `{key_id, algorithm: 'Ed25519', public_key_pem, previous_public_keys}` for the active signing key."""
    priv = _derive_ed25519_private_key(secret_key)
    pub = priv.public_key()
    pem = pub.public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    ).decode("utf-8")
    active_key_id = compute_public_key_id(pub)
    previous_keys: list[dict[str, str]] = []
    seen_ids = {active_key_id}
    raw_prev_csv_parts = [
        str(getattr(settings, "GITSEED_RECEIPT_PREVIOUS_SIGNING_KEYS", "") or ""),
        str(getattr(settings, "GITSEED_SECRET_PREVIOUS_KEYS", "") or ""),
    ]
    for raw_prev_csv in raw_prev_csv_parts:
        for raw_prev in raw_prev_csv.split(","):
            candidate = raw_prev.strip()
            if not candidate:
                continue
            entry = _public_key_entry_for_secret(candidate)
            if entry["key_id"] not in seen_ids:
                seen_ids.add(entry["key_id"])
                previous_keys.append(entry)
    return {
        "key_id": active_key_id,
        "algorithm": RECEIPT_ALGORITHM,
        "public_key_pem": pem,
        "previous_public_keys": previous_keys,
    }


def canonicalize_receipt_payload(receipt: dict[str, Any]) -> str:
    """Serialize a governance receipt dict into canonical UTF-8 JSON."""
    return json.dumps(receipt, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def sign_governance_receipt(
    receipt: dict[str, Any],
    *,
    secret_key: str | None = None,
) -> dict[str, Any]:
    """Canonicalize and sign a governance receipt payload with Ed25519."""
    priv = _derive_ed25519_private_key(secret_key)
    pub = priv.public_key()
    pem = pub.public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    ).decode("utf-8")
    key_id = compute_public_key_id(pub)
    canonical_json = canonicalize_receipt_payload(receipt)
    sig_bytes = priv.sign(canonical_json.encode("utf-8"))
    signature = base64.urlsafe_b64encode(sig_bytes).decode("ascii").rstrip("=")
    return {
        "receipt": receipt,
        "canonical_json": canonical_json,
        "signature": signature,
        "algorithm": RECEIPT_ALGORITHM,
        "key_id": key_id,
        "public_key_pem": pem,
    }


class ReceiptVerificationResult(dict[str, Any]):
    """Verification outcome (`{'valid': bool, ...}`) whose boolean truthiness matches `valid`."""

    def __bool__(self) -> bool:
        return bool(self.get("valid", False))

    def __eq__(self, other: object) -> bool:
        if isinstance(other, bool):
            return bool(self) is other
        return super().__eq__(other)


def verify_governance_receipt(
    envelope: dict[str, Any] | str | bytes,
    public_key_pem: str | None = None,
    *,
    trusted_public_keys: list[str] | None = None,
) -> ReceiptVerificationResult:
    """Verify the Ed25519 signature and canonical JSON integrity of a governance receipt envelope.

    Requires an explicit trusted `public_key_pem` (or `trusted_public_keys`); never trusts an
    unverified `public_key_pem` embedded inside `envelope`.
    """
    candidate_pems: list[str] = []
    if isinstance(public_key_pem, str) and public_key_pem.strip():
        candidate_pems.append(public_key_pem.strip())
    if trusted_public_keys:
        for item in trusted_public_keys:
            if isinstance(item, str) and item.strip() and item.strip() not in candidate_pems:
                candidate_pems.append(item.strip())
    if not candidate_pems:
        return ReceiptVerificationResult(
            {
                "valid": False,
                "error": "Trusted public key is required to verify governance receipt",
            }
        )

    try:
        if isinstance(envelope, str | bytes):
            parsed = json.loads(
                envelope.decode("utf-8") if isinstance(envelope, bytes) else envelope
            )
            if not isinstance(parsed, dict):
                return ReceiptVerificationResult(
                    {"valid": False, "error": "Receipt envelope must be a JSON object"}
                )
            env = parsed
        elif isinstance(envelope, dict):
            env = envelope
        else:
            return ReceiptVerificationResult(
                {"valid": False, "error": "Receipt envelope must be a JSON object"}
            )

        alg = str(env.get("algorithm") or RECEIPT_ALGORITHM).strip()
        if alg != RECEIPT_ALGORITHM:
            return ReceiptVerificationResult(
                {"valid": False, "error": f"Unsupported receipt signature algorithm '{alg}'"}
            )

        receipt_obj = env.get("receipt")
        canonical_str = env.get("canonical_json")
        if isinstance(receipt_obj, dict):
            computed_canonical = canonicalize_receipt_payload(receipt_obj)
            if isinstance(canonical_str, str) and canonical_str != computed_canonical:
                return ReceiptVerificationResult(
                    {
                        "valid": False,
                        "error": "Tamper detected: canonical_json does not match receipt payload",
                    }
                )
            payload_bytes = computed_canonical.encode("utf-8")
        elif isinstance(canonical_str, str) and canonical_str:
            payload_bytes = canonical_str.encode("utf-8")
        else:
            return ReceiptVerificationResult(
                {"valid": False, "error": "Missing receipt payload in envelope"}
            )

        raw_sig = str(env.get("signature") or "").strip()
        if not raw_sig:
            return ReceiptVerificationResult(
                {"valid": False, "error": "Missing signature in receipt envelope"}
            )
        padded_sig = raw_sig + "=" * (-len(raw_sig) % 4)
        sig_bytes = base64.urlsafe_b64decode(padded_sig.encode("ascii"))
        env_key_id = str(env.get("key_id") or "").strip()

        last_err = "Ed25519 signature verification failed"
        for pem_candidate in candidate_pems:
            try:
                loaded_key = serialization.load_pem_public_key(
                    pem_candidate.encode("utf-8")
                )
                if not isinstance(loaded_key, Ed25519PublicKey):
                    last_err = "Provided public key is not an Ed25519 public key"
                    continue
                expected_key_id = compute_public_key_id(loaded_key)
                if env_key_id and env_key_id != expected_key_id:
                    last_err = "Receipt key_id does not match trusted Ed25519 public key"
                    continue
                loaded_key.verify(sig_bytes, payload_bytes)
                return ReceiptVerificationResult(
                    {"valid": True, "key_id": expected_key_id}
                )
            except (InvalidSignature, ValueError, TypeError):
                last_err = "Ed25519 signature verification failed"
                continue
        return ReceiptVerificationResult({"valid": False, "error": last_err})
    except (InvalidSignature, ValueError, TypeError, KeyError) as exc:
        return ReceiptVerificationResult(
            {"valid": False, "error": f"Invalid receipt signature or format: {exc}"}
        )
    except Exception as exc:
        return ReceiptVerificationResult(
            {"valid": False, "error": f"Receipt verification failed: {exc}"}
        )


def _enum_str(val: Any, default: str = "") -> str:
    if val is None:
        return default
    return str(val.value if hasattr(val, "value") else val)


def _iso_or_none(val: Any) -> str | None:
    if val is None:
        return None
    if hasattr(val, "isoformat"):
        return str(val.isoformat())
    return str(val)


def _extract_run_trusted(run: Any) -> dict[str, Any] | None:
    out = getattr(run, "output", None)
    if not isinstance(out, dict):
        return None
    raw_trusted = out.get("trusted")
    if not isinstance(raw_trusted, dict):
        return None
    return {
        "commit_sha": raw_trusted.get("commit_sha"),
        "branch": raw_trusted.get("branch"),
        "pushed": bool(raw_trusted.get("pushed", False)),
        "base_heads": dict(raw_trusted.get("base_heads") or {})
        if isinstance(raw_trusted.get("base_heads"), dict)
        else {},
        "blocked_paths_violations": list(
            raw_trusted.get("blocked_paths_violations") or []
        ),
        "secret_scan_findings": list(raw_trusted.get("secret_scan_findings") or []),
        "diff_stats": raw_trusted.get("diff_stats"),
        "verification": raw_trusted.get("verification"),
    }


async def _load_inference_backends(
    session: AsyncSession,
) -> dict[str, Backend]:
    """Return all inference backends (including disabled ones) keyed by id."""
    res = await session.execute(
        select(Backend)
        .where(Backend.type == BackendType.INFERENCE)
        .order_by(col(Backend.created_at).asc())
    )
    return {str(b.id): b for b in res.scalars().all()}


def _resolve_receipt_cost_enforcement(
    run: Run | RoutineRun,
    backends_by_id: dict[str, Backend],
) -> str:
    """Resolve cost_enforcement for a receipt without falling back to an unrelated backend.

    Prefers the value saved on the run, then looks up the run's own backend (even if disabled),
    and otherwise labels it `"estimated"` rather than `"enforced"`.
    """
    out_dict = as_dict(getattr(run, "output", None))
    raw_enf = str(
        out_dict.get("cost_enforcement")
        or out_dict.get("budget_enforcement")
        or out_dict.get("enforcement")
        or ""
    ).strip().lower()
    if raw_enf in ("enforced", "estimated", "unpriced"):
        return raw_enf
    if str(out_dict.get("auth_mode") or "").strip().lower() == "cli_oauth":
        return "estimated"
    backend_id = str(out_dict.get("models_backend_id") or "").strip()
    run_backend = backends_by_id.get(backend_id) if backend_id else None
    if run_backend is None:
        return "estimated"
    enf_mode, _ = resolve_budget_enforcement(run_backend, run)
    return enf_mode


async def _resolve_user_display_name(
    session: AsyncSession,
    user_id: str | None,
    *,
    explicit_name: str | None = None,
) -> str | None:
    """Resolve a human display name without ever exposing email addresses on PR receipts."""
    if explicit_name:
        return str(explicit_name)
    if not user_id:
        return None
    u = await session.get(User, user_id)
    if u is not None:
        display = (u.preferred_name or "").strip() or (u.name or "").strip()
        if display:
            return display
    return str(user_id)


async def _load_seed_activity_provenance(
    session: AsyncSession, seed_id: str
) -> tuple[dict[str, Any] | None, list[dict[str, Any]], list[dict[str, Any]]]:
    """Return merge info, live-session pushes, and manual `advance_seed` gate skips."""
    events = (
        await session.execute(
            select(Activity)
            .where(
                Activity.seed_id == seed_id,
                col(Activity.type).in_([ActivityType.STAGE_CHANGED, ActivityType.SEED_MERGED]),
            )
            .order_by(col(Activity.id).asc())
        )
    ).scalars().all()
    merge_info: dict[str, Any] | None = None
    session_pushes: list[dict[str, Any]] = []
    gate_skips: list[dict[str, Any]] = []
    for ev in events:
        data = as_dict(ev.data)
        if ev.type == ActivityType.SEED_MERGED:
            merge_info = {
                "merge_commit_sha": data.get("merge_commit_sha"),
                "commit_heads": as_dict(data.get("commit_heads")),
                "source": str(data.get("source") or "gitseed"),
                "merged_at": _iso_or_none(ev.occurred_at),
            }
        elif ev.type == ActivityType.STAGE_CHANGED and data.get("reason") == "code_edited":
            session_pushes.append(
                {
                    "commit_sha": data.get("commit_sha"),
                    "changed_files": int(data.get("changed_files") or 0),
                    "pushed_by": ev.actor_id,
                    "pushed_at": _iso_or_none(ev.occurred_at),
                }
            )
        elif ev.type == ActivityType.STAGE_CHANGED and (
            data.get("reason") == "manual_advance" or data.get("fast_track") is True
        ):
            raw_skipped = data.get("skipped_stages")
            skipped = (
                [str(s).strip() for s in raw_skipped if str(s).strip()]
                if isinstance(raw_skipped, list)
                else []
            )
            raw_auth = data.get("authenticated_with")
            auth_with = (
                raw_auth if raw_auth in ("web_session", "access_token") else None
            )
            actor_uid = str(ev.actor_id) if ev.actor_id else None
            actor_name = await _resolve_user_display_name(session, actor_uid)
            gate_skips.append(
                GovernanceReceiptStageSkipItem(
                    from_stage=str(data.get("from") or ""),
                    to_stage=str(data.get("to") or ""),
                    skipped_stages=skipped,
                    fast_track=bool(data.get("fast_track", False)),
                    actor_user_id=actor_uid,
                    actor_name=actor_name,
                    authenticated_with=auth_with,
                    occurred_at=_iso_or_none(ev.occurred_at),
                ).model_dump()
            )
    return merge_info, session_pushes, gate_skips


async def _list_reviewed_commits(
    session: AsyncSession,
    seed: Seed,
    *,
    review_enabled: bool = True,
) -> list[dict[str, Any]]:
    """Return the commits that passed Review, with the branch each may be merged into.

    Empty until the seed reaches Merge, and again once it is closed or sent back.
    """
    if seed.stage != SeedStage.MERGE or seed.status == SeedStatus.CLOSED:
        return []
    heads = await get_reviewed_commit_heads(
        session, seed, review_enabled=review_enabled
    )
    return [
        GovernanceReceiptReviewedCommit(
            repository=repo.full_name,
            commit_sha=heads[repo.full_name],
            base_branch=repo.default_branch or "main",
        ).model_dump()
        for repo in await list_project_repositories(session, seed.project_id)
        if heads.get(repo.full_name)
    ]


async def build_seed_governance_receipt(
    session: AsyncSession,
    seed_id: str,
) -> dict[str, Any]:
    """Build and sign a canonical `gitseed.receipt.v1` governance receipt for a Seed."""
    seed = await session.get(Seed, seed_id)
    if seed is None:
        raise NotFound("Seed not found")

    project = await session.get(Project, seed.project_id)

    project_slug = str(getattr(project, "slug", None) or "project")

    runs_res = await session.execute(
        select(Run)
        .where(Run.seed_id == seed.id)
        .order_by(col(Run.created_at).asc(), col(Run.id).asc())
    )
    run_rows = list(runs_res.scalars().all())

    approvals_res = await session.execute(
        select(Approval)
        .where(Approval.seed_id == seed.id)
        .order_by(col(Approval.created_at).asc(), col(Approval.id).asc())
    )
    approval_rows = list(approvals_res.scalars().all())

    # A signed receipt must never attest to fallback values, so lookup errors propagate.
    live_policies = {
        st: await get_effective_stage_policy(
            session, seed.project_id, st, policy_id=seed.policy_id
        )
        for st in STAGE_ORDER
    }

    backends_by_id = await _load_inference_backends(session)

    task_res = await session.execute(
        select(SeedTask)
        .where(SeedTask.seed_id == seed.id)
        .order_by(col(SeedTask.position).asc(), col(SeedTask.id).asc())
    )
    task_items = [
        GovernanceReceiptTaskItem(
            id=str(t.id),
            title=str(t.title),
            status=_enum_str(t.status, "pending"),
            order_index=t.position,
        )
        for t in sorted(task_res.scalars().all(), key=lambda t: (t.position, t.id))
    ]

    raw_spec = getattr(seed, "specification", None)
    spec_sha = (
        hashlib.sha256(raw_spec.encode("utf-8")).hexdigest()
        if isinstance(raw_spec, str) and raw_spec.strip()
        else None
    )
    raw_ac = getattr(seed, "acceptance_criteria", None)
    ac_text: str | None = None
    if isinstance(raw_ac, str) and raw_ac.strip():
        ac_text = raw_ac
    elif isinstance(raw_ac, list | tuple) and any(str(x).strip() for x in raw_ac):
        ac_text = "\n".join(str(x) for x in raw_ac)
    ac_sha = (
        hashlib.sha256(ac_text.encode("utf-8")).hexdigest()
        if ac_text is not None
        else None
    )
    raw_plan = getattr(seed, "plan", None)
    plan_sha = (
        hashlib.sha256(raw_plan.encode("utf-8")).hexdigest()
        if isinstance(raw_plan, str) and raw_plan.strip()
        else None
    )
    artifacts_info = GovernanceReceiptArtifactsInfo(
        specification_sha256=spec_sha,
        acceptance_criteria_sha256=ac_sha,
        plan_sha256=plan_sha,
        task_count=len(task_items),
        tasks=task_items,
    )

    sbx_cfg = (getattr(project, "sandbox_config", None) or {}) if project is not None else {}
    raw_blocked = sbx_cfg.get("blocked_paths") if isinstance(sbx_cfg, dict) else []
    blocked_paths = (
        [str(p).strip() for p in raw_blocked if str(p).strip()]
        if isinstance(raw_blocked, list)
        else []
    )

    branch_name = getattr(seed, "branch_name", None) or f"gitseed/{project_slug}/seed-{seed.number}"
    pr_url: str | None = getattr(seed, "pr_url", None) or getattr(seed, "pull_request_url", None)

    # Track current-cycle approval snapshots per stage: a CHANGES_REQUESTED row (including
    # move-back resets) starts a new cycle, and only APPROVED decisions supply snapshots.
    approval_policy_snaps: dict[str, dict[str, Any]] = {}
    stage_reset_at: dict[str, datetime] = {}
    serialized_approvals: list[dict[str, Any]] = []
    for a in approval_rows:
        stage_key = _enum_str(a.stage)
        raw_status = getattr(a, "status", None) or getattr(a, "decision", "approved")
        decision_str = _enum_str(raw_status)
        snap_dict = as_dict(getattr(a, "snapshot", None))
        if decision_str == ApprovalDecision.CHANGES_REQUESTED.value:
            approval_policy_snaps.pop(stage_key, None)
            reset_created = getattr(a, "created_at", None)
            if isinstance(reset_created, datetime):
                stage_reset_at[stage_key] = reset_created
        elif decision_str == ApprovalDecision.APPROVED.value:
            pol_snap = snap_dict.get("policy_snapshot")
            if isinstance(pol_snap, dict):
                approval_policy_snaps[stage_key] = pol_snap

        approver_uid = getattr(a, "approver_user_id", None) or getattr(a, "decided_by", None)
        explicit_name = getattr(a, "approver_name", None)
        is_automatic = bool(getattr(a, "automatic", False))
        if explicit_name or approver_uid:
            approver_name = await _resolve_user_display_name(
                session,
                str(approver_uid) if approver_uid else None,
                explicit_name=str(explicit_name) if explicit_name else None,
            )
        elif is_automatic:
            approver_name = "system (auto)"
        else:
            approver_name = None

        raw_auth = snap_dict.get("authenticated_with")
        auth_with = (
            raw_auth
            if (not is_automatic and raw_auth in ("web_session", "access_token"))
            else None
        )
        decided_ts = _iso_or_none(
            getattr(a, "decided_at", None) or getattr(a, "created_at", None)
        )
        serialized_approvals.append(
            {
                "id": str(a.id),
                "stage": stage_key,
                "status": decision_str,
                "approver_user_id": str(approver_uid) if approver_uid else None,
                "approver_name": str(approver_name) if approver_name else None,
                "authenticated_with": auth_with,
                "comment": getattr(a, "comment", None),
                "decided_at": decided_ts,
                "commit_heads": as_dict(snap_dict.get("commit_heads")),
            }
        )

    serialized_runs: list[dict[str, Any]] = []
    run_policy_snaps: dict[str, dict[str, Any]] = {}
    execute_blocked_paths: list[str] | None = None
    for r in run_rows:
        out_dict = r.output if isinstance(getattr(r, "output", None), dict) else {}
        raw_broker = out_dict.get("_broker")
        run_snap: dict[str, Any] | None = None
        if isinstance(raw_broker, dict) and isinstance(raw_broker.get("policy_snapshot"), dict):
            run_snap = raw_broker["policy_snapshot"]
        elif isinstance(out_dict.get("_policy_snapshot"), dict):
            run_snap = out_dict["_policy_snapshot"]
        if run_snap is not None:
            run_stage_key = _enum_str(r.stage) or str(run_snap.get("stage") or "")
            if run_stage_key == SeedStage.EXECUTE.value and isinstance(
                run_snap.get("blocked_paths"), list
            ):
                execute_blocked_paths = [
                    str(p).strip()
                    for p in run_snap["blocked_paths"]
                    if str(p).strip()
                ]
            reset_ts = stage_reset_at.get(run_stage_key)
            run_ts = getattr(r, "created_at", None)
            if reset_ts is None or (run_ts is not None and run_ts >= reset_ts):
                run_policy_snaps[run_stage_key] = run_snap

        trusted_info = _extract_run_trusted(r)
        if trusted_info and trusted_info.get("branch"):
            branch_name = str(trusted_info["branch"])
        elif out_dict.get("branch_name"):
            branch_name = str(out_dict["branch_name"])

        candidate_pr = out_dict.get("pull_request_url") or out_dict.get("pr_url")
        if isinstance(candidate_pr, str) and candidate_pr.strip():
            pr_url = candidate_pr.strip()

        enf_mode = _resolve_receipt_cost_enforcement(r, backends_by_id)
        raw_cost = getattr(r, "cost", Decimal("0"))
        cost_str = str(Decimal(str(raw_cost or 0)))

        completed_ts = _iso_or_none(
            getattr(r, "finished_at", None) or getattr(r, "completed_at", None)
        )
        serialized_runs.append(
            {
                "id": str(r.id),
                "stage": _enum_str(r.stage),
                "runtime": _enum_str(r.runtime),
                "model": str(r.model or "default"),
                "status": _enum_str(r.status),
                "cost_usd": cost_str,
                "cost_enforcement": enf_mode,
                "input_tokens": int(getattr(r, "input_tokens", 0) or 0),
                "output_tokens": int(getattr(r, "output_tokens", 0) or 0),
                "started_at": _iso_or_none(getattr(r, "started_at", None)),
                "completed_at": completed_ts,
                "trusted": trusted_info,
            }
        )

    stage_policies_out: list[dict[str, Any]] = []
    stage_policies_by_name: dict[str, GovernanceReceiptStagePolicyInfo] = {}
    resolved_policy_name: str | None = None
    for st in STAGE_ORDER:
        live_pol = live_policies[st]
        chosen_snap = approval_policy_snaps.get(st.value) or run_policy_snaps.get(
            st.value
        )
        if chosen_snap is not None:
            snap_name = chosen_snap.get("policy_name")
            if isinstance(snap_name, str) and snap_name.strip():
                if st == SeedStage.MERGE or resolved_policy_name is None:
                    resolved_policy_name = snap_name.strip()
        stage_info = GovernanceReceiptStagePolicyInfo(
            stage=st.value,
            enabled=bool(chosen_snap["enabled"])
            if chosen_snap is not None and "enabled" in chosen_snap
            else bool(live_pol.enabled),
            requires_approval=bool(chosen_snap["requires_approval"])
            if chosen_snap is not None and "requires_approval" in chosen_snap
            else bool(live_pol.requires_approval),
            min_approvers=int(chosen_snap["min_approvers"] or 1)
            if chosen_snap is not None and "min_approvers" in chosen_snap
            else int(live_pol.min_approvers or 1),
            min_approver_role=(
                str(chosen_snap["min_approver_role"]).strip()
                if chosen_snap is not None
                and isinstance(chosen_snap.get("min_approver_role"), str)
                and chosen_snap["min_approver_role"].strip()
                else _enum_str(live_pol.min_approver_role, "developer")
            ),
            prevent_self_approval=bool(chosen_snap["prevent_self_approval"])
            if chosen_snap is not None and "prevent_self_approval" in chosen_snap
            else (not bool(live_pol.allow_self_approval)),
        )
        stage_policies_by_name[st.value] = stage_info
        stage_policies_out.append(stage_info.model_dump())

    if resolved_policy_name is None:
        live_name = getattr(live_policies[SeedStage.MERGE], "policy_name", None)
        if isinstance(live_name, str) and live_name.strip():
            resolved_policy_name = live_name.strip()

    merge_stage_pol = stage_policies_by_name[SeedStage.MERGE.value]
    review_stage_pol = stage_policies_by_name[SeedStage.REVIEW.value]
    if execute_blocked_paths is not None:
        blocked_paths = execute_blocked_paths

    merge_info, session_pushes, gate_skips = await _load_seed_activity_provenance(
        session, seed.id
    )

    policy_payload: dict[str, Any] = {
        "name": resolved_policy_name,
        "autonomy": _enum_str(seed.autonomy, "supervised"),
        "min_approver_role": merge_stage_pol.min_approver_role,
        "prevent_self_approval": merge_stage_pol.prevent_self_approval,
        "blocked_paths": blocked_paths,
        "stages": stage_policies_out,
    }

    receipt_payload: dict[str, Any] = {
        "schema_version": RECEIPT_SCHEMA_VERSION,
        "seed": {
            "id": str(seed.id),
            "number": int(seed.number),
            "title": str(seed.title),
            "project_id": str(seed.project_id),
            "project_slug": project_slug,
            "status": _enum_str(seed.status),
            "stage": _enum_str(seed.stage),
            "branch_name": branch_name,
            "pr_url": pr_url,
        },
        "policy": policy_payload,
        "artifacts": artifacts_info.model_dump(),
        "runs": serialized_runs,
        "approvals": serialized_approvals,
        "gate_skips": gate_skips,
        "reviewed_commits": await _list_reviewed_commits(
            session, seed, review_enabled=review_stage_pol.enabled
        ),
        "merge": merge_info,
        "session_pushes": session_pushes,
        "generated_at": datetime.now(UTC).isoformat(),
    }

    return sign_governance_receipt(receipt_payload)


async def build_routine_run_governance_receipt(
    session: AsyncSession,
    run_id: str,
) -> dict[str, Any]:
    """Build and sign a canonical `gitseed.routine_receipt.v1` receipt for a RoutineRun."""
    rr = await session.get(RoutineRun, run_id)
    if rr is None:
        raise NotFound("Routine run not found")

    routine = await session.get(Routine, rr.routine_id)
    if routine is None:
        raise NotFound("Routine not found")

    project = (
        await session.get(Project, rr.project_id) if rr.project_id is not None else None
    )

    project_slug = (
        str(getattr(project, "slug", None) or "project")
        if rr.project_id is not None
        else "organization"
    )

    backends_by_id = await _load_inference_backends(session)

    out_dict = rr.output if isinstance(getattr(rr, "output", None), dict) else {}
    enf_mode = _resolve_receipt_cost_enforcement(rr, backends_by_id)
    raw_cost = getattr(rr, "cost", Decimal("0"))
    cost_str = str(Decimal(str(raw_cost or 0)))

    raw_prompt = str(getattr(routine, "prompt", "") or "")
    prompt_sha = (
        hashlib.sha256(raw_prompt.encode("utf-8")).hexdigest()
        if raw_prompt.strip()
        else None
    )
    raw_summary = str(getattr(rr, "summary_markdown", "") or "")
    summary_sha = (
        hashlib.sha256(raw_summary.encode("utf-8")).hexdigest()
        if raw_summary.strip()
        else None
    )
    raw_carryover = str(out_dict.get("carryover_note") or "")
    carryover_sha = (
        hashlib.sha256(raw_carryover.encode("utf-8")).hexdigest()
        if raw_carryover.strip()
        else None
    )

    raw_artifacts = out_dict.get("artifacts")
    artifact_files: list[dict[str, Any]] = []
    if isinstance(raw_artifacts, list):
        for item in raw_artifacts:
            if not isinstance(item, dict):
                continue
            rel_path = str(item.get("rel_path") or item.get("name") or "").strip()
            sha_val = str(item.get("sha256") or "").strip()
            if not rel_path:
                continue
            artifact_files.append(
                {
                    "name": str(item.get("name") or rel_path),
                    "rel_path": rel_path,
                    "size_bytes": int(item.get("size_bytes") or 0),
                    "sha256": sha_val,
                }
            )

    raw_findings = out_dict.get("findings")
    findings_count = len(raw_findings) if isinstance(raw_findings, list) else 0
    max_cost = getattr(routine, "max_cost_per_run", None)

    receipt_payload: dict[str, Any] = {
        "schema_version": ROUTINE_RECEIPT_SCHEMA_VERSION,
        "routine": {
            "id": str(routine.id),
            "name": str(routine.name),
            "slug": str(routine.slug),
            "project_id": str(rr.project_id) if rr.project_id else None,
            "project_slug": project_slug,
            "workspace_mode": _enum_str(routine.workspace_mode, "read_only"),
            "gitseed_mcp_mode": _enum_str(routine.gitseed_mcp_mode, "inherit"),
            "schedule_cron": getattr(routine, "schedule_cron", None),
            "max_cost_per_run": str(max_cost) if max_cost is not None else None,
        },
        "run": {
            "id": str(rr.id),
            "trigger": _enum_str(rr.trigger, "manual"),
            "attempt": int(getattr(rr, "attempt", 1) or 1),
            "agent_id": str(rr.agent_id),
            "runtime": _enum_str(rr.runtime),
            "model": str(rr.model or "default"),
            "status": _enum_str(rr.status),
            "outcome": _enum_str(rr.outcome) if rr.outcome is not None else None,
            "cost_usd": cost_str,
            "cost_enforcement": enf_mode,
            "input_tokens": int(getattr(rr, "input_tokens", 0) or 0),
            "output_tokens": int(getattr(rr, "output_tokens", 0) or 0),
            "findings_count": findings_count,
            "branch_name": out_dict.get("branch_name"),
            "commit_sha": out_dict.get("commit_sha"),
            "pull_request_url": out_dict.get("pull_request_url"),
            "started_at": _iso_or_none(getattr(rr, "started_at", None)),
            "completed_at": _iso_or_none(getattr(rr, "finished_at", None)),
        },
        "artifacts": {
            "prompt_sha256": prompt_sha,
            "summary_sha256": summary_sha,
            "carryover_sha256": carryover_sha,
            "artifact_count": len(artifact_files),
            "files": artifact_files,
        },
        "generated_at": datetime.now(UTC).isoformat(),
    }

    return sign_governance_receipt(receipt_payload)


def format_routine_receipt_markdown(envelope: dict[str, Any]) -> str:
    """Format a human-readable Markdown summary + embedded JSON for a signed RoutineRun receipt."""
    rec = as_dict(envelope.get("receipt"))
    routine_info = as_dict(rec.get("routine"))
    run_info = as_dict(rec.get("run"))
    art_info = as_dict(rec.get("artifacts"))

    envelope_for_json = {k: v for k, v in envelope.items() if k != "markdown"}
    signed_json_str = json.dumps(envelope_for_json, indent=2, sort_keys=True)

    lines = [
        f"## GitSeed Signed Routine Receipt — `{routine_info.get('name') or 'Routine'}`",
        "",
        f"- **Run ID**: `{run_info.get('id') or '—'}` (`{run_info.get('status') or '—'}` · outcome `{run_info.get('outcome') or '—'}`)",
        f"- **Runtime / Model**: `{run_info.get('runtime') or '—'}` / `{run_info.get('model') or '—'}`",
        f"- **Workspace / MCP**: `{routine_info.get('workspace_mode') or 'read_only'}` · MCP `{routine_info.get('gitseed_mcp_mode') or 'inherit'}`",
        f"- **Key ID (`Ed25519`)**: `{envelope.get('key_id') or '—'}`",
        f"- **Prompt SHA-256**: `{art_info.get('prompt_sha256') or '—'}`",
        f"- **Summary SHA-256**: `{art_info.get('summary_sha256') or '—'}`",
        f"- **Attached Artifacts**: {int(art_info.get('artifact_count') or 0)}",
        "",
        "<details>",
        "<summary>Signed Routine Receipt JSON (Ed25519)</summary>",
        "",
        "```json",
        signed_json_str,
        "```",
        "</details>",
    ]
    return "\n".join(lines)
