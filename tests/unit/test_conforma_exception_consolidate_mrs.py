"""Tests for conforma-exception consolidate_mrs.py GitLab helpers."""

from __future__ import annotations

import importlib
import errno
import json
import runpy
import subprocess
import sys
import types
import pytest
from unittest.mock import MagicMock, patch


consolidate_mrs = importlib.import_module("consolidate_mrs")
release_dates = importlib.import_module("release_dates")


class TestChildRuntimeFailureMarker:
    def test_returns_no_marker_when_stderr_has_no_runtime_marker(self):
        assert consolidate_mrs.child_runtime_failure_marker("ordinary error") == (None, False)

    def test_rejects_multiple_or_malformed_markers(self):
        from conforma_runtime_failure import MARKER_PREFIX, marker

        valid = marker("launcher", errno.EACCES, "b" * 64)
        assert consolidate_mrs.child_runtime_failure_marker(f"{valid}\n{valid}") == (None, True)
        assert consolidate_mrs.child_runtime_failure_marker(f"{MARKER_PREFIX}not-json") == (None, True)

    def test_rejects_unknown_errno(self, monkeypatch):
        from conforma_runtime_failure import MARKER_PREFIX

        monkeypatch.setenv("CONFORMA_PARENT_COMMAND_SHA256", "a" * 64)
        assert consolidate_mrs.child_runtime_failure_marker(
            f'{MARKER_PREFIX}{{"source":"launcher","errno":"NOT_AN_ERRNO"}}'
        ) == (None, True)

    def test_reuses_parent_identity_for_valid_child_marker(self, monkeypatch):
        from conforma_runtime_failure import marker

        monkeypatch.setenv("CONFORMA_PARENT_COMMAND_SHA256", "a" * 64)
        result, invalid = consolidate_mrs.child_runtime_failure_marker(marker("launcher", errno.EACCES, "b" * 64))

        assert invalid is False
        assert result == marker("child", errno.EACCES, "a" * 64)

    def test_rejects_child_marker_when_parent_identity_is_missing(self, monkeypatch):
        from conforma_runtime_failure import marker

        monkeypatch.delenv("CONFORMA_PARENT_COMMAND_SHA256", raising=False)
        result, invalid = consolidate_mrs.child_runtime_failure_marker(marker("launcher", errno.EACCES, "b" * 64))

        assert result is None
        assert invalid is True


def _mock_gl_client(responses: list | None = None) -> MagicMock:
    """Create a mock GitLab client that returns canned responses."""
    gl = MagicMock()
    if responses:
        gl.http_get.side_effect = list(responses)
        gl.http_post.side_effect = list(responses)
        gl.http_put.side_effect = list(responses)
    return gl


SAMPLE_DIFF = """
+# impacted versions: rhoai-3.3
+componentNames:
+- odh-mlflow-v3-3
+- odh-dashboard-v3-3
+effectiveUntil: "2026-10-10T00:00:00Z"
"""


class TestFindOpenMrs:
    def test_filters_mrs_referencing_psx_key(self):
        api_mrs = [
            {
                "iid": 100,
                "title": "Exception for PSX-1042 rhoai-3.3",
                "description": "PSX ticket PSX-1042",
                "web_url": "https://gitlab.example.com/mr/100",
            },
            {
                "iid": 101,
                "title": "Unrelated MR",
                "description": "No ticket reference",
                "web_url": "https://gitlab.example.com/mr/101",
            },
            {
                "iid": 102,
                "title": "Another PSX-1042 MR",
                "description": "covers rhoai-3.4",
                "web_url": "https://gitlab.example.com/mr/102",
            },
        ]

        gl = _mock_gl_client()
        gl.http_get.return_value = api_mrs
        with patch("consolidate_mrs.gitlab_ops.get_client", return_value=gl):
            matched = consolidate_mrs.find_open_mrs("PSX-1042", "fake-token")

        assert len(matched) == 2
        assert {m["iid"] for m in matched} == {100, 102}

    def test_case_insensitive_match(self):
        api_mrs = [
            {
                "iid": 200,
                "title": "psx-999 exception",
                "description": "",
                "web_url": "https://gitlab.example.com/mr/200",
            }
        ]
        gl = _mock_gl_client()
        gl.http_get.return_value = api_mrs
        with patch("consolidate_mrs.gitlab_ops.get_client", return_value=gl):
            matched = consolidate_mrs.find_open_mrs("PSX-999", "fake-token")
        assert len(matched) == 1
        assert matched[0]["iid"] == 200

    def test_returns_empty_for_no_matches(self):
        gl = _mock_gl_client()
        gl.http_get.return_value = []
        with patch("consolidate_mrs.gitlab_ops.get_client", return_value=gl):
            assert consolidate_mrs.find_open_mrs("PSX-1", "token") == []


