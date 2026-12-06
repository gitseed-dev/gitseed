from __future__ import annotations

from collections.abc import Callable
from typing import Any

import typer
from rich.panel import Panel

from gitseed_cli.client import CLIError, GitSeedClient
from gitseed_cli.commands.resources.common import (
    _export_resource_markdown,
    _res_client,
    _res_opts,
    agent_handle_map,
    normalize_resource,
    project_slug_map,
)
from gitseed_cli.formatting import (
    console,
    describe_seed,
    dump_json,
    escape,
    fmt_money,
    print_policies_table,
    print_routine_runs_table,
    sanitize_terminal,
)


def _describe_seed(
    client: GitSeedClient, resource_id: str, project: str | None, out_fmt: str
) -> None:
    sd = client.get_seed(resource_id, project_override=project)
    tasks = client.list_seed_tasks(sd.id)
    approvals = client.list_seed_approvals(sd.id)
    comments = client.list_seed_comments(sd.id)
    runs = client.list_runs(seed_id=sd.id, limit=10)
    if out_fmt == "json":
        dump_json(
            {
                "seed": sd.model_dump(mode="json"),
                "tasks": [t.model_dump(mode="json") for t in tasks],
                "approvals": [a.model_dump(mode="json") for a in approvals],
                "comments": [c.model_dump(mode="json") for c in comments],
                "runs": [r.model_dump(mode="json") for r in runs],
            }
        )
        return
    describe_seed(
        sd,
        project_slug=project_slug_map(client).get(sd.project_id),
        tasks=tasks,
        approvals=approvals,
        comments=comments,
        runs=runs,
    )


def _describe_project(
    client: GitSeedClient, resource_id: str, _project: str | None, out_fmt: str
) -> None:
    proj = client.get_project(resource_id)
    policies = client.list_project_policies(proj.id)
    if out_fmt == "json":
        dump_json(
            {
                "project": proj.model_dump(mode="json"),
                "policies": [p.model_dump(mode="json") for p in policies],
            }
        )
        return
    lines = [
        f"[bold]Slug:[/bold]          {escape(proj.slug)} ({escape(proj.id)})",
        f"[bold]Name:[/bold]          {escape(proj.name)}",
        f"[bold]Visibility:[/bold]    {escape(str(proj.visibility))}",
        f"[bold]Role:[/bold]          {escape(str(proj.my_role or '-'))}",
        f"[bold]Seeds:[/bold]         {proj.seed_counter}",
        f"[bold]Description:[/bold]   {escape(proj.description or '-')}",
    ]
    console.print(Panel("\n".join(lines), title=f"Project {escape(proj.slug)}", expand=False))
    console.print("\n[bold cyan]## Effective Stage Policies[/bold cyan]")
    print_policies_table(policies, agent_handles=agent_handle_map(client), wide=True)


def _describe_markdown_resource(
    client: GitSeedClient, kind: str, obj: Any, out_fmt: str
) -> None:
    if out_fmt == "json":
        dump_json(obj)
        return
    console.print(
        sanitize_terminal(_export_resource_markdown(client, kind, obj.id)),
        markup=False,
        highlight=False,
    )


def _describe_run(
    client: GitSeedClient, resource_id: str, _project: str | None, out_fmt: str
) -> None:
    run = client.get_run(resource_id)
    if out_fmt == "json":
        dump_json(run)
        return
    lines = [
        f"[bold]Run ID:[/bold]        {escape(run.id)}",
        f"[bold]Seed ID:[/bold]       {escape(run.seed_id)}",
        f"[bold]Stage:[/bold]         {escape(str(run.stage))} (attempt #{run.attempt})",
        f"[bold]Agent:[/bold]         {escape(run.agent_id)}",
        f"[bold]Runtime/Model:[/bold] {escape(str(run.runtime))} / {escape(run.model)}",
        f"[bold]Status:[/bold]        {escape(str(run.status))}",
        f"[bold]Tokens:[/bold]        in={run.input_tokens}, out={run.output_tokens}",
        f"[bold]Cost:[/bold]          ${float(run.cost):.4f}",
    ]
    if run.error:
        lines.append(f"[bold red]Error:[/bold red]         {escape(run.error)}")
    console.print(Panel("\n".join(lines), title=f"Run {escape(run.id)}", expand=False))
    if run.output:
        dump_json(run.output)


