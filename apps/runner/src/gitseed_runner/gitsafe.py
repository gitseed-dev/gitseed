"""Hardened Git wrapper, hostile repo neutralization, clean commit builder, and diff scanner."""

from __future__ import annotations

import base64
import binascii
import bisect
import contextlib
import fnmatch
import json
import logging
import os
import re
import shutil
import stat
import subprocess
import tempfile
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any
from urllib.parse import urlsplit, urlunsplit

logger = logging.getLogger("gitseed_runner")

SYSTEM_BIN_DIRS: tuple[str, ...] = ("/usr/local/bin", "/usr/bin", "/bin")

SAFE_GIT_CONFIG_ARGS: tuple[str, ...] = (
    "-c",
    "core.hooksPath=/dev/null",
    "-c",
    "core.fsmonitor=false",
    "-c",
    "credential.helper=",
    "-c",
    "core.attributesFile=/dev/null",
    "-c",
    "core.excludesFile=/dev/null",
    "-c",
    "protocol.file.allow=never",
    "-c",
    "protocol.ext.allow=never",
    "-c",
    "core.sshCommand=ssh",
    "-c",
    "core.quotePath=false",
    "-c",
    "core.autocrlf=input",
)

SAFE_GIT_ENV: dict[str, str] = {
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_CONFIG_GLOBAL": "/dev/null",
    "GIT_TERMINAL_PROMPT": "0",
}

_STRIPPED_GIT_ENV_KEYS: frozenset[str] = frozenset(
    {
        "GITSEED_RUN_TOKEN",
        "GITSEED_SECRET_KEY",
        "LITELLM_MASTER_KEY",
        "POSTGRES_PASSWORD",
        "OPENAI_API_KEY",
        "ANTHROPIC_API_KEY",
        "GEMINI_API_KEY",
        "GOOGLE_API_KEY",
        "XAI_API_KEY",
        "AWS_ACCESS_KEY_ID",
        "AWS_SECRET_ACCESS_KEY",
        "AWS_SESSION_TOKEN",
        "AWS_BEARER_TOKEN_BEDROCK",
        "GITHUB_TOKEN",
        "GH_TOKEN",
        "GITLAB_TOKEN",
        "GIT_DIR",
        "GIT_WORK_TREE",
        "GIT_COMMON_DIR",
        "GIT_INDEX_FILE",
        "GIT_OBJECT_DIRECTORY",
        "GIT_ALTERNATE_OBJECT_DIRECTORIES",
        "GIT_CONFIG_PARAMETERS",
        "GIT_CONFIG_COUNT",
        "GIT_ASKPASS",
        "SSH_ASKPASS",
        "GIT_SSH",
        "GIT_SSH_COMMAND",
    }
)

DEFAULT_MAX_FILE_BYTES = 5 * 1024 * 1024  # 5 MiB
DEFAULT_MAX_DIFF_BYTES = 20 * 1024 * 1024  # 20 MiB

UNBORN_REPO_SHA = "0" * 40
GIT_EMPTY_TREE_SHA = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"


def is_unborn_repo_sha(sha: str | None) -> bool:
    """Return True when `sha` is the all-zeros sentinel representing an unborn (0-commit) repository."""
    if not sha:
        return False
    return bool(re.fullmatch(r"0{40,64}", str(sha).strip()))

PRESERVED_GITSEED_PATHS: tuple[str, ...] = (".gitseed/run.json",)

INTERNAL_EXCLUDED_PATHS: tuple[str, ...] = (
    ".gitseed/output.json",
    ".gitseed/prompt.md",
    ".gitseed/deps.sha256",
    ".gitseed/attachments",
    ".gitseed/related",
    ".gitseed/artifacts",
    ".gitseed/previous_artifacts",
    ".gitseed/routine_context.json",
    "opencode.json",
    ".gitseed-worktrees",
)

_DANGEROUS_GIT_CONFIG_SECTIONS: frozenset[str] = frozenset(
    {
        "alias",
        "filter",
        "credential",
        "include",
        "includeif",
        "fsmonitor",
        "pager",
        "sendemail",
        "man",
        "guitool",
        "difftool",
        "mergetool",
    }
)

_DANGEROUS_GIT_CONFIG_KEYS_BY_SECTION: dict[str, frozenset[str]] = {
    "core": frozenset(
        {
            "sshcommand",
            "askpass",
            "fsmonitor",
            "fsmonitorhookversion",
            "pager",
            "editor",
            "hookspath",
            "gitproxy",
            "attributesfile",
            "excludesfile",
        }
    ),
    "diff": frozenset({"external", "textconv", "command"}),
    "merge": frozenset({"driver"}),
    "gpg": frozenset({"program"}),
    "interactive": frozenset({"difffilter"}),
    "sequence": frozenset({"editor"}),
    "remote": frozenset({"uploadpack", "receivepack", "proxycommand", "vcs"}),
}

HARDCODED_BLOCKED_PATTERNS: tuple[str, ...] = (
    ".vscode/**",
    ".git/**",
    "**/.git/**",
    ".env",
    ".env.local",
    ".env.production",
    ".env.development",
    ".env.staging",
    "*id_rsa*",
    "*id_dsa*",
    "*id_ecdsa*",
    "*id_ed25519*",
    "*.pem",
    "*.p12",
    "*.pfx",
)

SECRET_SCAN_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("aws_access_key_id", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("aws_sts_key_id", re.compile(r"\bASIA[0-9A-Z]{16}\b")),
    ("aws_bedrock_api_key", re.compile(r"\bABSK[A-Za-z0-9+/=_-]{20,512}\b")),
    (
        "aws_secret_access_key",
        re.compile(
            r"\b(?i:aws_secret_access_key)\b\s*[:=]\s*[\"']?[A-Za-z0-9/+=]{32,64}[\"']?"
        ),
    ),
    ("stripe_api_key", re.compile(r"\b(?:sk|rk)_live_[A-Za-z0-9_]{10,255}\b")),
    ("stripe_webhook_secret", re.compile(r"\bwhsec_[A-Za-z0-9_]{12,255}\b")),
    (
        "github_token",
        re.compile(
            r"\b(?:ghp|gho|ghs|ghu|ghr)_[A-Za-z0-9_]{20,255}\b"
            r"|\bgithub_pat_[A-Za-z0-9_]{20,255}\b"
        ),
    ),
    ("gitlab_pat", re.compile(r"\bglpat-[A-Za-z0-9_\-=]{20,255}\b")),
    ("slack_token", re.compile(r"\bxox[baprs]-[A-Za-z0-9\-]{10,255}\b")),
    (
        "private_key_pem",
        re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |DSA |ENCRYPTED |)?PRIVATE KEY-----"),
    ),
    ("google_api_key", re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b")),
    ("google_oauth_token", re.compile(r"\bya29\.[0-9A-Za-z_-]{20,}\b")),
    ("xai_api_key", re.compile(r"\bxai-[A-Za-z0-9]{20,}\b")),
    ("gitseed_token", re.compile(r"(?<![A-Za-z0-9_])gs(?:p|sse|r|a|i)_(?![A-Za-z0-9_.-]*\.\.)[A-Za-z0-9_.-]{16,}")),
    ("anthropic_api_key", re.compile(r"\bsk-ant-[A-Za-z0-9_\-]{16,255}\b")),
    ("openai_api_key", re.compile(r"\bsk-(?:proj-|live-|svcacct-)?[A-Za-z0-9_\-]{20,255}\b")),
    ("huggingface_token", re.compile(r"\bhf_[A-Za-z0-9]{20,255}\b")),
    ("groq_api_key", re.compile(r"\bgsk_[A-Za-z0-9]{20,255}\b")),
    ("perplexity_api_key", re.compile(r"\bpplx-[A-Za-z0-9]{20,255}\b")),
    ("replicate_api_token", re.compile(r"\br8_[A-Za-z0-9]{20,255}\b")),
    (
        "sendgrid_api_key",
        re.compile(r"\bSG\.[A-Za-z0-9_-]{16,128}\.[A-Za-z0-9_-]{16,128}\b"),
    ),
    ("digitalocean_token", re.compile(r"\bdo[po]_v1_[a-f0-9]{48,64}\b")),
    ("supabase_token", re.compile(r"\bsbp_[a-f0-9]{30,64}\b")),
    ("npm_access_token", re.compile(r"\bnpm_[A-Za-z0-9]{24,128}\b")),
    ("pypi_upload_token", re.compile(r"\bpypi-[A-Za-z0-9_-]{32,255}\b")),
    ("linear_api_key", re.compile(r"\blin_api_[A-Za-z0-9]{24,128}\b")),
)

SECRET_SCAN_PATTERNS = SECRET_SCAN_RULES

_SECRET_SUBSTRING_TRIGGERS: tuple[str, ...] = (
    "AKIA",
    "ASIA",
    "ABSK",
    "_live_",
    "whsec_",
    "ghp_",
    "gho_",
    "ghs_",
    "ghu_",
    "ghr_",
    "github_pat_",
    "glpat-",
    "xoxb-",
    "xoxa-",
    "xoxp-",
    "xoxr-",
    "xoxs-",
    "PRIVATE KEY-----",
    "AIza",
    "ya29.",
    "xai-",
    "gsp_",
    "gssse_",
    "gsr_",
    "gsa_",
    "gsi_",
    "sk-",
    "hf_",
    "gsk_",
    "pplx-",
    "r8_",
    "SG.",
    "dop_v1_",
    "doo_v1_",
    "sbp_",
    "npm_",
    "pypi-",
    "lin_api_",
)


_AWS_SECRET_KEY_NAME_RE: re.Pattern[str] = re.compile(
    r"aws_secret_access_key", re.IGNORECASE
)


def _contains_any_secret_trigger(text: str) -> bool:
    """Ultra-fast C-level substring gate before invoking multi-branch regexes."""
    for trig in _SECRET_SUBSTRING_TRIGGERS:
        if trig in text:
            return True
    if ("_" in text) and bool(_AWS_SECRET_KEY_NAME_RE.search(text)):
        return True
    return False


_FAST_DIRECT_SECRET_RE: re.Pattern[str] = re.compile(
    "|".join(f"(?:{pat.pattern})" for _, pat in SECRET_SCAN_RULES)
)

_UNBOUNDED_SPLIT_TRIGGER_RE: re.Pattern[str] = re.compile(
    r"AKIA[0-9A-Z]{16}"
    r"|ASIA[0-9A-Z]{16}"
    r"|ABSK[A-Za-z0-9+/=_-]{20}"
    r"|(?i:aws_secret_access_key)\s*[:=]"
    r"|(?:sk|rk)_live_[A-Za-z0-9_]{10}"
    r"|whsec_[A-Za-z0-9_]{12}"
    r"|(?:ghp|gho|ghs|ghu|ghr)_[A-Za-z0-9_]{20}"
    r"|github_pat_[A-Za-z0-9_]{20}"
    r"|glpat-[A-Za-z0-9_\-=]{20}"
    r"|xox[baprs]-[A-Za-z0-9\-]{10}"
    r"|-----BEGIN (?:RSA |EC |OPENSSH |DSA |ENCRYPTED |)?PRIVATE KEY-----"
    r"|AIza[0-9A-Za-z_-]{35}"
    r"|ya29\.[0-9A-Za-z_-]{20}"
    r"|xai-[A-Za-z0-9]{20}"
    r"|gs(?:p|sse|r|a|i)_[A-Za-z0-9_.-]{16}"
    r"|sk-ant-[A-Za-z0-9_\-]{16}"
    r"|sk-(?:proj-|live-|svcacct-)?[A-Za-z0-9_\-]{20}"
    r"|hf_[A-Za-z0-9]{20}"
    r"|gsk_[A-Za-z0-9]{20}"
    r"|pplx-[A-Za-z0-9]{20}"
    r"|r8_[A-Za-z0-9]{20}"
    r"|SG\.[A-Za-z0-9_-]{16,128}\.[A-Za-z0-9_-]{16}"
    r"|do[po]_v1_[a-f0-9]{48}"
    r"|sbp_[a-f0-9]{30}"
    r"|npm_[A-Za-z0-9]{24}"
    r"|pypi-[A-Za-z0-9_-]{32}"
    r"|lin_api_[A-Za-z0-9]{24}"
    r"|://[^/\s\"'`<>@:]+:[^/\s\"'`<>@]+@"
)

