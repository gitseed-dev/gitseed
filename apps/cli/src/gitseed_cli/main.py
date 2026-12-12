from __future__ import annotations

import sys
from typing import Any

import typer
from gitseed_common import __version__
from typer.core import TyperGroup

from gitseed_cli.client import CLIError
from gitseed_cli.commands.auth import register_auth_commands
from gitseed_cli.commands.member import member_app
from gitseed_cli.commands.receipt import receipt_app
from gitseed_cli.commands.resources import register_resource_commands
from gitseed_cli.commands.routine import routine_app
from gitseed_cli.commands.sandbox import sandbox_app, session_app
from gitseed_cli.commands.workflow import register_workflow_commands
from gitseed_cli.config import RuntimeOptions, get_opts, make_client
from gitseed_cli.formatting import err_console, escape
from gitseed_cli.tui import VIEWS, run_tui

_GLOBAL_VALUE_FLAGS = {
    "-p",
    "--project",
    "-o",
    "--output",
    "--context",
    "--api-url",
    "--token",
}
_GLOBAL_EQ_PREFIXES = (
    "--project=",
    "--output=",
    "--context=",
    "--api-url=",
    "--token=",
)
_BOOLEAN_FLAGS = {
    "-h",
    "--help",
    "-V",
    "--version",
    "--once",
    "--include-archived",
    "-A",
    "--all-projects",
    "--staged",
    "--follow",
    "-w",
    "--watch",
    "--propose-seeds",
    "--as-root",
    "--eof",
    "--fast-track",
    "--yes",
    "-y",
    "--force",
    "--dry-run",
    "--wait",
    "--no-wait",
    "--offline",
    "--needs-attention",
    "--paused",
    "--org",
    "--reset-scopes",
}
_SUBAPP_GROUPS = {"config", "create", "member", "receipt", "routine", "sandbox", "session"}


def _looks_like_flag(tok: str) -> bool:
    """Return True if tok syntactically looks like a CLI flag rather than '-' or '- bullet'."""
    if tok in {"-", "--"} or not tok.startswith("-"):
        return False
    head = tok.split("=", 1)[0]
    if head.startswith("--"):
        return len(head) > 2 and all(ch.isalnum() or ch == "-" for ch in head[2:])
    return len(head) >= 2 and all(ch.isalnum() or ch == "?" for ch in head[1:])


def _is_logs_command(args: list[str]) -> bool:
    """Return True only when the command tokens resolve to `logs` or `sandbox/routine logs`."""
    cmd_tokens: list[str] = []
    value_flags = _GLOBAL_VALUE_FLAGS | {"-f", "--file", "--format"}
    j = 0
    while j < len(args) and len(cmd_tokens) < 2:
        tok = args[j]
        if tok == "--":
            break
        if _looks_like_flag(tok) and "=" in tok:
            j += 1
            continue
        if tok in value_flags:
            j += 2
            continue
        if _looks_like_flag(tok):
            j += 1 if tok in _BOOLEAN_FLAGS else 2
            continue
        cmd_tokens.append(tok)
        if len(cmd_tokens) == 1:
            if cmd_tokens[0] == "logs":
                return True
            if cmd_tokens[0] not in {"sandbox", "routine"}:
                return False
        j += 1
    return (
        len(cmd_tokens) >= 2
        and cmd_tokens[0] in {"sandbox", "routine"}
        and cmd_tokens[1] == "logs"
    )


class GlobalOptionsGroup(TyperGroup):
    """Allow kubectl-style global flags (-p, -o, --context, --api-url, --token) anywhere in argv."""

    def parse_args(self, ctx: Any, args: list[str]) -> list[str]:
        hoisted: list[str] = []
        cmd_tokens: list[str] = []
        sub_opts: list[str] = []
        pos_args: list[str] = []
        tail_after_sep: list[str] = []
        has_explicit_sep = False
        has_dash_positional = False
        is_logs_cmd = _is_logs_command(args)
        i = 0
        while i < len(args):
            arg = args[i]
            if arg == "--":
                has_explicit_sep = True
                tail_after_sep.extend(args[i:])
                break
            if arg in _GLOBAL_VALUE_FLAGS and i + 1 < len(args):
                hoisted.extend([arg, args[i + 1]])
                i += 2
                continue
            if any(arg.startswith(p) for p in _GLOBAL_EQ_PREFIXES):
                hoisted.append(arg)
                i += 1
                continue
            if arg.startswith(("-p=", "-o=")):
                hoisted.extend([arg[:2], arg[3:]])
                i += 1
                continue
            if _looks_like_flag(arg):
                if (
                    "=" not in arg
                    and arg not in _BOOLEAN_FLAGS
                    and not (arg == "-f" and is_logs_cmd)
                    and i + 1 < len(args)
                ):
                    sub_opts.extend([arg, args[i + 1]])
                    i += 2
                    continue
                sub_opts.append(arg)
                i += 1
                continue

            # Non-flag token: command name(s) first, then positional arguments
            need_second_cmd = len(cmd_tokens) == 1 and cmd_tokens[0] in _SUBAPP_GROUPS
            if not cmd_tokens or (need_second_cmd and not pos_args):
                cmd_tokens.append(arg)
            else:
                pos_args.append(arg)
                if arg.startswith("-") and len(arg) > 1:
                    has_dash_positional = True
            i += 1

        if has_dash_positional and cmd_tokens and not has_explicit_sep:
            args[:] = hoisted + cmd_tokens + sub_opts + ["--"] + pos_args
        else:
            # Preserve exact original relative order when no "- ..." positional needs protection
            rebuilt: list[str] = []
            k = 0
            while k < len(args):
                tok = args[k]
                if tok == "--":
                    rebuilt.extend(args[k:])
                    break
                if tok in _GLOBAL_VALUE_FLAGS and k + 1 < len(args):
                    k += 2
                    continue
                if any(tok.startswith(p) for p in _GLOBAL_EQ_PREFIXES) or tok.startswith(
                    ("-p=", "-o=")
                ):
                    k += 1
                    continue
                if (
                    _looks_like_flag(tok)
                    and "=" not in tok
                    and tok not in _BOOLEAN_FLAGS
                    and not (tok == "-f" and is_logs_cmd)
                    and k + 1 < len(args)
                ):
                    rebuilt.extend([tok, args[k + 1]])
                    k += 2
                    continue
                rebuilt.append(tok)
                k += 1
            args[:] = hoisted + rebuilt
        return super().parse_args(ctx, args)

    def invoke(self, ctx: Any) -> object:
        try:
            return super().invoke(ctx)
        except CLIError as exc:
            prefix = (
                f"[red]Error ({exc.status_code}):[/red]" if exc.status_code else "[red]Error:[/red]"
            )
            err_console.print(f"{prefix} {escape(exc.message)}")
            raise typer.Exit(1) from exc


