# `gitseed-runner` — Ephemeral Agent Sandbox Supervisor

`gitseed-runner` executes inside an isolated, non-root container (`ghcr.io/gitseed-dev/runner`) spawned by the GitSeed scheduler for each SDLC stage run (`ideate`, `plan`, `execute`, `review`, `merge`).

---

## 3-Phase Broker Execution Lifecycle (`prepare` → `agent` → `finalize`)

1. **Phase 1 — `prepare` (`GITSEED_RUNNER_MODE=prepare`, single-use `prepare` token, [`broker_modes.py`](./src/gitseed_runner/broker_modes.py))**:
   - Fetches the stage execution bundle (`GET /api/v1/runner/context`).
   - Clones or updates project repositories into `/workspace`, neutralizes `.git/hooks` and dangerous `.git/config` directives (`gitsafe.py`), strips credentials from `.git/config`, records trusted `base_heads` with `POST /api/v1/runner/prepare-complete`, and writes scrubbed agent context to `/gitseed-ctl/agent-context.json`.
2. **Phase 2 — `agent` (`GITSEED_RUNNER_MODE=agent`, scoped `agent` token, [`main.py`](./src/gitseed_runner/main.py) & [`adapters.py`](./src/gitseed_runner/adapters.py))**:
   - Executes **OpenCode** (`opencode`), **Claude Code** (`claude`), **Codex** (`codex`), or **Antigravity** (`agy`) — plus opt-in **Gemini CLI** (`gemini`) and **Grok Build** (`grok`) — with zero Git tokens.
   - Polls `POST /api/v1/runner/steering` every 3 seconds for cancellation, budget blocks, or live `@<agent_handle>` steering comments (resuming the CLI session with `--continue` / `--resume`).
   - Validates `/workspace/.gitseed/output.json` against the stage's Pydantic v2 schema (`IdeateStageOutput`, `PlanStageOutput`, `ExecuteStageOutput`, `ReviewStageOutput`, `MergeStageOutput`) and writes `/gitseed-ctl/agent-result.json`.
3. **Phase 3 — `finalize` (`GITSEED_RUNNER_MODE=finalize`, single-use `finalize` token, `:ro` `/workspace` mount, [`broker_modes.py`](./src/gitseed_runner/broker_modes.py) & [`gitsafe.py`](./src/gitseed_runner/gitsafe.py))**:
   - Mounts `/workspace` and `/gitseed-ctl` read-only (`:ro`) and fetches trusted finalize metadata (`GET /api/v1/runner/finalize-context`).
   - During `execute`, clones a clean repository into a private temporary directory outside `/workspace`, copies regular files from `/workspace/<repo>` into a private staging directory (rejecting symlinks escaping the repository, unauthorized nested `.git`/gitlinks, non-regular FIFOs/sockets, and oversized files), stages them via `git --git-dir=<clean>/.git --work-tree=<staging> add -A`, enforces `blocked_paths` and added-line secret scanning, pushes `gitseed/<project>/seed-<N>` via single-use `POST /api/v1/runner/git-push-token` and `--force-with-lease`, and reports the authoritative `trusted` result to `POST /api/v1/runner/complete`.

---

## Building the Runner Image

Pre-built multi-arch images are published to `ghcr.io/gitseed-dev/runner` with the Core open-source CLIs (`opencode`, `codex`). To build a local runner image that also includes Core proprietary CLIs (`claude-code`, `antigravity`) while keeping the pre-built control plane:

```bash
docker compose build runner-image
# or standalone:
docker build --build-arg INCLUDE_PROPRIETARY_CLIS=true -t ghcr.io/gitseed-dev/runner:0.1.5 ./apps/runner
# optionally include Tier 2 opt-in CLIs:
docker build --build-arg INCLUDE_PROPRIETARY_CLIS=true --build-arg INSTALL_GEMINI_CLI=true --build-arg INSTALL_GROK_CLI=true -t ghcr.io/gitseed-dev/runner:0.1.5 ./apps/runner
```

