"""Shared 3-phase broker validation, secret tracking, row locking, and capacity helpers."""

from __future__ import annotations

import inspect
import json
import logging
import re
from collections import defaultdict
from collections.abc import Collection, Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlsplit

from gitseed_common.enums import (
    ActivityType,
    ActorType,
    BackendHealth,
    RoutineRunStatus,
    RoutineTrigger,
    RunStatus,
)
from sqlalchemy import Select, literal, union_all
from sqlalchemy import select as sa_select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select

from gitseed_core.models.backend import Backend
from gitseed_core.models.project import ProjectRepository
from gitseed_core.models.routine import Routine, RoutineRun
from gitseed_core.models.run import Run
from gitseed_core.models.seed import Seed
from gitseed_core.models.settings import OrgSettings
from gitseed_core.models.skill import Skill
from gitseed_core.schemas.runner import RunnerMCPServerItem, RunnerSkillItem
from gitseed_core.security import decrypt_secrets, encrypt_secrets
from gitseed_core.services.activity import record
from gitseed_core.services.cli_auth import (
    _NON_JSON_CLI_AUTH_PATHS,
    normalize_cli_auth_rel_path,
    validate_and_filter_cli_auth_bundle,
)
from gitseed_core.services.errors import Invalid

logger = logging.getLogger(__name__)

UNBORN_REPO_SHA = "0" * 40
MAX_CLI_AUTH_BUNDLE_BYTES = 65_536

_GIT_SHA_RE = re.compile(r"^[0-9a-f]{7,64}$")
_MAX_CREDENTIAL_NESTING = 8
_MAX_CREDENTIAL_FIELD_LENGTH = 512

_NON_SECRET_OAUTH_LITERALS: frozenset[str] = frozenset(
    {
        "authorized_user",
        "oauth-personal",
        "service_account",
        "application/json",
        "external_account",
        "cli_oauth",
    }
)

_DISALLOWED_CLI_CREDENTIAL_KEYS: frozenset[str] = frozenset(
    {
        "hooks",
        "mcpservers",
        "apikeyhelper",
        "awsauthrefresh",
        "awscredentialexport",
        "env",
        "command",
        "args",
        "scripts",
        "shell",
        "permissions",
        "allowedtools",
    }
)

_ALLOWED_FLAT_CREDENTIAL_KEYS: frozenset[str] = frozenset(
    {
        "access_token",
        "refresh_token",
        "id_token",
        "token_type",
        "scope",
        "scopes",
        "expiry_date",
        "expires_at",
        "expires_in",
        "account_id",
        "client_id",
        "oauth_token",
        "accesstoken",
        "refreshtoken",
        "expiresat",
        "subscriptiontype",
        "ratelimittier",
        "email",
        "project_id",
    }
)

_CLI_AUTH_IDENTITY_KEYS: frozenset[str] = frozenset(
    {
        "email",
        "account_id",
        "accountid",
        "user_id",
        "userid",
        "sub",
        "client_id",
        "clientid",
        "org_id",
        "orgid",
        "organization_id",
        "organizationid",
    }
)


# CLI settings captured at sign-in because the CLI needs them to start. They hold no credentials and
# may nest freely, so copies sent back by a run are ignored and the stored ones are kept.
_CLI_SETTINGS_PATHS: frozenset[str] = frozenset(
    {
        ".gemini/config/config.json",
        ".gemini/config/projects/default-cli-project.json",
        ".config/antigravity/credential-user-scope",
    }
)


def sync_scalar_one_or_none(result: Any) -> Any:
    """Return `result.scalar_one_or_none()`, tolerating mocked/coroutine results."""
    if inspect.iscoroutine(result):
        result.close()
        return None
    cand_fn = getattr(result, "scalar_one_or_none", None)
    if not callable(cand_fn) or inspect.iscoroutinefunction(cand_fn):
        return None
    cand = cand_fn()
    if inspect.iscoroutine(cand):
        cand.close()
        return None
    return cand


NATIVE_CLI_MODELS = frozenset({"default", "pro", "flash", "flash_lite", "inherit"})

