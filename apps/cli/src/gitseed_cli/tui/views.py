from __future__ import annotations

from gitseed_common.enums import SeedStatus, TaskStatus
from gitseed_common.schemas import SeedResponse
from rich import box
from rich.console import ConsoleRenderable, Group
from rich.layout import Layout
from rich.markdown import Markdown
from rich.panel import Panel
from rich.syntax import Syntax
from rich.table import Table
from rich.text import Text

from gitseed_cli.formatting import escape, fmt_dt, fmt_money, sanitize_terminal
from gitseed_cli.tui.models import (
    TUIState,
    build_overview_markdown,
    compute_list_viewport,
    get_footer_hints,
)
from gitseed_cli.tui.views_resources import (
    NEW_SEED_MODES,
    STAGE_ORDER,
    STAGE_STYLES,
    STATUS_STYLES,
    _stage_badge,
    _status_badge,
    render_backends_view,
    render_new_seed_wizard,
    render_projects_view,
    render_routines_view,
    render_runs_view,
)

INPUT_PROMPTS: dict[str, str] = {
    "approve": "Approve {seed_ref} gate comment (optional, Enter to approve, Esc to cancel)",
    "request_changes": "Request changes on {seed_ref} (Enter to submit, Esc to cancel)",
    "reject": "Reject {seed_ref} reason (Enter to reject & close, Esc to cancel)",
    "steer": "Steer {seed_ref} active stage @agent (Enter to send, Esc to cancel)",
    "comment": "Discussion comment on {seed_ref} (Enter to post, Esc to cancel)",
    "ask_coordinator": "Ask @coordinator (Enter to ask, Esc to cancel)",
    "filter": "Filter view by query (Enter to apply, Esc to cancel)",
    "new_seed_project": (
        "New Seed (1/3): Select Project (↑/↓ or 1-9, Enter to confirm, Esc to cancel)"
    ),
    "new_seed_autonomy": (
        "New Seed (2/3): Choose Autonomy Mode (↑/↓ or 1-3, Enter to confirm, Esc to cancel)"
    ),
    "new_seed_prompt": (
        "New Seed: Enter quick prompt / requirement (Enter to create, Esc to cancel)"
    ),
    "new_seed_title": (
        "New Seed: Enter quick prompt / requirement (Enter to create, Esc to cancel)"
    ),
}


def _format_input_prompt(state: TUIState) -> str:
    mode = state.input_mode or ""
    template = INPUT_PROMPTS.get(mode, mode)
    if "{seed_ref}" not in template:
        return template
    seed = state.selected_seed
    if seed is not None:
        proj_slug = state.project_slug_by_id.get(seed.project_id, seed.project_id)
        seed_ref = sanitize_terminal(f"{proj_slug}#{seed.number}")
    else:
        seed_ref = "seed"
    return template.format(seed_ref=seed_ref)


def render_pipeline_bar(seed: SeedResponse) -> Text:
    """Render the 5-stage visual pipeline bar for a seed."""
    cur_stage = str(seed.stage).lower()
    cur_status = str(seed.status).lower()
    try:
        cur_idx = STAGE_ORDER.index(cur_stage)
    except ValueError:
        cur_idx = 0

    bar = Text()
    for idx, stg in enumerate(STAGE_ORDER):
        label = stg.capitalize()
        if cur_status == SeedStatus.MERGED or idx < cur_idx:
            bar.append(f"[✓ {label}]", style="bold bright_green")
        elif idx == cur_idx:
            if cur_status == SeedStatus.AWAITING_APPROVAL:
                bar.append(f"[◆ {label} (Needs Approval)]", style="bold bright_yellow")
            elif cur_status == SeedStatus.STAGED:
                bar.append(f"[◌ {label} (Staged)]", style="bold bright_magenta")
            elif cur_status == SeedStatus.STOPPED:
                bar.append(f"[⏸ {label} (Stopped)]", style="bold bright_yellow")
            elif cur_status in {SeedStatus.FAILED, SeedStatus.BLOCKED}:
                bar.append(f"[✗ {label} ({cur_status.upper()})]", style="bold bright_red")
            else:
                bar.append(f"[● {label}]", style="bold bright_cyan")
        else:
            bar.append(f"[○ {label}]", style="white")

        if idx < len(STAGE_ORDER) - 1:
            bar.append(" ──▶ ", style="cyan")
    return bar


