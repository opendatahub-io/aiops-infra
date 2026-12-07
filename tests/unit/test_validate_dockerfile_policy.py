"""Tests for the shared Dockerfile policy validator."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
SCRIPT_PATH = REPO_ROOT / "scripts" / "validate_dockerfile_policy.py"
SPEC = importlib.util.spec_from_file_location("validate_dockerfile_policy", SCRIPT_PATH)
assert SPEC and SPEC.loader
VALIDATOR = importlib.util.module_from_spec(SPEC)
sys.modules[VALIDATOR.__name__] = VALIDATOR
SPEC.loader.exec_module(VALIDATOR)


def validate(content: str, *, filename: str = "Dockerfile.konflux", **kwargs) -> list[str]:
    return VALIDATOR.validate(content, filename, **kwargs)


def test_accepts_valid_filename_image_tag_digest_and_rhel_major():
    content = (
        "FROM registry.redhat.io/ubi9/ubi-minimal:9.5@"
        "sha256:0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef AS runtime\n"
    )
    assert validate(content, expected_major=9) == []


def test_rejects_non_policy_filename():
    content = "FROM registry.redhat.io/ubi9/ubi-minimal:9.5@sha256:0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef\n"
    errors = validate(content, filename="Dockerfile", expected_major=9)
    assert any("does not match a MintMaker/Renovate pattern" in error for error in errors)


def test_resolves_arg_default_and_stage_alias():
    content = """ARG BASE_IMAGE=registry.redhat.io/ubi9/ubi-minimal:9.5@sha256:0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef
FROM --platform=$BUILDPLATFORM ${BASE_IMAGE} AS builder
FROM builder AS runtime
"""
    assert validate(content, expected_major=9) == []


def test_rejects_unresolved_arg():
    content = """ARG BASE_IMAGE
FROM ${BASE_IMAGE} AS runtime
"""
    errors = validate(content, expected_major=9)
    assert any("unresolved ARG" in error for error in errors)


def test_rejects_missing_tag_and_digest():
    content = "FROM registry.redhat.io/ubi9/ubi-minimal AS runtime\n"
    errors = validate(content, expected_major=9)
    assert any("missing a tag" in error for error in errors)
    assert any("missing a SHA-256 digest" in error for error in errors)


def test_rejects_invalid_digest():
    content = "FROM registry.redhat.io/ubi9/ubi-minimal:9.5@sha256:not-a-digest AS runtime\n"
    errors = validate(content, expected_major=9)
    assert any("invalid SHA-256 digest" in error for error in errors)


def test_rejects_unapproved_registry():
    content = (
        "FROM docker.io/library/ubi9:9.5@"
        "sha256:0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef AS runtime\n"
    )
    errors = validate(content, expected_major=9)
    assert any("unapproved registry" in error for error in errors)


def test_accepts_quay_aipcc_base_images_repository():
    content = (
        "FROM quay.io/aipcc/base-images/ubi9:9.5@"
        "sha256:0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef AS runtime\n"
    )
    assert validate(content, expected_major=9) == []


def test_rejects_final_runtime_major_mismatch():
    content = (
        "FROM registry.redhat.io/ubi9/ubi-minimal:9.5@"
        "sha256:0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef AS runtime\n"
    )
    errors = validate(content, expected_major=10)
    assert any("Final runtime stage 0" in error and "RHEL_VERSION is 10" in error for error in errors)


def test_rejects_mixed_stages_without_exception():
    content = f"""FROM registry.redhat.io/ubi9/ubi-minimal:9.5@sha256:0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef AS builder
FROM registry.redhat.io/ubi10/ubi:10.0@sha256:0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef AS runtime
"""
    errors = validate(content, expected_major=10)
    assert any("Stage 0" in error and "RHEL/UBI 9" in error for error in errors)
    assert not any("Stage 1" in error and "RHEL/UBI 10" in error for error in errors)


def test_allows_mixed_stages_with_verified_exception():
    content = f"""FROM registry.redhat.io/ubi9/ubi-minimal:9.5@sha256:0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef AS builder
