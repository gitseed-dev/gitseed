from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from gitseed_common.enums import BackendHealth, SeedStage
from rich import box
from rich.console import ConsoleRenderable, Group
from rich.layout import Layout
from rich.markdown import Markdown
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from gitseed_cli.formatting import escape, fmt_dt, fmt_money, sanitize_terminal
from gitseed_cli.tui.models import (
    AUTONOMY_CHOICES,
    TUIState,
    compute_list_viewport,
    select_routine_report_run,
)

STAGE_ORDER: tuple[str, ...] = (
    SeedStage.IDEATE,
    SeedStage.PLAN,
    SeedStage.EXECUTE,
    SeedStage.REVIEW,
    SeedStage.MERGE,
)

STAGE_STYLES: dict[str, str] = {
    "ideate": "bright_magenta",
    "plan": "bright_blue",
    "execute": "bright_cyan",
    "review": "bright_yellow",
    "merge": "bright_green",
}

STATUS_STYLES: dict[str, str] = {
    "staged": "bright_magenta",
    "queued": "white",
    "starting": "bright_cyan",
    "running": "bold bright_cyan",
    "awaiting_approval": "bold bright_yellow",
    "stopped": "bold bright_yellow",
    "blocked": "bold bright_red",
    "failed": "bold bright_red",
    "succeeded": "bold bright_green",
    "merged": "bold bright_green",
    "closed": "white",
    "cancelled": "white",
    "timed_out": "bold bright_red",
}

NEW_SEED_MODES: frozenset[str] = frozenset(
    {"new_seed_project", "new_seed_autonomy", "new_seed_prompt", "new_seed_title"}
)


def _stage_badge(stage: Any) -> Text:
    s = sanitize_terminal(str(stage)).lower()
    color = STAGE_STYLES.get(s, "bright_white")
    return Text(s.upper(), style=f"bold {color}")


def _status_badge(status: Any) -> Text:
    s = sanitize_terminal(str(status)).lower()
    style = STATUS_STYLES.get(s, "bright_white")
    return Text(s.upper(), style=style)


