from __future__ import annotations

from decimal import Decimal
from typing import Any

import typer
from gitseed_common.enums import (
    RoutineGitSeedMCPMode,
    RoutineSeedStartMode,
    RoutineWorkspaceMode,
)
from gitseed_common.schemas import (
    CreateRoutineRequest,
    TriggerRoutineRunRequest,
    UpdateRoutineRequest,
)
from rich.panel import Panel
from rich.table import Table

from gitseed_cli.client import CLIError
from gitseed_cli.commands.log_stream import (
    resolve_active_routine_run_id,
    resolve_routine_run_for_logs,
    stream_routine_run_logs,
)
from gitseed_cli.commands.resources.common import agent_handle_map, project_slug_map
from gitseed_cli.config import get_opts, make_client
from gitseed_cli.formatting import (
    console,
    dump_json,
    escape,
    fmt_dt,
    fmt_money,
    print_routine_runs_table,
    print_routines_table,
)

routine_app = typer.Typer(
    name="routine",
    help="Manage scheduled and on-demand agent routines and inspect routine runs.",
    no_args_is_help=True,
)


def _parse_kv_inputs(pairs: list[str] | None) -> dict[str, Any]:
    if not pairs:
        return {}
    out: dict[str, Any] = {}
    for item in pairs:
        if "=" not in item:
            raise CLIError(f"Invalid --input '{item}'. Expected key=value.")
        key, raw_val = item.split("=", 1)
        clean_key = key.strip()
        if not clean_key:
            raise CLIError(f"Invalid --input '{item}'. Key cannot be empty.")
        lowered = raw_val.strip().lower()
        if lowered in ("true", "false"):
            out[clean_key] = lowered == "true"
        else:
            out[clean_key] = raw_val
    return out


@routine_app.command("list")
@routine_app.command("ls", hidden=True)
def routine_list_cmd(
    ctx: typer.Context,
    all_projects: bool = typer.Option(
        False,
        "-A",
        "--all-projects",
        help="List routines across all accessible projects.",
    ),
    needs_attention: bool = typer.Option(
        False,
        "--needs-attention",
        help="Filter to routines with findings or failed executions.",
    ),
    include_archived: bool = typer.Option(
        False,
        "--include-archived",
        help="Include archived routines.",
    ),
) -> None:
    """List scheduled and on-demand routines."""
    opts = get_opts(ctx)
    client = make_client(ctx)
    target_project = None if all_projects else (opts.project or client.default_project)

    routines = client.list_routines(
        project_id=target_project,
        needs_attention=needs_attention,
        include_archived=include_archived,
    )
    if opts.output == "json":
        dump_json(routines)
        return

    if not routines:
        console.print("[dim]No routines found.[/dim]")
        return

    wide = opts.output == "wide"
    print_routines_table(
        routines,
        agent_handles=agent_handle_map(client),
        project_slugs=project_slug_map(client) if wide else None,
        wide=wide,
        show_id=True,
    )


@routine_app.command("get")
def routine_get_cmd(
    ctx: typer.Context,
    routine_id: str = typer.Argument(
        ..., help="Routine ID (rtn_...), slug, or <project>/<slug>."
    ),
) -> None:
    """Show details and schedule metadata for a routine."""
    opts = get_opts(ctx)
    client = make_client(ctx)
    resolved_id = client.resolve_routine_ref(routine_id, project_override=opts.project)
    r = client.get_routine(resolved_id)
    if opts.output == "json":
        dump_json(r)
        return

    meta = Table.grid(padding=(0, 2))
    meta.add_column(style="dim")
    meta.add_column()
    meta.add_row("ID:", escape(r.id))
    meta.add_row("Slug:", escape(r.slug))
    meta.add_row(
        "State:", "Archived" if r.archived_at else ("Enabled" if r.enabled else "Paused")
    )
    meta.add_row("Agent:", escape(r.agent_id))
    meta.add_row("Workspace:", escape(r.workspace_mode.value))
    meta.add_row("GitSeed MCP:", escape(r.gitseed_mcp_mode.value))
    meta.add_row("Seed Start:", escape(r.seed_start_mode.value))
    meta.add_row("Schedule:", f"{escape(r.schedule_summary)} ({escape(r.timezone)})")
    meta.add_row(
        "Next Run:",
        escape(fmt_dt(r.next_run_at)) if r.enabled and r.next_run_at else "—",
    )
    meta.add_row("Total Runs:", f"{r.total_runs} ({fmt_money(r.total_cost)})")
    console.print(Panel(meta, title=f"[bold]{escape(r.name)}[/bold]", expand=False))


