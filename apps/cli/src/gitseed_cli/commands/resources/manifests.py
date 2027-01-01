from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from collections.abc import Callable
from decimal import Decimal
from pathlib import Path
from typing import Any

import typer
from gitseed_common.enums import SeedAutonomy, SeedStage, WorkflowTrack
from gitseed_common.schemas import CreateSeedRequest

from gitseed_cli.client import CLIError, GitSeedClient
from gitseed_cli.commands.resources.common import (
    _export_resource_markdown,
    _res_client,
    _res_opts,
    _split_editor_command,
    normalize_resource,
)
from gitseed_cli.formatting import console, dump_json, err_console, escape
from gitseed_cli.manifest import (
    ParsedManifest,
    build_agent_requests,
    build_create_seed_request,
    build_policy_request,
    build_project_requests,
    build_skill_requests,
    build_update_seed_request,
    parse_markdown_manifest,
)

create_app = typer.Typer(
    name="create",
    help="Create a new seed from flags or a Markdown manifest.",
    no_args_is_help=True,
)


def _upsert_resource(
    lookup: str,
    get_fn: Callable[[str], Any],
    update_fn: Callable[[str], Any],
    create_fn: Callable[[], Any],
    fmt_fn: Callable[[Any, str], str],
) -> str:
    if lookup:
        try:
            existing = get_fn(lookup)
            return fmt_fn(update_fn(existing.id), "configured")
        except CLIError as exc:
            if exc.status_code != 404:
                raise
    return fmt_fn(create_fn(), "created")


def _apply_seed_manifest(
    client: GitSeedClient,
    manifest: ParsedManifest,
    source: str,
    project_override: str | None,
) -> str:
    fm = manifest.frontmatter
    eff_proj = fm.get("project") or project_override or client.default_project
    seed_ref = (
        fm.get("id")
        or fm.get("seed")
        or (f"{eff_proj}#{fm['number']}" if fm.get("number") is not None and eff_proj else None)
    )
    if not seed_ref:
        raise CLIError(
            f"{source}: 'gitseed apply' updates existing seeds "
            "(requires 'id' or 'seed: <project>#<number>' "
            f"in frontmatter). To create a new seed from a file, run: gitseed create seed -f {source}"
        )
    existing = client.get_seed(str(seed_ref), project_override=project_override)
    update_req = build_update_seed_request(manifest, existing_seed=existing, source=source)
    if "policy" in fm and "policy_id" not in fm:
        raw_policy = fm.get("policy")
        if raw_policy is None or str(raw_policy).strip() == "":
            update_req.policy_id = None
        else:
            update_req.policy_id = client.resolve_policy_ref(
                str(raw_policy), project_id_or_slug=existing.project_id
            )
    elif update_req.policy_id:
        update_req.policy_id = client.resolve_policy_ref(
            str(update_req.policy_id), project_id_or_slug=existing.project_id
        )
    updated = client.update_seed(existing.id, update_req)
    return f"seed/{updated.id} (#{updated.number} '{updated.title}') configured"


def _apply_agent_manifest(
    client: GitSeedClient, manifest: ParsedManifest, source: str, _proj: str | None
) -> str:
    create_ag, update_ag = build_agent_requests(manifest, source=source)
    lookup = str(manifest.frontmatter.get("id") or manifest.frontmatter.get("handle") or "").strip().lstrip("@")
    return _upsert_resource(
        lookup,
        client.get_agent,
        lambda eid: client.update_agent(eid, update_ag),
        lambda: client.create_agent(create_ag),
        lambda ag, verb: f"agent/@{ag.handle} ({ag.id}) {verb}",
    )


def _apply_skill_manifest(
    client: GitSeedClient, manifest: ParsedManifest, source: str, _proj: str | None
) -> str:
    create_sk, update_sk = build_skill_requests(manifest, source=source)
    lookup = str(manifest.frontmatter.get("id") or manifest.frontmatter.get("slug") or "").strip()
    return _upsert_resource(
        lookup,
        client.get_skill,
        lambda eid: client.update_skill(eid, update_sk),
        lambda: client.create_skill(create_sk),
        lambda sk, verb: f"skill/{sk.slug} ({sk.id}) {verb}",
    )