def render_header(state: TUIState) -> Panel:
    """Render top navigation bar and system telemetry summary with high-contrast text."""
    top_line = Text()
    top_line.append("◆ GitSeed TUI", style="bold bright_green")
    top_line.append("  │  API: ", style="white")
    top_line.append(f"{sanitize_terminal(state.api_url)}", style="bold bright_white")
    proj_label = sanitize_terminal(state.project_filter or "all")
    top_line.append("  │  Project [p]: ", style="white")
    top_line.append(f"{proj_label}", style="bold bright_cyan")
    if state.search_query:
        top_line.append("  │  Filter [/]: ", style="white")
        top_line.append(f"{sanitize_terminal(state.search_query)}", style="bold bright_yellow")

    top_line.append("  │  ", style="white")
    top_line.append(f"Active Runs: {state.active_runs_count}", style="bold bright_cyan")
    top_line.append("  ·  ", style="white")
    top_line.append(
        f"Needs Approval: {state.awaiting_approval_count}",
        style="bold bright_yellow" if state.awaiting_approval_count > 0 else "white",
    )
    top_line.append("  ·  ", style="white")
    top_line.append(f"Spend: {fmt_money(state.total_spend)}", style="bold bright_green")

    nav_line = Text()
    tabs = [
        ("seeds", "[1] Seeds"),
        ("projects", "[2] Projects"),
        ("runs", "[3] Runs & Sandboxes"),
        ("backends", "[4] Backends & Agents"),
        ("routines", "[5] Routines"),
    ]
    for view_key, title in tabs:
        if state.active_view == view_key:
            nav_line.append(f"▸ {title}", style="bold bright_cyan underline")
        else:
            nav_line.append(f"  {title}", style="white")
        nav_line.append("   ")

    return Panel(
        Group(top_line, nav_line),
        box=box.ROUNDED,
        border_style="bright_cyan",
        padding=(0, 1),
    )


def render_seeds_view(state: TUIState) -> Layout:
    """Render View 1: Left pane Seeds table + Right pane Seed Inspector or New Seed Wizard."""
    layout = Layout()
    layout.split_row(
        Layout(name="seeds_list", ratio=5),
        Layout(name="seed_inspector", ratio=7),
    )

    seeds = state.filtered_seeds
    slugs = state.project_slug_by_id
    table = Table(
        show_header=True,
        header_style="bold bright_cyan",
        box=box.SIMPLE_HEAD,
        expand=True,
        pad_edge=False,
    )
    table.add_column("", width=2, no_wrap=True)
    table.add_column("REF", style="bold bright_white", no_wrap=True)
    table.add_column("TITLE", style="bright_white", ratio=1, no_wrap=True)
    table.add_column("STAGE", no_wrap=True)
    table.add_column("STATUS", no_wrap=True)
    table.add_column("SPEND", style="bright_green", justify="right", no_wrap=True)

    sel_idx = min(state.selected_indices.get("seeds", 0), max(0, len(seeds) - 1))
    max_rows = max(5, state.terminal_height - 16)
    start_idx, end_idx = compute_list_viewport(len(seeds), sel_idx, max_rows=max_rows)
    for idx, s in enumerate(seeds[start_idx:end_idx], start=start_idx):
        is_sel = idx == sel_idx
        cursor = Text("▸", style="bold bright_cyan") if is_sel else Text(" ")
        proj_slug = sanitize_terminal(slugs.get(s.project_id, s.project_id))
        ref_txt = Text(
            f"{proj_slug}#{s.number}",
            style="bold bright_cyan" if is_sel else "bold white",
        )
        safe_title = sanitize_terminal(s.title)
        title_raw = safe_title[:38] + ("…" if len(safe_title) > 38 else "")
        title_txt = Text(
            title_raw,
            style="bold bright_white underline" if is_sel else "white",
        )
        table.add_row(
            cursor,
            ref_txt,
            title_txt,
            _stage_badge(s.stage),
            _status_badge(s.status),
            fmt_money(s.spent),
        )

    if not seeds:
        empty_msg = Text(
            "No seeds match the current filter. Press 'n' to create one.",
            style="bright_yellow",
        )
        left_body: ConsoleRenderable = Group(table, empty_msg)
    else:
        left_body = table

    layout["seeds_list"].update(
        Panel(
            left_body,
            title=f"Seeds ({len(seeds)})",
            border_style="bright_cyan",
            box=box.ROUNDED,
        )
    )

    if state.input_mode in NEW_SEED_MODES:
        layout["seed_inspector"].update(render_new_seed_wizard(state))
    else:
        layout["seed_inspector"].update(render_seed_inspector(state))
    return layout