_CONN_URI_SECRET_RE: re.Pattern[str] = re.compile(
    r"\b(?:postgres(?:ql)?|mysql|mariadb|mongodb(?:\+srv)?|redis|rediss|amqps?|mssql|cockroachdb)"
    r"(?:\+[a-z0-9_]+)?://([^/\s\"'`<>@:]+):([^/\s\"'`<>@]+)@([^\s/\"'`<>:@]+)",
    re.IGNORECASE,
)

_PLACEHOLDER_URI_PASSWORDS: frozenset[str] = frozenset(
    {
        "password",
        "pass",
        "pwd",
        "secret",
        "changeme",
        "placeholder",
        "example",
        "none",
        "null",
        "test",
        "testing",
        "dev",
        "local",
        "postgres",
        "mysql",
        "mariadb",
        "redis",
        "root",
        "admin",
        "guest",
        "user",
        "xxxx",
        "redacted",
        "***",
        "...",
    }
)

_LOCAL_DEV_URI_HOSTS: frozenset[str] = frozenset(
    {
        "localhost",
        "127.0.0.1",
        "::1",
        "0.0.0.0",
        "example.com",
        "db.example.com",
        "host.docker.internal",
    }
)

_HEX_ESCAPE_RE: re.Pattern[str] = re.compile(
    r"\\x([0-9a-fA-F]{2})|\\u([0-9a-fA-F]{4})"
)
_QUOTED_LITERAL_RE: re.Pattern[str] = re.compile(
    r'"((?:\\.|[^"\\\r\n]){0,512})"|\'((?:\\.|[^\'\\\r\n]){0,512})\'|`((?:\\.|[^`\\\r\n]){0,512})`'
)
_PLAIN_QUOTED_SPAN_RE: re.Pattern[str] = re.compile(
    r'"[^"\r\n]{0,256}"|\'[^\'\r\n]{0,256}\'|`[^`\r\n]{0,256}`'
)
_ESCAPED_QUOTED_SPAN_RE: re.Pattern[str] = re.compile(
    r'"(?:\\.|[^"\\\r\n]){0,256}"|\'(?:\\.|[^\'\\\r\n]){0,256}\'|`(?:\\.|[^`\\\r\n]){0,256}`'
)
_STRIP_QUOTES_TRANS: dict[int, int | None] = str.maketrans("", "", "\"'`")
_DIFF_STRUCT_RE: re.Pattern[str] = re.compile(
    r"^(?:(diff --git )|(\+\+\+ )([^\r\n]*)|@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@[^\r\n]*)",
    re.MULTILINE,
)
_ADDED_HUNK_LINE_RE: re.Pattern[str] = re.compile(r"^\+(.*)$", re.MULTILINE)
_TEMPLATE_INTERP_CLEAN_RE: re.Pattern[str] = re.compile(
    r"""(?:\$\{|\{|\}|"|'|`)"""
)
_FSTRING_PREFIX_STRIP_RE: re.Pattern[str] = re.compile(
    r"\bf(?=(?:AKIA|ASIA|ABSK|sk_|rk_|whsec_|sk-|gh[pousr]_|github_pat_|glpat-|xox[baprs]-|AIza|xai-|hf_|gsk_|pplx-|r8_|SG\.|npm_|pypi-|lin_api_))"
)
_ENCODED_CANDIDATE_RE: re.Pattern[str] = re.compile(r"[A-Za-z0-9+/=_-]{24,1024}")
_HEX_TOKEN_RE: re.Pattern[str] = re.compile(r"^[0-9a-fA-F]{36,1024}$")
_CHARCODE_ARRAY_PRECHECK_RE: re.Pattern[str] = re.compile(
    r"(?:chr\s*\(|fromCharCode|\[\s*\d{2,3}\s*,\s*\d{2,3}\s*,\s*\d{2,3})"
)
_SMALL_INT_RE: re.Pattern[str] = re.compile(r"\b\d{2,3}\b")
_ADJACENT_CONCAT_GAP_RE: re.Pattern[str] = re.compile(r"^[\s+&.()\\|]*$")
_BACKTICK_CODE_GAP_RE: re.Pattern[str] = re.compile(
    r"^(?:[\s+&.()\\|,]*|\s*\r?\n[\sA-Za-z0-9_:=;,+()\\]*)$"
)
_HUNK_COMBINE_HINT_RE: re.Pattern[str] = re.compile(
    r"(?:\+|join|concat|reduce|format|append|extend|push|write|Buffer|StringBuilder|%s|\$\{|f\"|f')",
    re.IGNORECASE,
)


def strip_url_credentials(url: str) -> str:
    """Remove any embedded username:password@ credentials from an HTTP(S) Git URL."""
    if not url:
        return url
    try:
        parts = urlsplit(url)
        if not parts.scheme or "@" not in parts.netloc:
            return url
        host_part = parts.netloc.rsplit("@", 1)[-1]
        return urlunsplit((parts.scheme, host_part, parts.path, parts.query, parts.fragment))
    except Exception:
        return re.sub(r"://[^/@]+@", "://", url)


def is_local_repo_path(url: str) -> bool:
    """Return True if url refers to a local filesystem path or file:// repository URL."""
    cleaned = (url or "").strip()
    if (
        not cleaned
        or cleaned.startswith(("git@", "\\\\", "//"))
        or cleaned.lower().startswith("ext::")
    ):
        return False
    if "://" in cleaned:
        if not cleaned.lower().startswith("file://"):
            return False
        parts = urlsplit(cleaned)
        if (
            parts.netloc
            and parts.netloc.lower() != "localhost"
            and not re.fullmatch(r"[A-Za-z]:", parts.netloc)
        ):
            return False
        return bool(parts.path)
    if re.match(r"^[A-Za-z]:[/\\]", cleaned):
        return True
    if cleaned.startswith(("/", "./", "../", ".\\", "..\\")):
        return True
    first_sep = min(
        (idx for idx in (cleaned.find("/"), cleaned.find("\\")) if idx != -1),
        default=-1,
    )
    colon_idx = cleaned.find(":")
    if colon_idx > 1 and (first_sep == -1 or colon_idx < first_sep):
        return False
    with contextlib.suppress(OSError):
        return Path(cleaned).exists()
    return False


def build_safe_git_env(
    *,
    extra_env: dict[str, str] | None = None,
) -> dict[str, str]:
    """Construct a hardened Git environment where system binary dirs precede all other paths."""
    env = {
        k: v
        for k, v in os.environ.items()
        if k not in _STRIPPED_GIT_ENV_KEYS
        and not k.endswith(("_TOKEN", "_SECRET", "_SECRET_KEY", "_MASTER_KEY", "_API_KEY"))
    }
    env.update(SAFE_GIT_ENV)

    ws_prefixes: list[str] = ["/workspace"]
    env_ws = os.environ.get("GITSEED_WORKSPACE", "").strip()
    if env_ws:
        ws_prefixes.append(env_ws.rstrip("/\\"))
        with contextlib.suppress(OSError):
            ws_prefixes.append(str(Path(env_ws).resolve()).rstrip("/\\"))

    raw_path = env.get("PATH", "")
    ordered_paths: list[str] = list(SYSTEM_BIN_DIRS)
    for segment in raw_path.split(os.pathsep):
        cleaned = segment.strip()
        if not cleaned or cleaned == "." or cleaned in ordered_paths:
            continue
        trimmed = cleaned.rstrip("/\\")
        if any(
            trimmed == wp or trimmed.startswith(f"{wp}/") or trimmed.startswith(f"{wp}\\")
            for wp in ws_prefixes
            if wp
        ):
            continue
        ordered_paths.append(cleaned)
    env["PATH"] = os.pathsep.join(ordered_paths)

    if extra_env:
        env.update(extra_env)
    return env


def run_safe_git(
    args: list[str],
    cwd: Path,
    *,
    extra_env: dict[str, str] | None = None,
    timeout: int = 120,
) -> tuple[int, str, str]:
    """Execute a git command with mandatory safe config flags and isolated environment."""
    env = build_safe_git_env(extra_env=extra_env)
    cmd = ["git", *SAFE_GIT_CONFIG_ARGS, *args]
    proc = subprocess.run(
        cmd,
        cwd=str(cwd),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
    )
    return proc.returncode, proc.stdout.strip(), proc.stderr.strip()


_git = run_safe_git


def build_minimal_git_config(
    *,
    clean_remote_url: str | None = None,
    default_branch: str = "main",
) -> str:
    """Construct a known-good minimal .git/config without hooks, fsmonitor, or credentials."""
    lines = [
        "[core]",
        "\trepositoryformatversion = 0",
        "\tfilemode = true",
        "\tbare = false",
        "\tlogallrefupdates = true",
        "\thooksPath = /dev/null",
        "\tfsmonitor = false",
        "\tsymlinks = true",
    ]
    if clean_remote_url:
        stripped = strip_url_credentials(clean_remote_url)
        if "://" not in stripped and "\\" in stripped:
            stripped = stripped.replace("\\", "/")
        lines.extend(
            [
                '[remote "origin"]',
                f"\turl = {stripped}",
                "\tfetch = +refs/heads/*:refs/remotes/origin/*",
            ]
        )
    if default_branch:
        lines.extend(
            [
                f'[branch "{default_branch}"]',
                "\tremote = origin",
                f"\tmerge = refs/heads/{default_branch}",
            ]
        )
    return "\n".join(lines) + "\n"


_SECTION_HEADER_RE = re.compile(
    r'^\s*(\[\s*([A-Za-z0-9-]+)(?:\.[A-Za-z0-9._-]+|\s+"(?:\\.|[^"\\])*")?\s*\])(.*)$'
)
_CONFIG_KEY_RE = re.compile(r"^\s*([A-Za-z0-9-]+)\s*(?:=|$)")


def _sanitize_git_config_text(raw_config: str) -> str:
    """Strip dangerous executable directives and sections from a .git/config payload."""
    physical_lines = raw_config.splitlines()
    logical_lines: list[str] = []
    idx = 0
    while idx < len(physical_lines):
        curr = physical_lines[idx]
        stripped_lead = curr.lstrip()
        if not stripped_lead.startswith(("#", ";")):
            while curr.endswith("\\") and idx + 1 < len(physical_lines):
                idx += 1
                curr = curr[:-1] + physical_lines[idx]
        logical_lines.append(curr)
        idx += 1

    output_lines: list[str] = []
    current_section = ""
    skip_section = False
    saw_core_section = False

    def _emit_kv_if_safe(sec: str, kv_line: str) -> None:
        s = kv_line.strip()
        if not s or s.startswith(("#", ";")):
            return
        km = _CONFIG_KEY_RE.match(s)
        if not km:
            return
        key_lower = km.group(1).lower()
        blocked_keys = _DANGEROUS_GIT_CONFIG_KEYS_BY_SECTION.get(sec, frozenset())
        if key_lower in blocked_keys:
            return
        output_lines.append(f"\t{s}")

    for line in logical_lines:
        stripped = line.strip()
        if not stripped or stripped.startswith(("#", ";")):
            if not skip_section:
                output_lines.append(line)
            continue

        sec_match = _SECTION_HEADER_RE.match(line)
        if sec_match:
            header_text = sec_match.group(1).strip()
            sec_name = sec_match.group(2).lower()
            remainder = sec_match.group(3)
            if sec_name in _DANGEROUS_GIT_CONFIG_SECTIONS:
                skip_section = True
                current_section = sec_name
                continue
            skip_section = False
            current_section = sec_name
            output_lines.append(header_text)
            if sec_name == "core" and not saw_core_section:
                saw_core_section = True
                output_lines.append("\thooksPath = /dev/null")
                output_lines.append("\tfsmonitor = false")
            if remainder and remainder.strip():
                _emit_kv_if_safe(current_section, remainder)
            continue

        if stripped.startswith("["):
            skip_section = True
            continue

        if skip_section or not current_section:
            continue
        _emit_kv_if_safe(current_section, line)

    if not saw_core_section:
        output_lines.insert(0, "\tfsmonitor = false")
        output_lines.insert(0, "\thooksPath = /dev/null")
        output_lines.insert(0, "[core]")

    return "\n".join(output_lines).rstrip() + "\n"