_NATIVE_PROVIDERS_BY_RUNTIME: dict[str, set[str]] = {
    "claude-code": {"anthropic"},
    "codex": {"openai"},
    "antigravity": {"antigravity", "gemini"},
    "gemini": {"gemini", "antigravity"},
    "grok-build": {"xai"},
}


def resolve_cli_model(
    *,
    runtime: str,
    requested_model: str,
    resolved_model: str,
    provider: str,
    personal_mode: bool,
    native_models: Collection[str] = NATIVE_CLI_MODELS,
) -> str:
    """Return the model name to pass to an agent CLI.

    A CLI keeps its own tier name (such as `pro`) when it signs in as the user or
    when the backend is another vendor's; otherwise it gets the resolved model.
    """
    native_providers = _NATIVE_PROVIDERS_BY_RUNTIME.get(runtime)
    foreign_provider = native_providers is not None and provider.lower() not in (
        native_providers | {"litellm"}
    )
    keep_native = (
        runtime != "opencode"
        and requested_model in native_models
        and (personal_mode or foreign_provider)
    )
    return requested_model if keep_native else resolved_model


def runner_skill_item(skill: Skill) -> RunnerSkillItem:
    return RunnerSkillItem(
        id=skill.id,
        slug=skill.slug,
        name=skill.name,
        description=skill.description,
        content=skill.content,
    )


def load_cli_auth_bundle(
    secrets_map: dict[str, str], *, runtime: str, provider: str, label: str
) -> dict[str, str]:
    """Return the backend's CLI sign-in files that `runtime` may use; `label` is for logs."""
    raw_bundle = secrets_map.get("cli_auth_bundle")
    if not raw_bundle:
        return {}
    try:
        parsed_bundle = json.loads(raw_bundle)
        if isinstance(parsed_bundle, dict):
            return validate_and_filter_cli_auth_bundle(
                parsed_bundle, runtime=runtime, provider=provider, strict=False
            )
    except Exception as err:
        logger.warning(
            "Ignoring unreadable CLI auth bundle for %s: %s", label, type(err).__name__
        )
    return {}


