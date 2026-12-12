from __future__ import annotations

from typing import Any

import typer
from gitseed_common.enums import ProjectRole, ProjectRolePreset, SeedStage
from gitseed_common.schemas import AddProjectMemberRequest, UpdateProjectMemberRequest

from gitseed_cli.client import CLIError
from gitseed_cli.config import get_opts, make_client
from gitseed_cli.formatting import (
    console,
    dump_json,
    escape,
    print_project_members_table,
)

member_app = typer.Typer(
    name="member",
    help="Manage project members, compressed SDLC role presets, and per-gate approval scopes.",
    no_args_is_help=True,
)


def _parse_stages_csv(raw_stages: str | None) -> list[SeedStage] | None:
    if raw_stages is None:
        return None
    cleaned = raw_stages.strip().lower()
    if not cleaned or cleaned == "none":
        return []
    valid_map = {s.value: s for s in SeedStage}
    parsed: list[SeedStage] = []
    for part in cleaned.split(","):
        tok = part.strip()
        if not tok:
            continue
        if tok not in valid_map:
            valid = ", ".join(s.value for s in SeedStage)
            raise CLIError(f"Unknown SDLC stage '{tok}'. Valid stages: {valid} (or 'none').")
        stage_enum = valid_map[tok]
        if stage_enum not in parsed:
            parsed.append(stage_enum)
    return parsed


@member_app.command("list")
@member_app.command("ls", hidden=True)
def member_list_cmd(ctx: typer.Context) -> None:
    """List members and per-gate approval scopes for a project."""
    opts = get_opts(ctx)
    client = make_client(ctx)
    proj_ref = client.resolve_project_ref(opts.project)
    members = client.list_project_members(proj_ref)
    if opts.output == "json":
        dump_json(members)
        return
    if not members:
        console.print("[dim]No project members found.[/dim]")
        return
    print_project_members_table(members, wide=(opts.output == "wide"))


@member_app.command("add")
def member_add_cmd(
    ctx: typer.Context,
    user: str = typer.Argument(..., help="User ID (usr_...), email address, or display name."),
    role: ProjectRole = typer.Option(
        ProjectRole.DEVELOPER,
        "--role",
        help="Base project role: maintainer | developer | viewer.",
    ),
    preset: ProjectRolePreset | None = typer.Option(
        None,
        "--preset",
        help=(
            "Optional SDLC gate preset for developer members: "
            "product_designer | product_architect | product_engineer | feeder | custom."
        ),
    ),
    stages: str | None = typer.Option(
        None,
        "--stages",
        help="Comma-separated gate scopes (e.g. 'ideate,plan,review' or 'none').",
    ),
) -> None:
    """Add a user to a project with an optional compressed role preset or custom gate scopes."""
    opts = get_opts(ctx)
    client = make_client(ctx)
    proj_ref = client.resolve_project_ref(opts.project)
    user_id = client.resolve_user_ref(user)
    parsed_stages = _parse_stages_csv(stages)

    payload_data: dict[str, Any] = {
        "user_id": user_id,
        "role": role,
    }
    if preset is not None:
        payload_data["role_preset"] = preset
    if parsed_stages is not None:
        payload_data["allowed_stages"] = parsed_stages
        if preset is None:
            payload_data["role_preset"] = ProjectRolePreset.CUSTOM

    req = AddProjectMemberRequest.model_validate(payload_data)
    added = client.add_project_member(proj_ref, req)
    if opts.output == "json":
        dump_json(added)
        return
    scope_desc = (
        f" (preset={added.role_preset})"
        if added.role_preset
        else (
            f" (gates={','.join(str(s) for s in added.allowed_stages)})"
            if added.allowed_stages is not None
            else ""
        )
    )
    console.print(
        f"[green]✓[/green] Added [bold]{escape(added.email)}[/bold] to project "
        f"[bold]{escape(proj_ref)}[/bold] as [bold]{escape(str(added.role))}[/bold]{escape(scope_desc)}."
    )


@member_app.command("update")
def member_update_cmd(
    ctx: typer.Context,
    user: str = typer.Argument(..., help="User ID (usr_...), email address, or display name."),
    role: ProjectRole | None = typer.Option(
        None,
        "--role",
        help="Updated base project role: maintainer | developer | viewer.",
    ),
    preset: ProjectRolePreset | None = typer.Option(
        None,
        "--preset",
        help=(
            "Updated SDLC gate preset: "
            "product_designer | product_architect | product_engineer | feeder | custom."
        ),
    ),
    stages: str | None = typer.Option(
        None,
        "--stages",
        help="Comma-separated gate scopes (e.g. 'ideate,plan' or 'none').",
    ),
    reset_scopes: bool = typer.Option(
        False,
        "--reset-scopes",
        help="Clear custom gate scopes and revert to legacy role-based gate inheritance.",
    ),
) -> None:
    """Update a project member's role, compressed preset, or per-gate approval scopes."""
    opts = get_opts(ctx)
    client = make_client(ctx)
    proj_ref = client.resolve_project_ref(opts.project)
    user_id = client.resolve_user_ref(user)

    if role is None and preset is None and stages is None and not reset_scopes:
        raise CLIError(
            "Pass at least one of --role, --preset, --stages, or --reset-scopes to update a member."
        )

    existing = next((m for m in client.list_project_members(proj_ref) if m.user_id == user_id), None)
    effective_role = role or (existing.role if existing is not None else ProjectRole.DEVELOPER)

    payload_data: dict[str, Any] = {"role": effective_role}
    if reset_scopes:
        payload_data["role_preset"] = None
        payload_data["allowed_stages"] = None
    else:
        parsed_stages = _parse_stages_csv(stages)
        if preset is not None:
            payload_data["role_preset"] = preset
        if parsed_stages is not None:
            payload_data["allowed_stages"] = parsed_stages
            if preset is None:
                payload_data["role_preset"] = ProjectRolePreset.CUSTOM

    req = UpdateProjectMemberRequest.model_validate(payload_data)
    updated = client.update_project_member(proj_ref, user_id, req)
    if opts.output == "json":
        dump_json(updated)
        return
    scope_desc = (
        f" (preset={updated.role_preset})"
        if updated.role_preset
        else (
            f" (gates={','.join(str(s) for s in updated.allowed_stages)})"
            if updated.allowed_stages is not None
            else ""
        )
    )
    console.print(
        f"[green]✓[/green] Updated [bold]{escape(updated.email)}[/bold] in project "
        f"[bold]{escape(proj_ref)}[/bold] -> [bold]{escape(str(updated.role))}[/bold]{escape(scope_desc)}."
    )


@member_app.command("remove")
@member_app.command("rm", hidden=True)
def member_remove_cmd(
    ctx: typer.Context,
    user: str = typer.Argument(..., help="User ID (usr_...), email address, or display name."),
) -> None:
    """Remove a member from a project."""
    opts = get_opts(ctx)
    client = make_client(ctx)
    proj_ref = client.resolve_project_ref(opts.project)
    user_id = client.resolve_user_ref(user)
    client.remove_project_member(proj_ref, user_id)
    if opts.output == "json":
        dump_json({"ok": True, "project": proj_ref, "user_id": user_id})
        return
    console.print(
        f"[green]✓[/green] Removed user [bold]{escape(user_id)}[/bold] from project "
        f"[bold]{escape(proj_ref)}[/bold]."
    )