@routine_app.command("create")
def routine_create_cmd(
    ctx: typer.Context,
    name: str = typer.Argument(..., help="Human-readable routine name."),
    agent: str = typer.Option(..., "--agent", "-a", help="Agent ID or @handle."),
    prompt: str = typer.Option(..., "--prompt", help="Routine instructions / prompt."),
    cron: str | None = typer.Option(
        None,
        "--cron",
        help="5-field cron expression or @macro (omit for on-demand only).",
    ),
    timezone: str = typer.Option(
        "UTC",
        "--timezone",
        "--tz",
        help="IANA timezone name for cron evaluation.",
    ),
    description: str = typer.Option("", "--description", help="Optional routine description."),
    workspace_mode: RoutineWorkspaceMode | None = typer.Option(
        None,
        "--workspace-mode",
        help="Workspace access mode (no_repo | read_only | branch_pr).",
    ),
    mcp_mode: RoutineGitSeedMCPMode = typer.Option(
        RoutineGitSeedMCPMode.INHERIT,
        "--mcp-mode",
        help="Built-in GitSeed MCP access (inherit | off | read_only | triage_write).",
    ),
    seed_start_mode: RoutineSeedStartMode = typer.Option(
        RoutineSeedStartMode.STAGED,
        "--seed-start-mode",
        help="Start mode for MCP-created seeds (staged | auto_start | inherit_project).",
    ),
    max_seeds: int = typer.Option(
        3,
        "--max-seeds",
        help="Maximum seeds a single triage_write run may plant (0-20).",
    ),
    ref: str | None = typer.Option(
        None,
        "--ref",
        help="Optional git branch or ref to inspect.",
    ),
    max_cost: float | None = typer.Option(
        None,
        "--max-cost",
        help="Optional per-run USD cost cap.",
    ),
    paused: bool = typer.Option(
        False,
        "--paused",
        help="Create the routine in paused (disabled) state.",
    ),
    org: bool = typer.Option(
        False,
        "--org",
        help="Create an organization-wide routine (project_id=None, workspace_mode=no_repo).",
    ),
) -> None:
    """Create a scheduled or on-demand agent routine."""
    opts = get_opts(ctx)
    client = make_client(ctx)

    resolved_proj_id: str | None = None
    effective_workspace = workspace_mode
    if org:
        if opts.project:
            raise CLIError("Cannot combine --org with -p/--project.")
        if workspace_mode is not None and workspace_mode != RoutineWorkspaceMode.NO_REPO:
            raise CLIError(
                "Organization-wide routines (--org) require --workspace-mode no_repo."
            )
        effective_workspace = RoutineWorkspaceMode.NO_REPO
    else:
        raw_proj = opts.project or client.default_project
        if raw_proj:
            resolved_proj_id = (
                raw_proj if raw_proj.startswith("prj_") else client.get_project(raw_proj).id
            )

    resolved_agent_id = client.resolve_agent_id(agent)
    req = CreateRoutineRequest(
        project_id=resolved_proj_id,
        name=name.strip(),
        description=description.strip(),
        enabled=not paused,
        agent_id=resolved_agent_id,
        gitseed_mcp_mode=mcp_mode,
        seed_start_mode=seed_start_mode,
        max_seeds_per_run=max_seeds,
        workspace_mode=effective_workspace,
        ref=ref,
        prompt=prompt.strip(),
        schedule_cron=cron.strip() if cron and cron.strip() else None,
        timezone=timezone.strip() or "UTC",
        max_cost_per_run=Decimal(str(max_cost)) if max_cost is not None else None,
    )
    created = client.create_routine(req)
    if opts.output == "json":
        dump_json(created)
        return
    console.print(
        f"[green]✓[/green] Created routine [bold]{escape(created.name)}[/bold] "
        f"({escape(created.slug)} · {escape(created.id)}) — {escape(created.schedule_summary)}"
    )


@routine_app.command("run")
def routine_run_cmd(
    ctx: typer.Context,
    routine_id: str = typer.Argument(
        ..., help="Routine ID (rtn_...), slug, or <project>/<slug>."
    ),
    input_kv: list[str] | None = typer.Option(
        None,
        "--input",
        "-i",
        help="Input parameter override in key=value form (repeatable).",
    ),
    ref: str | None = typer.Option(
        None,
        "--ref",
        help="Optional git branch or ref override for this run.",
    ),
) -> None:
    """Trigger an immediate on-demand execution of a routine."""
    opts = get_opts(ctx)
    client = make_client(ctx)
    resolved_id = client.resolve_routine_ref(routine_id, project_override=opts.project)
    req = TriggerRoutineRunRequest(
        inputs=_parse_kv_inputs(input_kv),
        ref_override=ref,
    )
    run = client.trigger_routine(resolved_id, req)
    if opts.output == "json":
        dump_json(run)
        return
    console.print(
        f"[green]Triggered routine run[/green] [cyan]{escape(run.id)}[/cyan] "
        f"(status={escape(run.status.value)})"
    )


@routine_app.command("pause")
def routine_pause_cmd(
    ctx: typer.Context,
    routine_id: str = typer.Argument(
        ..., help="Routine ID (rtn_...), slug, or <project>/<slug>."
    ),
) -> None:
    """Pause a routine's recurring schedule."""
    opts = get_opts(ctx)
    client = make_client(ctx)
    resolved_id = client.resolve_routine_ref(routine_id, project_override=opts.project)
    updated = client.update_routine(resolved_id, UpdateRoutineRequest(enabled=False))
    if opts.output == "json":
        dump_json(updated)
        return
    console.print(
        f"[yellow]Paused routine[/yellow] [bold]{escape(updated.name)}[/bold] "
        f"({escape(updated.id)})"
    )


