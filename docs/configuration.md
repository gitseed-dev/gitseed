# GitSeed Configuration & Operations Guide

This guide covers model provider configuration (including **Amazon Bedrock**, **Personal Mode CLI OAuth**, and **local Ollama / vLLM**), **Named Policies**, **Workflow Tracks**, **per-gate role presets**, **Git webhooks & Local Folder sync**, and **Kubernetes / contributor operations**.

For domain concepts (**Project**, **Seed**, **Run**, **Policy**, **Agent**), see [**`docs/concepts.md`**](./concepts.md). For container trust boundaries and data flow, see [**`docs/architecture.md`**](./architecture.md) and [**`SECURITY.md`**](../SECURITY.md).

---

## 1. Inference Backends and Model Providers

Every stage agent (`@ideator`, `@planner`, `@coder`, `@reviewer`, `@merger`), `@coordinator`, or custom agent can be independently bound to a CLI runtime and inference backend, with explicit labeling of **enforced** vs. **estimated** spend controls:

| Tier | Supported Providers & Engines | Agent Runtimes (`AgentRuntime`) | Spend Control & Governance Mode |
| :--- | :--- | :--- | :--- |
| **Team & Enterprise Cloud APIs (BYOK / LiteLLM)** | **Anthropic** (Claude), **OpenAI**, **Google Gemini**, **Amazon Bedrock**, **xAI (Grok)**, **LiteLLM**, **Custom OpenAI Gateways** | `opencode`, `claude-code`, `codex`, `antigravity`, `gemini`, `grok-build` | **Enforced (`enforced`)**: Per-run LiteLLM virtual keys hard-capped at `min(monthly_remaining, seed_cap_remaining, checkpoint_remaining)`. |
| **Personal Mode (Single-User Subscription OAuth)** | **Claude Pro / Max**, **ChatGPT Plus / Pro**, **Gemini Code Assist**, **Google Antigravity**, **xAI Grok** | `claude-code`, `codex`, `antigravity`, `gemini`, `grok-build` | **Estimated (`estimated`)**: Owner-bound (`owner_user_id`) single-user OAuth bundle encrypted at rest. Spend is estimated from CLI token telemetry and bounded by broker-enforced container timeouts (`timeout_minutes`) and turn limits (`--max-turns`). |
| **Local & Open-Weight LLMs (Air-Gapped / On-Prem)** | **Ollama** (`:11434`), **vLLM** (`:8000/v1`), **LM Studio** (`:1234/v1`) running open-weight coding models (*Qwen3-Coder*, *DeepSeek-V3 / R1*, *Llama 4*, *Codestral*, *Gemma 3*) | `opencode` (universal open-source agent runtime) | **Enforced (`enforced`)** via LiteLLM gateway with zero marginal cloud token cost and full air-gapped data sovereignty. |

> [!IMPORTANT]
> **Personal Mode (`cli_oauth`) is strictly single-user and owner-bound.** Consumer subscriptions (Claude Pro/Max, ChatGPT Plus/Pro, personal Google accounts) are licensed to one individual. GitSeed binds each Personal Mode backend to `owner_user_id` so other users cannot attach, run, or inspect it, and administrators can disable Personal Mode instance-wide with `GITSEED_ALLOW_PERSONAL_CLI_OAUTH=false`. For shared team projects or scheduled Routines, use **API keys / Amazon Bedrock** via LiteLLM or local open-weight models.

### Amazon Bedrock Configuration (`provider="bedrock"`)

GitSeed supports **Amazon Bedrock** end-to-end across `@coordinator`, all 5 SDLC stage agents, Routines, and interactive Agent Sessions via LiteLLM's `bedrock/` routing and cross-region inference profiles (`us.anthropic.*`, `eu.anthropic.*`, `global.anthropic.*`, `amazon.nova-*`, etc.):

