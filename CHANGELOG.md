# Changelog

All notable changes to **GitSeed** are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html). All packages in the monorepo (`gitseed-common`, `gitseed-core`, `gitseed-runner`, `gitseed-cli`, `gitseed-mcp`, and `web`) share a lockstep `MAJOR.MINOR.PATCH` version (`0.1.x`).

---

## [0.1.5] - 2027-01-02

### Added

- **Autonomous Follow-Up Chains & Suggested Follow-Up Seeds (`gitseed-common`, `gitseed-core`, `gitseed-runner`, `gitseed-web`)**: Extended `ExecuteStageOutput` and `ReviewStageOutput` with optional `suggested_follow_ups` (with `priority`, unified with `PlanStageOutput`), added per-project **Follow-up seeds** settings (`suggest` default, `auto_stage`, `auto_chain`, `off`; `max_per_seed` 1–3; `max_chain_depth` 0–20 where `0` = unlimited model discretion), added project-wide duplicate detection in both runner prompts (`existing_project_seeds`) and backend merge hooks (`titles_substantially_match`), and added a **Suggested Follow-Ups** card on `SeedOverviewTab` with 1-click **Plant draft**, **Plant & start**, **Dismiss**, and direct links to planted `#<number>` seeds.
- **Automatic repo spec & ADR synchronization (`gitseed-core`, `gitseed-runner`, `gitseed-web`)**: Added per-project `auto_update_docs_and_adrs` (enabled by default under **Project Settings → Environment & Runner**). Runner stage prompts now auto-discover existing `AGENTS.md`, `CLAUDE.md`, `ARCHITECTURE.md`, `SPEC.md`, `docs/specs/`, and `docs/adr/` files and instruct `@ideator`, `@planner`, `@coder`, and `@reviewer` to consult them and update or add numbered ADRs in the same PR when architecture or contracts change.
- **Live runner activity ticker & `Live logs` shortcut on Seed Detail (`gitseed-web`)**: Added a compact **Live Activity Ticker** inside `SeedGovernanceBanner` while an agent is running, parsing ANSI-stripped progress lines from the 3s `log_tail` heartbeat alongside `Turn N`, an expandable 8-line inline log peek, and 1-click **Live logs** / **View full logs →** navigation to the Runs tab.
- **Project Avatars with interactive cropper & 1-click Git repo import (`gitseed-core`, `gitseed-web`)**: Projects now support custom avatar colors, uploaded images with interactive zoom (`50%`–`300%`, `Fit with margin`) and drag-to-reposition cropping, and 1-click avatar import from connected GitHub/GHE, GitLab, or Bitbucket repositories (`POST /api/v1/projects/{id}/avatar/from-repo`). Scoped projects display their avatar directly in the sidebar project switcher.
- **Resumable sleeping terminal sessions & per-project idle sleep timeout (`gitseed-core`, `gitseed-web`)**: Terminal and Code sessions now support resuming from stopped/sleeping state (reattaching existing workspace volumes/snapshots), added per-project `session_idle_minutes` (with `0` = never auto-sleep), and updated session countdown copy to `sleeps after Nm idle`.
- **Curated project environment presets, expanded stack detection & custom Runner `Dockerfile` generator (`gitseed-core`, `gitseed-common`, `gitseed-web`)**: Added a curated **Project Environment** selector in the Create/Edit Project modal and Project Settings (`Python 3.12`, `Node.js 22`, `Java 21 Maven`, `Java/Kotlin 21 Gradle`, `.NET 9 SDK`, `Go 1.23`, `Rust 1.82`, `Android`, `Swift 6.0`, and `Apple iOS / Xcode` advisories), expanded repository auto-detection to cover Maven (`pom.xml` / `mvnw`), `.NET` (`*.sln`, `*.slnx`, `*.csproj`, `*.fsproj`, `global.json`), Android vs. plain JVM Gradle, and SwiftPM vs. Xcode projects, surfaced live detected-environment badges and Org-Admin `runner_image` overrides, and added a collapsible reproducible Custom Runner `Dockerfile` generator extending `ghcr.io/gitseed-dev/runner`.

### Changed

- **Tier 1 (Core) vs. Tier 2 (Opt-in / Community) runner CLI runtimes (`gitseed-runner`, `ci`, docs)**: Focused default runner builds and release QA on **OpenCode**, **Claude Code**, **Codex**, and **Antigravity**, while keeping **Gemini CLI** and **Grok Build** adapters built-in as opt-in Tier 2 CLIs (`INSTALL_GEMINI_CLI=false`, `INSTALL_GROK_CLI=false` by default in `Dockerfile`, `compose.yaml`, and `Makefile`). Added a **Contributing a Runtime Adapter** guide in `CONTRIBUTING.md`.
- **Redesigned Project Settings & streamlined Project, Seed, and Routine modals (`gitseed-web`)**: Reorganized `ProjectSettingsTab` into a sticky 5-section left-rail layout (`General`, `Repositories`, `Environment & Runner`, `Webhooks & PRs`, `Budgets & Access`) with unified toggle rows; widened Create Project, Seed, and Routine modals with smooth enter/exit transitions, cleaned inconsistent monospace inputs, added A–Z project pickers with a `Recent` badge, and renamed **Push to seed** to **Push to pipeline**.
- **SessionDock pane toggles, resizable split, full-height maximize & inline rename (`gitseed-web`)**: Replaced the `Split` tab with independent `Terminal` and `Code` pane toggles, added a draggable split divider in docked mode, full-height dock maximize, light-mode terminal theming, inline session renaming, and direct session deletion from the dock and Sessions list.
- **Unique non-colliding provider stage agent prefixes & updated model catalog (`gitseed-core`)**: Auto-provisioned stage agents now use distinct provider prefixes (`@openai-*`, `@opencode-*`, `@ollama-*`, `@lmstudio-*`, `@vllm-*`, `@litellm-*`, `@openrouter-*`) to prevent handle collisions, updated the curated AI model catalog, and honored `project.sandbox_config["runner_image"]` during stage execution.
- **Direct `New seed` primary CTA on Overview & Project Detail, Policies cleanup & quieter sidebar (`gitseed-web`)**: Promoted **New seed** and **New session** to separate CTAs on Overview and Project Detail, removed redundant `Enforced / Skipped / All` filter tabs on Policies, and hid the sidebar's `Connected` status badge when the control plane is healthy (showing it only when reconnecting or disconnected).
- **Separated billed API spend from Personal Mode subscription API-equivalent estimates (`gitseed-core`, `gitseed-runner`, `gitseed-web`)**: `SpendTrendCard` and `SeedMetadataSidebar` now separate metered **Billed Spend** (`enforced`), **Est. API-Equiv. (Sub)** (`estimated` Personal Mode CLI OAuth runs), and **Unpriced** local model usage instead of presenting subscription token value as cash spent. Project and seed USD budgets now gate metered API spend by default (unless `enforce_estimated_budgets` is explicitly enabled), and `cli_oauth` token estimation no longer pins `ANTHROPIC_SMALL_FAST_MODEL` to the main model, weights Anthropic prompt-cache writes at `1.25×` and reads at `0.1×`, prices per-model `modelUsage` breakdowns individually, and uses `$5 / $25` per MTok for Claude Opus 4.5 / 4.6.