class TestSmallHelpers:
    def test_fetch_jira_title_success_and_missing_summary(self):
        completed = subprocess.CompletedProcess([], 0, "Summary: A title\nOther: value\n", "")
        with patch("subprocess.run", return_value=completed):
            assert consolidate_mrs._fetch_jira_title("PSX-1") == "A title"
        completed = subprocess.CompletedProcess([], 0, "Other: value\n", "")
        with patch("subprocess.run", return_value=completed):
            assert consolidate_mrs._fetch_jira_title("PSX-1") is None

    def test_fetch_jira_title_handles_timeout_and_missing_executable(self):
        with patch("subprocess.run", side_effect=subprocess.TimeoutExpired("acli", 15)):
            assert consolidate_mrs._fetch_jira_title("PSX-1") is None
        with patch("subprocess.run", side_effect=FileNotFoundError):
            assert consolidate_mrs._fetch_jira_title("PSX-1") is None

    def test_get_gitlab_token_prefers_discovery_then_environment(self, monkeypatch):
        monkeypatch.setenv("GITLAB_TOKEN", "environment-token")
        with patch("consolidate_mrs.gitlab_ops.discover_token", return_value="discovered"):
            assert consolidate_mrs._get_gitlab_token() == "discovered"
        with patch("consolidate_mrs.gitlab_ops.discover_token", return_value=""):
            assert consolidate_mrs._get_gitlab_token() == "environment-token"

    def test_get_gitlab_token_raises_when_unavailable(self, monkeypatch):
        monkeypatch.delenv("GITLAB_TOKEN", raising=False)
        with patch("consolidate_mrs.gitlab_ops.discover_token", return_value=None):
            with pytest.raises(RuntimeError, match="Cannot resolve GitLab token"):
                consolidate_mrs._get_gitlab_token()

    def test_gitlab_api_helpers_use_expected_http_methods(self):
        gl = _mock_gl_client()
        gl.http_get.return_value = {"get": True}
        gl.http_post.return_value = {"post": True}
        gl.http_put.return_value = {"put": True}
        with patch("consolidate_mrs.gitlab_ops.get_client", return_value=gl) as get_client:
            assert consolidate_mrs._gitlab_api_get("path", "token") == {"get": True}
            assert consolidate_mrs._gitlab_api_post("path", {"a": 1}, "token") == {"post": True}
            assert consolidate_mrs._gitlab_api_put("path", {"a": 1}, "token") == {"put": True}
        assert get_client.call_count == 3

    def test_check_jira_rest_api_all_states(self, monkeypatch):
        monkeypatch.delenv("JIRA_API_TOKEN", raising=False)
        monkeypatch.delenv("JIRA_EMAIL", raising=False)
        assert consolidate_mrs._check_jira_rest_api()["available"] is False
        monkeypatch.setenv("JIRA_API_TOKEN", "token")
        monkeypatch.setenv("JIRA_EMAIL", "user@example.com")
        with patch("consolidate_mrs.jira_ops.verify_auth", return_value={"ok": True}):
            assert consolidate_mrs._check_jira_rest_api() == {"available": True, "detail": "JIRA_API_TOKEN validated"}
        with patch("consolidate_mrs.jira_ops.verify_auth", return_value={"ok": False, "error": "expired"}):
            result = consolidate_mrs._check_jira_rest_api()
        assert result["available"] is False
        assert "expired" in result["detail"]