def render_seed_inspector(state: TUIState) -> Panel:
    """Render the right-hand Seed Inspector with pipeline bar and 5 sub-tabs."""
    seed = state.selected_seed
    if seed is None:
        return Panel(
            Text(
                "Select a seed from the left pane (or press 'n' to create one).",
                style="bright_white",
            ),
            title="Seed Inspector",
            border_style="cyan",
            box=box.ROUNDED,
        )

    slugs = state.project_slug_by_id
    proj_slug = sanitize_terminal(slugs.get(seed.project_id, seed.project_id))
    ref = f"{proj_slug}#{seed.number}"

    header_meta = Text()
    header_meta.append(f"{ref} ", style="bold bright_cyan")
    header_meta.append(sanitize_terminal(seed.title), style="bold bright_white")
    header_meta.append(
        f"  [{sanitize_terminal(str(seed.autonomy))}]  ", style="bold bright_magenta"
    )
    header_meta.append(
        f"Budget: {fmt_money(seed.spent)} / {fmt_money(seed.budget_cap)}",
        style="bold bright_green",
    )

    pipeline_bar = render_pipeline_bar(seed)

    sub_tabs = Text()
    timeline_count = len(state.seed_comments) + len(state.seed_approvals)
    tab_defs = [
        ("overview", "[o] Overview & Spec"),
        ("tasks", f"[t] Tasks ({len(state.seed_tasks)})"),
        ("logs", "[l] Live Logs"),
        ("diff", "[d] Git Diff"),
        ("timeline", f"[m] Timeline & @Steer ({timeline_count})"),
    ]
    for tab_key, tab_label in tab_defs:
        if state.inspector_tab == tab_key:
            sub_tabs.append(f"▸ {tab_label}", style="bold bright_yellow underline")
        else:
            sub_tabs.append(f"  {tab_label}", style="white")
        sub_tabs.append("   ")
    if state.detail_loading:
        sub_tabs.append("⟳ syncing…", style="bold bright_cyan")

    content_renderable = _render_inspector_tab_content(state, seed)

    parts: list[ConsoleRenderable] = [
        header_meta,
        pipeline_bar,
        Text("─" * 64, style="cyan"),
        sub_tabs,
        Text(""),
        content_renderable,
    ]

    border = "bright_yellow" if seed.status == SeedStatus.AWAITING_APPROVAL else "bright_cyan"
    return Panel(
        Group(*parts),
        title=f"Seed Inspector: {escape(ref)}",
        border_style=border,
        box=box.ROUNDED,
    )


def _render_overview_tab(state: TUIState, seed: SeedResponse) -> ConsoleRenderable:
    max_lines = max(14, state.terminal_height - 16)
    full_md = build_overview_markdown(seed)
    lines = full_md.splitlines()
    total = len(lines)
    start = min(state.scroll_offset, max(0, total - 1)) if total > 0 else 0
    window = lines[start : start + max_lines]
    rendered_md = Markdown(sanitize_terminal("\n".join(window) or full_md))
    if total > max_lines or start > 0:
        end_line = min(total, start + max_lines)
        scroll_bar = Text(
            f"Lines {start + 1}–{end_line} of {total}  ·  "
            "Scroll: Mouse Wheel, J/U, or PgDn/PgUp",
            style="cyan",
        )
        return Group(scroll_bar, rendered_md)
    return rendered_md


