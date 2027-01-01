from __future__ import annotations

import base64
import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any, NoReturn

import typer
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from rich.panel import Panel
from rich.table import Table

from gitseed_cli.client import CLIError
from gitseed_cli.config import RuntimeOptions, get_opts, make_client
from gitseed_cli.formatting import console, dump_json, err_console, escape, sanitize_terminal

receipt_app = typer.Typer(
    name="receipt",
    help="Fetch and verify signed Ed25519 governance receipts for Seeds.",
    no_args_is_help=True,
)


def _canonicalize_payload(payload: dict[str, Any]) -> str:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _b64url_decode(data: str) -> bytes:
    padded = data.strip() + "=" * ((4 - len(data.strip()) % 4) % 4)
    return base64.urlsafe_b64decode(padded.encode("ascii"))


_PEM_BLOCK_RE = re.compile(r"-----BEGIN PUBLIC KEY-----.*?-----END PUBLIC KEY-----", re.DOTALL)


def _public_key_id(key: Ed25519PublicKey) -> str:
    raw = key.public_bytes(
        encoding=serialization.Encoding.Raw, format=serialization.PublicFormat.Raw
    )
    return hashlib.sha256(raw).hexdigest()[:16]


def _load_trusted_keys(pem_text: str) -> list[Ed25519PublicKey]:
    """Return all valid Ed25519 public keys from one or more PEM blocks, skipping malformed blocks.

    Several keys can be pinned at once, so receipts still verify while the signing key is changed.
    """
    blocks = _PEM_BLOCK_RE.findall(pem_text) or [pem_text]
    ed25519_keys: list[Ed25519PublicKey] = []
    last_err: Exception | None = None
    saw_non_ed25519 = False
    for block in blocks:
        try:
            loaded = serialization.load_pem_public_key(block.encode("utf-8"))
        except (ValueError, TypeError) as exc:
            last_err = exc
            continue
        if isinstance(loaded, Ed25519PublicKey):
            ed25519_keys.append(loaded)
        else:
            saw_non_ed25519 = True
    if not ed25519_keys and last_err is not None and not saw_non_ed25519:
        raise last_err
    return ed25519_keys


def _load_trusted_key(pem_text: str, key_id: str) -> Ed25519PublicKey | None:
    """Return the key with `key_id` from one or more PEM blocks, or the first if it isn't there."""
    ed25519_keys = _load_trusted_keys(pem_text)
    return next(
        (k for k in ed25519_keys if _public_key_id(k) == key_id),
        ed25519_keys[0] if ed25519_keys else None,
    )


_PR_URL_SUFFIX_RE = re.compile(
    r"/(?:-/)?(?:pull|pulls|merge_requests|pull-requests)/\d+$",
    re.IGNORECASE,
)


def _normalize_pr_url(raw_url: str) -> str:
    """Normalize a pull request URL (`scheme://host/path`) for cross-PR replay comparison."""
    from urllib.parse import urlsplit

    trimmed = raw_url.strip()
    if not trimmed:
        return ""
    parts = urlsplit(trimmed)
    if not parts.scheme or not parts.netloc:
        return trimmed.rstrip("/")
    clean_path = parts.path.rstrip("/")
    return f"{parts.scheme.lower()}://{parts.netloc.lower()}{clean_path}"


def _pr_repo_prefix(normalized_url: str) -> str:
    """Strip `/pull/<n>` (or MR/PR equivalent) from a normalized PR URL, or return `""`."""
    stripped = _PR_URL_SUFFIX_RE.sub("", normalized_url)
    return stripped if stripped != normalized_url else ""