class TestExtractVersionSpecsFromMr:
    def test_parses_version_components_and_effective_until(self):
        changes_payload = {
            "changes": [
                {"diff": SAMPLE_DIFF},
            ]
        }

        gl = _mock_gl_client()
        gl.http_get.return_value = changes_payload
        with patch("consolidate_mrs.gitlab_ops.get_client", return_value=gl):
            spec = consolidate_mrs.extract_version_specs_from_mr(42, "fake-token")

        assert spec == {
            "version": "rhoai-3.3",
            "components": ["odh-mlflow-v3-3", "odh-dashboard-v3-3"],
            "effective_until": "2026-10-10T00:00:00Z",
        }

    def test_returns_none_when_parsing_fails(self):
        changes_payload = {"changes": [{"diff": "+ unrelated change\n"}]}

        gl = _mock_gl_client()
        gl.http_get.return_value = changes_payload
        with patch("consolidate_mrs.gitlab_ops.get_client", return_value=gl):
            spec = consolidate_mrs.extract_version_specs_from_mr(99, "fake-token")

        assert spec is None

    @pytest.mark.parametrize(
        "diff",
        [
            '+# impacted versions: rhoai-3.3\n+componentNames:\n+- value: ignored\n+effectiveUntil: "2026-10-10"\n',
            '+# impacted versions: rhoai-3.3\n+componentNames:\n+- \n+effectiveUntil: "2026-10-10"\n',
            "+# impacted versions: rhoai-3.3\n+componentNames:\n+- component\n",
            '+componentNames:\n+- component\neffectiveUntil: "2026-10-10"\n',
        ],
    )
    def test_returns_none_for_incomplete_or_ignored_component_data(self, diff):
        gl = _mock_gl_client()
        gl.http_get.return_value = {"changes": [{"diff": diff}, {"diff": "+++ header\n"}]}
        with patch("consolidate_mrs.gitlab_ops.get_client", return_value=gl):
            assert consolidate_mrs.extract_version_specs_from_mr(1, "token") is None


