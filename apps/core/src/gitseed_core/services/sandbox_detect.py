from __future__ import annotations

import json
import re
import tomllib
from collections.abc import Awaitable, Callable
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from gitseed_core.config import settings
from gitseed_core.models.user import User
from gitseed_core.services import git_browse
from gitseed_core.services import projects as projects_service
from gitseed_core.services.queries import list_project_repositories

ReadFile = Callable[[str], Awaitable[str]]

_SAFE_IMAGE_REF_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/:@-]{0,254}$")
_ALLOWED_OFFICIAL_REPOS = frozenset(
    {
        "python",
        "node",
        "golang",
        "rust",
        "ubuntu",
        "debian",
        "alpine",
        "ruby",
        "php",
        "openjdk",
        "eclipse-temurin",
        "dotnet",
        "deno",
        "bun",
        "elixir",
        "erlang",
        "swift",
        "gradle",
        "maven",
        "gcc",
        "busybox",
    }
)
_ALLOWED_IMAGE_PREFIXES: tuple[str, ...] = (
    "mcr.microsoft.com/devcontainers/",
    "mcr.microsoft.com/dotnet/",
    "ghcr.io/gitseed/",
    "gitseed/",
    "oven/bun:",
    "denoland/deno:",
)


def is_allowed_runner_image(image: str | None) -> bool:
    """Return True when `image` is a syntactically safe container reference for an Org Admin custom runner."""
    raw = str(image or "").strip()
    return bool(raw and _SAFE_IMAGE_REF_RE.match(raw) and ".." not in raw)


def is_allowed_sandbox_image(
    image: str | None,
    *,
    project_sandbox_config: dict[str, Any] | None = None,
) -> bool:
    """Return True when `image` matches an approved runtime base image or project-configured image."""
    raw = str(image or "").strip()
    if not raw or not _SAFE_IMAGE_REF_RE.match(raw) or ".." in raw:
        return False

    runner_img = str(getattr(settings, "RUNNER_IMAGE", "") or "").strip()
    if runner_img and (
        raw == runner_img or raw.split(":", 1)[0] == runner_img.split(":", 1)[0]
    ):
        return True

    if isinstance(project_sandbox_config, dict):
        proj_img = str(project_sandbox_config.get("image") or "").strip()
        if proj_img and raw == proj_img:
            return True

    extra_prefixes = [
        p.strip()
        for p in str(getattr(settings, "SANDBOX_ALLOWED_IMAGE_PREFIXES", "") or "").split(",")
        if p.strip()
    ]
    for prefix in (*_ALLOWED_IMAGE_PREFIXES, *extra_prefixes):
        if raw.startswith(prefix):
            return True

    # Strip tag/digest and optional official Docker Hub library prefix
    repo_part = raw.split("@", 1)[0].split(":", 1)[0]
    for lib_prefix in ("docker.io/library/", "index.docker.io/library/", "library/"):
        if repo_part.startswith(lib_prefix):
            repo_part = repo_part[len(lib_prefix) :]
            break
    if "/" not in repo_part and repo_part in _ALLOWED_OFFICIAL_REPOS:
        return True
    return False


def sanitize_run_json_image(
    raw_image: str | None,
    *,
    project_sandbox_config: dict[str, Any] | None = None,
    fallback: str = "python:3.12-slim",
) -> str:
    candidate = str(raw_image or "").strip()
    if candidate and is_allowed_sandbox_image(
        candidate, project_sandbox_config=project_sandbox_config
    ):
        return candidate
    return fallback