### Security

- **`gitseed-mcp --stdio` token & workspace `.env` isolation (`gitseed-mcp`)**: `MCPSettings.token` is now a programmatic-only private attribute rather than a case-insensitive environment/dotenv field, preventing generic `TOKEN=...` variables in a developer's shell or target workspace `.env` from overriding `GITSEED_TOKEN`, `GITSEED_API_TOKEN`, or `--token`. `--stdio` mode no longer parses CWD `.env` files, and module-level `app` initialization is lazy.
- **Cross-PR receipt replay protection & Routine Git ref validation (`verify-receipt`, `gitseed-cli`, `gitseed-common`)**: `verify-receipt` and `gitseed receipt verify --pr-url` now bind verification to `receipt.seed.pr_url` (while permitting multi-repo sibling PR URLs attested in `reviewed_commits`) so a signed receipt from an older pull request on the same branch cannot be replayed onto a new pull request or shadow a genuine receipt, `GovernanceReceiptEnvelopeResponse` accepts compacted envelopes without `canonical_json`, and `CreateRoutineRequest.ref`, `UpdateRoutineRequest.ref`, and `TriggerRoutineRunRequest.ref_override` enforce `validate_refname` (with CSV formula-trigger sanitization in `ActivityExportModal`).
- **Post-commit SSE event flushing, key rotation & immediate project stream revocation (`gitseed-core`)**: `activity.record` now buffers SSE and push-relay envelopes until SQLAlchemy `after_commit` (discarding them on `after_rollback`) so membership/visibility checks never observe uncommitted state under `READ COMMITTED`. Project-scoped SSE streams (`?project_id=...`) close immediately when access is revoked and re-verify user/project permissions on heartbeats, and `verify_sse_stream_token` honors `GITSEED_SECRET_PREVIOUS_KEYS`.
- **Kubernetes `NetworkPolicy` DNS scoping & PodSecurity `restricted` hardening (`charts/gitseed`, `gitseed-core`)**: Scoped UDP/TCP port-53 egress rules to `kube-system` across Helm and dynamic namespace `NetworkPolicy` manifests, added `fsGroup: 1000` to spawned Kubernetes Runner Jobs and Sandbox Pods, and blocked `--as-root` sandboxes on `restricted` PodSecurity namespaces unless `allow_root_sandboxes` is explicitly enabled on the compute backend.

### Fixed

- **Antigravity CLI 1.6+ Personal Mode OAuth credential harvesting & session launch (`gitseed-core`, `gitseed-runner`)**: Added `antigravity-oauth-token-unified`, `jetski-standalone-oauth-token-unified`, `antigravity-unified-session`, `antigravity-oauth-token-unified-session`, `jetski-standalone-oauth-token-unified-session`, and `.config/antigravity/credential-user-scope` to the `antigravity` and `gemini` Personal Mode CLI OAuth allowlists, preserved 0-byte `*-unified-session` slot marker files during sign-in harvesting, forced `AGY_CLI_FORCE_FILE_TOKEN_STORAGE=1` across auth/session/stage containers, synchronized CLI and language-server unified token files in `AntigravityAdapter`, and extended post-code-submission harvesting to 25 seconds so Antigravity CLI 1.6+ sign-ins and interactive coding sessions start authenticated.
- **Multi-repo PR readiness & external-merge reconciliation (`gitseed-core`, `gitseed-runner`)**: `check_seed_pull_request_status` now aggregates open/merged state, failing checks, conflicts, and block reasons across all touched repositories instead of returning on the first repository (preventing premature `MERGED` reconciliation when sibling PRs remain open), `merge_seed_branch_into_default` fails closed if an unpinned secondary repo cannot be queried, and runner parallel sub-worktrees are restricted to single-repository workspaces.
- **Session push-to-seed when `Review` is disabled (`gitseed-core`)**: Pushing changes from a live terminal or agent session now advances directly to `Merge` instead of failing seed creation or parking on a disabled `Review` stage when the effective policy disables `Review`, and `draft_push_summary` honors `policy_id`.
- **Merge gate `Approve & Merge` button locked when `seed.blocked_reason` asks for re-approval (`gitseed-web`)**: `isPrMergeBlocked` now checks live `pullRequestStatus` (`state === 'open' && ready_to_merge === false`) rather than locking the button whenever an `awaiting_approval` seed carries an informational `blocked_reason` (such as a post-approval commit requiring re-approval or a local repository merge prompt).
- **Database `ck_seed_blocked_reason` violation when cancelling or reconciling runs (`gitseed-core`)**: Leaving `blocked` or `awaiting_approval` via run cancellation, sibling-run reconciliation, seed resume, or session pushes now clears `seed.blocked_reason` across service paths and a SQLAlchemy `before_flush` invariant listener.
- **Runner `max_turns` exit-code coercion & failed-run token telemetry (`gitseed-runner`)**: Killing an agent CLI at `max_turns` without a written `output.json` now returns a non-zero exit code instead of `0` (preventing a second full CLI pass or placeholder text synthesis), `_StageReporter.fail()` preserves accumulated input/output/context token and turn counts on failed stage runs, and `routine_agent` no longer double-wraps `run_agent_phase`.
- **CLI Named Policy Markdown round-trip & Routine receipt tables (`gitseed-cli`, `gitseed-common`)**: `gitseed get policy <stage> --policy <slug> -o md`, `gitseed apply -f`, and `gitseed edit policy --policy <slug>` now preserve `policy` (`policy_id`) and `allow_second_opinions` instead of overwriting the project/org default policy, `gitseed receipt verify` displays Routine receipt artifact digests, and `compute_next_runs` normalizes naive `after` timestamps as UTC.
- **Helm `scheduler` rollout strategy on shared RWO PVCs (`charts/gitseed`)**: Added `strategy.type: Recreate` to `deployment-scheduler.yaml` to prevent `Multi-Attach` deadlocks on `ReadWriteOnce` `artifacts` PVCs and concurrent dual-scheduler overlaps during rollouts.
- **Session dock editor drafts, live PTY persistence, modals & frontend test build cleanup (`gitseed-web`)**: Lazy-mounted `SessionEditorPane` on first `Code`/`Split` visit and kept both `SessionEditorPane` and `SessionTerminal` mounted across `SessionDock` pane switches and `SessionDetail` artifact views so unsaved code drafts and live PTY connections are preserved, routed `UserInviteBanner` revocations through the confirmation dialog, hydrated `SeedModal` default `autonomy` once settings load (and tracked unadded criterion input in `isDirty`), fixed `GovernanceReceiptModal` staying stuck on `"Refreshing…"` during background polling, and cleaned `.test-dist` before running frontend unit tests.
- **Dropdown dismissal across HeroUI buttons & new-project avatar color flicker (`gitseed-web`)**: Switched outside-click dismissal in `ActionMenu`, `NewSessionMenu`, `SidebarProjectSwitcher`, `SessionDock`, and `SessionDetail` to capture-phase listeners so clicking neighboring buttons or row menus reliably closes prior popovers, and stabilized the initial avatar swatch in `ProjectModal` so it no longer flickers while typing a new project name.

