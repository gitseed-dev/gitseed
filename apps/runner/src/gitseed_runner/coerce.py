"""Narrow untyped JSON values without raising on unexpected shapes.

The runner image builds from `apps/runner` alone, so this mirrors `gitseed_common.coerce`.
"""

from typing import Any


def as_dict(value: Any) -> dict[str, Any]:
    """Return `value` if it is a dict, otherwise an empty dict."""
    return value if isinstance(value, dict) else {}


def as_list(value: Any) -> list[Any]:
    """Return `value` if it is a list, otherwise an empty list."""
    return value if isinstance(value, list) else []