def _sanitize_single_git_dir(git_dir: Path) -> bool:
    """Remove hooks, locks, commondir/alternates/worktrees redirects, attributes/grafts, and unsafe config keys in a .git dir.

    Returns True if a hostile redirect/symlink structure was detected and removed.
    """
    if git_dir.is_symlink():
        git_dir.unlink(missing_ok=True)
        return True
    if not git_dir.is_dir():
        return False

    had_hostile_redirect = False

    # 1. Remove stale lock files
    for lock_file in git_dir.rglob("*.lock"):
        with contextlib.suppress(OSError):
            if lock_file.is_symlink() or lock_file.is_file():
                lock_file.unlink(missing_ok=True)

    # 1b. Remove dangerous redirection files/directories (`commondir`, `gitdir`,
    #     `config.worktree`, `worktrees`, `objects/info/alternates`) that could redirect
    #     git to an agent-planted config or object store outside `.git/config`.
    for redirect_name in ("commondir", "gitdir", "config.worktree", "worktrees", "modules"):
        redirect_entry = git_dir / redirect_name
        with contextlib.suppress(OSError):
            if redirect_entry.is_symlink() or redirect_entry.is_file():
                had_hostile_redirect = True
                redirect_entry.unlink(missing_ok=True)
            elif redirect_entry.is_dir():
                had_hostile_redirect = True
                shutil.rmtree(redirect_entry, ignore_errors=True)

    # Ensure core subdirectories/files inside .git are not symlinks
    for core_entry_name in ("HEAD", "index", "packed-refs", "shallow", "objects", "refs", "logs"):
        core_entry = git_dir / core_entry_name
        if core_entry.is_symlink():
            had_hostile_redirect = True
            with contextlib.suppress(OSError):
                core_entry.unlink(missing_ok=True)

    obj_info_dir = git_dir / "objects" / "info"
    if obj_info_dir.is_symlink():
        had_hostile_redirect = True
        with contextlib.suppress(OSError):
            obj_info_dir.unlink(missing_ok=True)
    elif obj_info_dir.is_dir():
        for alt_name in ("alternates", "http-alternates"):
            alt_target = obj_info_dir / alt_name
            if alt_target.exists() or alt_target.is_symlink():
                had_hostile_redirect = True
                with contextlib.suppress(OSError):
                    if alt_target.is_dir() and not alt_target.is_symlink():
                        shutil.rmtree(alt_target, ignore_errors=True)
                    else:
                        alt_target.unlink(missing_ok=True)

    # 2. Delete all files/symlinks in .git/hooks/*
    hook_dirs = [git_dir / "hooks"]

    for hooks_dir in hook_dirs:
        if hooks_dir.is_symlink() or (hooks_dir.exists() and not hooks_dir.is_dir()):
            with contextlib.suppress(OSError):
                hooks_dir.unlink(missing_ok=True)
        if hooks_dir.is_dir():
            for entry in list(hooks_dir.iterdir()):
                with contextlib.suppress(OSError):
                    if entry.is_dir() and not entry.is_symlink():
                        shutil.rmtree(entry, ignore_errors=True)
                    else:
                        entry.unlink(missing_ok=True)
        else:
            with contextlib.suppress(OSError):
                hooks_dir.mkdir(parents=True, exist_ok=True)

    # 3. Remove .git/info/attributes and .git/info/grafts that could trigger filter
    #    drivers or spoof parent commit history.
    info_dir = git_dir / "info"
    if info_dir.is_symlink():
        with contextlib.suppress(OSError):
            info_dir.unlink(missing_ok=True)
    elif info_dir.is_dir():
        for name in ("attributes", "grafts"):
            target = info_dir / name
            if target.exists() or target.is_symlink():
                with contextlib.suppress(OSError):
                    target.unlink(missing_ok=True)

    # 4. Sanitize .git/config in place without invoking git before config is safe
    cfg_path = git_dir / "config"
    if cfg_path.is_symlink():
        with contextlib.suppress(OSError):
            cfg_path.unlink(missing_ok=True)
        cfg_path.write_text(build_minimal_git_config(), encoding="utf-8")
    elif cfg_path.is_file():
        with contextlib.suppress(OSError):
            raw_cfg = cfg_path.read_text(encoding="utf-8", errors="replace")
            sanitized_cfg = _sanitize_git_config_text(raw_cfg)
            if sanitized_cfg != raw_cfg:
                cfg_path.write_text(sanitized_cfg, encoding="utf-8")

    return had_hostile_redirect


def _is_git_dir_structurally_sound(git_dir: Path) -> bool:
    """Return True if git_dir has no forbidden redirects or non-directory objects/refs."""
    if not git_dir.is_dir() or git_dir.is_symlink():
        return False
    head_file = git_dir / "HEAD"
    objects_dir = git_dir / "objects"
    refs_dir = git_dir / "refs"
    if head_file.is_symlink() or (head_file.exists() and not head_file.is_file()):
        return False
    if objects_dir.is_symlink() or (objects_dir.exists() and not objects_dir.is_dir()):
        return False
    if refs_dir.is_symlink() or (refs_dir.exists() and not refs_dir.is_dir()):
        return False
    for forbidden in ("commondir", "gitdir", "config.worktree", "worktrees"):
        if (git_dir / forbidden).exists() or (git_dir / forbidden).is_symlink():
            return False
    return True


def sanitize_git_dir(workspace: Path) -> None:
    """Neutralize .git/hooks/* and dangerous .git/config keys in workspace repos."""
    if not workspace.exists() and not workspace.is_symlink():
        return
    if workspace.is_symlink():
        return
    if workspace.name == ".git" and workspace.is_dir():
        _sanitize_single_git_dir(workspace)
        return

    git_entry = workspace / ".git"
    if git_entry.is_symlink() or (git_entry.exists() and not git_entry.is_dir()):
        with contextlib.suppress(OSError):
            git_entry.unlink(missing_ok=True)
    elif git_entry.is_dir():
        _sanitize_single_git_dir(git_entry)

    # Support multi-repo workspaces (/workspace/<repo>/.git)
    if workspace.is_dir():
        with contextlib.suppress(OSError):
            for child in workspace.iterdir():
                if child.name.startswith(".") or child.is_symlink() or not child.is_dir():
                    continue
                child_git = child / ".git"
                if child_git.is_symlink() or (child_git.exists() and not child_git.is_dir()):
                    with contextlib.suppress(OSError):
                        child_git.unlink(missing_ok=True)
                elif child_git.is_dir():
                    _sanitize_single_git_dir(child_git)


def neutralize_git_repo(
    repo_dir: Path,
    *,
    clean_remote_url: str | None = None,
    default_branch: str = "main",
) -> None:
    """Neutralize a pre-existing (warm, potentially hostile) Git repo BEFORE running git."""
    git_entry = repo_dir / ".git"
    if git_entry.is_symlink() or (git_entry.exists() and not git_entry.is_dir()):
        git_entry.unlink(missing_ok=True)
        return
    if not git_entry.is_dir():
        return

    had_redirect = _sanitize_single_git_dir(git_entry)
    if not _is_git_dir_structurally_sound(git_entry) or (
        had_redirect
        and not (
            (git_entry / "HEAD").is_file()
            and (git_entry / "objects").is_dir()
            and (git_entry / "refs").is_dir()
        )
    ):
        shutil.rmtree(git_entry, ignore_errors=True)
        return

    # Rewrite .git/config to a known-good minimal config
    cfg_path = git_entry / "config"
    if cfg_path.is_symlink() or cfg_path.exists():
        cfg_path.unlink(missing_ok=True)
    cfg_path.write_text(
        build_minimal_git_config(
            clean_remote_url=clean_remote_url,
            default_branch=default_branch,
        ),
        encoding="utf-8",
    )


def is_internal_excluded_path(rel_path: str) -> bool:
    """Return True if rel_path is an internal runner artifact (preserving .gitseed/run.json)."""
    norm = rel_path.strip().replace("\\", "/").removeprefix("./").lstrip("/").rstrip("/")
    if not norm:
        return False
    if norm in PRESERVED_GITSEED_PATHS:
        return False
    if norm == ".gitseed" or norm.startswith(".gitseed/"):
        return True
    if norm == "opencode.json":
        return True
    return norm == ".gitseed-worktrees" or norm.startswith(".gitseed-worktrees/")


def _split_nul_paths(raw_out: str) -> list[str]:
    """Split NUL-delimited (`-z`) git path output without stripping valid characters."""
    if not raw_out:
        return []
    return [entry.lstrip("/") for entry in raw_out.split("\x00") if entry.lstrip("/")]


def _staged_paths(git_dir: Path, base_ref: str, cwd: Path) -> tuple[int, list[str], str]:
    """Return `(exit_code, paths, stderr)` for files whose staged state differs from `base_ref`.

    Rename detection stays off: with it on, Git reports only a moved file's new path,
    which would hide the removal of a protected file from the path policy.
    """
    rc, out, err = run_safe_git(
        [
            "-c",
            "core.quotePath=false",
            f"--git-dir={git_dir}",
            "diff",
            "--cached",
            "--no-renames",
            "--name-only",
            "-z",
            base_ref,
        ],
        cwd,
    )
    return rc, _split_nul_paths(out) if rc == 0 else [], err


def _paths_in_commit(git_dir: Path, ref: str, paths: list[str], cwd: Path) -> set[str]:
    """Return which of `paths` exist in the given commit."""
    rc, out, _ = run_safe_git(
        [
            "-c",
            "core.quotePath=false",
            f"--git-dir={git_dir}",
            "ls-tree",
            "-r",
            "--name-only",
            "-z",
            ref,
            "--",
            *paths,
        ],
        cwd,
    )
    return set(_split_nul_paths(out)) if rc == 0 else set()


def _delete_worktree_paths(root: Path, rel_paths: list[str]) -> None:
    """Delete paths under `root`, never following a symlink or leaving `root`."""
    root_resolved = root.resolve()
    for rel_p in rel_paths:
        raw_target = root / rel_p
        with contextlib.suppress(OSError):
            if raw_target.is_symlink():
                raw_target.unlink(missing_ok=True)
                continue
            resolved = raw_target.resolve()
            if not resolved.is_relative_to(root_resolved) or resolved == root_resolved:
                continue
            if resolved.is_dir():
                shutil.rmtree(resolved, ignore_errors=True)
            elif resolved.exists():
                resolved.unlink(missing_ok=True)


def _exclude_internal_paths(
    repo_dir: Path,
    *,
    base_sha: str | None = None,
    git_dir: Path | None = None,
    remove_worktree_files: bool = True,
) -> list[str]:
    """Unstage/remove internal .gitseed/* scratch files while keeping .gitseed/run.json."""
    effective_git_dir = git_dir or (repo_dir / ".git")
    candidates: set[str] = set()

    if effective_git_dir.exists():
        rc_ls, ls_out, _ = run_safe_git(
            ["-c", "core.quotePath=false", f"--git-dir={effective_git_dir}", "ls-files", "-z"],
            repo_dir,
        )
        if rc_ls == 0 and ls_out:
            candidates.update(_split_nul_paths(ls_out))

        ref_to_check = None if is_unborn_repo_sha(base_sha) else base_sha
        if not ref_to_check and not is_unborn_repo_sha(base_sha):
            rc_head, head_out, _ = run_safe_git(
                [f"--git-dir={effective_git_dir}", "rev-parse", "--verify", "HEAD"],
                repo_dir,
            )
            if rc_head == 0 and head_out.strip():
                ref_to_check = head_out.strip()

        if ref_to_check:
            _, staged, _ = _staged_paths(effective_git_dir, ref_to_check, repo_dir)
            candidates.update(staged)
    else:
        ref_to_check = None

    # Also scan worktree for internal files when operating directly on a repo worktree
    if git_dir is None and repo_dir.is_dir():
        gitseed_dir = repo_dir / ".gitseed"
        if gitseed_dir.is_dir() and not gitseed_dir.is_symlink():
            for p in gitseed_dir.rglob("*"):
                if p.is_file() or p.is_symlink():
                    with contextlib.suppress(ValueError):
                        candidates.add(p.relative_to(repo_dir).as_posix())
        if (repo_dir / "opencode.json").exists() or (repo_dir / "opencode.json").is_symlink():
            candidates.add("opencode.json")
        wt_dir = repo_dir / ".gitseed-worktrees"
        if wt_dir.exists() or wt_dir.is_symlink():
            candidates.add(".gitseed-worktrees")

    to_exclude = sorted(p for p in candidates if is_internal_excluded_path(p))
    if not to_exclude:
        return []

    if effective_git_dir.exists():
        tracked_in_base: set[str] = set()
        if ref_to_check:
            tracked_in_base = _paths_in_commit(
                effective_git_dir, ref_to_check, to_exclude, repo_dir
            )

        tracked_paths = [p for p in to_exclude if p in tracked_in_base]
        untracked_paths = [p for p in to_exclude if p not in tracked_in_base]

        if tracked_paths and ref_to_check:
            run_safe_git(
                [
                    f"--git-dir={effective_git_dir}",
                    "reset",
                    "-q",
                    ref_to_check,
                    "--",
                    *tracked_paths,
                ],
                repo_dir,
            )
        if untracked_paths:
            run_safe_git(
                [
                    f"--git-dir={effective_git_dir}",
                    "rm",
                    "--cached",
                    "-r",
                    "-f",
                    "--ignore-unmatch",
                    "--",
                    *untracked_paths,
                ],
                repo_dir,
            )
    else:
        untracked_paths = list(to_exclude)

    if remove_worktree_files and git_dir is None and repo_dir.is_dir():
        _delete_worktree_paths(repo_dir, untracked_paths)

    return to_exclude


