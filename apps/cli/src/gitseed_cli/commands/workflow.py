from __future__ import annotations

from collections.abc import Callable
from decimal import Decimal

import typer
from gitseed_common.enums import ApprovalDecision, SeedStage, SeedStatus
from gitseed_common.schemas import (
    ApprovalResponse,
    ApproveCheckpointRequest,
    CreateApprovalRequest,
    CreateRunRequest,
    CreateSeedCommentRequest,
    SeedResponse,
)
from rich.markdown import Markdown
from rich.panel import Panel

from gitseed_cli.client import CLIError, GitSeedClient
from gitseed_cli.commands.log_stream import (
    is_routine_target,
    resolve_active_routine_run_id,
)
from gitseed_cli.config import get_opts, make_client
from gitseed_cli.formatting import (
    MENTION_RE,
    console,
    dump_json,
    escape,
    format_steer_body,
    resolve_stage_agent_handle_from_policies,
    sanitize_terminal,
)

_MENTION_RE = MENTION_RE


def _resolve_stage_agent_handle(
    client: GitSeedClient,
    project_id: str,
    stage: str,
    *,
    policy_id: str | None = None,
) -> str:
    try:
        policies = client.list_project_policies(project_id, policy_id=policy_id)
    except Exception:
        policies = []
    return resolve_stage_agent_handle_from_policies(
        policies,
        stage,
        lambda agent_id: client.get_agent(agent_id).handle,
    )


def _run_gate_decision(
    ctx: typer.Context,
    seed_ref: str,
    *,
    decision: ApprovalDecision,
    comment: str | None,
    render_message: Callable[[ApprovalResponse, SeedResponse], str],
) -> None:
    opts = get_opts(ctx)
    client = make_client(ctx)
    approval = client.create_seed_approval(
        seed_ref,
        CreateApprovalRequest(decision=decision, comment=comment),
        project_override=opts.project,
    )
    updated_seed = client.get_seed(approval.seed_id)
    if opts.output == "json":
        dump_json(
            {
                "approval": approval.model_dump(mode="json"),
                "seed": updated_seed.model_dump(mode="json"),
            }
        )
        return
    console.print(render_message(approval, updated_seed))


def _run_seed_transition(
    ctx: typer.Context,
    mutate_fn: Callable[[GitSeedClient, str | None], SeedResponse],
    render_message: Callable[[SeedResponse], str],
) -> None:
    opts = get_opts(ctx)
    client = make_client(ctx)
    seed = mutate_fn(client, opts.project)
    if opts.output == "json":
        dump_json(seed)
        return
    console.print(render_message(seed))


def approve_cmd(
    ctx: typer.Context,
    seed_ref: str = typer.Argument(..., help="Seed reference (<project>#<number> or sed_...)."),
    message: str | None = typer.Option(
        None, "-m", "--message", help="Optional approval comment."
    ),
    checkpoint: float | None = typer.Option(
        None,
        "--checkpoint",
        help="Raise spend checkpoint approved_through amount (USD) instead of a stage gate.",
    ),
) -> None:
    """Approve a seed's current stage gate (or raise its spend checkpoint)."""
    if checkpoint is not None:
        opts = get_opts(ctx)
        client = make_client(ctx)
        sd = client.approve_checkpoint(
            seed_ref,
            ApproveCheckpointRequest(approved_through=Decimal(str(checkpoint))),
            project_override=opts.project,
        )
        if opts.output == "json":
            dump_json(sd)
        else:
            amt = float(sd.checkpoint_approved_through)
            console.print(
                f"[green]✓[/green] Approved spend checkpoint for seed "
                f"[bold]#{sd.number}[/bold] through [bold]${amt:.2f}[/bold] "
                f"(status: {escape(str(sd.status))})."
            )
        return

    _run_gate_decision(
        ctx,
        seed_ref,
        decision=ApprovalDecision.APPROVED,
        comment=message.strip() if message and message.strip() else None,
        render_message=lambda apr, sd: (
            f"[green]✓[/green] Approved stage [bold]{escape(str(apr.stage))}[/bold] on seed "
            f"[bold]#{sd.number}[/bold] -> "
            f"stage: [bold]{escape(str(sd.stage))}[/bold], "
            f"status: [bold]{escape(str(sd.status))}[/bold]."
        ),
    )