def check_receipt_pr_url(
    receipt: dict[str, Any],
    *,
    pr_url: str,
    repository: str | None = None,
) -> tuple[bool, str]:
    """Verify that `receipt.seed.pr_url` (when present) matches `pr_url` or a multi-repo sibling PR."""
    seed_obj = receipt.get("seed")
    recorded = (
        str(seed_obj.get("pr_url") or "").strip()
        if isinstance(seed_obj, dict)
        else ""
    )
    if not recorded:
        return True, ""
    rec_norm = _normalize_pr_url(recorded)
    exp_norm = _normalize_pr_url(pr_url)
    if rec_norm == exp_norm:
        return True, ""
    repo_clean = (repository or "").strip().lower()
    if repo_clean:
        rec_prefix = _pr_repo_prefix(rec_norm).lower()
        exp_prefix = _pr_repo_prefix(exp_norm).lower()
        reviewed = receipt.get("reviewed_commits")
        if (
            rec_prefix
            and exp_prefix
            and rec_prefix != exp_prefix
            and exp_prefix.endswith(f"/{repo_clean}")
            and isinstance(reviewed, list)
        ):
            reviewed_repos = {
                str(c.get("repository") or "").strip().lower()
                for c in reviewed
                if isinstance(c, dict) and str(c.get("repository") or "").strip()
            }
            if repo_clean in reviewed_repos and any(
                sib != repo_clean and rec_prefix.endswith(f"/{sib}")
                for sib in reviewed_repos
            ):
                return True, ""
    return (
        False,
        f"Receipt belongs to pull request {recorded}, not {pr_url.strip()}.",
    )


def check_receipt_covers_commit(
    receipt: dict[str, Any],
    *,
    repository: str,
    commit: str,
    base: str | None = None,
    pr_url: str | None = None,
) -> tuple[bool, str]:
    """Check that a receipt, whose signature is already verified, says `commit` passed Review."""
    if pr_url is not None and pr_url.strip():
        pr_ok, pr_detail = check_receipt_pr_url(
            receipt, pr_url=pr_url, repository=repository
        )
        if not pr_ok:
            return False, pr_detail
    reviewed = receipt.get("reviewed_commits")
    if not isinstance(reviewed, list):
        return False, "This receipt doesn't list reviewed commits. It needs GitSeed 0.1.4 or later."
    if not reviewed:
        return False, "This change hasn't passed Review yet."
    entry = next(
        (
            c
            for c in reviewed
            if isinstance(c, dict) and str(c.get("repository")).lower() == repository.lower()
        ),
        None,
    )
    if entry is None:
        return False, f"No commit in {repository} has passed Review."
    if str(entry.get("commit_sha")).lower() != commit.lower():
        return (
            False,
            f"Commit {commit[:7]} hasn't passed Review. "
            f"The reviewed commit is {str(entry.get('commit_sha'))[:7]}.",
        )
    if base is not None and entry.get("base_branch") != base:
        return False, f"Reviewed for merging into {entry.get('base_branch')}, not {base}."
    return True, f"Commit {commit[:7]} passed Review."


