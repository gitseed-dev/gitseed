from __future__ import annotations

import threading
from collections.abc import Callable
from typing import TYPE_CHECKING
from uuid import uuid4

from gitseed_common.enums import (
    ROUTINE_RUN_ACTIVE_STATUSES,
    RUN_ACTIVE_STATUSES,
    ApprovalDecision,
    SeedAutonomy,
    SeedStatus,
)
from gitseed_common.schemas import (
    CreateApprovalRequest,
    CreateRunRequest,
    CreateSeedCommentRequest,
    CreateSeedRequest,
    ProjectResponse,
    TriggerRoutineRunRequest,
    UpdateRoutineRequest,
)

from gitseed_cli.client import CLIError, GitSeedClient
from gitseed_cli.formatting import (
    format_steer_body,
    resolve_stage_agent_handle_from_policies,
)
from gitseed_cli.tui.models import AUTONOMY_CHOICES, TUIState


class TUIActionsMixin:
    """API mutation actions and modal form submission handlers for TUIController."""

    if TYPE_CHECKING:
        client: GitSeedClient
        state: TUIState
        lock: threading.RLock
        dirty: bool

        def refresh_data(
            self, *, invalidate: bool = True, force_changes: bool = True
        ) -> None: ...
        def invalidate_cache(
            self, seed_id: str | None = None, *, force_changes: bool = True
        ) -> None: ...
        def _clamp_selection(self) -> None: ...
        def _on_selection_or_tab_changed(self) -> None: ...
        def _enqueue_network_action(self, fn: Callable[[], None]) -> None: ...
        def _resolve_project_by_ref(self, ref: str | None) -> ProjectResponse | None: ...

    def _run_mutation(
        self,
        mutate_fn: Callable[[], str | None],
        *,
        refresh: bool = True,
        invalidate: bool = True,
        on_success_locked: Callable[[], None] | None = None,
        after_unlock: Callable[[], None] | None = None,
    ) -> None:
        """Execute a network mutation outside self.lock with unified error & refresh handling."""
        try:
            status_msg = mutate_fn()
            if status_msg is None:
                return
            if refresh:
                self.refresh_data(invalidate=invalidate)
            with self.lock:
                if on_success_locked is not None:
                    on_success_locked()
                self.state.status_message = status_msg
                self.dirty = True
            if after_unlock is not None:
                after_unlock()
        except CLIError as exc:
            with self.lock:
                self.state.error_message = exc.message
                self.dirty = True
        except Exception as exc:
            with self.lock:
                self.state.error_message = str(exc)
                self.dirty = True

    def _resolve_stage_agent_handle(
        self,
        project_id: str,
        stage: str,
        *,
        policy_id: str | None = None,
    ) -> str:
        agents_by_id = {ag.id: ag.handle for ag in self.state.agents}
        policies = self.state.policies
        if policy_id and (
            not policies or getattr(policies[0], "policy_id", None) != policy_id
        ):
            try:
                policies = self.client.list_project_policies(
                    project_id, policy_id=policy_id
                )
            except Exception:
                policies = self.state.policies
        return resolve_stage_agent_handle_from_policies(
            policies,
            stage,
            lambda agent_id: agents_by_id.get(agent_id),
        )

    def start_new_seed_flow(self) -> None:
        """Start guided New Seed flow: Project (if unscoped) -> Autonomy -> Quick Prompt."""
        if not self.state.projects:
            self.state.error_message = "No projects exist yet. Create a project first."
            return

        self.state.error_message = None
        self.state.input_buffer = ""
        self.state.new_seed_autonomy_idx = 0
        self.state.new_seed_autonomy = AUTONOMY_CHOICES[0][0]

        scoped_proj = self._resolve_project_by_ref(self.state.project_filter)
        if scoped_proj is not None:
            self.state.new_seed_project_id = scoped_proj.id
            self.state.input_mode = "new_seed_autonomy"
            self.state.status_message = (
                f"New Seed in '{scoped_proj.slug}' · Step 1/2: Choose autonomy mode."
            )
        else:
            default_idx = 0
            default_proj = self._resolve_project_by_ref(self.client.default_project)
            if default_proj is not None:
                for i, p in enumerate(self.state.projects):
                    if p.id == default_proj.id:
                        default_idx = i
                        break
            self.state.new_seed_project_idx = default_idx
            self.state.new_seed_project_id = self.state.projects[default_idx].id
            self.state.input_mode = "new_seed_project"
            self.state.status_message = (
                "New Seed · Step 1/3: Select target project "
                "(↑/↓ or 1-9 or click, Enter to confirm)."
            )

    def _submit_approval(
        self,
        seed_id: str,
        seed_number: int,
        decision: ApprovalDecision,
        comment: str | None,
    ) -> None:
        def _do() -> str:
            approval = self.client.create_seed_approval(
                seed_id,
                CreateApprovalRequest(decision=decision, comment=comment),
            )
            if decision == ApprovalDecision.APPROVED:
                return f"Approved stage {approval.stage} on seed #{seed_number}."
            if decision == ApprovalDecision.CHANGES_REQUESTED:
                return f"Requested changes on stage {approval.stage} for seed #{seed_number}."
            return f"Rejected seed #{seed_number} at stage {approval.stage}."

        self._run_mutation(_do)

    def _submit_seed_comment(
        self,
        seed_id: str,
        seed_number: int,
        body: str,
        *,
        steer_handle: str | None = None,
    ) -> None:
        def _do() -> str:
            self.client.create_seed_comment(seed_id, CreateSeedCommentRequest(body=body))
            self.invalidate_cache(seed_id)
            if steer_handle is not None:
                return f"Sent steering directive to @{steer_handle} on seed #{seed_number}."
            return f"Posted comment on seed #{seed_number}."

        def _set_timeline() -> None:
            self.state.inspector_tab = "timeline"

        self._run_mutation(
            _do,
            refresh=True,
            invalidate=False,
            on_success_locked=_set_timeline,
            after_unlock=self._on_selection_or_tab_changed,
        )

    def _submit_create_seed(
        self,
        proj_id: str,
        title: str,
        description: str,
        autonomy: SeedAutonomy,
    ) -> None:
        created_holder: list[str] = []
        selected_changed = [False]

        def _do() -> str:
            created = self.client.create_seed(
                CreateSeedRequest(
                    project_id=proj_id,
                    title=title,
                    description=description,
                    autonomy=autonomy,
                )
            )
            created_holder.append(created.id)
            self.refresh_data(invalidate=True)
            with self.lock:
                for idx, s in enumerate(self.state.filtered_seeds):
                    if s.id == created.id:
                        self.state.selected_indices["seeds"] = idx
                        selected_changed[0] = True
                        break
                proj_slug = self.state.project_slug_by_id.get(
                    created.project_id, created.project_id
                )
            return (
                f"Created seed {proj_slug}#{created.number} "
                f"({created.autonomy}): {created.title}"
            )

        self._run_mutation(
            _do,
            refresh=False,
            after_unlock=lambda: (
                self._on_selection_or_tab_changed() if selected_changed[0] else None
            ),
        )

    def _submit_coordinator_question(
        self,
        question: str,
        proj_id: str | None,
        seed_id: str | None,
        request_id: str | None = None,
    ) -> None:
        reply_holder: list[str] = []

        def _do() -> str | None:
            try:
                try:
                    resp = self.client.chat_coordinator(
                        question,
                        project_id=proj_id,
                        seed_id=seed_id,
                        request_id=request_id,
                    )
                except TypeError:
                    resp = self.client.chat_coordinator(
                        question,
                        project_id=proj_id,
                        seed_id=seed_id,
                    )
                with self.lock:
                    if (
                        request_id is not None
                        and self.state.coordinator_request_id != request_id
                    ):
                        return None
                    self.state.coordinator_request_id = None
                if resp.reply.strip() == "_Response stopped._":
                    return "Stopped @coordinator response."
                reply_holder.append(resp.reply)
                return f"@coordinator replied ({resp.model})."
            finally:
                if request_id is not None:
                    with self.lock:
                        if self.state.coordinator_request_id == request_id:
                            self.state.coordinator_request_id = None

        def _store_reply() -> None:
            if reply_holder:
                self.state.coordinator_reply = reply_holder[0]

        self._run_mutation(_do, refresh=False, on_success_locked=_store_reply)

    def _execute_cancel_coordinator(self, request_id: str) -> None:
        def _do() -> str:
            if hasattr(self.client, "cancel_coordinator"):
                self.client.cancel_coordinator(request_id=request_id)
            return "Stopped @coordinator response."

        self._run_mutation(_do, refresh=False)

    def _action_cancel_coordinator(self) -> None:
        req_id = self.state.coordinator_request_id
        if req_id is None:
            return
        self.state.coordinator_request_id = None
        self.state.error_message = None
        self.state.status_message = "Stopping @coordinator response..."
        self.dirty = True
        self._enqueue_network_action(
            lambda: self._execute_cancel_coordinator(req_id)
        )

    def _resolve_coordinator_context(self) -> tuple[str | None, str | None]:
        seed = self.state.selected_seed
        if self.state.active_view == "seeds" and seed is not None:
            return seed.project_id, seed.id

        if self.state.active_view == "projects" and self.state.selected_project is not None:
            return self.state.selected_project.id, None
        if (
            self.state.active_view == "routines"
            and self.state.selected_routine is not None
            and self.state.selected_routine.project_id
        ):
            return self.state.selected_routine.project_id, None
        if self.state.project_filter:
            resolved = self._resolve_project_by_ref(self.state.project_filter)
            return (resolved.id if resolved else self.state.project_filter), None
        if self.state.active_view == "runs" and self.state.selected_run is not None:
            run_seed = next(
                (s for s in self.state.seeds if s.id == self.state.selected_run.seed_id),
                None,
            )
            if run_seed is not None:
                return run_seed.project_id, None
        return None, None

    def _submit_input(self, mode: str, text: str) -> None:
        if mode == "filter":
            self.state.search_query = text
            self._clamp_selection()
            self._on_selection_or_tab_changed()
            if text:
                self.state.status_message = f"Filter applied: '{text}'"
            else:
                self.state.status_message = "Cleared search filter."
            return

        seed = self.state.selected_seed
        if mode == "approve" and seed is not None:
            seed_id, seed_num = seed.id, seed.number
            comment_val = text if text else None
            self.state.error_message = None
            self.state.status_message = f"Approving stage on seed #{seed_num}..."
            self.dirty = True
            self._enqueue_network_action(
                lambda: self._submit_approval(
                    seed_id, seed_num, ApprovalDecision.APPROVED, comment_val
                )
            )
            return

        if mode == "request_changes" and seed is not None:
            if not text:
                self.state.error_message = (
                    "Feedback comment is required when requesting changes."
                )
                return
            seed_id, seed_num = seed.id, seed.number
            self.state.error_message = None
            self.state.status_message = f"Requesting changes on seed #{seed_num}..."
            self.dirty = True
            self._enqueue_network_action(
                lambda: self._submit_approval(
                    seed_id, seed_num, ApprovalDecision.CHANGES_REQUESTED, text
                )
            )
            return

        if mode == "reject" and seed is not None:
            if not text:
                self.state.error_message = "Rejection reason is required."
                return
            seed_id, seed_num = seed.id, seed.number
            self.state.error_message = None
            self.state.status_message = f"Rejecting seed #{seed_num}..."
            self.dirty = True
            self._enqueue_network_action(
                lambda: self._submit_approval(
                    seed_id, seed_num, ApprovalDecision.REJECTED, text
                )
            )
            return

        if mode == "steer" and seed is not None:
            if not text:
                self.state.error_message = "Steering directive cannot be empty."
                return
            seed_id, seed_num = seed.id, seed.number
            handle = self._resolve_stage_agent_handle(
                seed.project_id, str(seed.stage), policy_id=seed.policy_id
            )
            body = format_steer_body(text, handle)
            self.state.error_message = None
            self.state.status_message = (
                f"Sending steering directive to @{handle} on seed #{seed_num}..."
            )
            self.dirty = True
            self._enqueue_network_action(
                lambda: self._submit_seed_comment(
                    seed_id, seed_num, body, steer_handle=handle
                )
            )
            return

        if mode == "comment" and seed is not None:
            if not text:
                self.state.error_message = "Comment text cannot be empty."
                return
            seed_id, seed_num = seed.id, seed.number
            self.state.error_message = None
            self.state.status_message = f"Posting comment on seed #{seed_num}..."
            self.dirty = True
            self._enqueue_network_action(
                lambda: self._submit_seed_comment(seed_id, seed_num, text)
            )
            return

        if mode in {"new_seed_prompt", "new_seed_title"}:
            if not text:
                self.state.error_message = "Seed prompt/title cannot be empty."
                return
            proj_id = (
                self.state.new_seed_project_id
                or self.state.project_filter
                or (seed.project_id if seed else None)
                or (self.state.projects[0].id if self.state.projects else None)
            )
            if not proj_id:
                self.state.error_message = "No project available to create seed in."
                return
            resolved_proj = self._resolve_project_by_ref(proj_id)
            if resolved_proj is not None:
                proj_id = resolved_proj.id

            title = text if len(text) <= 80 else f"{text[:77].rstrip()}..."
            autonomy_val = SeedAutonomy(
                self.state.new_seed_autonomy or SeedAutonomy.SUPERVISED
            )
            target_proj_id = proj_id
            self.state.error_message = None
            self.state.status_message = "Creating seed..."
            self.dirty = True
            self._enqueue_network_action(
                lambda: self._submit_create_seed(
                    target_proj_id, title, text, autonomy_val
                )
            )
            return

        if mode == "ask_coordinator":
            if not text:
                self.state.error_message = "Question for @coordinator cannot be empty."
                return
            coord_proj_id, coord_seed_id = self._resolve_coordinator_context()
            req_id = f"req_{uuid4().hex[:12]}"
            self.state.coordinator_request_id = req_id
            self.state.error_message = None
            self.state.status_message = "Waiting for @coordinator reply... (Esc to stop)"
            self.dirty = True
            self._enqueue_network_action(
                lambda: self._submit_coordinator_question(
                    text, coord_proj_id, coord_seed_id, req_id
                )
            )
            return

    def _execute_retry_seed(
        self,
        seed_id: str,
        seed_number: int,
        seed_status: SeedStatus | str,
    ) -> None:
        def _do() -> str:
            if seed_status == SeedStatus.STAGED:
                started = self.client.start_seed(seed_id)
                return f"Started staged seed #{started.number} in stage {started.stage}."
            if seed_status == SeedStatus.STOPPED:
                resumed = self.client.resume_seed(seed_id)
                return f"Resumed stopped seed #{resumed.number} in stage {resumed.stage}."
            run = self.client.create_run(CreateRunRequest(seed_id=seed_id))
            return f"Queued retry run {run.id} (attempt #{run.attempt}) for seed #{seed_number}."

        self._run_mutation(_do)

    def _action_retry_seed(self) -> None:
        seed = self.state.selected_seed
        if seed is None:
            self.state.error_message = "No seed selected to retry."
            return
        if seed.status not in {
            SeedStatus.FAILED,
            SeedStatus.BLOCKED,
            SeedStatus.STOPPED,
            SeedStatus.STAGED,
        }:
            self.state.error_message = (
                f"Seed #{seed.number} has status '{seed.status}'. "
                "Only 'failed', 'blocked', 'stopped', or 'staged' seeds can be started/retried."
            )
            return
        seed_id, seed_number, seed_status = seed.id, seed.number, seed.status
        self.state.error_message = None
        self.state.status_message = f"Starting/retrying seed #{seed_number}..."
        self.dirty = True
        self._enqueue_network_action(
            lambda: self._execute_retry_seed(seed_id, seed_number, seed_status)
        )

    def _execute_cancel_run(
        self,
        *,
        run_id: str | None,
        seed_id: str | None,
        seed_number: int | None,
        cached_active_run_id: str | None,
    ) -> None:
        def _do() -> str | None:
            if run_id is not None:
                cancelled = self.client.cancel_run(run_id)
                return f"Cancelled run {cancelled.id}."

            assert seed_id is not None and seed_number is not None
            target_run_id = cached_active_run_id
            if target_run_id is None:
                active_runs = self.client.list_runs(
                    seed_id=seed_id, active_only=True, limit=1
                )
                if not active_runs:
                    with self.lock:
                        self.state.error_message = (
                            f"No active run found for seed #{seed_number}."
                        )
                        self.dirty = True
                    return None
                target_run_id = active_runs[0].id

            cancelled = self.client.cancel_run(target_run_id)
            return f"Cancelled run {cancelled.id} on seed #{seed_number}."

        self._run_mutation(_do)

    def _action_cancel_run(self) -> None:
        if self.state.active_view == "runs" and self.state.selected_run is not None:
            run_id = self.state.selected_run.id
            self.state.error_message = None
            self.state.status_message = f"Cancelling run {run_id}..."
            self.dirty = True
            self._enqueue_network_action(
                lambda: self._execute_cancel_run(
                    run_id=run_id,
                    seed_id=None,
                    seed_number=None,
                    cached_active_run_id=None,
                )
            )
            return

        seed = self.state.selected_seed
        if seed is None:
            self.state.error_message = "No seed or run selected to cancel."
            return
        active_runs = [
            r
            for r in self.state.runs
            if r.seed_id == seed.id and r.status in RUN_ACTIVE_STATUSES
        ]
        cached_run_id = active_runs[0].id if active_runs else None
        seed_id, seed_number = seed.id, seed.number
        self.state.error_message = None
        self.state.status_message = f"Cancelling active run on seed #{seed_number}..."
        self.dirty = True
        self._enqueue_network_action(
            lambda: self._execute_cancel_run(
                run_id=None,
                seed_id=seed_id,
                seed_number=seed_number,
                cached_active_run_id=cached_run_id,
            )
        )

    def _execute_trigger_routine(self, routine_id: str, routine_name: str) -> None:
        def _do() -> str:
            rrn = self.client.trigger_routine(routine_id, TriggerRoutineRunRequest())
            return f"Triggered routine run {rrn.id} for '{routine_name}' ({rrn.status})."

        self._run_mutation(_do)

    def _action_trigger_routine(self) -> None:
        rtn = self.state.selected_routine
        if rtn is None:
            self.state.error_message = "No routine selected to run."
            return
        rtn_id, rtn_name = rtn.id, rtn.name
        self.state.error_message = None
        self.state.status_message = f"Triggering routine '{rtn_name}'..."
        self.dirty = True
        self._enqueue_network_action(
            lambda: self._execute_trigger_routine(rtn_id, rtn_name)
        )

    def _execute_toggle_routine(
        self, routine_id: str, routine_name: str, target_enabled: bool
    ) -> None:
        def _do() -> str:
            updated = self.client.update_routine(
                routine_id, UpdateRoutineRequest(enabled=target_enabled)
            )
            verb = "Resumed" if updated.enabled else "Paused"
            return f"{verb} routine '{routine_name}' ({updated.slug})."

        self._run_mutation(_do)

    def _action_toggle_routine(self) -> None:
        rtn = self.state.selected_routine
        if rtn is None:
            self.state.error_message = "No routine selected to pause/resume."
            return
        rtn_id, rtn_name = rtn.id, rtn.name
        target_enabled = not rtn.enabled
        self.state.error_message = None
        verb = "Resuming" if target_enabled else "Pausing"
        self.state.status_message = f"{verb} routine '{rtn_name}'..."
        self.dirty = True
        self._enqueue_network_action(
            lambda: self._execute_toggle_routine(rtn_id, rtn_name, target_enabled)
        )

    def _execute_cancel_routine_run(
        self, routine_id: str, routine_name: str, cached_rrn_id: str | None
    ) -> None:
        def _do() -> str | None:
            target_rrn_id = cached_rrn_id
            if not target_rrn_id:
                rruns = self.client.list_routine_runs(routine_id, limit=10)
                active = next(
                    (r for r in rruns if r.status in ROUTINE_RUN_ACTIVE_STATUSES), None
                )
                if active is None:
                    with self.lock:
                        self.state.error_message = (
                            f"No active run found for routine '{routine_name}'."
                        )
                        self.dirty = True
                    return None
                target_rrn_id = active.id
            cancelled = self.client.cancel_routine_run(target_rrn_id)
            return f"Cancelled routine run {cancelled.id} on '{routine_name}'."

        self._run_mutation(_do)

    def _action_cancel_routine_run(self) -> None:
        rtn = self.state.selected_routine
        if rtn is None:
            self.state.error_message = "No routine selected to cancel."
            return
        cached_rrn_id = rtn.active_run_id
        if not cached_rrn_id:
            active_in_mem = next(
                (r for r in self.state.routine_runs if r.status in ROUTINE_RUN_ACTIVE_STATUSES),
                None,
            )
            if active_in_mem is not None:
                cached_rrn_id = active_in_mem.id
        rtn_id, rtn_name = rtn.id, rtn.name
        self.state.error_message = None
        self.state.status_message = f"Cancelling active run on '{rtn_name}'..."
        self.dirty = True
        self._enqueue_network_action(
            lambda: self._execute_cancel_routine_run(rtn_id, rtn_name, cached_rrn_id)
        )
