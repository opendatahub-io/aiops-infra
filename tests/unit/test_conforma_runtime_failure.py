"""Tests for the stable Conforma runtime-permission failure marker."""

from __future__ import annotations

import errno
import hashlib

import pytest

import conforma_runtime_failure as failure


def test_command_sha256_uses_nul_delimited_utf8_arguments():
    argv = ["/repo/scripts/example.py", "quoted value", "--flag"]
    expected = hashlib.sha256("/repo/scripts/example.py\0quoted value\0--flag".encode("utf-8")).hexdigest()

    assert failure.command_sha256(argv) == expected


def test_marker_is_compact_stable_json_without_command_text():
    marker = failure.marker("launcher", errno.EACCES, "a" * 64)

    assert marker == (
        'CONFORMA_RUNTIME_FAILURE={"category":"runtime_permission",'
        '"command_sha256":"' + "a" * 64 + '","errno":"EACCES",'
        '"origin":"launcher","retryable":true,"version":1}'
    )
    assert "secret" not in marker
    assert failure.parse_marker(marker) == {
        "version": 1,
        "category": "runtime_permission",
        "retryable": True,
        "origin": "launcher",
        "errno": "EACCES",
        "command_sha256": "a" * 64,
    }


@pytest.mark.parametrize("err", [errno.EACCES, errno.EROFS])
def test_permission_errno_is_recognized(err):
    assert failure.is_runtime_permission_error(OSError(err, "denied"))


def test_non_permission_errno_is_not_recognized():
    assert not failure.is_runtime_permission_error(OSError(errno.ENOENT, "missing"))
    assert not failure.is_runtime_permission_error(RuntimeError("not an operating-system error"))


@pytest.mark.parametrize(
    ("origin", "error_number", "command_digest", "message"),
    [
        ("unknown", errno.EACCES, "a" * 64, "Unsupported runtime failure origin"),
        ("launcher", errno.ENOENT, "a" * 64, "Unsupported runtime failure errno"),
        ("launcher", errno.EACCES, "A" * 64, "command_sha256 must be"),
    ],
)
def test_marker_rejects_unsupported_values(origin, error_number, command_digest, message):
    with pytest.raises(ValueError, match=message):
        failure.marker(origin, error_number, command_digest)


def test_marker_supports_non_retryable_failures():
    value = failure.parse_marker(failure.marker("child", errno.EROFS, "b" * 64, retryable=False))

    assert value is not None
    assert value["retryable"] is False


@pytest.mark.parametrize(
    "candidate",
    [
        "not a marker",
        'CONFORMA_RUNTIME_FAILURE={"',
        "CONFORMA_RUNTIME_FAILURE={}",
        "CONFORMA_RUNTIME_FAILURE={\"version\":1}",
        'CONFORMA_RUNTIME_FAILURE={"category":"runtime_permission","command_sha256":"ABC","errno":"EACCES","origin":"launcher","retryable":true,"version":1}',
        'CONFORMA_RUNTIME_FAILURE={"category":"runtime_permission","command_sha256":"' + "a" * 64 + '","errno":"EACCES","origin":"launcher","retryable":true,"version":2}',
        'CONFORMA_RUNTIME_FAILURE={"category":"other","command_sha256":"' + "a" * 64 + '","errno":"EACCES","origin":"launcher","retryable":true,"version":1}',
        'CONFORMA_RUNTIME_FAILURE={"category":"runtime_permission","command_sha256":"' + "a" * 64 + '","errno":"EACCES","origin":"launcher","retryable":"true","version":1}',
        'CONFORMA_RUNTIME_FAILURE={"category":"runtime_permission","command_sha256":"' + "a" * 64 + '","errno":"EACCES","origin":"unknown","retryable":true,"version":1}',
        'CONFORMA_RUNTIME_FAILURE={"category":"runtime_permission","command_sha256":"' + "a" * 64 + '","errno":"ENOENT","origin":"launcher","retryable":true,"version":1}',
        'CONFORMA_RUNTIME_FAILURE={"category":"runtime_permission","command_sha256":123,"errno":"EACCES","origin":"launcher","retryable":true,"version":1}',
    ],
)
def test_invalid_markers_are_rejected(candidate):
    assert failure.parse_marker(candidate) is None