FROM registry.redhat.io/ubi10/ubi:10.0@sha256:0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef AS runtime
"""
    assert validate(content, expected_major=10, skip_mixed=True) == []


def test_selects_target_stage_alias():
    content = f"""FROM registry.redhat.io/ubi9/ubi-minimal:9.5@sha256:0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef AS builder
FROM registry.redhat.io/ubi10/ubi:10.0@sha256:0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef AS runtime
"""
    errors = validate(content, expected_major=9, target="builder", skip_mixed=True)
    assert errors == []


def test_rejects_unknown_stage_alias():
    content = "FROM does-not-exist AS runtime\n"
    errors = validate(content, expected_major=9)
    assert any("unknown stage alias" in error for error in errors)


def test_rejects_scratch_runtime():
    content = "FROM scratch AS runtime\n"
    errors = validate(content, expected_major=9)
    assert any("FROM scratch" in error for error in errors)


def test_rejects_dockerfile_without_from():
    errors = validate("RUN echo hello\n", expected_major=9)
    assert any("contains no FROM stages" in error for error in errors)


def test_handles_multiline_from_and_platform_flag():
    content = """FROM --platform=$BUILDPLATFORM \\
    registry.redhat.io/ubi9/ubi-minimal:9.5@sha256:0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef \\
    AS runtime
"""
    assert validate(content, expected_major=9) == []


def test_reports_conflicting_major_indicators():
    content = (
        "FROM registry.redhat.io/ubi9/rhel10:9.5@"
        "sha256:0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef AS runtime\n"
    )
    errors = validate(content, expected_major=9)
    assert any("conflicting RHEL/UBI major" in error for error in errors)


def test_reports_unknown_major():
    content = (
        "FROM registry.redhat.io/some/base:1.0@"
        "sha256:0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef AS runtime\n"
    )
    errors = validate(content, expected_major=9)
    assert any("unable to determine RHEL/UBI major" in error for error in errors)


def test_backtick_escape_directive_does_not_join_disallowed_from():
    content = """# escape=`
FROM registry.redhat.io/ubi9/ubi-minimal:9.5@sha256:0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef AS runtime
RUN echo ok \\
FROM docker.io/library/alpine:3.21@sha256:0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef
"""
    errors = validate(content, expected_major=9)
    assert any("docker.io" in error and "unapproved registry" in error for error in errors)


def test_comment_between_continuation_lines_is_ignored():
    content = """FROM \\
# Docker removes comments before resolving continuations.
registry.redhat.io/ubi9/ubi-minimal:9.5@sha256:0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef AS runtime
"""
    assert validate(content, expected_major=9) == []


def test_heredoc_contents_are_not_parsed_as_instructions():
    content = """FROM registry.redhat.io/ubi9/ubi-minimal:9.5@sha256:0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef AS runtime