def _render_tasks_tab(state: TUIState, _seed: SeedResponse) -> ConsoleRenderable:
    max_lines = max(14, state.terminal_height - 16)
    if not state.seed_tasks:
        if state.detail_loading:
            return Text("⟳ Loading execution tasks…", style="bold bright_cyan")
        return Text("No execution tasks decomposed for this seed yet.", style="white")
    t_table = Table(
        show_header=True,
        header_style="bold bright_cyan",
        box=box.SIMPLE,
        expand=True,
    )
    t_table.add_column("#", width=4, justify="right", style="bright_white")
    t_table.add_column("STATUS", width=12)
    t_table.add_column("TASK", ratio=1, style="bright_white")
    start = min(state.scroll_offset, max(0, len(state.seed_tasks) - 1))
    for t in state.seed_tasks[start : start + max_lines]:
        st = sanitize_terminal(str(t.status)).lower()
        if st == TaskStatus.DONE:
            icon = "✓"
        elif st == TaskStatus.RUNNING:
            icon = "●"
        elif st == TaskStatus.FAILED:
            icon = "✗"
        else:
            icon = "○"
        t_table.add_row(
            str(t.position + 1),
            Text(f"{icon} {st.upper()}", style=STATUS_STYLES.get(st, "bright_white")),
            escape(t.title),
        )
    return t_table


def _render_logs_tab(state: TUIState, _seed: SeedResponse) -> ConsoleRenderable:
    max_lines = max(14, state.terminal_height - 16)
    log_text = sanitize_terminal(state.active_run_log or "No run log output available.")
    lines = log_text.splitlines()
    total = len(lines)
    start = min(state.scroll_offset, max(0, total - 1)) if total > 0 else 0
    window = lines[start : start + max_lines]
    end_line = min(total, start + max_lines)
    title_str = (
        f"Stage Container Log Tail (Lines {start + 1}–{end_line} of {total})"
        if total > max_lines or start > 0
        else "Stage Container Log Tail"
    )
    return Panel(
        Text(sanitize_terminal("\n".join(window)), style="bright_white"),
        title=title_str,
        border_style="cyan",
        box=box.SIMPLE,
    )