app = typer.Typer(
    name="gitseed",
    cls=GlobalOptionsGroup,
    help=(
        "GitSeed CLI: kubectl-inspired command-line interface for "
        "GitSeed SDLC orchestration, stage gates, and Markdown manifests."
    ),
    no_args_is_help=True,
    add_completion=False,
)


def _version_callback(value: bool) -> None:
    if value:
        typer.echo(f"gitseed {__version__}")
        raise typer.Exit(0)


@app.callback()
def main_callback(
    ctx: typer.Context,
    project: str | None = typer.Option(
        None,
        "-p",
        "--project",
        envvar="GITSEED_PROJECT",
        help="Target project slug or ID (overrides context default).",
    ),
    output: str = typer.Option(
        "table",
        "-o",
        "--output",
        help="Output format: table | wide | json | md.",
    ),
    context: str | None = typer.Option(
        None,
        "--context",
        envvar="GITSEED_CONTEXT",
        help="Named CLI context to use.",
    ),
    api_url: str | None = typer.Option(
        None,
        "--api-url",
        envvar="GITSEED_API_URL",
        help="GitSeed Core API base URL.",
    ),
    token: str | None = typer.Option(
        None,
        "--token",
        envvar="GITSEED_TOKEN",
        help="GitSeed personal access token (gsp_...).",
    ),
    version: bool | None = typer.Option(
        None,
        "--version",
        "-V",
        callback=_version_callback,
        is_eager=True,
        help="Show GitSeed CLI version and exit.",
    ),
) -> None:
    valid_outputs = {"table", "wide", "json", "md"}
    fmt = output.strip().lower()
    if fmt not in valid_outputs:
        err_console.print(
            f"[red]Error:[/red] Unsupported output format '{escape(output)}'. "
            f"Choose one of: {', '.join(sorted(valid_outputs))}."
        )
        raise typer.Exit(2)

    ctx.obj = RuntimeOptions(
        context=context,
        api_url=api_url,
        token=token,
        project=project,
        output=fmt,
    )


register_resource_commands(app)
register_workflow_commands(app)
register_auth_commands(app)
app.add_typer(member_app, name="member")
app.add_typer(receipt_app, name="receipt")
app.add_typer(routine_app, name="routine")
app.add_typer(sandbox_app, name="sandbox")
app.add_typer(session_app, name="session")


@app.command("tui")
@app.command("dash", hidden=True)
def tui_cmd(
    ctx: typer.Context,
    project: str | None = typer.Option(
        None,
        "-p",
        "--project",
        help="Initial project filter (slug or ID).",
    ),
    view: str = typer.Option(
        "seeds",
        "--view",
        "-v",
        help="Initial view: seeds | projects | runs | backends | routines.",
    ),
    refresh: float = typer.Option(
        3.0,
        "--refresh",
        help="Auto-refresh interval in seconds.",
    ),
    once: bool = typer.Option(
        False,
        "--once",
        help="Render a single dashboard frame and exit.",
    ),
) -> None:
    """Launch the interactive GitSeed Terminal UI (TUI) dashboard."""
    chosen_view = view.strip().lower()
    if chosen_view not in VIEWS:
        err_console.print(
            f"[red]Error:[/red] Unknown TUI view '{escape(view)}'. Choose one of: {', '.join(VIEWS)}."
        )
        raise typer.Exit(2)

    opts = get_opts(ctx)
    client = make_client(ctx)
    target_project = project or opts.project or client.default_project
    run_tui(
        client,
        initial_project=target_project,
        initial_view=chosen_view,
        refresh_interval=refresh,
        once=once,
    )


def cli() -> None:
    """Entrypoint wrapper that renders CLIError cleanly without raw tracebacks."""
    try:
        app()
    except CLIError as exc:
        prefix = (
            f"[red]Error ({exc.status_code}):[/red]" if exc.status_code else "[red]Error:[/red]"
        )
        err_console.print(f"{prefix} {escape(exc.message)}")
        sys.exit(1)


if __name__ == "__main__":
    cli()
