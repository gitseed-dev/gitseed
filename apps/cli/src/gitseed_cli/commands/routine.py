from __future__ import annotations

import time
from decimal import Decimal
from typing import Any

import typer
from gitseed_common.enums import (
    ROUTINE_RUN_ACTIVE_STATUSES,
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
from gitseed_cli.config import get_opts, make_client
from gitseed_cli.formatting import (
    console,
    dump_json,
    escape,
    extract_log_tail_delta,
    sanitize_terminal,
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
        dump_json([r.model_dump(mode="json") for r in routines])
        return

    if not routines:
        console.print("[dim]No routines found.[/dim]")
        return

    table = Table(show_header=True, header_style="bold")
    table.add_column("ID", style="cyan", no_wrap=True)
    table.add_column("NAME", style="bold")
    table.add_column("SCHEDULE")
    table.add_column("NEXT RUN")
    table.add_column("LAST STATUS")
    table.add_column("SPEND", justify="right", no_wrap=True)

    for r in routines:
        state_label = (
            "archived"
            if r.archived_at
            else ("enabled" if r.enabled else "paused")
        )
        next_label = (
            r.next_run_at.strftime("%Y-%m-%d %H:%M UTC")
            if r.enabled and r.next_run_at
            else state_label
        )
        last_status = (
            f"{r.last_run_status.value}"
            + (f" ({r.last_outcome.value})" if r.last_outcome else "")
            if r.last_run_status
            else "never"
        )
        table.add_row(
            escape(r.id),
            escape(r.name),
            escape(r.schedule_summary or "Manual only"),
            escape(next_label),
            escape(last_status),
            f"${r.total_cost:.2f}",
        )
    console.print(table)


@routine_app.command("get")
def routine_get_cmd(
    ctx: typer.Context,
    routine_id: str = typer.Argument(..., help="Routine ID (rtn_...) or slug."),
) -> None:
    """Show details and schedule metadata for a routine."""
    opts = get_opts(ctx)
    client = make_client(ctx)
    r = client.get_routine(routine_id)
    if opts.output == "json":
        dump_json(r.model_dump(mode="json"))
        return

    meta = Table.grid(padding=(0, 2))
    meta.add_column(style="dim")
    meta.add_column()
    meta.add_row("ID:", escape(r.id))
    meta.add_row("Slug:", escape(r.slug))
    meta.add_row("State:", "Archived" if r.archived_at else ("Enabled" if r.enabled else "Paused"))
    meta.add_row("Agent:", escape(r.agent_id))
    meta.add_row("Workspace:", escape(r.workspace_mode.value))
    meta.add_row("GitSeed MCP:", escape(r.gitseed_mcp_mode.value))
    meta.add_row("Seed Start:", escape(r.seed_start_mode.value))
    meta.add_row("Schedule:", f"{escape(r.schedule_summary)} ({escape(r.timezone)})")
    meta.add_row(
        "Next Run:",
        r.next_run_at.isoformat() if r.enabled and r.next_run_at else "—",
    )
    meta.add_row("Total Runs:", f"{r.total_runs} (${r.total_cost:.2f})")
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
) -> None:
    """Create a scheduled or on-demand agent routine."""
    opts = get_opts(ctx)
    client = make_client(ctx)
    raw_proj = opts.project or client.default_project
    resolved_proj_id: str | None = None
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
        workspace_mode=workspace_mode,
        ref=ref,
        prompt=prompt.strip(),
        schedule_cron=cron.strip() if cron and cron.strip() else None,
        timezone=timezone.strip() or "UTC",
        max_cost_per_run=Decimal(str(max_cost)) if max_cost is not None else None,
    )
    created = client.create_routine(req)
    if opts.output == "json":
        dump_json(created.model_dump(mode="json"))
        return
    console.print(
        f"[green]✓[/green] Created routine [bold]{escape(created.name)}[/bold] "
        f"({escape(created.slug)} · {escape(created.id)}) — {escape(created.schedule_summary)}"
    )


