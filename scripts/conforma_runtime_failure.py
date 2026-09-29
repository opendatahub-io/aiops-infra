"""Stable marker contract for retryable Conforma runtime permission failures."""

from __future__ import annotations

import errno as errno_module
import hashlib
import json
import re
from typing import Any, Sequence

MARKER_PREFIX = "CONFORMA_RUNTIME_FAILURE="
MARKER_VERSION = 1
RUNTIME_PERMISSION_CATEGORY = "runtime_permission"
_PERMISSION_ERRNOS = {errno_module.EACCES: "EACCES", errno_module.EROFS: "EROFS"}
_ORIGINS = {"bootstrap", "launcher", "child", "long_task"}
_SHA256_PATTERN = re.compile(r"^[0-9a-f]{64}$")
_MARKER_FIELDS = {"version", "category", "retryable", "origin", "errno", "command_sha256"}


def command_sha256(argv: Sequence[str]) -> str:
    """Return the SHA-256 identity for canonical NUL-delimited dispatch argv."""
    return hashlib.sha256("\0".join(argv).encode("utf-8")).hexdigest()


def is_runtime_permission_error(error: BaseException) -> bool:
    """Return whether *error* is an OSError caused by EACCES or EROFS."""
    return isinstance(error, OSError) and error.errno in _PERMISSION_ERRNOS


def marker(origin: str, error_number: int, command_digest: str, *, retryable: bool = True) -> str:
    """Return the one-line, compact marker for a verified permission failure."""
    if origin not in _ORIGINS:
        raise ValueError(f"Unsupported runtime failure origin: {origin}")
    errno_name = _PERMISSION_ERRNOS.get(error_number)
    if errno_name is None:
        raise ValueError(f"Unsupported runtime failure errno: {error_number}")
    if not _SHA256_PATTERN.fullmatch(command_digest):
        raise ValueError("command_sha256 must be 64 lowercase hexadecimal characters")
    payload = {
        "version": MARKER_VERSION,
        "category": RUNTIME_PERMISSION_CATEGORY,
        "retryable": retryable,
        "origin": origin,
        "errno": errno_name,
        "command_sha256": command_digest,
    }
    return MARKER_PREFIX + json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def parse_marker(line: str) -> dict[str, Any] | None:
    """Validate and decode one complete marker line, or return ``None``."""
    if not line.startswith(MARKER_PREFIX):
        return None
    try:
        value = json.loads(line.removeprefix(MARKER_PREFIX))
    except json.JSONDecodeError:
        return None
    if not isinstance(value, dict) or set(value) != _MARKER_FIELDS:
        return None
    if value.get("version") != MARKER_VERSION:
        return None
    if value.get("category") != RUNTIME_PERMISSION_CATEGORY:
        return None
    if not isinstance(value.get("retryable"), bool):
        return None
    if value.get("origin") not in _ORIGINS:
        return None
    if value.get("errno") not in set(_PERMISSION_ERRNOS.values()):
        return None
    if not isinstance(value.get("command_sha256"), str) or not _SHA256_PATTERN.fullmatch(value["command_sha256"]):
        return None
    return value
