from __future__ import annotations

import os
import shlex

import typer

from gitseed_cli.client import CLIError, GitSeedClient
from gitseed_cli.config import RuntimeOptions
from gitseed_cli.manifest import (
    agent_to_markdown,
    policy_to_markdown,
    project_to_markdown,
    seed_to_markdown,
    skill_to_markdown,
)

RESOURCE_ALIASES: dict[str, str] = {
    "project": "project",
    "projects": "project",
    "proj": "project",
    "seed": "seed",
    "seeds": "seed",
    "task": "task",
    "tasks": "task",
    "run": "run",
    "runs": "run",
    "agent": "agent",
    "agents": "agent",
    "benchmark": "benchmark",
    "benchmarks": "benchmark",
    "bench": "benchmark",
    "skill": "skill",
    "skills": "skill",
    "policy": "policy",
    "policies": "policy",
    "pol": "policy",
    "policy-definition": "policy_definition",
    "policy-definitions": "policy_definition",
    "poldef": "policy_definition",
    "member": "member",
    "members": "member",
    "backend": "backend",
    "backends": "backend",
    "routine": "routine",
    "routines": "routine",
    "rtn": "routine",
    "sandbox": "sandbox",
    "sandboxes": "sandbox",
    "sbx": "sandbox",
    "session": "session",
    "sessions": "session",
    "user": "user",
    "users": "user",
    "token": "token",
    "tokens": "token",
}


def _res_opts(ctx: typer.Context) -> RuntimeOptions:
    import gitseed_cli.commands.resources as res_pkg

    return res_pkg.get_opts(ctx)


def _res_client(ctx: typer.Context) -> GitSeedClient:
    import gitseed_cli.commands.resources as res_pkg

    return res_pkg.make_client(ctx)


def _split_editor_command(editor: str, *, is_windows: bool | None = None) -> list[str]:
    win = (os.name == "nt") if is_windows is None else is_windows
    parts = shlex.split(editor, posix=not win)
    if win:
        parts = [
            tok[1:-1] if len(tok) >= 2 and tok[0] == '"' and tok[-1] == '"' else tok
            for tok in parts
        ]
    return parts


def normalize_resource(raw: str) -> str:
    key = raw.strip().lower()
    if key not in RESOURCE_ALIASES:
        valid = (
            "projects (proj), seeds, tasks, runs, agents, benchmarks (bench), skills, "
            "policies (pol), backends, routines (rtn), sandboxes (sbx), sessions, users, tokens"
        )
        raise CLIError(f"Unknown resource type '{raw}'. Supported resources: {valid}.")
    return RESOURCE_ALIASES[key]


def agent_handle_map(client: GitSeedClient) -> dict[str, str]:
    try:
        agents = client.list_agents(include_archived=True)
        return {a.id: f"@{a.handle}" for a in agents}
    except Exception:
        return {}


def project_slug_map(client: GitSeedClient) -> dict[str, str]:
    try:
        projects = client.list_projects(include_archived=True)
        return {p.id: p.slug for p in projects}
    except Exception:
        return {}


_agent_handle_map = agent_handle_map
_project_slug_map = project_slug_map


def _export_resource_markdown(
    client: GitSeedClient,
    res_type: str,
    target_id: str,
    *,
    project_override: str | None = None,
    policy: str | None = None,
) -> str:
    if res_type == "seed":
        seed = client.get_seed(target_id, project_override=project_override)
        slug_map = project_slug_map(client)
        tasks = client.list_seed_tasks(seed.id)
        return seed_to_markdown(
            seed,
            project_slug=slug_map.get(seed.project_id),
            tasks=tasks,
        )
    if res_type == "agent":
        agent = client.get_agent(target_id)
        return agent_to_markdown(agent)
    if res_type == "skill":
        skill = client.get_skill(target_id)
        return skill_to_markdown(skill)
    if res_type == "project":
        project = client.get_project(target_id)
        return project_to_markdown(project)
    if res_type == "policy":
        proj_ref = project_override or client.default_project
        resolved_policy_id = (
            client.resolve_policy_ref(policy, project_id_or_slug=proj_ref)
            if policy
            else None
        )
        policies = (
            client.list_project_policies(proj_ref, policy_id=resolved_policy_id)
            if proj_ref
            else client.list_org_policies(policy_id=resolved_policy_id)
        )
        matched = next(
            (p for p in policies if str(p.stage) == target_id.strip().lower()),
            None,
        )
        if matched is None:
            raise CLIError(f"Policy for stage '{target_id}' not found.")
        handles = agent_handle_map(client)
        return policy_to_markdown(
            matched,
            project_slug=proj_ref,
            agent_handle=handles.get(matched.agent_id or ""),
            policy_ref=matched.policy_slug or policy or matched.policy_id,
        )
    raise CLIError(
        "Markdown output (-o md) is supported for seed, agent, skill, "
        f"project, and policy (got '{res_type}')."
    )
