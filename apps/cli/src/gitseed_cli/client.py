from __future__ import annotations

import threading
from typing import Any, TypeVar
from urllib.parse import quote

import httpx
from gitseed_common import __version__
from gitseed_common.schemas import (
    ActivityResponse,
    AddProjectMemberRequest,
    AdvanceSeedRequest,
    AgentBenchmarksResponse,
    AgentResponse,
    AgentSessionResponse,
    ApprovalResponse,
    ApproveCheckpointRequest,
    BackendResponse,
    CoordinatorCancelRequest,
    CoordinatorCancelResponse,
    CoordinatorChatMessage,
    CoordinatorChatRequest,
    CoordinatorChatResponse,
    CreateAgentRequest,
    CreateAgentSessionRequest,
    CreateApprovalRequest,
    CreatePolicyDefinitionRequest,
    CreateProjectRequest,
    CreateRoutineRequest,
    CreateRunRequest,
    CreateSandboxSessionRequest,
    CreateSeedCommentRequest,
    CreateSeedRequest,
    CreateSkillRequest,
    CreateTokenRequest,
    CurrentUserResponse,
    GovernanceReceiptEnvelopeResponse,
    HealthResponse,
    LoginRequest,
    PolicyDefinitionResponse,
    ProjectMemberResponse,
    ProjectPolicyAttachmentItem,
    ProjectResponse,
    ReceiptPublicKeyResponse,
    RoutineResponse,
    RoutineRunLogsResponse,
    RoutineRunResponse,
    RunLogsResponse,
    RunResponse,
    SandboxInputRequest,
    SandboxRunConfigResponse,
    SandboxSessionResponse,
    SeedChangesResponse,
    SeedCommentResponse,
    SeedResponse,
    SeedTaskResponse,
    SendAgentSessionMessageRequest,
    SessionListItem,
    SkillResponse,
    StagePolicyResponse,
    TokenCreatedResponse,
    TokenResponse,
    TriggerRoutineRunRequest,
    UpdateAgentRequest,
    UpdateAgentSessionRequest,
    UpdateOrgPolicyRequest,
    UpdatePolicyDefinitionRequest,
    UpdateProjectMemberRequest,
    UpdateProjectPoliciesRequest,
    UpdateProjectPolicyRequest,
    UpdateProjectRequest,
    UpdateRoutineRequest,
    UpdateSeedRequest,
    UpdateSkillRequest,
    UserResponse,
    VersionResponse,
)
from pydantic import BaseModel

_ModelT = TypeVar("_ModelT", bound=BaseModel)


