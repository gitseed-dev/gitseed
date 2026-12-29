<div align="center">

<img src="./apps/web/public/gitseed-logo.svg" alt="GitSeed Logo" width="72" height="72" />

# GitSeed

<h3>Your agents write the code. They never get your Git keys.</h3>

GitSeed is a self-hosted, open-source control plane for AI coding agents. It runs **Claude Code**, **Codex**, **Gemini CLI**, **Antigravity**, and **OpenCode** in isolated containers with no Git credentials. A separate step checks every change for secrets and protected files, then opens the pull request. You approve the plan and the merge, and each pull request gets a signed&nbsp;receipt.

**Use any model, with a hard spending limit.** Bring your own API keys, Amazon Bedrock or local models, choose a different one for each stage, and cap the cost per run, Seed and month.

Apache 2.0 · zero telemetry · Cloud APIs, Amazon Bedrock, Personal Mode, or air-gapped with Ollama/vLLM

[![CI](https://github.com/gitseed-dev/gitseed/actions/workflows/ci.yml/badge.svg)](https://github.com/gitseed-dev/gitseed/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/gitseed-dev/gitseed?color=5FD6C6&label=Release)](https://github.com/gitseed-dev/gitseed/releases)
[![License: Apache-2.0](https://img.shields.io/badge/License-Apache_2.0-5FD6C6.svg)](./LICENSE)
[![Python 3.12+](https://img.shields.io/badge/Python-3.12+-3776AB.svg)](./pyproject.toml)

[**Quickstart**](#quickstart) · [**Why GitSeed?**](#why-gitseed) · [**How It Works**](#how-it-works) · [**Security**](#agents-are-untrusted) · [**Routines**](#routines-work-that-repeats) · [**Advanced**](#advanced) · [**CLI & MCP**](#cli-and-mcp-server) · [**Docs**](#documentation)

</div>

<p align="center">
  <img src="./docs/assets/gitseed-demo.gif" alt="GitSeed Demo — 5-Stage Governed AI Coding Pipeline" width="100%" />
</p>

---

## Quickstart

**You need:** Docker 24+ with Compose v2, about 4 GB of RAM and 6 GB of free disk space.

### 1. Start GitSeed

```bash
git clone https://github.com/gitseed-dev/gitseed.git && cd gitseed
./scripts/init.sh             # Windows PowerShell: .\scripts\init.ps1
docker compose up -d
```

Open [`http://localhost:8421`](http://localhost:8421) and sign in with the login that `init.sh` printed.

### 2. Connect a model

Under **Get to your first pull request**, choose a provider: an API key (Anthropic, OpenAI, Gemini, xAI), **Amazon Bedrock**, a local **Ollama / vLLM** model, or your own CLI login (**Personal Mode**). GitSeed sets up an agent for each stage.

### 3. Connect a repository

Connect **GitHub**, GitLab or Bitbucket, then create a project and choose the repository. You can also use a local folder, but then there are no pull requests.

### 4. Get your first pull request

Create a **Seed**: describe a change in plain words and click **Create & start**. On the default **Streamlined** track, you are asked twice:

1. **Approve the spec and plan.** An agent then writes the code, and GitSeed checks it and opens the pull request.
2. **Approve the merge.** Before that, another agent reviews the change. If it finds problems, you are asked about those too.

> **Using Claude Code or Antigravity?** Their licenses don't allow us to include them in the published image. Run `docker compose build runner-image && docker compose up -d` to add them. All model APIs work without this, through OpenCode. See [Runner CLI Runtimes](./docs/configuration.md#runner-cli-runtimes-and-custom-image-builds).

---

## Why GitSeed?

| | Agent CLI on your laptop | Hosted cloud agents | **GitSeed** |
| :--- | :--- | :--- | :--- |
| **Where it runs** | On your computer, next to your keys | On the vendor's servers | **In isolated containers on your own servers** |
| **Git access** | Whatever you can push to | Access you give the vendor | **None for the agent; a separate step pushes** |
| **Models** | Depends on the CLI | Chosen by the vendor | **Cloud APIs, Bedrock or local, per stage** |
| **Spending** | Depends on your plan | Vendor plans and credits | **Hard limits in dollars¹** |
| **Proof of who approved what** | None built in | Vendor logs, if offered | **A signed receipt you can verify offline** |

If you mostly work with one agent interactively, its own CLI is simpler. GitSeed is for work you want to hand off, check and approve, alone or as a team.

¹ With API keys, Bedrock and local models. In **Personal Mode**, cost is only estimated, and runs are limited by time instead.

---

## How It Works

```mermaid
flowchart LR
    I["1. Ideate<br/>@ideator"] --> P["2. Plan<br/>@planner"]
    P --> G1{{"You approve<br/>spec & plan"}}
    G1 --> E["3. Execute<br/>@coder"]
    E --> R["4. Review<br/>@reviewer"]
    R --> M["5. Merge<br/>@merger"]
    M --> G2{{"You approve<br/>the merge"}}
```

| Stage | What happens |
| :--- | :--- |
| **1. Ideate** | `@ideator` turns your request into a spec with testable acceptance criteria. |
| **2. Plan** | `@planner` splits it into ordered tasks. **You approve the spec and plan together**, and the spec is then locked. |
| **3. Execute** | `@coder` writes code and runs tests in an isolated container. GitSeed checks the result, pushes a branch and opens the pull request. |
| **4. Review** | `@reviewer` compares the change with the spec and plan. A clean review moves on by itself. |
| **5. Merge** | `@merger` confirms that everything is ready. **You approve**, and GitSeed merges the approved commit. |

At any approval you can request changes, which sends the work back to the agent.

---

## Agents Are Untrusted

If you run a coding agent on your laptop, it works with your SSH keys, cloud credentials and push access, and leaves no record that others can check. GitSeed is built on the opposite assumption ([`SECURITY.md`](./SECURITY.md)):

- **Agents never get your Git credentials.** Each run is split into three containers. `prepare` clones the code, `agent` does the work without Git credentials, and `finalize` pushes the result. `finalize` can only read the agent's files, and refuses changes that touch `blocked_paths` or contain a secret it recognizes. The scan catches known formats and common encodings, but not everything.
- **Network access is limited.** Agents have no direct internet connection. A proxy allows only approved hosts, and blocks private networks and cloud metadata. Approved hosts include GitHub by default, so set a narrower `EGRESS_ALLOWLIST` for sensitive code.
- **Approvals cover exact commits.** If someone pushes after an approval, the merge stops until the new commits are approved. GitHub and GitLab enforce this during the merge itself. Bitbucket can't, so GitSeed checks just before merging, which leaves a short gap.
- **Every pull request gets a signed receipt.** It records the spec, models, cost, checks, approvals and commits, signed with Ed25519. Anyone with the public key can verify it offline:

  ```bash
  gitseed receipt verify receipt.json --offline --public-key-file gitseed.pem
  ```

- **You can make the receipt a required check.** The [GitHub Action](./docs/receipt-check.md) blocks merging any commit that hasn't passed Review in GitSeed.

In **Personal Mode**, your own CLI sign-in is placed in the agent's container, where the agent can read it. With API keys and Bedrock, it gets a temporary model key with a spending limit instead. Read the [Known Residual Risks](./SECURITY.md#4-known-residual-risks) before using GitSeed with sensitive code.

Try to break it: `uv run python -m pytest apps/core/tests/test_evil_agent_redteam.py` runs an agent that attacks these limits.

---

## Routines: Work That Repeats

A **Routine** runs an agent on a schedule or when you click **Run now**, in the same isolated containers. Start from a template, such as:

- **Security & CVE Sweep**: looks for vulnerable dependencies and risky code every night.
- **Docs & Spec Drift Check**: finds documentation that no longer matches the code.
- **Failed Run Triage**: explains what went wrong in recent failed runs.

You can turn a finding into a Seed with one click. It then goes through the same plan, review and approvals as any other change. Routines can also read their previous results, so they report what's new. See [Routines](./docs/concepts.md#routine-rtn_-and-rrn_-routine-runs).

---

## Advanced

You don't need any of this for your first pull request.

| Option | What it's for |
| :--- | :--- |
| [**Workflow tracks**](./docs/configuration.md#workflow-tracks-streamlined--full--fast_track) | **Full SDLC** adds separate approvals for spec, plan and review. **Fast-Track** skips straight to code. |
| [**Autonomy**](./docs/concepts.md#2-seed-sed_-or-project-slugnumber) | Stop at every stage, follow the policy, or skip approvals the policy marks as optional. |
| [**Named Policies**](./docs/configuration.md#named-policies-plc_-and-project-policy-attachments) | Choose agents, approval counts and limits per stage, and pick a policy per Seed. |
| [**Approver roles**](./docs/configuration.md#per-gate-role-presets-and-allowed_stages) | Decide who can approve which stage. |
| **Multiple opinions** | Run up to 3 agents on the same spec, plan or review and compare them. |
| [**Webhooks & CI repair**](./docs/configuration.md#3-webhooks-self-healing-ci-and-local-folder-sync) | Send failing CI checks back to the agent, and sync local folders. |
| **Live sessions** | Open a terminal, code editor or agent chat in an isolated workspace. |
| [**Kubernetes**](./docs/configuration.md#kubernetes-helm-deployment) | Install with the Helm chart. |

### What's stable

| Area | Status |
| :--- | :--- |
| Docker Compose, web UI, 3-phase broker, receipts | Stable |
| `opencode`, `codex`, `gemini` runtimes | Stable, in the published image |
| `claude-code`, `antigravity` runtimes | Stable, need a [local image build](./docs/configuration.md#runner-cli-runtimes-and-custom-image-builds) |
| `grok-build` runtime | Beta, needs a local image build |
| Helm chart (`oci://ghcr.io/gitseed-dev/charts/gitseed`) | Beta |

---

## CLI and MCP Server

The `gitseed` command does the same from a terminal or script. Install it with `uv` or `pip`, or run it with `docker compose exec api gitseed` ([full reference](./apps/cli/README.md)):

```bash
gitseed login http://localhost:8420
gitseed create seed "Add Redis rate limiting" -p my-project
gitseed logs my-project#1 -f
gitseed approve my-project#1 -m "Spec and plan look good"
gitseed receipt get my-project#1 -f receipt.json
```

The MCP server lets **Claude Code**, **Cursor**, **Windsurf** or **Antigravity** create Seeds, read results and approve stages ([all 79 tools](./apps/mcp/README.md)):

```bash
claude mcp add gitseed \
  -e GITSEED_API_URL=http://localhost:8420 \
  -e GITSEED_TOKEN=gsp_your_pat_token \
  -- gitseed-mcp

# Or use the server that Docker Compose already runs:
# http://127.0.0.1:8422/mcp (Header: Authorization: Bearer gsp_...)
```

---

## Documentation

- [**Core Concepts**](./docs/concepts.md): Projects, Seeds, Runs, Policies, Agents and Routines
- [**Configuration**](./docs/configuration.md): models, Bedrock, policies, roles, webhooks, Kubernetes and contributor setup
- [**Required receipt check**](./docs/receipt-check.md): block pull requests that haven't passed Review
- [**Architecture**](./docs/architecture.md): how the services and containers fit together
- [**Security & Threat Model**](./SECURITY.md)

<details>
<summary><strong>Repository layout</strong></summary>

<br />

| Workspace Path | Package | Description |
| :--- | :--- | :--- |
| [`apps/core`](./apps/core/README.md) | `gitseed-core` | FastAPI control plane API, Named Policies & per-gate RBAC, 3-phase stage & routine scheduler (`cronsim`), Ed25519 governance receipts, Docker/K8s runtime supervisor, live sessions, and Alembic migrations. |
| [`apps/runner`](./apps/runner/README.md) | `gitseed-runner` | 3-phase container supervisor (`prepare`, `agent`, `finalize`, plus `routine-*`) executing `opencode`, `claude-code`, `codex`, `antigravity`, `gemini`, and `grok-build` with clean-room git finalization and evasion-hardened diff secret scanning. |
| [`apps/web`](./apps/web/README.md) | `web` | React 19 + TypeScript + Vite + Tailwind CSS v4 frontend with Kanban & table views, Workflow Tracks, Named Policies, Routines, tail-pinned live logs, diff review, receipts, and persistent `SessionDock`. |
| [`apps/cli`](./apps/cli/README.md) | `gitseed-cli` | `gitseed` terminal CLI for managing seeds, policies, and routines, verifying signed receipts (`gitseed receipt verify`), streaming logs, and approving gates. |
| [`apps/mcp`](./apps/mcp/README.md) | `gitseed-mcp` | `gitseed-mcp` server exposing 79 annotated tools (`readOnlyHint`, `destructiveHint`, `--toolsets`, `--read-only`), 5 resources, 2 resource templates, and 4 workflow prompts over `stdio`, Streamable HTTP, and SSE. |
| [`packages/common`](./packages/common/README.md) | `gitseed-common` | Shared Pydantic v2 schemas, stage & routine output contracts (`STAGE_OUTPUT_SCHEMAS`), `GovernanceReceipt` (`gitseed.receipt.v1`), and domain enums. |
| [`charts/gitseed`](./charts/gitseed/README.md) | Helm Chart | Production Kubernetes Helm chart with dedicated sandbox namespace isolation, RBAC, and NetworkPolicies. |

</details>

---

## License & Trademarks

- **License**: Copyright 2026 Trent Seed. The **GitSeed Control Plane, Runner, Web UI, CLI, MCP Server, Shared Schemas, and Helm Chart** in this repository are 100% open source under the [**Apache License, Version 2.0**](./LICENSE) (see [`NOTICE`](./NOTICE)), free to self-host, modify, and deploy for personal or commercial use.
- **Trademarks**: "GitSeed" and the GitSeed logo are trademarks of Trent Seed. The Apache License, Version 2.0 does not grant permission to use the GitSeed name, brand, or logo for derivative products or hosted services. See [`TRADEMARKS.md`](./TRADEMARKS.md) for what's allowed.
- **Privacy**: Self-hosted GitSeed sends zero telemetry; your code, prompts, and credentials stay on your infrastructure. See [`PRIVACY.md`](./PRIVACY.md).
- **Contributions**: External pull requests require accepting the [GitSeed Contributor License Agreement](./CLA.md) (one PR comment, handled by a bot). See [`CONTRIBUTING.md`](./CONTRIBUTING.md) and the [Code of Conduct](./CODE_OF_CONDUCT.md).
- **Third-party agent CLIs & model providers**: GitSeed orchestrates third-party tools (Claude Code, Codex, Gemini CLI, Antigravity, OpenCode) and model APIs governed by their own licenses and terms of service; redistributed container images must omit proprietary vendor CLIs (`INCLUDE_PROPRIETARY_CLIS=false`). You are responsible for complying with each provider's terms, including any restrictions on consumer subscriptions.

---

Early project. Feedback, bug reports, and stars all help — open a thread in [**GitHub Discussions**](https://github.com/gitseed-dev/gitseed/discussions) or check out [**good first issues**](https://github.com/gitseed-dev/gitseed/labels/good%20first%20issue).