def _apply_project_manifest(
    client: GitSeedClient, manifest: ParsedManifest, source: str, _proj: str | None
) -> str:
    create_pr, update_pr = build_project_requests(manifest, source=source)
    lookup = str(manifest.frontmatter.get("id") or manifest.frontmatter.get("slug") or "").strip()
    return _upsert_resource(
        lookup,
        client.get_project,
        lambda eid: client.update_project(eid, update_pr),
        lambda: client.create_project(create_pr),
        lambda pr, verb: f"project/{pr.slug} ({pr.id}) {verb}",
    )


def _apply_policy_manifest(
    client: GitSeedClient, manifest: ParsedManifest, source: str, project_override: str | None
) -> str:
    fm = manifest.frontmatter
    raw_agent = fm.get("agent") or fm.get("agent_id")
    resolved_agent_id = client.resolve_agent_id(str(raw_agent)) if raw_agent else None
    raw_policy_ref = fm.get("policy") or fm.get("policy_id")
    stage, manifest_proj, org_req, proj_req = build_policy_request(
        manifest, resolved_agent_id=resolved_agent_id, source=source
    )
    target_proj = manifest_proj or project_override
    resolved_policy_id = (
        client.resolve_policy_ref(str(raw_policy_ref), project_id_or_slug=target_proj)
        if raw_policy_ref
        else None
    )
    policy_suffix = f" ({raw_policy_ref})" if raw_policy_ref else ""
    if target_proj:
        pol = client.update_project_policy(
            target_proj, stage.value, proj_req, policy_id=resolved_policy_id
        )
        return f"policy/{target_proj}:{pol.stage}{policy_suffix} configured"
    pol = client.update_org_policy(stage.value, org_req, policy_id=resolved_policy_id)
    return f"policy/org:{pol.stage}{policy_suffix} configured"


_APPLY_DISPATCH: dict[str, Callable[[GitSeedClient, ParsedManifest, str, str | None], str]] = {
    "Seed": _apply_seed_manifest,
    "Agent": _apply_agent_manifest,
    "Skill": _apply_skill_manifest,
    "Project": _apply_project_manifest,
    "Policy": _apply_policy_manifest,
}


def apply_parsed_manifest(
    client: GitSeedClient,
    manifest: ParsedManifest,
    *,
    source: str,
    project_override: str | None = None,
) -> str:
    """Apply a single ParsedManifest against the API and return a status summary line."""
    if manifest.ignored_readonly_sections:
        sections_str = ", ".join(manifest.ignored_readonly_sections)
        err_console.print(
            f"[yellow]Note:[/yellow] {escape(str(source))}: ignored read-only "
            f"workflow sections ({escape(sections_str)})."
        )
    handler = _APPLY_DISPATCH.get(manifest.kind)
    if handler is None:
        raise CLIError(f"{source}: Unsupported manifest kind '{manifest.kind}'.")
    return handler(client, manifest, source, project_override)