---

## [0.1.4] - 2026-12-31

### Added

- **Require a GitSeed receipt on GitHub pull requests**: A new GitHub Action blocks merging unless the pull request has a valid signed receipt and its latest commit passed Review. See [`docs/receipt-check.md`](./docs/receipt-check.md).
  - Receipts now list the commits that passed Review, in a new optional field. Existing receipts still verify.
  - GitSeed updates the receipt comment by itself after reviews, approvals, session pushes and merges. Before, it changed only when someone synced the pull request.
  - `gitseed receipt verify` has `--commit`, `--repository` and `--base` to require a specific commit, and accepts several public keys in one file.
  - The action pins its own dependencies (`setup-uv` and `github-script`) to commit SHAs, and CI exercises its real `uv run ... gitseed receipt verify` command on valid and tampered receipts.
- **Verifiable releases with build provenance & SBOM attestations (`ci`, `release`)**: `release.yml` now checks lockstep versions across all packages, the Helm chart (`version` and `appVersion`), `compose.yaml`, the Web UI fallback, and `docs/receipt-check.md`, requires a green `CI` workflow run on the release commit, and attaches GitHub build provenance and SPDX SBOM attestations to published GHCR images and the OCI Helm chart (verifiable with `gh attestation verify`).
- **Pinned vendor CLIs and real-binary CI smoke tests (`gitseed-runner`, `ci`)**: Exact npm versions for `@opencode/cli`, `@openai/codex`, `@google/gemini-cli`, and `@anthropic-ai/claude-code` are now pinned in `apps/runner/agent-clis/package.json` (read by `apps/runner/Dockerfile`, overridable via `--build-arg`, and updated by Dependabot). CI smoke-tests real binaries against a local HTTP stub server (blocking for `claude-code`, `codex`, and `opencode`; reported non-blocking for `gemini`).
- **Database model-migration parity test (`gitseed-core`)**: PostgreSQL integration tests now verify `SQLModel.metadata` matches `alembic upgrade head` via `compare_metadata` and include a `blocked` seed through upgrade, downgrade, and re-upgrade.

### Security

- **Approvals now cover exact commits (`gitseed-core`)**: A Review or Merge approval records the seed branch's commit in each repository, and only that commit can be merged. If someone pushes after the approval, the merge stops and the new commits need approval. Automatic merges are limited to the commit that Review examined. GitHub and GitLab enforce this in the merge itself; Bitbucket's API can't, so GitSeed checks just before merging.
  - When upgrading: Merge approvals given before 0.1.4 have no recorded commit, so seeds still waiting for more approvals need them again.
- **Automatic merging ignored the seed's named policy (`gitseed-core`)**: It used the project's default policy, so a seed whose policy needs two approvals could merge after one. CI remediation, session pushes and `finalize` limits now use the seed's policy too.
- **Live session pushes use the runner's full secret rules (`gitseed-core`)**: 26 rules instead of 12, adding Stripe, AWS secret keys, npm, PyPI, Hugging Face and others.
- **Governance receipts show the approved and merged commits, and code pushed from live sessions (`gitseed-core`)**: These are new optional fields. Existing receipts still verify.
- **`blocked_paths` bypass by renaming (`gitseed-runner`)**: Moving a protected file to an unprotected path was not reported as a violation, because Git listed only the new path. Both the old and new paths are now checked.
- **Governance receipts now attest only to enforced Review passes, policies, spend, and auth provenance (`gitseed-core`, `gitseed-common`, `gitseed-cli`, `gitseed-web`)**:
  - `reviewed_commits` and automatic merges now require a current succeeded Review run with `approved=true` (not superseded by a rejecting Review run) or a current human Review `APPROVED` approval. The Merge run's commit is used only when the seed's policy has Review disabled.
  - Manual stage jumps via `advance_seed` are recorded separately under optional `gate_skips` (with actor and `authenticated_with`), never presented as Review approvals.
  - Policy provenance now includes optional `policy.name` and per-stage `policy.stages[]` resolved from current-cycle `APPROVED` approval snapshots → run snapshots → live effective policy, keeping top-level `min_approver_role` and `prevent_self_approval` tied to Merge and `blocked_paths` to Execute. Dead `sandbox_config` approval overrides were removed.
  - Seed and Routine receipts look up disabled inference backends and label unknown backends as `estimated` rather than falling back to the oldest enabled backend; PR comment spend headlines exclude unstarted runs and report `unpriced`, `mixed`, and `none` accurately.
  - Human approvals and gate skips record `authenticated_with` (`web_session` vs. `access_token`), with PAT-sharing risks for IDE agents documented in `SECURITY.md`. Approver names on PR receipts fall back to the user ID instead of an email address.