def verify_receipt_envelope_dict(
    envelope: dict[str, Any],
    *,
    public_key_pem: str | None = None,
) -> tuple[bool, str]:
    """Verify a governance receipt envelope locally using Ed25519."""
    if not isinstance(envelope, dict):
        return False, "Receipt envelope is not a JSON object."
    if envelope.get("algorithm") not in (None, "Ed25519"):
        return False, f"Unsupported signature algorithm '{envelope.get('algorithm')}'."

    receipt = envelope.get("receipt")
    if not isinstance(receipt, dict):
        return False, "Missing 'receipt' payload object in envelope."

    expected_canonical = _canonicalize_payload(receipt)
    provided_canonical = envelope.get("canonical_json")
    if isinstance(provided_canonical, str) and provided_canonical != expected_canonical:
        return False, "Tamper detected: 'canonical_json' does not match 'receipt' payload."

    sig_b64 = envelope.get("signature")
    if not isinstance(sig_b64, str) or not sig_b64.strip():
        return False, "Missing 'signature' in envelope."

    pem_to_use = (public_key_pem or "").strip()
    if not pem_to_use:
        return (
            False,
            "No trusted Ed25519 public key provided "
            "(offline verification requires --public-key-file <path> or --public-key <pem>).",
        )

    try:
        signature = _b64url_decode(sig_b64)
        env_key_id = str(envelope.get("key_id") or "").strip()
        trusted_keys = _load_trusted_keys(pem_to_use)
        if not trusted_keys:
            return False, "Provided public key is not an Ed25519 public key."
        payload_bytes = expected_canonical.encode("utf-8")
        if env_key_id:
            matched_key = next(
                (k for k in trusted_keys if _public_key_id(k) == env_key_id),
                None,
            )
            if matched_key is None:
                return False, "Tamper detected: 'key_id' does not match the Ed25519 public key."
            matched_key.verify(signature, payload_bytes)
            return True, f"Valid Ed25519 signature (key_id={env_key_id})."
        for candidate_key in trusted_keys:
            try:
                candidate_key.verify(signature, payload_bytes)
                return True, f"Valid Ed25519 signature (key_id={_public_key_id(candidate_key)})."
            except InvalidSignature:
                continue
        return False, "Tamper detected: the signature does not match the receipt."
    except InvalidSignature:
        return False, "Tamper detected: the signature does not match the receipt."
    except (ValueError, TypeError) as exc:
        return False, f"Signature verification failed: {exc}"


def _append_artifacts_rows(table: Table, artifacts: Any) -> None:
    """Append locked artifact digest and task count rows when present on a receipt."""
    if artifacts is None:
        return
    if isinstance(artifacts, dict):
        spec_sha = artifacts.get("specification_sha256")
        criteria_sha = artifacts.get("acceptance_criteria_sha256")
        plan_sha = artifacts.get("plan_sha256")
        task_count = artifacts.get("task_count")
        prompt_sha = artifacts.get("prompt_sha256")
        summary_sha = artifacts.get("summary_sha256")
        carryover_sha = artifacts.get("carryover_sha256")
        artifact_count = artifacts.get("artifact_count")
    else:
        spec_sha = getattr(artifacts, "specification_sha256", None)
        criteria_sha = getattr(artifacts, "acceptance_criteria_sha256", None)
        plan_sha = getattr(artifacts, "plan_sha256", None)
        task_count = getattr(artifacts, "task_count", None)
        prompt_sha = getattr(artifacts, "prompt_sha256", None)
        summary_sha = getattr(artifacts, "summary_sha256", None)
        carryover_sha = getattr(artifacts, "carryover_sha256", None)
        artifact_count = getattr(artifacts, "artifact_count", None)

    if spec_sha is not None:
        table.add_row("Spec SHA-256", escape(str(spec_sha)))
    if criteria_sha is not None:
        table.add_row("Criteria SHA-256", escape(str(criteria_sha)))
    if plan_sha is not None:
        table.add_row("Plan SHA-256", escape(str(plan_sha)))
    if task_count is not None:
        table.add_row("Task Count", escape(str(task_count)))
    if prompt_sha is not None:
        table.add_row("Prompt SHA-256", escape(str(prompt_sha)))
    if summary_sha is not None:
        table.add_row("Summary SHA-256", escape(str(summary_sha)))
    if carryover_sha is not None:
        table.add_row("Carryover SHA-256", escape(str(carryover_sha)))
    if artifact_count is not None:
        table.add_row("Artifact Count", escape(str(artifact_count)))


