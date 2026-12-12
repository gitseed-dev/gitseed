# GitSeed Core Concepts

GitSeed is built around **five core nouns** that model AI-driven software delivery from an initial requirement to a governed, reviewed pull request, supported by a small set of **advanced infrastructure and workspace concepts**.

```mermaid
flowchart LR
    P["1. Project<br/>(Repos + Role Scopes + Policies)"] --> S["2. Seed<br/>(SDLC Work Item + Track)"]
    Pol["4. Named Policy<br/>(5 Stage Rules + Guardrails)"] -.->|"governs stages"| S
    S -->|"spawns per stage/task"| R["3. Run<br/>(Isolated Execution)"]
    A["5. Agent<br/>(Runtime + Model + Skills)"] -->|"executes"| R
    R -->|"emits"| GR["Governance Receipt & PR"]
```

---

## The 5 Core Nouns

### 1. Project (`prj_...`)
A **Project** is the top-level organizational boundary in GitSeed. It groups one or more Git repositories (single-repo or multi-repo microservice setups), attaches one or more **Named Policies** (`plc_...`, with one designated as the project default), enforces clean-room filesystem guardrails (`project.sandbox_config.blocked_paths`), configures spend limits (`monthly_budget`, `seed_budget_cap`, `spend_checkpoint`) and concurrency (`max_concurrent_runs`), and scopes member permissions via base roles (`viewer`, `developer`, `maintainer`) plus optional **per-gate stage scopes** (`allowed_stages` and role presets such as *Product Designer*, *Product Architect*, *Product Engineer*, and *Pipeline Feeder*).

### 2. Seed (`sed_...` or `<project-slug>#<number>`)
A **Seed** is a governed unit of software delivery work—an idea, feature request, bug report, or refactoring objective—that progresses through GitSeed's 5-stage SDLC state machine:

1. **Ideate**: Refines problem context into a structured technical `specification` and verifiable `acceptance_criteria`. Once approved, the specification is locked.
2. **Plan**: Decomposes the locked specification into ordered implementation tasks (`SeedTask`) and identifies target repositories.
3. **Execute**: Checks out a dedicated branch (`gitseed/<project>/seed-<N>`), writes code and tests inside an isolated container, enforces `project.sandbox_config.blocked_paths` and added-line secret scanning in `finalize`, and opens or updates a pull request.
4. **Review**: Audits the branch diff against the locked specification, task checklist, and verification output, producing structured findings and a gate recommendation.
5. **Merge**: Verifies required human approvals and branch readiness before merging the pull request.

Each Seed carries three orthogonal controls selected at creation time (or inherited from project/org defaults):
- **Workflow Track (`workflow_track`)**:
  - **`streamlined`** *(default on fresh `0.1.3` installs)*: Runs all 5 stages with **2 human gates** — executes `Ideate → Plan` back-to-back in one warm workspace container for a single combined **Spec & Plan Gate**, and automatically advances `Review → Merge` when `@reviewer` approves with zero blocking findings.
  - **`full`**: Runs all 5 stages with dedicated human approval gates at every configured stage (`Ideate`, `Plan`, `Review`, `Merge`).
  - **`fast_track`** (**⚡ Fast-Track**): Skips `Ideate` and `Plan`, jumping directly into `Execute → Review → Merge` while keeping clean-room `finalize` checks and signed Governance Receipts intact.
- **Named Policy (`policy_id`)**: Selects which attached **Named Policy** (`Default`, `Local`, `Frontier`, `Bedrock`, etc.) maps agents and gate rules across the Seed's stages.
- **Autonomy (`autonomy`)**: `manual`, `supervised`, or `autonomous`, determining whether human stage gates pause at every stage, follow policy rules, or auto-advance stages marked `allow_auto_approve`.