def _render_diff_tab(state: TUIState, _seed: SeedResponse) -> ConsoleRenderable:
    max_lines = max(14, state.terminal_height - 16)
    changes = state.seed_changes
    if changes is None:
        if state.detail_loading:
            return Text("⟳ Loading repository diff…", style="bold bright_cyan")
        return Text("No repository diff recorded for this seed yet.", style="white")

    summary = Text()
    repo_name = sanitize_terminal(changes.repository_full_name or "repo")
    base_ref = sanitize_terminal(changes.base_ref)
    head_ref = sanitize_terminal(changes.head_ref or "head")
    summary.append(
        f"{repo_name} ({base_ref} ... {head_ref})  ",
        style="bold bright_white",
    )
    summary.append(
        f"Commits: {changes.total_commits}  Files: {changes.total_files}  ",
        style="white",
    )
    summary.append(f"+{changes.total_additions}", style="bold bright_green")
    summary.append(" / ", style="white")
    summary.append(f"-{changes.total_deletions}", style="bold bright_red")
    pr_url = getattr(changes, "pull_request_url", None)
    if pr_url:
        summary.append(
            f"  ·  PR: {sanitize_terminal(str(pr_url))}", style="bold bright_cyan"
        )

    diff_items: list[ConsoleRenderable] = [summary]

    reverted_paths = getattr(changes, "blocked_paths_reverted", None) or []
    if reverted_paths:
        safe_reverted = ", ".join(sanitize_terminal(str(rp)) for rp in reverted_paths)
        diff_items.append(
            Text(
                f"⚠ Governance Guard reverted protected paths: {safe_reverted}",
                style="bold bright_yellow",
            )
        )

    if not changes.files:
        diff_items.append(Text("No file patches recorded yet.", style="white"))
        return Group(*diff_items)

    files = changes.files
    sel_file_idx = (
        state.diff_file_index if 0 <= state.diff_file_index <= len(files) else 0
    )

    picker_hint = Text(
        "File Picker [f/F or ←/→ to choose, 0 = All Files]  ·  "
        "Scroll Diff: Mouse Wheel, J/U, PgDn/PgUp",
        style="cyan",
    )
    diff_items.append(picker_hint)

    all_choices: list[tuple[int, str, int, int, str]] = [
        (
            0,
            f"All Files ({len(files)})",
            changes.total_additions,
            changes.total_deletions,
            "ALL",
        )
    ]
    for idx, f in enumerate(files, start=1):
        st_short = sanitize_terminal(f.status or "modified")[0].upper()
        all_choices.append((idx, sanitize_terminal(f.path), f.additions, f.deletions, st_short))

    max_visible_choices = 6
    if len(all_choices) <= max_visible_choices:
        visible_choices = all_choices
    else:
        half = max_visible_choices // 2
        c_start = max(0, min(sel_file_idx - half, len(all_choices) - max_visible_choices))
        visible_choices = all_choices[c_start : c_start + max_visible_choices]

    for choice_idx, label_path, adds, dels, badge in visible_choices:
        is_chosen = choice_idx == sel_file_idx
        row_txt = Text()
        prefix = "▸ " if is_chosen else "  "
        row_txt.append(
            f"{prefix}[{choice_idx}] ",
            style="bold bright_yellow" if is_chosen else "cyan",
        )
        row_txt.append(
            f"{badge} ",
            style="bold bright_cyan" if is_chosen else "white",
        )
        row_txt.append(
            f"{label_path} ",
            style="bold bright_white underline" if is_chosen else "bright_white",
        )
        row_txt.append(f"(+{adds}", style="bold bright_green")
        row_txt.append("/", style="white")
        row_txt.append(f"-{dels})", style="bold bright_red")
        diff_items.append(row_txt)

    combined_patch_lines: list[str] = []
    if sel_file_idx == 0:
        active_label = f"All Files ({len(files)} files)"
        for f in files:
            safe_fpath = sanitize_terminal(f.path)
            safe_fstatus = sanitize_terminal(str(f.status))
            combined_patch_lines.append(
                f"diff --git a/{safe_fpath} b/{safe_fpath} ({safe_fstatus}, +{f.additions}/-{f.deletions})"
            )
            if f.patch:
                combined_patch_lines.extend(sanitize_terminal(f.patch).splitlines())
            else:
                combined_patch_lines.append("@@ (binary or empty file patch) @@")
            combined_patch_lines.append("")
    else:
        chosen_f = files[sel_file_idx - 1]
        safe_fpath = sanitize_terminal(chosen_f.path)
        safe_fstatus = sanitize_terminal(str(chosen_f.status))
        active_label = (
            f"{safe_fpath} ({safe_fstatus}, +{chosen_f.additions}/-{chosen_f.deletions})"
        )
        if chosen_f.patch:
            combined_patch_lines.extend(sanitize_terminal(chosen_f.patch).splitlines())
        else:
            combined_patch_lines.append("@@ (binary or empty file patch) @@")

    total_diff_lines = len(combined_patch_lines)
    viewport_height = max(8, max_lines - len(visible_choices) - 4)
    start_line = (
        min(state.scroll_offset, max(0, total_diff_lines - 1))
        if total_diff_lines > 0
        else 0
    )
    end_line = min(total_diff_lines, start_line + viewport_height)
    visible_patch = sanitize_terminal("\n".join(combined_patch_lines[start_line:end_line]))

    safe_active_label = escape(active_label)
    panel_title = (
        f"Diff: {safe_active_label} · Lines {start_line + 1}–{end_line} of {total_diff_lines}"
        if total_diff_lines > 0
        else f"Diff: {safe_active_label}"
    )
    diff_items.append(
        Panel(
            Syntax(visible_patch or "No diff content.", "diff", theme="ansi_dark"),
            title=panel_title,
            border_style="bright_cyan",
            box=box.SIMPLE,
        )
    )
    return Group(*diff_items)


