"""Scheduler reconciliation, due-cron enqueuing, and container dispatch for Routines."""

from __future__ import annotations

import asyncio
import logging
from contextlib import suppress
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from gitseed_common.cron import compute_next_run_at
from gitseed_common.enums import (
    ROUTINE_RUN_ACTIVE_STATUSES,
    ActivityType,
    ActorType,
    BackendHealth,
    BackendType,
    RoutineOutcome,
    RoutineOverlapPolicy,
    RoutineRunStatus,
    RoutineTrigger,
    RoutineWorkspaceMode,
    RunStatus,
)
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select

from gitseed_core.models.agent import Agent, AgentBackend
from gitseed_core.models.backend import Backend
from gitseed_core.models.project import Project, ProjectBackend, ProjectRepository
from gitseed_core.models.routine import Routine, RoutineRun
from gitseed_core.models.run import Run
from gitseed_core.models.settings import OrgSettings
from gitseed_core.security import create_run_token, decrypt_secrets
from gitseed_core.services.activity import record
from gitseed_core.services.broker_common import (
    load_active_runner_capacity,
    maybe_enqueue_routine_retry,
    record_routine_failure_or_enqueue_retry,
)
from gitseed_core.services.compute_runtime import (
    RunnerPreparePhaseError,
    _inspect_docker_container,
    fetch_docker_container_logs,
    spawn_docker_routine_container,
    stop_and_remove_docker_container,
)
from gitseed_core.services.gateway import (
    compute_project_remaining_monthly_budget,
    finalize_routine_run_litellm_key,
    resolve_models_backend_for_routine_run,
)
from gitseed_core.services.git_auth import resolve_git_backend_token
from gitseed_core.services.git_merge import (
    _SAFE_CLI_GIT_ARGS,
    _build_git_urls,
    _prepare_clean_git_url_and_env,
)
from gitseed_core.services.local_git import resolve_local_bare_repo_path, validate_refname
from gitseed_core.services.routines import resolve_routine_inputs

logger = logging.getLogger("uvicorn.error")

_ACTIVE_CONTAINER_STATUSES = (RoutineRunStatus.STARTING, RoutineRunStatus.RUNNING)
__all__ = [
    "cleanup_finished_routine_run_containers",
    "dispatch_queued_routine_runs",
    "enqueue_due_routines",
    "maybe_enqueue_routine_retry",
    "reconcile_active_routine_runs",
    "reconcile_and_dispatch_routines",
]


async def _stop_routine_containers(
    backend: Backend, container_id: str | None, run_id: str
) -> None:
    try:
        await stop_and_remove_docker_container(backend, container_id, run_id=run_id)
    except TypeError:
        await stop_and_remove_docker_container(backend, container_id)


def _record_failure_and_maybe_autopause(
    session: AsyncSession,
    routine: Routine,
    rr: RoutineRun,
    now: datetime,
    *,
    timed_out: bool = False,
) -> RoutineRun | None:
    return record_routine_failure_or_enqueue_retry(
        session, routine, rr, now, timed_out=timed_out
    )


