"""Container execution supervisor for GitSeed RoutineRuns (`routine_prepare`, `routine_agent`, `routine_finalize`)."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import stat
import tempfile
from contextlib import suppress
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx

from gitseed_runner.adapters import (
    create_runtime_adapter,
    detect_fatal_agent_error,
    extract_json_object,
    stream_subprocess_pipe,
    terminate_process_tree,
)
from gitseed_runner.broker_modes import (
    _parse_credentials_from_push_resp,
    clean_commit_and_push_repository,
    get_ctl_dir,
    get_workspace_dir,
    post_cli_auth_refresh,
    raise_for_completion_status,
    resolve_existing_repo_dirs,
    run_agent_phase,
    scrub_context_for_agent,
    select_preferred_pushed_sha,
    sweep_workspace_git_credentials,
    wait_for_marker,
    write_agent_done_marker,
)
from gitseed_runner.coerce import as_dict
from gitseed_runner.git_ops import clone_project_repositories, get_repo_heads
from gitseed_runner.gitsafe import (
    DEFAULT_MAX_DIFF_BYTES,
    DEFAULT_MAX_FILE_BYTES,
    construct_clean_commit_and_verify_policy,
    neutralize_git_repo,
    push_with_askpass,
    sanitize_git_dir,
)
from gitseed_runner.schemas import validate_routine_output_data

logger = logging.getLogger("gitseed_runner")

ROUTINE_SUBPROCESS_STREAM_LIMIT = 8 * 1024 * 1024  # 8 MiB


def build_routine_prompt(ctx: dict[str, Any], output_file: Path) -> str:
    """Build the structured Routine system + objective prompt for the agent CLI."""
    routine_name = str(ctx.get("routine_name") or "Routine").strip()
    agent_handle = str(ctx.get("agent_handle") or "agent").strip()
    agent_instructions = str(ctx.get("agent_instructions") or "").strip()
    user_prompt = str(ctx.get("prompt") or "").strip()
    ws_mode = str(ctx.get("workspace_mode") or "read_only").strip()
    routine_ctx = as_dict(ctx.get("routine_context"))
    skills = [s for s in (ctx.get("skills") or []) if isinstance(s, dict)]

    parts: list[str] = [
        f"# GitSeed Autonomous Routine: {routine_name}",
        f"You are `@{agent_handle}` executing an autonomous GitSeed Routine (`workspace_mode={ws_mode}`).",
    ]
    if agent_instructions:
        parts.append(f"## Agent Role & Instructions\n{agent_instructions}")

    if skills:
        skill_lines = ["## Attached Skills"]
        for sk in skills:
            skill_lines.append(f"### {sk.get('name') or sk.get('slug')}\n{sk.get('content') or ''}")
        parts.append("\n\n".join(skill_lines))

    last_ok = routine_ctx.get("last_successful_run_at")
    carryover = routine_ctx.get("carryover_note")
    last_heads = routine_ctx.get("last_repo_heads") or {}
    ignored_findings = [
        str(t).strip()
        for t in (routine_ctx.get("ignored_findings") or [])
        if str(t).strip()
    ]
    inputs = ctx.get("inputs") or {}

    ctx_lines = [
        "## Execution Context & Watermark",
        "- Full watermark JSON is also available on disk at `/workspace/.gitseed/routine_context.json`.",
        f"- **Last successful run**: `{last_ok or 'never (first run)'}`",
    ]
    if last_heads:
        ctx_lines.append(f"- **Previous green commit SHAs**: `{json.dumps(last_heads)}`")
    if carryover:
        ctx_lines.append(f"- **Carryover note from previous run**:\n> {carryover}")
    if ignored_findings:
        ignored_preview = ", ".join(f"`{t}`" for t in ignored_findings[:20])
        ctx_lines.append(
            "- **Previously ignored findings (do NOT re-flag unless severity or impact materially changed)**: "
            f"{ignored_preview}"
        )
    if inputs:
        ctx_lines.append(f"- **Run input parameters**: `{json.dumps(inputs)}`")
    prev_arts = [
        a
        for a in (routine_ctx.get("previous_artifacts") or [])
        if isinstance(a, dict) and a.get("rel_path")
    ]
    if prev_arts and routine_ctx.get("include_previous_artifacts", True) is not False:
        prev_rid = str(routine_ctx.get("previous_artifacts_run_id") or "previous run")
        prev_paths = ", ".join(f"`{a['rel_path']}`" for a in prev_arts[:10])
        ctx_lines.append(
            f"- **Previous run artifacts (`{prev_rid}`, read-only baseline)**: "
            f"Mounted at `/workspace/.gitseed/previous_artifacts/` ({prev_paths}). "
            "Read these baseline files to compute deltas, trends, or updates, and write any new/updated "
            "artifacts for THIS run under `/workspace/.gitseed/artifacts/`."
        )
    recent_runs = [
        r
        for r in (routine_ctx.get("recent_runs") or [])
        if isinstance(r, dict) and r.get("run_id")
    ]
    if recent_runs:
        recent_preview = "; ".join(
            f"`{r['run_id']}` ({r.get('outcome') or 'completed'} at {r.get('finished_at') or 'unknown'})"
            for r in recent_runs[:5]
        )
        ctx_lines.append(f"- **Recent succeeded runs**: {recent_preview}")
    if ws_mode == "read_only":
        ctx_lines.append(
            "- **Workspace access**: Read-only inspection. Do NOT expect repository changes to be pushed."
        )
    elif ws_mode == "no_repo":
        ctx_lines.append(
            "- **Workspace access**: Repo-less execution. Use your configured tools / MCP servers and shell utilities."
        )
    else:
        ctx_lines.append(
            "- **Workspace access**: Branch/PR mode (`branch_pr`). Any clean source file modifications left in `/workspace` will be verified and pushed to a routine branch."
        )
    ctx_lines.append(
        "- **Optional standalone output artifacts**: Any files written under `/workspace/.gitseed/artifacts/` "
        "(e.g. `dashboard.html`, `report.csv`, `metrics.json`, `summary.md`, `chart.svg`) are automatically "
        "collected and attached to this Routine Run for inline viewing and download."
    )
    parts.append("\n".join(ctx_lines))

    parts.append(f"## Routine Objective\n{user_prompt}")

    example_output = {
        "outcome": "nominal",
        "summary_markdown": "### Routine Summary\nConcise executive report of what was checked and concluded...",
        "findings": [
            {
                "title": "Optional actionable finding title",
                "severity": "medium",
                "file_path": "optional/path.py",
                "detail": "Explanation and recommended fix...",
            }
        ],
        "proposed_seeds": [],
        "carryover_note": "Optional compact note (<2000 chars) to remember on the next scheduled run.",
    }
    parts.append(
        "## Required Structured Output Contract\n"
        f"Before finishing, you MUST write valid JSON to `{output_file}` matching this structure:\n"
        f"```json\n{json.dumps(example_output, indent=2)}\n```\n"
        "- Set `outcome` to `\"nominal\"` when everything is healthy/quiet or when producing an informational status report / dashboard (`findings: []`), "
        "`\"findings\"` ONLY when actionable issues require operator attention, or `\"action_taken\"` when you performed changes or triage actions.\n"
        "- Do NOT create noisy `findings` or `proposed_seeds` if nothing actionable was discovered.\n"
        "- In `summary_markdown`, use inline backticks sparingly — ONLY for file paths, CLI commands, flags, identifiers, and commit hashes; keep plain numbers, dates, and percentages unformatted or bold.\n"
        "- When you save standalone deliverable files under `/workspace/.gitseed/artifacts/` (such as an HTML dashboard or detailed report), keep `summary_markdown` to a concise 2–3 sentence executive summary rather than repeating all metrics from the artifact."
    )
    return "\n\n".join(parts)


async def _fetch_routine_context(api_url: str, token: str) -> dict[str, Any]:
    async with httpx.AsyncClient(timeout=30.0) as client:
        resp = await client.get(
            f"{api_url.rstrip('/')}/api/v1/runner/routine-context",
            headers={"Authorization": f"Bearer {token}"},
        )
        resp.raise_for_status()
        data = resp.json()
        return data if isinstance(data, dict) else {}


MAX_ROUTINE_ARTIFACTS = 20
MAX_SINGLE_ROUTINE_ARTIFACT_BYTES = 10 * 1024 * 1024
MAX_TOTAL_ROUTINE_ARTIFACT_BYTES = 25 * 1024 * 1024


def collect_routine_workspace_artifacts(
    ws_dir: Path, primary_dir: Path | None = None
) -> list[tuple[str, bytes]]:
    """Collect regular, non-hidden files from `.gitseed/artifacts` with strict size/count bounds."""
    roots: list[Path] = [ws_dir / ".gitseed" / "artifacts"]
    if primary_dir is not None and primary_dir.resolve() != ws_dir.resolve():
        roots.append(primary_dir / ".gitseed" / "artifacts")

    collected: dict[str, bytes] = {}
    total_bytes = 0

    for root in roots:
        if not root.exists() or not root.is_dir() or root.is_symlink():
            continue
        resolved_root = root.resolve()
        for entry in sorted(root.rglob("*")):
            if len(collected) >= MAX_ROUTINE_ARTIFACTS:
                break
            if entry.is_symlink() or not entry.is_file():
                continue
            try:
                resolved_entry = entry.resolve()
                if not resolved_entry.is_relative_to(resolved_root):
                    continue
                rel = resolved_entry.relative_to(resolved_root).as_posix()
            except Exception:
                continue
            if not rel or any(part.startswith(".") for part in rel.split("/")):
                continue
            if rel in collected:
                continue
            try:
                size = resolved_entry.stat().st_size
                if size <= 0 or size > MAX_SINGLE_ROUTINE_ARTIFACT_BYTES:
                    continue
                if total_bytes + size > MAX_TOTAL_ROUTINE_ARTIFACT_BYTES:
                    continue
                data = resolved_entry.read_bytes()
            except Exception:
                continue
            collected[rel] = data
            total_bytes += len(data)

    return list(collected.items())


async def _hydrate_previous_routine_artifacts(
    api_url: str,
    token: str,
    ws_dir: Path,
    ctx: dict[str, Any],
) -> list[str]:
    """Download previous-run routine artifacts into `/workspace/.gitseed/previous_artifacts/` as read-only (`0o444`)."""
    if not token:
        return []
    routine_ctx = as_dict(ctx.get("routine_context"))
    if routine_ctx.get("include_previous_artifacts") is False:
        return []

    raw_manifest = routine_ctx.get("previous_artifacts")
    manifest: list[dict[str, Any]] = (
        [a for a in raw_manifest if isinstance(a, dict) and a.get("rel_path")]
        if isinstance(raw_manifest, list)
        else []
    )
    if not manifest:
        return []

    dest_root = (ws_dir / ".gitseed" / "previous_artifacts").resolve()
    dest_root.mkdir(parents=True, exist_ok=True)
    hydrated: list[str] = []
    total_bytes = 0
    base = api_url.rstrip("/")

    async with httpx.AsyncClient(timeout=30.0) as client:
        for entry in manifest[:MAX_ROUTINE_ARTIFACTS]:
            raw_rel = str(entry.get("rel_path") or "").replace("\\", "/").strip().lstrip("/")
            if not raw_rel or any(
                part in ("", ".", "..") or part.startswith(".")
                for part in raw_rel.split("/")
            ):
                continue
            dest = (dest_root / raw_rel).resolve()
            if not dest.is_relative_to(dest_root):
                continue
            try:
                resp = await client.get(
                    f"{base}/api/v1/runner/routine-previous-artifacts/{quote(raw_rel, safe='/')}",
                    headers={"Authorization": f"Bearer {token}"},
                )
                if resp.status_code != 200:
                    continue
                data = resp.content
                if (
                    not data
                    or len(data) > MAX_SINGLE_ROUTINE_ARTIFACT_BYTES
                    or total_bytes + len(data) > MAX_TOTAL_ROUTINE_ARTIFACT_BYTES
                ):
                    continue
                dest.parent.mkdir(parents=True, exist_ok=True)
                if dest.exists():
                    with suppress(OSError):
                        os.chmod(dest, stat.S_IRUSR | stat.S_IWUSR)
                dest.write_bytes(data)
                with suppress(OSError):
                    os.chmod(dest, stat.S_IRUSR | stat.S_IRGRP | stat.S_IROTH)
                total_bytes += len(data)
                hydrated.append(raw_rel)
            except Exception as exc:
                logger.warning(
                    "Failed to hydrate previous routine artifact '%s': %s",
                    raw_rel,
                    exc,
                )
    return hydrated


async def _upload_routine_artifacts(
    api_url: str, token: str, artifacts: list[tuple[str, bytes]]
) -> None:
    if not artifacts or not token:
        return
    base = api_url.rstrip("/")
    async with httpx.AsyncClient(timeout=30.0) as client:
        for rel_path, content in artifacts:
            try:
                resp = await client.post(
                    f"{base}/api/v1/runner/routine-artifacts?path={quote(rel_path, safe='/')}",
                    headers={
                        "Authorization": f"Bearer {token}",
                        "Content-Type": "application/octet-stream",
                    },
                    content=content,
                )
                resp.raise_for_status()
            except Exception as exc:
                logger.warning("Failed to upload routine artifact '%s': %s", rel_path, exc)


async def _post_routine_complete(
    api_url: str, token: str, payload: dict[str, Any]
) -> None:
    async with httpx.AsyncClient(timeout=30.0) as client:
        resp = await client.post(
            f"{api_url.rstrip('/')}/api/v1/runner/routine-complete",
            headers={"Authorization": f"Bearer {token}"},
            json=payload,
        )
        raise_for_completion_status(resp)


async def run_routine_prepare_mode() -> int:
    """Trusted prepare phase for repo-backed RoutineRuns (`read_only` and `branch_pr`)."""
    api_url = os.environ.get("GITSEED_API_URL", "http://api:8420").strip()
    prep_token = os.environ.get("GITSEED_RUN_TOKEN", "").strip()
    run_id = os.environ.get("GITSEED_RUN_ID", "rrn").strip() or "rrn"
    ctl_dir = get_ctl_dir()
    ws_dir = get_workspace_dir()
    ctl_dir.mkdir(parents=True, exist_ok=True)
    ws_dir.mkdir(parents=True, exist_ok=True)

    repo_dirs: dict[str, Path] = {}
    try:
        ctx = await _fetch_routine_context(api_url, prep_token)
        repos = [r for r in (ctx.get("repositories") or []) if isinstance(r, dict)]
        _, repo_dirs = clone_project_repositories(
            ws_dir,
            repos,
            stage="ideate",
            seed_number=1,
            project_slug=str(ctx.get("project_slug") or "routine"),
            warm_workspace=False,
        )
        repo_meta_by_name = {
            str(r.get("full_name") or "").strip(): r
            for r in repos
            if r.get("full_name")
        }
        for full_name, r_dir in repo_dirs.items():
            rm = repo_meta_by_name.get(full_name) or {}
            neutralize_git_repo(
                r_dir,
                clean_remote_url=str(rm.get("clean_remote_url") or "") or None,
                default_branch=str(rm.get("default_branch") or "main").strip() or "main",
            )
            sanitize_git_dir(r_dir)
        sweep_workspace_git_credentials(ws_dir, repo_dirs.values())
        base_heads = get_repo_heads(repo_dirs)

        async with httpx.AsyncClient(timeout=20.0) as client:
            prep_resp = await client.post(
                f"{api_url.rstrip('/')}/api/v1/runner/routine-prepare-complete",
                headers={"Authorization": f"Bearer {prep_token}"},
                json={"base_heads": base_heads},
            )
            prep_resp.raise_for_status()

        scrubbed = scrub_context_for_agent(ctx)
        ctx_path = ctl_dir / "agent-context.json"
        ctx_path.write_text(json.dumps(scrubbed, indent=2), encoding="utf-8")
        with suppress(OSError):
            os.chmod(ctx_path, 0o600)

        gitseed_dir = ws_dir / ".gitseed"
        gitseed_dir.mkdir(parents=True, exist_ok=True)
        await _hydrate_previous_routine_artifacts(api_url, prep_token, ws_dir, ctx)
        (gitseed_dir / "routine_context.json").write_text(
            json.dumps(scrubbed.get("routine_context") or {}, indent=2),
            encoding="utf-8",
        )
        (ctl_dir / f"{run_id}.prepared").write_text("ok\n", encoding="utf-8")
        return 0
    except Exception as exc:
        sweep_workspace_git_credentials(ws_dir, ())
        logger.error("routine_prepare failed: %s", exc)
        return 1


def _extract_cli_failure_excerpt(cli_logs: str, exit_code: int) -> str:
    """Build a concise human-readable error message when the agent CLI exits with a failure."""
    fatal = detect_fatal_agent_error(cli_logs)
    if fatal:
        return fatal
    meaningful = [
        ln.strip()
        for ln in cli_logs.splitlines()
        if ln.strip()
        and not ln.strip().startswith(("[agent]", "[thinking]", "[tool]", "[tool:"))
    ]
    if meaningful:
        first_err = next(
            (
                ln
                for ln in meaningful
                if ln.lower().startswith(("error:", "[error]", "[agent:error]", "fatal:"))
            ),
            meaningful[-1],
        )
        cleaned = (
            first_err.removeprefix("[agent:error]")
            .removeprefix("[ERROR]")
            .strip()
        )
        return f"Agent CLI exited with code {exit_code}: {cleaned[:320]}"
    return f"Agent CLI exited with code {exit_code} without producing RoutineOutput"


def _coerce_or_synthesize_routine_output(
    output_file: Path,
    cli_logs: str,
    *,
    exit_code: int = 0,
) -> dict[str, Any] | None:
    """Load `output.json` if valid, or extract/wrap a clean agent Markdown summary when exit_code == 0."""
    if output_file.is_file():
        try:
            raw = json.loads(output_file.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                return validate_routine_output_data(raw)
        except Exception as exc:
            logger.warning("Invalid RoutineOutput in %s: %s", output_file, exc)

    # Never synthesize a "nominal" executive report when the CLI reported a fatal error or crashed!
    if exit_code != 0 or detect_fatal_agent_error(cli_logs) is not None:
        return None

    extracted = extract_json_object(cli_logs)
    if (
        isinstance(extracted, dict)
        and "summary_markdown" in extracted
        and str(extracted.get("status") or "").strip().upper() != "ERROR"
        and not extracted.get("is_error")
    ):
        try:
            return validate_routine_output_data(extracted)
        except Exception:
            pass

    # Clean narrative fallback: collect non-tool, non-error lines from CLI output as summary_markdown
    narrative_lines = [
        ln
        for ln in cli_logs.splitlines()
        if ln.strip()
        and not ln.startswith(
            ("[agent]", "[agent:error]", "[ERROR]", "[thinking]", "[tool]", "[tool:")
        )
    ]
    summary_text = "\n".join(narrative_lines[-80:]).strip()
    if len(summary_text) >= 10:
        return validate_routine_output_data(
            {
                "outcome": "nominal",
                "summary_markdown": summary_text,
                "findings": [],
                "proposed_seeds": [],
            }
        )
    return None


def _resolve_routine_max_turns(ctx: dict[str, Any], adapter: Any) -> int | None:
    """Resolve optional positive turn cap from adapter, context, sandbox_config, or env."""
    adapter_turns = getattr(adapter, "max_turns", None)
    if (
        isinstance(adapter_turns, int)
        and not isinstance(adapter_turns, bool)
        and adapter_turns > 0
    ):
        return adapter_turns
    raw_sbx = ctx.get("sandbox_config")
    sbx_turns = raw_sbx.get("max_turns") if isinstance(raw_sbx, dict) else None
    for candidate in (
        ctx.get("max_turns"),
        sbx_turns,
        os.environ.get("GITSEED_MAX_TURNS"),
        os.environ.get("RUNNER_MAX_TURNS"),
    ):
        if candidate is not None and str(candidate).strip() != "":
            with suppress(ValueError, TypeError):
                parsed = int(str(candidate).strip())
                if parsed > 0:
                    return parsed
    return None


def _strip_untrusted_routine_git_fields(agent_payload: dict[str, Any]) -> None:
    """Remove agent-authored commit/branch/PR metadata before trusted finalize verification."""
    for key in ("commit_sha", "branch_name", "pull_request_url"):
        agent_payload.pop(key, None)
    raw_out = agent_payload.get("routine_output")
    if isinstance(raw_out, dict):
        for key in ("commit_sha", "branch_name", "pull_request_url"):
            raw_out.pop(key, None)


async def run_routine_agent_mode(
    format_stream_line_fn: Any,
) -> int:
    """Execute the untrusted agent CLI phase for a RoutineRun, always writing `.agent-done`."""
    run_id = os.environ.get("GITSEED_RUN_ID", "rrn").strip() or "rrn"
    ctl_dir = get_ctl_dir()
    return await run_agent_phase(
        lambda: _run_routine_agent_mode_inner(
            format_stream_line_fn,
            run_id=run_id,
            ctl_dir=ctl_dir,
        ),
        run_id=run_id,
        ctl_dir=ctl_dir,
        result_filename=f"{run_id}.routine-result.json",
    )


async def _run_routine_agent_mode_inner(
    format_stream_line_fn: Any,
    *,
    run_id: str,
    ctl_dir: Path,
) -> int:
    """Inner implementation of the untrusted `routine_agent` phase."""
    api_url = os.environ.get("GITSEED_API_URL", "http://api:8420").strip()
    agent_token = os.environ.get("GITSEED_RUN_TOKEN", "").strip()
    os.environ.pop("GITSEED_RUN_TOKEN", None)

    expect_prepare = os.environ.get("GITSEED_EXPECT_PREPARE", "0").strip() == "1"
    ws_dir = get_workspace_dir()
    ctl_dir.mkdir(parents=True, exist_ok=True)
    ws_dir.mkdir(parents=True, exist_ok=True)

    try:
        if expect_prepare:
            ctx_file = ctl_dir / "agent-context.json"
            for _ in range(480):
                if ctx_file.is_file() and (
                    (ctl_dir / f"{run_id}.prepared").exists()
                    or list(ctl_dir.glob("*.prepared"))
                ):
                    break
                await asyncio.sleep(0.25)
            if not ctx_file.is_file():
                raise RuntimeError("Timed out waiting for routine_prepare context")
            ctx = json.loads(ctx_file.read_text(encoding="utf-8"))
        else:
            ctx = await _fetch_routine_context(api_url, agent_token)
            await _hydrate_previous_routine_artifacts(
                api_url, agent_token, ws_dir, ctx
            )
    except Exception as exc:
        err = f"Failed to load routine context: {exc}"
        logger.error(err)
        write_agent_done_marker(ctl_dir, run_id, 1, error=err)
        with suppress(Exception):
            await _post_routine_complete(
                api_url,
                agent_token,
                {"status": "failed", "exit_code": 1, "error": err, "log_tail": err},
            )
        return 1

    ws_mode = str(ctx.get("workspace_mode") or "read_only")
    repos = [r for r in (ctx.get("repositories") or []) if isinstance(r, dict)]
    primary_dir, _ = (
        resolve_existing_repo_dirs(ws_dir, repos) if repos else (ws_dir, {})
    )

    gitseed_dir = ws_dir / ".gitseed"
    (gitseed_dir / "artifacts").mkdir(parents=True, exist_ok=True)
    (gitseed_dir / "routine_context.json").write_text(
        json.dumps(ctx.get("routine_context") or {}, indent=2),
        encoding="utf-8",
    )
    output_file = gitseed_dir / "output.json"
    if output_file.exists():
        output_file.unlink()

    adapter = create_runtime_adapter(
        ctx=ctx,
        working_dir=primary_dir,
        output_file=output_file,
    )
    child_env = adapter.prepare_workspace()
    child_env.pop("GITSEED_RUN_TOKEN", None)

    prompt = build_routine_prompt(ctx, output_file)
    timeout_secs = float(os.environ.get("GITSEED_STAGE_TIMEOUT_SECONDS", "1800"))
    max_turns = _resolve_routine_max_turns(ctx, adapter)
    logs_buf: list[str] = []
    aborted = False
    turn_limit_hit = False
    exit_code = 0

    ephemeral_prompt_file: Path | None = None
    try:
        if not adapter.is_binary_available():
            raise RuntimeError(
                f"Agent CLI binary '{adapter.binary_name}' is not installed in the runner image"
            )
        adapter.begin_invocation()
        prepare_fn = getattr(adapter, "prepare_cli_prompt", None)
        effective_prompt, ephemeral_prompt_file = (
            prepare_fn(prompt) if callable(prepare_fn) else (prompt, None)
        )
        argv = adapter.build_command(effective_prompt, continue_session=False)
        proc = await asyncio.create_subprocess_exec(
            *argv,
            cwd=str(primary_dir),
            env=child_env,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
            limit=ROUTINE_SUBPROCESS_STREAM_LIMIT,
            start_new_session=(os.name != "nt"),
        )
        turn_kill_task: asyncio.Task[None] | None = None

        def _on_turn_limit() -> None:
            nonlocal turn_limit_hit, turn_kill_task
            if turn_limit_hit:
                return
            turn_limit_hit = True
            logger.warning(
                "Routine agent subprocess (%s) reached max_turns=%s; terminating process tree.",
                adapter.binary_name,
                max_turns,
            )
            try:
                asyncio.get_running_loop()
                turn_kill_task = asyncio.create_task(terminate_process_tree(proc))
            except RuntimeError:
                with suppress(Exception):
                    proc.terminate()

        async def _heartbeat_loop() -> None:
            nonlocal aborted
            heartbeat_failing = False
            async with httpx.AsyncClient(timeout=10.0) as hb_client:
                while proc.returncode is None:
                    await asyncio.sleep(4.0)
                    try:
                        resp = await hb_client.post(
                            f"{api_url.rstrip('/')}/api/v1/runner/routine-heartbeat",
                            headers={"Authorization": f"Bearer {agent_token}"},
                            json={
                                "log_tail": "".join(logs_buf)[-48000:],
                                "input_tokens": adapter.input_tokens,
                                "output_tokens": adapter.output_tokens,
                                "context_tokens": adapter.context_tokens,
                                "peak_context_tokens": adapter.peak_context_tokens,
                                "context_window_max": getattr(adapter, "context_window_max", 0),
                                "turn_count": adapter.turn_count,
                            },
                        )
                        if resp.status_code == 200 and resp.json().get("should_abort"):
                            aborted = True
                            await terminate_process_tree(proc)
                            return
                        heartbeat_failing = False
                    except Exception as err:
                        if not heartbeat_failing:
                            logger.warning(
                                "Routine heartbeat and abort polling is failing: %s",
                                type(err).__name__,
                            )
                        heartbeat_failing = True

        hb_task = asyncio.create_task(_heartbeat_loop())
        try:
            assert proc.stdout is not None
            async with asyncio.timeout(timeout_secs):
                await stream_subprocess_pipe(
                    proc.stdout,
                    logs_buf,
                    adapter,
                    format_line_fn=format_stream_line_fn,
                    echo_stdout=True,
                    max_turns=max_turns,
                    check_adapter_turn_count=True,
                    on_turn_limit_exceeded=_on_turn_limit,
                )
                exit_code = await proc.wait()
            if turn_limit_hit and exit_code != 0 and output_file.is_file():
                exit_code = 0
        except TimeoutError:
            await terminate_process_tree(proc)
            exit_code = 124
            logs_buf.append("\n[ERROR] Routine execution exceeded timeout.\n")
        finally:
            if getattr(proc, "returncode", None) is None:
                await terminate_process_tree(proc)
            if turn_kill_task is not None:
                with suppress(BaseException):
                    await turn_kill_task
            hb_task.cancel()
            with suppress(BaseException):
                await hb_task
            adapter.finish_invocation()
    except Exception as exc:
        exit_code = 1
        logs_buf.append(f"\n[ERROR] {exc}\n")
    finally:
        if ephemeral_prompt_file is not None:
            with suppress(OSError):
                ephemeral_prompt_file.unlink(missing_ok=True)
        adapter.cleanup_workspace()

    full_logs = "".join(logs_buf)
    updated_bundle = adapter.collect_updated_cli_auth_bundle(strict_runtime=True)
    if updated_bundle and agent_token:
        with suppress(Exception):
            await post_cli_auth_refresh(api_url, agent_token, updated_bundle)

    if aborted:
        write_agent_done_marker(ctl_dir, run_id, 130, error="Cancelled")
        return 0

    validated = _coerce_or_synthesize_routine_output(
        output_file, full_logs, exit_code=exit_code
    )
    if validated is not None:
        output_file.write_text(json.dumps(validated, indent=2), encoding="utf-8")

    fatal_err = detect_fatal_agent_error(full_logs)
    runtime_label = str(ctx.get("runtime") or adapter.binary_name or "agent")
    if exit_code == 124:
        failure_msg = "Routine execution exceeded timeout"
    elif fatal_err:
        failure_msg = f"{runtime_label}: {fatal_err}"
    elif turn_limit_hit and validated is None:
        failure_msg = (
            f"Routine execution reached max_turns ({max_turns}) without producing RoutineOutput"
        )
    elif exit_code != 0 and validated is None:
        failure_msg = _extract_cli_failure_excerpt(full_logs, exit_code)
    else:
        failure_msg = "Agent failed to produce valid RoutineOutput"

    succeeded = validated is not None and exit_code != 124 and fatal_err is None
    complete_payload: dict[str, Any] = {
        "status": "succeeded" if succeeded else "failed",
        "exit_code": 0 if succeeded else (exit_code or 1),
        "error": None if succeeded else failure_msg,
        "input_tokens": adapter.input_tokens,
        "output_tokens": adapter.output_tokens,
        "context_tokens": adapter.context_tokens,
        "peak_context_tokens": adapter.peak_context_tokens,
        "context_window_max": getattr(adapter, "context_window_max", 0),
        "turn_count": adapter.turn_count,
        "routine_output": validated if succeeded else None,
        "log_tail": full_logs[-64000:],
    }
    raw_model_usage = getattr(adapter, "model_usage", None)
    if isinstance(raw_model_usage, dict) and raw_model_usage:
        complete_payload["model_usage"] = raw_model_usage
    if updated_bundle:
        complete_payload["updated_cli_auth_bundle"] = updated_bundle

    if ws_mode == "branch_pr":
        # Persist telemetry for trusted `routine_finalize` container and signal completion
        (ctl_dir / f"{run_id}.routine-result.json").write_text(
            json.dumps(complete_payload),
            encoding="utf-8",
        )
        write_agent_done_marker(ctl_dir, run_id, 0 if succeeded else 1)
        return 0 if succeeded else 1

    if succeeded:
        artifacts = collect_routine_workspace_artifacts(ws_dir, primary_dir)
        if artifacts:
            await _upload_routine_artifacts(api_url, agent_token, artifacts)

    await _post_routine_complete(api_url, agent_token, complete_payload)
    return 0 if succeeded else 1


async def run_routine_finalize_mode() -> int:
    """Trusted `:ro` finalize phase for `branch_pr` RoutineRuns."""
    api_url = os.environ.get("GITSEED_API_URL", "http://api:8420").strip()
    fin_token = os.environ.get("GITSEED_RUN_TOKEN", "").strip()
    run_id = os.environ.get("GITSEED_RUN_ID", "rrn").strip() or "rrn"
    timeout_secs = float(os.environ.get("GITSEED_STAGE_TIMEOUT_SECONDS", "1800")) + 120.0
    ctl_dir = get_ctl_dir()
    ws_dir = get_workspace_dir()

    if ws_dir.is_dir() and os.access(ws_dir, os.W_OK):
        with suppress(OSError):
            sanitize_git_dir(ws_dir)

    done_marker = ctl_dir / f"{run_id}.agent-done"
    if ctl_dir.exists() and not done_marker.exists() and not list(ctl_dir.glob("*.agent-done")):
        await wait_for_marker(done_marker, timeout_seconds=timeout_secs)

    # Fetch `routine-finalize-context` FIRST (which calls `stop_runner_agent_phase` on Core!)
    # BEFORE reading `/gitseed-ctl/{run_id}.routine-result.json`, so an untrusted `agent`
    # container is stopped before `finalize` inspects result files or exits early.
    f_ctx: dict[str, Any] | None = None
    fin_ctx_err: Exception | None = None
    async with httpx.AsyncClient(timeout=20.0) as client:
        for attempt in range(6):
            try:
                f_resp = await client.get(
                    f"{api_url.rstrip('/')}/api/v1/runner/routine-finalize-context",
                    headers={"Authorization": f"Bearer {fin_token}"},
                )
                if getattr(f_resp, "status_code", 200) in (409, 502, 503, 504) and attempt < 5:
                    fin_ctx_err = httpx.HTTPStatusError(
                        f"HTTP {f_resp.status_code}",
                        request=f_resp.request,
                        response=f_resp,
                    )
                    await asyncio.sleep(min(1.0 * (attempt + 1), 4.0))
                    continue
                f_resp.raise_for_status()
                raw_f_ctx = f_resp.json()
                f_ctx = raw_f_ctx if isinstance(raw_f_ctx, dict) else {}
                fin_ctx_err = None
                break
            except httpx.TransportError as exc:
                fin_ctx_err = exc
                if attempt < 5:
                    await asyncio.sleep(min(1.0 * (attempt + 1), 4.0))
            except Exception as exc:
                fin_ctx_err = exc
                break

    res_path = ctl_dir / f"{run_id}.routine-result.json"
    agent_payload: dict[str, Any] = {
        "status": "failed",
        "exit_code": 1,
        "error": "Agent phase did not report result",
    }
    if res_path.is_file() and not res_path.is_symlink():
        with suppress(Exception):
            loaded_res = json.loads(res_path.read_text(encoding="utf-8", errors="replace"))
            if isinstance(loaded_res, dict):
                agent_payload = loaded_res

    _strip_untrusted_routine_git_fields(agent_payload)

    if agent_payload.get("status") != "succeeded":
        await _post_routine_complete(api_url, fin_token, agent_payload)
        return 1

    try:
        if f_ctx is None:
            raise RuntimeError(
                str(fin_ctx_err)
                if fin_ctx_err is not None
                else "Failed to fetch routine finalize context"
            )

        repos = [r for r in (f_ctx.get("repositories") or []) if isinstance(r, dict)]
        fin_primary_dir, repo_dirs = resolve_existing_repo_dirs(ws_dir, repos)
        artifacts = collect_routine_workspace_artifacts(ws_dir, fin_primary_dir)
        if artifacts:
            await _upload_routine_artifacts(api_url, fin_token, artifacts)
        base_heads = f_ctx.get("base_heads") or {}
        blocked_paths = list(f_ctx.get("blocked_paths") or [])
        routine_branch = str(f_ctx.get("routine_branch") or f"gitseed/routine-{run_id}")
        base_issued_secrets: list[str] = [
            str(s)
            for s in (f_ctx.get("issued_secrets") or [])
            if isinstance(s, str) and s
        ]
        if fin_token:
            base_issued_secrets.append(fin_token)

        pushed_sha: str | None = None
        pushed_branch: str | None = None
        primary_repo_pushed = False
        repo_by_name = {
            str(r.get("full_name") or "").strip(): r
            for r in repos
            if r.get("full_name")
        }
        ordered_names: list[str] = []
        for r in repos:
            fn = str(r.get("full_name") or "").strip()
            if fn and fn in repo_dirs and fn not in ordered_names:
                ordered_names.append(fn)
        for fn in repo_dirs:
            if fn not in ordered_names:
                ordered_names.append(fn)

        for full_name in ordered_names:
            ro_repo_dir = repo_dirs[full_name]
            base_sha = str(base_heads.get(full_name) or "").strip()
            if not base_sha:
                raise RuntimeError(
                    f"Missing trusted base_sha for '{full_name}'; refusing to finalize routine changes"
                )
            repo_meta = repo_by_name.get(full_name) or {}
            default_branch = str(repo_meta.get("default_branch") or "main").strip()
            clean_remote = str(
                repo_meta.get("clean_remote_url") or repo_meta.get("clone_url") or ""
            )

            async with httpx.AsyncClient(timeout=20.0) as client:
                tok_resp = await client.post(
                    f"{api_url.rstrip('/')}/api/v1/runner/routine-git-push-token",
                    headers={"Authorization": f"Bearer {fin_token}"},
                    json={"repository_full_name": full_name},
                )
                tok_resp.raise_for_status()
                push_info = tok_resp.json()

            parsed_url, git_user, git_token = _parse_credentials_from_push_resp(
                push_info if isinstance(push_info, dict) else {}
            )
            push_url = str(
                (push_info.get("push_url") if isinstance(push_info, dict) else "")
                or parsed_url
                or clean_remote
            )
            issued_secrets = [*base_issued_secrets, *([git_token] if git_token else [])]

            with tempfile.TemporaryDirectory(prefix="gs-rtn-fin-") as tmp_root:
                clean_dir = Path(tmp_root) / "clean"
                push_outcome = clean_commit_and_push_repository(
                    clean_repo_dir=clean_dir,
                    workspace_repo_dir=ro_repo_dir,
                    full_name=full_name,
                    remote_url=push_url,
                    default_branch=default_branch,
                    base_sha=base_sha,
                    target_branch=routine_branch,
                    commit_message=(
                        f"chore(routine): {f_ctx.get('routine_slug') or 'routine'} ({run_id})"
                    ),
                    blocked_paths=blocked_paths,
                    blocked_paths_action=str(f_ctx.get("blocked_paths_action") or "fail"),
                    extra_secrets=issued_secrets,
                    max_file_bytes=int(f_ctx.get("max_file_bytes") or DEFAULT_MAX_FILE_BYTES),
                    max_diff_bytes=int(f_ctx.get("max_diff_bytes") or DEFAULT_MAX_DIFF_BYTES),
                    git_user=git_user,
                    git_token=git_token,
                    commit_fn=construct_clean_commit_and_verify_policy,
                    push_fn=push_with_askpass,
                )
                if not push_outcome.ok:
                    raise RuntimeError(
                        push_outcome.error or "Routine finalize policy check failed"
                    )
                if (
                    push_outcome.pushed
                    and push_outcome.commit_res is not None
                    and push_outcome.commit_res.commit_sha
                ):
                    pushed_sha, primary_repo_pushed = select_preferred_pushed_sha(
                        pushed_sha,
                        candidate_sha=push_outcome.commit_res.commit_sha,
                        is_primary=bool(repo_meta.get("is_primary", False)),
                        primary_already_pushed=primary_repo_pushed,
                    )
                    pushed_branch = routine_branch

        if pushed_sha:
            agent_payload["commit_sha"] = pushed_sha
            agent_payload["branch_name"] = pushed_branch
        await _post_routine_complete(api_url, fin_token, agent_payload)
        return 0
    except Exception as exc:
        agent_payload["status"] = "failed"
        agent_payload["exit_code"] = 1
        agent_payload["error"] = f"Finalize policy/push failed: {exc}"
        await _post_routine_complete(api_url, fin_token, agent_payload)
        return 1
