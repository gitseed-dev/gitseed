from __future__ import annotations

import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

import typer
from gitseed_common.enums import SeedStage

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
    dump_json,
    print_agents_table,
    print_backends_table,
    print_benchmarks_table,
    print_policies_table,
    print_policy_definitions_table,
    print_project_members_table,
    print_projects_table,
    print_routines_table,
    print_runs_table,
    print_sandboxes_table,
    print_seeds_table,
    print_sessions_table,
    print_skills_table,
    print_tasks_table,
    print_tokens_table,
    print_users_table,
    sanitize_terminal,
)


@dataclass
class _GetParams:
    client: GitSeedClient
    resource_id: str | None
    seed: str | None
    stage: str | None
    status: str | None
    include_archived: bool
    effective_project: str | None
    out_fmt: str
    wide: bool
    policy: str | None = None


def _emit(
    items: Sequence[Any],
    *,
    single: bool,
    out_fmt: str,
    render_fn: Callable[[Sequence[Any]], None],
) -> None:
    if out_fmt == "json":
        dump_json(items[0] if single else items)
    else:
        render_fn(items)


def _get_seed(p: _GetParams) -> None:
    items = (
        [p.client.get_seed(p.resource_id, project_override=p.effective_project)]
        if p.resource_id
        else p.client.list_seeds(
            project_id=p.effective_project, stage=p.stage, status=p.status
        )
    )
    _emit(
        items,
        single=bool(p.resource_id),
        out_fmt=p.out_fmt,
        render_fn=lambda xs: print_seeds_table(
            xs, project_slugs=project_slug_map(p.client), wide=p.wide
        ),
    )


def _get_task(p: _GetParams) -> None:
    target_seed = p.seed or p.resource_id
    if not target_seed:
        raise CLIError(
            "Listing tasks requires a seed reference: 'gitseed get tasks --seed <project#number>'."
        )
    tasks = p.client.list_seed_tasks(target_seed, project_override=p.effective_project)
    _emit(
        tasks,
        single=False,
        out_fmt=p.out_fmt,
        render_fn=lambda xs: print_tasks_table(xs, wide=p.wide),
    )


def _get_run(p: _GetParams) -> None:
    if p.resource_id:
        items = [p.client.get_run(p.resource_id)]
    else:
        sid = (
            p.client.get_seed(p.seed, project_override=p.effective_project).id
            if p.seed
            else None
        )
        items = p.client.list_runs(
            seed_id=sid, project_id=p.effective_project, stage=p.stage, status=p.status
        )
    _emit(
        items,
        single=bool(p.resource_id),
        out_fmt=p.out_fmt,
        render_fn=lambda xs: print_runs_table(
            xs, agent_handles=agent_handle_map(p.client), wide=p.wide
        ),
    )


def _get_policy(p: _GetParams) -> None:
    stage_names = {s.value for s in SeedStage}
    stage_filter: str | None = None
    policy_ref = p.policy
    if p.resource_id:
        candidate = p.resource_id.strip().lower()
        if candidate in stage_names:
            stage_filter = candidate
        elif policy_ref is None:
            policy_ref = p.resource_id.strip()
        else:
            stage_filter = candidate

    resolved_policy_id = (
        p.client.resolve_policy_ref(policy_ref, project_id_or_slug=p.effective_project)
        if policy_ref
        else None
    )
    policies = (
        p.client.list_project_policies(p.effective_project, policy_id=resolved_policy_id)
        if p.effective_project
        else p.client.list_org_policies(policy_id=resolved_policy_id)
    )
    if stage_filter:
        policies = [pol for pol in policies if str(pol.stage) == stage_filter]
    _emit(
        policies,
        single=False,
        out_fmt=p.out_fmt,
        render_fn=lambda xs: print_policies_table(
            xs, agent_handles=agent_handle_map(p.client), wide=p.wide
        ),
    )


def _get_policy_definition(p: _GetParams) -> None:
    items = (
        [p.client.get_policy_definition(p.resource_id)]
        if p.resource_id
        else p.client.list_policy_definitions(include_archived=p.include_archived)
    )
    _emit(
        items,
        single=bool(p.resource_id),
        out_fmt=p.out_fmt,
        render_fn=lambda xs: print_policy_definitions_table(xs, wide=p.wide),
    )


def _get_member(p: _GetParams) -> None:
    proj_ref = p.client.resolve_project_ref(p.effective_project)
    members = p.client.list_project_members(proj_ref)
    if p.resource_id:
        needle = p.resource_id.strip().lower()
        members = [
            m
            for m in members
            if m.user_id.lower() == needle
            or m.email.lower() == needle
            or m.name.lower() == needle
        ]
    _emit(
        members,
        single=False,
        out_fmt=p.out_fmt,
        render_fn=lambda xs: print_project_members_table(xs, wide=p.wide),
    )


def _get_routine(p: _GetParams) -> None:
    if p.resource_id:
        rtn_id = p.client.resolve_routine_ref(p.resource_id, project_override=p.effective_project)
        items = [p.client.get_routine(rtn_id)]
    else:
        items = p.client.list_routines(
            project_id=p.effective_project, include_archived=p.include_archived
        )
    _emit(
        items,
        single=bool(p.resource_id),
        out_fmt=p.out_fmt,
        render_fn=lambda xs: print_routines_table(
            xs,
            agent_handles=agent_handle_map(p.client),
            project_slugs=project_slug_map(p.client),
            wide=p.wide,
        ),
    )


