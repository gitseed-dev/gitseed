from __future__ import annotations

import time
from collections.abc import Callable, Collection
from typing import Any

from gitseed_common.enums import ROUTINE_RUN_ACTIVE_STATUSES, RUN_ACTIVE_STATUSES
from gitseed_common.schemas import RoutineRunResponse, RunResponse

from gitseed_cli.client import CLIError, GitSeedClient
from gitseed_cli.formatting import (
    console,
    dump_json,
    escape,
    extract_log_tail_delta,
    sanitize_terminal,
)


def clamp_stage_log_tail(tail: int | None) -> int:
    return max(50, min(5000, tail if tail is not None else 4000))


def clamp_routine_log_tail(tail: int | None) -> int:
    return max(50, min(20000, tail if tail is not None else 4000))


def is_routine_target(cleaned: str) -> bool:
    """Return True if target refers to a routine or routine run rather than a seed/stage run."""
    if cleaned.startswith(("rrn_", "rtn_")):
        return True
    return not (
        cleaned.startswith(("run_", "sed_")) or "#" in cleaned or cleaned.isdigit()
    )


def resolve_active_routine_run_id(
    client: GitSeedClient,
    target: str,
    *,
    project_override: str | None = None,
) -> str:
    """Resolve an active routine run ID (rrn_...) from an rrn_ ID or routine ref."""
    cleaned = target.strip()
    if cleaned.startswith("rrn_"):
        return cleaned
    rtn_id = client.resolve_routine_ref(cleaned, project_override=project_override)
    rtn = client.get_routine(rtn_id)
    if rtn.active_run_id:
        return rtn.active_run_id
    rruns = client.list_routine_runs(rtn.id, limit=10)
    active_rrn = next(
        (r for r in rruns if r.status in ROUTINE_RUN_ACTIVE_STATUSES), None
    )
    if active_rrn is None:
        raise CLIError(f"No active run found for routine {rtn.slug} ({rtn.id}).")
    return active_rrn.id


def resolve_routine_run_for_logs(
    client: GitSeedClient,
    target: str,
    *,
    project_override: str | None = None,
) -> tuple[str, RoutineRunResponse | None]:
    """Resolve (rrn_id, cached_rrn) from an rrn_ ID or routine ref (active or latest run)."""
    cleaned = target.strip()
    if cleaned.startswith("rrn_"):
        return cleaned, None
    rtn_id = client.resolve_routine_ref(cleaned, project_override=project_override)
    rtn = client.get_routine(rtn_id)
    if rtn.active_run_id:
        return rtn.active_run_id, None
    rruns = client.list_routine_runs(rtn.id, limit=1)
    if not rruns:
        raise CLIError(f"No runs found for routine {target} ({rtn.id}).")
    return rruns[0].id, rruns[0]


def _format_run_fallback(run: RunResponse) -> str:
    lines: list[str] = []
    out = run.output or {}
    log_tail = out.get("log_tail")
    summary = out.get("summary_comment")
    if isinstance(log_tail, str) and log_tail.strip():
        lines.append(log_tail if log_tail.endswith("\n") else f"{log_tail}\n")
    elif isinstance(summary, str) and summary.strip():
        lines.append(summary if summary.endswith("\n") else f"{summary}\n")
    if run.error:
        err_line = f"ERROR: {run.error}"
        if err_line not in "".join(lines):
            lines.append(f"{err_line}\n")
    return "".join(lines)


def _format_routine_run_fallback(rrn: RoutineRunResponse) -> str:
    lines: list[str] = []
    if rrn.summary_markdown and rrn.summary_markdown.strip():
        sm = rrn.summary_markdown
        lines.append(sm if sm.endswith("\n") else f"{sm}\n")
    if rrn.error:
        err_line = f"ERROR: {rrn.error}"
        if err_line not in "".join(lines):
            lines.append(f"{err_line}\n")
    return "".join(lines)