class TestJiraHelpers:
    @staticmethod
    def _fake_link_artifacts(**overrides):
        defaults = {
            "_get_existing_remote_links": lambda ticket: [],
            "add_remote_link": lambda ticket, url, title, dry_run: {"status": "added"},
            "comment_on_ticket": lambda ticket, url, dry_run: {"status": "commented"},
            "compute_furthest_due_date": lambda specs: None,
            "delete_remote_link": lambda ticket, link_id, dry_run: {"status": "deleted"},
            "set_due_date": lambda ticket, due_date, dry_run: {"status": "due_date_set"},
            "build_provenance_footer": lambda: "footer",
        }
        defaults.update(overrides)
        return defaults

    def test_comment_via_acli_success_and_failure(self):
        success = subprocess.CompletedProcess([], 0, "", "")
        with patch("subprocess.run", return_value=success) as run:
            result = consolidate_mrs._comment_via_acli("PSX-1", "body")
        assert result == {"status": "commented", "ticket_key": "PSX-1"}
        assert run.call_args.args[0][:4] == ["acli", "jira", "workitem", "comment"]

        failure = subprocess.CompletedProcess([], 1, "stdout error", "stderr error")
        with patch("subprocess.run", return_value=failure):
            result = consolidate_mrs._comment_via_acli("PSX-1", "body")
        assert result == {"status": "comment_failed", "ticket_key": "PSX-1", "error": "stderr error"}

    def test_update_jira_links_when_rest_is_unavailable(self, monkeypatch):
        monkeypatch.delenv("JIRA_API_TOKEN", raising=False)
        monkeypatch.delenv("JIRA_EMAIL", raising=False)
        fake = types.ModuleType("link_artifacts")
        for name, value in self._fake_link_artifacts().items():
            setattr(fake, name, value)
        with (
            patch.dict(sys.modules, {"link_artifacts": fake}),
            patch("consolidate_mrs._comment_via_acli", return_value={"status": "commented"}) as comment,
        ):
            result = consolidate_mrs.update_jira_links(
                "PSX-1", ["https://gitlab/x/merge_requests/3"], "https://gitlab/x/merge_requests/9", "title"
            )
        assert result["status"] == "completed"
        assert result["warnings"][0]["status"] == "rest_api_unavailable"
        comment.assert_not_called()

    def test_update_jira_links_rest_operations_comment_fallback_and_due_date(self, monkeypatch):
        monkeypatch.setenv("JIRA_API_TOKEN", "token")
        monkeypatch.setenv("JIRA_EMAIL", "user@example.com")
        links = [
            {"id": 3, "object": {"url": "https://gitlab/x/merge_requests/3"}},
            {"id": 4, "object": {"url": "https://other/link"}},
            {"id": "", "object": {"url": "https://gitlab/x/merge_requests/3"}},
        ]
        fake = types.ModuleType("link_artifacts")
        calls = {
            "_get_existing_remote_links": lambda ticket: links,
            "delete_remote_link": MagicMock(return_value={"status": "deleted"}),
            "add_remote_link": MagicMock(return_value={"status": "added"}),
            "comment_on_ticket": MagicMock(return_value={"status": "failed"}),
            "compute_furthest_due_date": MagicMock(return_value="2026-12-01"),
            "set_due_date": MagicMock(return_value={"status": "due_date_set"}),
            "build_provenance_footer": lambda: "footer",
        }
        for name, value in calls.items():
            setattr(fake, name, value)
        with (
            patch("consolidate_mrs.jira_ops.verify_auth", return_value={"ok": True}),
            patch.dict(sys.modules, {"link_artifacts": fake}),
            patch("consolidate_mrs._comment_via_acli", return_value={"status": "commented"}),
        ):
            result = consolidate_mrs.update_jira_links(
                "PSX-1",
                ["https://gitlab/x/merge_requests/3"],
                "https://gitlab/x/merge_requests/9",
                "title",
                version_specs=[{"effective_until": "2026-10-10"}],
                dry_run=True,
            )
        assert result["status"] == "completed"
        calls["delete_remote_link"].assert_called_once_with("PSX-1", "3", True)
        assert {item["status"] for item in result["results"]} == {"deleted", "added", "commented", "due_date_set"}

    def test_update_jira_links_reports_failures(self, monkeypatch):
        monkeypatch.setenv("JIRA_API_TOKEN", "token")
        monkeypatch.setenv("JIRA_EMAIL", "user@example.com")
        fake = types.ModuleType("link_artifacts")
        for name, value in self._fake_link_artifacts(
            add_remote_link=MagicMock(return_value={"status": "add_failed"}),
            comment_on_ticket=MagicMock(return_value={"status": "comment_failed"}),
        ).items():
            setattr(fake, name, value)
        with (
            patch("consolidate_mrs.jira_ops.verify_auth", return_value={"ok": True}),
            patch.dict(sys.modules, {"link_artifacts": fake}),
            patch("consolidate_mrs._comment_via_acli", return_value={"status": "comment_failed"}),
        ):
            result = consolidate_mrs.update_jira_links("PSX-1", [], "url", "title")
        assert result["status"] == "partial_failure"
        assert len(result["failures"]) == 2

    def test_update_jira_links_handles_unmatched_url_and_no_due_date(self, monkeypatch):
        monkeypatch.setenv("JIRA_API_TOKEN", "token")
        monkeypatch.setenv("JIRA_EMAIL", "user@example.com")
        fake = types.ModuleType("link_artifacts")
        for name, value in self._fake_link_artifacts(compute_furthest_due_date=lambda specs: None).items():
            setattr(fake, name, value)
        with (
            patch("consolidate_mrs.jira_ops.verify_auth", return_value={"ok": True}),
            patch.dict(sys.modules, {"link_artifacts": fake}),
        ):
            result = consolidate_mrs.update_jira_links("PSX-1", ["not-a-merge-request-url"], "url", "title", [{"x": 1}])
        assert result["status"] == "completed"


class TestCloseMrWithComment:
    def test_posts_comment_and_closes_mr(self):
        gl = _mock_gl_client()
        gl.http_post.return_value = {"id": 1, "body": "comment"}
        gl.http_put.return_value = {"iid": 50, "state": "closed"}

        with patch("consolidate_mrs.gitlab_ops.get_client", return_value=gl):
            result = consolidate_mrs.close_mr_with_comment(50, 999, "fake-token")

        assert result == {"iid": 50, "state": "closed"}
        gl.http_post.assert_called_once()
        gl.http_put.assert_called_once()

        post_call = gl.http_post.call_args
        assert "merge_requests/50/notes" in post_call[0][0]
        assert "consolidated MR !999" in post_call[1]["post_data"]["body"]

    def test_close_mr_unknown_state_when_missing_from_response(self):
        gl = _mock_gl_client()
        gl.http_post.return_value = {"id": 1}
        gl.http_put.return_value = {}

        with patch("consolidate_mrs.gitlab_ops.get_client", return_value=gl):
            result = consolidate_mrs.close_mr_with_comment(77, 888, "fake-token")
        assert result == {"iid": 77, "state": "unknown"}