def request_changes_cmd(
    ctx: typer.Context,
    seed_ref: str = typer.Argument(..., help="Seed reference (<project>#<number> or sed_...)."),
    message: str = typer.Option(
        ..., "-m", "--message", help="Feedback explaining the requested changes."
    ),
) -> None:
    """Request changes on a seed's current stage gate."""
    _run_gate_decision(
        ctx,
        seed_ref,
        decision=ApprovalDecision.CHANGES_REQUESTED,
        comment=message.strip(),
        render_message=lambda apr, sd: (
            f"[yellow]✓[/yellow] Requested changes on stage "
            f"[bold]{escape(str(apr.stage))}[/bold] "
            f"for seed [bold]#{sd.number}[/bold] -> "
            f"stage: [bold]{escape(str(sd.stage))}[/bold], "
            f"status: [bold]{escape(str(sd.status))}[/bold]."
        ),
    )


def reject_cmd(
    ctx: typer.Context,
    seed_ref: str = typer.Argument(..., help="Seed reference (<project>#<number> or sed_...)."),
    message: str = typer.Option(..., "-m", "--message", help="Reason for rejecting the seed."),
) -> None:
    """Reject a seed's stage gate and close the seed."""
    _run_gate_decision(
        ctx,
        seed_ref,
        decision=ApprovalDecision.REJECTED,
        comment=message.strip(),
        render_message=lambda apr, sd: (
            f"[red]✓[/red] Rejected seed [bold]#{sd.number}[/bold] "
            f"at stage [bold]{escape(str(apr.stage))}[/bold] "
            f"(status: [bold]{escape(str(sd.status))}[/bold])."
        ),
    )


def comment_cmd(
    ctx: typer.Context,
    seed_ref: str = typer.Argument(..., help="Seed reference (<project>#<number> or sed_...)."),
    message: str = typer.Argument(..., help="Discussion comment text."),
) -> None:
    """Post a plain discussion comment on a seed."""
    opts = get_opts(ctx)
    client = make_client(ctx)
    comment = client.create_seed_comment(
        seed_ref,
        CreateSeedCommentRequest(body=message.strip()),
        project_override=opts.project,
    )
    if opts.output == "json":
        dump_json(comment)
        return
    console.print(
        f"[green]✓[/green] Posted comment ({escape(str(comment.id))}) "
        f"on seed {escape(str(comment.seed_id))}."
    )


def steer_cmd(
    ctx: typer.Context,
    seed_ref: str = typer.Argument(..., help="Seed reference (<project>#<number> or sed_...)."),
    message: str = typer.Argument(..., help="Steering instruction for the stage agent."),
    agent: str | None = typer.Option(
        None,
        "--agent",
        "-a",
        help="Explicit @handle to mention (defaults to active stage agent).",
    ),
) -> None:
    """Steer a seed's stage agent with an @mention comment."""
    opts = get_opts(ctx)
    client = make_client(ctx)
    seed = client.get_seed(seed_ref, project_override=opts.project)

    handle = (
        agent.strip().lstrip("@")
        if agent
        else _resolve_stage_agent_handle(
            client, seed.project_id, str(seed.stage), policy_id=seed.policy_id
        )
    )
    body = format_steer_body(message, handle)

    comment = client.create_seed_comment(
        seed.id,
        CreateSeedCommentRequest(body=body),
    )
    if opts.output == "json":
        dump_json(comment)
        return
    console.print(
        f"[green]✓[/green] Sent steering directive to [bold]@{escape(handle)}[/bold] "
        f"on seed [bold]#{seed.number}[/bold] ({escape(str(comment.id))})."
    )


def retry_cmd(
    ctx: typer.Context,
    seed_ref: str = typer.Argument(..., help="Seed reference (<project>#<number> or sed_...)."),
) -> None:
    """Retry a seed that has failed, is blocked, or was stopped."""
    opts = get_opts(ctx)
    client = make_client(ctx)
    seed = client.get_seed(seed_ref, project_override=opts.project)

    if seed.status not in {SeedStatus.FAILED, SeedStatus.BLOCKED, SeedStatus.STOPPED}:
        raise CLIError(
            f"Seed #{seed.number} ({seed.id}) has status '{seed.status}'. "
            "Only 'failed' or 'blocked' (or 'stopped') seeds can be retried; "
            "normal stage runs are started by the scheduler."
        )

    run = client.create_run(CreateRunRequest(seed_id=seed.id))
    if opts.output == "json":
        dump_json(run)
        return
    console.print(
        f"[green]✓[/green] Queued retry run [bold]{escape(str(run.id))}[/bold] "
        f"(attempt #{run.attempt}) for seed [bold]#{seed.number}[/bold] "
        f"in stage [bold]{escape(str(run.stage))}[/bold]."
    )