def _apply_project_sandbox_overrides(
    base_config: dict[str, Any],
    project_sandbox_config: dict[str, Any] | None,
) -> dict[str, Any]:
    """Overlay non-empty settings from `project.sandbox_config` onto a base run config."""
    if not isinstance(project_sandbox_config, dict) or not project_sandbox_config:
        return base_config

    merged = dict(base_config)
    has_override = False

    img = str(project_sandbox_config.get("image") or "").strip()
    if img:
        merged["image"] = img
        has_override = True

    setup_cmd = str(project_sandbox_config.get("setup_command") or "").strip()
    if setup_cmd:
        merged["setup_command"] = setup_cmd
        has_override = True

    run_cmd = str(project_sandbox_config.get("run_command") or "").strip()
    if run_cmd:
        merged["run_command"] = run_cmd
        has_override = True

    test_cmd = str(project_sandbox_config.get("test_command") or "").strip()
    if test_cmd:
        merged["test_command"] = test_cmd
        has_override = True

    raw_globs = project_sandbox_config.get("artifact_globs")
    if isinstance(raw_globs, list):
        cleaned_globs = [str(g).strip() for g in raw_globs if str(g).strip()]
        if cleaned_globs:
            merged["artifact_globs"] = cleaned_globs
            has_override = True

    runner_img = str(project_sandbox_config.get("runner_image") or "").strip()
    if runner_img:
        merged["runner_image"] = runner_img

    preset = str(project_sandbox_config.get("stack_preset") or "").strip().lower()
    if preset == "android" and not merged.get("environment_note"):
        merged["environment_note"] = (
            "Android builds require an image with ANDROID_HOME / Android SDK Command-Line Tools "
            "and accepted SDK licenses (configure a custom image or Runner Dockerfile)."
        )
    elif preset == "apple-ios" and not merged.get("environment_note"):
        merged["environment_note"] = (
            "Apple xcodebuild and iOS Simulator require macOS hosts and cannot run in Linux containers. "
            "Agents can edit Swift/Xcode code and verify via macOS CI."
        )

    if has_override:
        merged["source"] = "project_settings"
        if not test_cmd and base_config.get("source") != "run_json":
            merged["test_command"] = None
    return merged


_CODE_BLOCK_RE = re.compile(
    r"```(?:bash|sh|shell|zsh|console|terminal|cmd)?\s*\n(.*?)```",
    re.IGNORECASE | re.DOTALL,
)
_SAFE_RUN_PREFIXES = (
    "python ",
    "python3 ",
    "uv run ",
    "poetry run ",
    "npm run ",
    "npm start",
    "pnpm ",
    "yarn ",
    "node ",
    "npx ",
    "go run ",
    "cargo run",
    "./gradlew ",
    "gradle ",
    "./mvnw ",
    "mvn ",
    "dotnet ",
    "swift ",
    "make ",
    "sh ",
    "bash ",
)
_SAFE_TEST_PREFIXES = (
    "pytest",
    "python -m pytest",
    "python3 -m pytest",
    "python -m unittest",
    "python3 -m unittest",
    "uv run pytest",
    "poetry run pytest",
    "npm test",
    "npm run test",
    "pnpm test",
    "yarn test",
    "vitest",
    "jest",
    "go test",
    "cargo test",
    "./gradlew test",
    "./mvnw test",
    "mvn test",
    "dotnet test",
    "swift test",
    "make test",
)


def _extract_doc_command_hints(markdown_text: str) -> dict[str, str]:
    """Extract safe `run_command`, `test_command`, and `setup_command` hints from README.md or AGENTS.md."""
    if not markdown_text or not markdown_text.strip():
        return {}

    hints: dict[str, str] = {}
    for match in _CODE_BLOCK_RE.finditer(markdown_text):
        block = match.group(1)
        for raw_line in block.splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#"):
                continue
            if line.startswith("$ "):
                line = line[2:].strip()
            elif line.startswith("> "):
                line = line[2:].strip()
            if not line or len(line) > 160:
                continue
            # Ignore multi-statement chains with dangerous redirects or subshells
            if any(
                tok in line
                for tok in ("sudo ", "rm -rf", "curl ", "wget ", "`", "$(")
            ):
                continue

            lower_line = line.lower()
            if "setup_command" not in hints and (
                lower_line.startswith("pip install ")
                or lower_line.startswith("pip3 install ")
                or lower_line.startswith("npm install")
                or lower_line.startswith("npm ci")
                or lower_line.startswith("pnpm install")
                or lower_line.startswith("yarn install")
            ):
                hints["setup_command"] = line
                continue

            if "test_command" not in hints and any(
                lower_line.startswith(p) for p in _SAFE_TEST_PREFIXES
            ):
                hints["test_command"] = line
                continue

            if (
                "run_command" not in hints
                and any(lower_line.startswith(p) for p in _SAFE_RUN_PREFIXES)
                and not any(lower_line.startswith(p) for p in _SAFE_TEST_PREFIXES)
                and "install" not in lower_line
            ):
                hints["run_command"] = line

    return hints


