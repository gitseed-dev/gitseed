# Changelog

All notable changes to **GitSeed** are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html). All packages in the monorepo (`gitseed-common`, `gitseed-core`, `gitseed-runner`, `gitseed-cli`, `gitseed-mcp`, and `web`) share a lockstep `MAJOR.MINOR.PATCH` version (`0.1.x`).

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

