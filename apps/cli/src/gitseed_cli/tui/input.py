from __future__ import annotations

import threading
from collections.abc import Callable, Sequence
from typing import TYPE_CHECKING, Any

from gitseed_cli.formatting import sanitize_terminal
from gitseed_cli.tui.models import (
    _SPECIAL_KEY_TOKENS,
    AUTONOMY_CHOICES,
    INSPECTOR_TABS,
    TUIState,
    build_overview_markdown,
    compute_footer_hitboxes,
    compute_list_viewport,
    select_routine_report_run,
)

_SEED_MODAL_KEYS: dict[str, tuple[str, str]] = {
    "a": ("approve", "No seed selected to approve."),
    "x": ("request_changes", "No seed selected to request changes on."),
    "X": ("reject", "No seed selected to reject."),
    "c": ("steer", "No seed selected to steer."),
    "C": ("comment", "No seed selected to comment on."),
}

_SEED_TAB_SHORTCUTS: dict[str, str] = {
    "o": "overview",
    "t": "tasks",
    "l": "logs",
    "d": "diff",
    "m": "timeline",
}


class TUIInputMixin:
    """Keyboard, New Seed Wizard, scroll bounds, and mouse hit-testing for TUIController."""

    if TYPE_CHECKING:
        state: TUIState
        lock: threading.RLock
        dirty: bool

        def refresh_all(self) -> None: ...
        def start_new_seed_flow(self) -> None: ...
        def _clamp_selection(self) -> None: ...
        def _current_view_len(self) -> int: ...
        def _on_selection_or_tab_changed(self) -> None: ...
        def _flush_deferred_sync_actions(self) -> None: ...
        def _dispatch_pending_network_actions(self) -> None: ...
        def _enqueue_network_action(self, fn: Callable[[], None]) -> None: ...
        def _submit_input(self, mode: str, text: str) -> None: ...
        def _action_retry_seed(self) -> None: ...
        def _action_cancel_run(self) -> None: ...
        def _action_trigger_routine(self) -> None: ...
        def _action_toggle_routine(self) -> None: ...
        def _action_cancel_routine_run(self) -> None: ...
        def _action_cancel_coordinator(self) -> None: ...

    def handle_key(self, key: str) -> bool:
        """Process a single keystroke, special key token, or mouse event. Return False to exit."""
        with self.lock:
            keep_going = self._handle_key_unlocked(key)
        self._flush_deferred_sync_actions()
        self._dispatch_pending_network_actions()
        return keep_going

    def _handle_key_unlocked(self, key: str) -> bool:
        if not key:
            return True

        if key.startswith("MOUSE_"):
            return self._handle_mouse_token(key)

        if self.state.input_mode is not None:
            return self._handle_input_mode_key(key)

        if self.state.show_help:
            if key == "\x03":
                return False
            if key in {"?", "Escape", "esc", "ESC", "q", "Enter", "\r", "\n"}:
                self.state.show_help = False
            return True

        if key in {"Escape", "esc", "ESC", "\x1b"}:
            if self.state.coordinator_request_id is not None:
                self._action_cancel_coordinator()
            elif self.state.coordinator_reply is not None:
                self.state.coordinator_reply = None
                self.state.status_message = "Dismissed @coordinator reply."
            return True

        if key in {"q", "Q", "\x03"}:
            return False

        if key == "?":
            self.state.show_help = not self.state.show_help
            return True

        # Top-level view switching (1-5)
        view_by_key = {
            "1": ("seeds", "Switched to [1] Seeds view."),
            "2": ("projects", "Switched to [2] Projects view."),
            "3": ("runs", "Switched to [3] Runs & Sandboxes view."),
            "4": ("backends", "Switched to [4] Backends & Agents view."),
            "5": ("routines", "Switched to [5] Routines view."),
        }
        if key in view_by_key:
            target_view, msg = view_by_key[key]
            self.state.active_view = target_view
            self.state.scroll_offset = 0
            if target_view in {"seeds", "projects", "runs", "routines"}:
                self._on_selection_or_tab_changed()
            self.state.status_message = msg
            return True

        # List selection navigation (j/k, Up/Down, g/G)
        if key in {"j", "DOWN"}:
            count = self._current_view_len()
            if count > 0:
                new_idx = min(count - 1, self.state.selected_index + 1)
                if new_idx != self.state.selected_index:
                    self._apply_selected_index(new_idx, count)
            return True
        if key in {"k", "UP"}:
            count = self._current_view_len()
            if count > 0:
                new_idx = max(0, self.state.selected_index - 1)
                if new_idx != self.state.selected_index:
                    self._apply_selected_index(new_idx, count)
            return True
        if key in {"g", "HOME"}:
            if self.state.selected_index != 0:
                self._apply_selected_index(0, self._current_view_len())
            return True
        if key in {"G", "END"}:
            count = self._current_view_len()
            if count > 0 and self.state.selected_index != count - 1:
                self._apply_selected_index(count - 1, count)
            return True

        # File picker navigation inside the Git Diff inspector tab
        if (
            self.state.active_view == "seeds"
            and self.state.inspector_tab == "diff"
            and key in {"f", "F", "LEFT", "RIGHT", "<", ">", "0"}
        ):
            self._handle_diff_file_picker_key(key)
            return True

        # Inspector pane scrolling
        if key == "J":
            self._scroll_inspector(4)
            return True
        if key == "U":
            self._scroll_inspector(-4)
            return True
        if key == "PGDN":
            self._scroll_inspector(12)
            return True
        if key == "PGUP":
            self._scroll_inspector(-12)
            return True

        # Seed-only Inspector sub-tab switching
        if self.state.active_view == "seeds":
            if key in {"\t", "TAB", "]"}:
                idx = INSPECTOR_TABS.index(self.state.inspector_tab)
                self.state.inspector_tab = INSPECTOR_TABS[(idx + 1) % len(INSPECTOR_TABS)]
                self.state.scroll_offset = 0
                self._on_selection_or_tab_changed()
                return True
            if key in {"[", "SHIFT_TAB"}:
                idx = INSPECTOR_TABS.index(self.state.inspector_tab)
                self.state.inspector_tab = INSPECTOR_TABS[(idx - 1) % len(INSPECTOR_TABS)]
                self.state.scroll_offset = 0
                self._on_selection_or_tab_changed()
                return True
            if key in _SEED_TAB_SHORTCUTS:
                self.state.inspector_tab = _SEED_TAB_SHORTCUTS[key]
                self.state.scroll_offset = 0
                self._on_selection_or_tab_changed()
                return True

        if key == "p":
            self._cycle_project_filter()
            return True

        if key == "/":
            self.state.input_mode = "filter"
            self.state.input_buffer = self.state.search_query
            return True

        if key == "R":
            self.state.status_message = "Refreshing workspace data from Control Plane..."
            self.state.error_message = None
            self.dirty = True
            self._enqueue_network_action(self.refresh_all)
            return True

        # Seed-only operator workflow actions
        if key in _SEED_MODAL_KEYS:
            if self.state.active_view != "seeds":
                return True
            mode_name, missing_err = _SEED_MODAL_KEYS[key]
            if self.state.selected_seed is None:
                self.state.error_message = missing_err
                return True
            self.state.input_mode = mode_name
            self.state.input_buffer = ""
            self.state.error_message = None
            return True

        if key == "n":
            self.start_new_seed_flow()
            return True

        if key == "K":
            self.state.input_mode = "ask_coordinator"
            self.state.input_buffer = ""
            self.state.error_message = None
            return True

        if key == "r":
            if self.state.active_view == "routines":
                self._action_trigger_routine()
            elif self.state.active_view == "seeds":
                self._action_retry_seed()
            return True

        if key == "e" and self.state.active_view == "routines":
            self._action_toggle_routine()
            return True

        if key == "z":
            if self.state.coordinator_request_id is not None:
                self._action_cancel_coordinator()
            elif self.state.active_view == "routines":
                self._action_cancel_routine_run()
            elif self.state.active_view in {"seeds", "runs"}:
                self._action_cancel_run()
            return True

        return True

    def _apply_selected_index(self, new_idx: int, count: int) -> None:
        self.state.selected_index = new_idx
        max_rows = max(5, self.state.terminal_height - 16)
        start_idx, _ = compute_list_viewport(count, new_idx, max_rows=max_rows)
        self.state.list_scroll_offsets[self.state.active_view] = start_idx
        self.state.scroll_offset = 0
        self.state.diff_file_index = 0
        self._on_selection_or_tab_changed()

    def _max_inspector_scroll_offset(self) -> int:
        """Compute upper bound for scroll_offset in the active inspector pane."""
        if self.state.active_view == "routines":
            sel_rtn = self.state.selected_routine
            if sel_rtn is None:
                return 0
            display_runs: Sequence[Any] = (
                self.state.routine_runs
                if self.state.routine_runs
                else list(reversed(sel_rtn.recent_runs))
            )
            _, report_run, _ = select_routine_report_run(display_runs)
            if report_run is None:
                return 0
            raw_md = getattr(report_run, "summary_markdown", None) or ""
            lines = sanitize_terminal(raw_md).splitlines()
            return max(0, len(lines) - 1)

        if self.state.active_view != "seeds":
            return 0

        tab = self.state.inspector_tab
        if tab == "overview":
            seed = self.state.selected_seed
            if seed is None:
                return 0
            lines = build_overview_markdown(seed).splitlines()
            return max(0, len(lines) - 1)

        if tab == "tasks":
            return max(0, len(self.state.seed_tasks) - 1)

        if tab == "logs":
            log_text = sanitize_terminal(
                self.state.active_run_log or "No run log output available."
            )
            return max(0, len(log_text.splitlines()) - 1)

        if tab == "diff":
            changes = self.state.seed_changes
            if changes is None or not changes.files:
                return 0
            idx = self.state.diff_file_index
            if idx <= 0 or idx > len(changes.files):
                total_lines = 0
                for f in changes.files:
                    patch_lines = (
                        sanitize_terminal(f.patch).splitlines() if f.patch else ["@@"]
                    )
                    total_lines += 2 + len(patch_lines)
            else:
                chosen = changes.files[idx - 1]
                patch_lines = (
                    sanitize_terminal(chosen.patch).splitlines()
                    if chosen.patch
                    else ["@@"]
                )
                total_lines = max(1, len(patch_lines))
            return max(0, total_lines - 1)

        if tab == "timeline":
            visible_comments = [c for c in self.state.seed_comments if not c.deleted_at]
            total_items = len(self.state.seed_approvals) + len(visible_comments)
            return max(0, total_items - 1)

        return 0

    def _scroll_inspector(self, delta: int) -> None:
        upper = self._max_inspector_scroll_offset()
        self.state.scroll_offset = max(0, min(upper, self.state.scroll_offset + delta))

    def _handle_diff_file_picker_key(self, key: str) -> None:
        changes = self.state.seed_changes
        files = changes.files if changes and changes.files else []
        total_choices = len(files) + 1
        if key == "0" or total_choices <= 1:
            self.state.diff_file_index = 0
            self.state.scroll_offset = 0
            self.state.status_message = "Diff: showing all changed files."
            return
        if key in {"f", "RIGHT", ">"}:
            self.state.diff_file_index = (self.state.diff_file_index + 1) % total_choices
        elif key in {"F", "LEFT", "<"}:
            self.state.diff_file_index = (self.state.diff_file_index - 1) % total_choices
        self.state.scroll_offset = 0
        if self.state.diff_file_index == 0:
            self.state.status_message = f"Diff: showing all {len(files)} changed files."
        else:
            f = files[self.state.diff_file_index - 1]
            self.state.status_message = (
                f"Diff ({self.state.diff_file_index}/{len(files)}): {f.path}"
            )

    def _cycle_project_filter(self) -> None:
        slugs = [p.slug for p in self.state.projects]
        if not slugs:
            self.state.project_filter = None
        elif self.state.project_filter is None:
            self.state.project_filter = slugs[0]
        else:
            try:
                cur_idx = slugs.index(self.state.project_filter)
                if cur_idx + 1 < len(slugs):
                    self.state.project_filter = slugs[cur_idx + 1]
                else:
                    self.state.project_filter = None
            except ValueError:
                self.state.project_filter = None
        self._clamp_selection()
        self._on_selection_or_tab_changed()
        label = self.state.project_filter or "all projects"
        self.state.status_message = f"Project filter: {label}"

    def _handle_mouse_token(self, token: str) -> bool:
        """Handle MOUSE_CLICK:col:row, MOUSE_WHEEL_UP:col:row, MOUSE_WHEEL_DOWN:col:row."""
        parts = token.split(":")
        if len(parts) != 3:
            return True
        kind = parts[0]
        try:
            col = int(parts[1])
            row = int(parts[2])
        except ValueError:
            return True

        width = max(80, self.state.terminal_width)
        height = max(24, self.state.terminal_height)
        split_col = (
            (width * 5) // 12
            if self.state.active_view in {"seeds", "projects", "routines"}
            else width // 2
        )

        if kind == "MOUSE_WHEEL_UP":
            if self.state.show_help:
                return True
            if self.state.input_mode in {"new_seed_project", "new_seed_autonomy"}:
                self._handle_input_mode_key("UP")
            elif col < split_col:
                self._handle_key_unlocked("UP")
            else:
                self._scroll_inspector(-3)
            return True

        if kind == "MOUSE_WHEEL_DOWN":
            if self.state.show_help:
                return True
            if self.state.input_mode in {"new_seed_project", "new_seed_autonomy"}:
                self._handle_input_mode_key("DOWN")
            elif col < split_col:
                self._handle_key_unlocked("DOWN")
            else:
                self._scroll_inspector(3)
            return True

        if kind != "MOUSE_CLICK":
            return True

        if self.state.show_help:
            self.state.show_help = False
            return True

        # Header Row 2: Project filter click
        if row == 2 and 35 <= col <= 65:
            self._cycle_project_filter()
            return True

        # Header Row 3: View navigation tabs
        if row in {3, 4}:
            if col < 18:
                return self._handle_key_unlocked("1")
            if col < 35:
                return self._handle_key_unlocked("2")
            if col < 60:
                return self._handle_key_unlocked("3")
            if col < 85:
                return self._handle_key_unlocked("4")
            if col < 112:
                return self._handle_key_unlocked("5")

        # Interactive New Seed Wizard click handling in body pane
        if self.state.input_mode == "new_seed_project":
            clicked_idx = row - 10
            if 0 <= clicked_idx < len(self.state.projects):
                self.state.new_seed_project_idx = clicked_idx
                self.state.new_seed_project_id = self.state.projects[clicked_idx].id
                return self._handle_input_mode_key("Enter")
            return True

        if self.state.input_mode == "new_seed_autonomy":
            clicked_idx = row - 10
            if 0 <= clicked_idx < len(AUTONOMY_CHOICES):
                self.state.new_seed_autonomy_idx = clicked_idx
                self.state.new_seed_autonomy = AUTONOMY_CHOICES[clicked_idx][0]
                return self._handle_input_mode_key("Enter")
            return True

        # Footer Bar Clicks (bottom 3 rows)
        if row >= height - 3 and self.state.input_mode is None:
            for c_start, c_end, act_key in compute_footer_hitboxes(self.state.active_view):
                if c_start <= col < c_end:
                    return self._handle_key_unlocked(act_key)
            return True

        # Main Body Area (rows 5 .. height - 4)
        if 5 <= row < height - 3:
            if col < split_col:
                count = self._current_view_len()
                max_rows = max(5, self.state.terminal_height - 16)
                default_offset, _ = compute_list_viewport(
                    count, self.state.selected_index, max_rows=max_rows
                )
                offset = self.state.list_scroll_offsets.get(
                    self.state.active_view, default_offset
                )
                row_idx = offset + (row - 8)
                if 0 <= row_idx < count and row_idx != self.state.selected_index:
                    self._apply_selected_index(row_idx, count)
                return True

            if self.state.active_view == "seeds" and row in {8, 9, 10}:
                rel_col = col - split_col
                if rel_col < 22:
                    self.state.inspector_tab = "overview"
                elif rel_col < 38:
                    self.state.inspector_tab = "tasks"
                elif rel_col < 54:
                    self.state.inspector_tab = "logs"
                elif rel_col < 69:
                    self.state.inspector_tab = "diff"
                else:
                    self.state.inspector_tab = "timeline"
                self.state.scroll_offset = 0
                self._on_selection_or_tab_changed()
                return True

            if (
                self.state.active_view == "seeds"
                and self.state.inspector_tab == "diff"
                and self.state.seed_changes is not None
                and self.state.seed_changes.files
            ):
                files = self.state.seed_changes.files
                clicked_choice = row - 14
                if 0 <= clicked_choice <= min(len(files), 6):
                    self.state.diff_file_index = clicked_choice
                    self.state.scroll_offset = 0
                    return True
            return True

        return True

    def _handle_input_mode_key(self, key: str) -> bool:
        mode = self.state.input_mode

        if key in {"Escape", "esc", "ESC", "\x1b"}:
            self.state.input_mode = None
            self.state.input_buffer = ""
            self.state.status_message = "Cancelled."
            return True

        if mode == "new_seed_project":
            proj_count = len(self.state.projects)
            if proj_count == 0:
                self.state.input_mode = None
                return True
            if key in {"j", "DOWN"}:
                self.state.new_seed_project_idx = (
                    self.state.new_seed_project_idx + 1
                ) % proj_count
                self.state.new_seed_project_id = self.state.projects[
                    self.state.new_seed_project_idx
                ].id
                return True
            if key in {"k", "UP"}:
                self.state.new_seed_project_idx = (
                    self.state.new_seed_project_idx - 1
                ) % proj_count
                self.state.new_seed_project_id = self.state.projects[
                    self.state.new_seed_project_idx
                ].id
                return True
            if key == "HOME":
                self.state.new_seed_project_idx = 0
                self.state.new_seed_project_id = self.state.projects[0].id
                return True
            if key == "END":
                self.state.new_seed_project_idx = proj_count - 1
                self.state.new_seed_project_id = self.state.projects[proj_count - 1].id
                return True
            if len(key) == 1 and key.isdigit() and key != "0":
                idx = int(key) - 1
                if 0 <= idx < proj_count:
                    self.state.new_seed_project_idx = idx
                    self.state.new_seed_project_id = self.state.projects[idx].id
                    key = "Enter"
                else:
                    return True
            if key in {"Enter", "\r", "\n"}:
                chosen = self.state.projects[self.state.new_seed_project_idx]
                self.state.new_seed_project_id = chosen.id
                self.state.input_mode = "new_seed_autonomy"
                self.state.status_message = (
                    f"Project '{chosen.slug}' selected · Step 2/3: Choose autonomy mode."
                )
            return True

        if mode == "new_seed_autonomy":
            mode_count = len(AUTONOMY_CHOICES)
            if key in {"j", "DOWN"}:
                self.state.new_seed_autonomy_idx = (
                    self.state.new_seed_autonomy_idx + 1
                ) % mode_count
                self.state.new_seed_autonomy = AUTONOMY_CHOICES[
                    self.state.new_seed_autonomy_idx
                ][0]
                return True
            if key in {"k", "UP"}:
                self.state.new_seed_autonomy_idx = (
                    self.state.new_seed_autonomy_idx - 1
                ) % mode_count
                self.state.new_seed_autonomy = AUTONOMY_CHOICES[
                    self.state.new_seed_autonomy_idx
                ][0]
                return True
            if key == "HOME":
                self.state.new_seed_autonomy_idx = 0
                self.state.new_seed_autonomy = AUTONOMY_CHOICES[0][0]
                return True
            if key == "END":
                self.state.new_seed_autonomy_idx = mode_count - 1
                self.state.new_seed_autonomy = AUTONOMY_CHOICES[mode_count - 1][0]
                return True
            if key in {"1", "2", "3"}:
                idx = int(key) - 1
                self.state.new_seed_autonomy_idx = idx
                self.state.new_seed_autonomy = AUTONOMY_CHOICES[idx][0]
                key = "Enter"
            if key in {"Enter", "\r", "\n"}:
                self.state.new_seed_autonomy = AUTONOMY_CHOICES[
                    self.state.new_seed_autonomy_idx
                ][0]
                self.state.input_mode = "new_seed_prompt"
                self.state.input_buffer = ""
                self.state.status_message = (
                    f"Autonomy '{self.state.new_seed_autonomy}' selected · "
                    "Enter quick prompt / seed requirement."
                )
            return True

        if key in {"Enter", "ENTER", "\r", "\n"}:
            text = self.state.input_buffer.strip()
            self.state.input_mode = None
            self.state.input_buffer = ""
            self._submit_input(mode or "", text)
            return True

        if key in {"Backspace", "BACKSPACE", "\x08", "\x7f"}:
            self.state.input_buffer = self.state.input_buffer[:-1]
            return True

        if key in {"DELETE", "HOME", "END", "SHIFT_TAB"}:
            return True

        if key not in _SPECIAL_KEY_TOKENS and not key.startswith(("MOUSE_", "MOUSE:")):
            if len(key) == 1 and key.isprintable():
                self.state.input_buffer += key
            elif len(key) > 1:
                printable_chars = "".join(
                    ch for ch in key if ch.isprintable() and ch not in {"\r", "\n", "\x1b"}
                )
                if printable_chars:
                    self.state.input_buffer += printable_chars
        return True