def start_cmd(
    ctx: typer.Context,
    seed_ref: str = typer.Argument(..., help="Seed reference (<project>#<number> or sed_...)."),
) -> None:
    """Start a staged seed so its stage agent begins running."""
    _run_seed_transition(
        ctx,
        lambda c, proj: c.start_seed(seed_ref, project_override=proj),
        lambda sd: (
            f"[green]✓[/green] Started seed [bold]#{sd.number}[/bold] ({escape(str(sd.id))}) "
            f"in stage [bold]{escape(str(sd.stage))}[/bold] "
            f"(status: [bold]{escape(str(sd.status))}[/bold])."
        ),
    )


def advance_cmd(
    ctx: typer.Context,
    seed_ref: str = typer.Argument(..., help="Seed reference (<project>#<number> or sed_...)."),
    stage: SeedStage | None = typer.Option(
        None, "--stage", help="Optional target stage to advance to."
    ),
    fast_track: bool = typer.Option(
        False,
        "--fast-track",
        help="Skip Ideate and Plan and fast-track directly to Execute.",
    ),
) -> None:
    """Manually advance a seed to the next SDLC stage (or --fast-track to Execute)."""
    target_stage = (
        SeedStage.EXECUTE.value
        if fast_track and stage is None
        else (stage.value if stage is not None else None)
    )
    _run_seed_transition(
        ctx,
        lambda c, proj: c.advance_seed(
            seed_ref, stage=target_stage, fast_track=fast_track, project_override=proj
        ),
        lambda sd: (
            f"[green]✓[/green] Advanced seed [bold]#{sd.number}[/bold] ({escape(str(sd.id))}) "
            f"to stage [bold]{escape(str(sd.stage))}[/bold] "
            f"(status: [bold]{escape(str(sd.status))}[/bold])."
        ),
    )


def move_back_cmd(
    ctx: typer.Context,
    seed_ref: str = typer.Argument(..., help="Seed reference (<project>#<number> or sed_...)."),
    stage: SeedStage = typer.Option(
        ..., "--stage", help="Earlier SDLC stage to return the seed to."
    ),
    message: str = typer.Option(
        "Moved back via CLI",
        "-m",
        "--message",
        help="Reason or instructions for moving back.",
    ),
) -> None:
    """Move a seed back to an earlier SDLC stage."""
    reason = message.strip() or "Moved back via CLI"
    _run_seed_transition(
        ctx,
        lambda c, proj: c.move_seed_back(
            seed_ref, stage=stage.value, reason=reason, project_override=proj
        ),
        lambda sd: (
            f"[yellow]✓[/yellow] Moved seed [bold]#{sd.number}[/bold] ({escape(str(sd.id))}) "
            f"back to stage [bold]{escape(str(sd.stage))}[/bold] "
            f"(status: [bold]{escape(str(sd.status))}[/bold])."
        ),
    )


def stop_cmd(
    ctx: typer.Context,
    seed_ref: str = typer.Argument(..., help="Seed reference (<project>#<number> or sed_...)."),
) -> None:
    """Stop an active seed and cancel its running agent execution."""
    _run_seed_transition(
        ctx,
        lambda c, proj: c.stop_seed(seed_ref, project_override=proj),
        lambda sd: (
            f"[yellow]✓[/yellow] Stopped seed [bold]#{sd.number}[/bold] ({escape(str(sd.id))}) "
            f"in stage [bold]{escape(str(sd.stage))}[/bold] "
            f"(status: [bold]{escape(str(sd.status))}[/bold])."
        ),
    )


def resume_cmd(
    ctx: typer.Context,
    seed_ref: str = typer.Argument(..., help="Seed reference (<project>#<number> or sed_...)."),
) -> None:
    """Resume a stopped seed and restart its stage agent execution."""
    _run_seed_transition(
        ctx,
        lambda c, proj: c.resume_seed(seed_ref, project_override=proj),
        lambda sd: (
            f"[green]✓[/green] Resumed seed [bold]#{sd.number}[/bold] ({escape(str(sd.id))}) "
            f"in stage [bold]{escape(str(sd.stage))}[/bold] "
            f"(status: [bold]{escape(str(sd.status))}[/bold])."
        ),
    )