async def reconcile_active_routine_runs(session: AsyncSession) -> None:
    """Enforce timeouts, sync live logs/spend, and reconcile unexpected container exits."""
    now = datetime.now(UTC)
    active_runs = list(
        (
            await session.execute(
                select(RoutineRun)
                .where(col(RoutineRun.status).in_([s.value for s in _ACTIVE_CONTAINER_STATUSES]))
                .with_for_update(skip_locked=True)
            )
        )
        .scalars()
        .all()
    )
    if not active_runs:
        return

    backend_map: dict[str, Backend] = {}
    for bid in {rr.compute_backend_id for rr in active_runs if rr.compute_backend_id}:
        b_obj = await session.get(Backend, bid)
        if b_obj is not None:
            backend_map[bid] = b_obj

    io_sem = asyncio.Semaphore(8)

    async def _probe_routine_container(
        rr: RoutineRun,
    ) -> tuple[str, str, dict[str, Any] | None]:
        b_obj = backend_map.get(rr.compute_backend_id or "")
        if b_obj is None or not rr.container_id:
            return rr.id, "", None
        start_ref = rr.started_at or rr.created_at or now
        if start_ref.tzinfo is None:
            start_ref = start_ref.replace(tzinfo=UTC)
        async with io_sem:
            logs_task = fetch_docker_container_logs(
                b_obj, rr.container_id, tail_lines=400
            )
            if (now - start_ref).total_seconds() > 8:
                logs_str, info_dict = await asyncio.gather(
                    logs_task,
                    _inspect_docker_container(b_obj, rr.container_id),
                )
            else:
                logs_str = await logs_task
                info_dict = None
            return rr.id, logs_str, info_dict

    probe_results = await asyncio.gather(
        *[_probe_routine_container(rr) for rr in active_runs],
        return_exceptions=True,
    )
    probed_logs: dict[str, str] = {}
    probed_info: dict[str, dict[str, Any] | None] = {}
    for res in probe_results:
        if isinstance(res, tuple):
            rid, l_str, i_dict = res
            probed_logs[rid] = l_str
            probed_info[rid] = i_dict

    for rr in active_runs:
        routine = await session.get(Routine, rr.routine_id)
        if routine is None:
            continue
        project = (
            await session.get(Project, routine.project_id)
            if routine.project_id is not None
            else None
        )
        backend = backend_map.get(rr.compute_backend_id or "")

        if rr.status == RoutineRunStatus.RUNNING:
            await finalize_routine_run_litellm_key(
                session, rr, routine, project, delete_key=False
            )

        live_logs = probed_logs.get(rr.id, "")
        if live_logs:
            out = dict(rr.output or {})
            out["_log_tail"] = live_logs[-64000:]
            rr.output = out

        start_ref = rr.started_at or rr.created_at or now
        if start_ref.tzinfo is None:
            start_ref = start_ref.replace(tzinfo=UTC)
        timeout_delta = timedelta(minutes=max(1, routine.timeout_minutes))
        if now - start_ref > timeout_delta:
            if backend is not None and rr.container_id:
                await _stop_routine_containers(backend, rr.container_id, rr.id)
                rr.container_id = None
            await finalize_routine_run_litellm_key(
                session, rr, routine, project, delete_key=True
            )
            rr.status = RoutineRunStatus.TIMED_OUT
            if rr.started_at is None:
                rr.started_at = start_ref
            rr.finished_at = now
            rr.error = (
                f"Routine run exceeded timeout of {routine.timeout_minutes} minutes"
            )
            rr.updated_at = now
            record_routine_failure_or_enqueue_retry(
                session, routine, rr, now, timed_out=True
            )
            continue

        if backend is not None and rr.container_id and (now - start_ref).total_seconds() > 8:
            info = probed_info.get(rr.id)
            if not isinstance(info, dict):
                continue
            is_missing = bool(info.get("_missing"))
            state = info.get("State", {}) if isinstance(info.get("State"), dict) else {}
            is_running = bool(state.get("Running", True)) if not is_missing else False
            if is_missing or not is_running:
                exit_code = int(state.get("ExitCode", 1)) if not is_missing else 1
                oom_killed = bool(state.get("OOMKilled")) if not is_missing else False
                if oom_killed or exit_code == 137:
                    err_msg = (
                        "Routine container was killed due to Out-Of-Memory (OOM, exit code 137). "
                        "Increase memory_mb in Compute Backend or Project Sandbox settings."
                    )
                else:
                    err_msg = (
                        str(state.get("Error") or "")
                        or f"Routine runner container exited unexpectedly (exit code {exit_code})"
                    )
                await _stop_routine_containers(backend, rr.container_id, rr.id)
                rr.container_id = None
                await finalize_routine_run_litellm_key(
                    session, rr, routine, project, delete_key=True
                )
                rr.status = RoutineRunStatus.FAILED
                if rr.started_at is None:
                    rr.started_at = start_ref
                rr.finished_at = now
                rr.exit_code = exit_code
                rr.error = err_msg
                rr.updated_at = now
                record_routine_failure_or_enqueue_retry(
                    session, routine, rr, now, timed_out=False
                )


