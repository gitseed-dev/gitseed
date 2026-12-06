from __future__ import annotations

import subprocess

import typer

from gitseed_cli.commands.resources.common import (
    RESOURCE_ALIASES,
    _agent_handle_map,
    _export_resource_markdown,
    _project_slug_map,
    _split_editor_command,
    normalize_resource,
)
from gitseed_cli.commands.resources.describe import describe_cmd
from gitseed_cli.commands.resources.get import get_cmd
from gitseed_cli.commands.resources.lifecycle import archive_cmd, delete_cmd, restore_cmd
from gitseed_cli.commands.resources.logs_events import diff_cmd, events_cmd, logs_cmd
from gitseed_cli.commands.resources.manifests import (
    apply_cmd,
    apply_parsed_manifest,
    create_app,
    create_seed_cmd,
    edit_cmd,
)
from gitseed_cli.config import get_opts, make_client


def register_resource_commands(app: typer.Typer) -> None:
    app.add_typer(create_app, name="create")
    app.command("get")(get_cmd)
    app.command("describe")(describe_cmd)
    app.command("apply")(apply_cmd)
    app.command("edit")(edit_cmd)
    app.command("archive")(archive_cmd)
    app.command("restore")(restore_cmd)
    app.command("delete")(delete_cmd)
    app.command("logs")(logs_cmd)
    app.command("diff")(diff_cmd)
    app.command("events")(events_cmd)


__all__ = [
    "RESOURCE_ALIASES",
    "_agent_handle_map",
    "_export_resource_markdown",
    "_project_slug_map",
    "_split_editor_command",
    "apply_cmd",
    "apply_parsed_manifest",
    "archive_cmd",
    "create_app",
    "create_seed_cmd",
    "delete_cmd",
    "describe_cmd",
    "diff_cmd",
    "edit_cmd",
    "events_cmd",
    "get_cmd",
    "get_opts",
    "logs_cmd",
    "make_client",
    "normalize_resource",
    "register_resource_commands",
    "restore_cmd",
    "subprocess",
]