@create_app.command("seed")
def create_seed_cmd(
    ctx: typer.Context,
    title: str | None = typer.Argument(
        default=None, help="Seed title (omit when creating from -f <seed.md>)."
    ),
    file: Path | None = typer.Option(
        None, "-f", "--file", help="Path to a Seed Markdown manifest (.md)."
    ),
    summary: str = typer.Option("", "--summary", help="Concise seed summary."),
    spec: str = typer.Option("", "--spec", help="Technical specification."),
    criterion: list[str] | None = typer.Option(
        None, "--criterion", "-c", help="Acceptance criterion (repeatable)."
    ),
    autonomy: SeedAutonomy = typer.Option(
        SeedAutonomy.SUPERVISED, "--autonomy", help="Autonomy mode."
    ),
    budget_cap: float | None = typer.Option(
        None, "--budget-cap", help="Optional seed budget cap in USD."
    ),
    tag: list[str] | None = typer.Option(None, "--tag", help="Tag to attach (repeatable)."),
    stage: SeedStage | None = typer.Option(
        None, "--stage", help="Optional initial SDLC stage override."
    ),
    track: WorkflowTrack | None = typer.Option(
        None,
        "--track",
        help="Optional workflow track: streamlined | full | fast_track.",
    ),
    policy: str | None = typer.Option(
        None,
        "--policy",
        help="Optional Named Policy ID (plc_...) or slug attached to the project.",
    ),
    fast_track: bool = typer.Option(
        False, "--fast-track", help="Skip Ideate and Plan and start directly in Execute."
    ),
    staged: bool = typer.Option(
        False, "--staged", help="Stage the seed without starting an agent run immediately."
    ),
) -> None:
    """Create a new seed in a project from a title or -f seed.md."""
    opts = _res_opts(ctx)
    client = _res_client(ctx)

    effective_fast_track = fast_track or track == WorkflowTrack.FAST_TRACK

    if file is not None:
        if str(file) == "-":
            raw_text = sys.stdin.read()
        elif file.is_file():
            raw_text = file.read_text(encoding="utf-8")
        else:
            raise CLIError(f"Path '{file}' does not exist.")
        manifest = parse_markdown_manifest(raw_text, source=str(file))
        if manifest.kind != "Seed":
            raise CLIError(
                f"{file}: Expected 'kind: Seed', got 'kind: {manifest.kind}'. "
                "Use 'gitseed apply -f' for configuration manifests."
            )
        if manifest.ignored_readonly_sections:
            sections_str = ", ".join(manifest.ignored_readonly_sections)
            err_console.print(
                f"[yellow]Note:[/yellow] {escape(str(file))}: ignored read-only "
                f"workflow sections ({escape(sections_str)})."
            )
        proj_ref = client.resolve_project_ref(
            opts.project or manifest.frontmatter.get("project")
        )
        project = client.get_project(proj_ref)
        req = build_create_seed_request(manifest, project_id=project.id, source=str(file))
        raw_policy = policy or manifest.frontmatter.get("policy") or req.policy_id
        if raw_policy:
            req.policy_id = client.resolve_policy_ref(
                str(raw_policy), project_id_or_slug=project.id
            )
        if track is not None:
            req.workflow_track = track
        if stage is not None:
            req.stage = stage
        if effective_fast_track:
            req.fast_track = True
            req.workflow_track = WorkflowTrack.FAST_TRACK
            req.stage = SeedStage.EXECUTE
        if staged:
            req.staged = True
    else:
        if not title or not title.strip():
            raise CLIError("Provide a seed title or pass -f <seed.md> to create a seed.")
        project = client.get_project(client.resolve_project_ref(opts.project))
        resolved_policy_id = (
            client.resolve_policy_ref(policy, project_id_or_slug=project.id)
            if policy
            else None
        )
        req = CreateSeedRequest(
            project_id=project.id,
            title=title.strip(),
            description=summary.strip(),
            specification=spec.strip(),
            acceptance_criteria=list(criterion or []),
            autonomy=autonomy,
            budget_cap=Decimal(str(budget_cap)) if budget_cap is not None else None,
            tags=list(tag or []),
            stage=SeedStage.EXECUTE if effective_fast_track else stage,
            fast_track=effective_fast_track,
            workflow_track=(
                WorkflowTrack.FAST_TRACK if effective_fast_track else track
            ),
            policy_id=resolved_policy_id,
            staged=staged,
        )

    created = client.create_seed(req)
    if opts.output == "json":
        dump_json(created)
        return
    console.print(
        f"[green]✓[/green] Created seed [bold]{escape(project.slug)}#{created.number}[/bold] "
        f"({escape(created.id)}) in stage [bold]{escape(str(created.stage))}[/bold]: "
        f"{escape(created.title)}"
    )