def cancel_cmd(
    ctx: typer.Context,
    target: str = typer.Argument(
        ...,
        help=(
            "Run ID (run_... / rrn_...), routine ref (rtn_..., slug, project/slug), "
            "or seed reference (<project>#<number>)."
        ),
    ),
) -> None:
    """Cancel an active stage run or routine run."""
    opts = get_opts(ctx)
    client = make_client(ctx)
    cleaned = target.strip()

    if is_routine_target(cleaned):
        target_rrn_id = resolve_active_routine_run_id(
            client, cleaned, project_override=opts.project
        )
        cancelled_rrn = client.cancel_routine_run(target_rrn_id)
        if opts.output == "json":
            dump_json(cancelled_rrn)
            return
        console.print(
            f"[green]✓[/green] Cancelled routine run [bold]{escape(str(cancelled_rrn.id))}[/bold] "
            f"(status: {escape(str(cancelled_rrn.status))})."
        )
        return

    if cleaned.startswith("run_"):
        run_id = cleaned
    else:
        seed = client.get_seed(target, project_override=opts.project)
        active_runs = client.list_runs(seed_id=seed.id, active_only=True, limit=1)
        if not active_runs:
            raise CLIError(f"No active run found for seed #{seed.number} ({seed.id}).")
        run_id = active_runs[0].id

    cancelled = client.cancel_run(run_id)
    if opts.output == "json":
        dump_json(cancelled)
        return
    console.print(
        f"[green]✓[/green] Cancelled run [bold]{escape(str(cancelled.id))}[/bold] "
        f"(status: {escape(str(cancelled.status))})."
    )


def close_cmd(
    ctx: typer.Context,
    seed_ref: str = typer.Argument(..., help="Seed reference (<project>#<number> or sed_...)."),
) -> None:
    """Close an open seed without merging."""
    _run_seed_transition(
        ctx,
        lambda c, proj: c.close_seed(seed_ref, project_override=proj),
        lambda sd: (
            f"[green]✓[/green] Closed seed [bold]#{sd.number}[/bold] ({escape(str(sd.id))})."
        ),
    )


def reopen_cmd(
    ctx: typer.Context,
    seed_ref: str = typer.Argument(..., help="Seed reference (<project>#<number> or sed_...)."),
) -> None:
    """Reopen a closed seed (requires project maintainer privileges)."""
    _run_seed_transition(
        ctx,
        lambda c, proj: c.reopen_seed(seed_ref, project_override=proj),
        lambda sd: (
            f"[green]✓[/green] Reopened seed [bold]#{sd.number}[/bold] ({escape(str(sd.id))}) "
            f"in stage [bold]{escape(str(sd.stage))}[/bold] "
            f"(status: [bold]{escape(str(sd.status))}[/bold])."
        ),
    )


def ask_cmd(
    ctx: typer.Context,
    prompt: str = typer.Argument(..., help="Question or request for @coordinator."),
    seed: str | None = typer.Option(
        None, "-s", "--seed", help="Optional seed reference for context."
    ),
    mode: str = typer.Option(
        "general",
        "--mode",
        help="Coordinator chat mode: general | brainstorm.",
    ),
    propose_seeds: bool = typer.Option(
        False,
        "--propose-seeds",
        help="Ask @coordinator to propose structured seeds.",
    ),
) -> None:
    """Ask @coordinator a question with live project and seed context."""
    opts = get_opts(ctx)
    client = make_client(ctx)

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

    resp = client.chat_coordinator(
        prompt,
        project_id=proj_id,
        seed_id=seed_id,
        mode=mode,
        propose_seeds=propose_seeds,
    )
    if opts.output == "json":
        dump_json(resp)
        return
    console.print(
        Panel(
            Markdown(sanitize_terminal(resp.reply)),
            title=f"@{escape(str(resp.agent_handle))} ({escape(str(resp.model))})",
            expand=False,
        )
    )
    if resp.referenced_files:
        escaped_refs = ", ".join(escape(str(rf)) for rf in resp.referenced_files)
        console.print(f"[dim]Referenced files:[/dim] {escaped_refs}")
    if resp.proposed_seeds:
        console.print("\n[bold cyan]Proposed Seeds:[/bold cyan]")
        for idx, prop in enumerate(resp.proposed_seeds, start=1):
            console.print(
                f"  [bold]{idx}. {escape(str(prop.title))}[/bold] "
                f"(autonomy: {escape(str(prop.autonomy))})"
            )
            if prop.description:
                console.print(f"     {escape(str(prop.description))}")


def register_workflow_commands(app: typer.Typer) -> None:
    app.command("approve")(approve_cmd)
    app.command("request-changes")(request_changes_cmd)
    app.command("reject")(reject_cmd)
    app.command("comment")(comment_cmd)
    app.command("steer")(steer_cmd)
    app.command("retry")(retry_cmd)
    app.command("start")(start_cmd)
    app.command("advance")(advance_cmd)
    app.command("move-back")(move_back_cmd)
    app.command("stop")(stop_cmd)
    app.command("resume")(resume_cmd)
    app.command("cancel")(cancel_cmd)
    app.command("close")(close_cmd)
    app.command("reopen")(reopen_cmd)
    app.command("ask")(ask_cmd)
