from __future__ import annotations

import time

import typer
from gitseed_common.schemas import RunResponse

from gitseed_cli.client import CLIError
from gitseed_cli.commands.log_stream import (
    clamp_routine_log_tail,
    clamp_stage_log_tail,
    is_routine_target,
    resolve_active_routine_run_id,
    resolve_routine_run_for_logs,
    stream_routine_run_logs,
    stream_stage_run_logs,
)
from gitseed_cli.commands.resources.common import _res_client, _res_opts
from gitseed_cli.formatting import (
    console,
    dump_json,
    print_events_table,
    render_seed_diff,
)


def logs_cmd(
    ctx: typer.Context,
    target: str = typer.Argument(
        ...,
        help=(
            "Run ID (run_... / rrn_...), routine ref (rtn_..., slug, project/slug), "
            "or seed reference (<project>#<number>)."
        ),
    ),
    follow: bool = typer.Option(
        False, "-f", "--follow", help="Follow logs until the active run completes."
    ),
    tail: int | None = typer.Option(
        None, "--tail", help="Show only the last N characters of logs."
    ),
    poll_interval: float = typer.Option(
        2.0, "--poll-interval", hidden=True, help="Polling interval in seconds."
    ),
) -> None:
    """Print output and logs for a stage run, seed, or routine run."""
    opts = _res_opts(ctx)
    client = _res_client(ctx)
    cleaned_target = target.strip()

    if is_routine_target(cleaned_target):
        rrn_id, cached_rrn = resolve_routine_run_for_logs(
            client, cleaned_target, project_override=opts.project
        )
        stream_routine_run_logs(
            client,
            rrn_id,
            cached_rrn=cached_rrn,
            follow=follow,
            tail=tail,
            poll_interval=poll_interval,
            output_fmt=opts.output.lower(),
        )
        return

    if cleaned_target.startswith("run_"):
        run_id = cleaned_target
        cached_run: RunResponse | None = None
    else:
        sd = client.get_seed(target, project_override=opts.project)
        runs = client.list_runs(seed_id=sd.id, limit=1)
        if not runs:
            raise CLIError(f"No runs found for seed {target} ({sd.id}).")
        run_id = runs[0].id
        cached_run = runs[0]

    stream_stage_run_logs(
        client,
        run_id,
        cached_run=cached_run,
        follow=follow,
        tail=tail,
        poll_interval=poll_interval,
        output_fmt=opts.output.lower(),
    )


def diff_cmd(
    ctx: typer.Context,
    seed_ref: str = typer.Argument(..., help="Seed reference (<project>#<number> or sed_...)."),
    repo_id: int | None = typer.Option(None, "--repo-id", help="Optional repository ID."),
) -> None:
    """Show Git branch commit history, file stats, and unified diff for a seed."""
    opts = _res_opts(ctx)
    client = _res_client(ctx)
    changes = client.get_seed_changes(seed_ref, repo_id=repo_id, project_override=opts.project)
    if opts.output == "json":
        dump_json(changes)
        return
    render_seed_diff(changes)


def events_cmd(
    ctx: typer.Context,
    seed: str | None = typer.Option(
        None, "-s", "--seed", help="Filter activity events by seed reference."
    ),
    limit: int = typer.Option(50, "--limit", "-n", help="Maximum events to show."),
    watch: bool = typer.Option(False, "-w", "--watch", help="Watch for new activity events."),
    poll_interval: float = typer.Option(
        2.5, "--poll-interval", hidden=True, help="Polling interval in seconds."
    ),
) -> None:
    """View the activity audit trail for a project or seed."""
    opts = _res_opts(ctx)
    client = _res_client(ctx)

    seed_id: str | None = None
    proj_id: str | None = None
    if seed:
        sd = client.get_seed(seed, project_override=opts.project)
        seed_id = sd.id
        if opts.project:
            proj_id = (
                opts.project
                if opts.project.startswith("prj_")
                else client.get_project(opts.project).id
            )
        else:
            proj_id = sd.project_id
    elif opts.project or client.default_project:
        raw_proj = opts.project or client.default_project or ""
        proj_id = (
            raw_proj if raw_proj.startswith("prj_") else client.get_project(raw_proj).id
        )

    events = client.list_activity(project_id=proj_id, seed_id=seed_id, limit=limit)
    if opts.output == "json":
        dump_json(events)
        return

    print_events_table(events)
    seen_ids = {e.id for e in events}

    try:
        while watch:
            time.sleep(poll_interval)
            latest = client.list_activity(project_id=proj_id, seed_id=seed_id, limit=20)
            new_events = [e for e in reversed(latest) if e.id not in seen_ids]
            if new_events:
                print_events_table(new_events)
                seen_ids.update(e.id for e in new_events)
    except KeyboardInterrupt:
        console.print("[dim]Stopped watching events.[/dim]")


__all__ = [
    "clamp_routine_log_tail",
    "clamp_stage_log_tail",
    "diff_cmd",
    "events_cmd",
    "is_routine_target",
    "logs_cmd",
    "resolve_active_routine_run_id",
    "resolve_routine_run_for_logs",
    "stream_routine_run_logs",
    "stream_stage_run_logs",
]