COPY <<EOF /tmp/Dockerfile
FROM scratch
EOF
"""
    assert validate(content, expected_major=9) == []


def test_malformed_image_reference_is_reported_without_traceback():
    content = """FROM [ AS malformed
FROM registry.redhat.io/ubi9/ubi-minimal:9.5@sha256:0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef AS runtime
"""
    errors = validate(content, expected_major=9)
    assert any("malformed image reference" in error for error in errors)


def test_chained_arg_defaults_are_expanded():
    content = """ARG UBI_MAJOR=9
ARG BASE_IMAGE=registry.redhat.io/ubi${UBI_MAJOR}/ubi-minimal:9.5@sha256:0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef
FROM ${BASE_IMAGE} AS runtime
"""
    assert validate(content, expected_major=9) == []


def test_mixed_case_stage_alias_can_be_referenced_in_lowercase():
    content = """FROM registry.redhat.io/ubi9/ubi-minimal:9.5@sha256:0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef AS Builder
FROM builder AS runtime
"""
    assert validate(content, expected_major=9) == []


def test_unknown_target_reports_independent_stage_failure():
    content = (
        "FROM registry.redhat.io/ubi9/ubi-minimal:9.5@"
        "sha256:0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef AS runtime\n"
    )
    errors = validate(content, expected_major=10, target="missing")
    assert any("Stage 0" in error and "RHEL_VERSION is 10" in error for error in errors)
    assert any("Target stage 'missing' was not found" in error for error in errors)


def test_escape_directive_after_ordinary_comment_is_ignored():
    content = """# Ordinary comment
# escape=`
FROM registry.redhat.io/ubi9/ubi-minimal:9.5@sha256:0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef AS runtime
RUN echo ok # see `
FROM docker.io/library/alpine:3.21@sha256:0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef
"""
    errors = validate(content, expected_major=9)
    assert any("docker.io" in error and "unapproved registry" in error for error in errors)


def test_known_directives_with_values_before_escape_are_recognized():
    content = """# syntax=docker/dockerfile:1
# check=error=true
# escape=`
FROM registry.redhat.io/ubi9/ubi-minimal:9.5@sha256:0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef AS runtime
RUN echo ok \\
FROM docker.io/library/alpine:3.21@sha256:0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef
"""
    errors = validate(content, expected_major=9)
    assert any("docker.io" in error and "unapproved registry" in error for error in errors)


def test_label_value_with_heredoc_text_does_not_hide_from():
    content = """FROM registry.redhat.io/ubi9/ubi-minimal:9.5@sha256:0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef AS runtime
LABEL marker="<<EOF"
FROM docker.io/library/alpine:3.21@sha256:0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef
"""
    errors = validate(content, expected_major=9)
    assert any("docker.io" in error and "unapproved registry" in error for error in errors)


def test_shell_left_shift_expression_does_not_create_heredoc():
    content = """FROM registry.redhat.io/ubi9/ubi-minimal:9.5@sha256:0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef AS runtime
RUN echo $((1<<SHIFT))
FROM docker.io/library/alpine:3.21@sha256:0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef
"""
    errors = validate(content, expected_major=9)
    assert any("docker.io" in error and "unapproved registry" in error for error in errors)


def test_heredoc_terminator_requires_exact_unindented_match():
    content = """FROM registry.redhat.io/ubi9/ubi-minimal:9.5@sha256:0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef AS runtime
COPY <<EOF /tmp/file
 EOF
RUN <<HIDE
EOF
FROM docker.io/library/alpine:3.21@sha256:0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef
"""
    errors = validate(content, expected_major=9)
    assert any("docker.io" in error and "unapproved registry" in error for error in errors)


def test_dash_heredoc_terminator_allows_leading_tabs_only():
    content = """FROM registry.redhat.io/ubi9/ubi-minimal:9.5@sha256:0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef AS runtime
RUN <<-EOF
body
\tEOF
FROM docker.io/library/alpine:3.21@sha256:0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef
"""
    errors = validate(content, expected_major=9)
    assert any("docker.io" in error and "unapproved registry" in error for error in errors)


def test_json_run_heredoc_is_recognized():
    content = """FROM registry.redhat.io/ubi9/ubi-minimal:9.5@sha256:0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef AS runtime
RUN ["sh", "-c", "cat <<EOF"]
body
EOF
FROM docker.io/library/alpine:3.21@sha256:0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef
"""
    errors = validate(content, expected_major=9)
    assert any("docker.io" in error and "unapproved registry" in error for error in errors)


def test_quoted_punctuation_delimiter_does_not_hide_runtime():
    digest = "0123456789abcdef" * 4
    content = (
        f"FROM registry.redhat.io/ubi9/ubi-minimal:9.5@sha256:{digest}\n"
        "COPY <<'E-O-F' /tmp/file\n"
        "RUN <<HIDE\n"
        "E-O-F\n"
        "FROM docker.io/library/alpine:3.21@sha256:0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef\n"
    )
    errors = validate(content, expected_major=9)
    assert any("docker.io" in error and "unapproved registry" in error for error in errors)


def test_quoted_span_does_not_hide_runtime_from():
    content = """FROM registry.redhat.io/ubi9/ubi-minimal:9.5@sha256:0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef AS runtime
RUN echo prefix" <<HIDE suffix"
FROM docker.io/library/alpine:3.21@sha256:0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef
"""
    errors = validate(content, expected_major=9)
    assert any("docker.io" in error and "unapproved registry" in error for error in errors)


def test_backslash_escaped_space_does_not_hide_runtime_from():
    content = """FROM registry.redhat.io/ubi9/ubi-minimal:9.5@sha256:0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef AS runtime
RUN true \\<<EOF
FROM docker.io/library/alpine:3.21@sha256:0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef
"""
    errors = validate(content, expected_major=9)
    assert any("docker.io" in error and "unapproved registry" in error for error in errors)


def test_single_quoted_backslash_does_not_escape_closing_quote():
    content = r"""FROM registry.redhat.io/ubi9/ubi-minimal:9.5@sha256:0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef AS runtime
RUN echo 'x\' <<EOF
RUN <<HIDE
EOF
FROM docker.io/library/alpine:3.21@sha256:0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef
"""
    errors = validate(content, expected_major=9)
    assert any("docker.io" in error and "unapproved registry" in error for error in errors)


def test_backtick_directive_does_not_change_heredoc_escape_lexing():
    content = """# escape=`
FROM registry.redhat.io/ubi9/ubi-minimal:9.5@sha256:0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef AS runtime
RUN true \\` <<EOF
RUN <<HIDE
EOF
FROM docker.io/library/alpine:3.21@sha256:0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef
"""
    errors = validate(content, expected_major=9)
    assert any("docker.io" in error and "unapproved registry" in error for error in errors)


def test_double_quoted_backslash_escape_does_not_hide_runtime_from():
    content = """FROM registry.redhat.io/ubi9/ubi-minimal:9.5@sha256:0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef AS runtime
RUN echo "x\\" <<EOF"
FROM docker.io/library/alpine:3.21@sha256:0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef
"""
    errors = validate(content, expected_major=9)
    assert any("docker.io" in error and "unapproved registry" in error for error in errors)


def test_fetch_error_redacts_url_credentials(monkeypatch: pytest.MonkeyPatch) -> None:
    def urlopen(_request):
        raise ValueError("nonnumeric port: 'super-secret@host'")

    monkeypatch.setattr(VALIDATOR.urllib.request, "urlopen", urlopen)
    source = "https://user:super-secret@host/Dockerfile"

    with pytest.raises(ValueError) as raised:
        VALIDATOR.fetch(source)

    message = str(raised.value)
    assert "super-secret" not in message
    assert "user:super-secret" not in message
    assert "user" not in message
    assert "https://host/Dockerfile" in message
    assert "[REDACTED]" in message


def test_fetch_error_redacts_percent_encoded_url_credentials(monkeypatch: pytest.MonkeyPatch) -> None:
    def urlopen(_request):
        raise ValueError("bad p@ss and p%40ss")

    monkeypatch.setattr(VALIDATOR.urllib.request, "urlopen", urlopen)
    source = "https://user:p%40ss@host/Dockerfile"

    with pytest.raises(ValueError) as raised:
        VALIDATOR.fetch(source)

    message = str(raised.value)
    assert "p@ss" not in message
    assert "p%40ss" not in message
    assert "user" not in message
    assert "https://host/Dockerfile" in message
    assert "[REDACTED]" in message


def test_fetch_error_redacts_password_suffix_after_final_colon(monkeypatch: pytest.MonkeyPatch) -> None:
    def urlopen(_request):
        raise ValueError("nonnumeric port: 'word@host'")

    monkeypatch.setattr(VALIDATOR.urllib.request, "urlopen", urlopen)
    source = "https://user:pass:word@host/Dockerfile"

    with pytest.raises(ValueError) as raised:
        VALIDATOR.fetch(source)

    message = str(raised.value)
    assert "word" not in message
    assert "pass:word" not in message
    assert "user" not in message
    assert "https://host/Dockerfile" in message
    assert "[REDACTED]" in message