def render_new_seed_wizard(state: TUIState) -> Panel:
    """Render the interactive 3-step New Seed Wizard panel."""
    mode = state.input_mode
    slugs = state.project_slug_by_id
    chosen_proj_slug = sanitize_terminal(
        str(
            slugs.get(state.new_seed_project_id or "", state.new_seed_project_id)
            or state.project_filter
            or "-"
        )
    )
    autonomy_str = sanitize_terminal(str(state.new_seed_autonomy))

    step_bar = Text()
    s1_style = "bold bright_cyan underline" if mode == "new_seed_project" else "bold bright_green"
    s2_style = (
        "bold bright_cyan underline"
        if mode == "new_seed_autonomy"
        else ("bold bright_green" if mode in {"new_seed_prompt", "new_seed_title"} else "white")
    )
    s3_style = (
        "bold bright_cyan underline"
        if mode in {"new_seed_prompt", "new_seed_title"}
        else "white"
    )
    step_bar.append(f"1. Project ({chosen_proj_slug})", style=s1_style)
    step_bar.append("  ──▶  ", style="cyan")
    step_bar.append(f"2. Autonomy ({autonomy_str})", style=s2_style)
    step_bar.append("  ──▶  ", style="cyan")
    step_bar.append("3. Quick Prompt", style=s3_style)

    parts: list[ConsoleRenderable] = [
        step_bar,
        Text("─" * 64, style="cyan"),
    ]

    if mode == "new_seed_project":
        parts.append(
            Text(
                "Select target project for your new Seed "
                "(use ↑/↓, j/k, number keys 1-9, or click):",
                style="bold bright_white",
            )
        )
        parts.append(Text(""))
        for idx, p in enumerate(state.projects):
            is_sel = idx == state.new_seed_project_idx
            line = Text()
            prefix = "▸ " if is_sel else "  "
            line.append(
                f"{prefix}[{idx + 1}] {sanitize_terminal(p.slug)}",
                style="bold bright_cyan" if is_sel else "bold white",
            )
            line.append(
                f" - {sanitize_terminal(p.name)}",
                style="bright_white" if is_sel else "white",
            )
            if p.description:
                line.append(f" ({sanitize_terminal(p.description)[:45]})", style="cyan")
            parts.append(line)
        parts.append(Text(""))
        parts.append(
            Text("Press Enter to confirm project, or Esc to cancel.", style="bright_yellow")
        )

    elif mode == "new_seed_autonomy":
        parts.append(
            Text(
                f"Target Project: {chosen_proj_slug} · "
                "Choose autonomy mode (↑/↓, j/k, 1-3, or click):",
                style="bold bright_white",
            )
        )
        parts.append(Text(""))
        for idx, (mode_val, label, desc) in enumerate(AUTONOMY_CHOICES):
            is_sel = idx == state.new_seed_autonomy_idx
            line = Text()
            prefix = "▸ " if is_sel else "  "
            line.append(
                f"{prefix}[{idx + 1}] {label} ({mode_val})",
                style="bold bright_cyan" if is_sel else "bold white",
            )
            line.append(f" - {desc}", style="bright_white" if is_sel else "white")
            parts.append(line)
        parts.append(Text(""))
        parts.append(
            Text("Press Enter to confirm autonomy mode, or Esc to cancel.", style="bright_yellow")
        )

    else:
        parts.append(
            Text(
                f"Project: {chosen_proj_slug}   │   Autonomy Mode: {autonomy_str}",
                style="bold bright_green",
            )
        )
        parts.append(Text(""))
        parts.append(
            Text(
                "Describe what you want to build or fix (Quick Prompt):",
                style="bold bright_white",
            )
        )
        prompt_box = Panel(
            Text(f"{sanitize_terminal(state.input_buffer)}█", style="bold bright_cyan"),
            border_style="bright_yellow",
            box=box.ROUNDED,
            title="Seed Prompt",
        )
        parts.append(prompt_box)
        parts.append(
            Text("Press Enter to plant the Seed, or Esc to cancel.", style="bright_yellow")
        )

    return Panel(
        Group(*parts),
        title="New Seed Wizard",
        border_style="bright_yellow",
        box=box.ROUNDED,
    )