def _describe_routine(
    client: GitSeedClient, resource_id: str, project: str | None, out_fmt: str
) -> None:
    rtn_id = client.resolve_routine_ref(resource_id, project_override=project)
    rtn = client.get_routine(rtn_id)
    rruns = client.list_routine_runs(rtn.id, limit=10)
    if out_fmt == "json":
        dump_json(
            {
                "routine": rtn.model_dump(mode="json"),
                "runs": [r.model_dump(mode="json") for r in rruns],
            }
        )
        return
    handles = agent_handle_map(client)
    slugs = project_slug_map(client)
    state_label = "archived" if rtn.archived_at else ("enabled" if rtn.enabled else "paused")
    proj_label = slugs.get(rtn.project_id, rtn.project_id) if rtn.project_id else "org"
    lines = [
        f"[bold]Routine:[/bold]       {escape(rtn.name)} ({escape(rtn.slug)} · {escape(rtn.id)})",
        f"[bold]State:[/bold]         {escape(state_label)}",
        f"[bold]Project:[/bold]       {escape(proj_label)}",
        f"[bold]Agent:[/bold]         {escape(handles.get(rtn.agent_id, rtn.agent_id))}",
        f"[bold]Workspace:[/bold]     {escape(str(rtn.workspace_mode))} (ref: {escape(rtn.ref or 'default')})",
        f"[bold]GitSeed MCP:[/bold]   {escape(str(rtn.gitseed_mcp_mode))} · Seed Start: {escape(str(rtn.seed_start_mode))} (max {rtn.max_seeds_per_run}/run)",
        f"[bold]Schedule:[/bold]      {escape(rtn.schedule_summary)} \\[{escape(rtn.schedule_cron or 'manual')}]",
        f"[bold]Next Run:[/bold]      {escape(rtn.next_run_at.isoformat() if rtn.enabled and rtn.next_run_at else '-')}",
        f"[bold]Total Runs:[/bold]    {rtn.total_runs} ({fmt_money(rtn.total_cost)})",
    ]
    if rtn.description:
        lines.append(f"[bold]Description:[/bold]   {escape(rtn.description)}")
    console.print(Panel("\n".join(lines), title=f"Routine {escape(rtn.slug)}", expand=False))
    if rruns:
        console.print("\n[bold cyan]## Recent Executions[/bold cyan]")
        print_routine_runs_table(rruns, wide=True)


def _describe_session(
    client: GitSeedClient, resource_id: str, project: str | None, _out_fmt: str
) -> None:
    if resource_id.startswith(("ses_", "asn_")):
        asn_proj_ref = project or client.default_project
        if not asn_proj_ref:
            asn_proj_ref = client.get_session_item("chat", resource_id).project_id
        dump_json(client.get_agent_session(asn_proj_ref or "", resource_id))
        return
    dump_json(client.get_session_item("terminal", resource_id))


_DESCRIBE_DISPATCH: dict[str, Callable[[GitSeedClient, str, str | None, str], None]] = {
    "seed": _describe_seed,
    "project": _describe_project,
    "agent": lambda c, rid, _p, o: _describe_markdown_resource(c, "agent", c.get_agent(rid), o),
    "skill": lambda c, rid, _p, o: _describe_markdown_resource(c, "skill", c.get_skill(rid), o),
    "run": _describe_run,
    "backend": lambda c, rid, _p, _o: dump_json(c.get_backend(rid)),
    "routine": _describe_routine,
    "user": lambda c, rid, _p, _o: dump_json(c.get_user(rid)),
    "sandbox": lambda c, rid, p, _o: dump_json(c.get_sandbox(c.resolve_project_ref(p), rid)),
    "session": _describe_session,
}


def describe_cmd(
    ctx: typer.Context,
    resource: str = typer.Argument(..., help="Resource type to describe."),
    resource_id: str = typer.Argument(
        ..., help="Resource ID, slug, @handle, or project#number."
    ),
) -> None:
    """Show detailed information about a specific resource."""
    opts = _res_opts(ctx)
    client = _res_client(ctx)
    res = normalize_resource(resource)
    handler = _DESCRIBE_DISPATCH.get(res)
    if handler is None:
        raise CLIError(f"Describe is not supported for resource type '{res}'.")
    handler(client, resource_id, opts.project, opts.output.lower())
