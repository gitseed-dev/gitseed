<div align="center">

<img src="./apps/web/public/gitseed-logo.svg" alt="GitSeed Logo" width="72" height="72" />

# GitSeed

<h3>Your agents write the code. They never get your Git keys.</h3>

GitSeed is a self-hosted, open-source control plane for AI coding agents. It runs **OpenCode**, **Claude Code**, **Codex**, and **Antigravity** (plus opt-in **Gemini CLI** and **Grok Build**) in sandboxed containers with no Git credentials. A read-only broker scans diffs for secrets and blocked paths, then opens the PR once you approve. Every PR carries an Ed25519-signed&nbsp;receipt.

Apache 2.0 · zero telemetry · Cloud APIs, Amazon Bedrock, Personal Mode, or air-gapped with Ollama/vLLM

[![CI](https://github.com/gitseed-dev/gitseed/actions/workflows/ci.yml/badge.svg)](https://github.com/gitseed-dev/gitseed/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/gitseed-dev/gitseed?color=5FD6C6&label=Release)](https://github.com/gitseed-dev/gitseed/releases)
[![License: Apache-2.0](https://img.shields.io/badge/License-Apache_2.0-5FD6C6.svg)](./LICENSE)
[![Python 3.12+](https://img.shields.io/badge/Python-3.12+-3776AB.svg)](./pyproject.toml)

[**Quickstart**](#quickstart) · [**Why GitSeed?**](#why-gitseed) · [**How It Works**](#how-it-works-the-5-stage-sdlc) · [**Security**](#broker-enforced-security--signed-governance-receipts) · [**CLI**](#developer-cli-gitseed) · [**MCP Server**](#mcp-server-gitseed-mcp) · [**Architecture**](#architecture--monorepo-layout) · [**Concepts**](./docs/concepts.md) · [**Configuration**](./docs/configuration.md)

</div>

<p align="center">
  <img src="./docs/assets/gitseed-demo.gif" alt="GitSeed Demo — 5-Stage Governed AI Coding Pipeline" width="100%" />
</p>

---

## Quickstart

**Prerequisites:** Docker 24+ with Compose v2, ~4 GB RAM, and ~6 GB free disk space (pulls pre-built multi-arch images from GHCR with OpenCode and Codex; no cloud account or external Git host required).

```bash
git clone https://github.com/gitseed-dev/gitseed.git && cd gitseed
./scripts/init.sh             # or `make init` (Windows PowerShell: .\scripts\init.ps1)
docker compose up -d          # pulls GHCR images; starts Web UI (:8421), API (:8420), MCP (:8422), LiteLLM & Postgres
```

> **Pre-built images vs. optional local build:** `docker compose up -d` pulls pre-built GHCR images containing **OpenCode** and **Codex**, so **all** model APIs (Anthropic, OpenAI, Gemini, Amazon Bedrock, xAI, Ollama/vLLM) work out of the box. Because proprietary vendor CLI binaries cannot be redistributed in public registry images, run `docker compose build runner-image && docker compose up -d` if you also want native **Claude Code** (`claude`) and **Antigravity** (`agy`) baked into your local runner. Opt-in community runtimes (**Gemini CLI**, **Grok Build**) are disabled by default to keep builds fast and can be enabled via `INSTALL_GEMINI_CLI=true` / `INSTALL_GROK_CLI=true` (see [Runner CLI Runtimes](./docs/configuration.md#runner-cli-runtimes-and-custom-image-builds)).

### First 60 Seconds in the UI

1. **Sign in at [`http://localhost:8421`](http://localhost:8421)** using the `admin@gitseed.local` credentials printed by `./scripts/init.sh` / `make init` (or set `GITSEED_ADMIN_PASSWORD` in `.env` beforehand).
2. **Connect a Model & Repo (1-Click Wizard)**:
   - Pick an API key (Anthropic, OpenAI, Gemini, xAI), **Amazon Bedrock** (API key, IAM keys, or ambient IAM role), local **Ollama / vLLM**, or single-user **Personal Mode CLI OAuth**. This automatically provisions all 5 stage agents (`@ideator`, `@planner`, `@coder`, `@reviewer`, `@merger`), `@coordinator`, and a matching **Named Policy**.
   - Connect Git via **1-Click GitHub App**, GitLab/Bitbucket token, or point directly at a **Local Folder** on disk (no PRs without a Git host).
3. **Plant Your First Seed**: Create a project, describe a change, and click **Create & start**. On the default **Streamlined** track you approve twice: the **Spec & Plan**, then the **Merge**. In between, `@coder` writes the code, GitSeed opens the PR, and `@reviewer` checks it.

From there, try **Full SDLC** or **⚡ Fast-Track**, compare **2–3 parallel model opinions**, schedule a **Routine**, or click **`+ New ▾`** for a live Coding Agent chat, Browser PTY terminal, or code editor session.

| Area | Status |
| :--- | :--- |
| **Docker Compose, Web UI, 3-phase broker, receipts** | Stable |
| **Core CLI runtimes (`opencode`, `claude-code`, `codex`, `antigravity`)** | **Tier 1 (Core)** — primary focus & release QA (`opencode`, `codex` in GHCR image; `claude-code`, `antigravity` via `docker compose build runner-image`) |
| **Opt-in / community CLI runtimes (`gemini`, `grok-build`)** | **Tier 2 (Opt-in)** — adapters built in, CLI binaries off by default (`INSTALL_GEMINI_CLI=true` / `INSTALL_GROK_CLI=true`). Want to add or maintain a runtime adapter? See [Contributing a Runtime Adapter](./CONTRIBUTING.md#contributing-a-runtime-adapter). |
| **Helm chart (`charts/gitseed`)** | Beta (`oci://ghcr.io/gitseed-dev/charts/gitseed` — see [Deployment & Port Map](./docs/configuration.md#4-deployment-ports-and-contributor-setup)) |
| **Pre-built registry images** | Published on GHCR (`ghcr.io/gitseed-dev/gitseed`, `ghcr.io/gitseed-dev/runner`) |

---

## Why GitSeed?

**Why not just run `claude`, `codex`, or `opencode` on your laptop?** Local CLIs are great for interactive work, but they run on your host OS with your SSH keys, cloud credentials, and Git push access, and they leave no verifiable record of what ran or who approved it. GitSeed runs those same CLIs in isolated containers where agents never see your Git credentials:

- **Untrusted Agent, Trusted Broker (`prepare` → `agent` → `finalize`)**: Coding agents run with zero Git credentials behind an SSRF-hardened `egress-proxy`; a separate read-only `finalize` container enforces `blocked_paths` and evasion-hardened diff secret scanning (catching provider/Stripe keys, credentialed DB URIs, split literals, and Base64/Hex secrets) before pushing.
- **Ed25519-Signed PR Governance Receipts**: Every Pull Request receives a cryptographically signed receipt (`gitseed.receipt.v1`) attesting to the locked spec, models, spend mode, security scans, and human approvals, verifiable offline via `gitseed receipt verify`. Approvals cover exact commits, and a [GitHub Action](./docs/receipt-check.md) can block any PR whose latest commit hasn't passed Review.
- **5-Stage Rigor Without 5-Gate Friction (`Streamlined` · `Full SDLC` · `⚡ Fast-Track`)**: Run **Streamlined** by default (all 5 stages with just **2 human gates**: a fused **Spec & Plan Gate** and final **Merge**, auto-advancing clean `@reviewer` passes), **Full SDLC** (4 gates), or **⚡ Fast-Track** (`Execute → Review → Merge`).
- **Autonomous Follow-Up Chains & Living Specs/ADRs**: Instead of one context-bloated agent loop dumping everything into a single PR, each Seed completes a fresh multi-agent cycle (`@ideator → @planner → @coder → @reviewer → @merger`) that keeps `AGENTS.md`, specs, and `docs/adr/` in sync, then surfaces, auto-stages, or **autonomously chains** into the next linked follow-up Seeds — with project-wide duplicate detection, configurable branching & depth caps (or unlimited model discretion), and Policy gates + USD budgets enforced at every hop.
- **Scheduled Routines with Artifact Continuity**: Run cron (`cronsim`) or 1-click agent jobs (nightly security sweeps, dependency audits, backlog triage) with read-only access to prior run artifacts (`/workspace/.gitseed/previous_artifacts/`) for delta reporting and scoped **GitSeed MCP** Seed creation.
- **Named Policies & Per-Gate Approver Roles**: Attach multiple **Named Policies** (`Default`, `Local`, `Frontier`, `Bedrock`) to one project and choose per Seed — and scope team members to specific stage gates via compressed role presets (*Product Designer*, *Product Architect*, *Product Engineer*, *Pipeline Feeder*) or custom stage scopes.
- **Cloud BYOK, Amazon Bedrock, Local GPUs & Personal Mode**: Enforce hard per-run USD caps via **LiteLLM** across Anthropic, OpenAI, Gemini, xAI, **Amazon Bedrock** (API keys, SigV4 IAM keys, or ambient IRSA/Pod Identity), and local **Ollama / vLLM / LM Studio** — or sign in with an owner-bound single-user **Personal Mode** CLI subscription ([Configuration Guide](./docs/configuration.md#1-inference-backends-and-model-providers)).
- **Parallel 3-Model "Second Opinions"**: Dispatch up to **3 agents in parallel** during `Ideate`, `Plan`, or `Review` to compare competing specs, task plans, or code reviews side-by-side before approving.
- **Live Sandbox Rescue, Tail-Pinned Feeds & Webhooks**: Drop into any workspace from the persistent **`SessionDock`** (browser PTY terminal or code/diff editor), pin live run feeds, interrupt `@coordinator` mid-turn, auto-remediate failing CI checks, or sync directly with a zero-remote **Local Folder** ([Webhooks & Local Sync](./docs/configuration.md#3-webhooks-self-healing-ci-and-local-folder-sync)).

### How GitSeed Compares

| Capability | Agent CLIs on your laptop | Hosted cloud agents | **GitSeed** |
| :--- | :--- | :--- | :--- |
| **Trust boundary** | Runs on host with your keys | Code leaves your network | **3-phase containers; agent holds zero Git or cloud keys¹** |
| **Runtimes & models** | Local CLI binaries on host | Locked to vendor models | **6 CLI runtimes, Cloud BYOK, Bedrock, Ollama, Personal Mode** |
| **Workflow & routing** | Ad-hoc prompts & manual diffs | Single-model agent loop | **Multi-agent SDLC, autonomous follow-up chains, 3 opinions** |
| **Team governance** | Unrestricted local `git push` | Coarse repo write access | **Per-gate role presets & Ed25519-signed PR receipts** |
| **Spend limits** | Passive token counter | Vendor seat & credit tiers | **Hard LiteLLM USD caps or Personal Mode timeouts** |
| **Git, CI & routines** | Single local checkout | Cloud repos only | **Multi-repo PRs, Local Folder sync, CI auto-fix, cron Routines** |
| **Access** | Local terminal only | Web ticket portal | **Web UI, split terminal+diff dock, CLI, 79-tool MCP** |

¹ In API-key and Bedrock modes the agent gets only a budget-capped, per-run LiteLLM key. In single-user **Personal Mode**, your subscription CLI sign-in is placed inside the agent container, where the agent can read it. See [Known Residual Risks](./SECURITY.md#4-known-residual-risks).

---

## How It Works: The 5-Stage SDLC

```mermaid
flowchart LR
    I["1. Ideate<br/>@ideator"] --> P["2. Plan<br/>@planner"]
    P --> E["3. Execute<br/>@coder"]
    E --> R["4. Review<br/>@reviewer"]
    R --> M["5. Merge<br/>@merger"]
```

| Stage | Default Agent | What the Agent & Broker Do | Human Gate & Output Contract |
| :--- | :--- | :--- | :--- |
| **1. Ideate** | `@ideator` | Analyzes the seed prompt and repository structure to refine scope, edge cases, and testable acceptance criteria. | Validates `IdeateStageOutput` (`specification`, `acceptance_criteria`). Locks spec upon approval (fused with `Plan` on `Streamlined` seeds). |
| **2. Plan** | `@planner` | Decomposes the specification into ordered implementation tasks and identifies target repositories/files. | Validates `PlanStageOutput` (`plan`, ordered `tasks`, `target_repositories`). Combined **Spec & Plan Gate** on `Streamlined` seeds. |
| **3. Execute** | `@coder` | `prepare` clones repos; `agent` writes code and runs tests in an isolated sandbox; `finalize` mounts `/workspace:ro`, enforces `blocked_paths` & diff secret scanning, pushes `gitseed/<project>/seed-<N>`, and posts a signed Governance Receipt to the PR. | Validates `ExecuteStageOutput` + `run.output["trusted"]` and opens/updates PRs on GitHub, GitLab, Bitbucket, or Local Git. |
| **4. Review** | `@reviewer` | Audits branch diffs against the locked spec, plan, acceptance criteria, policy rules, and test results. | Validates `ReviewStageOutput` (`approved`, `findings`). Auto-advances clean reviews to `Merge` on `Streamlined` seeds; supports **Request Changes**. |
| **5. Merge** | `@merger` | Confirms upstream gates and branch readiness, then merges the pull request into the target branch. | Scoped final human sign-off (`MergeStageOutput`), refreshed signed Governance Receipt, and automated PR merge. |

Read [**`docs/concepts.md`**](./docs/concepts.md) for a concise tour of **Project**, **Seed**, **Run**, **Policy**, **Agent**, and **Routine**, and [**`docs/configuration.md`**](./docs/configuration.md) for **Amazon Bedrock**, **Personal Mode**, **Named Policies**, **Role Presets**, **Webhooks**, and **Kubernetes** setup.

---

## Broker-Enforced Security & Signed Governance Receipts

GitSeed is architected around the principle that **coding agents are untrusted** ([`SECURITY.md`](./SECURITY.md)):

- **3-Phase Container Split (`prepare` → `agent` → `finalize`)**: The `agent` container runs with `CapDrop: ALL`, `no-new-privileges`, non-root UID `1000`, no Docker socket, and zero Git credentials. All repository commits, `blocked_paths` checks, and evasion-hardened diff secret scans (including split literals, Base64/Hex payloads, Stripe keys, and credentialed DB URIs) run inside the separate `finalize` container, which mounts `/workspace` read-only (`:ro`) and commits via a clean `.git` directory outside the workspace.
- **Socket & Egress Proxies**: Control-plane services communicate with Docker through a restricted `docker-socket-proxy` (never mounting raw `/var/run/docker.sock` into `api` or `scheduler`), and runner containers reach external APIs only through an SSRF-hardened `egress-proxy` that blocks RFC1918 private networks, loopback, and cloud metadata (`169.254.169.254`) after DNS resolution.
- **Ed25519 Governance Receipts (`gitseed.receipt.v1`)**: Verify any Seed's provenance directly from the CLI (online or offline against a pinned PEM key), and run the adversarial red-team suite locally:
  ```bash
  gitseed receipt get my-project#1 -f receipt.json
  gitseed receipt verify receipt.json --public-key-file pubkey.pem
  uv run python -m pytest apps/core/tests/test_evil_agent_redteam.py
  ```
- **Known limits, documented**: Secret scanning catches known formats and common encodings, not everything, and agents can reach allowlisted hosts such as GitHub. See [Known Residual Risks](./SECURITY.md#4-known-residual-risks).
- **Required receipt check**: Add the [GitHub Action](./docs/receipt-check.md) to block any pull request whose latest commit hasn't passed Review in GitSeed.

---

## Developer CLI (`gitseed`)

Install the CLI from a local clone with `uv` (or invoke it inside the stack via `docker compose exec api gitseed`):

```bash
uv tool install ./apps/cli --with ./packages/common
# or with pip: pip install ./packages/common ./apps/cli

gitseed login http://localhost:8420
gitseed create seed "Add Redis rate limiting" -p my-project --track streamlined --policy frontier
gitseed logs my-project#1 -f
gitseed receipt verify receipt.json --public-key-file pubkey.pem
```

<details>
<summary><strong>More CLI Commands (<code>get</code>, <code>steer</code>, <code>approve</code>, <code>routine</code>, <code>session</code>, <code>sandbox</code>, <code>ask</code>)</strong></summary>

<br />

```bash
# Inspect projects, seeds, runs, and named policies
gitseed get projects
gitseed get policies
gitseed get seeds -p my-project
gitseed describe seed my-project#1

# Create or sync seeds from declarative Markdown manifests
gitseed create seed -f seed.md
gitseed apply -f .gitseed/manifests/

# Inspect diffs, steer an active run, fast-track, or approve stages
gitseed diff my-project#1
gitseed steer my-project#1 "Also add rate-limit headers to the response" -a @coder
gitseed advance my-project#1 --fast-track
gitseed approve my-project#1 -m "LGTM, spec and task plan look solid"

# Spin up an interactive sandbox, live coding agent session, or trigger a Routine
gitseed sandbox start -p my-project --seed my-project#1 -c "pytest -q"
gitseed session start -p my-project --agent @coder -m "Investigate flaky auth test"
gitseed routine list -p my-project
gitseed routine run nightly-security-sweep --input severity=high

# Ask @coordinator to triage blocked seeds or summarize spend
gitseed ask "Which seeds are awaiting review and what is our spend this week?"
```

All inspection commands support `-o table` (default), `-o wide`, `-o json`, and `-o md`. See [`apps/cli/README.md`](./apps/cli/README.md) for the complete command reference.

</details>

---

## MCP Server (`gitseed-mcp`)

Connect **Claude Code**, **Cursor**, **Windsurf**, or **Antigravity** directly to GitSeed so your IDE agent can inspect seeds, select Named Policies & Workflow Tracks, read routine artifacts, manage live agent sessions, and approve stage gates:

```bash
# stdio transport (local CLI binary)
claude mcp add gitseed \
  -e GITSEED_API_URL=http://localhost:8420 \
  -e GITSEED_TOKEN=gsp_your_personal_access_token \
  -- gitseed-mcp --stdio

# Or connect to the running Docker Compose loopback HTTP endpoint:
# URL: http://127.0.0.1:8422/mcp (Header: Authorization: Bearer gsp_...)
```

Every MCP tool includes explicit `ToolAnnotations` (`readOnlyHint`, `destructiveHint`, `idempotentHint`, `openWorldHint`), plus optional `--toolsets` and `--read-only` scoping. See [`apps/mcp/README.md`](./apps/mcp/README.md) for all 79 available MCP tools, resources, and prompts.

---

## Architecture & Monorepo Layout

```mermaid
flowchart TB
    subgraph Surfaces["Operator & IDE Surfaces"]
        Web["apps/web<br/>React 19 Control Plane UI (:8421)"]
        CLI["apps/cli<br/>gitseed Terminal CLI"]
        MCP["apps/mcp<br/>79-Tool MCP Server (:8422)"]
    end

    subgraph ControlPlane["GitSeed Control Plane (apps/core)"]
        API["FastAPI REST, SSE, Receipts & PTY Server (:8420)"]
        Sched["Background Scheduler & 3-Phase Reconciler"]
        Common["packages/common<br/>Shared Pydantic v2 Schemas & Receipt Contracts"]
    end

    subgraph Infra["State, Proxies & Model Routing"]
        PG[("PostgreSQL 16")]
        DF[("Valkey / Redis")]
        LLM["LiteLLM Proxy (:4000)"]
        SockProxy["docker-socket-proxy"]
        EgressProxy["egress-proxy (DNS/IP Guard)"]
    end

    subgraph Compute["Isolated Compute (apps/runner on gitseed-runners)"]
        Prep["1. prepare Container<br/>(Trusted Clone & Hook Strip)"]
        Agent["2. agent Container<br/>(Untrusted CLI Sandbox)"]
        Fin["3. finalize Container<br/>(:ro Mount · Blocked Paths · Secret Scan · Push)"]
        Sandbox["Interactive Sandbox & Live Agent Session"]
    end

    Web & CLI & MCP --> API
    API & Sched --> PG & DF & LLM
    Sched -->|Container API via| SockProxy
    SockProxy -->|Spawns| Prep --> Agent --> Fin
    API -->|Manages PTY / Turns via| SockProxy --> Sandbox
    Agent & Sandbox -->|Filtered Egress| EgressProxy
    Prep & Fin -->|Single-Use Broker Tokens| API
    Agent -->|Scoped Agent Token + Model Calls| API & LLM
```

| Workspace Path | Package | Description |
| :--- | :--- | :--- |
| [`apps/core`](./apps/core/README.md) | `gitseed-core` | FastAPI control plane API, Named Policies & per-gate RBAC, 3-phase stage & routine scheduler (`cronsim`), Ed25519 governance receipts, Docker/K8s runtime supervisor, live sessions, and Alembic migrations. |
| [`apps/runner`](./apps/runner/README.md) | `gitseed-runner` | 3-phase container supervisor (`prepare`, `agent`, `finalize`, plus `routine-*`) executing `opencode`, `claude-code`, `codex`, `antigravity`, `gemini`, and `grok-build` with clean-room git finalization and evasion-hardened diff secret scanning. |
| [`apps/web`](./apps/web/README.md) | `web` | React 19 + TypeScript + Vite + Tailwind CSS v4 frontend with Kanban & table views, Workflow Tracks, Named Policies, Routines, tail-pinned live logs, diff review, receipts, and persistent `SessionDock`. |
| [`apps/cli`](./apps/cli/README.md) | `gitseed-cli` | `gitseed` terminal CLI for managing seeds, policies, and routines, verifying signed receipts (`gitseed receipt verify`), streaming logs, and approving gates. |
| [`apps/mcp`](./apps/mcp/README.md) | `gitseed-mcp` | `gitseed-mcp` server exposing 79 annotated tools (`readOnlyHint`, `destructiveHint`, `--toolsets`, `--read-only`), 5 resources, 2 resource templates, and 4 workflow prompts over `stdio`, Streamable HTTP, and SSE. |
| [`packages/common`](./packages/common/README.md) | `gitseed-common` | Shared Pydantic v2 schemas, stage & routine output contracts (`STAGE_OUTPUT_SCHEMAS`), `GovernanceReceipt` (`gitseed.receipt.v1`), and domain enums. |
| [`charts/gitseed`](./charts/gitseed/README.md) | Helm Chart | Production Kubernetes Helm chart with dedicated sandbox namespace isolation, RBAC, and NetworkPolicies. |

**Deep-Dive Documentation:** [**Core Concepts**](./docs/concepts.md) · [**System Architecture**](./docs/architecture.md) · [**Configuration, Bedrock, Webhooks & Contributor Guide**](./docs/configuration.md) · [**Security & Threat Model**](./SECURITY.md)

---

## License & Trademarks

- **License**: Copyright 2026 Trent Seed. The **GitSeed Control Plane, Runner, Web UI, CLI, MCP Server, Shared Schemas, and Helm Chart** in this repository are 100% open source under the [**Apache License, Version 2.0**](./LICENSE) (see [`NOTICE`](./NOTICE)), free to self-host, modify, and deploy for personal or commercial use.
- **Trademarks**: "GitSeed" and the GitSeed logo are trademarks of Trent Seed. The Apache License, Version 2.0 does not grant permission to use the GitSeed name, brand, or logo for derivative products or hosted services. See [`TRADEMARKS.md`](./TRADEMARKS.md) for what's allowed.
- **Privacy**: Self-hosted GitSeed sends zero telemetry; your code, prompts, and credentials stay on your infrastructure. See [`PRIVACY.md`](./PRIVACY.md).
- **Contributions**: External pull requests require accepting the [GitSeed Contributor License Agreement](./CLA.md) (one PR comment, handled by a bot). See [`CONTRIBUTING.md`](./CONTRIBUTING.md) and the [Code of Conduct](./CODE_OF_CONDUCT.md).
- **Third-party agent CLIs & model providers**: GitSeed orchestrates third-party tools (Claude Code, Codex, OpenCode, Gemini CLI, Antigravity, Grok Build) and model APIs governed by their own licenses and terms of service; redistributed container images must omit proprietary vendor CLIs (`INCLUDE_PROPRIETARY_CLIS=false`). You are responsible for complying with each provider's terms, including any restrictions on consumer subscriptions.

---

Early project. Feedback, bug reports, and stars all help — open a thread in [**GitHub Discussions**](https://github.com/gitseed-dev/gitseed/discussions) or check out [**good first issues**](https://github.com/gitseed-dev/gitseed/labels/good%20first%20issue).
