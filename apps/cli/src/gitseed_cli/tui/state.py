from __future__ import annotations

import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor

from gitseed_common.schemas import ProjectResponse, RoutineRunResponse

from gitseed_cli.client import CLIError, GitSeedClient
from gitseed_cli.tui.actions import TUIActionsMixin
from gitseed_cli.tui.input import TUIInputMixin
from gitseed_cli.tui.models import (
    AUTONOMY_CHOICES,
    INSPECTOR_TABS,
    VIEWS,
    ProjectDetailCache,
    SeedDetailCache,
    TUIState,
    _seed_fingerprint,
    compute_list_viewport,
)


class TUIController(TUIInputMixin, TUIActionsMixin):
    """State controller with instant in-memory switching, caching, and non-blocking prefetch."""

    def __init__(
        self,
        client: GitSeedClient,
        *,
        initial_project: str | None = None,
        initial_view: str = "seeds",
        async_mode: bool = False,
        debounce_seconds: float = 0.035,
    ) -> None:
        self.client = client
        self.async_mode = async_mode
        self.dirty = False
        self.lock = threading.RLock()
        self._debounce_seconds = max(0.0, debounce_seconds)
        self._seed_cache: dict[str, SeedDetailCache] = {}
        self._project_cache: dict[str, ProjectDetailCache] = {}
        self._run_logs_cache: dict[str, str] = {}
        self._routine_runs_cache: dict[str, list[RoutineRunResponse]] = {}
        self._refresh_in_flight = False

        self._detail_cond = threading.Condition()
        self._detail_request_seq = 0
        self._latest_requested_seed_id: str | None = None
        self._pending_detail_request: (
            tuple[int, str | None, str | None, bool, str | None, str | None, float] | None
        ) = None
        self._detail_worker: threading.Thread | None = None
        self._deferred_sync_actions: list[Callable[[], None]] = []
        self._pending_bg_actions: list[Callable[[], None]] = []
        self._action_threads: list[threading.Thread] = []
        self._closed = False

        view = initial_view if initial_view in VIEWS else "seeds"
        self.state = TUIState(
            api_url=client.base_url,
            active_view=view,
            project_filter=initial_project,
        )

    def close(self) -> None:
        """Stop background detail worker cleanly on TUI shutdown."""
        with self._detail_cond:
            self._closed = True
            self._pending_detail_request = None
            self._detail_cond.notify_all()

    def invalidate_cache(
        self,
        seed_id: str | None = None,
        *,
        force_changes: bool = True,
    ) -> None:
        """Mark cached details for revalidation without clearing in-memory stale data."""
        with self.lock:
            if seed_id:
                entry = self._seed_cache.get(seed_id)
                if entry is not None:
                    entry.meta_loaded = False
                    if force_changes:
                        entry.changes_loaded = False
                for r in self.state.runs:
                    if r.seed_id == seed_id:
                        self._run_logs_cache.pop(r.id, None)
                        self.state.run_logs.pop(r.id, None)
            else:
                for entry in self._seed_cache.values():
                    entry.meta_loaded = False
                    if force_changes:
                        entry.changes_loaded = False
                for p_entry in self._project_cache.values():
                    p_entry.loaded = False
                self._run_logs_cache.clear()
                self.state.run_logs.clear()
                self._routine_runs_cache.clear()

    def _clamp_selection(self) -> None:
        counts = {
            "seeds": len(self.state.filtered_seeds),
            "projects": len(self.state.filtered_projects),
            "runs": len(self.state.filtered_runs),
            "backends": len(self.state.filtered_backends),
            "routines": len(self.state.filtered_routines),
        }
        max_rows = max(5, self.state.terminal_height - 16)
        for view, count in counts.items():
            cur = self.state.selected_indices.get(view, 0)
            if count <= 0:
                self.state.selected_indices[view] = 0
            elif cur >= count:
                self.state.selected_indices[view] = count - 1
            elif cur < 0:
                self.state.selected_indices[view] = 0
            start_idx, _ = compute_list_viewport(
                count, self.state.selected_indices[view], max_rows=max_rows
            )
            self.state.list_scroll_offsets[view] = start_idx

    def refresh_data(
        self,
        *,
        invalidate: bool = True,
        force_changes: bool = True,
    ) -> None:
        """Fetch latest list data and selected resource details from GitSeedClient."""
        try:
            if invalidate:
                self.invalidate_cache(force_changes=force_changes)

            with ThreadPoolExecutor(max_workers=6) as pool:
                f_proj = pool.submit(self.client.list_projects, include_archived=False)
                f_seeds = pool.submit(self.client.list_seeds, limit=100)
                f_runs = pool.submit(self.client.list_runs, limit=50)
                f_agents = pool.submit(self.client.list_agents, include_archived=False)
                f_backends = pool.submit(self.client.list_backends)
                f_routines = pool.submit(self.client.list_routines, include_archived=False)

                projects = f_proj.result()
                seeds = f_seeds.result()
                runs = f_runs.result()
                agents = f_agents.result()
                try:
                    backends = f_backends.result()
                except Exception:
                    backends = []
                try:
                    routines = f_routines.result()
                except Exception:
                    routines = []

            with self.lock:
                self.state.projects = projects
                self.state.seeds = seeds
                self.state.runs = runs
                self.state.agents = agents
                self.state.backends = backends
                self.state.routines = routines
                self._clamp_selection()
                self._sync_in_memory_selection()
                seed_obj = self.state.selected_seed
                seed_id = seed_obj.id if seed_obj else None
                target_proj_id = self._target_project_id()
                include_changes = self.state.inspector_tab == "diff"
                rtn_obj = self.state.selected_routine
                routine_id = (
                    rtn_obj.id
                    if self.state.active_view == "routines" and rtn_obj is not None
                    else None
                )
                extra_run_id = self._unfetched_selected_run_log_id()

            self._fetch_details_for(
                seed_id,
                target_proj_id,
                include_changes=include_changes,
                routine_id=routine_id,
                extra_run_id=extra_run_id,
            )
            with self.lock:
                self.state.last_refresh_ok = True
                self.state.detail_loading = False
                self.state.error_message = None
                self.dirty = True
        except CLIError as exc:
            with self.lock:
                self.state.last_refresh_ok = False
                self.state.detail_loading = False
                self.state.error_message = exc.message
                self.dirty = True
        except Exception as exc:
            with self.lock:
                self.state.last_refresh_ok = False
                self.state.detail_loading = False
                self.state.error_message = str(exc)
                self.dirty = True

    def trigger_background_refresh(self) -> None:
        """Run periodic full refresh on a background daemon thread so UI never blocks."""
        if self._refresh_in_flight:
            return
        self._refresh_in_flight = True

        def _worker() -> None:
            try:
                self.refresh_data(invalidate=True, force_changes=False)
            finally:
                self._refresh_in_flight = False

        threading.Thread(target=_worker, daemon=True).start()

    def _unfetched_run_log_id(self, seed_id: str) -> str | None:
        """Return latest run ID for seed_id if live logs have not yet been fetched."""
        seed_runs = [r for r in self.state.runs if r.seed_id == seed_id]
        if not seed_runs:
            return None
        latest_run = seed_runs[0]
        log_tail = (latest_run.output or {}).get("log_tail")
        if isinstance(log_tail, str) and log_tail.strip():
            return None
        if latest_run.error:
            return None
        if latest_run.id in self._run_logs_cache:
            return None
        return latest_run.id

    def _unfetched_selected_run_log_id(self) -> str | None:
        """Return selected run ID in Runs view if its live container log hasn't been cached."""
        if self.state.active_view != "runs":
            return None
        sel_run = self.state.selected_run
        if sel_run is None:
            return None
        log_tail = (sel_run.output or {}).get("log_tail")
        if isinstance(log_tail, str) and log_tail.strip():
            return None
        if sel_run.id in self._run_logs_cache:
            return None
        return sel_run.id

    def _sync_in_memory_selection(self) -> None:
        """Instantly update selected seed log and cached details in 0ms without network I/O."""
        with self.lock:
            self.state.run_logs = dict(self._run_logs_cache)
            sel_rtn = self.state.selected_routine
            self.state.routine_runs = (
                self._routine_runs_cache.get(sel_rtn.id, []) if sel_rtn is not None else []
            )

            seed = self.state.selected_seed
            if seed is None:
                self.state.selected_seed_id = None
                self.state.seed_tasks = []
                self.state.seed_comments = []
                self.state.seed_approvals = []
                self.state.seed_changes = None
                self.state.active_run_log = ""
                self.state.detail_loading = False
                return

            self.state.selected_seed_id = seed.id

            seed_runs = [r for r in self.state.runs if r.seed_id == seed.id]
            if seed_runs:
                latest_run = seed_runs[0]
                log_tail = (latest_run.output or {}).get("log_tail")
                cached_live_log = self._run_logs_cache.get(latest_run.id, "")
                if isinstance(log_tail, str) and log_tail.strip():
                    self.state.active_run_log = log_tail
                elif latest_run.error:
                    self.state.active_run_log = f"ERROR: {latest_run.error}"
                elif cached_live_log:
                    self.state.active_run_log = cached_live_log
                else:
                    self.state.active_run_log = (
                        f"Run {latest_run.id} ({latest_run.stage}) · status: {latest_run.status}"
                    )
            else:
                self.state.active_run_log = "No stage runs recorded for this seed yet."

            cached = self._seed_cache.get(seed.id)
            if cached is not None:
                current_fp = _seed_fingerprint(seed)
                if (
                    cached.changes_loaded
                    and cached.changes_fingerprint is not None
                    and cached.changes_fingerprint != current_fp
                ):
                    cached.changes_loaded = False

            if cached and cached.has_ever_loaded_meta:
                self.state.seed_tasks = cached.tasks
                self.state.seed_comments = cached.comments
                self.state.seed_approvals = cached.approvals
                self.state.seed_changes = cached.changes
                self.state.detail_loading = (
                    self.state.inspector_tab == "diff"
                    and cached.changes is None
                    and not cached.changes_loaded
                )
            else:
                self.state.seed_tasks = []
                self.state.seed_comments = []
                self.state.seed_approvals = []
                self.state.seed_changes = None
                self.state.detail_loading = self.state.active_view == "seeds"

    def _ensure_detail_worker_started_locked(self) -> None:
        if self._detail_worker is not None and self._detail_worker.is_alive():
            return
        self._detail_worker = threading.Thread(
            target=self._detail_worker_loop,
            name="gitseed-tui-detail-worker",
            daemon=True,
        )
        self._detail_worker.start()

    def _detail_worker_loop(self) -> None:
        while True:
            with self._detail_cond:
                while not self._closed and self._pending_detail_request is None:
                    self._detail_cond.wait()
                if self._closed:
                    return
                assert self._pending_detail_request is not None
                seq, seed_id, proj_id, include_changes, routine_id, extra_run_id, due_at = (
                    self._pending_detail_request
                )
                remaining = due_at - time.monotonic()
                if remaining > 0:
                    self._detail_cond.wait(timeout=remaining)
                    continue
                self._pending_detail_request = None

            try:
                self._fetch_details_for(
                    seed_id,
                    proj_id,
                    include_changes=include_changes,
                    request_seq=seq,
                    routine_id=routine_id,
                    extra_run_id=extra_run_id,
                )
            except Exception as exc:
                with self.lock:
                    self.state.detail_loading = False
                    self.state.error_message = str(exc)
                    self.dirty = True
            else:
                with self.lock:
                    self.dirty = True

    def _enqueue_debounced_detail_fetch(
        self,
        seed_id: str | None,
        proj_id: str | None,
        *,
        include_changes: bool,
        routine_id: str | None = None,
        extra_run_id: str | None = None,
    ) -> None:
        with self._detail_cond:
            if self._closed:
                return
            self._detail_request_seq += 1
            self._latest_requested_seed_id = seed_id
            due_at = time.monotonic() + self._debounce_seconds
            self._pending_detail_request = (
                self._detail_request_seq,
                seed_id,
                proj_id,
                include_changes,
                routine_id,
                extra_run_id,
                due_at,
            )
            self._ensure_detail_worker_started_locked()
            self._detail_cond.notify()

    def _on_selection_or_tab_changed(self) -> None:
        """Update in-memory selection state immediately, then fetch uncached details."""
        with self.lock:
            self._sync_in_memory_selection()
            need_changes = (
                self.state.active_view == "seeds" and self.state.inspector_tab == "diff"
            )

            seed = self.state.selected_seed if self.state.active_view == "seeds" else None
            target_proj_id = self._target_project_id()
            seed_cached = self._seed_cache.get(seed.id) if seed else None
            proj_cached = self._project_cache.get(target_proj_id) if target_proj_id else None
            need_run_log = seed is not None and self._unfetched_run_log_id(seed.id) is not None
            extra_run_id = self._unfetched_selected_run_log_id()
            sel_rtn = self.state.selected_routine
            expected_rtn_id = (
                sel_rtn.id
                if self.state.active_view == "routines"
                and sel_rtn is not None
                and sel_rtn.id not in self._routine_runs_cache
                else None
            )

            needs_seed_fetch = seed is not None and (
                seed_cached is None
                or not seed_cached.meta_loaded
                or (need_changes and not seed_cached.changes_loaded)
                or need_run_log
            )
            needs_proj_fetch = target_proj_id is not None and (
                proj_cached is None or not proj_cached.loaded
            )

            if (
                not needs_seed_fetch
                and not needs_proj_fetch
                and expected_rtn_id is None
                and extra_run_id is None
            ):
                if proj_cached is not None:
                    self.state.policies = proj_cached.policies
                    self.state.sandboxes = proj_cached.sandboxes
                self.state.detail_loading = False
                return

            expected_seed_id = seed.id if seed else None
            expected_proj_id = target_proj_id

        if not self.async_mode:
            with self.lock:
                self._deferred_sync_actions.append(
                    lambda: self._fetch_details_for(
                        expected_seed_id,
                        expected_proj_id,
                        include_changes=need_changes,
                        routine_id=expected_rtn_id,
                        extra_run_id=extra_run_id,
                    )
                )
            return

        self._enqueue_debounced_detail_fetch(
            expected_seed_id,
            expected_proj_id,
            include_changes=need_changes,
            routine_id=expected_rtn_id,
            extra_run_id=extra_run_id,
        )

    def _target_project_id(self) -> str | None:
        if self.state.active_view == "projects" and self.state.selected_project:
            return self.state.selected_project.id
        if self.state.active_view == "runs" and self.state.selected_run is not None:
            run_seed = next(
                (s for s in self.state.seeds if s.id == self.state.selected_run.seed_id),
                None,
            )
            if run_seed is not None:
                return run_seed.project_id
        if (
            self.state.active_view == "routines"
            and self.state.selected_routine is not None
            and self.state.selected_routine.project_id
        ):
            return self.state.selected_routine.project_id
        seed = self.state.selected_seed
        if seed is not None:
            return seed.project_id
        if self.state.project_filter:
            resolved = self._resolve_project_by_ref(self.state.project_filter)
            return resolved.id if resolved else self.state.project_filter
        if self.state.projects:
            return self.state.projects[0].id
        return None

    def _fetch_details_for(
        self,
        seed_id: str | None,
        target_proj_id: str | None,
        *,
        include_changes: bool = False,
        request_seq: int | None = None,
        routine_id: str | None = None,
        extra_run_id: str | None = None,
    ) -> None:
        try:
            if routine_id is not None:
                try:
                    fetched_rruns = self.client.list_routine_runs(routine_id, limit=10)
                except Exception:
                    fetched_rruns = []
                with self.lock:
                    self._routine_runs_cache[routine_id] = fetched_rruns
                    sel_rtn = self.state.selected_routine
                    if sel_rtn is not None and sel_rtn.id == routine_id:
                        self.state.routine_runs = fetched_rruns

            if extra_run_id is not None:
                try:
                    extra_resp = self.client.get_run_logs(extra_run_id, tail=200)
                    extra_text = (
                        extra_resp.log_tail
                        if isinstance(extra_resp.log_tail, str) and extra_resp.log_tail.strip()
                        else ""
                    )
                except Exception:
                    extra_text = ""
                with self.lock:
                    self._run_logs_cache[extra_run_id] = extra_text
                    self.state.run_logs[extra_run_id] = extra_text

            if seed_id is not None:
                with self.lock:
                    existing = self._seed_cache.get(seed_id)
                    meta_loaded = existing.meta_loaded if existing else False
                    changes_loaded = existing.changes_loaded if existing else False
                    has_ever_loaded = existing.has_ever_loaded_meta if existing else False
                    prev_tasks = list(existing.tasks) if existing else []
                    prev_comments = list(existing.comments) if existing else []
                    prev_approvals = list(existing.approvals) if existing else []
                    prev_changes = existing.changes if existing else None
                    prev_fp = existing.changes_fingerprint if existing else None
                    seed_obj = next((s for s in self.state.seeds if s.id == seed_id), None)
                    run_log_id = self._unfetched_run_log_id(seed_id)

                fetched_tasks = prev_tasks
                fetched_comments = prev_comments
                fetched_approvals = prev_approvals
                fetched_changes = prev_changes
                fetched_fp = prev_fp
                did_load_changes = changes_loaded
                fetched_log_text: str | None = None

                with ThreadPoolExecutor(max_workers=5) as pool:
                    f_tasks = (
                        pool.submit(self.client.list_seed_tasks, seed_id)
                        if not meta_loaded
                        else None
                    )
                    f_comments = (
                        pool.submit(self.client.list_seed_comments, seed_id)
                        if not meta_loaded
                        else None
                    )
                    f_approvals = (
                        pool.submit(self.client.list_seed_approvals, seed_id)
                        if not meta_loaded
                        else None
                    )
                    f_changes = (
                        pool.submit(self.client.get_seed_changes, seed_id)
                        if (include_changes and not changes_loaded)
                        else None
                    )
                    f_run_log = (
                        pool.submit(self.client.get_run_logs, run_log_id, tail=200)
                        if run_log_id is not None
                        else None
                    )

                    if f_tasks is not None:
                        try:
                            fetched_tasks = f_tasks.result()
                        except Exception:
                            if not has_ever_loaded:
                                fetched_tasks = []
                    if f_comments is not None:
                        try:
                            fetched_comments = f_comments.result()
                        except Exception:
                            if not has_ever_loaded:
                                fetched_comments = []
                    if f_approvals is not None:
                        try:
                            fetched_approvals = f_approvals.result()
                        except Exception:
                            if not has_ever_loaded:
                                fetched_approvals = []
                    if f_changes is not None:
                        try:
                            fetched_changes = f_changes.result()
                        except Exception:
                            if fetched_changes is None:
                                fetched_changes = None
                        did_load_changes = True
                        if seed_obj is not None:
                            fetched_fp = _seed_fingerprint(seed_obj)
                    if f_run_log is not None:
                        try:
                            log_resp = f_run_log.result()
                            if (
                                isinstance(log_resp.log_tail, str)
                                and log_resp.log_tail.strip()
                            ):
                                fetched_log_text = log_resp.log_tail
                            else:
                                fetched_log_text = ""
                        except Exception:
                            fetched_log_text = ""

                with self.lock:
                    entry = self._seed_cache.get(seed_id) or SeedDetailCache()
                    entry.tasks = fetched_tasks
                    entry.comments = fetched_comments
                    entry.approvals = fetched_approvals
                    if did_load_changes:
                        entry.changes = fetched_changes
                        entry.changes_loaded = True
                        entry.changes_fingerprint = fetched_fp
                    entry.meta_loaded = True
                    entry.has_ever_loaded_meta = True
                    self._seed_cache[seed_id] = entry

                    if run_log_id is not None and fetched_log_text is not None:
                        self._run_logs_cache[run_log_id] = fetched_log_text
                        self.state.run_logs[run_log_id] = fetched_log_text

                    is_stale_seq = False
                    if request_seq is not None:
                        with self._detail_cond:
                            is_stale_seq = (
                                request_seq != self._detail_request_seq
                                or self._latest_requested_seed_id != seed_id
                            )

                    if not is_stale_seq and self.state.selected_seed_id == seed_id:
                        self.state.seed_tasks = entry.tasks
                        self.state.seed_comments = entry.comments
                        self.state.seed_approvals = entry.approvals
                        self.state.seed_changes = entry.changes
                        if (
                            run_log_id is not None
                            and fetched_log_text
                            and any(
                                r.id == run_log_id and r.seed_id == seed_id
                                for r in self.state.runs[:1]
                                + [r for r in self.state.runs if r.seed_id == seed_id][:1]
                            )
                        ):
                            self.state.active_run_log = fetched_log_text
                        if (
                            entry.changes is not None
                            and entry.changes.files
                            and self.state.diff_file_index > len(entry.changes.files)
                        ):
                            self.state.diff_file_index = 0
                        self.state.detail_loading = False

            if target_proj_id:
                with self.lock:
                    p_cached = self._project_cache.get(target_proj_id)
                    proj_already_loaded = p_cached is not None and p_cached.loaded

                if not proj_already_loaded:
                    p_entry = ProjectDetailCache()
                    with ThreadPoolExecutor(max_workers=2) as pool:
                        f_pol = pool.submit(self.client.list_project_policies, target_proj_id)
                        f_sbx = pool.submit(
                            self.client.list_sandboxes, target_proj_id, limit=10
                        )
                        try:
                            p_entry.policies = f_pol.result()
                        except Exception:
                            try:
                                p_entry.policies = self.client.list_org_policies()
                            except Exception:
                                p_entry.policies = []
                        try:
                            p_entry.sandboxes = f_sbx.result()
                        except Exception:
                            p_entry.sandboxes = []
                    p_entry.loaded = True
                    with self.lock:
                        self._project_cache[target_proj_id] = p_entry

                with self.lock:
                    p_final = self._project_cache.get(target_proj_id)
                    if p_final is not None and self._target_project_id() == target_proj_id:
                        self.state.policies = p_final.policies
                        self.state.sandboxes = p_final.sandboxes
            else:
                try:
                    org_pols = self.client.list_org_policies()
                except Exception:
                    org_pols = []
                with self.lock:
                    if self._target_project_id() is None:
                        self.state.policies = org_pols
        finally:
            with self.lock:
                if seed_id is None or self.state.selected_seed_id == seed_id:
                    self.state.detail_loading = False

    def _current_view_len(self) -> int:
        if self.state.active_view == "seeds":
            return len(self.state.filtered_seeds)
        if self.state.active_view == "projects":
            return len(self.state.filtered_projects)
        if self.state.active_view == "runs":
            return len(self.state.filtered_runs)
        if self.state.active_view == "backends":
            return len(self.state.filtered_backends)
        if self.state.active_view == "routines":
            return len(self.state.filtered_routines)
        return 0

    def _resolve_project_by_ref(self, ref: str | None) -> ProjectResponse | None:
        if not ref:
            return None
        target = ref.strip().lower()
        for p in self.state.projects:
            if p.id.lower() == target or p.slug.lower() == target:
                return p
        return None

    def _flush_deferred_sync_actions(self) -> None:
        """Execute queued synchronous detail fetches outside self.lock."""
        while True:
            with self.lock:
                if not self._deferred_sync_actions:
                    return
                actions = list(self._deferred_sync_actions)
                self._deferred_sync_actions.clear()
            for fn in actions:
                fn()

    def _enqueue_network_action(self, fn: Callable[[], None]) -> None:
        with self.lock:
            self._pending_bg_actions.append(fn)

    def _dispatch_pending_network_actions(self) -> None:
        with self.lock:
            if not self._pending_bg_actions:
                return
            actions = list(self._pending_bg_actions)
            self._pending_bg_actions.clear()
            run_in_bg = self.async_mode

        for fn in actions:
            def _run_action(callback: Callable[[], None] = fn) -> None:
                try:
                    callback()
                finally:
                    self._flush_deferred_sync_actions()
                    with self.lock:
                        self.dirty = True

            if run_in_bg:
                worker = threading.Thread(
                    target=_run_action,
                    name="gitseed-tui-action",
                    daemon=True,
                )
                with self.lock:
                    self._action_threads = [t for t in self._action_threads if t.is_alive()]
                    self._action_threads.append(worker)
                worker.start()
            else:
                _run_action()

    def wait_for_actions(self, timeout: float = 2.0) -> None:
        """Wait for in-flight background action threads (useful for async TUI tests)."""
        deadline = time.monotonic() + max(0.0, timeout)
        while True:
            with self.lock:
                alive = [t for t in self._action_threads if t.is_alive()]
                self._action_threads = alive
            if not alive:
                return
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return
            alive[0].join(timeout=min(0.05, remaining))

    def refresh_all(self) -> None:
        """Refresh workspace data outside self.lock and update status message."""
        self.refresh_data(invalidate=True)
        with self.lock:
            if self.state.last_refresh_ok:
                self.state.status_message = "Refreshed workspace data from Control Plane."
            self.dirty = True


__all__ = [
    "AUTONOMY_CHOICES",
    "INSPECTOR_TABS",
    "TUIController",
    "TUIState",
    "VIEWS",
    "compute_list_viewport",
]