def _parse_pyproject_entrypoints(toml_text: str) -> dict[str, str]:
    """Inspect `pyproject.toml` for `[project.scripts]` or `[tool.poetry.scripts]` CLI entrypoints."""
    if not toml_text or not toml_text.strip():
        return {}
    try:
        data = tomllib.loads(toml_text)
    except Exception:
        return {}
    if not isinstance(data, dict):
        return {}

    result: dict[str, str] = {}
    proj = data.get("project")
    if isinstance(proj, dict):
        scripts = proj.get("scripts")
        if isinstance(scripts, dict) and scripts:
            first_script, target = next(iter(scripts.items()))
            if isinstance(first_script, str) and first_script.strip():
                result["run_command"] = first_script.strip()
            elif isinstance(target, str) and ":" in target:
                mod = target.split(":", 1)[0].strip()
                if mod:
                    result["run_command"] = f"python -m {mod}"

    tool = data.get("tool")
    if isinstance(tool, dict):
        poetry = tool.get("poetry")
        if isinstance(poetry, dict) and "run_command" not in result:
            p_scripts = poetry.get("scripts")
            if isinstance(p_scripts, dict) and p_scripts:
                first_script = next(iter(p_scripts.keys()))
                if isinstance(first_script, str) and first_script.strip():
                    result["run_command"] = first_script.strip()

    return result


def _run_config(
    source: str,
    ref: str,
    *,
    run: str,
    test: str | None,
    image: str = "python:3.12-slim",
    setup: str | None = None,
    artifacts: list[str] | None = None,
    detected_stack: str | None = None,
    detected_label: str | None = None,
    environment_note: str | None = None,
) -> dict[str, Any]:
    return {
        "source": source,
        "ref": ref,
        "image": image,
        "setup_command": setup,
        "run_command": run,
        "test_command": test,
        "artifact_globs": artifacts or [],
        "detected_stack": detected_stack,
        "detected_label": detected_label,
        "environment_note": environment_note,
    }


def _run_json_config(
    parsed: dict[str, Any], ref: str, project_config: dict[str, Any]
) -> dict[str, Any]:
    """Build the run config described by a repository's `.gitseed/run.json`."""
    return _run_config(
        "run_json",
        ref,
        image=sanitize_run_json_image(
            str(parsed.get("image") or "").strip() or None,
            project_sandbox_config=project_config,
        ),
        setup=str(parsed.get("setup_command") or "").strip() or None,
        run=str(parsed.get("run_command") or parsed.get("command") or "").strip(),
        test=str(parsed.get("test_command") or "").strip() or None,
        artifacts=[
            str(g).strip() for g in (parsed.get("artifact_globs") or []) if str(g).strip()
        ],
    )


async def _detect_node_commands(
    package_json: str, hints: dict[str, str], read_file: ReadFile
) -> tuple[str, str]:
    """Return the run and test commands for a Node.js project."""
    run_cmd = hints.get("run_command") or "npm start"
    test_cmd = hints.get("test_command") or "npm test"
    try:
        pkg_json = json.loads(await read_file(package_json) or "{}")
        scripts = pkg_json.get("scripts") if isinstance(pkg_json, dict) else {}
        if isinstance(scripts, dict):
            if "start" in scripts:
                run_cmd = "npm start"
            elif "build" in scripts:
                run_cmd = "npm run build"
            elif "dev" in scripts and hints.get("run_command"):
                run_cmd = hints["run_command"]
            if "test" in scripts:
                test_cmd = "npm test"
    except Exception:
        pass
    return run_cmd, test_cmd


async def _detect_python_commands(
    files: dict[str, str], py_files: list[str], hints: dict[str, str], read_file: ReadFile
) -> tuple[str | None, str]:
    """Return the setup and run commands for a Python project."""
    setup: str | None = None
    entrypoints: dict[str, str] = {}
    if "requirements.txt" in files:
        setup = f"pip install -q -r {files['requirements.txt']}"
    if "pyproject.toml" in files:
        setup = setup or "pip install -q -e . pytest 2>/dev/null || pip install -q pytest"
        try:
            entrypoints = _parse_pyproject_entrypoints(
                await read_file(files["pyproject.toml"])
            )
        except Exception:
            pass
    else:
        setup = setup or hints.get("setup_command") or None

    entry_file = next(
        (files[f] for f in ("main.py", "app.py", "cli.py", "run.py") if f in files),
        py_files[0] if py_files else None,
    )
    if entry_file:
        return setup, f"python {entry_file}"
    run_cmd = entrypoints.get("run_command") or hints.get("run_command") or "pytest -v"
    return setup, run_cmd