@routine_app.command("run")
def routine_run_cmd(
    ctx: typer.Context,
    routine_id: str = typer.Argument(..., help="Routine ID (rtn_...) or slug."),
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
    req = TriggerRoutineRunRequest(
        inputs=_parse_kv_inputs(input_kv),
        ref_override=ref,
    )
    run = client.trigger_routine(routine_id, req)
    if opts.output == "json":
        dump_json(run.model_dump(mode="json"))
        return
    console.print(
        f"[green]Triggered routine run[/green] [cyan]{escape(run.id)}[/cyan] "
        f"(status={escape(run.status.value)})"
    )


@routine_app.command("pause")
def routine_pause_cmd(
    ctx: typer.Context,
    routine_id: str = typer.Argument(..., help="Routine ID (rtn_...) or slug."),
) -> None:
    """Pause a routine's recurring schedule."""
    opts = get_opts(ctx)
    client = make_client(ctx)
    updated = client.update_routine(routine_id, UpdateRoutineRequest(enabled=False))
    if opts.output == "json":
        dump_json(updated.model_dump(mode="json"))
        return
    console.print(f"[yellow]Paused routine[/yellow] [bold]{escape(updated.name)}[/bold] ({escape(updated.id)})")


@routine_app.command("resume")
def routine_resume_cmd(
    ctx: typer.Context,
    routine_id: str = typer.Argument(..., help="Routine ID (rtn_...) or slug."),
) -> None:
    """Resume a paused routine's recurring schedule."""
    opts = get_opts(ctx)
    client = make_client(ctx)
    updated = client.update_routine(routine_id, UpdateRoutineRequest(enabled=True))
    if opts.output == "json":
        dump_json(updated.model_dump(mode="json"))
        return
    console.print(f"[green]Resumed routine[/green] [bold]{escape(updated.name)}[/bold] ({escape(updated.id)})")


@routine_app.command("runs")
def routine_runs_cmd(
    ctx: typer.Context,
    routine_id: str = typer.Argument(..., help="Routine ID (rtn_...) or slug."),
    limit: int = typer.Option(25, "--limit", "-n", help="Maximum runs to display."),
) -> None:
    """List execution history for a routine."""
    opts = get_opts(ctx)
    client = make_client(ctx)
    runs = client.list_routine_runs(routine_id, limit=limit)
    if opts.output == "json":
        dump_json([r.model_dump(mode="json") for r in runs])
        return

    if not runs:
        console.print("[dim]No runs recorded for this routine.[/dim]")
        return

    table = Table(show_header=True, header_style="bold")
    table.add_column("RUN ID", style="cyan", no_wrap=True)
    table.add_column("TRIGGER", no_wrap=True)
    table.add_column("STATUS", no_wrap=True)
    table.add_column("OUTCOME", no_wrap=True)
    table.add_column("COST", justify="right", no_wrap=True)
    table.add_column("CREATED", no_wrap=True)

    for r in runs:
        table.add_row(
            escape(r.id),
            escape(r.trigger.value),
            escape(r.status.value),
            escape(r.outcome.value if r.outcome else "—"),
            f"${r.cost:.2f}",
            r.created_at.strftime("%Y-%m-%d %H:%M:%S") if r.created_at else "—",
        )
    console.print(table)


@routine_app.command("logs")
def routine_logs_cmd(
    ctx: typer.Context,
    run_id: str = typer.Argument(..., help="Routine run ID (rrn_...)."),
    follow: bool = typer.Option(
        False, "-f", "--follow", help="Follow logs until the active routine run completes."
    ),
    tail: int = typer.Option(4000, "--tail", help="Characters from end of log."),
    poll_interval: float = typer.Option(
        2.0, "--poll-interval", hidden=True, help="Polling interval in seconds."
    ),
) -> None:
    """Fetch container logs for a routine run."""
    opts = get_opts(ctx)
    client = make_client(ctx)
    if opts.output == "json":
        res = client.get_routine_run_logs(run_id, tail=tail)
        dump_json(res.model_dump(mode="json"))
        return

    printed = ""
    while True:
        res = client.get_routine_run_logs(run_id, tail=tail)
        chunk = res.log_tail or ""
        delta = extract_log_tail_delta(printed, chunk)
        if delta:
            console.print(
                sanitize_terminal(delta),
                end="" if delta.endswith("\n") else "\n",
                markup=False,
                highlight=False,
            )
        if chunk:
            printed = chunk
        if not follow or res.status not in ROUTINE_RUN_ACTIVE_STATUSES:
            break
        time.sleep(poll_interval)

    if not printed:
        console.print("[dim]No log output captured.[/dim]")


@routine_app.command("cancel")
def routine_cancel_cmd(
    ctx: typer.Context,
    run_id: str = typer.Argument(..., help="Routine run ID (rrn_...)."),
) -> None:
    """Cancel an active routine execution."""
    opts = get_opts(ctx)
    client = make_client(ctx)
    res = client.cancel_routine_run(run_id)
    if opts.output == "json":
        dump_json(res.model_dump(mode="json"))
        return
    console.print(f"[yellow]Cancelled routine run[/yellow] [cyan]{escape(res.id)}[/cyan]")


@routine_app.command("archive")
def routine_archive_cmd(
    ctx: typer.Context,
    routine_id: str = typer.Argument(..., help="Routine ID (rtn_...) or slug."),
) -> None:
    """Archive a routine and disable its schedule."""
    opts = get_opts(ctx)
    client = make_client(ctx)
    archived = client.archive_routine(routine_id)
    if opts.output == "json":
        dump_json(archived.model_dump(mode="json"))
        return
    console.print(
        f"[green]✓[/green] Archived routine [bold]{escape(archived.name)}[/bold] ({escape(archived.id)})"
    )


@routine_app.command("restore")
def routine_restore_cmd(
    ctx: typer.Context,
    routine_id: str = typer.Argument(..., help="Routine ID (rtn_...) or slug."),
) -> None:
    """Restore an archived routine (remains paused until resumed)."""
    opts = get_opts(ctx)
    client = make_client(ctx)
    restored = client.restore_routine(routine_id)
    if opts.output == "json":
        dump_json(restored.model_dump(mode="json"))
        return
    console.print(
        f"[green]✓[/green] Restored routine [bold]{escape(restored.name)}[/bold] ({escape(restored.id)})"
    )