def _render_fallback_receipt_markdown(envelope: Any, payload_dict: dict[str, Any]) -> str:
    receipt_dict = payload_dict.get("receipt")
    if not isinstance(receipt_dict, dict):
        receipt_dict = {}
    seed_info = receipt_dict.get("seed")
    if not isinstance(seed_info, dict):
        seed_info = {}
    ref = f"{seed_info.get('project_slug', '?')}#{seed_info.get('number', '?')}"
    lines = [
        "<!-- gitseed-governance-receipt -->",
        f"### GitSeed Governance Receipt — {ref}",
        "",
        f"- **Seed ID**: `{seed_info.get('id', '?')}`",
        f"- **Title**: {seed_info.get('title', '')}",
        f"- **Stage / Status**: `{seed_info.get('stage', '')}` / `{seed_info.get('status', '')}`",
        f"- **Key ID**: `{envelope.key_id}` (`{envelope.algorithm}`)",
        f"- **Signature**: `{envelope.signature}`",
    ]
    return "\n".join(lines)


def _fail_verify(
    opts: RuntimeOptions,
    detail: str,
    *,
    key_id: Any = None,
    artifacts: Any = None,
) -> NoReturn:
    if opts.output == "json":
        dump_json(
            {
                "valid": False,
                "signature_valid": False,
                "detail": detail,
                "key_id": key_id,
                "artifacts": artifacts,
            }
        )
    else:
        err_console.print(f"[red]Error:[/red] {escape(detail)}")
    raise typer.Exit(1)