- **Governance receipts no longer sign fallback values (`gitseed-core`)**: If the policy, backend or task lookup fails, the receipt request now fails instead of signing defaults.
- **Event stream permissions (`gitseed-core`)**: If refreshing a user's project access fails after a membership change, the live event stream now closes and the client reconnects. Before, a removed member could keep receiving that project's events.
- **Personal Mode documentation**: `README.md` and `SECURITY.md` now state that the agent can read a Personal Mode CLI sign-in.

### Changed

- **Two CLI runtime support tiers (`README.md`, `docs/configuration.md`)**: Documented Supported (`claude-code`, `codex`, `opencode`) and Best-effort (`gemini`, `antigravity`, `grok-build`) tiers.
- **Source CLI install & privacy documentation (`README.md`, `PRIVACY.md`)**: Documented verified from-source `gitseed` CLI installation (`uv tool install ./apps/cli --with ./packages/common`), removed PyPI references (not published in 0.1.4), and documented in `PRIVACY.md` that configuring `MOBILE_PUSH_RELAY_URL` sends HMAC-signed event envelopes (including full event `data` payloads) and registered device push tokens to that URL.
- **One path to a first pull request (`gitseed-web`, docs)**: The getting-started steps and the README quickstart now lead with connecting a model, connecting a repository and creating a seed on the Streamlined track.
  - The new seed form shows which approvals the seed will wait for. Workflow track, policy, autonomy and second opinions moved under **Advanced**.
  - Getting started now says that pull requests need a connected GitHub, GitLab or Bitbucket.
- **Cleaner Overview, Receipt Inspector & Web UI polish (`gitseed-web`)**:
  - Overview and Project Overview now hide the **Needs you** and **Agents working** cards when empty (folding "All caught up" into the Overview header status line and counting active sessions & routines alongside running seeds), and show a direct link to Amazon Bedrock / LiteLLM backends in Step 1 onboarding.
  - Seed and Routine Governance Receipt modals now display the new 0.1.4 attestation fields (`policy` name & per-stage rules, `reviewed_commits`, `merge`, `gate_skips`, `session_pushes`, `authenticated_with`, pinned `commit_heads`, and offline `gitseed receipt verify` CLI command), and spend enforcement on the Seed sidebar derives from the seed's own runs rather than unrelated org backends.
  - Added confirmation dialogs for closing a seed, deleting a task (with a warning when it resets an approved plan), suspending a user, and revoking an invitation; clarified the blocked-seed header CTA (`Add $25 & Unblock`); and stopped flagging missing remote Git backends as a setup error for On-Device Local Git users.
- Upgraded Python and web dependencies, including `cryptography` 51, `fastapi` 0.169, `monaco-editor` 0.58, and TypeScript 7.1.
- Moved the web build, runner image, and CI from Node.js 22 to 24, and the image builds to `uv` 0.13. Local development now needs Node.js 24+.
- **Fewer hidden failures (`gitseed-core`, `gitseed-runner`)**: Many errors that were silently ignored are now logged by type, without their message, which could contain credentials. Database errors during budget checks and startup now stop the operation, and the scheduler no longer acts on a run it couldn't lock.
- All mypy checks are now enabled for the whole Python codebase, and most of the longest functions in `gitseed-core` and `gitseed-runner` are split into smaller ones. Repeated queries, model calls, and sandbox and credential setup now use shared helpers.

### Removed

- **Breaking: embedded VS Code Web (`gitseed-core`, `gitseed-web`, Helm chart)**: Live sessions keep the code editor, split view and terminal, and saved VS Code tabs open in the code editor. The `POST .../agent-sessions/{id}/vscode` and `POST .../sandboxes/{id}/vscode` endpoints, the `/api/v1/vscode` proxy and port `8423` are gone. When upgrading:
  - Remove `SANDBOX_PORT`, `SANDBOX_ORIGIN` and `ALLOW_SAME_ORIGIN_VSCODE` from `.env`, and `web.sandboxPort`, `web.sandboxOrigin` and `ingress.sandboxHost` from Helm values. They are ignored if left in place.
  - Remove any reverse proxy, DNS or firewall rule for the VS Code origin.
  - On Docker hosts, remove VS Code helper containers that are still running: `docker ps -aq --filter label=app.gitseed.vscode_sidecar=true | xargs docker rm -f`. The `gitseed-vscode-bundle` volume can be deleted once sessions started before the upgrade are gone.
- **Breaking: the terminal UI (`gitseed-cli`)**: `gitseed tui` and its hidden alias `gitseed dash` are gone. Use the web UI for a live dashboard. All other `gitseed` commands are unchanged.

### Fixed

- **PR receipt comment duplication & oversized rejections (`gitseed-core`)**: `sync_seed_governance_receipt_comment` now paginates comments across GitHub (`Link`), GitLab (`X-Next-Page`), and Bitbucket (`next`), skips uneditable third-party marker comments on all three hosts, compacts the human Markdown summary table when comments exceed 65 KB while keeping the full signed JSON intact, and logs oversized rejections specifically.
- **Finished Merge runs marked as failed when an automatic merge had to wait (`gitseed-core`)**: This happened when the pull request wasn't ready, for example while CI was running, or when the Git provider refused the merge. The database rejected the reason for waiting, so the run's result was lost. The run now stays succeeded, and the seed waits for approval and shows the reason. Includes a database migration.
- **Wrong workflow track on seeds created right after the page opened (`gitseed-web`)**: Until the settings had loaded, the form used Full SDLC instead of the configured default.
- **Text typed during a save was lost in the session code editor (`gitseed-web`)**: Finishing a save discarded anything typed after it started. That text now stays as an unsaved change.
- **Finished runs marked as failed when a refreshed CLI sign-in was rejected (`gitseed-core`, `gitseed-runner`)**:
  - Routine and stage runs using a personal CLI sign-in (most visibly Google Antigravity) could complete their work and then fail with `422 Unprocessable Entity` on `routine-complete` or `complete`. A rejected sign-in refresh no longer discards the run's result: the credentials are still refused, and the run log says why.
  - Antigravity and Gemini settings files are no longer checked as credentials when a run returns them, so refreshed tokens sent alongside them are saved.
  - Runner errors for rejected completion reports now include the server's reason.