class CLIError(Exception):
    """Raised when the CLI encounters a validation or API error."""

    def __init__(self, message: str, *, status_code: int | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def _enc(segment: str) -> str:
    return quote(str(segment), safe="")


class GitSeedClient:
    """Synchronous HTTP client for the GitSeed Control Plane API returning common schemas."""

    def __init__(
        self,
        base_url: str,
        *,
        token: str | None = None,
        default_project: str | None = None,
        timeout: float = 30.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.token = token.strip() if token and token.strip() else None
        self.default_project = (
            default_project.strip() if default_project and default_project.strip() else None
        )
        self.timeout = timeout
        self._transport = transport
        self._client_lock = threading.Lock()
        self._client: httpx.Client | None = None

    def _get_client(self) -> httpx.Client:
        if self._client is not None:
            return self._client
        with self._client_lock:
            if self._client is None:
                self._client = httpx.Client(timeout=self.timeout, transport=self._transport)
            return self._client

    def close(self) -> None:
        with self._client_lock:
            if self._client is not None:
                self._client.close()
                self._client = None

    def _headers(self) -> dict[str, str]:
        headers: dict[str, str] = {
            "Accept": "application/json",
            "User-Agent": f"gitseed-cli/{__version__}",
        }
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        return headers

    def request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
    ) -> Any:
        url = f"{self.base_url}{path}" if path.startswith("/") else f"{self.base_url}/{path}"
        cleaned_params = {k: v for k, v in params.items() if v is not None} if params else None
        try:
            resp = self._get_client().request(
                method.upper(),
                url,
                headers=self._headers(),
                params=cleaned_params,
                json=json_body,
            )
        except httpx.HTTPError as exc:
            raise CLIError(f"Could not connect to GitSeed API at {self.base_url}: {exc}") from exc

        if resp.status_code == 204 or not resp.content:
            if resp.is_success:
                return None

        parsed: Any = None
        try:
            parsed = resp.json()
        except ValueError:
            parsed = resp.text

        if not resp.is_success:
            raise CLIError(
                self._extract_error(parsed, resp.status_code),
                status_code=resp.status_code,
            )
        return parsed

    _request = request

    def _request_model(
        self,
        model_cls: type[_ModelT],
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
    ) -> _ModelT:
        return model_cls.model_validate(
            self.request(method, path, params=params, json_body=json_body)
        )

    def _request_list(
        self,
        model_cls: type[_ModelT],
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
    ) -> list[_ModelT]:
        data = self.request(method, path, params=params, json_body=json_body)
        return [model_cls.model_validate(x) for x in data]

    @staticmethod
    def _extract_error(payload: Any, status_code: int) -> str:
        if isinstance(payload, dict):
            detail = payload.get("detail")
            if isinstance(detail, str) and detail.strip():
                return f"{detail} (HTTP {status_code})"
            if isinstance(detail, list):
                items: list[str] = []
                for entry in detail:
                    if isinstance(entry, dict):
                        loc = ".".join(str(x) for x in entry.get("loc", []) if x != "body")
                        msg = str(entry.get("msg", "invalid value"))
                        items.append(f"{loc}: {msg}" if loc else msg)
                    else:
                        items.append(str(entry))
                if items:
                    return f"Validation error: {'; '.join(items)} (HTTP {status_code})"
            err_obj = payload.get("error")
            if isinstance(err_obj, dict) and isinstance(err_obj.get("message"), str):
                return f"{err_obj['message']} (HTTP {status_code})"
            msg_val = payload.get("message") or err_obj
            if isinstance(msg_val, str) and msg_val.strip():
                return f"{msg_val} (HTTP {status_code})"
        if isinstance(payload, str) and payload.strip():
            return f"{payload.strip()} (HTTP {status_code})"
        return f"API request failed with HTTP {status_code}"

    # ── Reference Resolution ──────────────────────────────────────────

    def resolve_project_ref(self, project_ref: str | None = None) -> str:
        ref = (project_ref or self.default_project or "").strip()
        if not ref:
            raise CLIError(
                "No project specified. Pass -p/--project <slug> or set a default project "
                "with 'gitseed config use-project <slug>'."
            )
        return ref

    def resolve_seed_ref(self, seed_ref: str, *, project_override: str | None = None) -> str:
        cleaned = seed_ref.strip()
        if cleaned.startswith("sed_"):
            return cleaned
        if "#" in cleaned:
            proj_part, _, num_part = cleaned.partition("#")
            if not num_part.isdigit():
                raise CLIError(f"Invalid seed reference '{seed_ref}'. Expected <project>#<number>.")
            proj = proj_part.strip() or self.resolve_project_ref(project_override)
            return f"{proj}#{num_part}"
        num_candidate = cleaned.lstrip("#")
        if num_candidate.isdigit():
            proj = self.resolve_project_ref(project_override)
            return f"{proj}#{num_candidate}"
        return cleaned

    def resolve_routine_ref(
        self, routine_ref: str, *, project_override: str | None = None
    ) -> str:
        cleaned = routine_ref.strip()
        if not cleaned:
            raise CLIError("Routine reference cannot be empty.")
        if cleaned.startswith("rtn_"):
            return cleaned
        if "/" in cleaned:
            proj_part, _, slug_part = cleaned.partition("/")
            proj_slug = proj_part.strip()
            rtn_slug = slug_part.strip()
            if not proj_slug or not rtn_slug or "/" in rtn_slug:
                raise CLIError(
                    f"Invalid routine reference '{routine_ref}'. Expected <project>/<routine-slug>."
                )
            scoped = self.list_routines(project_id=proj_slug, include_archived=True)
            matches = [
                r
                for r in scoped
                if r.slug.lower() == rtn_slug.lower() or r.id == rtn_slug
            ]
            if not matches:
                raise CLIError(
                    f"Routine '{routine_ref}' not found in project '{proj_slug}'.",
                    status_code=404,
                )
            active_scoped = [r for r in matches if r.archived_at is None]
            return active_scoped[0].id if active_scoped else matches[0].id

        target_slug = cleaned.lower()
        eff_proj = (project_override or self.default_project or "").strip() or None
        if eff_proj:
            scoped_list = self.list_routines(project_id=eff_proj, include_archived=True)
            scoped_matches = [r for r in scoped_list if r.slug.lower() == target_slug]
            scoped_active = [r for r in scoped_matches if r.archived_at is None]
            if scoped_active:
                return scoped_active[0].id
            if scoped_matches:
                return scoped_matches[0].id

        all_routines = self.list_routines(include_archived=True)
        matches = [r for r in all_routines if r.slug.lower() == target_slug]
        active_matches = [r for r in matches if r.archived_at is None]
        if len(active_matches) > 1:
            raise CLIError(
                f"Ambiguous routine slug '{cleaned}': matches {len(active_matches)} active "
                f"routines across projects. Pass -p <project>, <project>/{cleaned}, or the rtn_... ID."
            )
        if len(active_matches) == 1:
            return active_matches[0].id
        if len(matches) > 1:
            raise CLIError(
                f"Ambiguous routine slug '{cleaned}': matches {len(matches)} archived "
                f"routines across projects. Pass -p <project>, <project>/{cleaned}, or the rtn_... ID."
            )
        if len(matches) == 1:
            return matches[0].id
        raise CLIError(f"Routine '{routine_ref}' not found.", status_code=404)

    def resolve_agent_id(self, agent_ref: str) -> str:
        cleaned = agent_ref.strip()
        if cleaned.startswith("agt_"):
            return cleaned
        agent = self.get_agent(cleaned.lstrip("@"))
        return agent.id

    # ── Auth & System ─────────────────────────────────────────────────

    def login_and_mint_token(
        self,
        *,
        email: str,
        password: str,
        token_name: str,
        expires_in_days: int | None = None,
    ) -> tuple[CurrentUserResponse, TokenCreatedResponse]:
        login_req = LoginRequest(email=email, password=password)
        token_req = CreateTokenRequest(name=token_name, expires_in_days=expires_in_days)
        try:
            with httpx.Client(
                base_url=self.base_url,
                timeout=self.timeout,
                transport=self._transport,
                headers={"X-GitSeed-CSRF": "1"},
            ) as session_client:
                login_resp = session_client.post(
                    "/api/v1/auth/login",
                    json=login_req.model_dump(mode="json"),
                )
                if not login_resp.is_success:
                    try:
                        err_body = login_resp.json()
                    except ValueError:
                        err_body = login_resp.text
                    raise CLIError(
                        self._extract_error(err_body, login_resp.status_code),
                        status_code=login_resp.status_code,
                    )
                user = CurrentUserResponse.model_validate(login_resp.json())

                pat_resp = session_client.post(
                    "/api/v1/auth/tokens",
                    json=token_req.model_dump(mode="json", exclude_none=True),
                )
                if not pat_resp.is_success:
                    try:
                        err_body = pat_resp.json()
                    except ValueError:
                        err_body = pat_resp.text
                    raise CLIError(
                        self._extract_error(err_body, pat_resp.status_code),
                        status_code=pat_resp.status_code,
                    )
                created_token = TokenCreatedResponse.model_validate(pat_resp.json())

                # Best-effort logout of the temporary web session cookie
                session_client.post("/api/v1/auth/logout")
                return user, created_token
        except httpx.HTTPError as exc:
            raise CLIError(f"Could not connect to GitSeed API at {self.base_url}: {exc}") from exc

    def get_health(self) -> HealthResponse:
        return self._request_model(HealthResponse, "GET", "/healthz")

    def get_version(self) -> VersionResponse:
        return self._request_model(VersionResponse, "GET", "/version")

    def get_me(self) -> CurrentUserResponse:
        return self._request_model(CurrentUserResponse, "GET", "/api/v1/auth/me")

    def list_tokens(self) -> list[TokenResponse]:
        return self._request_list(TokenResponse, "GET", "/api/v1/auth/tokens")

    def delete_token(self, token_id: str) -> None:
        self.request("DELETE", f"/api/v1/auth/tokens/{_enc(token_id)}")

    # ── Projects ──────────────────────────────────────────────────────

    def list_projects(
        self, *, include_archived: bool = False, tag: str | None = None
    ) -> list[ProjectResponse]:
        return self._request_list(
            ProjectResponse,
            "GET",
            "/api/v1/projects",
            params={"include_archived": include_archived, "tag": tag},
        )

    def get_project(self, project_id_or_slug: str) -> ProjectResponse:
        return self._request_model(
            ProjectResponse, "GET", f"/api/v1/projects/{_enc(project_id_or_slug)}"
        )

    def create_project(self, payload: CreateProjectRequest) -> ProjectResponse:
        return self._request_model(
            ProjectResponse,
            "POST",
            "/api/v1/projects",
            json_body=payload.model_dump(mode="json", exclude_none=True),
        )

    def update_project(
        self, project_id_or_slug: str, payload: UpdateProjectRequest
    ) -> ProjectResponse:
        return self._request_model(
            ProjectResponse,
            "PATCH",
            f"/api/v1/projects/{_enc(project_id_or_slug)}",
            json_body=payload.model_dump(mode="json", exclude_unset=True),
        )

    def archive_project(self, project_id_or_slug: str) -> ProjectResponse:
        return self._request_model(
            ProjectResponse,
            "POST",
            f"/api/v1/projects/{_enc(project_id_or_slug)}/archive",
        )

    def restore_project(self, project_id_or_slug: str) -> ProjectResponse:
        return self._request_model(
            ProjectResponse,
            "POST",
            f"/api/v1/projects/{_enc(project_id_or_slug)}/restore",
        )

    def list_project_members(self, project_id_or_slug: str) -> list[ProjectMemberResponse]:
        return self._request_list(
            ProjectMemberResponse,
            "GET",
            f"/api/v1/projects/{_enc(project_id_or_slug)}/members",
        )

    def add_project_member(
        self, project_id_or_slug: str, payload: AddProjectMemberRequest
    ) -> ProjectMemberResponse:
        return self._request_model(
            ProjectMemberResponse,
            "POST",
            f"/api/v1/projects/{_enc(project_id_or_slug)}/members",
            json_body=payload.model_dump(mode="json", exclude_unset=True),
        )

    def update_project_member(
        self,
        project_id_or_slug: str,
        user_id: str,
        payload: UpdateProjectMemberRequest,
    ) -> ProjectMemberResponse:
        return self._request_model(
            ProjectMemberResponse,
            "PATCH",
            f"/api/v1/projects/{_enc(project_id_or_slug)}/members/{_enc(user_id)}",
            json_body=payload.model_dump(mode="json", exclude_unset=True),
        )

    def remove_project_member(self, project_id_or_slug: str, user_id: str) -> None:
        self.request(
            "DELETE",
            f"/api/v1/projects/{_enc(project_id_or_slug)}/members/{_enc(user_id)}",
        )

    def list_project_attached_policies(
        self, project_id_or_slug: str
    ) -> list[ProjectPolicyAttachmentItem]:
        return self._request_list(
            ProjectPolicyAttachmentItem,
            "GET",
            f"/api/v1/projects/{_enc(project_id_or_slug)}/policies",
        )

    def update_project_attached_policies(
        self,
        project_id_or_slug: str,
        payload: UpdateProjectPoliciesRequest,
    ) -> list[ProjectPolicyAttachmentItem]:
        return self._request_list(
            ProjectPolicyAttachmentItem,
            "PUT",
            f"/api/v1/projects/{_enc(project_id_or_slug)}/policies",
            json_body=payload.model_dump(mode="json", exclude_none=True),
        )

    # ── Seeds ─────────────────────────────────────────────────────────

    def list_seeds(
        self,
        *,
        project_id: str | None = None,
        stage: str | None = None,
        status: str | None = None,
        open_only: bool = False,
        autonomy: str | None = None,
        tag: str | None = None,
        limit: int = 100,
    ) -> list[SeedResponse]:
        return self._request_list(
            SeedResponse,
            "GET",
            "/api/v1/seeds",
            params={
                "project_id": project_id,
                "stage": stage,
                "status": status,
                "open_only": open_only,
                "autonomy": autonomy,
                "tag": tag,
                "limit": limit,
            },
        )

    def get_seed(self, seed_ref: str, *, project_override: str | None = None) -> SeedResponse:
        resolved = self.resolve_seed_ref(seed_ref, project_override=project_override)
        return self._request_model(SeedResponse, "GET", f"/api/v1/seeds/{_enc(resolved)}")

    def create_seed(self, payload: CreateSeedRequest) -> SeedResponse:
        return self._request_model(
            SeedResponse,
            "POST",
            "/api/v1/seeds",
            json_body=payload.model_dump(mode="json", exclude_none=True),
        )

    def update_seed(
        self,
        seed_ref: str,
        payload: UpdateSeedRequest,
        *,
        project_override: str | None = None,
    ) -> SeedResponse:
        resolved = self.resolve_seed_ref(seed_ref, project_override=project_override)
        return self._request_model(
            SeedResponse,
            "PATCH",
            f"/api/v1/seeds/{_enc(resolved)}",
            json_body=payload.model_dump(mode="json", exclude_unset=True),
        )

    def start_seed(self, seed_ref: str, *, project_override: str | None = None) -> SeedResponse:
        resolved = self.resolve_seed_ref(seed_ref, project_override=project_override)
        return self._request_model(SeedResponse, "POST", f"/api/v1/seeds/{_enc(resolved)}/start")

    def advance_seed(
        self,
        seed_ref: str,
        *,
        stage: str | None = None,
        fast_track: bool = False,
        project_override: str | None = None,
    ) -> SeedResponse:
        resolved = self.resolve_seed_ref(seed_ref, project_override=project_override)
        body = (
            AdvanceSeedRequest.model_validate(
                {"stage": stage, "fast_track": fast_track}
            ).model_dump(mode="json", exclude_none=True)
            if (stage is not None or fast_track)
            else {}
        )
        return self._request_model(
            SeedResponse,
            "POST",
            f"/api/v1/seeds/{_enc(resolved)}/advance",
            json_body=body,
        )

    def move_seed_back(
        self,
        seed_ref: str,
        *,
        stage: str,
        reason: str,
        project_override: str | None = None,
    ) -> SeedResponse:
        resolved = self.resolve_seed_ref(seed_ref, project_override=project_override)
        return self._request_model(
            SeedResponse,
            "POST",
            f"/api/v1/seeds/{_enc(resolved)}/move-back",
            json_body={"stage": stage, "reason": reason},
        )

    def stop_seed(self, seed_ref: str, *, project_override: str | None = None) -> SeedResponse:
        resolved = self.resolve_seed_ref(seed_ref, project_override=project_override)
        return self._request_model(SeedResponse, "POST", f"/api/v1/seeds/{_enc(resolved)}/stop")

    def resume_seed(self, seed_ref: str, *, project_override: str | None = None) -> SeedResponse:
        resolved = self.resolve_seed_ref(seed_ref, project_override=project_override)
        return self._request_model(SeedResponse, "POST", f"/api/v1/seeds/{_enc(resolved)}/resume")

    def close_seed(self, seed_ref: str, *, project_override: str | None = None) -> SeedResponse:
        resolved = self.resolve_seed_ref(seed_ref, project_override=project_override)
        return self._request_model(SeedResponse, "POST", f"/api/v1/seeds/{_enc(resolved)}/close")

    def reopen_seed(self, seed_ref: str, *, project_override: str | None = None) -> SeedResponse:
        resolved = self.resolve_seed_ref(seed_ref, project_override=project_override)
        return self._request_model(SeedResponse, "POST", f"/api/v1/seeds/{_enc(resolved)}/reopen")

    def approve_checkpoint(
        self,
        seed_ref: str,
        payload: ApproveCheckpointRequest,
        *,
        project_override: str | None = None,
    ) -> SeedResponse:
        resolved = self.resolve_seed_ref(seed_ref, project_override=project_override)
        return self._request_model(
            SeedResponse,
            "POST",
            f"/api/v1/seeds/{_enc(resolved)}/approve-checkpoint",
            json_body=payload.model_dump(mode="json"),
        )

    def list_seed_approvals(
        self, seed_ref: str, *, project_override: str | None = None
    ) -> list[ApprovalResponse]:
        resolved = self.resolve_seed_ref(seed_ref, project_override=project_override)
        return self._request_list(
            ApprovalResponse, "GET", f"/api/v1/seeds/{_enc(resolved)}/approvals"
        )

    def create_seed_approval(
        self,
        seed_ref: str,
        payload: CreateApprovalRequest,
        *,
        project_override: str | None = None,
    ) -> ApprovalResponse:
        resolved = self.resolve_seed_ref(seed_ref, project_override=project_override)
        return self._request_model(
            ApprovalResponse,
            "POST",
            f"/api/v1/seeds/{_enc(resolved)}/approvals",
            json_body=payload.model_dump(mode="json", exclude_none=True),
        )

    def list_seed_tasks(
        self, seed_ref: str, *, project_override: str | None = None
    ) -> list[SeedTaskResponse]:
        resolved = self.resolve_seed_ref(seed_ref, project_override=project_override)
        return self._request_list(
            SeedTaskResponse, "GET", f"/api/v1/seeds/{_enc(resolved)}/tasks"
        )

    def list_seed_comments(
        self, seed_ref: str, *, project_override: str | None = None
    ) -> list[SeedCommentResponse]:
        resolved = self.resolve_seed_ref(seed_ref, project_override=project_override)
        return self._request_list(
            SeedCommentResponse, "GET", f"/api/v1/seeds/{_enc(resolved)}/comments"
        )

    def create_seed_comment(
        self,
        seed_ref: str,
        payload: CreateSeedCommentRequest,
        *,
        project_override: str | None = None,
    ) -> SeedCommentResponse:
        resolved = self.resolve_seed_ref(seed_ref, project_override=project_override)
        return self._request_model(
            SeedCommentResponse,
            "POST",
            f"/api/v1/seeds/{_enc(resolved)}/comments",
            json_body=payload.model_dump(mode="json"),
        )

    def get_seed_changes(
        self,
        seed_ref: str,
        *,
        repo_id: int | None = None,
        project_override: str | None = None,
    ) -> SeedChangesResponse:
        resolved = self.resolve_seed_ref(seed_ref, project_override=project_override)
        return self._request_model(
            SeedChangesResponse,
            "GET",
            f"/api/v1/seeds/{_enc(resolved)}/changes",
            params={"repo_id": repo_id},
        )

    def get_seed_receipt(
        self,
        seed_ref: str,
        *,
        project_override: str | None = None,
    ) -> GovernanceReceiptEnvelopeResponse:
        resolved = self.resolve_seed_ref(seed_ref, project_override=project_override)
        return self._request_model(
            GovernanceReceiptEnvelopeResponse,
            "GET",
            f"/api/v1/seeds/{_enc(resolved)}/receipt",
        )

    def get_receipt_public_key(self) -> ReceiptPublicKeyResponse:
        return self._request_model(
            ReceiptPublicKeyResponse, "GET", "/api/v1/receipts/public-key"
        )

    # ── Runs ──────────────────────────────────────────────────────────

    def list_runs(
        self,
        *,
        seed_id: str | None = None,
        project_id: str | None = None,
        task_id: str | None = None,
        agent_id: str | None = None,
        stage: str | None = None,
        status: str | None = None,
        active_only: bool = False,
        limit: int = 100,
    ) -> list[RunResponse]:
        return self._request_list(
            RunResponse,
            "GET",
            "/api/v1/runs",
            params={
                "seed_id": seed_id,
                "project_id": project_id,
                "task_id": task_id,
                "agent_id": agent_id,
                "stage": stage,
                "status": status,
                "active_only": active_only,
                "limit": limit,
            },
        )

    def get_run(self, run_id: str) -> RunResponse:
        return self._request_model(RunResponse, "GET", f"/api/v1/runs/{_enc(run_id)}")

    def create_run(self, payload: CreateRunRequest) -> RunResponse:
        return self._request_model(
            RunResponse,
            "POST",
            "/api/v1/runs",
            json_body=payload.model_dump(mode="json", exclude_none=True),
        )

    def cancel_run(self, run_id: str) -> RunResponse:
        return self._request_model(
            RunResponse, "POST", f"/api/v1/runs/{_enc(run_id)}/cancel"
        )

    def get_run_logs(self, run_id: str, *, tail: int = 4000) -> RunLogsResponse:
        return self._request_model(
            RunLogsResponse,
            "GET",
            f"/api/v1/runs/{_enc(run_id)}/logs",
            params={"tail": tail},
        )

    # ── Agents & Coordinator ──────────────────────────────────────────

    def list_agents(
        self,
        *,
        kind: str | None = None,
        enabled: bool | None = None,
        include_archived: bool = False,
    ) -> list[AgentResponse]:
        return self._request_list(
            AgentResponse,
            "GET",
            "/api/v1/agents",
            params={
                "kind": kind,
                "enabled": enabled,
                "include_archived": include_archived,
            },
        )

    def get_agent(self, agent_id_or_handle: str) -> AgentResponse:
        cleaned = agent_id_or_handle.strip().lstrip("@")
        return self._request_model(AgentResponse, "GET", f"/api/v1/agents/{_enc(cleaned)}")

    def create_agent(self, payload: CreateAgentRequest) -> AgentResponse:
        return self._request_model(
            AgentResponse,
            "POST",
            "/api/v1/agents",
            json_body=payload.model_dump(mode="json", exclude_none=True),
        )

    def update_agent(self, agent_id_or_handle: str, payload: UpdateAgentRequest) -> AgentResponse:
        cleaned = agent_id_or_handle.strip().lstrip("@")
        return self._request_model(
            AgentResponse,
            "PATCH",
            f"/api/v1/agents/{_enc(cleaned)}",
            json_body=payload.model_dump(mode="json", exclude_unset=True),
        )

    def archive_agent(self, agent_id_or_handle: str) -> AgentResponse:
        cleaned = agent_id_or_handle.strip().lstrip("@")
        return self._request_model(
            AgentResponse, "POST", f"/api/v1/agents/{_enc(cleaned)}/archive"
        )

    def restore_agent(self, agent_id_or_handle: str) -> AgentResponse:
        cleaned = agent_id_or_handle.strip().lstrip("@")
        return self._request_model(
            AgentResponse, "POST", f"/api/v1/agents/{_enc(cleaned)}/restore"
        )

    def get_agent_benchmarks(
        self,
        *,
        project_id: str | None = None,
        stage: str | None = None,
    ) -> AgentBenchmarksResponse:
        resolved_project = None
        if project_id:
            resolved_project = (
                project_id
                if project_id.startswith("prj_")
                else self.get_project(project_id).id
            )
        return self._request_model(
            AgentBenchmarksResponse,
            "GET",
            "/api/v1/agents/benchmarks",
            params={
                "project_id": resolved_project,
                "stage": stage,
            },
        )

    def chat_coordinator(
        self,
        prompt: str,
        *,
        project_id: str | None = None,
        seed_id: str | None = None,
        mode: str = "general",
        propose_seeds: bool = False,
        request_id: str | None = None,
    ) -> CoordinatorChatResponse:
        req = CoordinatorChatRequest(
            messages=[CoordinatorChatMessage(role="user", content=prompt)],
            project_id=project_id,
            seed_id=seed_id,
            mode="brainstorm" if mode == "brainstorm" else "general",
            propose_seeds=propose_seeds,
            request_id=request_id,
        )
        return self._request_model(
            CoordinatorChatResponse,
            "POST",
            "/api/v1/agents/coordinator/chat",
            json_body=req.model_dump(mode="json", exclude_none=True),
        )

    def cancel_coordinator(
        self,
        *,
        request_id: str | None = None,
    ) -> CoordinatorCancelResponse:
        req = CoordinatorCancelRequest(request_id=request_id)
        return self._request_model(
            CoordinatorCancelResponse,
            "POST",
            "/api/v1/agents/coordinator/cancel",
            json_body=req.model_dump(mode="json", exclude_none=True),
        )

    # ── Skills ────────────────────────────────────────────────────────

    def list_skills(self, *, include_archived: bool = False) -> list[SkillResponse]:
        return self._request_list(
            SkillResponse,
            "GET",
            "/api/v1/skills",
            params={"include_archived": include_archived},
        )

    def get_skill(self, skill_id_or_slug: str) -> SkillResponse:
        return self._request_model(
            SkillResponse, "GET", f"/api/v1/skills/{_enc(skill_id_or_slug.strip())}"
        )

    def create_skill(self, payload: CreateSkillRequest) -> SkillResponse:
        return self._request_model(
            SkillResponse,
            "POST",
            "/api/v1/skills",
            json_body=payload.model_dump(mode="json", exclude_none=True),
        )

    def update_skill(self, skill_id_or_slug: str, payload: UpdateSkillRequest) -> SkillResponse:
        return self._request_model(
            SkillResponse,
            "PATCH",
            f"/api/v1/skills/{_enc(skill_id_or_slug.strip())}",
            json_body=payload.model_dump(mode="json", exclude_unset=True),
        )

    def archive_skill(self, skill_id_or_slug: str) -> SkillResponse:
        return self._request_model(
            SkillResponse,
            "POST",
            f"/api/v1/skills/{_enc(skill_id_or_slug.strip())}/archive",
        )

    def restore_skill(self, skill_id_or_slug: str) -> SkillResponse:
        return self._request_model(
            SkillResponse,
            "POST",
            f"/api/v1/skills/{_enc(skill_id_or_slug.strip())}/restore",
        )

    # ── Policies ──────────────────────────────────────────────────────

    def list_policy_definitions(
        self, *, include_archived: bool = False
    ) -> list[PolicyDefinitionResponse]:
        return self._request_list(
            PolicyDefinitionResponse,
            "GET",
            "/api/v1/policies/definitions",
            params={"include_archived": True} if include_archived else None,
        )

    def get_policy_definition(self, policy_id_or_slug: str) -> PolicyDefinitionResponse:
        return self._request_model(
            PolicyDefinitionResponse,
            "GET",
            f"/api/v1/policies/definitions/{_enc(policy_id_or_slug.strip())}",
        )

    def create_policy_definition(
        self, payload: CreatePolicyDefinitionRequest
    ) -> PolicyDefinitionResponse:
        return self._request_model(
            PolicyDefinitionResponse,
            "POST",
            "/api/v1/policies/definitions",
            json_body=payload.model_dump(mode="json", exclude_none=True),
        )

    def update_policy_definition(
        self, policy_id_or_slug: str, payload: UpdatePolicyDefinitionRequest
    ) -> PolicyDefinitionResponse:
        return self._request_model(
            PolicyDefinitionResponse,
            "PATCH",
            f"/api/v1/policies/definitions/{_enc(policy_id_or_slug.strip())}",
            json_body=payload.model_dump(mode="json", exclude_unset=True),
        )

    def delete_policy_definition(self, policy_id_or_slug: str) -> None:
        self.request(
            "DELETE",
            f"/api/v1/policies/definitions/{_enc(policy_id_or_slug.strip())}",
        )

    def resolve_policy_ref(
        self,
        policy_ref: str,
        *,
        project_id_or_slug: str | None = None,
    ) -> str:
        cleaned = policy_ref.strip()
        if not cleaned:
            raise CLIError("Policy reference cannot be empty.")
        if cleaned.startswith("plc_"):
            return cleaned
        needle = cleaned.lower()
        if project_id_or_slug:
            attached = self.list_project_attached_policies(project_id_or_slug)
            for item in attached:
                if (
                    item.policy_id == cleaned
                    or item.policy_slug.lower() == needle
                    or item.policy_name.lower() == needle
                ):
                    return item.policy_id
        defs = self.list_policy_definitions()
        for d in defs:
            if d.id == cleaned or d.slug.lower() == needle or d.name.lower() == needle:
                return d.id
        raise CLIError(f"Named Policy '{cleaned}' not found.")

    def list_org_policies(self, *, policy_id: str | None = None) -> list[StagePolicyResponse]:
        return self._request_list(
            StagePolicyResponse,
            "GET",
            "/api/v1/policies",
            params={"policy_id": policy_id} if policy_id else None,
        )

    def update_org_policy(
        self,
        stage: str,
        payload: UpdateOrgPolicyRequest,
        *,
        policy_id: str | None = None,
    ) -> StagePolicyResponse:
        return self._request_model(
            StagePolicyResponse,
            "PATCH",
            f"/api/v1/policies/{_enc(stage)}",
            params={"policy_id": policy_id} if policy_id else None,
            json_body=payload.model_dump(mode="json", exclude_unset=True),
        )

    def list_project_policies(
        self,
        project_id_or_slug: str,
        *,
        policy_id: str | None = None,
    ) -> list[StagePolicyResponse]:
        return self._request_list(
            StagePolicyResponse,
            "GET",
            f"/api/v1/policies/projects/{_enc(project_id_or_slug)}",
            params={"policy_id": policy_id} if policy_id else None,
        )

    def update_project_policy(
        self,
        project_id_or_slug: str,
        stage: str,
        payload: UpdateProjectPolicyRequest,
        *,
        policy_id: str | None = None,
    ) -> StagePolicyResponse:
        return self._request_model(
            StagePolicyResponse,
            "PATCH",
            f"/api/v1/policies/projects/{_enc(project_id_or_slug)}/{_enc(stage)}",
            params={"policy_id": policy_id} if policy_id else None,
            json_body=payload.model_dump(mode="json", exclude_unset=True),
        )

    def reset_project_policy(
        self,
        project_id_or_slug: str,
        stage: str,
        *,
        policy_id: str | None = None,
    ) -> None:
        self.request(
            "DELETE",
            f"/api/v1/policies/projects/{_enc(project_id_or_slug)}/{_enc(stage)}",
            params={"policy_id": policy_id} if policy_id else None,
        )

    # ── Backends ──────────────────────────────────────────────────────

    def list_backends(
        self, *, type_filter: str | None = None, enabled: bool | None = None
    ) -> list[BackendResponse]:
        return self._request_list(
            BackendResponse,
            "GET",
            "/api/v1/backends",
            params={"type": type_filter, "enabled": enabled},
        )

    def get_backend(self, backend_id: str) -> BackendResponse:
        return self._request_model(
            BackendResponse, "GET", f"/api/v1/backends/{_enc(backend_id)}"
        )

    def delete_backend(self, backend_id: str) -> None:
        self.request("DELETE", f"/api/v1/backends/{_enc(backend_id)}")

    # ── Sandboxes ─────────────────────────────────────────────────────

    def get_sandbox_config(
        self,
        project_id_or_slug: str,
        *,
        repo_id: int | None = None,
        ref: str | None = None,
    ) -> SandboxRunConfigResponse:
        return self._request_model(
            SandboxRunConfigResponse,
            "GET",
            f"/api/v1/projects/{_enc(project_id_or_slug)}/sandboxes/config",
            params={"repo_id": repo_id, "ref": ref},
        )

    def list_sandboxes(
        self, project_id_or_slug: str, *, limit: int = 25
    ) -> list[SandboxSessionResponse]:
        return self._request_list(
            SandboxSessionResponse,
            "GET",
            f"/api/v1/projects/{_enc(project_id_or_slug)}/sandboxes",
            params={"limit": limit},
        )

    def get_sandbox(self, project_id_or_slug: str, sandbox_id: str) -> SandboxSessionResponse:
        return self._request_model(
            SandboxSessionResponse,
            "GET",
            f"/api/v1/projects/{_enc(project_id_or_slug)}/sandboxes/{_enc(sandbox_id)}",
        )

    def create_sandbox(
        self, project_id_or_slug: str, payload: CreateSandboxSessionRequest
    ) -> SandboxSessionResponse:
        return self._request_model(
            SandboxSessionResponse,
            "POST",
            f"/api/v1/projects/{_enc(project_id_or_slug)}/sandboxes",
            json_body=payload.model_dump(mode="json", exclude_none=True),
        )

    def send_sandbox_input(
        self,
        project_id_or_slug: str,
        sandbox_id: str,
        payload: SandboxInputRequest,
    ) -> SandboxSessionResponse:
        return self._request_model(
            SandboxSessionResponse,
            "POST",
            f"/api/v1/projects/{_enc(project_id_or_slug)}/sandboxes/{_enc(sandbox_id)}/input",
            json_body=payload.model_dump(mode="json"),
        )

    def stop_sandbox(self, project_id_or_slug: str, sandbox_id: str) -> SandboxSessionResponse:
        return self._request_model(
            SandboxSessionResponse,
            "POST",
            f"/api/v1/projects/{_enc(project_id_or_slug)}/sandboxes/{_enc(sandbox_id)}/stop",
        )

    def delete_sandbox(self, project_id_or_slug: str, sandbox_id: str) -> None:
        self.request(
            "DELETE",
            f"/api/v1/projects/{_enc(project_id_or_slug)}/sandboxes/{_enc(sandbox_id)}",
        )

    # ── Interactive Sessions & Agent Sessions ─────────────────────────

    def list_sessions(
        self,
        *,
        scope: str = "everyone",
        state: str = "all",
        project_id: str | None = None,
        limit: int = 100,
    ) -> list[SessionListItem]:
        return self._request_list(
            SessionListItem,
            "GET",
            "/api/v1/sessions",
            params={
                "scope": scope,
                "state": state,
                "project_id": project_id,
                "limit": limit,
            },
        )

    def get_session_item(self, kind: str, session_id: str) -> SessionListItem:
        return self._request_model(
            SessionListItem,
            "GET",
            f"/api/v1/sessions/{_enc(kind)}/{_enc(session_id)}",
        )

    def list_agent_sessions(
        self,
        project_id_or_slug: str,
        *,
        saved_only: bool = False,
        limit: int = 30,
    ) -> list[AgentSessionResponse]:
        return self._request_list(
            AgentSessionResponse,
            "GET",
            f"/api/v1/projects/{_enc(project_id_or_slug)}/agent-sessions",
            params={"saved_only": saved_only, "limit": limit},
        )

    def get_agent_session(
        self, project_id_or_slug: str, session_id: str
    ) -> AgentSessionResponse:
        return self._request_model(
            AgentSessionResponse,
            "GET",
            f"/api/v1/projects/{_enc(project_id_or_slug)}/agent-sessions/{_enc(session_id)}",
        )

    def create_agent_session(
        self, project_id_or_slug: str, payload: CreateAgentSessionRequest
    ) -> AgentSessionResponse:
        return self._request_model(
            AgentSessionResponse,
            "POST",
            f"/api/v1/projects/{_enc(project_id_or_slug)}/agent-sessions",
            json_body=payload.model_dump(mode="json", exclude_none=True),
        )

    def send_agent_session_message(
        self,
        project_id_or_slug: str,
        session_id: str,
        payload: SendAgentSessionMessageRequest,
    ) -> AgentSessionResponse:
        return self._request_model(
            AgentSessionResponse,
            "POST",
            f"/api/v1/projects/{_enc(project_id_or_slug)}/agent-sessions/{_enc(session_id)}/messages",
            json_body=payload.model_dump(mode="json"),
        )

    def update_agent_session(
        self,
        project_id_or_slug: str,
        session_id: str,
        payload: UpdateAgentSessionRequest,
    ) -> AgentSessionResponse:
        return self._request_model(
            AgentSessionResponse,
            "PATCH",
            f"/api/v1/projects/{_enc(project_id_or_slug)}/agent-sessions/{_enc(session_id)}",
            json_body=payload.model_dump(mode="json", exclude_unset=True),
        )

    def stop_agent_session(
        self, project_id_or_slug: str, session_id: str
    ) -> AgentSessionResponse:
        return self._request_model(
            AgentSessionResponse,
            "POST",
            f"/api/v1/projects/{_enc(project_id_or_slug)}/agent-sessions/{_enc(session_id)}/stop",
        )

    def delete_agent_session(self, project_id_or_slug: str, session_id: str) -> None:
        self.request(
            "DELETE",
            f"/api/v1/projects/{_enc(project_id_or_slug)}/agent-sessions/{_enc(session_id)}",
        )

    # ── Users ─────────────────────────────────────────────────────────

    def list_users(
        self, *, status: str | None = None, org_role: str | None = None
    ) -> list[UserResponse]:
        return self._request_list(
            UserResponse,
            "GET",
            "/api/v1/users",
            params={"status": status, "org_role": org_role},
        )

    def get_user(self, user_id: str) -> UserResponse:
        return self._request_model(UserResponse, "GET", f"/api/v1/users/{_enc(user_id)}")

    def delete_invited_user(self, user_id: str) -> None:
        self.request("DELETE", f"/api/v1/users/{_enc(user_id)}")

    def resolve_user_ref(self, user_ref: str) -> str:
        cleaned = user_ref.strip()
        if not cleaned:
            raise CLIError("User reference cannot be empty.")
        if cleaned.startswith("usr_"):
            return cleaned
        needle = cleaned.lower()
        users = self.list_users()
        for u in users:
            if u.id == cleaned or u.email.lower() == needle:
                return u.id
        name_matches = [
            u
            for u in users
            if u.name.lower() == needle
            or (u.preferred_name and u.preferred_name.lower() == needle)
        ]
        if len(name_matches) == 1:
            return name_matches[0].id
        if len(name_matches) > 1:
            raise CLIError(
                f"Ambiguous user name '{cleaned}'; pass user ID (usr_...) or email address."
            )
        raise CLIError(f"User '{cleaned}' not found.")

    # ── Activity Events ───────────────────────────────────────────────

    def list_activity(
        self,
        *,
        project_id: str | None = None,
        seed_id: str | None = None,
        limit: int = 50,
    ) -> list[ActivityResponse]:
        return self._request_list(
            ActivityResponse,
            "GET",
            "/api/v1/activity",
            params={"project_id": project_id, "seed_id": seed_id, "limit": limit},
        )

    # ── Routines ──────────────────────────────────────────────────────

    def list_routines(
        self,
        *,
        project_id: str | None = None,
        enabled: bool | None = None,
        needs_attention: bool = False,
        include_archived: bool = False,
    ) -> list[RoutineResponse]:
        return self._request_list(
            RoutineResponse,
            "GET",
            "/api/v1/routines",
            params={
                "project_id": project_id,
                "enabled": enabled,
                "needs_attention": True if needs_attention else None,
                "include_archived": True if include_archived else None,
            },
        )

    def get_routine(
        self, routine_id_or_slug: str, *, project_override: str | None = None
    ) -> RoutineResponse:
        resolved = self.resolve_routine_ref(routine_id_or_slug, project_override=project_override)
        return self._request_model(
            RoutineResponse, "GET", f"/api/v1/routines/{_enc(resolved)}"
        )

    def create_routine(self, payload: CreateRoutineRequest) -> RoutineResponse:
        return self._request_model(
            RoutineResponse,
            "POST",
            "/api/v1/routines",
            json_body=payload.model_dump(mode="json", exclude_none=True),
        )

    def update_routine(
        self,
        routine_id_or_slug: str,
        payload: UpdateRoutineRequest,
        *,
        project_override: str | None = None,
    ) -> RoutineResponse:
        resolved = self.resolve_routine_ref(routine_id_or_slug, project_override=project_override)
        return self._request_model(
            RoutineResponse,
            "PATCH",
            f"/api/v1/routines/{_enc(resolved)}",
            json_body=payload.model_dump(mode="json", exclude_unset=True),
        )

    def archive_routine(
        self, routine_id_or_slug: str, *, project_override: str | None = None
    ) -> RoutineResponse:
        resolved = self.resolve_routine_ref(routine_id_or_slug, project_override=project_override)
        return self._request_model(
            RoutineResponse, "DELETE", f"/api/v1/routines/{_enc(resolved)}"
        )

    def restore_routine(
        self, routine_id_or_slug: str, *, project_override: str | None = None
    ) -> RoutineResponse:
        resolved = self.resolve_routine_ref(routine_id_or_slug, project_override=project_override)
        return self._request_model(
            RoutineResponse, "POST", f"/api/v1/routines/{_enc(resolved)}/restore"
        )

    def trigger_routine(
        self,
        routine_id_or_slug: str,
        payload: TriggerRoutineRunRequest | None = None,
        *,
        project_override: str | None = None,
    ) -> RoutineRunResponse:
        resolved = self.resolve_routine_ref(routine_id_or_slug, project_override=project_override)
        body = (
            payload.model_dump(mode="json", exclude_none=True)
            if payload is not None
            else {}
        )
        return self._request_model(
            RoutineRunResponse,
            "POST",
            f"/api/v1/routines/{_enc(resolved)}/run",
            json_body=body,
        )

    def list_routine_runs(
        self,
        routine_id_or_slug: str,
        *,
        limit: int = 25,
        project_override: str | None = None,
    ) -> list[RoutineRunResponse]:
        resolved = self.resolve_routine_ref(routine_id_or_slug, project_override=project_override)
        return self._request_list(
            RoutineRunResponse,
            "GET",
            f"/api/v1/routines/{_enc(resolved)}/runs",
            params={"limit": limit},
        )

    def get_routine_run(self, run_id: str) -> RoutineRunResponse:
        return self._request_model(
            RoutineRunResponse, "GET", f"/api/v1/routine-runs/{_enc(run_id.strip())}"
        )

    def get_routine_run_logs(
        self, run_id: str, *, tail: int = 4000
    ) -> RoutineRunLogsResponse:
        return self._request_model(
            RoutineRunLogsResponse,
            "GET",
            f"/api/v1/routine-runs/{_enc(run_id.strip())}/logs",
            params={"tail": tail},
        )

    def cancel_routine_run(self, run_id: str) -> RoutineRunResponse:
        return self._request_model(
            RoutineRunResponse,
            "POST",
            f"/api/v1/routine-runs/{_enc(run_id.strip())}/cancel",
        )