@routine_app.command("resume")
def routine_resume_cmd(
    ctx: typer.Context,
    routine_id: str = typer.Argument(
        ..., help="Routine ID (rtn_...), slug, or <project>/<slug>."
    ),
) -> None:
    """Resume a paused routine's recurring schedule."""
    opts = get_opts(ctx)
    client = make_client(ctx)
    resolved_id = client.resolve_routine_ref(routine_id, project_override=opts.project)
    updated = client.update_routine(resolved_id, UpdateRoutineRequest(enabled=True))
    if opts.output == "json":
        dump_json(updated)
        return
    console.print(
        f"[green]Resumed routine[/green] [bold]{escape(updated.name)}[/bold] "
        f"({escape(updated.id)})"
    )


@routine_app.command("runs")
def routine_runs_cmd(
    ctx: typer.Context,
    routine_id: str = typer.Argument(
        ..., help="Routine ID (rtn_...), slug, or <project>/<slug>."
    ),
    limit: int = typer.Option(25, "--limit", "-n", help="Maximum runs to display."),
) -> None:
    """List execution history for a routine."""
    opts = get_opts(ctx)
    client = make_client(ctx)
    resolved_id = client.resolve_routine_ref(routine_id, project_override=opts.project)
    runs = client.list_routine_runs(resolved_id, limit=limit)
    if opts.output == "json":
        dump_json(runs)
        return

    if not runs:
        console.print("[dim]No runs recorded for this routine.[/dim]")
        return

    print_routine_runs_table(runs, wide=(opts.output == "wide"))


@routine_app.command("logs")
def routine_logs_cmd(
    ctx: typer.Context,
    run_id: str = typer.Argument(
        ..., help="Routine run ID (rrn_...) or routine ref (rtn_..., slug, project/slug)."
    ),
    follow: bool = typer.Option(
        False, "-f", "--follow", help="Follow logs until the active routine run completes."
    ),
    tail: int = typer.Option(4000, "--tail", help="Characters from end of log."),
    poll_interval: float = typer.Option(
        2.0, "--poll-interval", hidden=True, help="Polling interval in seconds."
    ),
) -> None:
    """Fetch container logs for a routine run or routine."""
    opts = get_opts(ctx)
    client = make_client(ctx)
    resolved_rrn_id, cached_rrn = resolve_routine_run_for_logs(
        client, run_id, project_override=opts.project
    )
    stream_routine_run_logs(
        client,
        resolved_rrn_id,
        cached_rrn=cached_rrn,
        follow=follow,
        tail=tail,
        poll_interval=poll_interval,
        output_fmt=opts.output.lower(),
    )


@routine_app.command("cancel")
def routine_cancel_cmd(
    ctx: typer.Context,
    run_id: str = typer.Argument(
        ..., help="Routine run ID (rrn_...) or routine ref (rtn_..., slug, project/slug)."
    ),
) -> None:
    """Cancel an active routine execution."""
    opts = get_opts(ctx)
    client = make_client(ctx)
    target_rrn_id = resolve_active_routine_run_id(
        client, run_id, project_override=opts.project
    )
    res = client.cancel_routine_run(target_rrn_id)
    if opts.output == "json":
        dump_json(res)
        return
    console.print(f"[yellow]Cancelled routine run[/yellow] [cyan]{escape(res.id)}[/cyan]")


@routine_app.command("archive")
def routine_archive_cmd(
    ctx: typer.Context,
    routine_id: str = typer.Argument(
        ..., help="Routine ID (rtn_...), slug, or <project>/<slug>."
    ),
) -> None:
    """Archive a routine and disable its schedule."""
    opts = get_opts(ctx)
    client = make_client(ctx)
    resolved_id = client.resolve_routine_ref(routine_id, project_override=opts.project)
    archived = client.archive_routine(resolved_id)
    if opts.output == "json":
        dump_json(archived)
        return
    console.print(
        f"[green]✓[/green] Archived routine [bold]{escape(archived.name)}[/bold] "
        f"({escape(archived.id)})"
    )


@routine_app.command("restore")
def routine_restore_cmd(
    ctx: typer.Context,
    routine_id: str = typer.Argument(
        ..., help="Routine ID (rtn_...), slug, or <project>/<slug>."
    ),
) -> None:
    """Restore an archived routine (remains paused until resumed)."""
    opts = get_opts(ctx)
    client = make_client(ctx)
    resolved_id = client.resolve_routine_ref(routine_id, project_override=opts.project)
    restored = client.restore_routine(resolved_id)
    if opts.output == "json":
        dump_json(restored)
        return
    console.print(
        f"[green]✓[/green] Restored routine [bold]{escape(restored.name)}[/bold] "
        f"({escape(restored.id)})"
    )