async def cleanup_finished_routine_run_containers(session: AsyncSession) -> None:
    """Stop and remove any lingering containers for terminal RoutineRuns."""
    terminal = [
        RoutineRunStatus.SUCCEEDED.value,
        RoutineRunStatus.FAILED.value,
        RoutineRunStatus.CANCELLED.value,
        RoutineRunStatus.TIMED_OUT.value,
        RoutineRunStatus.SKIPPED.value,
    ]
    rows = list(
        (
            await session.execute(
                select(RoutineRun).where(
                    col(RoutineRun.status).in_(terminal),
                    col(RoutineRun.container_id).is_not(None),
                )
            )
        )
        .scalars()
        .all()
    )
    for rr in rows:
        routine = await session.get(Routine, rr.routine_id)
        project = (
            await session.get(Project, routine.project_id)
            if (routine and routine.project_id)
            else None
        )
        if routine is not None:
            await finalize_routine_run_litellm_key(
                session, rr, routine, project, delete_key=True
            )
        backend = (
            await session.get(Backend, rr.compute_backend_id)
            if rr.compute_backend_id
            else None
        )
        if backend is not None and rr.container_id:
            logs = await fetch_docker_container_logs(backend, rr.container_id)
            if logs:
                out = dict(rr.output or {})
                out["_log_tail"] = logs[-64000:]
                rr.output = out
            await _stop_routine_containers(backend, rr.container_id, rr.id)
        rr.container_id = None
        rr.updated_at = datetime.now(UTC)


async def _probe_project_repo_heads(
    session: AsyncSession, project: Project, ref_override: str | None
) -> dict[str, str] | None:
    """Probe current remote/local branch HEAD SHAs via `git ls-remote` without leaking PATs on argv."""
    repo_rows = list(
        (
            await session.execute(
                select(ProjectRepository)
                .where(ProjectRepository.project_id == project.id)
                .order_by(col(ProjectRepository.is_primary).desc())
            )
        )
        .scalars()
        .all()
    )
    if not repo_rows:
        return None
    heads: dict[str, str] = {}
    for r in repo_rows:
        git_backend = await session.get(Backend, r.backend_id)
        if git_backend is None or not git_backend.enabled:
            return None
        raw_branch = (
            ref_override.strip()
            if (ref_override and ref_override.strip() and r.is_primary)
            else r.default_branch
        )
        try:
            branch = validate_refname(raw_branch)
        except Exception:
            return None

        provider_low = (git_backend.provider or "").strip().lower()
        if provider_low == "local":
            try:
                bare_path = resolve_local_bare_repo_path(r.full_name)
            except Exception:
                return None
            if not bare_path.is_dir():
                return None
            target_remote = str(bare_path)
            _, git_env = _prepare_clean_git_url_and_env(target_remote)
        else:
            b_secrets = decrypt_secrets(git_backend.secrets_encrypted)
            tok = await resolve_git_backend_token(
                git_backend,
                b_secrets,
                repo_full_names=[r.full_name],
                write_access=False,
            )
            auth_url, _ = _build_git_urls(git_backend, r.full_name, tok)
            target_remote, git_env = _prepare_clean_git_url_and_env(auth_url)

        proc: asyncio.subprocess.Process | None = None
        try:
            proc = await asyncio.create_subprocess_exec(
                "git",
                *_SAFE_CLI_GIT_ARGS,
                "ls-remote",
                "--",
                target_remote,
                f"refs/heads/{branch}",
                env=git_env,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,
            )
            async with asyncio.timeout(8.0):
                out_bytes, _ = await proc.communicate()
            if proc.returncode != 0:
                return None
            line = out_bytes.decode("utf-8", errors="replace").strip().splitlines()
            if not line:
                return None
            sha = line[0].split()[0].strip()
            if len(sha) < 7:
                return None
            heads[r.full_name] = sha
        except Exception:
            return None
        finally:
            if proc is not None and proc.returncode is None:
                with suppress(ProcessLookupError, OSError):
                    proc.kill()
                with suppress(Exception):
                    await proc.wait()
    return heads if heads else None


