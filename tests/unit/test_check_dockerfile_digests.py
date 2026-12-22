"""Tests for scripts/check_dockerfile_digests.py."""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path
from urllib.request import HTTPRedirectHandler, Request

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
SCRIPT_PATH = REPO_ROOT / "scripts" / "check_dockerfile_digests.py"
SPEC = importlib.util.spec_from_file_location("check_dockerfile_digests", SCRIPT_PATH)
assert SPEC and SPEC.loader
CHECKER = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(CHECKER)


class _Response:
    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return None

    def read(self) -> bytes:
        return b"FROM example.com/image@sha256:abc\n"


def _capture_request(monkeypatch: pytest.MonkeyPatch) -> list[Request]:
    requests = []

    def urlopen(request: Request) -> _Response:
        requests.append(request)
        return _Response()

    monkeypatch.setattr(CHECKER.urllib.request, "urlopen", urlopen)
    return requests


def test_fetch_authenticates_raw_github_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GITHUB_TOKEN", "secret-token")
    requests = _capture_request(monkeypatch)

    content = CHECKER.fetch(
        "https://raw.githubusercontent.com/example/repo/main/Dockerfile"
    )

    assert content.startswith("FROM ")
    assert requests[0].get_header("Authorization") == "Bearer secret-token"


def test_fetch_raw_github_url_without_token(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    requests = _capture_request(monkeypatch)

    CHECKER.fetch("https://raw.githubusercontent.com/example/repo/main/Dockerfile")

    assert requests[0].get_header("Authorization") is None


def test_fetch_does_not_send_token_to_other_hosts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GITHUB_TOKEN", "secret-token")
    requests = _capture_request(monkeypatch)

    CHECKER.fetch("https://example.com/Dockerfile")

    assert requests[0].get_header("Authorization") is None


def test_fetch_does_not_send_token_over_http(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GITHUB_TOKEN", "secret-token")
    requests = _capture_request(monkeypatch)

    CHECKER.fetch("http://raw.githubusercontent.com/example/repo/main/Dockerfile")

    assert requests[0].get_header("Authorization") is None


def test_fetch_does_not_forward_token_on_redirect(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GITHUB_TOKEN", "secret-token")
    requests = _capture_request(monkeypatch)
    CHECKER.fetch("https://raw.githubusercontent.com/example/repo/main/Dockerfile")

    redirected = HTTPRedirectHandler().redirect_request(
        requests[0],
        None,
        302,
        "Found",
        {},
        "https://example.com/Dockerfile",
    )

    assert redirected is not None
    assert redirected.get_header("Authorization") is None


def test_pqc_requires_instruction_in_shipped_stage():
    content = """FROM ubi AS builder
USER root
RUN update-crypto-policies --set DEFAULT:PQ --no-reload
USER 1001
FROM ubi-minimal-pqc AS runtime
"""
    assert "runtime" in CHECKER.check_pqc(content, "")
    assert CHECKER.check_pqc(content, "builder") == ""
    assert "not found" in CHECKER.check_pqc(content, "unknown")


def test_pqc_accepts_continued_chain_and_rejects_overrides():
    content = (
        "FROM ubi AS runtime\nUSER 0\n"
        "RUN microdnf install -y crypto-policies-scripts && \\\n"
        "    update-crypto-policies --set DEFAULT:PQ --no-reload\nUSER 1001\n"
    )
    assert CHECKER.check_pqc(content, "") == ""
    assert CHECKER.check_pqc(content + "RUN update-crypto-policies --set DEFAULT\n", "")
    assert CHECKER.check_pqc(content + "COPY policies /etc/crypto-policies/\n", "")
    assert CHECKER.check_pqc(content.replace("--no-reload", "--no-reload || true"), "")


def test_pqc_ignores_dockerfile_instructions_inside_heredoc():
    content = """FROM ubi AS runtime
COPY <<EOF_INNER /tmp/file
FROM ubi AS fake
RUN update-crypto-policies --set DEFAULT:PQ --no-reload
EOF_INNER
"""
    assert "runtime" in CHECKER.check_pqc(content, "")


PIN = "@sha256:" + "a" * 64
BASE = "registry.redhat.io/ubi10/ubi-minimal" + PIN
POLICY = "RUN update-crypto-policies --set DEFAULT:PQ --no-reload\n"
RUNTIME = "USER 0\n" + POLICY + "USER 1001\n"


@pytest.mark.parametrize("user", ["", "USER root\n", "USER $UID\n"])
def test_user_declarations_are_independent_of_pqc(user):
    content = f"FROM {BASE}\n{user}{POLICY}RUN cat /etc/crypto-policies/config\n"
    assert CHECKER.check_pqc(content, None) == ""


def test_pqc_and_digest_checks_are_independent_of_registry(tmp_path):
    result = run_check(tmp_path, f"FROM example.org/base{PIN}\n{POLICY}")
    assert result.returncode == 0, result.stderr


def test_final_setup_can_restore_policy():
    content = f"FROM {BASE}\n{POLICY}RUN update-crypto-policies --set DEFAULT\n{POLICY}"
    assert CHECKER.check_pqc(content, None) == ""


@pytest.mark.parametrize(
    "change",
    [
        "RUN rm -rf /etc/crypto-policies/*",
        "RUN cp /tmp/config /etc/crypto-policies/config",
        "RUN echo DEFAULT > /etc/crypto-policies/config",
        "ADD policies /etc/crypto-policies/",
        "RUN update-crypto-policies --set DEFAULT",
    ],
)
def test_later_changes_fail_even_with_final_nonroot(change):
    content = f"FROM {BASE}\nUSER 0\n{POLICY}{change}\nUSER 1001\n"
    assert "line 4" in CHECKER.check_pqc(content, None)


def run_check(tmp_path, text, *args):
    path = tmp_path / "Dockerfile"
    path.write_text(text)
    return subprocess.run(
        [
            sys.executable,
            str(SCRIPT_PATH),
            "--dockerfile-path",
            str(path),
            "--require-pqc",
            *args,
        ],
        check=False,
        capture_output=True,
        text=True,
    )


def test_resolved_builder_and_runtime_with_local_alias(tmp_path):
    content = (
        f"ARG BASE={BASE}\nARG REG=quay.io/aipcc/base-images\n"
        f"FROM --platform=$BUILDPLATFORM ${{REG}}/cpu:1{PIN} AS build\n"
        "FROM build AS intermediate\nFROM scratch AS assets\nFROM $BASE AS runtime\n"
        + RUNTIME
    )
    result = run_check(tmp_path, content)
    assert result.returncode == 0, result.stderr
    assert "Static check" in result.stdout
    bad = run_check(
        tmp_path, content, "--build-arg", "BASE=registry.redhat.io/ubi10/ubi:latest"
    )
    assert bad.returncode == 1 and "Line 6" in bad.stderr


@pytest.mark.parametrize(
    ("ref", "error"),
    [
        ("registry.access.redhat.com/ubi9/ubi:9.8", "64 lowercase"),
        ("registry.redhat.io/ubi9/ubi@sha256:abc", "64 lowercase"),
        ("registry.redhat.io/ubi9/ubi@sha256:" + "A" * 64, "64 lowercase"),
        (BASE + "-extra", "64 lowercase"),
        ("alpine", "64 lowercase"),
        ("${UNKNOWN}", "unresolved"),
    ],
)
def test_external_builder_is_checked(tmp_path, ref, error):
    result = run_check(tmp_path, f"FROM {ref} AS builder\nFROM {BASE}\n" + RUNTIME)
    assert result.returncode == 1
    assert error in result.stderr


def test_both_onboarding_skills_skip_odh_and_check_rhoai():
    for name in (
        "create-component-onboarding-jira",
        "validate-component-onboarding-jira",
    ):
        text = (REPO_ROOT / ".claude" / "skills" / name / "SKILL.md").read_text()
        invocation = text.split("check_dockerfile_digests.py", 1)[1].split("```", 1)[0]
        step = text.split("Dockerfile validation\n", 1)[1].split(
            "check_dockerfile_digests.py", 1
        )[0]
        assert "For ODH CI and Release, skip Dockerfile validation" in step
        assert "For RHOAI, check PQC and digest pins" in step
        assert "--require-pqc" in invocation
        assert "TARGET_ARGS" in invocation


def test_run_heredoc_reset_after_setup():
    content = f"FROM {BASE}\nUSER 0\n{POLICY}RUN <<EOF\nupdate-crypto-policies --set DEFAULT\nEOF\nUSER 1001"
    assert "line 5" in CHECKER.check_pqc(content, None)


@pytest.mark.parametrize(
    "tool", ["update-crypto-policies", "/usr/bin/update-crypto-policies"]
)
def test_policy_query_does_not_change_configuration(tool):
    assert CHECKER.check_pqc(f"FROM {BASE}\n{RUNTIME}RUN {tool} --show", None) == ""


def test_ubi_102_compliant_base_still_requires_onboarding_setup(tmp_path):
    image = "registry.redhat.io/ubi10/ubi-minimal:10.2"
    content = f"ARG BASE={image}{PIN}\nFROM $BASE\n"
    result = run_check(tmp_path, content + "USER 1001\n")
    assert result.returncode == 1
    assert "supports PQC" in result.stderr
    assert "RHOAI onboarding still requires" in result.stderr
    assert run_check(tmp_path, content + RUNTIME).returncode == 0
    assert run_check(tmp_path, f"FROM {image}\n" + RUNTIME).returncode == 1


def test_ubi_102_suggested_without_recognizing_other_tags():
    guidance = CHECKER.runtime_base_guidance(
        "registry.redhat.io/ubi10/ubi-minimal:10.20" + PIN
    )
    assert "consider" in guidance
    assert "registry.redhat.io/ubi10/ubi-minimal:10.2" in guidance
    assert "registry.redhat.io/ubi9/ubi-minimal-pqc" in guidance


@pytest.mark.parametrize(
    "read",
    [
        "cp /etc/crypto-policies/config /tmp/backup",
        "cat /etc/crypto-policies/config > /tmp/report",
    ],
)
def test_exporting_policy_does_not_change_it(read):
    assert CHECKER.check_pqc(f"FROM {BASE}\n{POLICY}RUN {read}", None) == ""