def render_projects_view(state: TUIState) -> Layout:
    """Render View 2: Left pane Projects table + Right pane Project Details & Stage Policies."""
    layout = Layout()
    layout.split_row(
        Layout(name="projects_list", ratio=5),
        Layout(name="project_details", ratio=7),
    )

    projects = state.filtered_projects
    table = Table(
        show_header=True,
        header_style="bold bright_cyan",
        box=box.SIMPLE_HEAD,
        expand=True,
    )
    table.add_column("", width=2, no_wrap=True)
    table.add_column("SLUG", style="bold bright_white")
    table.add_column("NAME", style="white", ratio=1)
    table.add_column("VISIBILITY", style="cyan")
    table.add_column("SEEDS", style="bright_white", justify="right")
    table.add_column("BUDGET", style="bright_green", justify="right")

    sel_idx = min(state.selected_indices.get("projects", 0), max(0, len(projects) - 1))
    max_rows = max(5, state.terminal_height - 16)
    start_idx, end_idx = compute_list_viewport(len(projects), sel_idx, max_rows=max_rows)
    for idx, p in enumerate(projects[start_idx:end_idx], start=start_idx):
        is_sel = idx == sel_idx
        cursor = Text("▸", style="bold bright_cyan") if is_sel else Text(" ")
        slug_txt = Text(
            sanitize_terminal(p.slug),
            style="bold bright_cyan underline" if is_sel else "bold white",
        )
        name_txt = Text(
            sanitize_terminal(p.name),
            style="bold bright_white" if is_sel else "white",
        )
        table.add_row(
            cursor,
            slug_txt,
            name_txt,
            escape(str(p.visibility)),
            str(p.seed_counter),
            f"{fmt_money(p.monthly_budget)}/mo",
        )

    layout["projects_list"].update(
        Panel(
            table,
            title=f"Projects ({len(projects)})",
            border_style="bright_cyan",
            box=box.ROUNDED,
        )
    )

    if state.input_mode in NEW_SEED_MODES:
        layout["project_details"].update(render_new_seed_wizard(state))
        return layout

    proj = state.selected_project
    if proj is None:
        layout["project_details"].update(
            Panel(
                Text("No project selected.", style="white"),
                title="Project Details",
                border_style="cyan",
                box=box.ROUNDED,
            )
        )
        return layout

    meta = Text()
    meta.append(f"{sanitize_terminal(proj.name)} ", style="bold bright_white")
    meta.append(
        f"({sanitize_terminal(proj.slug)} · {sanitize_terminal(proj.id)})\n",
        style="bold bright_cyan",
    )
    meta.append(
        f"{sanitize_terminal(proj.description or 'No description')}\n",
        style="white",
    )
    meta.append(
        f"Role: {sanitize_terminal(str(proj.my_role or '-'))}  ·  "
        f"Monthly Budget: {fmt_money(proj.monthly_budget)}  ·  "
        f"Seed Cap: {fmt_money(proj.seed_budget_cap)}",
        style="bright_green",
    )

    pol_table = Table(
        show_header=True,
        header_style="bold bright_cyan",
        box=box.SIMPLE_HEAD,
        expand=True,
        title="Stage Governance Policies",
    )
    pol_table.add_column("STAGE", style="bold")
    pol_table.add_column("ENABLED", style="white")
    pol_table.add_column("AGENT", style="bold bright_cyan")
    pol_table.add_column("APPROVAL GATE")
    pol_table.add_column("MIN ROLE", style="white")
    pol_table.add_column("MAX ATTEMPTS", style="white", justify="right")

    handles = state.agent_handle_by_id
    for pol in state.policies:
        agent_label = handles.get(pol.agent_id or "", pol.agent_id or "-")
        gate_badge = (
            Text("required", style="bold bright_yellow")
            if pol.requires_approval
            else Text("auto", style="bold bright_green")
        )
        pol_table.add_row(
            _stage_badge(pol.stage),
            "yes" if pol.enabled else "no",
            escape(agent_label),
            gate_badge,
            escape(str(pol.min_approver_role)),
            str(pol.max_attempts),
        )

    layout["project_details"].update(
        Panel(
            Group(meta, Text(""), pol_table),
            title=f"Project Inspector: {escape(proj.slug)}",
            border_style="bright_cyan",
            box=box.ROUNDED,
        )
    )
    return layout