- **Agent runtimes that no longer worked with current CLI releases (`gitseed-runner`, `gitseed-core`)**:
  - **Codex** failed to start because recent releases removed `--full-auto`. It now runs with `--dangerously-bypass-approvals-and-sandbox`: Codex's own sandbox can't run inside GitSeed's locked-down containers, which already isolate the agent.
  - **Grok Build** failed to start with the official xAI CLI. The adapter now uses its real flags, writes `~/.grok/config.toml` (model endpoint and MCP servers), and streams structured output for logs and token counts. Sign-in uses a device code, and pasted sign-ins are stored in `~/.grok/auth.json`; ones saved earlier are migrated during a run. The unofficial `grok-cli` package is no longer supported. Local runner builds now include Grok by default (`INSTALL_GROK_CLI=false` to skip it); published images still omit it.
  - **Gemini CLI** refused to start with an API key or gateway (`Invalid auth method selected`).
  - **Antigravity** runs now show readable logs and record token usage.
- **Refreshed personal CLI sign-ins that were lost (`gitseed-runner`, `gitseed-core`)**:
  - OpenCode 2 keeps refreshed tokens in its own database; they are now read back after each run.
  - Sign-in files from current Codex, Grok, Claude Code and OpenCode releases are no longer rejected because of their layout. Executable settings are now refused at any depth, and a run still can't switch the signed-in account.
  - Failed stage runs now save refreshed sign-ins too.
- **Code editor (`apps/web`)**: Stopped false TypeScript and JavaScript errors, such as unresolved imports. Syntax errors are still reported.
- **Live sessions, multi-repo merges & Web UI reliability (`gitseed-web`, `gitseed-core`, `gitseed-runner`)**:
  - Resuming a sleeping Coding Agent session while on the `Code` pane now wakes the container instead of rendering a blank pane; `SessionTerminal` queues `Run tests` input until the WebSocket opens; docked editors respect agent turn locks; and `SeedChangesTab → Run in sandbox` opens a terminal session directly on the seed's branch.
  - Multi-repo seeds touching a subset of repositories now skip untouched repos during merge instead of aborting half-merged, and GitLab/Bitbucket non-2xx merge rejections fail with `Conflict` rather than falling back to direct Git push.
  - The `verify-receipt` action now verifies Ed25519 signatures before ranking PR comments so unsigned comment floods cannot eclipse genuine receipts, and PR receipt comment sync skips spoofed marker comments and aborts instead of posting duplicates if listing comments fails.
  - Fixed `SeedGovernanceBanner` displaying merge-wait reasons, merge conflicts, and local-repo copy cleanly; fixed `Review` and Streamlined `Spec & plan` gate labels; and fixed `GrokBuildAdapter` default-model gateway routing and `agy`-backed Gemini stream parsing.
- **Pre-release `0.1.4` audit hardening (`ci`, `helm`, `compose`, `gitseed-core`, `gitseed-runner`, `gitseed-cli`, `gitseed-mcp`, `gitseed-web`)**:
  - Fixed `release.yml` Helm OCI provenance/SBOM publishing (added GHCR Docker registry login before OCI attestations and switched chart SBOM scan from `path:` to `file:`), honored `.env` `RUNNER_IMAGE` and version build args in `compose.yaml`, and fixed Helm `persistence.artifacts.accessMode`, RWO `api` `Recreate` rollout strategy, and `egressProxy.allowlist` / `allowlistExtra` config values.
  - Hardened `verify-receipt` (`verify.cjs`) to canonicalize compacted >65 KB receipts (omitted `canonical_json`) and verify `algorithm` and `key_id` before signature deduplication; hardened PR receipt comment sync to verify comment ownership so third-party replayed comments are never patched in place; and made `gitseed receipt verify` skip malformed PEM blocks and try all pinned keys when `key_id` is omitted.
  - Fixed multi-repo automatic merges via `get_reviewed_commit_heads` skipping untouched repositories cleanly; closed two-step and sibling-path Personal Mode CLI OAuth account-switching bypasses; locked task mutations on `merged` and `closed` seeds; removed unused clone credentials from `get_runner_finalize_context`; added IPv4-preferred multi-IP fallback to `egress_proxy`; and aligned routine Bitbucket push auth with seed merges.
  - Hardened runner `finalize` to fetch finalize context before reading agent results, validate empty `stage_output` before pushing, skip workspace FIFOs/sockets and pre-check sparse files against `max_file_bytes`, fail closed on routine prepare/missing `base_sha` with `409` retries, and spill >96 KB prompts to `.gitseed/prompt.md` across stage and routine runs.
  - Fixed React Rules-of-Hooks crashes in `ActivityExportModal` and `ProjectsView` (and enabled `react-hooks/rules-of-hooks` in `web` lint), fixed `SlideOverDrawer` nested Escape detection with HeroUI modals, unlocked Specification & Acceptance Criteria editing at the Streamlined `Spec & Plan` gate, isolated Monaco `ITextModel` undo stacks & JSX syntax parsing per file, kept `SessionEditorPane` mounted across pane switches, preserved open Governance Receipt modals during polling/SSE with a refresh banner, made `SeedGovernanceBanner` commit- and `blocked_reason`-aware, fixed Viewer `+ New` / narrow-viewport dock / fullscreen `Escape` / `OperatorReviewPanel` filter traps, and added loading guards to `"Run in sandbox"`.
  - Fixed `gitseed apply` ignoring `policy:` frontmatter, `gitseed get policy -o md --policy`, missing-file/`$EDITOR` CLI error handling, `ses_...` help text, `MCPSettings.GITSEED_VERSION` defaulting to `"dev"`, and `gitseed-mcp --stdio` quickstart docs.

---

## [0.1.3] - 2026-12-12

### Added

- **Per-Gate Approver Roles & Compressed SDLC Presets (`gitseed-core`, `gitseed-common`, `gitseed-cli`, `apps/web`)**:
  - Added optional `role_preset` (`product_designer`, `product_architect`, `product_engineer`, `feeder`, `custom`) and per-stage `allowed_stages` gate scopes on `ProjectMember` while keeping `OrgRole.ADMIN` for platform administration and preserving 100% legacy `0.1.2` behavior whenever `allowed_stages IS NULL`.
  - Added preset and interactive per-stage gate pill pickers in `ProjectMembersTab`, approval capability checks in `SeedGovernanceBanner`, and `gitseed member list|add|update|remove` CLI commands.