def _get_sandbox(p: _GetParams) -> None:
    proj_ref = p.client.resolve_project_ref(p.effective_project)
    items = (
        [p.client.get_sandbox(proj_ref, p.resource_id)]
        if p.resource_id
        else p.client.list_sandboxes(proj_ref)
    )
    _emit(
        items,
        single=bool(p.resource_id),
        out_fmt=p.out_fmt,
        render_fn=lambda xs: print_sandboxes_table(xs, wide=p.wide),
    )


def _get_session(p: _GetParams) -> None:
    if p.resource_id:
        kind = "terminal" if p.resource_id.startswith("sbx_") else "chat"
        items = [p.client.get_session_item(kind, p.resource_id)]
    else:
        items = p.client.list_sessions(
            project_id=p.effective_project,
            state=p.status if p.status in {"running", "ended", "all"} else "all",
        )
    _emit(
        items,
        single=bool(p.resource_id),
        out_fmt=p.out_fmt,
        render_fn=lambda xs: print_sessions_table(xs, wide=p.wide),
    )


_GET_DISPATCH: dict[str, Callable[[_GetParams], None]] = {
    "project": lambda p: _emit(
        [p.client.get_project(p.resource_id)]
        if p.resource_id
        else p.client.list_projects(include_archived=p.include_archived),
        single=bool(p.resource_id),
        out_fmt=p.out_fmt,
        render_fn=lambda xs: print_projects_table(xs, wide=p.wide),
    ),
    "seed": _get_seed,
    "task": _get_task,
    "run": _get_run,
    "agent": lambda p: _emit(
        [p.client.get_agent(p.resource_id)]
        if p.resource_id
        else p.client.list_agents(include_archived=p.include_archived),
        single=bool(p.resource_id),
        out_fmt=p.out_fmt,
        render_fn=lambda xs: print_agents_table(xs, wide=p.wide),
    ),
    "benchmark": lambda p: (
        dump_json(p.client.get_agent_benchmarks(project_id=p.effective_project, stage=p.stage))
        if p.out_fmt == "json"
        else print_benchmarks_table(
            p.client.get_agent_benchmarks(project_id=p.effective_project, stage=p.stage)
        )
    ),
    "skill": lambda p: _emit(
        [p.client.get_skill(p.resource_id)]
        if p.resource_id
        else p.client.list_skills(include_archived=p.include_archived),
        single=bool(p.resource_id),
        out_fmt=p.out_fmt,
        render_fn=lambda xs: print_skills_table(xs, wide=p.wide),
    ),
    "policy": _get_policy,
    "policy_definition": _get_policy_definition,
    "member": _get_member,
    "backend": lambda p: _emit(
        [p.client.get_backend(p.resource_id)] if p.resource_id else p.client.list_backends(),
        single=bool(p.resource_id),
        out_fmt=p.out_fmt,
        render_fn=lambda xs: print_backends_table(xs, wide=p.wide),
    ),
    "routine": _get_routine,
    "sandbox": _get_sandbox,
    "session": _get_session,
    "user": lambda p: _emit(
        [p.client.get_user(p.resource_id)]
        if p.resource_id
        else p.client.list_users(status=p.status),
        single=bool(p.resource_id),
        out_fmt=p.out_fmt,
        render_fn=lambda xs: print_users_table(xs, wide=p.wide),
    ),
    "token": lambda p: _emit(
        [t for t in p.client.list_tokens() if not p.resource_id or t.id == p.resource_id],
        single=False,
        out_fmt=p.out_fmt,
        render_fn=lambda xs: print_tokens_table(xs, wide=p.wide),
    ),
}


def get_cmd(
    ctx: typer.Context,
    resource: str = typer.Argument(
        ...,
        help=(
            "Resource type (projects, seeds, tasks, runs, agents, benchmarks, "
            "skills, policies, backends, routines, sandboxes, sessions, users, tokens)."
        ),
    ),
    resource_id: str | None = typer.Argument(
        default=None, help="Optional resource ID, slug, @handle, or project#number."
    ),
    seed: str | None = typer.Option(
        None, "--seed", "-s", help="Filter tasks or runs by seed reference."
    ),
    stage: str | None = typer.Option(None, "--stage", help="Filter seeds or runs by stage."),
    status: str | None = typer.Option(
        None, "--status", help="Filter seeds, runs, or users by status."
    ),
    include_archived: bool = typer.Option(
        False, "--include-archived", help="Include archived projects, agents, or skills."
    ),
    all_projects: bool = typer.Option(
        False, "-A", "--all-projects", help="List resources across all projects."
    ),
    policy: str | None = typer.Option(
        None,
        "--policy",
        help="Optional Named Policy ID or slug when inspecting stage policies.",
    ),
) -> None:
    """Display one or many resources (-o table|wide|json|md)."""
    opts = _res_opts(ctx)
    client = _res_client(ctx)
    res = normalize_resource(resource)
    out_fmt = opts.output.lower()
    effective_project = None if all_projects else (opts.project or client.default_project)

    if out_fmt == "md":
        if not resource_id:
            raise CLIError(f"Output format '-o md' requires a specific {res} identifier.")
        md_text = _export_resource_markdown(
            client, res, resource_id, project_override=effective_project, policy=policy
        )
        sys.stdout.write(sanitize_terminal(md_text))
        return

    _GET_DISPATCH[res](
        _GetParams(
            client=client,
            resource_id=resource_id,
            seed=seed,
            stage=stage,
            status=status,
            include_archived=include_archived,
            effective_project=effective_project,
            out_fmt=out_fmt,
            wide=(out_fmt == "wide"),
            policy=policy,
        )
    )