### Third-party agent CLIs

| Runtime | Tier | Binary | License | In the image? |
| :--- | :--- | :--- | :--- | :--- |
| `opencode` | Core (Tier 1) | `opencode` | MIT | ✅ Pre-installed out of the box |
| `codex` | Core (Tier 1) | `codex` | Apache-2.0 | ✅ Pre-installed out of the box |
| `claude-code` | Core (Tier 1) | `claude` | Proprietary (Anthropic) | ✅ Pre-installed in local Compose/`Makefile` builds (`INCLUDE_PROPRIETARY_CLIS=true`); omitted in standalone `Dockerfile` builds (`false` default) and redistributed images |
| `antigravity` | Core (Tier 1) | `agy` | Proprietary (Google) | ✅ Pre-installed in local Compose/`Makefile` builds (`INCLUDE_PROPRIETARY_CLIS=true`, via `https://antigravity.google/cli/install.sh`); omitted in standalone `Dockerfile` builds (`false` default) and redistributed images |
| `gemini` | Opt-in (Tier 2) | `gemini` | Apache-2.0 | Opt-in only (`--build-arg INSTALL_GEMINI_CLI=true`); off by default |
| `grok-build` | Opt-in (Tier 2) | `grok` | Apache-2.0 source; prebuilt binary (xAI) | Opt-in only (`--build-arg INSTALL_GROK_CLI=true`, via `https://x.ai/cli/install.sh`); off by default |

The agent editor in the web UI checks which binaries your runner image actually contains and marks missing runtimes as **Not installed**. On Kubernetes, where the image can't be probed, set `RUNNER_RUNTIMES` on the API (e.g. `RUNNER_RUNTIMES=opencode,codex,claude-code,antigravity`) to declare what your image contains.

**`opencode` and `codex` are pre-installed out of the box in the published `ghcr.io/gitseed-dev/runner` image.** Building the runner locally (`docker compose build runner-image`, or `docker compose up -d --build` when building the full stack from source, where `INCLUDE_PROPRIETARY_CLIS=true` is the default) additionally pre-installs **`claude-code`** and **`antigravity` (`agy`)** (omitted from public registry images because of their redistribution terms). Tier 2 opt-in CLIs (**`gemini`**, **`grok-build`**) are disabled by default to keep image builds fast; pass `INSTALL_GEMINI_CLI=true` and/or `INSTALL_GROK_CLI=true` to include them.

Images published for third-party redistribution must omit proprietary vendor CLIs:

```bash
docker build --build-arg INCLUDE_PROPRIETARY_CLIS=false -t gitseed/runner ./apps/runner
```

To install `agy` / `grok` via custom installer URLs at build time:

```bash
docker build \
  --build-arg INCLUDE_PROPRIETARY_CLIS=true \
  --build-arg ANTIGRAVITY_INSTALL_URL="https://example.internal/install-agy.sh" \
  --build-arg GROK_CLI_INSTALL_URL="https://example.internal/install-grok.sh" \
  -t gitseed/runner:custom ./apps/runner
```

Or layer Claude Code, Antigravity, or Grok Build onto the published GHCR image:

```dockerfile
FROM ghcr.io/gitseed-dev/runner:0.1.5
USER root
RUN npm install -g @anthropic-ai/claude-code && npm cache clean --force
# Copy or install `agy` / `grok` into /usr/local/bin using the vendor's official distribution.
USER 1000:1000
```

Point GitSeed at your image with `RUNNER_IMAGE=your-org/gitseed-runner:tag`.

> You are responsible for complying with the terms of service of any model provider or agent CLI you connect to GitSeed (including restrictions on using consumer subscriptions such as Claude Pro/Max or ChatGPT Plus/Pro with third-party tools). Consumer subscription logins should belong to one person and be used for that person's own work. Use API keys for team-wide or unattended pipelines.

---

## Testing

```bash
uv run python -m pytest apps/runner/tests
```