@receipt_app.command("get")
def receipt_get(
    ctx: typer.Context,
    seed_id: str = typer.Argument(
        ...,
        help="Seed ID (sed_...) or reference (<project>#<number> or #<number>).",
    ),
    file: Path | None = typer.Option(
        None,
        "--file",
        "-f",
        help="Optional file path to write the signed receipt JSON envelope.",
    ),
) -> None:
    """Fetch a signed governance receipt for a Seed."""
    opts = get_opts(ctx)
    client = make_client(ctx)
    envelope = client.get_seed_receipt(seed_id, project_override=opts.project)
    payload_dict = envelope.model_dump(mode="json")

    if file is not None:
        out_dict = {k: v for k, v in payload_dict.items() if k != "markdown"}
        file.write_text(json.dumps(out_dict, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        console.print(f"[green]Wrote signed governance receipt to[/green] {escape(str(file))}")
        return

    if opts.output == "md":
        md_body = (
            envelope.markdown
            if envelope.markdown and envelope.markdown.strip()
            else _render_fallback_receipt_markdown(envelope, payload_dict)
        )
        typer.echo(sanitize_terminal(md_body))
        return

    if opts.output == "json":
        dump_json(payload_dict)
        return

    receipt_dict = payload_dict.get("receipt")
    if not isinstance(receipt_dict, dict):
        receipt_dict = {}
    seed_info = receipt_dict.get("seed")
    if not isinstance(seed_info, dict):
        seed_info = {}
    policy_info = receipt_dict.get("policy")
    if not isinstance(policy_info, dict):
        policy_info = {}
    runs_list = receipt_dict.get("runs")
    approvals_list = receipt_dict.get("approvals")

    table = Table(
        title=(
            f"Governance Receipt: {escape(str(seed_info.get('project_slug', '?')))}#"
            f"{escape(str(seed_info.get('number', '?')))} "
            f"({escape(str(seed_info.get('id', '?')))})"
        )
    )
    table.add_column("Field", style="bold cyan")
    table.add_column("Value")
    table.add_row("Schema", escape(str(receipt_dict.get("schema_version", "gitseed.receipt.v1"))))
    table.add_row("Title", escape(str(seed_info.get("title", ""))))
    table.add_row(
        "Stage / Status",
        f"{escape(str(seed_info.get('stage', '')))} / {escape(str(seed_info.get('status', '')))}",
    )
    table.add_row("Autonomy", escape(str(policy_info.get("autonomy", ""))))
    if policy_info.get("name"):
        table.add_row("Policy", escape(str(policy_info.get("name"))))
    table.add_row("Min Approver Role", escape(str(policy_info.get("min_approver_role", ""))))
    table.add_row(
        "Prevent Self-Approval",
        escape(str(policy_info.get("prevent_self_approval", ""))),
    )
    _append_artifacts_rows(table, receipt_dict.get("artifacts"))
    table.add_row("Runs", str(len(runs_list) if isinstance(runs_list, list) else 0))
    table.add_row(
        "Approvals",
        str(len(approvals_list) if isinstance(approvals_list, list) else 0),
    )
    gate_skips_list = receipt_dict.get("gate_skips")
    if isinstance(gate_skips_list, list) and gate_skips_list:
        table.add_row("Gate Skips", str(len(gate_skips_list)))
    table.add_row(
        "Key ID",
        f"{escape(str(envelope.key_id))} ({escape(str(envelope.algorithm))})",
    )
    sig_short = (
        f"{envelope.signature[:20]}...{envelope.signature[-10:]}"
        if len(envelope.signature) > 34
        else envelope.signature
    )
    table.add_row("Signature", escape(str(sig_short)))
    console.print(table)


@receipt_app.command("verify")
def receipt_verify(
    ctx: typer.Context,
    path_or_stdin: str = typer.Argument(
        ...,
        help=(
            "Path to a signed receipt JSON file, '-' for stdin, or a Seed reference "
            "(<project>#<number>, #<number>, or sed_...)."
        ),
    ),
    public_key_file: Path | None = typer.Option(
        None,
        "--public-key-file",
        "-k",
        help="Path to a trusted Ed25519 public key PEM file (required with --offline).",
    ),
    public_key: str | None = typer.Option(
        None,
        "--public-key",
        help="Trusted Ed25519 public key PEM string (alternative to --public-key-file).",
    ),
    offline: bool = typer.Option(
        False,
        "--offline",
        help=(
            "Verify offline without contacting the GitSeed server "
            "(requires --public-key-file <path> or --public-key <pem>)."
        ),
    ),
    commit: str | None = typer.Option(
        None,
        "--commit",
        help="Also require that this full commit SHA passed Review (needs --repository).",
    ),
    repository: str | None = typer.Option(
        None, "--repository", help="Repository of --commit, such as acme/api."
    ),
    base: str | None = typer.Option(
        None, "--base", help="Branch --commit must have been reviewed for merging into."
    ),
    pr_url: str | None = typer.Option(
        None,
        "--pr-url",
        help="Also require that receipt.seed.pr_url (when set) matches this pull request URL.",
    ),
) -> None:
    """Verify a signed governance receipt JSON envelope offline or by Seed reference."""
    opts = get_opts(ctx)
    if (commit is None) != (repository is None) or (base is not None and commit is None):
        _fail_verify(opts, "--commit and --repository must be used together; --base needs both.")
    has_explicit_key = public_key_file is not None or bool(public_key and public_key.strip())
    if offline and not has_explicit_key:
        _fail_verify(
            opts,
            "Offline verification (--offline) requires --public-key-file <path> "
            "(or --public-key <pem>); embedded receipt public_key_pem is never trusted.",
        )

    arg = path_or_stdin.strip()
    envelope: Any = None
    if arg == "-":
        raw_text = sys.stdin.read()
        try:
            envelope = json.loads(raw_text)
        except Exception as exc:
            _fail_verify(opts, f"Failed to parse receipt JSON: {exc}")
    else:
        target = Path(arg)
        if target.is_file():
            raw_text = target.read_text(encoding="utf-8")
            try:
                envelope = json.loads(raw_text)
            except Exception as exc:
                _fail_verify(opts, f"Failed to parse receipt JSON: {exc}")
        elif not arg.lower().endswith(".json") and (
            "#" in arg or arg.startswith("sed_") or arg.lstrip("#").isdigit()
        ):
            if offline:
                _fail_verify(
                    opts,
                    "Cannot fetch Seed receipt from server in --offline mode; "
                    "pass a local receipt JSON file or '-' for stdin.",
                )
            try:
                client = make_client(ctx)
                env_model = client.get_seed_receipt(arg, project_override=opts.project)
                envelope = env_model.model_dump(mode="json")
            except CLIError as exc:
                _fail_verify(opts, exc.message)
        else:
            _fail_verify(opts, f"File not found: {path_or_stdin}")

    env_kid = envelope.get("key_id") if isinstance(envelope, dict) else None
    env_receipt = envelope.get("receipt") if isinstance(envelope, dict) else None
    env_artifacts = env_receipt.get("artifacts") if isinstance(env_receipt, dict) else None

    pub_pem: str | None = None
    untrusted_key_error: str | None = None
    if public_key_file is not None:
        if not public_key_file.is_file():
            _fail_verify(
                opts,
                f"Public key file not found: {public_key_file}",
                key_id=env_kid,
                artifacts=env_artifacts,
            )
        pub_pem = public_key_file.read_text(encoding="utf-8")
    elif public_key and public_key.strip():
        pub_pem = public_key.strip()
    elif isinstance(envelope, dict):
        try:
            client = make_client(ctx)
            pk_resp = client.get_receipt_public_key()
            env_key_id = str(envelope.get("key_id") or "").strip()
            if not env_key_id or env_key_id == pk_resp.key_id:
                pub_pem = pk_resp.public_key_pem
            else:
                matched_pem: str | None = None
                for prev in getattr(pk_resp, "previous_public_keys", None) or []:
                    prev_kid = (
                        prev.get("key_id")
                        if isinstance(prev, dict)
                        else getattr(prev, "key_id", None)
                    )
                    prev_pem = (
                        prev.get("public_key_pem")
                        if isinstance(prev, dict)
                        else getattr(prev, "public_key_pem", None)
                    )
                    if prev_kid == env_key_id and prev_pem:
                        matched_pem = str(prev_pem)
                        break
                if matched_pem:
                    pub_pem = matched_pem
                else:
                    untrusted_key_error = (
                        f"Untrusted receipt key_id '{env_key_id}': "
                        "not found in server's active or previous public keys."
                    )
        except Exception as exc:
            untrusted_key_error = (
                f"Failed to fetch trusted Ed25519 public key from server ({exc}); "
                "pass --offline --public-key-file <path> to verify offline."
            )

    if untrusted_key_error is not None:
        ok, detail = False, untrusted_key_error
    else:
        ok, detail = verify_receipt_envelope_dict(envelope, public_key_pem=pub_pem)
    signature_valid = ok
    if ok and commit is not None and repository is not None:
        ok, commit_detail = check_receipt_covers_commit(
            env_receipt or {},
            repository=repository,
            commit=commit,
            base=base,
            pr_url=pr_url,
        )
        detail = f"{detail} {commit_detail}" if ok else commit_detail
    elif ok and pr_url is not None and pr_url.strip():
        ok, pr_detail = check_receipt_pr_url(
            env_receipt or {}, pr_url=pr_url, repository=repository
        )
        if not ok:
            detail = pr_detail

    if opts.output == "json":
        dump_json(
            {
                "valid": ok,
                "signature_valid": signature_valid,
                "detail": detail,
                "key_id": env_kid,
                "artifacts": env_artifacts,
            }
        )
        if not ok:
            raise typer.Exit(1)
        return

    if ok:
        console.print(
            Panel(
                f"[bold green]VERIFIED[/bold green] - {escape(str(detail))}",
                title="Governance Receipt",
            )
        )
        if env_artifacts is not None:
            art_table = Table(title="Verified Receipt Artifacts")
            art_table.add_column("Field", style="bold cyan")
            art_table.add_column("Value")
            _append_artifacts_rows(art_table, env_artifacts)
            console.print(art_table)
    else:
        err_console.print(
            Panel(
                f"[bold red]INVALID[/bold red] - {escape(str(detail))}",
                title="Governance Receipt",
            )
        )
        raise typer.Exit(1)