- **Streamlined Workflow Track (`gitseed-core`, `gitseed-common`, `gitseed-cli`, `gitseed-mcp`, `apps/web`)**:
  - Introduced `WorkflowTrack` (`streamlined | full | fast_track`), configurable at the Organization (`OrgSettings.default_workflow_track`), Project (`sandbox_config["default_workflow_track"]`), and Seed (`Seed.workflow_track`) levels.
  - `streamlined` executes all 5 SDLC stages with 2 human stops instead of 4: it fuses `Ideate → Plan` in a single warm container pass into a combined **Spec & Plan Stage Gate** (locking `seed.specification` upon Plan approval) and auto-advances `Review → Merge` when `@reviewer` returns `approved=True`. Brand-new `0.1.3` deployments default to `streamlined`, while existing `<= 0.1.2` upgraded databases retain `full` automatically.
- **Higher-Level Named Policies & Per-Seed Policy Selection (`gitseed-core`, `gitseed-common`, `gitseed-cli`, `gitseed-mcp`, `apps/web`)**:
  - Introduced top-level `PolicyDefinition` (`plc_...`, e.g., `Default`, `Local`, `Frontier`, `Amazon Bedrock`) grouping 5 stage rules, multi-policy project attachments (`ProjectPolicy` with per-project default selection and per-policy stage overrides), automatic Policy creation/sync during inference backend auto-provisioning, and a conditional `Policy` selector on `SeedModal`, `gitseed create seed --policy`, and MCP `create_seed` / `update_seed` (`list_policy_definitions`, `get_policy_definition`, `update_project_attached_policies`).
- **Amazon Bedrock End-to-End Inference Backend (`gitseed-core`, `apps/web`)**:
  - Added first-class `provider = "bedrock"` inference backend support across **Bearer API Key** (`AWS_BEARER_TOKEN_BEDROCK`), **IAM Access Keys** (SigV4 + optional `aws_session_token` & `aws_role_arn`), and **Ambient IAM Role** (EKS IRSA / Pod Identity / EC2 instance profile) with regional foundation model & inference profile discovery, LiteLLM Proxy routing (`bedrock/<model_id>`) for enforced USD `max_budget` virtual keys (`sk-gsr-...`) with zero AWS credentials exposed to `agent` containers, and auto-provisioned `@bedrock-*` stage agents + `Amazon Bedrock` Policy.
- **Routine Continuity via Previous Run Artifacts (`gitseed-core`, `gitseed-runner`, `gitseed-common`, `gitseed-mcp`, `apps/web`)**:
  - Added `Routine.include_previous_artifacts` (default `True`), automatically hydrating `/workspace/.gitseed/previous_artifacts/` (`0o444` read-only) from the most recent succeeded artifact-producing run of the same routine across `no_repo`, `read_only`, and `branch_pr` workspace modes, enriching `routine_context.json` and prompts with historical artifact manifests, and exposing `list_routine_run_artifacts` and `get_routine_run_artifact` in `gitseed-mcp` (expanding the catalog from 74 to 79 annotated tools, including scoped `gsa_` read access).
- **Interruptible `@coordinator` Turns & Live Run Log Auto-Tail (`gitseed-core`, `gitseed-common`, `gitseed-cli`, `apps/web`)**:
  - Added `request_id` tracking, client-disconnect & Valkey pub/sub cancellation (`POST /api/v1/agents/coordinator/cancel`), an inline/footer `Stop` button + `Esc` interruption (restoring the draft prompt) in the `⌘K` `CommandPaletteModal` (`Ask` and `Brainstorm`), and `Esc` / `z` cancellation in `gitseed tui`.
  - Added `useAutoTailScroll` across `SeedRunsTab` (Structured & Raw logs) and `RoutineRunInspector`, defaulting active runs to **Pinned** at the bottom with hysteresis auto-unpin on manual scroll-up and a floating `Follow live output` pill.

### Security

- **Evasion-Hardened `finalize` Diff Secret Scanner (`gitseed-runner`)**:
  - Expanded `scan_diff_for_secrets` in `gitsafe.py` to detect Stripe (`sk_live_`, `rk_live_`, `whsec_`), database/broker connection URI passwords (Postgres, MySQL, MongoDB, Redis/Valkey, AMQP with template/localhost dev-fixture filtering), Amazon Bedrock (`ABSK...`), AWS secret assignments, HuggingFace, Groq, Perplexity, Replicate, SendGrid, DigitalOcean, Supabase, npm, PyPI, and Linear credentials.
  - Added normalization and decoding passes for intra-line/cross-line string literal splitting, `\xHH` / `\uHHHH` escapes, reversed literals, character-code arrays, and 1–2 level Base64 / URL-safe Base64 / hex-encoded secrets (`<350 ms` on 50,000 added lines), plus optional `gitleaks` second-layer verification in `finalize` when `gitleaks` is installed in a custom runner image.

### Changed

- **December 2026 Inference Model Catalog Refresh (`gitseed-core`, `apps/web`)**:
  - Added newly released models across OpenAI / Codex (`gpt-6.3-astra`, released Dec 11, 2026) and Amazon Bedrock (`us.anthropic.claude-sonnet-5-5` as default, `us.anthropic.claude-opus-5-5`, `us.anthropic.claude-fable-5-2`, `us.anthropic.claude-haiku-5-5`, AWS re:Invent 2026 `amazon.ergo-1.0` & `us.amazon.nova-2-lite-v1:0`, `deepseek.v3.2`, and `us.meta.llama4-scout-17b-instruct-v1:0`).
  - Added Anthropic's late-Nov 2026 retirements/deprecations (`claude-sonnet-4-5`, `claude-sonnet-4-5-20250929`, `claude-opus-4-5`, `claude-opus-4-5-20251101`, `claude-opus-4-8-fast`) and legacy Bedrock Claude 3.x / Titan / Llama 2-3.1 slugs to discovery exclusion filters, and auto-migrated persisted retired Anthropic, OpenAI (Dec 11 `gpt-5*` / `o3*`), Gemini (`gemini-2.5-*` / `gemini-4-argon`), Bedrock, and xAI slugs in Alembic migration `e5a1c3f70912`.
- **Dependency & CI Action Maintenance**: Upgraded GitHub Actions (`actions/checkout@v6`, `actions/setup-python@v6`, `actions/setup-node@v6`, `docker/setup-qemu-action@v4`, `docker/setup-buildx-action@v4`, `docker/login-action@v4`, `docker/metadata-action@v6`, `docker/build-push-action@v7`), Python workspace dependencies (`uv.lock`), and Web UI packages (`pnpm-lock.yaml`).

---

## [0.1.2] - 2026-12-06

### Added