def render_runs_view(state: TUIState) -> Layout:
    """Render View 3: Stage Container Runs table + Run Inspector & Developer Sandboxes."""
    layout = Layout()
    layout.split_row(
        Layout(name="runs_list", ratio=6),
        Layout(name="run_details", ratio=6),
    )

    runs = state.filtered_runs
    handles = state.agent_handle_by_id
    table = Table(
        show_header=True,
        header_style="bold bright_cyan",
        box=box.SIMPLE_HEAD,
        expand=True,
    )
    table.add_column("", width=2, no_wrap=True)
    table.add_column("RUN ID", style="bold bright_white")
    table.add_column("SEED", style="white")
    table.add_column("STAGE")
    table.add_column("AGENT", style="bright_cyan")
    table.add_column("STATUS")
    table.add_column("TOKENS", style="white", justify="right")
    table.add_column("COST", style="bright_green", justify="right")

    sel_idx = min(state.selected_indices.get("runs", 0), max(0, len(runs) - 1))
    max_rows = max(5, state.terminal_height - 16)
    start_idx, end_idx = compute_list_viewport(len(runs), sel_idx, max_rows=max_rows)
    for idx, r in enumerate(runs[start_idx:end_idx], start=start_idx):
        is_sel = idx == sel_idx
        cursor = Text("▸", style="bold bright_cyan") if is_sel else Text(" ")
        tokens = f"{r.input_tokens + r.output_tokens:,}"
        run_id_txt = Text(
            sanitize_terminal(r.id),
            style="bold bright_cyan underline" if is_sel else "bold white",
        )
        table.add_row(
            cursor,
            run_id_txt,
            escape(r.seed_id),
            _stage_badge(r.stage),
            escape(handles.get(r.agent_id, r.agent_id)),
            _status_badge(r.status),
            tokens,
            fmt_money(r.cost),
        )

    layout["runs_list"].update(
        Panel(
            table,
            title=f"Stage Container Runs ({len(runs)})",
            border_style="bright_cyan",
            box=box.ROUNDED,
        )
    )

    if state.input_mode in NEW_SEED_MODES:
        layout["run_details"].update(render_new_seed_wizard(state))
        return layout

    run = state.selected_run
    right_items: list[ConsoleRenderable] = []
    if run is not None:
        info = Text()
        info.append(f"Run {sanitize_terminal(run.id)} ", style="bold bright_cyan")
        info.append(
            f"(attempt #{run.attempt} · {sanitize_terminal(str(run.runtime))} · "
            f"{sanitize_terminal(run.model)})\n",
            style="white",
        )
        info.append(
            f"Seed: {sanitize_terminal(run.seed_id)}  ·  Stage: {sanitize_terminal(str(run.stage))}  ·  "
            f"Status: {sanitize_terminal(str(run.status))}  ·  Cost: {fmt_money(run.cost)}",
            style="bright_white",
        )
        right_items.append(info)
        out_tail = (run.output or {}).get("log_tail")
        cached_tail = state.run_logs.get(run.id, "")
        if isinstance(out_tail, str) and out_tail.strip():
            log_tail = out_tail
        elif cached_tail and cached_tail.strip():
            log_tail = cached_tail
        elif run.error:
            log_tail = f"ERROR: {run.error}"
        else:
            log_tail = "No log output captured."
        right_items.append(
            Panel(
                Text(sanitize_terminal(str(log_tail)), style="bright_white"),
                title="Container Log Tail",
                border_style="cyan",
                box=box.SIMPLE,
            )
        )
    else:
        right_items.append(Text("No stage run selected.", style="white"))

    sbx_table = Table(
        show_header=True,
        header_style="bold bright_cyan",
        box=box.SIMPLE_HEAD,
        expand=True,
        title=f"Developer Sandboxes ({len(state.sandboxes)})",
    )
    sbx_table.add_column("ID", style="bold bright_white")
    sbx_table.add_column("STATUS")
    sbx_table.add_column("REF", style="white")
    sbx_table.add_column("IMAGE", style="cyan")
    sbx_table.add_column("COMMAND", style="white")
    for sbx in state.sandboxes[:6]:
        sbx_table.add_row(
            escape(sbx.id),
            _status_badge(sbx.status),
            escape(sbx.ref),
            escape(sbx.image),
            escape(sbx.command[:36]),
        )
    right_items.append(sbx_table)

    layout["run_details"].update(
        Panel(
            Group(*right_items),
            title="Run Logs & Sandboxes",
            border_style="bright_cyan",
            box=box.ROUNDED,
        )
    )
    return layout


