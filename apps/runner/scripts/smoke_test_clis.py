#!/usr/bin/env python3
"""Smoke-test real vendor CLIs inside the runner image against a local HTTP stub server.

Verifies that each adapter's real `prepare_workspace()` + `build_command()` launches the
installed binary and sends at least one model HTTP request to the local stub server within
a short timeout. Does not require a clean CLI exit (which would require emulating each
vendor's streaming response format).
"""

from __future__ import annotations

import argparse
import contextlib
import http.server
import os
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

from gitseed_runner.adapters import create_runtime_adapter

_DEFAULT_MODELS: dict[str, tuple[str, str]] = {
    "claude-code": ("anthropic", "claude-sonnet-4-5"),
    "codex": ("openai", "gpt-5-codex"),
    "opencode": ("openai", "gpt-5-mini"),
    "gemini": ("gemini", "gemini-2.5-flash"),
}


class _StubServer:
    """Minimal HTTP server that records every incoming request and signals on POST."""

    def __init__(self) -> None:
        self.requests: list[tuple[str, str]] = []
        self.model_request_event = threading.Event()
        outer = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def _handle(self) -> None:
                length = int(self.headers.get("Content-Length") or "0")
                if length > 0:
                    self.rfile.read(length)
                outer.requests.append((self.command, self.path))
                if self.command.upper() == "POST":
                    outer.model_request_event.set()
                body = b'{"error":{"message":"gitseed smoke test stub"}}'
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                with contextlib.suppress(OSError):
                    self.wfile.write(body)

            def do_POST(self) -> None:  # noqa: N802
                self._handle()

            def do_GET(self) -> None:  # noqa: N802
                self._handle()

            def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
                return

        self._server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port: int = int(self._server.server_address[1])
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)

    def __enter__(self) -> _StubServer:
        self._thread.start()
        return self

    def __exit__(self, *_: object) -> None:
        self._server.shutdown()
        self._server.server_close()
        self._thread.join(timeout=2.0)


def _terminate_process(proc: subprocess.Popen[bytes]) -> tuple[str, str]:
    if proc.poll() is None:
        with contextlib.suppress(OSError):
            proc.terminate()
        try:
            out, err = proc.communicate(timeout=3.0)
        except subprocess.TimeoutExpired:
            with contextlib.suppress(OSError):
                proc.kill()
            out, err = proc.communicate(timeout=3.0)
    else:
        out, err = proc.communicate(timeout=3.0)
    return out.decode("utf-8", errors="replace"), err.decode("utf-8", errors="replace")


def smoke_test_runtime(runtime: str, *, timeout: float = 25.0) -> tuple[bool, str]:
    """Run `runtime` via its real adapter against a local stub HTTP server."""
    provider, model = _DEFAULT_MODELS.get(runtime, ("openai", "gpt-5-mini"))
    with tempfile.TemporaryDirectory(prefix=f"gitseed-smoke-{runtime}-") as tmp:
        tmp_path = Path(tmp)
        home_dir = tmp_path / "home"
        work_dir = tmp_path / "workspace"
        home_dir.mkdir(parents=True, exist_ok=True)
        work_dir.mkdir(parents=True, exist_ok=True)
        output_file = work_dir / ".gitseed" / "output.json"

        with _StubServer() as stub:
            ctx: dict[str, Any] = {
                "runtime": runtime,
                "model": model,
                "provider": provider,
                "gateway": {
                    "base_url": f"http://127.0.0.1:{stub.port}/v1",
                    "anthropic_base_url": f"http://127.0.0.1:{stub.port}",
                    "api_key": "sk-gitseed-smoke-test",
                    "auth_mode": "api_key",
                    "model": model,
                    "provider": provider,
                },
            }

            prev_home = os.environ.get("HOME")
            os.environ["HOME"] = str(home_dir)
            try:
                adapter = create_runtime_adapter(
                    ctx=ctx, working_dir=work_dir, output_file=output_file
                )
                env = adapter.prepare_workspace()
                cmd = adapter.build_command("Reply with OK.")
            finally:
                if prev_home is None:
                    os.environ.pop("HOME", None)
                else:
                    os.environ["HOME"] = prev_home

            env["HOME"] = str(home_dir)
            env["NO_PROXY"] = "127.0.0.1,localhost"
            env["no_proxy"] = "127.0.0.1,localhost"
            for proxy_var in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy"):
                env.pop(proxy_var, None)

            started = time.monotonic()
            try:
                proc = subprocess.Popen(
                    cmd,
                    cwd=str(work_dir),
                    env=env,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                )
            except OSError as exc:
                return False, f"{runtime}: failed to launch {cmd!r}: {exc}"

            try:
                deadline = started + timeout
                while time.monotonic() < deadline:
                    if stub.model_request_event.wait(timeout=0.2):
                        elapsed = time.monotonic() - started
                        post_req = next(
                            (r for r in stub.requests if r[0].upper() == "POST"),
                            stub.requests[0],
                        )
                        return (
                            True,
                            f"{runtime}: received {post_req[0]} {post_req[1]} in {elapsed:.1f}s",
                        )
                    if proc.poll() is not None:
                        break
                out, err = _terminate_process(proc)
            finally:
                if proc.poll() is None:
                    _terminate_process(proc)
                with contextlib.suppress(Exception):
                    adapter.cleanup_workspace()

            tail_out = "\n".join(out.splitlines()[-15:])
            tail_err = "\n".join(err.splitlines()[-15:])
            return (
                False,
                f"{runtime}: no POST model request reached stub within {timeout:.0f}s "
                f"(exit={proc.returncode}, requests={stub.requests}, cmd={cmd!r})\n"
                f"stdout:\n{tail_out}\nstderr:\n{tail_err}",
            )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "runtimes",
        nargs="+",
        help="Runtime names to smoke-test (e.g. claude-code codex opencode gemini).",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=25.0,
        help="Seconds to wait for each CLI to send a model request.",
    )
    args = parser.parse_args(argv)

    failed = False
    for runtime in args.runtimes:
        ok, detail = smoke_test_runtime(runtime, timeout=args.timeout)
        print(f"[{'PASS' if ok else 'FAIL'}] {detail}", flush=True)
        if not ok:
            failed = True
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