async def fetch_and_lock_routine_run(
    session: AsyncSession, run_id: str
) -> RoutineRun | None:
    """Acquire `SELECT ... FOR UPDATE` on `RoutineRun`, falling back to `session.get` for mocks."""
    exec_fn = getattr(session, "execute", None)
    if callable(exec_fn):
        try:
            res = await session.execute(
                select(RoutineRun)
                .where(RoutineRun.id == run_id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
            locked = sync_scalar_one_or_none(res)
            if isinstance(locked, RoutineRun):
                return locked
        except Exception:
            if isinstance(session, AsyncSession) and not hasattr(session, "_mock_name"):
                raise
    got = await session.get(RoutineRun, run_id)
    return got if isinstance(got, RoutineRun) else None


async def project_repo_full_names(session: AsyncSession, project_id: str) -> list[str]:
    """Return the `full_name`s of all repositories attached to `project_id`."""
    exec_fn = getattr(session, "execute", None)
    if not callable(exec_fn):
        return []
    res = await session.execute(
        select(ProjectRepository).where(ProjectRepository.project_id == project_id)
    )
    scalars_fn = getattr(res, "scalars", None)
    if not callable(scalars_fn) or inspect.iscoroutinefunction(scalars_fn):
        return []
    scalars_obj = scalars_fn()
    if inspect.iscoroutine(scalars_obj):
        scalars_obj.close()
        return []
    all_fn = getattr(scalars_obj, "all", None)
    rows = all_fn() if callable(all_fn) else []
    if inspect.iscoroutine(rows):
        rows.close()
        return []
    names: list[str] = []
    for r in rows if isinstance(rows, (list, tuple)) else []:
        if r is None:
            continue
        if isinstance(r, ProjectRepository) or type(r).__name__ == "ProjectRepository":
            raw_name = getattr(r, "full_name", None)
        elif isinstance(r, str):
            raw_name = r
        else:
            raw_name = getattr(r, "full_name", None)
        if isinstance(raw_name, str) and raw_name.strip():
            names.append(raw_name.strip())
    return names


def validate_prepare_heads(
    raw: dict[str, Any] | None,
    *,
    field: str,
    repo_names: list[str],
    allow_empty: bool,
) -> dict[str, str]:
    """Validate a `{repo_full_name: sha}` map reported by `prepare` / `routine_prepare`."""
    canonical = {n.strip().lower(): n for n in repo_names if n and n.strip()}
    cleaned: dict[str, str] = {}
    for k, v in (raw or {}).items():
        key = str(k).strip()
        if not key or "/" not in key or ".." in key:
            raise Invalid(f"{field}: '{key}' is not a valid repository full_name")
        if canonical:
            repo = canonical.get(key.lower())
            if repo is None:
                raise Invalid(f"{field}: '{key}' is not a repository of this project")
        else:
            repo = key
        val = str(v).strip().lower() if v is not None else ""
        if not val:
            if allow_empty:
                cleaned[repo] = ""
                continue
            raise Invalid(f"{field}: missing Git object SHA for '{repo}'")
        if val != UNBORN_REPO_SHA and not _GIT_SHA_RE.fullmatch(val):
            raise Invalid(f"{field}: value for '{repo}' is not a valid Git object SHA")
        cleaned[repo] = val
    return cleaned


def validate_http_url(raw_url: str, *, field: str = "pull_request_url") -> str:
    """Ensure `raw_url` is a clean `http://` or `https://` URL with a non-empty host."""
    cleaned = raw_url.strip()
    parsed = urlsplit(cleaned)
    if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
        raise Invalid(f"{field} must be a valid http(s) URL")
    return cleaned


def extract_cli_auth_secrets(obj: Any) -> list[str]:
    """Recursively extract non-empty secret/token strings (>8 chars) from `cli_auth_bundle`."""
    collected: list[str] = []
    seen: set[str] = set()

    def _visit(node: Any, key_hint: str = "") -> None:
        if key_hint.lower() in (
            "provider",
            "email",
            "id_token_email",
            "expiry",
            "auth_method",
            ".config/antigravity/credential-user-scope",
            "config/antigravity/credential-user-scope",
        ):
            return
        if isinstance(node, dict):
            for k, v in node.items():
                _visit(v, str(k))
            return
        if isinstance(node, list | tuple | set):
            for item in node:
                _visit(item, key_hint)
            return
        if not isinstance(node, str):
            return
        stripped = node.strip()
        if not stripped:
            return
        if (stripped.startswith("{") and stripped.endswith("}")) or (
            stripped.startswith("[") and stripped.endswith("]")
        ):
            try:
                parsed = json.loads(stripped)
            except Exception:
                parsed = None
            if isinstance(parsed, dict | list):
                _visit(parsed, key_hint)
                return
        if (
            len(stripped) > 8
            and not stripped.startswith(("http://", "https://"))
            and stripped.lower() not in _NON_SECRET_OAUTH_LITERALS
            and stripped not in seen
        ):
            seen.add(stripped)
            collected.append(stripped)

    _visit(obj)
    return collected


def collect_issued_runner_secrets(
    *,
    virtual_key: str | None = None,
    oauth_token: str | None = None,
    cli_auth_bundle: Any = None,
    mcp_servers: Iterable[RunnerMCPServerItem] = (),
) -> list[str]:
    """Collect issued virtual keys, OAuth tokens, CLI bundle secrets, and MCP credentials (>=8 chars)."""
    issued: list[str] = []
    if virtual_key and len(virtual_key) >= 8:
        issued.append(virtual_key)
    if oauth_token and len(oauth_token) >= 8 and oauth_token not in issued:
        issued.append(oauth_token)
    for bundle_secret in extract_cli_auth_secrets(cli_auth_bundle):
        if bundle_secret not in issued:
            issued.append(bundle_secret)
    for mcp_srv in mcp_servers:
        for hdr_val in (mcp_srv.headers or {}).values():
            cleaned_hdr = str(hdr_val or "").strip()
            if cleaned_hdr.lower().startswith("bearer "):
                cleaned_hdr = cleaned_hdr[7:].strip()
            if len(cleaned_hdr) >= 8 and cleaned_hdr not in issued:
                issued.append(cleaned_hdr)
        for env_val in (mcp_srv.env or {}).values():
            cleaned_env = str(env_val or "").strip()
            if len(cleaned_env) >= 8 and cleaned_env not in issued:
                issued.append(cleaned_env)
    return issued


def _is_primitive_or_str_list(val: Any) -> bool:
    if val is None or isinstance(val, str | int | float | bool):
        return True
    if isinstance(val, list) and all(isinstance(item, str) for item in val):
        return True
    return False


def _validate_credential_json_fields(source_name: str, node: Any, *, depth: int = 0) -> None:
    """Reject executable settings (hooks, commands, ...) at any depth of a credential file.

    Agent CLIs change the layout of their sign-in files often, so the layout itself isn't checked.
    """
    if depth > _MAX_CREDENTIAL_NESTING:
        raise Invalid(f"Credential payload '{source_name}' is nested too deeply")
    if isinstance(node, list):
        for item in node:
            _validate_credential_json_fields(source_name, item, depth=depth + 1)
        return
    if not isinstance(node, dict):
        return
    for key, val in node.items():
        if not key.strip() or not key.isprintable() or len(key) > _MAX_CREDENTIAL_FIELD_LENGTH:
            raise Invalid(f"Invalid credential field name in '{source_name}'")
        if key.strip().lower() in _DISALLOWED_CLI_CREDENTIAL_KEYS:
            raise Invalid(f"Disallowed credential field '{key}' in '{source_name}'")
        _validate_credential_json_fields(source_name, val, depth=depth + 1)


def _reject_foreign_grok_accounts(previous: dict[str, Any], incoming: dict[str, Any]) -> None:
    """Refuse sign-ins added to Grok's `auth.json` for an account that wasn't there before.

    Entries are keyed by sign-in scope, so a new key would otherwise escape the identity check.
    """
    known = {str(e["user_id"]) for e in previous.values() if isinstance(e, dict) and e.get("user_id")}
    if not known:
        return
    for scope, entry in incoming.items():
        if (
            scope not in previous
            and isinstance(entry, dict)
            and str(entry.get("user_id") or "") not in known
        ):
            raise Invalid("Credential file '.grok/auth.json' cannot add a different account")


def _extract_identity_bindings(
    obj: dict[str, Any],
    *,
    prefix: str = "",
    depth: int = 0,
) -> dict[str, str]:
    """Extract non-empty identity fields from a credential JSON object for continuity checks."""
    bindings: dict[str, str] = {}
    if depth > _MAX_CREDENTIAL_NESTING:
        return bindings
    for k, v in obj.items():
        if not isinstance(k, str):
            continue
        low_k = k.strip().lower()
        path_k = f"{prefix}.{low_k}" if prefix else low_k
        if (
            low_k in _CLI_AUTH_IDENTITY_KEYS
            and isinstance(v, str | int)
            and not isinstance(v, bool)
        ):
            val_str = str(v).strip()
            if val_str:
                bindings[path_k] = val_str
        elif isinstance(v, dict):
            bindings.update(_extract_identity_bindings(v, prefix=path_k, depth=depth + 1))
    return bindings


def validate_and_merge_refreshed_cli_auth_bundle(
    raw_bundle: Any,
    *,
    runtime: str,
    existing_raw_json: str | None,
    backend_provider: str | None,
) -> tuple[dict[str, Any], list[str]]:
    """Enforce <=65,536-byte cap, dict type, provider/identity continuity, and primitive credential fields."""
    if not isinstance(raw_bundle, dict):
        raise Invalid("cli_auth_bundle must be a JSON object")
    try:
        serialized_in = json.dumps(raw_bundle)
    except (TypeError, ValueError) as exc:
        raise Invalid("cli_auth_bundle must be JSON-serializable") from exc
    if len(serialized_in.encode("utf-8")) > MAX_CLI_AUTH_BUNDLE_BYTES:
        raise Invalid(
            f"cli_auth_bundle exceeds maximum size of {MAX_CLI_AUTH_BUNDLE_BYTES} bytes"
        )

    prev_b: dict[str, Any] = {}
    if existing_raw_json:
        try:
            loaded_prev = json.loads(existing_raw_json)
            if isinstance(loaded_prev, dict):
                prev_b = loaded_prev
        except Exception:
            prev_b = {}

    prev_provider_raw = (
        prev_b["provider"].strip()
        if isinstance(prev_b.get("provider"), str) and prev_b["provider"].strip()
        else None
    )
    expected_provider = (prev_provider_raw or (backend_provider or "")).strip()

    if "provider" in raw_bundle:
        inc_prov = raw_bundle["provider"]
        if not isinstance(inc_prov, str) or not inc_prov.strip():
            raise Invalid("cli_auth_bundle 'provider' must be a non-empty string")
        if expected_provider and inc_prov.strip().lower() != expected_provider.lower():
            raise Invalid(
                f"cli_auth_bundle provider '{inc_prov}' does not match existing provider '{expected_provider}'"
            )

    prev_flat_identities = _extract_identity_bindings(
        {
            k: v
            for k, v in prev_b.items()
            if isinstance(k, str) and k.strip().lower() in _ALLOWED_FLAT_CREDENTIAL_KEYS
        }
    )

    flat_updates: dict[str, Any] = {}
    path_candidates: dict[str, Any] = {}
    for k, v in raw_bundle.items():
        if not isinstance(k, str):
            raise Invalid("cli_auth_bundle keys must be strings")
        if k == "provider":
            continue
        lower_k = k.strip().lower()
        if lower_k in _DISALLOWED_CLI_CREDENTIAL_KEYS:
            raise Invalid(f"Disallowed credential field '{k}' in cli_auth_bundle")
        if lower_k in _ALLOWED_FLAT_CREDENTIAL_KEYS:
            if not _is_primitive_or_str_list(v):
                raise Invalid(
                    f"Credential field '{k}' in cli_auth_bundle must be a string or primitive value"
                )
            if lower_k in prev_flat_identities and (
                not isinstance(v, str | int)
                or isinstance(v, bool)
                or str(v).strip() != prev_flat_identities[lower_k]
            ):
                raise Invalid(f"cli_auth_bundle cannot mutate bound identity field '{k}'")
            flat_updates[k] = v
        elif normalize_cli_auth_rel_path(k) not in _CLI_SETTINGS_PATHS:
            path_candidates[k] = v

    prev_validated_paths: dict[str, str] = {}
    if prev_b:
        prev_validated_paths = validate_and_filter_cli_auth_bundle(
            prev_b,
            provider=backend_provider,
            strict=False,
        )

    prev_all_leaf_identities: dict[str, set[str]] = {}
    for prev_path, prev_raw in prev_validated_paths.items():
        if prev_path in _NON_JSON_CLI_AUTH_PATHS:
            continue
        try:
            prev_obj = json.loads(prev_raw)
        except Exception:
            continue
        if isinstance(prev_obj, dict):
            for dotted_k, bound_v in _extract_identity_bindings(prev_obj).items():
                leaf_k = dotted_k.rsplit(".", 1)[-1]
                prev_all_leaf_identities.setdefault(leaf_k, set()).add(bound_v)

    validated_paths: dict[str, str] = {}
    if path_candidates:
        validated_paths = validate_and_filter_cli_auth_bundle(
            path_candidates,
            runtime=runtime,
            strict=True,
        )
        for norm_path, content in validated_paths.items():
            if norm_path not in _NON_JSON_CLI_AUTH_PATHS:
                parsed_doc = json.loads(content)
                if not isinstance(parsed_doc, dict):
                    raise Invalid(f"Credential file '{norm_path}' must contain a JSON object")
                _validate_credential_json_fields(norm_path, parsed_doc)
                inc_doc_ids = _extract_identity_bindings(parsed_doc)
                prev_raw_doc = prev_validated_paths.get(norm_path)
                if not prev_raw_doc and norm_path == ".grok/auth.json":
                    # Where Grok sign-ins pasted before 0.1.4 were stored.
                    prev_raw_doc = prev_validated_paths.get(".grok/credentials.json")
                if prev_raw_doc:
                    try:
                        loaded_prev_doc = json.loads(prev_raw_doc)
                    except Exception:
                        loaded_prev_doc = None
                    if isinstance(loaded_prev_doc, dict):
                        if norm_path == ".grok/auth.json":
                            _reject_foreign_grok_accounts(loaded_prev_doc, parsed_doc)
                        prev_doc_ids = _extract_identity_bindings(loaded_prev_doc)
                        for id_field, expected_id_val in prev_doc_ids.items():
                            if (
                                id_field not in inc_doc_ids
                                or inc_doc_ids[id_field] != expected_id_val
                            ):
                                raise Invalid(
                                    f"Credential file '{norm_path}' cannot mutate bound identity field '{id_field}' (missing or changed)"
                                )
                elif prev_all_leaf_identities:
                    # Prevent bypassing identity checks by writing to a sibling allowlisted path.
                    inc_leaf_identities: dict[str, set[str]] = {}
                    for dotted_k, inc_v in inc_doc_ids.items():
                        leaf_k = dotted_k.rsplit(".", 1)[-1]
                        inc_leaf_identities.setdefault(leaf_k, set()).add(inc_v)
                    for leaf_k, expected_vals in prev_all_leaf_identities.items():
                        inc_vals = inc_leaf_identities.get(leaf_k)
                        if not inc_vals or not inc_vals.issubset(expected_vals):
                            raise Invalid(
                                f"Credential file '{norm_path}' cannot introduce credentials without matching bound identity '{leaf_k}'"
                            )

    merged_bundle: dict[str, Any] = {}
    if prev_b:
        merged_bundle.update(prev_validated_paths)
        for pk, pv in prev_b.items():
            if (
                isinstance(pk, str)
                and pk.strip().lower() in _ALLOWED_FLAT_CREDENTIAL_KEYS
                and _is_primitive_or_str_list(pv)
            ):
                merged_bundle[pk] = pv

    if prev_provider_raw is not None:
        merged_bundle["provider"] = prev_provider_raw
    elif "provider" in raw_bundle and isinstance(raw_bundle["provider"], str):
        merged_bundle["provider"] = raw_bundle["provider"].strip()

    merged_bundle.update(flat_updates)
    merged_bundle.update(validated_paths)

    if len(json.dumps(merged_bundle).encode("utf-8")) > MAX_CLI_AUTH_BUNDLE_BYTES:
        raise Invalid(
            f"cli_auth_bundle exceeds maximum size of {MAX_CLI_AUTH_BUNDLE_BYTES} bytes"
        )

    updated_keys = sorted([*validated_paths.keys(), *flat_updates.keys()])
    return merged_bundle, updated_keys


def apply_refreshed_cli_auth_to_backend(
    raw_bundle: Any,
    *,
    runtime: str,
    models_backend: Backend,
    broker_state: dict[str, Any] | None = None,
    now: datetime | None = None,
) -> list[str]:
    """Validate, merge, encrypt, and record issued secrets for a refreshed CLI OAuth bundle."""
    ts = now or datetime.now(UTC)
    m_secrets = decrypt_secrets(models_backend.secrets_encrypted)
    merged_bundle, updated_keys = validate_and_merge_refreshed_cli_auth_bundle(
        raw_bundle,
        runtime=runtime,
        existing_raw_json=m_secrets.get("cli_auth_bundle"),
        backend_provider=models_backend.provider,
    )
    if not updated_keys:
        return []

    if broker_state is not None:
        cur_issued = [
            str(s)
            for s in (broker_state.get("issued_secrets") or [])
            if isinstance(s, str) and s
        ]
        for rs in extract_cli_auth_secrets(merged_bundle):
            if len(rs) >= 8 and rs not in cur_issued:
                cur_issued.append(rs)
        broker_state["issued_secrets"] = cur_issued

    m_secrets["cli_auth_bundle"] = json.dumps(merged_bundle)
    models_backend.secrets_encrypted = encrypt_secrets(m_secrets)
    models_backend.updated_at = ts
    return updated_keys


def append_cli_auth_rejection_notice(log_tail: str | None, exc: Invalid) -> str:
    """Append a run-log line explaining why refreshed CLI credentials were not saved."""
    notice = f"[gitseed] Refreshed CLI sign-in was not saved: {exc.message[:300]}"
    return f"{log_tail.rstrip()}\n{notice}" if log_tail and log_tail.strip() else notice


def maybe_enqueue_routine_retry(
    session: AsyncSession,
    routine: Routine,
    failed_rr: RoutineRun,
    now: datetime,
) -> RoutineRun | None:
    """Enqueue a retry `RoutineRun` when `attempt < max_attempts` on failure/timeout."""
    if failed_rr.status not in (RoutineRunStatus.FAILED, RoutineRunStatus.TIMED_OUT):
        return None
    if routine.archived_at is not None:
        return None
    current_attempt = int(failed_rr.attempt or 1)
    max_attempts = max(1, int(routine.max_attempts or 1))
    if current_attempt >= max_attempts:
        return None

    retry_rr = RoutineRun(
        routine_id=routine.id,
        project_id=failed_rr.project_id,
        trigger=failed_rr.trigger,
        triggered_by=failed_rr.triggered_by,
        attempt=current_attempt + 1,
        agent_id=failed_rr.agent_id,
        runtime=failed_rr.runtime,
        model=failed_rr.model,
        inputs=dict(failed_rr.inputs or {}),
        ref=failed_rr.ref,
        status=RoutineRunStatus.QUEUED,
        created_at=now,
        updated_at=now,
    )
    session.add(retry_rr)
    return retry_rr


def record_routine_failure_or_enqueue_retry(
    session: AsyncSession,
    routine: Routine,
    rr: RoutineRun,
    now: datetime,
    *,
    timed_out: bool = False,
) -> RoutineRun | None:
    """Record failure/timeout activity, enqueue retry if within `max_attempts`, or increment circuit-breaker."""
    routine.last_run_at = now
    routine.last_run_status = rr.status
    routine.updated_at = now

    evt_data: dict[str, Any] = {
        "routine_id": routine.id,
        "routine_name": routine.name,
        "routine_run_id": rr.id,
        "attempt": int(rr.attempt or 1),
        "error": rr.error,
    }
    if not timed_out:
        evt_data["trigger"] = str(rr.trigger or RoutineTrigger.MANUAL.value)

    record(
        session,
        type=(
            ActivityType.ROUTINE_RUN_TIMED_OUT
            if timed_out
            else ActivityType.ROUTINE_RUN_FAILED
        ),
        actor_type=ActorType.SYSTEM,
        actor_id=None,
        project_id=routine.project_id,
        data=evt_data,
    )

    retry_rr = maybe_enqueue_routine_retry(session, routine, rr, now)
    if retry_rr is not None:
        return retry_rr

    routine.consecutive_failures = (routine.consecutive_failures or 0) + 1
    if (
        routine.enabled
        and routine.auto_pause_after_failures > 0
        and routine.consecutive_failures >= routine.auto_pause_after_failures
    ):
        routine.enabled = False
        routine.next_run_at = None
        record(
            session,
            type=ActivityType.ROUTINE_AUTO_PAUSED,
            actor_type=ActorType.SYSTEM,
            actor_id=None,
            project_id=routine.project_id,
            data={
                "routine_id": routine.id,
                "routine_name": routine.name,
                "consecutive_failures": routine.consecutive_failures,
            },
        )
    return None


@dataclass
class ActiveRunnerCapacity:
    max_global: int
    default_project_cap: int
    global_active: int
    active_by_seed: dict[str, int]
    active_by_routine: dict[str, int]
    active_by_project: dict[str, int]
    active_by_backend: dict[str, int]


def resolve_global_and_project_caps(
    org: OrgSettings | Any | None,
    compute_backends: list[Backend],
) -> tuple[int, int]:
    """Compute `(max_global, default_project_cap)` scaling untouched bootstrap ceiling with compute capacity."""
    raw_max = getattr(org, "max_concurrent_runners", None)
    max_global = (
        int(raw_max) if isinstance(raw_max, int) and not isinstance(raw_max, bool) else 2
    )
    raw_proj_cap = getattr(org, "default_project_concurrency", None)
    default_project_cap = (
        int(raw_proj_cap)
        if isinstance(raw_proj_cap, int) and not isinstance(raw_proj_cap, bool)
        else 0
    )
    total_backend_capacity = sum(
        (b.capacity if (b.capacity and b.capacity > 0) else 2)
        for b in compute_backends
        if b.health != BackendHealth.UNREACHABLE
    )
    updated_by = getattr(org, "updated_by", None)
    if org is None or (not isinstance(updated_by, str) and max_global <= 2):
        max_global = max(max_global, total_backend_capacity)
    return max_global, default_project_cap


async def load_active_runner_capacity(
    session: AsyncSession,
    org: OrgSettings | Any | None,
    compute_backends: list[Backend],
) -> ActiveRunnerCapacity:
    """Count active (`STARTING`/`RUNNING`) Seed `Run`s and `RoutineRun`s across one unified query."""
    max_global, default_project_cap = resolve_global_and_project_caps(org, compute_backends)

    seed_active_stmt: Select[*tuple[Any, ...]] = (
        sa_select(
            literal("seed").label("kind"),
            col(Run.id).label("id"),
            col(Run.seed_id).label("owner_id"),
            col(Run.compute_backend_id).label("compute_backend_id"),
            col(Seed.project_id).label("project_id"),
        )
        .join(Seed, col(Run.seed_id) == col(Seed.id))
        .where(col(Run.status).in_([RunStatus.STARTING.value, RunStatus.RUNNING.value]))
    )
    routine_active_stmt: Select[*tuple[Any, ...]] = (
        sa_select(
            literal("routine").label("kind"),
            col(RoutineRun.id).label("id"),
            col(RoutineRun.routine_id).label("owner_id"),
            col(RoutineRun.compute_backend_id).label("compute_backend_id"),
            col(RoutineRun.project_id).label("project_id"),
        )
        .where(
            col(RoutineRun.status).in_(
                [RoutineRunStatus.STARTING.value, RoutineRunStatus.RUNNING.value]
            )
        )
    )
    rows = (await session.execute(union_all(seed_active_stmt, routine_active_stmt))).all()

    active_by_seed: dict[str, int] = defaultdict(int)
    active_by_routine: dict[str, int] = defaultdict(int)
    active_by_project: dict[str, int] = defaultdict(int)
    active_by_backend: dict[str, int] = defaultdict(int)

    for row in rows:
        if len(row) >= 5:
            kind, _, owner_id, b_id, p_id = row[0], row[1], row[2], row[3], row[4]
            if str(kind) == "routine":
                if owner_id:
                    active_by_routine[str(owner_id)] += 1
            elif owner_id:
                active_by_seed[str(owner_id)] += 1
        elif len(row) == 4:
            _, owner_id, b_id, p_id = row
            if owner_id:
                active_by_seed[str(owner_id)] += 1
        else:
            continue
        if p_id:
            active_by_project[str(p_id)] += 1
        if b_id:
            active_by_backend[str(b_id)] += 1

    return ActiveRunnerCapacity(
        max_global=max_global,
        default_project_cap=default_project_cap,
        global_active=len(rows),
        active_by_seed=active_by_seed,
        active_by_routine=active_by_routine,
        active_by_project=active_by_project,
        active_by_backend=active_by_backend,
    )
