from __future__ import annotations

from collections.abc import Callable
from typing import Any

import typer

from gitseed_cli.client import CLIError, GitSeedClient
from gitseed_cli.commands.resources.common import (
    _res_client,
    _res_opts,
    normalize_resource,
)
from gitseed_cli.formatting import console, dump_json, escape


def _archive_project(client: GitSeedClient, resource_id: str, _proj: str | None) -> tuple[Any, str]:
    proj = client.archive_project(resource_id)
    msg = (
        f"[green]✓[/green] Archived project [bold]{escape(proj.slug)}[/bold] "
        f"({escape(proj.id)})."
    )
    return proj, msg


def _archive_agent(client: GitSeedClient, resource_id: str, _proj: str | None) -> tuple[Any, str]:
    ag = client.archive_agent(resource_id)
    msg = (
        f"[green]✓[/green] Archived agent [bold]@{escape(ag.handle)}[/bold] "
        f"({escape(ag.id)})."
    )
    return ag, msg


def _archive_skill(client: GitSeedClient, resource_id: str, _proj: str | None) -> tuple[Any, str]:
    sk = client.archive_skill(resource_id)
    msg = (
        f"[green]✓[/green] Archived skill [bold]{escape(sk.slug)}[/bold] "
        f"({escape(sk.id)})."
    )
    return sk, msg


def _archive_routine(client: GitSeedClient, resource_id: str, proj: str | None) -> tuple[Any, str]:
    rtn_id = client.resolve_routine_ref(resource_id, project_override=proj)
    rtn = client.archive_routine(rtn_id)
    msg = (
        f"[green]✓[/green] Archived routine [bold]{escape(rtn.slug)}[/bold] "
        f"({escape(rtn.id)})."
    )
    return rtn, msg


_ARCHIVE_DISPATCH: dict[str, Callable[[GitSeedClient, str, str | None], tuple[Any, str]]] = {
    "project": _archive_project,
    "agent": _archive_agent,
    "skill": _archive_skill,
    "routine": _archive_routine,
}


def _restore_project(client: GitSeedClient, resource_id: str, _proj: str | None) -> tuple[Any, str]:
    proj = client.restore_project(resource_id)
    msg = (
        f"[green]✓[/green] Restored project [bold]{escape(proj.slug)}[/bold] "
        f"({escape(proj.id)})."
    )
    return proj, msg


def _restore_agent(client: GitSeedClient, resource_id: str, _proj: str | None) -> tuple[Any, str]:
    ag = client.restore_agent(resource_id)
    msg = (
        f"[green]✓[/green] Restored agent [bold]@{escape(ag.handle)}[/bold] "
        f"({escape(ag.id)})."
    )
    return ag, msg


def _restore_skill(client: GitSeedClient, resource_id: str, _proj: str | None) -> tuple[Any, str]:
    sk = client.restore_skill(resource_id)
    msg = (
        f"[green]✓[/green] Restored skill [bold]{escape(sk.slug)}[/bold] "
        f"({escape(sk.id)})."
    )
    return sk, msg


def _restore_routine(client: GitSeedClient, resource_id: str, proj: str | None) -> tuple[Any, str]:
    rtn_id = client.resolve_routine_ref(resource_id, project_override=proj)
    rtn = client.restore_routine(rtn_id)
    msg = (
        f"[green]✓[/green] Restored routine [bold]{escape(rtn.slug)}[/bold] "
        f"({escape(rtn.id)})."
    )
    return rtn, msg


_RESTORE_DISPATCH: dict[str, Callable[[GitSeedClient, str, str | None], tuple[Any, str]]] = {
    "project": _restore_project,
    "agent": _restore_agent,
    "skill": _restore_skill,
    "routine": _restore_routine,
}


def archive_cmd(
    ctx: typer.Context,
    resource: str = typer.Argument(
        ..., help="Resource type to archive (project, agent, skill, routine)."
    ),
    resource_id: str = typer.Argument(..., help="Resource ID, slug, or @handle."),
) -> None:
    """Archive a project, agent, skill, or routine."""
    opts = _res_opts(ctx)
    client = _res_client(ctx)
    res = normalize_resource(resource)
    handler = _ARCHIVE_DISPATCH.get(res)
    if handler is None:
        raise CLIError(
            f"Resource '{res}' cannot be archived. Supported: project, agent, skill, routine."
        )
    obj, msg = handler(client, resource_id, opts.project)
    if opts.output == "json":
        dump_json(obj)
    else:
        console.print(msg)


