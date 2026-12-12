from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from gitseed_common.enums import (
    ROUTINE_RUN_ACTIVE_STATUSES,
    RUN_ACTIVE_STATUSES,
    SeedAutonomy,
    SeedStatus,
)
from gitseed_common.schemas import (
    AgentResponse,
    ApprovalResponse,
    BackendResponse,
    ProjectResponse,
    RoutineResponse,
    RoutineRunResponse,
    RunResponse,
    SandboxSessionResponse,
    SeedChangesResponse,
    SeedCommentResponse,
    SeedResponse,
    SeedTaskResponse,
    StagePolicyResponse,
)

from gitseed_cli.formatting import sanitize_terminal

VIEWS: tuple[str, ...] = ("seeds", "projects", "runs", "backends", "routines")
INSPECTOR_TABS: tuple[str, ...] = ("overview", "tasks", "logs", "diff", "timeline")
AUTONOMY_CHOICES: tuple[tuple[str, str, str], ...] = (
    (
        SeedAutonomy.SUPERVISED,
        "Supervised (Recommended)",
        "Agents execute stages and pause at configured human approval gates.",
    ),
    (
        SeedAutonomy.AUTONOMOUS,
        "Autonomous",
        "Agents advance automatically through enabled stages until Merge.",
    ),
    (
        SeedAutonomy.MANUAL,
        "Manual",
        "Each stage run is triggered explicitly by an operator.",
    ),
)

_SPECIAL_KEY_TOKENS: frozenset[str] = frozenset(
    {
        "UP",
        "DOWN",
        "LEFT",
        "RIGHT",
        "PGUP",
        "PGDN",
        "DELETE",
        "HOME",
        "END",
        "SHIFT_TAB",
        "Escape",
        "esc",
        "ESC",
        "Enter",
        "ENTER",
        "Backspace",
        "BACKSPACE",
        "TAB",
    }
)


def _default_indices() -> dict[str, int]:
    return {v: 0 for v in VIEWS}


def compute_list_viewport(
    total: int,
    selected_idx: int,
    max_rows: int = 20,
) -> tuple[int, int]:
    """Return (start_idx, end_idx) slice bounds keeping selected_idx visible within max_rows."""
    if total <= max_rows or max_rows <= 0:
        return 0, max(0, total)
    sel = max(0, min(selected_idx, total - 1))
    half = max_rows // 2
    start_idx = max(0, min(sel - half, total - max_rows))
    end_idx = min(total, start_idx + max_rows)
    return start_idx, end_idx


def get_footer_hints(active_view: str) -> list[tuple[str, str, str]]:
    """Return view-contextual (display_key, label, action_key) footer tuples."""
    if active_view == "routines":
        return [
            ("j/k", "Move", "j"),
            ("1-5", "View", "1"),
            ("r", "Run", "r"),
            ("e", "Pause/Resume", "e"),
            ("z", "Cancel", "z"),
            ("n", "New", "n"),
            ("p", "Proj", "p"),
            ("/", "Filter", "/"),
            ("K", "@coord", "K"),
            ("?", "Help", "?"),
            ("q", "Quit", "q"),
        ]
    if active_view == "runs":
        return [
            ("j/k", "Move", "j"),
            ("1-5", "View", "1"),
            ("z", "Cancel", "z"),
            ("n", "New", "n"),
            ("p", "Proj", "p"),
            ("/", "Filter", "/"),
            ("K", "@coord", "K"),
            ("?", "Help", "?"),
            ("q", "Quit", "q"),
        ]
    if active_view in {"projects", "backends"}:
        return [
            ("j/k", "Move", "j"),
            ("1-5", "View", "1"),
            ("n", "New", "n"),
            ("p", "Proj", "p"),
            ("/", "Filter", "/"),
            ("K", "@coord", "K"),
            ("?", "Help", "?"),
            ("q", "Quit", "q"),
        ]
    return [
        ("j/k", "Move", "j"),
        ("1-5", "View", "1"),
        ("Tab", "Tab", "TAB"),
        ("a", "Approve", "a"),
        ("x", "Changes", "x"),
        ("c", "@Steer", "c"),
        ("r", "Retry", "r"),
        ("z", "Cancel", "z"),
        ("n", "New", "n"),
        ("p", "Proj", "p"),
        ("/", "Filter", "/"),
        ("K", "@coord", "K"),
        ("?", "Help", "?"),
        ("q", "Quit", "q"),
    ]