def _render_timeline_tab(state: TUIState, _seed: SeedResponse) -> ConsoleRenderable:
    max_lines = max(14, state.terminal_height - 16)
    items: list[ConsoleRenderable] = []
    for a in state.seed_approvals:
        decision_style = (
            "bright_green"
            if str(a.decision) == "approved"
            else ("bright_yellow" if str(a.decision) == "changes_requested" else "bright_red")
        )
        line = Text()
        line.append(f"[{fmt_dt(a.created_at)}] ", style="cyan")
        line.append(f"GATE {sanitize_terminal(str(a.stage)).upper()} ", style="bold bright_white")
        line.append(
            f"{sanitize_terminal(str(a.decision)).upper()}", style=f"bold {decision_style}"
        )
        line.append(
            f" by {sanitize_terminal(str(a.decided_by or 'auto'))}", style="white"
        )
        if a.comment:
            line.append(f" - {sanitize_terminal(a.comment)}", style="bright_white")
        items.append(line)

    visible_comments = [c for c in state.seed_comments if not c.deleted_at]
    for c in visible_comments:
        line = Text()
        line.append(f"[{fmt_dt(c.created_at)}] ", style="cyan")
        line.append(f"{sanitize_terminal(str(c.author_id))} ", style="bold bright_cyan")
        line.append(f"({sanitize_terminal(str(c.stage))}): ", style="white")
        line.append(sanitize_terminal(c.body), style="bright_white")
        items.append(line)

    if not items:
        if state.detail_loading:
            return Text("⟳ Loading timeline & approvals…", style="bold bright_cyan")
        return Text(
            "No approvals or @agent steering comments yet. Press 'c' to steer the stage agent.",
            style="white",
        )
    start = min(state.scroll_offset, max(0, len(items) - 1))
    return Group(*items[start : start + max_lines])


def _render_inspector_tab_content(state: TUIState, seed: SeedResponse) -> ConsoleRenderable:
    tab = state.inspector_tab
    if tab == "overview":
        return _render_overview_tab(state, seed)
    if tab == "tasks":
        return _render_tasks_tab(state, seed)
    if tab == "logs":
        return _render_logs_tab(state, seed)
    if tab == "diff":
        return _render_diff_tab(state, seed)
    return _render_timeline_tab(state, seed)


def render_help_panel() -> Panel:
    """Render keyboard and mouse shortcut reference modal."""
    help_md = (
        "### GitSeed TUI Shortcuts & Mouse Controls\n\n"
        "- **Mouse**: Click any top view tab, left table row, inspector sub-tab, or footer button; "
        "use the **mouse wheel** over the left list or right inspector to scroll.\n"
        "- **Views**: `1` Seeds · `2` Projects · `3` Runs & Sandboxes · `4` Backends & Agents · `5` Routines\n"
        "- **Navigation**: `j`/`↓` Down · `k`/`↑` Up · `g` Top · `G` Bottom · "
        "`J`/`U` or `PgDn`/`PgUp` Scroll Inspector\n"
        "- **Git Diff File Picker (`[d]` Tab)**: `f`/`→` Next File · `F`/`←` Prev File · "
        "`0` All Files · `J`/`U` or Mouse Wheel to scroll diff lines\n"
        "- **Seed Inspector Tabs**: `Tab`/`]` Next Tab · `[` Prev Tab · `o` Overview · "
        "`t` Tasks · `l` Logs · `d` Diff · `m` Timeline\n"
        "- **SDLC Stage Gate Actions**: `a` Approve Gate · `x` Request Changes · `X` Reject Seed\n"
        "- **Agent Collaboration**: `c` Steer Stage `@agent` · `C` Post Comment · "
        "`K` Ask `@coordinator` (`Esc` to dismiss reply)\n"
        "- **Guided New Seed Wizard (`n`)**: Pick Project (if unscoped) → Choose Autonomy Mode "
        "(`Supervised`, `Autonomous`, `Manual`) → Enter Quick Prompt\n"
        "- **Routines (`[5]`)**: `r` Run Routine Now · `e` Pause/Resume Schedule · `z` Cancel Active Run\n"
        "- **Operations**: `r` Retry Failed/Blocked Seed · `z` Cancel Active Run · "
        "`p` Cycle Project · `/` Filter · `R` Refresh · `q` Quit\n"
    )
    return Panel(
        Markdown(help_md),
        title="Help & Shortcuts (Press ? or Esc or click anywhere to close)",
        border_style="bright_magenta",
        box=box.DOUBLE,
    )