1. **AWS Region (`config.aws_region`)**: Select your Bedrock control/runtime region (e.g., `us-east-1`, `us-west-2`, `eu-central-1`, `ap-northeast-1`).
2. **Authentication Mode (`config.bedrock_auth_mode`)**:
   - **Bedrock API Key (`bearer_token`)**: Short-term or long-term Bedrock bearer API key (`AWS_BEARER_TOKEN_BEDROCK`), encrypted at rest and never exposed to agent containers.
   - **IAM Access Keys (`iam_keys`)**: Standard AWS SigV4 `aws_access_key_id`, `aws_secret_access_key`, and optional `aws_session_token`, signed by the LiteLLM gateway and control plane (`botocore` SigV4 health/model discovery against `bedrock.<region>.amazonaws.com/foundation-models`).
   - **Ambient IAM Role (`iam_ambient`)**: Zero stored credentials — uses EC2 instance profiles, ECS task roles, or Kubernetes IRSA / EKS Pod Identity attached to the `api`, `scheduler`, and `litellm` workloads.

### Runner CLI Runtimes and Custom Image Builds

GitSeed is runtime-agnostic and groups its CLI adapters into two tiers so default builds stay fast while still supporting the broader agent ecosystem:

| Tier | Runtimes | What It Means |
| :--- | :--- | :--- |
| **Tier 1 (Core)** | **OpenCode** (`opencode`), **Claude Code** (`claude-code`), **Codex** (`codex`), **Antigravity** (`antigravity`) | Primary focus for release QA and UX. `opencode`, `codex`, and `claude-code` have exact npm versions pinned in [`apps/runner/agent-clis/package.json`](../apps/runner/agent-clis/package.json); `antigravity` installs via its vendor installer when `INCLUDE_PROPRIETARY_CLIS=true`. |
| **Tier 2 (Opt-in / Community)** | **Gemini CLI** (`gemini`), **Grok Build** (`grok-build`) | Adapters are built into `gitseed-runner`, but CLI binaries are **off by default** (`INSTALL_GEMINI_CLI=false`, `INSTALL_GROK_CLI=false`) to keep image builds lean. Note that Gemini and Grok API models also run out of the box via **OpenCode**. Community PRs to maintain Tier 2 CLIs or add new adapters are welcome — see [Contributing a Runtime Adapter](../CONTRIBUTING.md#contributing-a-runtime-adapter). |

Pre-built multi-arch `ghcr.io/gitseed-dev/runner` images bundle the Core open-source CLIs (**OpenCode** and **Codex**) out of the box, so **all** cloud APIs, Amazon Bedrock, and Ollama/vLLM models work immediately with `docker compose up -d`.

Because proprietary vendor CLIs cannot be redistributed in public registry images:
- **Docker Compose (Core proprietary CLIs)**: Run `docker compose build runner-image && docker compose up -d` (`INCLUDE_PROPRIETARY_CLIS=true` by default in `compose.yaml`) to bake native **Claude Code** (`claude`) and **Antigravity** (`agy`) into your local runner image.
- **Opt-in Tier 2 CLIs**: Pass `INSTALL_GEMINI_CLI=true` and/or `INSTALL_GROK_CLI=true` when building (e.g., `INSTALL_GEMINI_CLI=true docker compose build runner-image` or `make build INSTALL_GROK_CLI=true`).
- **Kubernetes / Custom Registry**: Build and push `./apps/runner` with `--build-arg INCLUDE_PROPRIETARY_CLIS=true` (and optional `INSTALL_GEMINI_CLI=true` / `INSTALL_GROK_CLI=true`) and point Helm `--set runnerImage.repository=<your-registry>/gitseed-runner` at your private registry.
- **Pin overrides**: Override any pinned npm CLI version at build time with `--build-arg OPENCODE_VERSION=...`, `CODEX_VERSION=...`, `CLAUDE_CODE_VERSION=...`, or `GEMINI_CLI_VERSION=...` (see [`apps/runner/README.md`](../apps/runner/README.md#third-party-agent-clis)).

---

## 2. Policies, Workflow Tracks, and Role Presets

### Named Policies (`plc_...`) and Project Policy Attachments

Instead of forcing one rigid pipeline per project, GitSeed organizes stage governance into top-level **Named Policies** (`PolicyDefinition`, `plc_...`):

- Each **Named Policy** (such as `Default`, `Local`, `Frontier`, `Bedrock`, or custom policies created in **Administration → Policies**) groups all 5 stage rules (`ideate`, `plan`, `execute`, `review`, `merge`) — including each stage's assigned Agent, approval gate requirements, `min_approver_role`, `allow_self_approval`, retry limits, and `timeout_minutes`.
- Registering a new inference backend automatically provisions its stage agents and creates (or links) a corresponding Named Policy when appropriate so you can mix local, frontier, and Bedrock pipelines without duplicating projects.
- **Per-Project & Per-Seed Selection**: A project attaches **one or more Named Policies** (`PUT /api/v1/projects/{id}/policies`, with one marked as the project default). When planting a Seed in the Web UI, CLI (`gitseed create seed ... --policy frontier`), or MCP (`create_seed`), operators can pick any policy attached to that project.

### Workflow Tracks (`streamlined` | `full` | `fast_track`)

| Track | Stages Executed | Human Stops (Supervised Default) | Best For |
| :--- | :--- | :--- | :--- |
| **`Streamlined`** *(default on new installs)* | All 5 stages (`Ideate → Plan → Execute → Review → Merge`) | **2 stops**: combined **Spec & Plan Gate** (runs `@ideator` then `@planner` back-to-back in one warm container) + final **Merge Gate** (auto-advances `Review → Merge` when `@reviewer` approves cleanly; still pauses if findings or changes are flagged) | Everyday features and refactors where you want full spec locking and AI code review without 4 separate approval clicks |
| **`Full SDLC`** *(preserved default on upgraded `0.1.2` installs)* | All 5 stages (`Ideate → Plan → Execute → Review → Merge`) | **4 stops**: dedicated human gates at `Ideate`, `Plan`, `Review`, and `Merge` | High-stakes architectural changes, multi-team specs, or compliance-heavy workflows |
| **`⚡ Fast-Track`** | `Execute → Review → Merge` | **2 stops** (`Review` + `Merge`) | Straightforward bugfixes, dependency bumps, and well-understood changes |

Administrators can change the instance-wide default track at any time under **Settings → SDLC & Autonomy Defaults** (`default_workflow_track`).

### Per-Gate Role Presets and `allowed_stages`

Project memberships support optional per-stage gate scoping (`allowed_stages`) alongside base project roles (`maintainer`, `developer`, `viewer`), with one-click compressed SDLC presets in **Project → Members**:

| Preset | Base Role | Allowed Stage Gates (`allowed_stages`) | Capabilities |
| :--- | :--- | :--- | :--- |
| **Maintainer (All Gates)** | `maintainer` | All stages (`null` / unrestricted) | Full project administration and approval across every stage gate |
| **Product Architect** | `developer` | `["ideate", "plan"]` | Create seeds, steer early stages, and refine/approve `Ideate` & `Plan` gates (cannot approve `Review` or `Merge`) |
| **Product Designer** | `developer` | `["ideate"]` | Create seeds and refine/approve `Ideate` specifications only |
| **Product Engineer** | `developer` | `["execute", "review", "merge"]` | Steer execution and approve `Execute`, `Review`, and `Merge` gates (distinct-reviewer / `allow_self_approval` rules still enforced) |
| **Pipeline Feeder** | `developer` | `[]` (no gate approvals) | Plant seeds and comment, with zero stage approval privileges |
| **Custom Scope** | `developer` | Any combination of `ideate`, `plan`, `execute`, `review`, `merge` | Tailored per-user gate permissions |
| **Viewer** | `viewer` | Read-only | Inspect seeds, diffs, run logs, and signed Governance Receipts |

---

## 3. Webhooks, Self-Healing CI, and Local Folder Sync

- **Inbound GitHub, GitLab & Bitbucket Webhooks ([`services/webhooks.py`](../apps/core/src/gitseed_core/services/webhooks.py))**:
  - **Issue-to-Seed Trigger**: Opening or labeling an issue with the configured trigger label (default `gitseed`) automatically creates and queues a Seed linked back to the source issue.
  - **PR Comment Steering**: Commenting `@coder`, `@planner`, or `@reviewer` on a GitHub Pull Request or GitLab Merge Request syncs the comment into the Seed timeline and steers the active container run in place (or queues a remediation pass).
  - **Self-Healing CI Remediation**: When a GitHub Actions workflow or GitLab CI pipeline fails on a Seed branch (`check_run` / `workflow_run` / `pipeline`), GitSeed creates a remediation task with the failure details and dispatches `@coder` back to `Execute` to fix the build.
- **Zero-Remote Local Folder Git Sync ([`services/local_git.py`](../apps/core/src/gitseed_core/services/local_git.py))**:
  - Create projects backed directly by a local directory on disk with no GitHub, GitLab, or Bitbucket account required.
  - GitSeed manages a refname-hardened bare Git repository exposed over internal Git Smart HTTP (`/api/v1/local-git/<slug>.git`) for container runners and installs a sanitized `post-receive` hook that auto-stashes uncommitted local IDE changes, fast-forwards your working tree when a Seed merges, and restores your stash.

---

## 4. Deployment, Ports, and Contributor Setup

### Kubernetes (Helm) Deployment

Pre-built multi-arch images are published to GHCR (`ghcr.io/gitseed-dev/gitseed` and `ghcr.io/gitseed-dev/runner`), which the Helm chart uses by default (see [`charts/gitseed/README.md`](../charts/gitseed/README.md)):

```bash
helm upgrade --install gitseed ./charts/gitseed \
  --namespace gitseed \
  --create-namespace
```

Published container images and the OCI Helm chart carry GitHub build provenance and SPDX SBOM attestations verifiable with the GitHub CLI:

```bash
gh attestation verify oci://ghcr.io/gitseed-dev/gitseed:0.1.5 --owner gitseed-dev
gh attestation verify oci://ghcr.io/gitseed-dev/runner:0.1.5 --owner gitseed-dev
gh attestation verify oci://ghcr.io/gitseed-dev/charts/gitseed:0.1.5 --owner gitseed-dev
```

### Default Service Port Map

| Service | Default URL / Port | Description |
| :--- | :--- | :--- |
| **Web UI** | `http://localhost:8421` | React 19 control plane dashboard, tail-pinned live run logs, diff viewer, `SessionDock`, and interruptible `⌘K` `@coordinator` |
| **Control Plane API** | `http://localhost:8420` | FastAPI REST service (`/api/v1/*`), short-lived SSE streams, WebSocket PTY, and OpenAPI docs (`/docs`) |
| **MCP Server** | `http://127.0.0.1:8422/mcp` | Loopback-bound Streamable HTTP & SSE MCP endpoint (79 annotated tools; `Bearer` + `Origin` protected) |
| **LiteLLM Gateway** | `http://localhost:4000` | Unified proxy for cloud, Amazon Bedrock, and local LLM backends with enforced per-run virtual keys |
| **PostgreSQL 16** | `localhost:5432` | Primary relational store for control plane & LiteLLM |
| **Valkey** | `localhost:6379` | In-memory store for rate limits, `@coordinator` stop signals, and pub/sub state |

### Single-Image Entrypoint Modes & Local Contributor Verification

The root [`Dockerfile`](../Dockerfile) packages the control plane into `ghcr.io/gitseed-dev/gitseed`, selectable via container command (`api | web | scheduler | egress-proxy | mcp | cli | migrate | help`):

```bash
docker build -t ghcr.io/gitseed-dev/gitseed:dev .
docker build -t ghcr.io/gitseed-dev/runner:dev ./apps/runner
docker run --rm ghcr.io/gitseed-dev/gitseed:dev help
```

For local monorepo development (**Python 3.12+** with [`uv`](https://docs.astral.sh/uv/) and **Node.js 24+** with `pnpm`):

```bash
# 1. Install all Python & Web workspace dependencies
uv sync --all-packages
pnpm --filter web install

# 2. Run Python tests, linting & typechecking
uv run python -m pytest
uv run ruff check .
uv run mypy packages/common apps/core apps/cli apps/mcp apps/runner

# 3. Run Web UI lint, unit tests & production build
pnpm --filter web lint
pnpm --filter web test
pnpm --filter web build
```