def _copy_workspace_into_staging(
    workspace_repo_dir: Path,
    staging_dir: Path,
    *,
    allowed_gitlinks: set[str] | None = None,
    max_file_bytes: int | None = None,
    base_blob_size_fn: Callable[[str], int | None] | None = None,
    oversized_files: list[str] | None = None,
) -> list[str]:
    """Copy workspace files into an isolated staging directory without dereferencing symlinks.

    Skips non-regular/non-symlink special files (FIFOs, sockets, device nodes) so untrusted
    workspaces cannot hang `finalize`, and rejects newly written oversized/sparse files before
    copying their bytes into `/tmp`.

    Returns a sorted list of repo-relative paths for any symlinks that escape `workspace_repo_dir`.
    """
    ws_root = workspace_repo_dir.resolve()
    staging_dir.mkdir(parents=True, exist_ok=True)
    staging_root = staging_dir.resolve()
    gitlinks = allowed_gitlinks or set()
    escaped_symlinks: list[str] = []

    def _is_safe_in_repo_symlink(link_path: Path, root_dir: Path = ws_root) -> bool:
        try:
            raw_target = os.readlink(link_path)
        except OSError:
            return False
        if not raw_target or "\x00" in raw_target:
            return False
        target_p = Path(raw_target)
        if target_p.is_absolute() or (os.name == "nt" and target_p.drive):
            return False
        try:
            resolved_target = (link_path.parent / target_p).resolve()
        except OSError:
            return False
        return resolved_target == root_dir or resolved_target.is_relative_to(root_dir)

    for dirpath, dirnames, filenames in os.walk(ws_root, followlinks=False):
        rel_dir = os.path.relpath(dirpath, ws_root)
        rel_dir_posix = "" if rel_dir == "." else rel_dir.replace(os.sep, "/")

        if rel_dir_posix == "":
            for skip in (".git", ".gitseed-worktrees"):
                if skip in dirnames:
                    dirnames.remove(skip)
        elif rel_dir_posix in gitlinks:
            # Authorized submodule gitlink directory: keep placeholder directory without staging nested .git
            (staging_dir / rel_dir_posix).mkdir(parents=True, exist_ok=True)
            dirnames.clear()
            continue

        # Handle directory symlinks without descending into them or dereferencing targets
        for dname in list(dirnames):
            src_dir = Path(dirpath) / dname
            rel_d_posix = f"{rel_dir_posix}/{dname}" if rel_dir_posix else dname
            if src_dir.is_symlink():
                dirnames.remove(dname)
                if not _is_safe_in_repo_symlink(src_dir):
                    escaped_symlinks.append(rel_d_posix)
                    continue
                dst_dir = staging_dir / rel_d_posix
                dst_dir.parent.mkdir(parents=True, exist_ok=True)
                try:
                    shutil.copy2(src_dir, dst_dir, follow_symlinks=False)
                except OSError as exc:
                    logger.warning("Skipping workspace directory symlink %s: %s", rel_d_posix, exc)

        if rel_dir_posix:
            (staging_dir / rel_dir_posix).mkdir(parents=True, exist_ok=True)

        for fname in filenames:
            if rel_dir_posix == "" and fname == ".git":
                continue
            rel_f_posix = f"{rel_dir_posix}/{fname}" if rel_dir_posix else fname
            src_file = Path(dirpath) / fname
            try:
                st = os.lstat(src_file)
            except OSError as exc:
                logger.warning("Skipping unreadable workspace entry %s: %s", rel_f_posix, exc)
                continue
            if stat.S_ISLNK(st.st_mode):
                if not _is_safe_in_repo_symlink(src_file):
                    escaped_symlinks.append(rel_f_posix)
                    continue
            elif not stat.S_ISREG(st.st_mode):
                # Never open FIFOs, sockets, or device nodes from an untrusted workspace.
                logger.warning(
                    "Skipping non-regular workspace entry %s (mode=%o)",
                    rel_f_posix,
                    stat.S_IFMT(st.st_mode),
                )
                continue
            elif max_file_bytes is not None and max_file_bytes > 0 and st.st_size > max_file_bytes:
                base_size = base_blob_size_fn(rel_f_posix) if base_blob_size_fn is not None else None
                if base_size is None or base_size != st.st_size:
                    if oversized_files is not None:
                        oversized_files.append(f"{rel_f_posix} ({st.st_size} bytes)")
                    continue
            dst_file = staging_dir / rel_f_posix
            dst_file.parent.mkdir(parents=True, exist_ok=True)
            try:
                shutil.copy2(src_file, dst_file, follow_symlinks=False)
                if dst_file.is_symlink() and not _is_safe_in_repo_symlink(
                    dst_file, staging_root
                ):
                    dst_file.unlink(missing_ok=True)
                    escaped_symlinks.append(rel_f_posix)
            except OSError as exc:
                logger.warning("Skipping unreadable/swapped workspace entry %s: %s", rel_f_posix, exc)

    return sorted(set(escaped_symlinks))


def matches_blocked_pattern(rel_path: str, pattern: str) -> bool:
    """Return True if a normalized repo-relative POSIX path matches a blocked_paths pattern (case-insensitive)."""
    norm_path = rel_path.strip().replace("\\", "/").removeprefix("./").lstrip("/").lower()
    norm_pat = pattern.strip().replace("\\", "/").removeprefix("./").lstrip("/").lower()
    if not norm_path or not norm_pat:
        return False
    if norm_pat.endswith("/"):
        prefix = norm_pat.rstrip("/")
        if norm_path == prefix or norm_path.startswith(f"{prefix}/"):
            return True
    if fnmatch.fnmatchcase(norm_path, norm_pat):
        return True
    if "/" not in norm_pat and fnmatch.fnmatchcase(PurePosixPath(norm_path).name, norm_pat):
        return True
    if "**" not in norm_pat:
        return False
    regex_pat = (
        "^"
        + re.escape(norm_pat)
        .replace(r"\*\*/", "(?:.+/)?")
        .replace(r"\*\*", ".*")
        .replace(r"\*", "[^/]*")
        .replace(r"\?", ".")
        + "$"
    )
    return re.match(regex_pat, norm_path) is not None


def find_blocked_path_violations(
    changed_paths: list[str],
    blocked_paths: list[str] | None = None,
    *,
    include_hardcoded: bool = True,
) -> list[str]:
    """Return sorted list of changed paths matching HARDCODED_BLOCKED_PATTERNS or blocked_paths."""
    if not changed_paths:
        return []
    effective_patterns: list[str] = []
    if include_hardcoded:
        effective_patterns.extend(HARDCODED_BLOCKED_PATTERNS)
    if blocked_paths:
        effective_patterns.extend(blocked_paths)
    if not effective_patterns:
        return []
    violations: list[str] = []
    for path in changed_paths:
        norm = path.strip().lstrip("/")
        if not norm:
            continue
        if any(
            matches_blocked_pattern(norm, pat)
            for pat in effective_patterns
            if pat and pat.strip()
        ):
            violations.append(norm)
    return sorted(set(violations))


@dataclass
class PathPolicyResult:
    """Structured result of enforcing blocked_paths policy against a repository."""

    ok: bool
    violations: list[str] = field(default_factory=list)
    reverted: list[str] = field(default_factory=list)
    error: str | None = None