def render_backends_view(state: TUIState) -> Layout:
    """Render View 4: Configured Backends (Git/Inference/Compute/Tools) + Agents."""
    layout = Layout()
    layout.split_row(
        Layout(name="backends_list", ratio=6),
        Layout(name="agents_list", ratio=6),
    )

    backends = state.filtered_backends
    b_table = Table(
        show_header=True,
        header_style="bold bright_cyan",
        box=box.SIMPLE_HEAD,
        expand=True,
    )
    b_table.add_column("", width=2, no_wrap=True)
    b_table.add_column("NAME", style="bold bright_white", no_wrap=True)
    b_table.add_column("TYPE", style="cyan", no_wrap=True)
    b_table.add_column("PROVIDER", style="white", no_wrap=True)
    b_table.add_column("HEALTH", no_wrap=True)
    b_table.add_column("ENABLED", style="white", no_wrap=True)

    sel_idx = min(state.selected_indices.get("backends", 0), max(0, len(backends) - 1))
    max_rows = max(5, state.terminal_height - 16)
    start_idx, end_idx = compute_list_viewport(len(backends), sel_idx, max_rows=max_rows)
    for idx, b in enumerate(backends[start_idx:end_idx], start=start_idx):
        is_sel = idx == sel_idx
        cursor = Text("▸", style="bold bright_cyan") if is_sel else Text(" ")
        h_str = sanitize_terminal(str(b.health)).lower()
        if h_str == BackendHealth.HEALTHY:
            h_style = "bold bright_green"
        elif h_str == BackendHealth.DEGRADED:
            h_style = "bold bright_yellow"
        elif h_str == BackendHealth.UNREACHABLE:
            h_style = "bold bright_red"
        else:
            h_style = "white"
        name_txt = Text(
            sanitize_terminal(b.name),
            style="bold bright_cyan underline" if is_sel else "bold white",
        )
        b_table.add_row(
            cursor,
            name_txt,
            escape(str(b.type).upper()),
            escape(b.provider),
            Text(h_str.upper(), style=h_style),
            "yes" if b.enabled else "no",
        )

    layout["backends_list"].update(
        Panel(
            b_table,
            title=f"Backends ({len(backends)})",
            border_style="bright_cyan",
            box=box.ROUNDED,
        )
    )

    if state.input_mode in NEW_SEED_MODES:
        layout["agents_list"].update(render_new_seed_wizard(state))
        return layout

    a_table = Table(
        show_header=True,
        header_style="bold bright_cyan",
        box=box.SIMPLE_HEAD,
        expand=True,
    )
    a_table.add_column("HANDLE", style="bold bright_cyan")
    a_table.add_column("NAME", style="bright_white")
    a_table.add_column("KIND", style="white")
    a_table.add_column("RUNTIME", style="bright_magenta")
    a_table.add_column("MODEL", style="white")
    a_table.add_column("1ST-PASS", style="bright_yellow", justify="right")
    a_table.add_column("$/SEED", style="bright_green", justify="right")
    a_table.add_column("RUNS", style="white", justify="right")
    a_table.add_column("COST", style="bright_green", justify="right")

    for a in state.agents:
        fp_str = f"{a.first_pass_rate:.0f}%" if a.first_pass_rate is not None else "-"
        a_table.add_row(
            f"@{escape(a.handle)}",
            escape(a.name),
            escape(str(a.kind)),
            escape(str(a.runtime)),
            escape(a.model),
            fp_str,
            fmt_money(a.avg_cost_per_seed),
            f"{a.succeeded_runs}/{a.run_count}",
            fmt_money(a.total_cost),
        )

    layout["agents_list"].update(
        Panel(
            a_table,
            title=f"Configured Agents ({len(state.agents)})",
            border_style="bright_cyan",
            box=box.ROUNDED,
        )
    )
    return layout