def _stream_polled_logs(
    *,
    run_id: str,
    fetch_poll: Callable[[], tuple[str, Any, bool]],
    fetch_fallback: Callable[[bool], tuple[str, Any]],
    active_statuses: Collection[Any],
    follow: bool,
    poll_interval: float,
    output_fmt: str,
    empty_message_fn: Callable[[Any], str],
) -> None:
    """Shared log streaming engine for stage runs and routine runs."""
    if output_fmt == "json":
        latest_chunk = ""
        last_status: Any = "unknown"
        first_iter = True
        try:
            while True:
                chunk, status, used_logs_ep = fetch_poll()
                last_status = status
                if not chunk.strip() and (
                    not used_logs_ep or status not in active_statuses or not follow
                ):
                    fb_chunk, fb_status = fetch_fallback(not first_iter)
                    last_status = fb_status
                    if fb_chunk:
                        chunk = fb_chunk
                latest_chunk = chunk
                if not follow or last_status not in active_statuses:
                    break
                first_iter = False
                time.sleep(poll_interval)
        except KeyboardInterrupt:
            pass
        dump_json({"run_id": run_id, "status": last_status, "log_tail": latest_chunk})
        return

    printed = ""
    ended_with_newline = True
    last_status = "unknown"
    first_iter = True

    try:
        while True:
            chunk, status, used_logs_ep = fetch_poll()
            last_status = status
            if not chunk.strip() and (
                not used_logs_ep or status not in active_statuses or not follow
            ):
                fb_chunk, fb_status = fetch_fallback(not first_iter)
                last_status = fb_status
                if fb_chunk:
                    chunk = fb_chunk
            elif (
                used_logs_ep
                and str(status).lower() in {"failed", "blocked", "timed_out"}
                and "ERROR:" not in chunk
            ):
                fb_chunk, fb_status = fetch_fallback(not first_iter)
                last_status = fb_status
                for line in fb_chunk.splitlines(keepends=True):
                    if line.startswith("ERROR: ") and line.strip() not in chunk:
                        if not chunk.endswith("\n"):
                            chunk += "\n"
                        chunk += line

            delta = extract_log_tail_delta(printed, chunk)
            if delta:
                console.print(
                    sanitize_terminal(delta), end="", markup=False, highlight=False
                )
                ended_with_newline = delta.endswith("\n")
            if chunk:
                printed = chunk

            if not follow or last_status not in active_statuses:
                break
            first_iter = False
            time.sleep(poll_interval)
    except KeyboardInterrupt:
        if printed and not ended_with_newline:
            console.print()
        console.print("[dim]Stopped following logs.[/dim]")
        return

    if printed:
        if not ended_with_newline:
            console.print()
    else:
        console.print(empty_message_fn(last_status))


def stream_stage_run_logs(
    client: GitSeedClient,
    run_id: str,
    *,
    cached_run: RunResponse | None = None,
    follow: bool = False,
    tail: int | None = None,
    poll_interval: float = 2.0,
    output_fmt: str = "table",
) -> None:
    clamped_tail = clamp_stage_log_tail(tail)
    run_holder: list[RunResponse | None] = [cached_run]

    def _poll() -> tuple[str, Any, bool]:
        try:
            res = client.get_run_logs(run_id, tail=clamped_tail)
            chunk = res.log_tail or ""
            if chunk.strip() and run_holder[0] is not None and run_holder[0].error:
                err_str = f"ERROR: {run_holder[0].error}"
                if err_str not in chunk:
                    chunk = (chunk if chunk.endswith("\n") else f"{chunk}\n") + f"{err_str}\n"
            return chunk, res.status, True
        except CLIError:
            cur = run_holder[0]
            return "", (cur.status if cur is not None else "unknown"), False

    def _fallback(force_refresh: bool) -> tuple[str, Any]:
        if force_refresh or run_holder[0] is None:
            run_holder[0] = client.get_run(run_id)
        cur = run_holder[0]
        assert cur is not None
        return _format_run_fallback(cur), cur.status

    def _empty_msg(status: Any) -> str:
        cur = run_holder[0] or client.get_run(run_id)
        return (
            f"[dim]Run {escape(cur.id)} ({escape(str(cur.stage))}) status: "
            f"{escape(str(status))} (no log output recorded).[/dim]"
        )

    _stream_polled_logs(
        run_id=run_id,
        fetch_poll=_poll,
        fetch_fallback=_fallback,
        active_statuses=RUN_ACTIVE_STATUSES,
        follow=follow,
        poll_interval=poll_interval,
        output_fmt=output_fmt,
        empty_message_fn=_empty_msg,
    )


def stream_routine_run_logs(
    client: GitSeedClient,
    rrn_id: str,
    *,
    cached_rrn: RoutineRunResponse | None = None,
    follow: bool = False,
    tail: int | None = None,
    poll_interval: float = 2.0,
    output_fmt: str = "table",
) -> None:
    clamped_tail = clamp_routine_log_tail(tail)
    rrn_holder: list[RoutineRunResponse | None] = [cached_rrn]

    def _poll() -> tuple[str, Any, bool]:
        try:
            res = client.get_routine_run_logs(rrn_id, tail=clamped_tail)
            chunk = res.log_tail or ""
            if chunk.strip() and rrn_holder[0] is not None and rrn_holder[0].error:
                err_str = f"ERROR: {rrn_holder[0].error}"
                if err_str not in chunk:
                    chunk = (chunk if chunk.endswith("\n") else f"{chunk}\n") + f"{err_str}\n"
            return chunk, res.status, True
        except CLIError:
            cur = rrn_holder[0]
            return "", (cur.status if cur is not None else "unknown"), False

    def _fallback(force_refresh: bool) -> tuple[str, Any]:
        if force_refresh or rrn_holder[0] is None:
            try:
                rrn_holder[0] = client.get_routine_run(rrn_id)
            except CLIError:
                return "", "unknown"
        cur = rrn_holder[0]
        assert cur is not None
        return _format_routine_run_fallback(cur), cur.status

    def _empty_msg(status: Any) -> str:
        return (
            f"[dim]Routine run {escape(rrn_id)} status: "
            f"{escape(str(status))} (no log output recorded).[/dim]"
        )

    _stream_polled_logs(
        run_id=rrn_id,
        fetch_poll=_poll,
        fetch_fallback=_fallback,
        active_statuses=ROUTINE_RUN_ACTIVE_STATUSES,
        follow=follow,
        poll_interval=poll_interval,
        output_fmt=output_fmt,
        empty_message_fn=_empty_msg,
    )