- **Scheduled & On-Demand Agent Routines (`gitseed-core`, `gitseed-runner`, `gitseed-common`, `gitseed-mcp`, `gitseed-cli`, `apps/web`)**:
  - Added project-scoped and organization-wide `Routine` (`rtn_...`) and `RoutineRun` (`rrn_...`) orchestration for cron-scheduled (`cronsim`) and parameterized on-demand agent jobs (`read_only`, `branch_pr` with automated PR/MR creation, or `no_repo` workspace modes) with configurable `max_attempts` automatic retries running through the 3-phase container broker without cluttering the Seed board.
  - Added optional built-in `gitseed-mcp` runtime injection powered by short-lived, project-scoped `gsa_` tokens (`read_only` or `triage_write` allowlists) with operator-controlled **Staged** vs. **Auto-Start** Seed creation (`seed_start_mode`) and locked `max_seeds_per_run` governance caps.
  - Shipped 5 built-in Routine starter templates (**Security & CVE Sweep**, **Docs & Spec Drift Check**, **Failed Run Triage**, **Receipt Audit**, and **Weekly Engineering Digest**), Ed25519-signed routine execution receipts (`gitseed.routine_receipt.v1` / `GET /api/v1/routine-runs/{run_id}/receipt`), carryover memory provenance, full Web UI management (`Routines` view & project tab, `RoutineDrawer`, `RunNowModal`, `RoutineReceiptModal`), `gitseed routine ...` CLI commands, `[5] Routines` TUI view, and 9 new MCP tools (expanding `gitseed-mcp` from 65 to 74 annotated tools).
  - Added `/workspace/.gitseed/artifacts/` collection, storage, and CSP-isolated sandboxed inline preview + download (`RoutineRunArtifactsSection`) for dynamic HTML dashboards (`<iframe sandbox="allow-scripts" srcDoc>`), CSV/JSON datasets, Markdown digests, and charts, plus per-finding **Ignore** / **Undo** and run-level **Mark reviewed** acknowledgment so triaged findings clear `Needs Attention` badges without losing historical audit records.
- **Full Agent Usage Visibility (`gitseed-core`, `gitseed-common`, `apps/web`)**:
  - Surfaced complete per-agent usage summaries (`org_stages`, `project_overrides`, active `routine_count` / `routine_names`, and interactive `session_count`) across `GET /api/v1/agents`, `AgentsView`, and agent drawers.

### Changed

- **Late-2026 Runner & Cloud Model Catalog Refresh (`gitseed-core`, `gitseed-runner`, `apps/web`)**:
  - Added newly released frontier and lightweight models across OpenAI / Codex (`gpt-6.2-sol`, `gpt-6.2-astra`, `gpt-6.1-terra`, `gpt-6-luna`, `gpt-5.4-mini`), Anthropic / Claude Code (`claude-fable-5-2` plus `sonnet` / `opus` / `fable` / `haiku` CLI aliases), and Google Gemini / Antigravity (`gemini-4-neon`, `gemini-3.5-flash-lite`, plus Antigravity Claude 5.5 tiers).
  - Removed retired and sunsetting models (`gemini-4-argon`, `gemini-3.5-flash`, `gemini-3.1-pro`, `gemini-3.1-flash-lite`, `gemini-2.5-*`, `gpt-5.2*`, `gpt-5.3-codex`, `o3*`, `claude-3-*`, `grok-code-fast-1`) from default catalogs, live `/v1/models` discovery filters, and model refresh merges, added Alembic migration `d4e8f9a10b23` to upgrade persisted backend and agent model slugs automatically, and aligned fallback token pricing and CLI OAuth model prefix normalization across `opencode`, `claude-code`, `codex`, and `grok-build`.

### Fixed

- **Empty (0-Commit) Repository Stage & Routine Execution (`gitseed-runner`, `gitseed-core`)**: Supported unborn repositories end-to-end across `prepare` (`UNBORN_REPO_SHA`), `finalize` (`GIT_EMPTY_TREE_SHA` secret scanning and atomic `--allow-empty` default-branch bootstrap before pushing feature branches), and cloud/local merge resolution.
- **Claude Code & Authoritative Context Window Tracking (`gitseed-runner`, `gitseed-core`, `apps/web`)**: Prevented Claude Code's cumulative end-of-session `result.usage` sum from overwriting per-turn context token counts, surfaced live CLI `modelUsage[*].contextWindow` limits, queried LiteLLM `/model/info` `max_input_tokens` instead of hardcoded model-substring guesses, and suppressed percentage labels when token counts exceed reported bounds.
- **Helm `NetworkPolicy`, Compose Healthchecks & TUI Terminal Hardening (`charts/gitseed`, `compose.yaml`, `scripts/init.*`, `gitseed-cli`)**: Extended Kubernetes runner `NetworkPolicy` isolation to `routine` workloads, verified `PONG` and read-only TCP auth in Compose Valkey/PostgreSQL healthchecks without mutating live container state during non-default `init` runs, and enforced `SafeConsole` escape-sequence sanitization across all TUI views.
- **Seed Detail & `SessionDock` Responsive Polish (`apps/web`)**: Portal-rendered `+ New`, `Second opinion`, and `More` menus above `SessionDock`, separated collapsible `Suggested Follow-Up Seeds` from the sticky governance bar with one-click pin/unpin & compact controls, and refined narrow/MacBook wrapping and truncation across `SeedDetail` steppers and `SeedOverviewTab` headers.

---

## [0.1.1] - 2026-11-29

### Changed

- **OpenCode 2.x Runtime Upgrade & Dynamic Google CLI Tier Routing (`gitseed-runner`)**:
  - Upgraded the runner sandbox image from legacy `opencode-ai` (v1.x) to `@opencode/cli` (`>=2.0.0 <3.0.0`) and Claude Code `>=2.0.0 <3.0.0` with build-time binary verification.
  - Migrated `OpenCodeAdapter` to the OpenCode 2.0 configuration schema (`providers`, ordered `permissions` rules covering `shell` and `external_directory`, `mcp.servers` with `codemode: true` tool composition, `~/.config/opencode/cli.json`, and `OPENCODE_DISABLE_AUTOUPDATE=true`).
  - Updated `_normalize_google_cli_model()` so `agy` and `gemini` pass native dynamic tier aliases (`pro`, `flash`, `flash-lite`) and let `default`/`inherit`/`auto` resolve the CLI's current-generation default model rather than hardcoding `gemini-2.5-*`.