def _mr(iid, version="rhoai-3.3", url=None):
    return {
        "iid": iid,
        "title": f"Exception {version}",
        "web_url": url or f"https://gitlab.example.com/project/merge_requests/{iid}",
    }


def _spec(version):
    return {"version": version, "components": ["component"], "effective_until": "2026-10-10T00:00:00Z"}


class TestConsolidate:
    def test_rejects_invalid_ticket_url_and_missing_mrs(self):
        assert consolidate_mrs.consolidate("not-a-ticket", "rule", "prod")["status"] == "failed"
        with (
            patch("consolidate_mrs._get_gitlab_token", return_value="token"),
            patch("consolidate_mrs.find_open_mrs", return_value=[]),
        ):
            result = consolidate_mrs.consolidate("https://jira/PSX-1", "rule", "prod")
        assert result == {"status": "failed", "error": "No open Merge Requests found referencing PSX-1"}

    def test_skips_single_mr_without_consolidated_url(self):
        mr = _mr(1)
        with (
            patch("consolidate_mrs._get_gitlab_token", return_value="token"),
            patch("consolidate_mrs.find_open_mrs", return_value=[mr]),
        ):
            result = consolidate_mrs.consolidate("https://jira/PSX-1", "rule", "prod")
        assert result["status"] == "skipped"
        assert result["mrs"] == [{"iid": 1, "title": "Exception rhoai-3.3"}]

    def test_fails_when_a_version_spec_cannot_be_parsed(self):
        mrs = [_mr(1), _mr(2)]
        with (
            patch("consolidate_mrs._get_gitlab_token", return_value="token"),
            patch("consolidate_mrs.find_open_mrs", return_value=mrs),
            patch("consolidate_mrs.extract_version_specs_from_mr", side_effect=[_spec("rhoai-3.3"), None]),
        ):
            result = consolidate_mrs.consolidate("https://jira/PSX-1", "rule", "prod")
        assert result["status"] == "failed"
        assert "Cannot parse version-specs from MR !2" in result["error"]

    def test_fails_when_effective_until_validation_cannot_read_release_data(self):
        mrs = [_mr(1), _mr(2)]
        error_message = "rhai-release-data.yaml must contain a releases list"
        with (
            patch("consolidate_mrs._get_gitlab_token", return_value="token"),
            patch("consolidate_mrs.find_open_mrs", return_value=mrs),
            patch(
                "consolidate_mrs.extract_version_specs_from_mr",
                side_effect=[_spec("rhoai-3.3"), _spec("rhoai-3.4")],
            ),
            patch(
                "preflight_check.validate_effective_until_date",
                side_effect=release_dates.ReleaseDataError(error_message),
            ),
        ):
            result = consolidate_mrs.consolidate("https://jira/PSX-1", "rule", "prod")

        assert result == {"status": "failed", "error": error_message}

    def test_skips_when_existing_consolidated_mr_is_the_only_mr(self):
        existing = _mr(9, url="https://gitlab.example.com/project/merge_requests/9")
        with (
            patch("consolidate_mrs._get_gitlab_token", return_value="token"),
            patch("consolidate_mrs.find_open_mrs", return_value=[existing]),
        ):
            result = consolidate_mrs.consolidate(
                "https://jira/PSX-1", "rule", "prod", consolidated_mr_url=existing["web_url"]
            )
        assert result == {"status": "skipped", "detail": "No per-version Merge Requests to consolidate"}

    def test_dry_run_existing_mr_applies_correction_and_optional_fields(self):
        mrs = [_mr(2, "rhoai-3.4"), _mr(1, "rhoai-3.3")]
        fake_create = types.ModuleType("create_gitlab_mr")
        fake_create._build_mr_title_consolidated = lambda rule, specs, environment, vendor: "title"
        fake_create._build_mr_body_consolidated = lambda **kwargs: "body"
        fake_create.get_target_file = lambda component_type, environment, flag: "policy.yaml"
        fake_create.detect_component_type = lambda components: "registry"
        with (
            patch.dict(sys.modules, {"create_gitlab_mr": fake_create}),
            patch("consolidate_mrs._get_gitlab_token", return_value="token"),
            patch("consolidate_mrs.find_open_mrs", return_value=mrs),
            patch(
                "consolidate_mrs.extract_version_specs_from_mr", side_effect=[_spec("rhoai-3.4"), _spec("rhoai-3.3")]
            ),
            patch(
                "preflight_check.validate_effective_until_date",
                side_effect=[
                    {"valid": False, "expected": "2026-11-01", "provided": "2026-10-10", "detail": "EOS changed"},
                    {"valid": True, "expected": None, "provided": "2026-10-10", "detail": "ok"},
                ],
            ),
            patch("consolidate_mrs.gitlab_ops.update_mr") as update_mr,
        ):
            result = consolidate_mrs.consolidate(
                "https://jira/PSX-1",
                "rule",
                "prod",
                rhoaieng_url="rhoaieng",
                vendor_tag="AMD",
                spreadsheet_url="sheet",
                template="template",
                consolidated_mr_url="https://gitlab/x/merge_requests/99",
                dry_run=True,
            )
        assert result["status"] == "dry_run"
        assert [spec["version"] for spec in result["version_specs"]] == ["rhoai-3.3", "rhoai-3.4"]
        assert result["date_corrections"][0]["corrected_to"] == "2026-11-01"
        update_mr.assert_called_once()

    def test_creation_failure_propagates_runtime_marker_context(self):
        mrs = [_mr(1), _mr(2)]
        completed = subprocess.CompletedProcess([], 1, "", "child failed")
        with (
            patch("consolidate_mrs._get_gitlab_token", return_value="token"),
            patch("consolidate_mrs.find_open_mrs", return_value=mrs),
            patch(
                "consolidate_mrs.extract_version_specs_from_mr", side_effect=[_spec("rhoai-3.3"), _spec("rhoai-3.4")]
            ),
            patch(
                "preflight_check.validate_effective_until_date",
                return_value={"valid": True, "expected": None, "provided": "x", "detail": "ok"},
            ),
            patch("subprocess.run", return_value=completed),
            patch("consolidate_mrs.child_runtime_failure_marker", return_value=("marker", False)),
            patch("builtins.print") as print,
        ):
            result = consolidate_mrs.consolidate("https://jira/PSX-1", "rule", "prod")
        assert result["status"] == "failed"
        print.assert_any_call("marker", file=sys.stderr)

    def test_creation_failure_with_invalid_marker_context(self):
        mrs = [_mr(1), _mr(2)]
        completed = subprocess.CompletedProcess([], 1, "stdout failure", "stderr failure")
        with (
            patch("consolidate_mrs._get_gitlab_token", return_value="token"),
            patch("consolidate_mrs.find_open_mrs", return_value=mrs),
            patch("consolidate_mrs.extract_version_specs_from_mr", return_value=_spec("rhoai-3.3")),
            patch(
                "preflight_check.validate_effective_until_date",
                return_value={"valid": True, "expected": None, "provided": "x", "detail": "ok"},
            ),
            patch("subprocess.run", return_value=completed),
            patch("consolidate_mrs.child_runtime_failure_marker", return_value=(None, True)),
            patch("builtins.print") as print,
        ):
            result = consolidate_mrs.consolidate("https://jira/PSX-1", "rule", "prod")
        assert result["status"] == "failed"
        print.assert_any_call("CONFORMA_RUNTIME_MARKER_CONTEXT_INVALID", file=sys.stderr)

    def test_creation_failure_without_marker(self):
        mrs = [_mr(1), _mr(2)]
        completed = subprocess.CompletedProcess([], 1, "stdout failure", "")
        with (
            patch("consolidate_mrs._get_gitlab_token", return_value="token"),
            patch("consolidate_mrs.find_open_mrs", return_value=mrs),
            patch("consolidate_mrs.extract_version_specs_from_mr", return_value=_spec("rhoai-3.3")),
            patch(
                "preflight_check.validate_effective_until_date",
                return_value={"valid": True, "expected": None, "provided": "x", "detail": "ok"},
            ),
            patch("subprocess.run", return_value=completed),
            patch("builtins.print") as print,
        ):
            result = consolidate_mrs.consolidate("https://jira/PSX-1", "rule", "prod")
        assert result["status"] == "failed"
        print.assert_not_called()

    def test_creation_without_mr_url_fails_unless_dry_run(self):
        mrs = [_mr(1), _mr(2)]
        completed = subprocess.CompletedProcess([], 0, json.dumps({}), "")
        with (
            patch("consolidate_mrs._get_gitlab_token", return_value="token"),
            patch("consolidate_mrs.find_open_mrs", return_value=mrs),
            patch("consolidate_mrs.extract_version_specs_from_mr", return_value=_spec("rhoai-3.3")),
            patch(
                "preflight_check.validate_effective_until_date",
                return_value={"valid": True, "expected": None, "provided": "x", "detail": "ok"},
            ),
            patch("subprocess.run", return_value=completed),
        ):
            result = consolidate_mrs.consolidate("https://jira/PSX-1", "rule", "prod")
        assert result["error"] == "No MR URL in create_gitlab_mr.py output"

    def test_completes_existing_mr_and_reports_failed_verification(self):
        mrs = [_mr(1), _mr(2)]
        fake_create = types.ModuleType("create_gitlab_mr")
        fake_create._build_mr_title_consolidated = lambda rule, specs, environment, vendor: "title"
        fake_create._build_mr_body_consolidated = lambda **kwargs: "body"
        fake_create.get_target_file = lambda component_type, environment, flag: "policy.yaml"
        fake_create.detect_component_type = lambda components: "registry"
        fake_create.verify_mr_dates = MagicMock(side_effect=RuntimeError("verification unavailable"))
        with (
            patch.dict(sys.modules, {"create_gitlab_mr": fake_create}),
            patch("consolidate_mrs._get_gitlab_token", return_value="token"),
            patch("consolidate_mrs.find_open_mrs", return_value=mrs),
            patch(
                "consolidate_mrs.extract_version_specs_from_mr", side_effect=[_spec("rhoai-3.3"), _spec("rhoai-3.4")]
            ),
            patch(
                "preflight_check.validate_effective_until_date",
                side_effect=[
                    {"valid": False, "expected": "2026-11-01", "provided": "x", "detail": "corrected"},
                    {"valid": True, "expected": None, "provided": "x", "detail": "ok"},
                ],
            ),
            patch(
                "consolidate_mrs.close_mr_with_comment",
                side_effect=[{"iid": 1, "state": "closed"}, {"iid": 2, "state": "closed"}],
            ),
            patch("consolidate_mrs.update_jira_links", return_value={"status": "completed"}),
        ):
            result = consolidate_mrs.consolidate(
                "https://jira/PSX-1",
                "rule",
                "prod",
                vendor_tag="AMD",
                consolidated_mr_url="https://gitlab/x/merge_requests/99",
            )
        assert result["status"] == "completed_with_warnings"
        assert result["date_verification"]["checked"] == 0
        assert result["date_corrections"][0]["corrected_to"] == "2026-11-01"

    def test_completes_without_numeric_consolidated_iid_and_without_vendor(self):
        mrs = [_mr(1), _mr(2)]
        with (
            patch("consolidate_mrs._get_gitlab_token", return_value="token"),
            patch("consolidate_mrs.find_open_mrs", return_value=mrs),
            patch(
                "consolidate_mrs.extract_version_specs_from_mr",
                side_effect=[_spec("rhoai-3.3"), {"version": "rhoai-3.4", "components": [], "effective_until": ""}],
            ),
            patch(
                "preflight_check.validate_effective_until_date",
                return_value={"valid": True, "expected": None, "provided": "x", "detail": "ok"},
            ),
            patch("consolidate_mrs.close_mr_with_comment", return_value={"state": "closed"}),
            patch("consolidate_mrs.update_jira_links", return_value={"status": "completed"}),
        ):
            result = consolidate_mrs.consolidate(
                "https://jira/PSX-1", "rule", "prod", consolidated_mr_url="existing-url"
            )
        assert result["status"] == "completed"
        assert "date_verification" not in result

    def test_creates_mr_with_all_optional_arguments_and_completes(self):
        mrs = [_mr(1), _mr(2)]
        fake_create = types.ModuleType("create_gitlab_mr")
        fake_create.verify_mr_dates = MagicMock(return_value={"valid": True, "checked": 2})
        created = subprocess.CompletedProcess(
            [], 0, json.dumps({"mr_url": "https://gitlab/x/merge_requests/99", "status": "created"}), ""
        )
        with (
            patch.dict(sys.modules, {"create_gitlab_mr": fake_create}),
            patch("consolidate_mrs._get_gitlab_token", return_value="token"),
            patch("consolidate_mrs.find_open_mrs", return_value=mrs),
            patch(
                "consolidate_mrs.extract_version_specs_from_mr", side_effect=[_spec("rhoai-3.3"), _spec("rhoai-3.4")]
            ),
            patch(
                "preflight_check.validate_effective_until_date",
                return_value={"valid": True, "expected": None, "provided": "x", "detail": "ok"},
            ),
            patch("consolidate_mrs._fetch_jira_title", return_value="Ticket title"),
            patch("subprocess.run", return_value=created) as run,
            patch("consolidate_mrs.gitlab_ops.update_mr"),
            patch("consolidate_mrs.close_mr_with_comment", return_value={"state": "closed"}),
            patch("consolidate_mrs.update_jira_links", return_value={"status": "completed"}),
        ):
            result = consolidate_mrs.consolidate(
                "https://jira/PSX-1",
                "rule",
                "prod",
                rhoaieng_url="rhoaieng",
                vendor_tag="AMD",
                spreadsheet_url="sheet",
                template="template",
                dry_run=False,
            )
        assert result["status"] == "completed"
        command = run.call_args.args[0]
        assert "--rhoaieng-url" in command
        assert "--vendor-tag" in command
        assert "--spreadsheet-url" in command
        assert "--template" in command
        assert "--reference-title" in command

    def test_dry_run_creation_adds_flag_and_accepts_missing_mr_url(self):
        mrs = [_mr(1), _mr(2)]
        created = subprocess.CompletedProcess([], 0, json.dumps({"status": "dry_run"}), "")
        with (
            patch("consolidate_mrs._get_gitlab_token", return_value="token"),
            patch("consolidate_mrs.find_open_mrs", return_value=mrs),
            patch("consolidate_mrs.extract_version_specs_from_mr", return_value=_spec("rhoai-3.3")),
            patch(
                "preflight_check.validate_effective_until_date",
                return_value={"valid": True, "expected": None, "provided": "x", "detail": "ok"},
            ),
            patch("consolidate_mrs._fetch_jira_title", return_value=None),
            patch("subprocess.run", return_value=created) as run,
        ):
            result = consolidate_mrs.consolidate("https://jira/PSX-1", "rule", "prod", dry_run=True)
        assert result["status"] == "dry_run"
        assert "--dry-run" in run.call_args.args[0]