def apply_git_path_policy(
    repo_dir: Path,
    *,
    base_sha: str = "HEAD",
    blocked_paths: list[str] | None = None,
    blocked_paths_action: str = "fail",
    changed_paths: list[str] | None = None,
    git_dir: Path | None = None,
    work_tree_dir: Path | None = None,
    update_worktree: bool = True,
) -> PathPolicyResult:
    """Enforce blocked_paths policy (`fail` or `revert`) while preserving tracked files."""
    if git_dir is None and (repo_dir / ".git").is_dir() and os.access(repo_dir / ".git", os.W_OK):
        sanitize_git_dir(repo_dir)

    effective_git_dir = git_dir or (repo_dir / ".git")
    effective_work_tree = work_tree_dir or repo_dir
    unborn_base = is_unborn_repo_sha(base_sha)
    diff_base_ref = GIT_EMPTY_TREE_SHA if unborn_base else base_sha

    if changed_paths is not None:
        candidate_paths = list(changed_paths)
    else:
        detected: set[str] = set()
        _, staged, _ = _staged_paths(effective_git_dir, diff_base_ref, repo_dir)
        detected.update(staged)

        if update_worktree and effective_work_tree.is_dir():
            if not unborn_base:
                rc_wt, wt_out, _ = run_safe_git(
                    [
                        "-c",
                        "core.quotePath=false",
                        f"--git-dir={effective_git_dir}",
                        f"--work-tree={effective_work_tree}",
                        "diff",
                        "--no-renames",
                        "--name-only",
                        "-z",
                        base_sha,
                    ],
                    repo_dir,
                )
                if rc_wt == 0 and wt_out:
                    detected.update(_split_nul_paths(wt_out))

            rc_st, st_out, _ = run_safe_git(
                [
                    "-c",
                    "core.quotePath=false",
                    f"--git-dir={effective_git_dir}",
                    f"--work-tree={effective_work_tree}",
                    "status",
                    "--porcelain",
                    "-z",
                    "-uall",
                ],
                repo_dir,
            )
            if rc_st == 0 and st_out:
                st_tokens = st_out.split("\x00")
                idx_st = 0
                while idx_st < len(st_tokens):
                    rec = st_tokens[idx_st]
                    idx_st += 1
                    if len(rec) <= 3:
                        continue
                    xy = rec[:2]
                    path_part = rec[3:].lstrip("/")
                    if path_part:
                        detected.add(path_part)
                    if ("R" in xy or "C" in xy) and idx_st < len(st_tokens):
                        orig_part = st_tokens[idx_st].lstrip("/")
                        idx_st += 1
                        if orig_part:
                            detected.add(orig_part)
        candidate_paths = sorted(detected)

    violations_set = set(find_blocked_path_violations(candidate_paths, blocked_paths or []))

    def _is_blocked_relative_link_target(source_rel_posix: str, raw_target: str) -> bool:
        cleaned_target = raw_target.strip().replace("\\", "/")
        if not cleaned_target or cleaned_target.startswith("/") or re.match(r"^[A-Za-z]:", cleaned_target):
            return True
        parent_posix = PurePosixPath(source_rel_posix).parent.as_posix()
        joined = f"{parent_posix}/{cleaned_target}" if parent_posix not in ("", ".") else cleaned_target
        parts: list[str] = []
        for seg in joined.split("/"):
            if seg in ("", "."):
                continue
            if seg == "..":
                if not parts:
                    return True
                parts.pop()
            else:
                parts.append(seg)
        if not parts:
            return False
        resolved_rel = "/".join(parts)
        return bool(find_blocked_path_violations([resolved_rel], blocked_paths or []))

    # Inspect staged 120000 symlink entries in the git index
    if candidate_paths and effective_git_dir.exists():
        rc_idx, idx_out, _ = run_safe_git(
            [
                "-c",
                "core.quotePath=false",
                f"--git-dir={effective_git_dir}",
                "ls-files",
                "--stage",
                "-z",
                "--",
                *candidate_paths,
            ],
            repo_dir,
        )
        if rc_idx == 0 and idx_out:
            for entry in idx_out.split("\x00"):
                if not entry:
                    continue
                meta_and_path = entry.split("\t", 1)
                if len(meta_and_path) != 2:
                    continue
                meta_parts = meta_and_path[0].split()
                staged_rel = meta_and_path[1].lstrip("/")
                if (
                    len(meta_parts) >= 2
                    and meta_parts[0] == "120000"
                    and staged_rel
                    and staged_rel not in violations_set
                ):
                    rc_blob, blob_target, _ = run_safe_git(
                        [f"--git-dir={effective_git_dir}", "cat-file", "-p", meta_parts[1]],
                        repo_dir,
                    )
                    if rc_blob != 0 or _is_blocked_relative_link_target(staged_rel, blob_target):
                        violations_set.add(staged_rel)

    if effective_work_tree.is_dir():
        wt_root = effective_work_tree.resolve()
        for cand_p in candidate_paths:
            norm_cand = cand_p.strip().lstrip("/")
            if not norm_cand or norm_cand in violations_set:
                continue
            cand_fs = effective_work_tree / norm_cand
            if not cand_fs.is_symlink():
                continue
            try:
                raw_link_target = os.readlink(cand_fs)
            except OSError:
                violations_set.add(norm_cand)
                continue
            if _is_blocked_relative_link_target(norm_cand, raw_link_target):
                violations_set.add(norm_cand)
                continue
            target_obj = Path(raw_link_target)
            if target_obj.is_absolute() or (os.name == "nt" and target_obj.drive):
                violations_set.add(norm_cand)
                continue
            try:
                resolved_link = (cand_fs.parent / target_obj).resolve()
            except OSError:
                violations_set.add(norm_cand)
                continue
            if resolved_link != wt_root and not resolved_link.is_relative_to(wt_root):
                violations_set.add(norm_cand)
                continue
            if resolved_link != wt_root:
                rel_target_posix = resolved_link.relative_to(wt_root).as_posix()
                if find_blocked_path_violations([rel_target_posix], blocked_paths or []):
                    violations_set.add(norm_cand)
    violations = sorted(violations_set)
    if not violations:
        return PathPolicyResult(ok=True)

    action = (blocked_paths_action or "fail").strip().lower()
    if action != "revert":
        return PathPolicyResult(
            ok=False,
            violations=violations,
            error=(
                "Governance policy violation: modifications to blocked_paths are forbidden: "
                + ", ".join(violations)
            ),
        )

    logger.warning(
        "Reverting modifications to blocked paths per policy: %s",
        ", ".join(violations),
    )
    if unborn_base:
        tracked_in_base: set[str] = set()
    else:
        tracked_in_base = _paths_in_commit(
            effective_git_dir, base_sha, violations, repo_dir
        )
    tracked_paths = [p for p in violations if p in tracked_in_base]
    new_paths = [p for p in violations if p not in tracked_in_base]

    wt_writable = (
        update_worktree
        and effective_work_tree.is_dir()
        and os.access(effective_work_tree, os.W_OK)
    )

    if tracked_paths:
        run_safe_git(
            [
                f"--git-dir={effective_git_dir}",
                "reset",
                "-q",
                base_sha,
                "--",
                *tracked_paths,
            ],
            repo_dir,
        )
        if wt_writable:
            run_safe_git(
                [
                    f"--git-dir={effective_git_dir}",
                    f"--work-tree={effective_work_tree}",
                    "checkout",
                    base_sha,
                    "--",
                    *tracked_paths,
                ],
                repo_dir,
            )

    if new_paths:
        run_safe_git(
            [
                f"--git-dir={effective_git_dir}",
                "rm",
                "-r",
                "-f",
                "--cached",
                "--ignore-unmatch",
                "--",
                *new_paths,
            ],
            repo_dir,
        )
        if wt_writable:
            _delete_worktree_paths(effective_work_tree, new_paths)

    return PathPolicyResult(
        ok=True,
        violations=violations,
        reverted=list(violations),
    )


def _expand_secret_needles(
    extra_secrets: list[str] | set[str] | tuple[str, ...] | None,
) -> list[str]:
    """Build literal + Base64-encoded needles for issued run credentials."""
    needles: list[str] = []
    seen: set[str] = set()
    for raw in extra_secrets or ():
        if not raw:
            continue
        cleaned = raw.strip()
        if len(cleaned) >= 8 and cleaned not in seen:
            seen.add(cleaned)
            needles.append(cleaned)
        if len(cleaned) >= 16:
            raw_bytes = cleaned.encode("utf-8")
            for b64_variant in (
                base64.b64encode(raw_bytes).decode("ascii"),
                base64.urlsafe_b64encode(raw_bytes).decode("ascii"),
            ):
                for candidate in (b64_variant, b64_variant.rstrip("=")):
                    if len(candidate) >= 16 and candidate not in seen:
                        seen.add(candidate)
                        needles.append(candidate)
    return needles


def _has_connection_uri_secret(text: str) -> bool:
    """Return True if `text` embeds a non-placeholder credential in a DB/broker URI."""
    if "://" not in text or "@" not in text:
        return False
    for m in _CONN_URI_SECRET_RE.finditer(text):
        _user, raw_pw, raw_host = m.group(1), m.group(2), m.group(3)
        pw = raw_pw.strip()
        host = raw_host.strip().strip("[]").lower()
        if len(pw) < 4:
            continue
        if pw.startswith(("$", "<", "{", "%")) or pw.endswith((">", "}")):
            continue
        if "${" in pw or "{{" in pw:
            continue
        if pw.lower() in _PLACEHOLDER_URI_PASSWORDS:
            continue
        if host in _LOCAL_DEV_URI_HOSTS and len(pw) < 16 and not _FAST_DIRECT_SECRET_RE.search(pw):
            continue
        return True
    return False


def _unescape_hex_and_unicode(text: str) -> str:
    """Decode `\\xHH` and `\\uHHHH` escape sequences into characters."""
    return _HEX_ESCAPE_RE.sub(
        lambda m: chr(int(m.group(1) or m.group(2), 16)),
        text,
    )


def _is_mostly_printable_ascii(raw: bytes) -> bool:
    if len(raw) < 14:
        return False
    printable = sum(
        1 for b in raw if (32 <= b <= 126) or b in (9, 10, 13)
    )
    return (printable / len(raw)) >= 0.85


def _match_direct_secret(
    text: str,
    secret_needles: list[str],
) -> str | None:
    """Check a single normalized string against issued needles, direct regexes, and DB URIs."""
    if not text:
        return None
    for secret_val in secret_needles:
        if secret_val in text:
            return "issued_run_credential"
    if _contains_any_secret_trigger(text) and _FAST_DIRECT_SECRET_RE.search(text):
        for rule_name, pattern in SECRET_SCAN_RULES:
            if pattern.search(text):
                return rule_name
    if _has_connection_uri_secret(text):
        return "database_url_password"
    return None


def _decode_single_token(
    tok: str,
    secret_needles: list[str],
    *,
    depth: int = 0,
) -> str | None:
    """Inspect a single Base64 / URL-safe Base64 / Hex token (up to 2 levels) for secrets."""
    if depth >= 2 or len(tok) < 24:
        return None

    decoded_bytes: bytes | None = None

    # 1. Even-length hex payload: fast-check first 2 bytes for printable ASCII before full decode
    if len(tok) >= 36 and len(tok) % 2 == 0 and _HEX_TOKEN_RE.match(tok):
        with contextlib.suppress(ValueError):
            b0 = int(tok[0:2], 16)
            b1 = int(tok[2:4], 16)
            if (32 <= b0 <= 126 or b0 in (9, 10, 13)) and (
                32 <= b1 <= 126 or b1 in (9, 10, 13)
            ):
                cand = bytes.fromhex(tok)
                if _is_mostly_printable_ascii(cand):
                    decoded_bytes = cand

    # 2. Standard or URL-safe Base64 (skip all-lowercase snake_case identifiers)
    if decoded_bytes is None and not tok.islower():
        stripped = tok.rstrip("=")
        rem = len(stripped) % 4
        if rem != 1 and len(stripped) >= 20:
            padded = stripped + ("=" * ((4 - rem) % 4))
            with contextlib.suppress(binascii.Error, ValueError):
                cand = (
                    base64.b64decode(padded, validate=False)
                    if ("+" in padded or "/" in padded)
                    else base64.urlsafe_b64decode(padded)
                )
                if _is_mostly_printable_ascii(cand):
                    decoded_bytes = cand

    if decoded_bytes is None:
        return None

    decoded_str = decoded_bytes.decode("utf-8", errors="ignore")
    hit = _match_direct_secret(decoded_str, secret_needles)
    if hit is not None:
        return hit
    if "\\x" in decoded_str or "\\u" in decoded_str:
        hit = _match_direct_secret(
            _unescape_hex_and_unicode(decoded_str), secret_needles
        )
        if hit is not None:
            return hit
    if depth + 1 < 2 and len(decoded_str) >= 24:
        for sub_m in _ENCODED_CANDIDATE_RE.finditer(decoded_str):
            nested = _decode_single_token(
                sub_m.group(0), secret_needles, depth=depth + 1
            )
            if nested is not None:
                return nested
    return None


def _decode_encoded_payload_for_secrets(
    text: str,
    secret_needles: list[str],
    *,
    seen_clean_tokens: set[str] | None = None,
) -> str | None:
    """Scan `text` for encoded secret tokens, skipping already-verified benign tokens."""
    if len(text) < 24:
        return None
    for m in _ENCODED_CANDIDATE_RE.finditer(text):
        tok = m.group(0)
        if seen_clean_tokens is not None and tok in seen_clean_tokens:
            continue
        hit = _decode_single_token(tok, secret_needles, depth=0)
        if hit is not None:
            return hit
        if seen_clean_tokens is not None and len(seen_clean_tokens) < 32768:
            seen_clean_tokens.add(tok)
    return None


def _materialize_hunk_lines(
    hunk_file: str,
    hunk_start_line: int,
    norm_body: str,
    hunk_blob: str,
    *,
    is_pure_added_hunk: bool,
) -> list[tuple[str, int, str]]:
    """Build `(file_path, new_line_no, content)` tuples for added lines in a hunk."""
    if is_pure_added_hunk:
        return [
            (hunk_file, max(1, hunk_start_line + idx_l), c_line)
            for idx_l, c_line in enumerate(hunk_blob.split("\n"))
        ]
    built: list[tuple[str, int, str]] = []
    cur_ln = hunk_start_line - 1
    for rl in norm_body.split("\n"):
        if rl.startswith("+"):
            cur_ln += 1
            built.append((hunk_file, max(1, cur_ln), rl[1:]))
        elif rl.startswith(("-", "\\")):
            continue
        else:
            cur_ln += 1
    return built


def _compute_line_starts(hunk_lines: list[tuple[str, int, str]]) -> list[int]:
    """Build character start offsets for each added line inside `hunk_blob`."""
    starts: list[int] = []
    offset_cursor = 0
    for _, _, c_line in hunk_lines:
        starts.append(offset_cursor)
        offset_cursor += len(c_line) + 1
    return starts