async def enqueue_due_routines(session: AsyncSession) -> int:
    """Check due cron schedules, advance `next_run_at`, and enqueue `RoutineRun` rows."""
    now = datetime.now(UTC)
    due_routines = list(
        (
            await session.execute(
                select(Routine)
                .where(
                    col(Routine.enabled).is_(True),
                    col(Routine.archived_at).is_(None),
                    col(Routine.next_run_at).is_not(None),
                    col(Routine.next_run_at) <= now,
                )
                .order_by(col(Routine.next_run_at).asc())
                .with_for_update(skip_locked=True)
            )
        )
        .scalars()
        .all()
    )
    if not due_routines:
        return 0

    enqueued = 0
    for routine in due_routines:
        # Always advance next_run_at first so a skipped/blocked tick doesn't busy-loop
        try:
            routine.next_run_at = compute_next_run_at(
                routine.schedule_cron, routine.timezone, after=now
            )
        except Exception:
            routine.next_run_at = None
            routine.enabled = False
        routine.updated_at = now

        project: Project | None = None
        if routine.project_id is not None:
            project = await session.get(Project, routine.project_id)
            if project is None or project.archived_at is not None:
                continue
            rem_budget = await compute_project_remaining_monthly_budget(
                session, project
            )
            if rem_budget is not None and rem_budget <= Decimal("0"):
                continue

        agent = await session.get(Agent, routine.agent_id)
        if agent is None or agent.archived_at is not None or not agent.enabled:
            continue

        active_runs = list(
            (
                await session.execute(
                    select(RoutineRun).where(
                        RoutineRun.routine_id == routine.id,
                        col(RoutineRun.status).in_(
                            [s.value for s in ROUTINE_RUN_ACTIVE_STATUSES]
                        ),
                    )
                )
            )
            .scalars()
            .all()
        )
        if active_runs:
            if routine.overlap_policy == RoutineOverlapPolicy.SKIP:
                continue
            if routine.overlap_policy == RoutineOverlapPolicy.QUEUE_ONE and any(
                r.status == RoutineRunStatus.QUEUED for r in active_runs
            ):
                continue
            if routine.overlap_policy == RoutineOverlapPolicy.CANCEL_PREVIOUS:
                for prev in active_runs:
                    if prev.compute_backend_id and prev.container_id:
                        b_obj = await session.get(Backend, prev.compute_backend_id)
                        if b_obj is not None:
                            await _stop_routine_containers(
                                b_obj, prev.container_id, prev.id
                            )
                            prev.container_id = None
                    await finalize_routine_run_litellm_key(
                        session, prev, routine, project, delete_key=True
                    )
                    prev.status = RoutineRunStatus.CANCELLED
                    prev.finished_at = now
                    prev.updated_at = now
                    record(
                        session,
                        type=ActivityType.ROUTINE_RUN_CANCELLED,
                        actor_type=ActorType.SYSTEM,
                        actor_id=None,
                        project_id=routine.project_id,
                        data={
                            "routine_id": routine.id,
                            "routine_name": routine.name,
                            "routine_run_id": prev.id,
                            "reason": "overlap_cancel_previous",
                        },
                    )

        # $0 Idle-Repo Optimization: skip container spawn if repo HEADs match last green watermark
        if (
            routine.skip_if_repo_unchanged
            and project is not None
            and routine.workspace_mode != RoutineWorkspaceMode.NO_REPO
        ):
            wm_heads = (routine.state_watermark or {}).get("last_repo_heads")
            if isinstance(wm_heads, dict) and wm_heads:
                live_heads = await _probe_project_repo_heads(
                    session, project, routine.ref
                )
                if live_heads is not None and live_heads == wm_heads:
                    skipped_rr = RoutineRun(
                        routine_id=routine.id,
                        project_id=routine.project_id,
                        trigger=RoutineTrigger.SCHEDULED,
                        attempt=1,
                        agent_id=agent.id,
                        runtime=agent.runtime,
                        model=agent.model,
                        inputs=resolve_routine_inputs(routine.input_schema, None),
                        ref=routine.ref,
                        status=RoutineRunStatus.SKIPPED,
                        outcome=RoutineOutcome.NOMINAL,
                        summary_markdown=(
                            "Skipped scheduled execution: repository `HEAD` commits are unchanged "
                            "since the last successful routine run."
                        ),
                        started_at=now,
                        finished_at=now,
                        created_at=now,
                        updated_at=now,
                    )
                    session.add(skipped_rr)
                    await session.flush()
                    routine.last_run_at = now
                    routine.last_run_status = RoutineRunStatus.SKIPPED
                    routine.last_outcome = RoutineOutcome.NOMINAL
                    record(
                        session,
                        type=ActivityType.ROUTINE_RUN_SKIPPED,
                        actor_type=ActorType.SYSTEM,
                        actor_id=None,
                        project_id=routine.project_id,
                        data={
                            "routine_id": routine.id,
                            "routine_name": routine.name,
                            "routine_run_id": skipped_rr.id,
                            "reason": "repo_unchanged",
                        },
                    )
                    continue

        rr = RoutineRun(
            routine_id=routine.id,
            project_id=routine.project_id,
            trigger=RoutineTrigger.SCHEDULED,
            attempt=1,
            agent_id=agent.id,
            runtime=agent.runtime,
            model=agent.model,
            inputs=resolve_routine_inputs(routine.input_schema, None),
            ref=routine.ref,
            status=RoutineRunStatus.QUEUED,
            created_at=now,
            updated_at=now,
        )
        session.add(rr)
        enqueued += 1

    return enqueued