### Fixed

- **Antigravity CLI (`agy`) Multi-Repo & Flag Compatibility (`gitseed-runner`)**: Dropped the unsupported `--max-turns` CLI flag (enforcing turn limits on the `stream-json` event stream instead) and added `--add-dir` for multi-repository and worktree workspaces.
- **Review Stage Implementation Plan Context (`gitseed-runner`)**: Included the approved implementation `plan` alongside the locked `specification` and `acceptance_criteria` in the `review` stage prompt.
- **Standalone `gitseed-cli` Packaging & Dynamic Version Synchronization (`gitseed-cli`, `gitseed-mcp`, `apps/web`)**: Declared an explicit `click>=8.1.0` dependency, lazy-loaded `click.edit` for standalone installs, and wired CLI/MCP `User-Agent` headers and Web UI version labels dynamically.
- **Secondary Inference Backend Agent Provisioning (`gitseed-core`)**: Ensured secondary inference backends reliably auto-provision and reconcile their 5 SDLC stage agents.
- **Release & Lockfile Build Hygiene (`ci`, `apps/web`)**: Ignored `uv`-generated `dist/.gitignore` during PyPI wheel/sdist verification in `release.yml`, grouped Dependabot minor/patch PRs to avoid lockfile churn, and aligned frontend dependency specifiers with `pnpm-lock.yaml`.

---

## [0.1.0] - 2026-11-11

### Added

- **5-Stage Governed SDLC, Fast-Track Pipeline & Signed Governance Receipts (`gitseed-core`, `gitseed-common`)**:
  - End-to-end orchestration across `Ideate → Plan → Execute → Review → Merge` with automatic specification locking once `Ideate` is approved, plus **⚡ Fast-Track to Code** (`Execute → Review → Merge`).
  - Parallel **Multi-Model Second Opinions** (up to 3 concurrent agent runs per stage) with side-by-side comparison and selection.
  - **Ed25519-Signed Governance Receipts (`gitseed.receipt.v1`)** attached to pull requests and verifiable offline via `gitseed receipt verify`, with explicit `enforced` vs. `estimated` spend classification and `run.output["trusted"]` broker verification.
  - Database-enforced PostgreSQL invariants (`CheckConstraint`s and partial indexes) across 23 tables with automated Alembic migrations on startup.
- **3-Phase Broker Container Runner & 6 CLI Runtime Adapters (`gitseed-runner`)**:
  - **Untrusted Agent, Trusted Broker (`prepare` → `agent` → `finalize`)** container split on Docker and Kubernetes (`batch/v1` `Job`): `prepare` clones repositories and strips credentials/hooks; `agent` executes coding CLIs with zero Git tokens behind an SSRF-hardened `egress-proxy`; `finalize` mounts `/workspace:ro`, stages changes into a fresh clean `.git` directory outside `/workspace`, enforces `blocked_paths` and added-line secret scanning, and pushes via `--force-with-lease`.
  - First-class adapters for `opencode`, `claude-code`, `codex`, `antigravity`, `gemini`, and `grok-build` with live `@agent` steering (`--continue`), parallel in-container `git worktree` task execution, and `synthesized_via` provenance tracking.
  - Support for owner-bound **Personal Mode CLI OAuth subscription bundles** (`cli_oauth`), cloud BYOK APIs via **LiteLLM** virtual keys with hard USD spend caps, and local open-weight models (**Ollama**, **vLLM**, **LM Studio**).
- **Web Control Plane, Docked Sessions & Isolated VS Code Web (`apps/web`, `gitseed-core`)**:
  - React 19 + TypeScript + Tailwind CSS v4 dashboard with guided 1-click onboarding, inline diff review comments, `⌘K` `@coordinator` drawer, and short-lived token-authenticated SSE streams.
  - Persistent `SessionDock` featuring `tmux`-backed `xterm.js` browser PTY terminals, Monaco file editor, and cookie-isolated **VS Code Web (`openvscode-server` on dedicated `:8423` `SANDBOX_ORIGIN`)**.
- **Multi-Repo Cloud PRs, Self-Healing CI & Local Folder Git Sync (`gitseed-core`)**:
  - Automated PR/MR creation, CI check/pipeline inspection, review comment sync, and API merge across **GitHub** (including 1-Click GitHub App Manifest flow), **GitLab**, and **Bitbucket**.
  - Inbound GitHub/GitLab webhooks for issue-to-Seed triggers, PR `@agent` comment steering, and self-healing CI failure remediation.
  - Zero-remote **Local Folder** Git Smart HTTP bare repository hosting with refname validation and sanitized `post-receive` working-tree auto-stash and fast-forward sync.
- **Developer CLI, Interactive TUI & 65-Tool MCP Server (`gitseed-cli`, `gitseed-mcp`)**:
  - `gitseed` CLI and split-pane terminal UI (`gitseed tui`) for seed management, offline Ed25519 receipt verification (`gitseed receipt verify`), log streaming, approvals, and `@coordinator` queries.
  - `gitseed-mcp` server exposing 65 annotated tools (`readOnlyHint`, `destructiveHint`, `openWorldHint`), 5 resources, 2 resource templates, and 4 prompts over `stdio`, Streamable HTTP (`POST /mcp`), and SSE.
- **Security, Cryptography & Kubernetes Production Hardening**:
  - Fail-closed startup secret validation (`make init`), `HKDF-SHA256` Fernet key derivation with `MultiFernet` zero-downtime key rotation (`GITSEED_SECRET_PREVIOUS_KEYS`), and Ed25519 receipt signing key rotation support.
  - Restricted `docker-socket-proxy` isolation, SSRF-hardened `egress-proxy` (blocking RFC 1918 private networks, loopback, and `169.254.169.254/32` cloud metadata after DNS resolution), Kubernetes `NetworkPolicy` egress isolation, `automountServiceAccountToken: false`, `PidsLimit: 512`, `CapDrop: ALL`, and `no-new-privileges`.
  - Adversarial red-team verification suite (`test_evil_agent_redteam.py`) covering 10 untrusted-agent attack vectors.

---

> **License Note**: Source code in `gitseed-dev/gitseed` (`core`, `runner`, `web`, `cli`, `mcp`, `common`) is licensed under the [Apache License, Version 2.0](./LICENSE) (see [`NOTICE`](./NOTICE) and [`TRADEMARKS.md`](./TRADEMARKS.md)).