def scan_diff_for_secrets(
    diff_text: str,
    *,
    extra_secrets: list[str] | set[str] | tuple[str, ...] | None = None,
) -> list[dict[str, Any]]:
    """Scan added lines in a unified git diff for high-confidence secrets and run credentials.

    Returns a list of {"path": str, "line": int, "rule": str}. NEVER includes the secret value.
    """
    findings: list[dict[str, Any]] = []
    if not diff_text:
        return findings

    secret_needles = _expand_secret_needles(extra_secrets)

    # 1. C-level structural hunk extraction (`diff --git`, `+++`, `@@ ... @@`)
    in_hunk = False
    current_file = "<unknown>"
    active_hunk_meta: tuple[str, int, int] | None = None
    raw_hunks: list[tuple[str, int, str]] = []
    diff_len = len(diff_text)

    for sm in _DIFF_STRUCT_RE.finditer(diff_text):
        if sm.group(1) is not None:
            if active_hunk_meta is not None:
                hf, hs, hb = active_hunk_meta
                raw_hunks.append((hf, hs, diff_text[hb : sm.start()]))
                active_hunk_meta = None
            in_hunk = False
        elif sm.group(2) is not None:
            if not in_hunk:
                rest = sm.group(3)
                if rest.startswith("b/"):
                    current_file = rest[2:].strip()
                elif rest.strip() != "/dev/null":
                    current_file = rest.strip()
        else:
            if active_hunk_meta is not None:
                hf, hs, hb = active_hunk_meta
                raw_hunks.append((hf, hs, diff_text[hb : sm.start()]))
            in_hunk = True
            start_new_line = int(sm.group(4))
            end_hdr = sm.end()
            if end_hdr < diff_len and diff_text[end_hdr] == "\r":
                end_hdr += 1
            if end_hdr < diff_len and diff_text[end_hdr] == "\n":
                end_hdr += 1
            active_hunk_meta = (current_file, start_new_line, end_hdr)

    if active_hunk_meta is not None:
        hf, hs, hb = active_hunk_meta
        raw_hunks.append((hf, hs, diff_text[hb:]))

    if not raw_hunks:
        return findings

    flagged_keys: set[tuple[str, int]] = set()

    def _record_finding(fpath: str, fline: int, frule: str) -> None:
        key = (fpath, fline)
        if key not in flagged_keys:
            flagged_keys.add(key)
            findings.append({"path": fpath, "line": fline, "rule": frule})

    seen_clean_tokens: set[str] = set()
    needles_have_quotes = any(
        ('"' in n or "'" in n or "`" in n) for n in secret_needles
    )

    for hunk_file, hunk_start_line, raw_body_slice in raw_hunks:
        if not raw_body_slice:
            continue
        norm_body = (
            raw_body_slice.replace("\r\n", "\n")
            if "\r" in raw_body_slice
            else raw_body_slice
        )
        if norm_body.endswith("\n"):
            norm_body = norm_body[:-1]
        if not norm_body:
            continue

        is_pure_added_hunk = (
            norm_body.startswith("+")
            and ("\n-" not in norm_body)
            and ("\n " not in norm_body)
            and ("\n\\" not in norm_body)
        )
        if is_pure_added_hunk:
            hunk_blob = norm_body[1:].replace("\n+", "\n")
        else:
            added_only = _ADDED_HUNK_LINE_RE.findall(norm_body)
            if not added_only:
                continue
            hunk_blob = "\n".join(added_only)

        h_lines: list[tuple[str, int, str]] | None = None
        starts: list[int] | None = None

        has_direct_in_hunk = _contains_any_secret_trigger(hunk_blob) and bool(
            _FAST_DIRECT_SECRET_RE.search(hunk_blob)
        )
        has_uri_in_hunk = ("://" in hunk_blob) and ("@" in hunk_blob)
        has_needles_in_hunk = any(n in hunk_blob for n in secret_needles)
        has_escapes_in_hunk = ("\\x" in hunk_blob) or ("\\u" in hunk_blob)
        has_reverse_in_hunk = (
            ("[::-1]" in hunk_blob)
            or ("reversed(" in hunk_blob)
            or (".reverse(" in hunk_blob)
        )
        has_charcodes_in_hunk = bool(_CHARCODE_ARRAY_PRECHECK_RE.search(hunk_blob))
        has_interp_in_hunk = ("{" in hunk_blob and "}" in hunk_blob) and (
            'f"' in hunk_blob or "f'" in hunk_blob or "`" in hunk_blob
        )

        # 1. Whole-hunk C-level scan for Base64 / URL-safe Base64 / Hex tokens
        if len(hunk_blob) >= 24:
            unique_candidates = set(_ENCODED_CANDIDATE_RE.findall(hunk_blob))
            if seen_clean_tokens:
                unique_candidates.difference_update(seen_clean_tokens)
            dirty_encoded: dict[str, str] = {}
            for tok in unique_candidates:
                enc_rule = _decode_single_token(tok, secret_needles, depth=0)
                if enc_rule is not None:
                    dirty_encoded[tok] = enc_rule
                elif len(seen_clean_tokens) < 32768:
                    seen_clean_tokens.add(tok)
            if dirty_encoded:
                if h_lines is None:
                    h_lines = _materialize_hunk_lines(
                        hunk_file,
                        hunk_start_line,
                        norm_body,
                        hunk_blob,
                        is_pure_added_hunk=is_pure_added_hunk,
                    )
                if starts is None:
                    starts = _compute_line_starts(h_lines)
                for enc_m in _ENCODED_CANDIDATE_RE.finditer(hunk_blob):
                    hit_enc_rule = dirty_encoded.get(enc_m.group(0))
                    if hit_enc_rule is not None:
                        line_idx = bisect.bisect_right(starts, enc_m.start()) - 1
                        fpath_e, fline_e, _ = h_lines[max(0, line_idx)]
                        _record_finding(fpath_e, fline_e, hit_enc_rule)

        # 2. Per-line checks gated by whole-hunk C flags
        needs_per_line_direct = (
            has_needles_in_hunk
            or has_direct_in_hunk
            or has_uri_in_hunk
            or has_escapes_in_hunk
            or has_reverse_in_hunk
            or has_charcodes_in_hunk
            or has_interp_in_hunk
        )
        if needs_per_line_direct:
            if h_lines is None:
                h_lines = _materialize_hunk_lines(
                    hunk_file,
                    hunk_start_line,
                    norm_body,
                    hunk_blob,
                    is_pure_added_hunk=is_pure_added_hunk,
                )
            for fpath, fline, content in h_lines:
                matched_rule: str | None = None

                if has_needles_in_hunk:
                    for secret_val in secret_needles:
                        if secret_val in content:
                            matched_rule = "issued_run_credential"
                            break

                if (
                    matched_rule is None
                    and has_direct_in_hunk
                    and _FAST_DIRECT_SECRET_RE.search(content)
                ):
                    for rule_name, pattern in SECRET_SCAN_RULES:
                        if pattern.search(content):
                            matched_rule = rule_name
                            break

                if (
                    matched_rule is None
                    and has_uri_in_hunk
                    and _has_connection_uri_secret(content)
                ):
                    matched_rule = "database_url_password"

                work_line = content
                if (
                    matched_rule is None
                    and has_escapes_in_hunk
                    and ("\\x" in work_line or "\\u" in work_line)
                ):
                    work_line = _unescape_hex_and_unicode(work_line)
                    matched_rule = _match_direct_secret(work_line, secret_needles)

                if matched_rule is None and has_reverse_in_hunk and (
                    "[::-1]" in work_line
                    or "reversed(" in work_line
                    or ".reverse(" in work_line
                ):
                    matched_rule = _match_direct_secret(work_line[::-1], secret_needles)

                if (
                    matched_rule is None
                    and has_charcodes_in_hunk
                    and _CHARCODE_ARRAY_PRECHECK_RE.search(work_line)
                ):
                    chars = [
                        chr(v)
                        for s in _SMALL_INT_RE.findall(work_line)
                        if 32 <= (v := int(s)) <= 126
                    ]
                    if len(chars) >= 14:
                        rebuilt = "".join(chars)
                        matched_rule = _match_direct_secret(
                            rebuilt, secret_needles
                        ) or _decode_encoded_payload_for_secrets(
                            rebuilt,
                            secret_needles,
                            seen_clean_tokens=seen_clean_tokens,
                        )

                if (
                    matched_rule is None
                    and has_interp_in_hunk
                    and ("{" in work_line and "}" in work_line)
                    and ('f"' in work_line or "f'" in work_line or "`" in work_line)
                ):
                    collapsed = _FSTRING_PREFIX_STRIP_RE.sub(
                        "", _TEMPLATE_INTERP_CLEAN_RE.sub("", work_line)
                    )
                    matched_rule = _match_direct_secret(collapsed, secret_needles)

                if matched_rule is not None:
                    _record_finding(fpath, fline, matched_rule)

        # 3. Whole-hunk C-level quoted-literal extraction & cross-line/intra-line split trigger
        if ('"' in hunk_blob) or ("'" in hunk_blob) or ("`" in hunk_blob):
            span_re = (
                _PLAIN_QUOTED_SPAN_RE
                if "\\" not in hunk_blob
                else _ESCAPED_QUOTED_SPAN_RE
            )
            fast_spans = span_re.findall(hunk_blob)
            if len(fast_spans) >= 2:
                if has_escapes_in_hunk or needles_have_quotes or "\\" in hunk_blob:
                    concat_all = "".join(
                        _unescape_hex_and_unicode(sp[1:-1])
                        if (has_escapes_in_hunk and ("\\x" in sp or "\\u" in sp))
                        else sp[1:-1]
                        for sp in fast_spans
                    )
                else:
                    concat_all = "".join(fast_spans).translate(_STRIP_QUOTES_TRANS)

                has_split_trigger = (
                    (
                        _contains_any_secret_trigger(concat_all)
                        or ("://" in concat_all and "@" in concat_all)
                    )
                    and bool(_UNBOUNDED_SPLIT_TRIGGER_RE.search(concat_all))
                ) or any(n in concat_all for n in secret_needles)
                if has_split_trigger:
                    if h_lines is None:
                        h_lines = _materialize_hunk_lines(
                            hunk_file,
                            hunk_start_line,
                            norm_body,
                            hunk_blob,
                            is_pure_added_hunk=is_pure_added_hunk,
                        )
                    if starts is None:
                        starts = _compute_line_starts(h_lines)
                    hunk_has_combine_hint = bool(_HUNK_COMBINE_HINT_RE.search(hunk_blob))
                    trigger_set = frozenset(_SECRET_SUBSTRING_TRIGGERS)
                    hunk_lit_entries: list[tuple[str, int, int, int, int, str, str]] = []
                    for qm in _QUOTED_LITERAL_RE.finditer(hunk_blob):
                        raw_seg = (
                            qm.group(1)
                            if qm.group(1) is not None
                            else (
                                qm.group(2)
                                if qm.group(2) is not None
                                else (qm.group(3) or "")
                            )
                        )
                        if not raw_seg or len(raw_seg) > 256:
                            continue
                        seg = (
                            _unescape_hex_and_unicode(raw_seg)
                            if (has_escapes_in_hunk and ("\\x" in raw_seg or "\\u" in raw_seg))
                            else raw_seg
                        )
                        start_pos = qm.start()
                        l_idx = max(0, bisect.bisect_right(starts, start_pos) - 1)
                        fp_q, fl_q, _ = h_lines[l_idx]
                        hunk_lit_entries.append(
                            (fp_q, fl_q, l_idx, start_pos, qm.end(), qm.group(0)[0], seg)
                        )

                    for idx in range(len(hunk_lit_entries)):
                        _, fline_i, lidx_i, _, prev_end, prev_qchar, first_seg = (
                            hunk_lit_entries[idx]
                        )
                        window_parts: list[str] = [first_seg]
                        distinct_triggers: set[str] = (
                            {first_seg} if first_seg in trigger_set else set()
                        )
                        for j in range(idx + 1, min(len(hunk_lit_entries), idx + 10)):
                            (
                                fpath_j,
                                fline_j,
                                lidx_j,
                                cur_start,
                                cur_end,
                                cur_qchar,
                                seg_j,
                            ) = hunk_lit_entries[j]
                            if fline_j - fline_i > 12:
                                break
                            gap = hunk_blob[prev_end:cur_start]
                            is_adj_concat = bool(_ADJACENT_CONCAT_GAP_RE.match(gap))
                            local_combine_hint = False
                            if hunk_has_combine_hint and not is_adj_concat:
                                win_lo = max(0, lidx_i - 1)
                                win_hi = min(len(h_lines), lidx_j + 3)
                                local_blob = "\n".join(
                                    h_lines[k][2] for k in range(win_lo, win_hi)
                                )
                                local_combine_hint = bool(
                                    _HUNK_COMBINE_HINT_RE.search(local_blob)
                                )
                            if prev_qchar == "`" or cur_qchar == "`":
                                if not is_adj_concat and not (
                                    local_combine_hint
                                    and bool(_BACKTICK_CODE_GAP_RE.match(gap))
                                ):
                                    break
                            elif not is_adj_concat and not local_combine_hint:
                                break
                            prev_end = cur_end
                            prev_qchar = cur_qchar
                            window_parts.append(seg_j)
                            if seg_j in trigger_set:
                                distinct_triggers.add(seg_j)
                            if len(distinct_triggers) >= 3:
                                break
                            cand_join = "".join(window_parts)
                            if len(cand_join) >= 15:
                                hit_rule = _match_direct_secret(
                                    cand_join, secret_needles
                                )
                                if hit_rule is not None:
                                    _record_finding(fpath_j, fline_j, hit_rule)
                                    break

                # Intra-line split Base64 check (only when hunk contains uppercase characters)
                if not hunk_blob.islower():
                    if h_lines is None:
                        h_lines = _materialize_hunk_lines(
                            hunk_file,
                            hunk_start_line,
                            norm_body,
                            hunk_blob,
                            is_pure_added_hunk=is_pure_added_hunk,
                        )
                    for fpath, fline, content in h_lines:
                        if (
                            not content.islower()
                            and len(content) >= 28
                            and (fpath, fline) not in flagged_keys
                            and (
                                content.count('"')
                                + content.count("'")
                                + content.count("`")
                            )
                            >= 4
                        ):
                            segs = [
                                qm.group(1)
                                if qm.group(1) is not None
                                else (
                                    qm.group(2)
                                    if qm.group(2) is not None
                                    else (qm.group(3) or "")
                                )
                                for qm in _QUOTED_LITERAL_RE.finditer(content)
                            ]
                            non_empty = [s for s in segs if s]
                            if len(non_empty) >= 2:
                                joined_b64 = "".join(non_empty)
                                if len(joined_b64) >= 24 and not joined_b64.islower():
                                    b64_hit = _decode_encoded_payload_for_secrets(
                                        joined_b64,
                                        secret_needles,
                                        seen_clean_tokens=seen_clean_tokens,
                                    )
                                    if b64_hit is not None:
                                        _record_finding(fpath, fline, b64_hit)

    findings.sort(key=lambda item: (str(item["path"]), int(item["line"])))
    return findings