class TestCli:
    def test_parse_args_reads_all_options(self, monkeypatch):
        monkeypatch.setattr(
            sys,
            "argv",
            [
                "consolidate_mrs.py",
                "--psx-url",
                "psx",
                "--rule",
                "rule",
                "--environment",
                "stage",
                "--rhoaieng-url",
                "rhoaieng",
                "--vendor-tag",
                "AMD",
                "--spreadsheet-url",
                "sheet",
                "--template",
                "tpl",
                "--consolidated-mr-url",
                "mr",
                "--dry-run",
            ],
        )
        args = consolidate_mrs.parse_args()
        assert args.environment == "stage"
        assert args.dry_run is True
        assert args.consolidated_mr_url == "mr"

    @pytest.mark.parametrize("status, expected", [("completed", 0), ("dry_run", 0), ("skipped", 0), ("failed", 1)])
    def test_main_exit_code_and_json_output(self, monkeypatch, capsys, status, expected):
        monkeypatch.setattr(
            sys, "argv", ["consolidate_mrs.py", "--psx-url", "psx", "--rule", "rule", "--environment", "prod"]
        )
        with patch("consolidate_mrs.consolidate", return_value={"status": status}):
            assert consolidate_mrs.main() == expected
        assert json.loads(capsys.readouterr().out)["status"] == status

    def test_script_entrypoint_executes_main(self, monkeypatch):
        monkeypatch.setattr(
            sys, "argv", ["consolidate_mrs.py", "--psx-url", "invalid", "--rule", "rule", "--environment", "prod"]
        )
        with pytest.raises(SystemExit) as exit_info:
            runpy.run_path(consolidate_mrs.__file__, run_name="__main__")
        assert exit_info.value.code == 1