### 3. Run (`run_...`)
A **Run** is a single, auditable execution attempt by an **Agent** on a **Seed** (or a specific `SeedTask`) at a given SDLC stage. Every Run records:
- The assigned Agent, CLI runtime adapter, model identifier, and compute backend
- Start/completion timestamps, lifecycle status (`queued`, `starting`, `running`, `succeeded`, `failed`, `cancelled`, `timed_out`), and exit code
- Real-time tail-pinned and persisted stdout/stderr logs, structured stage output, git commit SHA, and verification status
- Token usage (`input_tokens`, `output_tokens`) and USD cost

During `Ideate`, `Plan`, or `Review`, operators can trigger up to three parallel or sequential **multi-opinion Runs** using different agents or models to compare competing specs or independent code reviews side by side.

### 4. Policy (`plc_...` Named Policies & `pol_...` Stage Rules)
GitSeed models stage governance at two clean levels (see [`docs/configuration.md`](./configuration.md#2-policies-workflow-tracks-and-role-presets)):
- **Named Policy (`PolicyDefinition`, `plc_...`)**: A named pipeline profile — such as `Default`, `Local`, `Frontier`, `Bedrock`, or any custom operator-defined policy — that bundles a complete 5-stage configuration. Projects attach one or more Named Policies so operators can switch between local open-weight models, frontier cloud APIs, or hybrid planning/coding setups per Seed without creating duplicate projects.
- **Stage Rules (`Policy`, `pol_...`)**: The 5 per-stage rules (`ideate`, `plan`, `execute`, `review`, `merge`) inside each Named Policy (plus optional project-specific stage overrides):
  - **Assigned Agent (`agent_id`)**: Which Agent executes the stage.
  - **Autonomy & Stage Gate Approvals**: `requires_approval`, `min_approvers`, `min_approver_role`, `allow_auto_approve`, and `allow_self_approval`.
  - **Execution Bounds & Instructions**: `max_attempts`, `timeout_minutes`, `min_acceptance_criteria`, `max_acceptance_criteria`, `max_tasks`, and stage-specific `instructions`.

### 5. Agent (`agt_...`)
An **Agent** is a configured AI persona that executes **Runs**, **Routines**, or interactive sessions. Each Agent binds:
- **Handle & Role**: Built-in stage specialists (`@ideator`, `@planner`, `@coder`, `@reviewer`, `@merger`), the interruptible workspace assistant (`@coordinator`), or custom operator-defined agents.
- **CLI Runtime**: The underlying coding harness (`opencode`, `claude-code`, `codex`, `antigravity`, `gemini`, `grok-build`).
- **Inference Backend & Model**: Which model provider and model identifier power the agent.
- **System Prompt & Skills**: Role instructions and attached reusable **Skills**.

---

## Advanced & Supporting Concepts

### Workspace (`Sandbox`, `Session`, and `Agent Session`)
**Workspace** is the umbrella concept for interactive, container-backed development environments in GitSeed (exposed in the Web UI's `Workspaces / Sessions` view, the `SessionDock`, the CLI, and MCP):

| Concept | ID Prefix | Primary API / MCP Surface | How It Relates |
| :--- | :--- | :--- | :--- |
| **Sandbox** | `sbx_...` | `/api/v1/projects/{id}/sandboxes` (`create_sandbox`, `get_sandbox`, `list_sandboxes`) | An isolated ephemeral container checked out at a repository ref or Seed branch (`gitseed/<project>/seed-<N>`). Runs either a one-shot command (`kind="job"`) or an interactive shell (`kind="terminal"`). |
| **Agent Session** | `ses_...` (`smsg_...` messages) | `/api/v1/projects/{id}/agent-sessions` (`create_agent_session`, `send_agent_session_message`) | A multi-turn conversational coding session with an **Agent** (`@coder`, `@ideator`, etc.) running inside a live workspace container. Operators can steer the agent interactively and promote uncommitted work or drafted specs directly into a governed **Seed**. |
| **Session** | `sbx_...` / `ses_...` | `/api/v1/sessions` (`list_sessions`) | The unified read model that aggregates both terminal **Sandboxes** and interactive **Agent Sessions** across projects, powering the persistent bottom `SessionDock` (Multiplexed PTY Terminal, Agent Chat, and embedded `openvscode-server` / VS Code Web). |

### Backend (`bnd_...`)
A **Backend** is a configured external integration or infrastructure provider managed by administrators:
- **Git Backends (`type="git"`)**: GitHub, GitLab, Bitbucket, or GitSeed's built-in Local Git server (native Git Smart HTTP backed by bare repositories on disk) for repository cloning, branch pushing, webhooks, and pull request creation.
- **Inference Backends (`type="inference"`)**: Cloud API providers (Anthropic, OpenAI, Google Gemini, xAI), **Amazon Bedrock** (Bedrock API bearer tokens, IAM SigV4 access keys, or ambient IAM / IRSA / Pod Identity roles), local **Ollama / vLLM / LM Studio** servers routed via LiteLLM with hard USD caps, or single-user **Personal Mode (`cli_oauth`)** subscription bundles.
- **Compute Backends (`type="compute"`)**: Local Docker Engine or Kubernetes cluster targets where Runner and Workspace containers execute.
- **Tool Backends (`type="tools"`)**: External MCP servers (`mcp-sse` or `mcp-stdio`) and the pre-seeded **GitSeed Control Plane (`gitseed-mcp`)** backend (authenticated per run via short-lived, project-scoped `gsa_...` tokens).

### Routine (`rtn_...` and `rrn_...` Routine Runs)
A **Routine** is a scheduled (`cronsim` 5-field cron + IANA timezone) or on-demand ("Run Now") autonomous job executed by an **Agent** with its own run history (`RoutineRun`, `rrn_...`) so operational sweeps never pollute the **Seed** Kanban board by default:
- **Workspace Modes (`workspace_mode`)**: `no_repo` (`agent` phase only), `read_only` (`prepare` → `agent` with zero push credentials), or `branch_pr` (`prepare` → `agent` → `:ro` `finalize` with `blocked_paths` & secret scans).
- **Previous-Run Artifact Continuity (`include_previous_artifacts`)**: Optionally hydrates artifacts emitted by the prior succeeded `RoutineRun` read-only at `/workspace/.gitseed/previous_artifacts/` (alongside `manifest.json`) so recurring audits can compute deltas and trend comparisons across runs. Persisted artifacts can be previewed and downloaded via the Web UI, CLI, or MCP (`list_routine_run_artifacts`, `get_routine_run_artifact`).
- **Scoped GitSeed MCP & Seed Start Control**: Each Routine configures `gitseed_mcp_mode` (`inherit`, `off`, `read_only`, or `triage_write`) and `seed_start_mode` (`staged`, `auto_start`, or `inherit_project`, bounded by `max_seeds_per_run`), or lets operators promote individual structured findings into **Staged** or **Auto-Start** Seeds with one click from the Routine Inspector.

### Skill (`skl_...`)
A **Skill** is a reusable, versioned Markdown instruction module (coding conventions, testing playbooks, framework guidelines, or security checklists) that can be attached to one or more **Agents** and injected into their context during **Runs**, **Routines**, and **Agent Sessions**.

### Governance Receipt
A **Governance Receipt** (`gitseed.receipt.v1`) is the Ed25519-signed auditable provenance record produced as a **Seed** moves from `Ideate` through `Merge`. Compiled from the Seed's locked specification, task plan, server-verified `run.output["trusted"]` **Run** telemetry (models, agents, `enforced` vs. `estimated` token spend, diff/secret-scan checks, and `project.sandbox_config.blocked_paths` enforcement), and stage-gate approval records (`Approval` + `Activity` audit events), it provides reviewers and compliance teams with end-to-end attestation of *what* was built, *which* agents and models touched the code, *how* it was verified, and *who* approved each stage gate—verifiable offline via `gitseed receipt verify --public-key-file`.