async def _detect_stack(
    names: set[str], readme_text: str, ref: str, read_file: ReadFile
) -> dict[str, Any]:
    """Guess how to run a repository from its root files and documentation."""
    files = {n.lower(): n for n in names}

    # Command hints: AGENTS.md / CLAUDE.md win over the README
    hints: dict[str, str] = {}
    for agent_doc in ("agents.md", "claude.md"):
        if agent_doc in files:
            try:
                hints.update(_extract_doc_command_hints(await read_file(files[agent_doc])))
            except Exception:
                pass
    if readme_text:
        for k, v in _extract_doc_command_hints(readme_text).items():
            hints.setdefault(k, v)
    run_hint, test_hint = hints.get("run_command"), hints.get("test_command")

    if files.keys() & {"gradlew", "build.gradle", "build.gradle.kts"}:
        is_android = bool({"android", "local.properties"} & files.keys())
        if not is_android:
            for gradle_key in ("build.gradle", "build.gradle.kts", "settings.gradle", "settings.gradle.kts"):
                if gradle_key in files:
                    try:
                        g_txt = (await read_file(files[gradle_key])).lower()
                        if "com.android." in g_txt or "android {" in g_txt:
                            is_android = True
                            break
                    except Exception:
                        pass
        if is_android:
            return _run_config(
                "auto_detected",
                ref,
                image="eclipse-temurin:21-jdk",
                setup="chmod +x gradlew 2>/dev/null || true",
                run=run_hint or "./gradlew assembleDebug",
                test=test_hint or "./gradlew test",
                artifacts=["**/*.apk", "**/*.aab"],
                detected_stack="android",
                detected_label="Android (Gradle — Android SDK image required)",
                environment_note=(
                    "Android builds require an image with ANDROID_HOME / Android SDK Command-Line Tools "
                    "and accepted SDK licenses (configure a custom image or Runner Dockerfile)."
                ),
            )
        return _run_config(
            "auto_detected",
            ref,
            image="eclipse-temurin:21-jdk",
            setup="chmod +x gradlew 2>/dev/null || true",
            run=run_hint or "./gradlew assembleDebug",
            test=test_hint or "./gradlew test",
            artifacts=["**/*.apk", "**/*.aab", "**/build/libs/*.jar"],
            detected_stack="java-gradle",
            detected_label="Java / Kotlin (Gradle · JDK 21)",
        )

    if files.keys() & {"pom.xml", "mvnw"}:
        has_mvnw = "mvnw" in files
        return _run_config(
            "auto_detected",
            ref,
            image="maven:3.9-eclipse-temurin-21",
            setup="chmod +x mvnw 2>/dev/null || true" if has_mvnw else None,
            run=run_hint or ("./mvnw package -DskipTests" if has_mvnw else "mvn package -DskipTests"),
            test=test_hint or ("./mvnw test" if has_mvnw else "mvn test"),
            artifacts=["**/target/*.jar"],
            detected_stack="java-maven",
            detected_label="Java (Maven · JDK 21)",
        )

    if any(k.endswith((".sln", ".slnx", ".csproj", ".fsproj")) for k in files) or "global.json" in files:
        return _run_config(
            "auto_detected",
            ref,
            image="mcr.microsoft.com/dotnet/sdk:9.0",
            run=run_hint or "dotnet build",
            test=test_hint or "dotnet test",
            artifacts=["**/bin/Release/**/*", "**/*.nupkg"],
            detected_stack="dotnet",
            detected_label=".NET 9 SDK",
        )

    if "package.json" in files:
        run_cmd, test_cmd = await _detect_node_commands(
            files["package.json"], hints, read_file
        )
        return _run_config(
            "auto_detected",
            ref,
            image="node:22-bookworm-slim",
            setup=hints.get("setup_command") or "npm install",
            run=run_cmd,
            test=test_cmd,
            artifacts=["dist/**/*", "build/**/*", "*.tgz"],
            detected_stack="node",
            detected_label="Node.js / TypeScript",
        )

    py_files = sorted(
        n
        for n in names
        if n.endswith(".py")
        and not n.startswith("test_")
        and not n.endswith("_test.py")
        and n not in ("setup.py", "conftest.py")
    )
    if (
        files.keys() & {"pyproject.toml", "requirements.txt"}
        or py_files
        or str(run_hint or "").startswith(("python", "uv run", "poetry run"))
    ):
        setup_cmd, run_cmd = await _detect_python_commands(
            files, py_files, hints, read_file
        )
        return _run_config(
            "auto_detected",
            ref,
            setup=setup_cmd,
            run=run_cmd,
            test=test_hint or "pytest -v",
            artifacts=["dist/*", "*.whl"],
            detected_stack="python",
            detected_label="Python 3.12",
        )

    if "cargo.toml" in files:
        return _run_config(
            "auto_detected",
            ref,
            image="rust:1.82-slim",
            run=run_hint or "cargo run",
            test=test_hint or "cargo test",
            artifacts=["target/release/*"],
            detected_stack="rust",
            detected_label="Rust (Cargo)",
        )

    if "go.mod" in files:
        return _run_config(
            "auto_detected",
            ref,
            image="golang:1.23-alpine",
            run=run_hint or "go run .",
            test=test_hint or "go test ./...",
            artifacts=["bin/*"],
            detected_stack="go",
            detected_label="Go 1.23",
        )

    if any(k.endswith((".xcodeproj", ".xcworkspace")) for k in files) or "podfile" in files:
        return _run_config(
            "auto_detected",
            ref,
            image="swift:6.0",
            run=run_hint or "swift --version",
            test=test_hint,
            detected_stack="apple-ios",
            detected_label="Apple / iOS (Xcode — macOS CI required)",
            environment_note=(
                "Apple xcodebuild and iOS Simulator require macOS hosts and cannot run in Linux containers. "
                "Agents can edit Swift/Xcode code and verify via macOS CI."
            ),
        )

    if "package.swift" in files:
        return _run_config(
            "auto_detected",
            ref,
            image="swift:6.0",
            run=run_hint or "swift build",
            test=test_hint or "swift test",
            detected_stack="swift",
            detected_label="Swift 6 (Linux Package)",
        )

    if run_hint or test_hint:
        return _run_config(
            "auto_detected",
            ref,
            setup=hints.get("setup_command"),
            run=run_hint or "ls -la",
            test=test_hint or "pytest",
            detected_stack="default",
            detected_label="Python 3.12 (Default)",
        )
    return _run_config(
        "default",
        ref,
        run="ls -la",
        test="pytest",
        detected_stack="default",
        detected_label="Python 3.12 (Default)",
    )