async def _select_routine_compute_backend(
    session: AsyncSession,
    rr: RoutineRun,
    project: Project | None,
    compute_backends: list[Backend],
    active_by_backend: dict[str, int],
) -> Backend | None:
    candidates = (
        [b for b in compute_backends if b.id == rr.compute_backend_id]
        if rr.compute_backend_id
        else list(compute_backends)
    )
    if project is not None and project.backends_restricted:
        allowed_bids = set(
            (
                await session.execute(
                    select(ProjectBackend.backend_id).where(
                        ProjectBackend.project_id == project.id
                    )
                )
            )
            .scalars()
            .all()
        )
        candidates = [b for b in candidates if b.id in allowed_bids]

    eligible: list[Backend] = []
    for b in candidates:
        if not b.enabled or b.health == BackendHealth.UNREACHABLE:
            continue
        if b.capacity is not None and active_by_backend[b.id] >= b.capacity:
            continue
        if b.access_restricted:
            grant = await session.get(AgentBackend, (b.id, rr.agent_id))
            if grant is None:
                continue
        eligible.append(b)
    if not eligible:
        return None
    eligible.sort(
        key=lambda b: (
            0 if b.health == BackendHealth.HEALTHY else 1,
            active_by_backend.get(b.id, 0) / max(1, b.capacity or 100),
            b.id,
        )
    )
    return eligible[0]