scan_added_lines_for_secrets = scan_diff_for_secrets


def scan_staged_diff_for_secrets(
    target: str | Path,
    *,
    base_sha: str | None = None,
    extra_secrets: list[str] | set[str] | tuple[str, ...] | None = None,
) -> list[dict[str, Any]]:
    """Scan either a unified diff string or a repository's staged diff for secrets."""
    if isinstance(target, Path):
        if (target / ".git").is_dir() and os.access(target / ".git", os.W_OK):
            sanitize_git_dir(target)
        diff_args = [
            "-c",
            "core.quotePath=false",
            "diff",
            "--cached",
            "--text",
            "--no-color",
            "-U0",
        ]
        if base_sha:
            diff_args.append(base_sha)
        rc, diff_text, _ = run_safe_git(diff_args, target)
        if rc != 0:
            return []
        return scan_diff_for_secrets(diff_text, extra_secrets=extra_secrets)
    return scan_diff_for_secrets(target, extra_secrets=extra_secrets)


def _map_base_gitlinks(clean_repo_dir: Path, base_sha: str) -> dict[str, str]:
    """Return `{path: commit_sha}` for submodule/gitlink entries (mode 160000) in `base_sha`."""
    if is_unborn_repo_sha(base_sha):
        return {}
    rc, out, _ = run_safe_git(["ls-tree", "-r", base_sha], clean_repo_dir)
    if rc != 0 or not out:
        return {}
    gitlinks: dict[str, str] = {}
    for line in out.splitlines():
        parts = line.split("\t", 1)
        if len(parts) == 2 and parts[0].startswith("160000 "):
            meta_tokens = parts[0].split()
            sha = meta_tokens[2] if len(meta_tokens) >= 3 else ""
            gitlinks[parts[1].strip()] = sha.strip()
    return gitlinks


def _list_base_gitlinks(clean_repo_dir: Path, base_sha: str) -> set[str]:
    """Return the set of submodule/gitlink paths (mode 160000) present in base_sha."""
    return set(_map_base_gitlinks(clean_repo_dir, base_sha).keys())


def _read_git_head_sha_without_git(sub_dir: Path) -> str | None:
    """Resolve HEAD commit SHA inside `sub_dir/.git` by reading files directly without invoking `git`."""
    git_entry = sub_dir / ".git"
    if git_entry.is_symlink():
        return None
    if git_entry.is_file():
        with contextlib.suppress(OSError):
            raw_ptr = git_entry.read_text(encoding="utf-8", errors="replace").strip()
            if raw_ptr.startswith("gitdir:"):
                rel_git = raw_ptr.split(":", 1)[1].strip()
                cand_git = (sub_dir / rel_git).resolve()
                git_entry = cand_git
    if not git_entry.is_dir() or git_entry.is_symlink():
        return None
    head_file = git_entry / "HEAD"
    if not head_file.is_file() or head_file.is_symlink():
        return None
    try:
        head_raw = head_file.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return None
    if re.fullmatch(r"[0-9a-fA-F]{40,64}", head_raw):
        return head_raw.lower()
    if head_raw.startswith("ref:"):
        ref_rel = head_raw.split(":", 1)[1].strip().lstrip("/")
        if not ref_rel or ".." in ref_rel.split("/"):
            return None
        ref_file = git_entry / ref_rel
        if ref_file.is_file() and not ref_file.is_symlink():
            with contextlib.suppress(OSError):
                ref_sha = ref_file.read_text(encoding="utf-8", errors="replace").strip()
                if re.fullmatch(r"[0-9a-fA-F]{40,64}", ref_sha):
                    return ref_sha.lower()
        packed_refs = git_entry / "packed-refs"
        if packed_refs.is_file() and not packed_refs.is_symlink():
            with contextlib.suppress(OSError):
                for line in packed_refs.read_text(encoding="utf-8", errors="replace").splitlines():
                    s_line = line.strip()
                    if not s_line or s_line.startswith(("#", "^")):
                        continue
                    parts = s_line.split()
                    if len(parts) >= 2 and parts[1] == ref_rel and re.fullmatch(r"[0-9a-fA-F]{40,64}", parts[0]):
                        return parts[0].lower()
    return None


def detect_unauthorized_nested_git(
    workspace_repo_dir: Path,
    allowed_gitlinks: set[str],
    *,
    base_gitlink_shas: dict[str, str] | None = None,
) -> list[str]:
    """Scan workspace_repo_dir for unauthorized nested .git dirs/files or repointed gitlinks."""
    unauthorized: list[str] = []
    root = workspace_repo_dir.resolve()
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        rel_dir = os.path.relpath(dirpath, root)
        rel_dir_posix = "" if rel_dir == "." else rel_dir.replace(os.sep, "/")

        if rel_dir_posix == "":
            for skip in (".git", ".gitseed", ".gitseed-worktrees"):
                if skip in dirnames:
                    dirnames.remove(skip)
        else:
            if ".git" in dirnames or ".git" in filenames:
                if rel_dir_posix not in allowed_gitlinks:
                    unauthorized.append(rel_dir_posix)
                elif base_gitlink_shas is not None and rel_dir_posix in base_gitlink_shas:
                    sub_sha = _read_git_head_sha_without_git(Path(dirpath))
                    if not sub_sha or sub_sha != base_gitlink_shas[rel_dir_posix].lower():
                        unauthorized.append(rel_dir_posix)
                if ".git" in dirnames:
                    dirnames.remove(".git")
    return sorted(set(unauthorized))


@dataclass
class CleanCommitResult:
    """Structured result of constructing and validating a clean commit in finalize mode."""

    ok: bool
    has_changes: bool = False
    commit_sha: str | None = None
    branch: str = ""
    pushed: bool = False
    error: str | None = None
    blocked_paths_violations: list[str] = field(default_factory=list)
    secret_scan_findings: list[dict[str, Any]] = field(default_factory=list)
    diff_stats: dict[str, int] = field(
        default_factory=lambda: {"files": 0, "insertions": 0, "deletions": 0}
    )


