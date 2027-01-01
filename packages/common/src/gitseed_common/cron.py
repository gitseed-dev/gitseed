"""Cron expression validation, human-readable explanation, and DST-safe next-run calculator powered by `cronsim`."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from cronsim import CronSim, CronSimError

_CRON_MACROS: dict[str, str] = {
    "@hourly": "0 * * * *",
    "@daily": "0 0 * * *",
    "@midnight": "0 0 * * *",
    "@weekly": "0 0 * * 0",
    "@weekdays": "0 9 * * 1-5",
    "@monthly": "0 0 1 * *",
    "@yearly": "0 0 1 1 *",
    "@annually": "0 0 1 1 *",
}

_PROBE_DT_UTC = datetime(2026, 1, 1, 0, 0, tzinfo=UTC)


class CronExpressionError(ValueError):
    """Raised when a cron expression or IANA timezone string is invalid."""


def resolve_timezone(tz_name: str | None) -> tuple[ZoneInfo, str]:
    """Validate and resolve an IANA timezone name (defaults to UTC)."""
    cleaned = (tz_name or "UTC").strip() or "UTC"
    if cleaned.upper() == "UTC":
        return ZoneInfo("UTC"), "UTC"
    try:
        return ZoneInfo(cleaned), cleaned
    except (ZoneInfoNotFoundError, KeyError, ValueError) as exc:
        raise CronExpressionError(f"Unknown IANA timezone '{cleaned}'") from exc


@dataclass(frozen=True)
class ParsedCron:
    """Validated cron expression wrapper backed by `cronsim.CronSim`."""

    raw: str
    normalized: str
    explanation: str


def parse_cron(expr: str) -> ParsedCron:
    """Parse and validate a 5-field cron expression (including `L` / `#`) or `@macro`."""
    raw = (expr or "").strip()
    if not raw:
        raise CronExpressionError("Cron expression cannot be empty")
    expanded = _CRON_MACROS.get(raw.lower(), raw)
    normalized = " ".join(expanded.split())
    try:
        sim = CronSim(normalized, _PROBE_DT_UTC)
        # Advance once to catch impossible calendar combinations early
        next(sim)
        explanation = sim.explain()
    except (CronSimError, StopIteration) as exc:
        raise CronExpressionError(str(exc) or f"Invalid cron expression '{raw}'") from exc
    return ParsedCron(raw=raw, normalized=normalized, explanation=explanation)


def compute_next_runs(
    cron_expr: str,
    timezone_str: str = "UTC",
    *,
    after: datetime | None = None,
    count: int = 1,
) -> list[datetime]:
    """Compute the next `count` UTC fire timestamps strictly after `after`."""
    if count <= 0:
        return []
    parsed = parse_cron(cron_expr)
    tz, _ = resolve_timezone(timezone_str)
    raw_after = after or datetime.now(UTC)
    base_utc = (
        raw_after.replace(tzinfo=UTC)
        if raw_after.tzinfo is None
        else raw_after.astimezone(UTC)
    )
    base_local = base_utc.astimezone(tz)

    try:
        sim = CronSim(parsed.normalized, base_local)
        results: list[datetime] = []
        seen_utc: set[datetime] = set()
        for candidate_local in sim:
            candidate_utc = candidate_local.astimezone(UTC)
            if candidate_utc <= base_utc or candidate_utc in seen_utc:
                continue
            seen_utc.add(candidate_utc)
            results.append(candidate_utc)
            if len(results) >= count:
                return results
    except CronSimError as exc:
        raise CronExpressionError(str(exc)) from exc

    raise CronExpressionError(
        f"Cron expression '{cron_expr}' did not produce upcoming runs"
    )


def compute_next_run_at(
    cron_expr: str | None,
    timezone_str: str = "UTC",
    *,
    after: datetime | None = None,
) -> datetime | None:
    """Return the single next UTC fire time, or None when `cron_expr` is empty/manual."""
    if not cron_expr or not cron_expr.strip():
        return None
    runs = compute_next_runs(cron_expr, timezone_str, after=after, count=1)
    return runs[0] if runs else None


def describe_cron_schedule(cron_expr: str | None, timezone_str: str = "UTC") -> str:
    """Return a concise human-readable description of a cron schedule via `cronsim.explain()`."""
    if not cron_expr or not cron_expr.strip():
        return "On-demand only"
    try:
        parsed = parse_cron(cron_expr)
        _, tz_label = resolve_timezone(timezone_str)
    except CronExpressionError:
        return cron_expr.strip()
    return f"{parsed.explanation} ({tz_label})"