async def dispatch_queued_routine_runs(session: AsyncSession) -> int:
    """Dispatch queued RoutineRuns while sharing concurrency limits with Seed Runs."""
    org = await session.get(OrgSettings, 1)

    compute_backends = list(
        (
            await session.execute(
                select(Backend)
                .where(
                    Backend.type == BackendType.COMPUTE,
                    col(Backend.enabled).is_(True),
                )
                .order_by(col(Backend.created_at).asc())
            )
        )
        .scalars()
        .all()
    )
    if not compute_backends:
        return 0

    cap = await load_active_runner_capacity(session, org, compute_backends)
    max_global = cap.max_global
    default_project_cap = cap.default_project_cap
    global_active = cap.global_active
    if global_active >= max_global:
        return 0

    active_by_project = cap.active_by_project
    active_by_backend = cap.active_by_backend
    active_by_routine = cap.active_by_routine

    queued_seed_count = len(
        (
            await session.execute(
                select(Run.id).where(Run.status == RunStatus.QUEUED).limit(5)
            )
        ).all()
    )

    queued_rrs = list(
        (
            await session.execute(
                select(RoutineRun)
                .where(RoutineRun.status == RoutineRunStatus.QUEUED)
                .order_by(
                    # Manual / API triggers ahead of scheduled background runs
                    (col(RoutineRun.trigger) == RoutineTrigger.SCHEDULED.value).asc(),
                    col(RoutineRun.created_at).asc(),
                )
            )
        )
        .scalars()
        .all()
    )
    if not queued_rrs:
        return 0

    dispatched = 0
    for cand_rr in queued_rrs:
        routine = await session.get(Routine, cand_rr.routine_id)
        if routine is None or routine.archived_at is not None:
            cancel_now = datetime.now(UTC)
            cand_rr.status = RoutineRunStatus.CANCELLED
            cand_rr.finished_at = cancel_now
            cand_rr.updated_at = cancel_now
            await session.commit()
            continue
        project = (
            await session.get(Project, routine.project_id)
            if routine.project_id is not None
            else None
        )
        if routine.project_id is not None and (project is None or project.archived_at is not None):
            cancel_now = datetime.now(UTC)
            cand_rr.status = RoutineRunStatus.CANCELLED
            cand_rr.finished_at = cancel_now
            cand_rr.updated_at = cancel_now
            await session.commit()
            continue

        if global_active >= max_global:
            break
        # Scheduled background routines yield the last global slot if Seed pipeline runs are waiting
        if (
            cand_rr.trigger == RoutineTrigger.SCHEDULED
            and queued_seed_count > 0
            and (max_global - global_active) <= queued_seed_count
        ):
            continue
        if active_by_routine[cand_rr.routine_id] >= 1:
            continue

        if project is not None:
            proj_limit = (
                project.max_concurrent_runs
                if project.max_concurrent_runs is not None
                else default_project_cap
            )
            if proj_limit > 0 and active_by_project[project.id] >= proj_limit:
                continue

        locked_rr = (
            await session.execute(
                select(RoutineRun)
                .where(
                    RoutineRun.id == cand_rr.id,
                    RoutineRun.status == RoutineRunStatus.QUEUED,
                )
                .with_for_update(skip_locked=True)
            )
        ).scalar_one_or_none()
        if locked_rr is None:
            continue

        try:
            await resolve_models_backend_for_routine_run(
                session, locked_rr, routine, project
            )
        except Exception as exc:
            logger.debug("RoutineRun %s waiting for Inference backend: %s", locked_rr.id, exc)
            continue

        compute_backend = await _select_routine_compute_backend(
            session, locked_rr, project, compute_backends, active_by_backend
        )
        if compute_backend is None:
            continue

        ttl_seconds = max(3600, routine.timeout_minutes * 60 + 600)
        p_tok = create_run_token(locked_rr.id, ttl_seconds=ttl_seconds, scope="routine_prepare")
        a_tok = create_run_token(locked_rr.id, ttl_seconds=ttl_seconds, scope="routine_agent")
        f_tok = create_run_token(locked_rr.id, ttl_seconds=ttl_seconds, scope="routine_finalize")

        now = datetime.now(UTC)
        locked_rr.status = RoutineRunStatus.STARTING
        locked_rr.compute_backend_id = compute_backend.id
        locked_rr.updated_at = now
        await session.commit()

        try:
            cid = await spawn_docker_routine_container(
                backend=compute_backend,
                routine_run=locked_rr,
                routine=routine,
                project=project,
                prepare_token=p_tok,
                agent_token=a_tok,
                finalize_token=f_tok,
                ttl_seconds=ttl_seconds,
            )
            with suppress(Exception):
                await session.refresh(locked_rr)
            locked_rr.container_id = cid
            locked_rr.updated_at = datetime.now(UTC)
            await session.commit()

            global_active += 1
            active_by_routine[routine.id] += 1
            if project is not None:
                active_by_project[project.id] += 1
            active_by_backend[compute_backend.id] += 1
            dispatched += 1
        except Exception as exc:
            logger.error("Failed to spawn routine container for %s: %s", locked_rr.id, exc)
            with suppress(Exception):
                await _stop_routine_containers(compute_backend, None, locked_rr.id)
            with suppress(Exception):
                await session.refresh(locked_rr)
            with suppress(Exception):
                await session.refresh(routine)

            if isinstance(exc, RunnerPreparePhaseError):
                fail_now = datetime.now(UTC)
                out = dict(locked_rr.output or {})
                if exc.log_tail:
                    out["_log_tail"] = exc.log_tail[-64000:]
                locked_rr.output = out
                locked_rr.status = RoutineRunStatus.FAILED
                locked_rr.started_at = now
                locked_rr.finished_at = fail_now
                locked_rr.exit_code = exc.exit_code
                locked_rr.error = str(exc)
                locked_rr.updated_at = fail_now
                record_routine_failure_or_enqueue_retry(
                    session, routine, locked_rr, fail_now, timed_out=False
                )
                await session.commit()
            else:
                locked_rr.status = RoutineRunStatus.QUEUED
                locked_rr.error = str(exc)
                locked_rr.updated_at = datetime.now(UTC)
                await session.commit()

    return dispatched


async def reconcile_and_dispatch_routines(session: AsyncSession) -> int:
    """Run the full Routine scheduler pass within an active DB session."""
    await reconcile_active_routine_runs(session)
    await cleanup_finished_routine_run_containers(session)
    await enqueue_due_routines(session)
    return await dispatch_queued_routine_runs(session)