def construct_clean_commit_and_verify_policy(
    *,
    clean_repo_dir: Path,
    workspace_repo_dir: Path,
    base_sha: str,
    seed_branch: str,
    commit_message: str,
    trailers: dict[str, str] | None = None,
    blocked_paths: list[str] | None = None,
    blocked_paths_action: str = "fail",
    extra_secrets: list[str] | set[str] | tuple[str, ...] | None = None,
    max_file_bytes: int = DEFAULT_MAX_FILE_BYTES,
    max_diff_bytes: int = DEFAULT_MAX_DIFF_BYTES,
    allow_submodules: bool = False,
) -> CleanCommitResult:
    """Build one clean commit on base_sha from workspace_repo_dir and verify policy."""
    result = CleanCommitResult(ok=False, branch=seed_branch)
    clean_git_dir = clean_repo_dir / ".git"
    if not clean_git_dir.is_dir():
        result.error = f"Clean repository .git directory missing at {clean_git_dir}"
        return result
    if not workspace_repo_dir.is_dir():
        result.error = f"Workspace repository directory missing at {workspace_repo_dir}"
        return result

    sanitize_git_dir(clean_repo_dir)
    if (workspace_repo_dir / ".git").exists() and os.access(workspace_repo_dir, os.W_OK):
        with contextlib.suppress(OSError):
            sanitize_git_dir(workspace_repo_dir)

    # 1. Verify base_sha is checked out as seed_branch in clean_repo_dir (or orphan on unborn 0-commit repos)
    unborn_base = is_unborn_repo_sha(base_sha)
    diff_base_ref = GIT_EMPTY_TREE_SHA if unborn_base else base_sha
    if unborn_base:
        rc, _, err = run_safe_git(
            ["checkout", "--orphan", seed_branch],
            clean_repo_dir,
        )
        if rc == 0:
            run_safe_git(
                ["rm", "-rf", "--cached", "--ignore-unmatch", "."],
                clean_repo_dir,
            )
    else:
        rc, _, err = run_safe_git(
            ["checkout", "-B", seed_branch, base_sha],
            clean_repo_dir,
        )
    if rc != 0:
        result.error = f"Failed to checkout base SHA {base_sha} in clean repo: {err}"
        return result

    # 2. Reject nested .git directories, new gitlinks, or repointed submodules
    base_gitlink_map = _map_base_gitlinks(clean_repo_dir, base_sha)
    base_gitlinks = set(base_gitlink_map.keys())
    if not allow_submodules:
        unauthorized_nested = detect_unauthorized_nested_git(
            workspace_repo_dir,
            base_gitlinks,
            base_gitlink_shas=base_gitlink_map,
        )
        if unauthorized_nested:
            result.error = (
                "Governance violation: unauthorized nested .git directory or submodule repointing detected at: "
                + ", ".join(unauthorized_nested)
            )
            return result

    # 3. Copy workspace into an isolated staging directory without dereferencing symlinks
    stage_parent: str | None = None
    if clean_repo_dir.parent.is_dir() and os.access(clean_repo_dir.parent, os.W_OK):
        stage_parent = str(clean_repo_dir.parent)
    def _base_blob_size(rel_posix: str) -> int | None:
        if unborn_base:
            return None
        rc_sz, sz_out, _ = run_safe_git(
            [f"--git-dir={clean_git_dir}", "cat-file", "-s", f"{base_sha}:{rel_posix}"],
            clean_repo_dir,
            timeout=15,
        )
        if rc_sz != 0:
            return None
        try:
            return int(sz_out.strip())
        except ValueError:
            return None

    staging_dir = Path(tempfile.mkdtemp(prefix=".gitseed-stage-", dir=stage_parent))
    try:
        pre_oversized_files: list[str] = []
        escaped_symlinks = _copy_workspace_into_staging(
            workspace_repo_dir,
            staging_dir,
            allowed_gitlinks=base_gitlinks,
            max_file_bytes=max_file_bytes,
            base_blob_size_fn=_base_blob_size,
            oversized_files=pre_oversized_files,
        )
        if escaped_symlinks:
            result.error = (
                "Governance violation: workspace symlink escapes repository root: "
                + ", ".join(escaped_symlinks)
            )
            return result
        if pre_oversized_files:
            result.error = (
                f"Governance violation: modified file exceeds max_file_bytes ({max_file_bytes} bytes): "
                + ", ".join(sorted(pre_oversized_files))
            )
            return result

        rc, _, err = run_safe_git(
            [
                f"--git-dir={clean_git_dir}",
                f"--work-tree={staging_dir}",
                "add",
                "-A",
            ],
            clean_repo_dir,
        )
        if rc != 0:
            result.error = f"Failed to stage working tree from {workspace_repo_dir}: {err}"
            return result

        # Unstage internal GitSeed scratch paths while preserving .gitseed/run.json
        _exclude_internal_paths(
            clean_repo_dir,
            base_sha=base_sha,
            git_dir=clean_git_dir,
            remove_worktree_files=False,
        )

        # Ensure no unauthorized 160000 gitlink entries or gitlink SHA repointings were staged
        if not allow_submodules:
            rc_idx, idx_out, _ = run_safe_git(
                [f"--git-dir={clean_git_dir}", "ls-files", "--stage", "-z"],
                clean_repo_dir,
            )
            if rc_idx == 0 and idx_out:
                for entry in idx_out.split("\x00"):
                    if not entry:
                        continue
                    parts = entry.split("\t", 1)
                    if len(parts) == 2 and parts[0].startswith("160000 "):
                        gitlink_path = parts[1].lstrip("/")
                        meta_cols = parts[0].split()
                        staged_sha = meta_cols[1].strip() if len(meta_cols) >= 2 else ""
                        if gitlink_path not in base_gitlink_map:
                            result.error = (
                                f"Governance violation: unauthorized gitlink staged at {gitlink_path}"
                            )
                            return result
                        if base_gitlink_map[gitlink_path] and staged_sha != base_gitlink_map[gitlink_path]:
                            result.error = (
                                f"Governance violation: unauthorized submodule gitlink repointing at {gitlink_path}"
                            )
                            return result

        # 4. Determine changed files between base_sha (or empty tree) and staged index
        rc, changed_paths, err = _staged_paths(
            clean_git_dir, diff_base_ref, clean_repo_dir
        )
        if rc != 0:
            result.error = f"Failed to inspect staged diff names: {err}"
            return result

        if not changed_paths:
            result.ok = True
            result.has_changes = False
            return result

        if not allow_submodules:
            gitmodules_mods = [
                p
                for p in changed_paths
                if p.lower() == ".gitmodules" or p.lower().endswith("/.gitmodules")
            ]
            if gitmodules_mods:
                result.error = (
                    "Governance violation: unauthorized .gitmodules modification detected at: "
                    + ", ".join(gitmodules_mods)
                )
                return result

        # 5. Enforce blocked_paths policy
        policy_res = apply_git_path_policy(
            clean_repo_dir,
            base_sha=base_sha,
            blocked_paths=blocked_paths,
            blocked_paths_action=blocked_paths_action,
            changed_paths=changed_paths,
            git_dir=clean_git_dir,
            work_tree_dir=staging_dir,
            update_worktree=False,
        )
        if policy_res.violations:
            result.blocked_paths_violations = policy_res.violations
        if not policy_res.ok:
            result.error = policy_res.error
            return result
        if policy_res.reverted:
            _, changed_paths, _ = _staged_paths(
                clean_git_dir, diff_base_ref, clean_repo_dir
            )
            if not changed_paths:
                result.ok = True
                result.has_changes = False
                return result

        # 6. Enforce per-file size cap on staged blobs
        if max_file_bytes > 0:
            for rel_path in changed_paths:
                rc_sz, sz_out, _ = run_safe_git(
                    [f"--git-dir={clean_git_dir}", "cat-file", "-s", f":{rel_path}"],
                    clean_repo_dir,
                )
                blob_size: int | None = None
                if rc_sz == 0 and sz_out.isdigit():
                    blob_size = int(sz_out)
                else:
                    staged_file = staging_dir / rel_path
                    if (
                        not staged_file.is_symlink()
                        and staged_file.exists()
                        and staged_file.is_file()
                    ):
                        with contextlib.suppress(OSError):
                            blob_size = staged_file.stat().st_size
                    else:
                        # Check if the file is staged in the index (not a deletion); if so, fail closed
                        rc_chk, chk_out, _ = run_safe_git(
                            [f"--git-dir={clean_git_dir}", "ls-files", "-z", "--", rel_path],
                            clean_repo_dir,
                        )
                        if rc_chk == 0 and _split_nul_paths(chk_out) and not staged_file.is_symlink():
                            result.error = (
                                f"Governance policy violation: unable to verify size of staged file '{rel_path}'"
                            )
                            return result
                if blob_size is not None and blob_size > max_file_bytes:
                    result.error = (
                        f"Governance policy violation: file '{rel_path}' ({blob_size} bytes) "
                        f"exceeds max_file_bytes cap ({max_file_bytes} bytes)"
                    )
                    return result

        # 7. Inspect full staged diff for total size cap and secret scanning
        rc_diff, diff_text, err_diff = run_safe_git(
            [
                "-c",
                "core.quotePath=false",
                f"--git-dir={clean_git_dir}",
                "diff",
                "--cached",
                "--text",
                "--no-color",
                "-U0",
                diff_base_ref,
            ],
            clean_repo_dir,
        )
        if rc_diff != 0:
            result.error = f"Failed to generate staged diff: {err_diff}"
            return result

        diff_byte_len = len(diff_text.encode("utf-8"))
        if max_diff_bytes > 0 and diff_byte_len > max_diff_bytes:
            result.error = (
                f"Governance policy violation: total diff size ({diff_byte_len} bytes) "
                f"exceeds max_diff_bytes cap ({max_diff_bytes} bytes)"
            )
            return result

        secret_findings = scan_diff_for_secrets(diff_text, extra_secrets=extra_secrets)
        if not secret_findings and os.environ.get("GITSEED_DISABLE_GITLEAKS") != "1":
            gitleaks_bin = shutil.which("gitleaks")
            if gitleaks_bin:
                with contextlib.suppress(Exception):
                    gl_proc = subprocess.run(
                        [
                            gitleaks_bin,
                            "detect",
                            "--pipe",
                            "--no-banner",
                            "--redact",
                            "--report-format",
                            "json",
                            "--report-path",
                            "-",
                        ],
                        input=diff_text,
                        capture_output=True,
                        text=True,
                        encoding="utf-8",
                        errors="replace",
                        timeout=15,
                        env=build_safe_git_env(),
                    )
                    if gl_proc.returncode != 0 and gl_proc.stdout.strip().startswith("["):
                        parsed_gl = json.loads(gl_proc.stdout)
                        if isinstance(parsed_gl, list):
                            for item in parsed_gl:
                                if isinstance(item, dict):
                                    secret_findings.append(
                                        {
                                            "path": str(item.get("File") or "<diff>"),
                                            "line": max(1, int(item.get("StartLine") or 1)),
                                            "rule": f"gitleaks:{item.get('RuleID') or 'secret'}",
                                        }
                                    )
        if secret_findings:
            result.secret_scan_findings = secret_findings
            summary = ", ".join(
                f"{item['path']}:{item['line']} ({item['rule']})"
                for item in secret_findings[:10]
            )
            result.error = (
                f"Secret scan failed: detected {len(secret_findings)} potential secret(s) "
                f"in added lines: {summary}"
            )
            return result

        # 8. Compute diff_stats (--numstat)
        rc_stat, numstat_out, _ = run_safe_git(
            [
                f"--git-dir={clean_git_dir}",
                "diff",
                "--cached",
                "--numstat",
                diff_base_ref,
            ],
            clean_repo_dir,
        )
        files_count = len(changed_paths)
        insertions = 0
        deletions = 0
        if rc_stat == 0 and numstat_out:
            for line in numstat_out.splitlines():
                cols = line.split("\t")
                if len(cols) >= 3:
                    if cols[0].isdigit():
                        insertions += int(cols[0])
                    if cols[1].isdigit():
                        deletions += int(cols[1])
        result.diff_stats = {
            "files": files_count,
            "insertions": insertions,
            "deletions": deletions,
        }

        # 9. Construct commit message with trailers and commit using GitSeed identity
        full_message = commit_message.strip() or "feat(gitseed): automated seed implementation"
        if trailers:
            trailer_lines = [
                f"{k}: {v}" for k, v in trailers.items() if k and str(v).strip()
            ]
            if trailer_lines:
                full_message = f"{full_message}\n\n" + "\n".join(trailer_lines)

        commit_env = {
            "GIT_AUTHOR_NAME": "GitSeed",
            "GIT_AUTHOR_EMAIL": "gitseed@gitseed.local",
            "GIT_COMMITTER_NAME": "GitSeed",
            "GIT_COMMITTER_EMAIL": "gitseed@gitseed.local",
        }
        rc_commit, _, err_commit = run_safe_git(
            [
                f"--git-dir={clean_git_dir}",
                "commit",
                "-m",
                full_message,
            ],
            clean_repo_dir,
            extra_env=commit_env,
        )
        if rc_commit != 0:
            result.error = f"git commit failed in clean repository: {err_commit}"
            return result

        rc_sha, commit_sha, err_sha = run_safe_git(
            [f"--git-dir={clean_git_dir}", "rev-parse", "HEAD"],
            clean_repo_dir,
        )
        if rc_sha != 0 or not commit_sha:
            result.error = f"Failed to resolve committed SHA: {err_sha}"
            return result

        result.ok = True
        result.has_changes = True
        result.commit_sha = commit_sha.strip()
        return result
    finally:
        shutil.rmtree(staging_dir, ignore_errors=True)


enforce_clean_room_git_policy = construct_clean_commit_and_verify_policy


def push_with_askpass(
    *,
    clean_repo_dir: Path,
    remote_url: str,
    branch: str,
    source_ref: str = "HEAD",
    expected_remote_sha: str | None = None,
    username: str = "x-access-token",
    token: str = "",
    timeout: int = 120,
) -> tuple[bool, str]:
    """Push committed branch from clean_repo_dir using GIT_ASKPASS and --force-with-lease."""
    sanitize_git_dir(clean_repo_dir)
    clean_url = strip_url_credentials(remote_url)
    lease_arg = (
        f"--force-with-lease=refs/heads/{branch}:{expected_remote_sha}"
        if expected_remote_sha is not None
        else f"--force-with-lease=refs/heads/{branch}"
    )

    with tempfile.TemporaryDirectory(prefix="gitseed-askpass-") as tmp_dir:
        askpass_path = Path(tmp_dir) / "git-askpass.sh"
        askpass_script = (
            "#!/bin/sh\n"
            'case "$1" in\n'
            '  *Username*|*username*) printf "%s\\n" "$GITSEED_GIT_USERNAME" ;;\n'
            '  *) printf "%s\\n" "$GITSEED_GIT_PASSWORD" ;;\n'
            "esac\n"
        )
        askpass_path.write_text(askpass_script, encoding="utf-8")
        os.chmod(askpass_path, stat.S_IRWXU)

        extra_env: dict[str, str] = {}
        if token:
            extra_env = {
                "GIT_ASKPASS": str(askpass_path),
                "GITSEED_GIT_USERNAME": username or "x-access-token",
                "GITSEED_GIT_PASSWORD": token,
            }

        proto_override = (
            ["-c", "protocol.file.allow=always"] if is_local_repo_path(clean_url) else []
        )
        rc, out, err = run_safe_git(
            [
                *proto_override,
                "push",
                lease_arg,
                clean_url,
                f"{source_ref}:refs/heads/{branch}",
            ],
            clean_repo_dir,
            extra_env=extra_env,
            timeout=timeout,
        )
        if rc == 0:
            return True, out
        return False, err or out