def restore_cmd(
    ctx: typer.Context,
    resource: str = typer.Argument(
        ..., help="Resource type to restore (project, agent, skill, routine)."
    ),
    resource_id: str = typer.Argument(..., help="Resource ID, slug, or @handle."),
) -> None:
    """Restore an archived project, agent, skill, or routine."""
    opts = _res_opts(ctx)
    client = _res_client(ctx)
    res = normalize_resource(resource)
    handler = _RESTORE_DISPATCH.get(res)
    if handler is None:
        raise CLIError(
            f"Resource '{res}' cannot be restored. Supported: project, agent, skill, routine."
        )
    obj, msg = handler(client, resource_id, opts.project)
    if opts.output == "json":
        dump_json(obj)
    else:
        console.print(msg)


def _delete_token(
    client: GitSeedClient, resource_id: str, _proj: str | None
) -> tuple[dict[str, Any], str]:
    client.delete_token(resource_id)
    return (
        {"deleted": resource_id, "resource": "token"},
        f"[green]✓[/green] Deleted token [bold]{escape(resource_id)}[/bold].",
    )


def _delete_backend(
    client: GitSeedClient, resource_id: str, _proj: str | None
) -> tuple[dict[str, Any], str]:
    client.delete_backend(resource_id)
    return (
        {"deleted": resource_id, "resource": "backend"},
        f"[green]✓[/green] Deleted backend [bold]{escape(resource_id)}[/bold].",
    )


def _delete_user(
    client: GitSeedClient, resource_id: str, _proj: str | None
) -> tuple[dict[str, Any], str]:
    client.delete_invited_user(resource_id)
    return (
        {"deleted": resource_id, "resource": "user"},
        f"[green]✓[/green] Deleted invited user [bold]{escape(resource_id)}[/bold].",
    )


def _delete_sandbox(
    client: GitSeedClient, resource_id: str, proj: str | None
) -> tuple[dict[str, Any], str]:
    proj_ref = client.resolve_project_ref(proj)
    client.delete_sandbox(proj_ref, resource_id)
    return (
        {"deleted": resource_id, "resource": "sandbox"},
        f"[green]✓[/green] Deleted sandbox [bold]{escape(resource_id)}[/bold].",
    )


def _delete_session(
    client: GitSeedClient, resource_id: str, proj: str | None
) -> tuple[dict[str, Any], str]:
    if resource_id.startswith("sbx_"):
        proj_ref = proj or client.default_project
        if not proj_ref:
            proj_ref = client.get_session_item("terminal", resource_id).project_id
        client.delete_sandbox(client.resolve_project_ref(proj_ref), resource_id)
    else:
        proj_ref = proj or client.default_project
        if not proj_ref:
            proj_ref = client.get_session_item("chat", resource_id).project_id
        client.delete_agent_session(client.resolve_project_ref(proj_ref), resource_id)
    return (
        {"deleted": resource_id, "resource": "session"},
        f"[green]✓[/green] Deleted session [bold]{escape(resource_id)}[/bold].",
    )


def _delete_policy(
    client: GitSeedClient, resource_id: str, proj: str | None
) -> tuple[dict[str, Any], str]:
    proj_ref = client.resolve_project_ref(proj)
    stage = resource_id.strip().lower()
    client.reset_project_policy(proj_ref, stage)
    return (
        {"deleted": stage, "reset": stage, "project": proj_ref, "resource": "policy"},
        f"[green]✓[/green] Reset project policy override for stage [bold]{escape(resource_id)}[/bold].",
    )


_DELETE_DISPATCH: dict[
    str, Callable[[GitSeedClient, str, str | None], tuple[dict[str, Any], str]]
] = {
    "token": _delete_token,
    "backend": _delete_backend,
    "user": _delete_user,
    "sandbox": _delete_sandbox,
    "session": _delete_session,
    "policy": _delete_policy,
}


def delete_cmd(
    ctx: typer.Context,
    resource: str = typer.Argument(
        ...,
        help="Resource type to delete (token, backend, user, sandbox, session, policy).",
    ),
    resource_id: str = typer.Argument(..., help="Resource ID or stage to delete/reset."),
) -> None:
    """Delete a token, unused backend, pending user, sandbox/session, or project policy override."""
    opts = _res_opts(ctx)
    client = _res_client(ctx)
    res = normalize_resource(resource)

    if res in {"project", "agent", "skill", "routine"}:
        raise CLIError(
            f"{res.capitalize()}s are archived rather than deleted. "
            f"Run: gitseed archive {res} {resource_id}"
        )

    handler = _DELETE_DISPATCH.get(res)
    if handler is None:
        raise CLIError(
            f"Resource '{res}' does not support deletion. "
            "Supported: token, backend, user, sandbox, session, policy."
        )
    payload, msg = handler(client, resource_id, opts.project)
    if opts.output == "json":
        dump_json(payload)
    else:
        console.print(msg)