def render_footer(state: TUIState) -> Panel:
    """Render contextual keybinding bar, interactive input prompt, or status/error toast."""
    if state.input_mode is not None:
        prompt_label = _format_input_prompt(state)
        prompt_line = Text()
        prompt_line.append(f"▸ {prompt_label}: ", style="bold bright_yellow")
        if state.input_mode not in {"new_seed_project", "new_seed_autonomy"}:
            prompt_line.append(
                f"{sanitize_terminal(state.input_buffer)}█", style="bold bright_white"
            )
        return Panel(
            prompt_line,
            border_style="bright_yellow",
            box=box.ROUNDED,
            padding=(0, 1),
        )

    keys_line = Text()
    for disp_key, desc, _act in get_footer_hints(state.active_view):
        keys_line.append(f"[{disp_key}]", style="bold bright_cyan")
        keys_line.append(f"{desc}  ", style="bright_white")

    status_line = Text()
    if state.error_message:
        status_line.append(" ✗ Error: ", style="bold bright_red")
        status_line.append(sanitize_terminal(state.error_message), style="bright_red")
    else:
        status_line.append(" ● ", style="bold bright_green")
        status_line.append(sanitize_terminal(state.status_message), style="bright_white")

    return Panel(
        Group(status_line, keys_line),
        border_style="bright_red" if state.error_message else "cyan",
        box=box.ROUNDED,
        padding=(0, 1),
    )


def render_tui_frame(state: TUIState) -> Layout:
    """Build the complete Rich Layout frame for the current TUIState."""
    root = Layout(name="root")
    root.split_column(
        Layout(name="header", size=4),
        Layout(name="body", ratio=1),
        Layout(name="footer", size=4),
    )

    root["header"].update(render_header(state))

    if state.show_help:
        root["body"].update(render_help_panel())
    else:
        if state.active_view == "projects":
            view_layout: ConsoleRenderable = render_projects_view(state)
        elif state.active_view == "runs":
            view_layout = render_runs_view(state)
        elif state.active_view == "backends":
            view_layout = render_backends_view(state)
        elif state.active_view == "routines":
            view_layout = render_routines_view(state)
        else:
            view_layout = render_seeds_view(state)

        if state.coordinator_reply:
            safe_reply = sanitize_terminal(state.coordinator_reply)
            reply_lines = len(safe_reply.splitlines())
            banner_height = min(9, max(5, reply_lines + 3))
            body_container = Layout()
            body_container.split_column(
                Layout(view_layout, name="main_view", ratio=1),
                Layout(
                    Panel(
                        Markdown(safe_reply),
                        title="@coordinator (Esc to dismiss)",
                        border_style="bright_magenta",
                        box=box.ROUNDED,
                    ),
                    name="coordinator_banner",
                    size=banner_height,
                ),
            )
            root["body"].update(body_container)
        else:
            root["body"].update(view_layout)

    root["footer"].update(render_footer(state))
    return root


__all__ = [
    "INPUT_PROMPTS",
    "NEW_SEED_MODES",
    "STAGE_ORDER",
    "STAGE_STYLES",
    "STATUS_STYLES",
    "_render_diff_tab",
    "_render_inspector_tab_content",
    "_render_logs_tab",
    "_render_overview_tab",
    "_render_tasks_tab",
    "_render_timeline_tab",
    "render_backends_view",
    "render_footer",
    "render_header",
    "render_help_panel",
    "render_new_seed_wizard",
    "render_pipeline_bar",
    "render_projects_view",
    "render_routines_view",
    "render_runs_view",
    "render_seed_inspector",
    "render_seeds_view",
    "render_tui_frame",
]