def render_routines_view(state: TUIState) -> Layout:
    """Render View 5: Scheduled & On-Demand Routines + Routine Inspector & Run History."""
    layout = Layout()
    layout.split_row(
        Layout(name="routines_list", ratio=5),
        Layout(name="routine_inspector", ratio=7),
    )

    routines = state.filtered_routines
    handles = state.agent_handle_by_id
    slugs = state.project_slug_by_id
    r_table = Table(
        show_header=True,
        header_style="bold bright_cyan",
        box=box.SIMPLE_HEAD,
        expand=True,
        pad_edge=False,
    )
    r_table.add_column("", width=2, no_wrap=True)
    r_table.add_column("NAME", style="bold bright_white", ratio=1, no_wrap=True)
    r_table.add_column("AGENT", style="bright_cyan", no_wrap=True)
    r_table.add_column("NEXT RUN", no_wrap=True)
    r_table.add_column("LAST", no_wrap=True)
    r_table.add_column("SPEND", style="bright_green", justify="right", no_wrap=True)

    sel_idx = min(state.selected_indices.get("routines", 0), max(0, len(routines) - 1))
    max_rows = max(5, state.terminal_height - 16)
    start_idx, end_idx = compute_list_viewport(len(routines), sel_idx, max_rows=max_rows)
    for idx, rtn in enumerate(routines[start_idx:end_idx], start=start_idx):
        is_sel = idx == sel_idx
        cursor = Text("▸", style="bold bright_cyan") if is_sel else Text(" ")
        safe_name = sanitize_terminal(rtn.name)
        name_raw = safe_name[:28] + ("…" if len(safe_name) > 28 else "")
        name_txt = Text(
            name_raw,
            style="bold bright_cyan underline" if is_sel else "bold white",
        )
        next_txt = (
            Text(fmt_dt(rtn.next_run_at), style="bright_white")
            if rtn.enabled and rtn.next_run_at
            else Text("paused" if not rtn.enabled else "manual", style="bright_yellow")
        )
        if rtn.active_run_id:
            last_badge = Text("RUNNING", style="bold bright_cyan")
        elif rtn.last_outcome:
            out_str = sanitize_terminal(str(rtn.last_outcome)).lower()
            out_style = (
                "bold bright_green"
                if out_str in {"nominal", "seeds_created", "changes_pushed"}
                else "bold bright_yellow"
            )
            last_badge = Text(out_str.upper(), style=out_style)
        elif rtn.last_run_status:
            last_badge = _status_badge(rtn.last_run_status)
        else:
            last_badge = Text("NEVER", style="white")

        r_table.add_row(
            cursor,
            name_txt,
            escape(handles.get(rtn.agent_id, rtn.agent_id)),
            next_txt,
            last_badge,
            fmt_money(rtn.total_cost),
        )

    if not routines:
        empty_msg = Text(
            "No routines configured for this scope. Create one in the Web UI or via 'gitseed routine create'.",
            style="bright_yellow",
        )
        left_body: ConsoleRenderable = Group(r_table, empty_msg)
    else:
        left_body = r_table

    layout["routines_list"].update(
        Panel(
            left_body,
            title=f"Routines ({len(routines)})",
            border_style="bright_cyan",
            box=box.ROUNDED,
        )
    )

    if state.input_mode in NEW_SEED_MODES:
        layout["routine_inspector"].update(render_new_seed_wizard(state))
        return layout

    sel_rtn = state.selected_routine
    if sel_rtn is None:
        layout["routine_inspector"].update(
            Panel(
                Text("Select a routine from the left pane.", style="white"),
                title="Routine Inspector",
                border_style="cyan",
                box=box.ROUNDED,
            )
        )
        return layout

    proj_label = sanitize_terminal(
        str(slugs.get(sel_rtn.project_id or "", sel_rtn.project_id or "org"))
    )
    meta = Text()
    meta.append(f"{sanitize_terminal(sel_rtn.name)} ", style="bold bright_white")
    meta.append(
        f"({sanitize_terminal(sel_rtn.slug)} · {sanitize_terminal(sel_rtn.id)})  ",
        style="bold bright_cyan",
    )
    meta.append(
        "[ENABLED]\n" if sel_rtn.enabled else "[PAUSED]\n",
        style="bold bright_green" if sel_rtn.enabled else "bold bright_yellow",
    )
    meta.append(
        f"Project: {proj_label}  ·  "
        f"Agent: {sanitize_terminal(handles.get(sel_rtn.agent_id, sel_rtn.agent_id))}  ·  "
        f"Workspace: {sanitize_terminal(str(sel_rtn.workspace_mode))}\n",
        style="white",
    )
    meta.append(
        f"Schedule: {sanitize_terminal(sel_rtn.schedule_summary)} "
        f"[{sanitize_terminal(sel_rtn.schedule_cron or 'manual')}]  ·  "
        f"Next: {fmt_dt(sel_rtn.next_run_at) if sel_rtn.enabled and sel_rtn.next_run_at else '—'}\n",
        style="bright_white",
    )
    meta.append(
        f"GitSeed MCP: {sanitize_terminal(str(sel_rtn.gitseed_mcp_mode))}  ·  "
        f"Seed Start: {sanitize_terminal(str(sel_rtn.seed_start_mode))} "
        f"(max {sel_rtn.max_seeds_per_run}/run)  ·  "
        f"Runs: {sel_rtn.total_runs} ({fmt_money(sel_rtn.total_cost)})\n",
        style="bright_green",
    )
    meta.append(
        "Actions: [r] Run Now  ·  [e] Pause/Resume Schedule  ·  [z] Cancel Active Run",
        style="cyan",
    )

    prompt_preview = sanitize_terminal(sel_rtn.prompt.strip())
    if len(prompt_preview) > 280:
        prompt_preview = prompt_preview[:277] + "..."
    prompt_panel = Panel(
        Text(prompt_preview, style="bright_white"),
        title="Instructions Preview",
        border_style="cyan",
        box=box.SIMPLE,
    )

    runs_table = Table(
        show_header=True,
        header_style="bold bright_cyan",
        box=box.SIMPLE_HEAD,
        expand=True,
        title="Recent Routine Executions",
    )
    runs_table.add_column("RUN ID", style="bold bright_white")
    runs_table.add_column("TRIGGER", style="white")
    runs_table.add_column("STATUS")
    runs_table.add_column("OUTCOME", style="bright_yellow")
    runs_table.add_column("COST", style="bright_green", justify="right")
    runs_table.add_column("CREATED", style="white")

    display_runs: Sequence[Any] = (
        state.routine_runs if state.routine_runs else list(reversed(sel_rtn.recent_runs))
    )
    for rr in display_runs[:6]:
        runs_table.add_row(
            escape(str(rr.id)),
            escape(str(rr.trigger)),
            _status_badge(rr.status),
            escape(str(rr.outcome)) if rr.outcome else "-",
            fmt_money(rr.cost),
            fmt_dt(rr.created_at),
        )

    right_parts: list[ConsoleRenderable] = [meta, prompt_panel, runs_table]

    if display_runs:
        latest_rr = display_runs[0]
        latest_status = str(latest_rr.status).lower()
        latest_err = getattr(latest_rr, "error", None)
        if latest_err or latest_status in {"failed", "blocked", "timed_out"}:
            err_msg = sanitize_terminal(
                str(latest_err or f"Routine execution ended with status '{latest_rr.status}'.")
            )
            right_parts.append(
                Panel(
                    Text(err_msg, style="bold bright_red"),
                    title=f"Latest Run Failed ({escape(str(latest_rr.id))})",
                    border_style="bright_red",
                    box=box.ROUNDED,
                )
            )

        active_pending, report_run, is_previous = select_routine_report_run(display_runs)
        if active_pending is not None:
            right_parts.append(
                Panel(
                    Text(
                        f"⟳ Run {sanitize_terminal(str(active_pending.id))} is currently "
                        f"{sanitize_terminal(str(active_pending.status))} "
                        f"(trigger: {sanitize_terminal(str(active_pending.trigger))}). "
                        "Waiting for report…",
                        style="bold bright_cyan",
                    ),
                    title="Active Execution",
                    border_style="bright_cyan",
                    box=box.SIMPLE,
                )
            )
        if report_run is not None:
            raw_md = getattr(report_run, "summary_markdown", "") or ""
            latest_md = sanitize_terminal(raw_md)
            md_lines = latest_md.splitlines()
            max_md = max(6, state.terminal_height - 28)
            start = min(state.scroll_offset, max(0, len(md_lines) - 1)) if md_lines else 0
            label = "Previous Report" if is_previous else "Latest Report"
            right_parts.append(
                Panel(
                    Markdown("\n".join(md_lines[start : start + max_md])),
                    title=f"{label} ({escape(str(report_run.id))})",
                    border_style="bright_cyan",
                    box=box.SIMPLE,
                )
            )

    layout["routine_inspector"].update(
        Panel(
            Group(*right_parts),
            title=f"Routine Inspector: {escape(sel_rtn.slug)}",
            border_style="bright_cyan",
            box=box.ROUNDED,
        )
    )
    return layout
