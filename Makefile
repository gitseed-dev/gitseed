IMAGE_REGISTRY ?= ghcr.io/gitseed-dev
VERSION ?= dev
# Local builds bundle Core proprietary agent CLIs (Claude Code, Antigravity)
# for convenience. Tier 2 opt-in CLIs (Gemini CLI, Grok Build) are OFF by default
# (set INSTALL_GEMINI_CLI=true or INSTALL_GROK_CLI=true to include them).
# Use `make build INCLUDE_PROPRIETARY_CLIS=false` for any runner image you push
# to a registry or otherwise redistribute.
INCLUDE_PROPRIETARY_CLIS ?= true
INSTALL_GEMINI_CLI ?= false
INSTALL_GROK_CLI ?= false

.DEFAULT_GOAL := help
.PHONY: help init setup dev test lint build migrate

help:     ## list available commands
	@grep -E '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) | \
	  awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-10s\033[0m %s\n", $$1, $$2}'

init:     ## generate .env with strong random secrets (on Windows PowerShell: .\scripts\init.ps1)
ifeq ($(OS),Windows_NT)
	powershell -NoProfile -ExecutionPolicy Bypass -File scripts/init.ps1
else
	./scripts/init.sh
endif

setup:    ## install all dependencies
	uv sync --all-packages
	pnpm install

dev:      ## build and run the full stack in Docker Compose (no hot reload; re-run after code changes)
	docker compose -f compose.yaml up --build

test:     ## run all tests
	uv run python -m pytest
	pnpm --filter web test

lint:     ## lint and type-check
	uv run ruff check .
	uv run mypy packages/common apps/core apps/cli apps/mcp apps/runner
	pnpm --filter web lint

build:    ## build both images (local runner image includes proprietary CLIs; INCLUDE_PROPRIETARY_CLIS=false for images you redistribute)
	docker build --build-arg GITSEED_VERSION=$(VERSION) -t $(IMAGE_REGISTRY)/gitseed:$(VERSION) .
	docker build \
		--build-arg GITSEED_VERSION=$(VERSION) \
		--build-arg INCLUDE_PROPRIETARY_CLIS=$(INCLUDE_PROPRIETARY_CLIS) \
		--build-arg INSTALL_CLAUDE_CODE=$${INSTALL_CLAUDE_CODE:-$(INCLUDE_PROPRIETARY_CLIS)} \
		--build-arg INSTALL_ANTIGRAVITY=$${INSTALL_ANTIGRAVITY:-$(INCLUDE_PROPRIETARY_CLIS)} \
		--build-arg INSTALL_GEMINI_CLI=$(INSTALL_GEMINI_CLI) \
		--build-arg INSTALL_GROK_CLI=$(INSTALL_GROK_CLI) \
		-t $(IMAGE_REGISTRY)/runner:$(VERSION) apps/runner

migrate:  ## apply database migrations
	docker compose run --rm api migrate