def apply_cmd(
    ctx: typer.Context,
    file: Path = typer.Option(
        ...,
        "-f",
        "--file",
        help="Markdown manifest file (.md), directory of .md files, or '-' for stdin.",
    ),
) -> None:
    """Apply config manifests (Agent, Skill, Policy, Project) or update an existing Seed."""
    opts = _res_opts(ctx)
    client = _res_client(ctx)

    sources: list[tuple[str, str]] = []
    if str(file) == "-":
        sources.append(("<stdin>", sys.stdin.read()))
    elif file.is_dir():
        md_files = sorted(file.glob("*.md"))
        if not md_files:
            raise CLIError(f"No .md manifest files found in directory '{file}'.")
        sources.extend((str(p), p.read_text(encoding="utf-8")) for p in md_files)
    elif file.is_file():
        sources.append((str(file), file.read_text(encoding="utf-8")))
    else:
        raise CLIError(f"Path '{file}' does not exist.")

    results: list[str] = []
    for src_name, content in sources:
        manifest = parse_markdown_manifest(content, source=src_name)
        summary = apply_parsed_manifest(
            client, manifest, source=src_name, project_override=opts.project
        )
        results.append(summary)
        if opts.output != "json":
            console.print(f"[green]✓[/green] {escape(summary)}")

    if opts.output == "json":
        dump_json({"applied": results})


def edit_cmd(
    ctx: typer.Context,
    resource: str = typer.Argument(
        ..., help="Resource type to edit (seed, agent, skill, project, policy)."
    ),
    resource_id: str = typer.Argument(
        ..., help="Resource ID, slug, @handle, or project#number."
    ),
    policy: str | None = typer.Option(
        None,
        "--policy",
        help="Optional Named Policy ID or slug when editing stage policies.",
    ),
) -> None:
    """Edit a resource in $EDITOR as a Markdown manifest and apply changes on save."""
    import gitseed_cli.commands.resources as res_pkg

    opts = _res_opts(ctx)
    client = _res_client(ctx)
    res = normalize_resource(resource)
    original_md = _export_resource_markdown(
        client, res, resource_id, project_override=opts.project, policy=policy
    )

    editor = os.environ.get("VISUAL") or os.environ.get("EDITOR")
    updated_md: str | None = None
    need_tempfile = bool(editor)

    if not need_tempfile:
        try:
            import click  # type: ignore[import-not-found]

            updated_md = click.edit(original_md, extension=".md")
            if updated_md is None:
                if opts.output == "json":
                    dump_json({"edited": False, "reason": "cancelled", "resource": res, "id": resource_id})
                else:
                    console.print("[dim]Edit cancelled, no changes made.[/dim]")
                return
        except ImportError:
            need_tempfile = True

    if need_tempfile:
        with tempfile.NamedTemporaryFile(
            mode="w+", suffix=f"-{res}.md", encoding="utf-8", delete=False
        ) as tmp:
            tmp_path = Path(tmp.name)
            tmp.write(original_md)
        try:
            cmd = (
                _split_editor_command(editor) + [str(tmp_path)]
                if editor
                else (["notepad", str(tmp_path)] if os.name == "nt" else ["vi", str(tmp_path)])
            )
            try:
                res_pkg.subprocess.run(cmd, check=True)
            except subprocess.CalledProcessError as exc:
                raise CLIError(
                    f"Editor '{cmd[0]}' exited with status {exc.returncode}; no changes applied."
                ) from exc
            except OSError as exc:
                raise CLIError(f"Could not launch editor '{cmd[0]}': {exc}") from exc
            updated_md = tmp_path.read_text(encoding="utf-8")
        finally:
            try:
                tmp_path.unlink(missing_ok=True)
            except OSError:
                pass

    assert updated_md is not None
    if updated_md.strip() == original_md.strip():
        if opts.output == "json":
            dump_json({"edited": False, "reason": "unchanged", "resource": res, "id": resource_id})
        else:
            console.print("[dim]No changes detected.[/dim]")
        return

    manifest = parse_markdown_manifest(updated_md, source=f"{res}/{resource_id}")
    summary = apply_parsed_manifest(
        client, manifest, source=f"{res}/{resource_id}", project_override=opts.project
    )
    if opts.output == "json":
        dump_json({"edited": True, "applied": summary, "resource": res, "id": resource_id})
    else:
        console.print(f"[green]✓[/green] {escape(summary)}")