async def get_sandbox_run_config(
    session: AsyncSession,
    actor: User,
    project_id_or_slug: str,
    *,
    repo_id: int | None = None,
    ref: str | None = None,
) -> dict[str, Any]:
    """Resolve sandbox run config from Project Settings, `.gitseed/run.json`, or stack auto-detection."""
    project = await projects_service.get_project(session, actor, project_id_or_slug)
    proj_cfg = (
        project.sandbox_config if isinstance(project.sandbox_config, dict) else {}
    )
    repo_rows = await list_project_repositories(session, project.id)
    if not repo_rows:
        return _apply_project_sandbox_overrides(
            _run_config("default", ref or "main", run="python3 --version", test="pytest"),
            proj_cfg,
        )

    repo = next(
        (r for r in repo_rows if repo_id is not None and r.id == repo_id), repo_rows[0]
    )
    target_ref = (ref or repo.default_branch or "main").strip()
    candidate_refs = list(dict.fromkeys([target_ref, repo.default_branch]))

    async def _read_file(path: str, at_ref: str) -> str:
        blob = await git_browse.get_repo_blob(
            session,
            actor,
            project.id,
            repo.id,  # type: ignore[arg-type]
            ref=at_ref,
            path=path,
        )
        return str(blob.get("content") or "")

    # 1. `.gitseed/run.json` on the requested ref, then on the default branch
    for candidate_ref in candidate_refs:
        try:
            content = await _read_file(".gitseed/run.json", candidate_ref)
            parsed = json.loads(content) if content.strip() else None
            if isinstance(parsed, dict):
                return _apply_project_sandbox_overrides(
                    _run_json_config(parsed, candidate_ref, proj_cfg), proj_cfg
                )
        except Exception:
            pass

    # 2. Detect the stack from the root directory and documentation hints
    effective_ref = target_ref
    entries: list[dict[str, Any]] = []
    readme_text = ""
    for candidate_ref in candidate_refs:
        try:
            tree = await git_browse.get_repo_tree(
                session,
                actor,
                project.id,
                repo.id,  # type: ignore[arg-type]
                ref=candidate_ref,
                path="",
            )
            entries = tree.get("entries") or []
            readme_obj = tree.get("readme")
            if isinstance(readme_obj, dict) and isinstance(
                readme_obj.get("content"), str
            ):
                readme_text = readme_obj["content"]
            effective_ref = candidate_ref
            if entries:
                break
        except Exception:
            continue

    async def _read_at_ref(path: str) -> str:
        return await _read_file(path, effective_ref)

    names = {str(e.get("name") or "") for e in entries if isinstance(e, dict)}
    detected = await _detect_stack(names, readme_text, effective_ref, _read_at_ref)
    return _apply_project_sandbox_overrides(detected, proj_cfg)