def compute_footer_hitboxes(active_view: str) -> list[tuple[int, int, str]]:
    """Compute 1-based column (start, end, action_key) hitboxes matching render_footer."""
    hints = get_footer_hints(active_view)
    hitboxes: list[tuple[int, int, str]] = []
    # Panel border (col 1) + left padding (col 2) -> first hint starts around col 3
    cursor = 3
    for idx, (disp_key, label, act_key) in enumerate(hints):
        span_width = len(disp_key) + 2 + len(label) + 2  # f"[{disp_key}]{label}  "
        start_col = 0 if idx == 0 else cursor
        end_col = cursor + span_width
        hitboxes.append((start_col, end_col, act_key))
        cursor = end_col
    return hitboxes


def build_overview_markdown(seed: SeedResponse) -> str:
    """Build sanitized Markdown text for the Seed Overview & Spec tab."""
    md_sections: list[str] = []
    if seed.blocked_reason:
        safe_reason = sanitize_terminal(str(seed.blocked_reason)).replace("`", "'")
        md_sections.append(f"**Blocked Reason:** `{safe_reason}`")
    if seed.description:
        md_sections.append(f"### Summary\n{sanitize_terminal(seed.description).strip()}")
    if seed.specification:
        md_sections.append(
            f"### Specification\n{sanitize_terminal(seed.specification).strip()}"
        )
    if seed.acceptance_criteria:
        ac_checked = str(seed.status) == "merged" or (
            str(seed.stage) == "merge" and str(seed.status) == "completed"
        )
        ac_mark = "[x]" if ac_checked else "[ ]"
        ac_lines = "\n".join(
            f"- {ac_mark} {sanitize_terminal(str(item))}"
            for item in seed.acceptance_criteria
        )
        md_sections.append(f"### Acceptance Criteria\n{ac_lines}")
    if seed.plan:
        md_sections.append(f"### Execution Plan\n{sanitize_terminal(seed.plan).strip()}")
    if not md_sections:
        md_sections.append("_No specification or plan drafted yet._")
    return sanitize_terminal("\n\n".join(md_sections))


def select_routine_report_run(
    display_runs: Sequence[Any],
) -> tuple[Any | None, Any | None, bool]:
    """Return (active_pending_run, report_run_with_markdown, is_previous_report)."""
    if not display_runs:
        return None, None, False
    newest = display_runs[0]
    newest_md = getattr(newest, "summary_markdown", None)
    if newest.status in ROUTINE_RUN_ACTIVE_STATUSES and not (
        isinstance(newest_md, str) and newest_md.strip()
    ):
        prev_report = next(
            (
                r
                for r in display_runs[1:]
                if isinstance(getattr(r, "summary_markdown", None), str)
                and getattr(r, "summary_markdown", "").strip()
            ),
            None,
        )
        return newest, prev_report, True
    if isinstance(newest_md, str) and newest_md.strip():
        return None, newest, False
    return None, None, False


@dataclass
class SeedDetailCache:
    tasks: list[SeedTaskResponse] = field(default_factory=list)
    comments: list[SeedCommentResponse] = field(default_factory=list)
    approvals: list[ApprovalResponse] = field(default_factory=list)
    changes: SeedChangesResponse | None = None
    meta_loaded: bool = False
    changes_loaded: bool = False
    changes_fingerprint: tuple[str, str, str] | None = None
    has_ever_loaded_meta: bool = False


def _seed_fingerprint(seed: SeedResponse) -> tuple[str, str, str]:
    return (str(seed.stage), str(seed.status), str(seed.updated_at))


@dataclass
class ProjectDetailCache:
    policies: list[StagePolicyResponse] = field(default_factory=list)
    sandboxes: list[SandboxSessionResponse] = field(default_factory=list)
    loaded: bool = False


@dataclass
class TUIState:
    """Observable state container for the GitSeed Rich Terminal UI."""

    api_url: str = "http://localhost:8420"
    active_view: str = "seeds"
    inspector_tab: str = "overview"
    project_filter: str | None = None
    search_query: str = ""
    selected_indices: dict[str, int] = field(default_factory=_default_indices)
    list_scroll_offsets: dict[str, int] = field(default_factory=_default_indices)
    scroll_offset: int = 0
    diff_file_index: int = 0  # 0 = All Files, 1..N = changes.files[diff_file_index - 1]
    terminal_width: int = 140
    terminal_height: int = 36

    # Cached resources from GitSeedClient
    projects: list[ProjectResponse] = field(default_factory=list)
    seeds: list[SeedResponse] = field(default_factory=list)
    runs: list[RunResponse] = field(default_factory=list)
    run_logs: dict[str, str] = field(default_factory=dict)
    sandboxes: list[SandboxSessionResponse] = field(default_factory=list)
    backends: list[BackendResponse] = field(default_factory=list)
    agents: list[AgentResponse] = field(default_factory=list)
    policies: list[StagePolicyResponse] = field(default_factory=list)
    routines: list[RoutineResponse] = field(default_factory=list)
    routine_runs: list[RoutineRunResponse] = field(default_factory=list)

    # Selected seed inspector details
    selected_seed_id: str | None = None
    seed_tasks: list[SeedTaskResponse] = field(default_factory=list)
    seed_comments: list[SeedCommentResponse] = field(default_factory=list)
    seed_approvals: list[ApprovalResponse] = field(default_factory=list)
    seed_changes: SeedChangesResponse | None = None
    active_run_log: str = ""
    detail_loading: bool = False

    # Interactive prompt / modal / feedback state
    input_mode: str | None = None
    input_buffer: str = ""
    coordinator_reply: str | None = None
    coordinator_request_id: str | None = None
    status_message: str = "Ready. Click any item or press ? for keyboard shortcuts."
    error_message: str | None = None
    show_help: bool = False
    last_refresh_ok: bool = True

    # Guided New Seed Wizard state
    new_seed_project_id: str | None = None
    new_seed_project_idx: int = 0
    new_seed_autonomy: str = SeedAutonomy.SUPERVISED
    new_seed_autonomy_idx: int = 0

    @property
    def selected_index(self) -> int:
        return self.selected_indices.get(self.active_view, 0)

    @selected_index.setter
    def selected_index(self, value: int) -> None:
        self.selected_indices[self.active_view] = max(0, value)

    @property
    def project_slug_by_id(self) -> dict[str, str]:
        return {p.id: p.slug for p in self.projects}

    @property
    def agent_handle_by_id(self) -> dict[str, str]:
        return {a.id: f"@{a.handle}" for a in self.agents}

    @property
    def filtered_seeds(self) -> list[SeedResponse]:
        items = self.seeds
        if self.project_filter:
            target = self.project_filter.lower()
            slugs = self.project_slug_by_id
            items = [
                s
                for s in items
                if s.project_id.lower() == target
                or slugs.get(s.project_id, "").lower() == target
            ]
        if self.search_query.strip():
            q = self.search_query.strip().lower()
            slugs = self.project_slug_by_id
            items = [
                s
                for s in items
                if q in s.title.lower()
                or q in str(s.stage).lower()
                or q in str(s.status).lower()
                or q in f"{slugs.get(s.project_id, s.project_id)}#{s.number}".lower()
                or any(q in t.lower() for t in s.tags)
            ]
        return items

    @property
    def filtered_projects(self) -> list[ProjectResponse]:
        items = self.projects
        if self.search_query.strip():
            q = self.search_query.strip().lower()
            items = [
                p
                for p in items
                if q in p.slug.lower()
                or q in p.name.lower()
                or q in (p.description or "").lower()
            ]
        return items

    @property
    def filtered_runs(self) -> list[RunResponse]:
        items = self.runs
        if self.project_filter:
            seed_ids = {s.id for s in self.filtered_seeds}
            items = [r for r in items if r.seed_id in seed_ids]
        if self.search_query.strip():
            q = self.search_query.strip().lower()
            handles = self.agent_handle_by_id
            items = [
                r
                for r in items
                if q in r.id.lower()
                or q in r.seed_id.lower()
                or q in str(r.stage).lower()
                or q in str(r.status).lower()
                or q in handles.get(r.agent_id, r.agent_id).lower()
            ]
        return items

    @property
    def filtered_backends(self) -> list[BackendResponse]:
        items = self.backends
        if self.search_query.strip():
            q = self.search_query.strip().lower()
            items = [
                b
                for b in items
                if q in b.name.lower()
                or q in b.provider.lower()
                or q in str(b.type).lower()
                or q in str(b.health).lower()
            ]
        return items

    @property
    def selected_seed(self) -> SeedResponse | None:
        seeds = self.filtered_seeds
        if not seeds:
            return None
        idx = min(self.selected_indices.get("seeds", 0), len(seeds) - 1)
        return seeds[max(0, idx)]

    @property
    def selected_project(self) -> ProjectResponse | None:
        projects = self.filtered_projects
        if not projects:
            return None
        idx = min(self.selected_indices.get("projects", 0), len(projects) - 1)
        return projects[max(0, idx)]

    @property
    def selected_run(self) -> RunResponse | None:
        runs = self.filtered_runs
        if not runs:
            return None
        idx = min(self.selected_indices.get("runs", 0), len(runs) - 1)
        return runs[max(0, idx)]

    @property
    def selected_backend(self) -> BackendResponse | None:
        backends = self.filtered_backends
        if not backends:
            return None
        idx = min(self.selected_indices.get("backends", 0), len(backends) - 1)
        return backends[max(0, idx)]

    @property
    def filtered_routines(self) -> list[RoutineResponse]:
        items = self.routines
        if self.project_filter:
            target = self.project_filter.lower()
            slugs = self.project_slug_by_id
            items = [
                r
                for r in items
                if (r.project_id or "").lower() == target
                or slugs.get(r.project_id or "", "").lower() == target
            ]
        if self.search_query.strip():
            q = self.search_query.strip().lower()
            handles = self.agent_handle_by_id
            items = [
                r
                for r in items
                if q in r.name.lower()
                or q in r.slug.lower()
                or q in r.schedule_summary.lower()
                or q in str(r.last_run_status or "").lower()
                or q in str(r.last_outcome or "").lower()
                or q in handles.get(r.agent_id, r.agent_id).lower()
            ]
        return items

    @property
    def selected_routine(self) -> RoutineResponse | None:
        routines = self.filtered_routines
        if not routines:
            return None
        idx = min(self.selected_indices.get("routines", 0), len(routines) - 1)
        return routines[max(0, idx)]

    @property
    def total_spend(self) -> Decimal:
        total = Decimal("0")
        for s in self.filtered_seeds:
            try:
                total += Decimal(str(s.spent))
            except Exception:
                pass
        return total

    @property
    def awaiting_approval_count(self) -> int:
        return sum(
            1 for s in self.filtered_seeds if s.status == SeedStatus.AWAITING_APPROVAL
        )

    @property
    def active_runs_count(self) -> int:
        return sum(1 for r in self.filtered_runs if r.status in RUN_ACTIVE_STATUSES)
