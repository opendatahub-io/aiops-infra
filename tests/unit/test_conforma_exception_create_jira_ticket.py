"""Tests for conforma-exception create_jira_ticket.py template helpers."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import base64
import contextlib
import json
import urllib.error

import pytest

import create_jira_ticket as cjt


class TestLoadTemplates:
    def test_load_templates_returns_categories_and_justifications(self):
        data = cjt._load_templates()
        assert "categories" in data
        assert "justifications" in data
        assert isinstance(data["categories"], dict)
        assert isinstance(data["justifications"], dict)

    def test_load_templates_missing_file_raises(self, tmp_path, monkeypatch):
        monkeypatch.setattr(cjt, "_TEMPLATES_FILE", tmp_path / "missing.yaml")
        with pytest.raises(FileNotFoundError, match="Template file not found"):
            cjt._load_templates()


class TestListTemplateCategories:
    def test_returns_list_with_expected_keys(self):
        categories = cjt.list_template_categories()
        assert isinstance(categories, list)
        assert len(categories) > 0
        first = categories[0]
        assert "id" in first
        assert "display_name" in first
        assert "matches_rules" in first
        assert "applicable_justifications" in first

    def test_includes_hermetic_build_category(self):
        ids = {c["id"] for c in cjt.list_template_categories()}
        assert "hermetic_build" in ids


class TestListJustifications:
    def test_returns_list_with_expected_keys(self):
        justifications = cjt.list_justifications()
        assert isinstance(justifications, list)
        assert len(justifications) > 0
        first = justifications[0]
        assert "id" in first
        assert "display_name" in first

    def test_includes_dev_preview(self):
        ids = {j["id"] for j in cjt.list_justifications()}
        assert "dev_preview" in ids


class TestMatchTemplateCategory:
    def test_matches_hermetic_rule(self):
        assert cjt.match_template_category("hermetic_task.hermetic") == "hermetic_build"

    def test_matches_glob_pattern(self):
        assert cjt.match_template_category("sbom_spdx.allowed_package_sources:foo") == ("sbom_package_sources")

    def test_unknown_rule_falls_back_to_other(self):
        assert cjt.match_template_category("totally.unknown.rule.xyz") == "other"

    def test_returns_none_when_catalog_has_no_catch_all(self, monkeypatch):
        monkeypatch.setattr(cjt, "_load_templates", lambda: {"categories": {"only": {"matches_rules": []}}})
        assert cjt.match_template_category("unknown") is None


class TestLookupRuleInCatalog:
    def test_finds_known_rule(self):
        entry = cjt.lookup_rule_in_catalog("hermetic_task.hermetic")
        assert entry is not None
        assert entry["code"] == "hermetic_task.hermetic"
        assert "name" in entry
        assert "docs" in entry

    def test_colon_suffixed_rule_matches_base_code(self):
        entry = cjt.lookup_rule_in_catalog("rpm_signature.allowed:abc123")
        assert entry is not None
        assert entry["code"] == "rpm_signature.allowed"

    def test_unknown_rule_returns_none(self):
        assert cjt.lookup_rule_in_catalog("nonexistent.rule.code") is None

    def test_missing_catalog_returns_none(self):
        with patch("pathlib.Path.is_file", return_value=False):
            assert cjt.lookup_rule_in_catalog("hermetic_task.hermetic") is None


class TestResolveTemplate:
    def test_resolves_hermetic_build_with_variables(self):
        variables = {
            "rule": "hermetic_task.hermetic",
            "components": "odh-mlflow-v3-3",
            "component_count": "1",
            "versions": "rhoai-3.3",
            "version_count": "1",
            "rhoaieng_jira_violation_url": "https://redhat.atlassian.net/browse/RHOAIENG-1",
        }
        result = cjt.resolve_template("hermetic_build", variables, justification_id="dev_preview")
        assert "summary_context" in result
        assert "scope" in result
        assert "risk" in result
        assert "remediation" in result
        assert "impact" in result
        assert "odh-mlflow-v3-3" in result["scope"]
        assert "RHOAIENG-1" in result["remediation"]

    def test_uses_first_applicable_justification_by_default(self):
        variables = {
            "rule": "hermetic_task.hermetic",
            "components": "odh-mlflow-v3-3",
            "component_count": "1",
            "versions": "rhoai-3.3",
            "version_count": "1",
            "rhoaieng_jira_violation_url": "https://example.com/plan",
        }
        result = cjt.resolve_template("hermetic_build", variables)
        assert result["risk"]
        assert result["remediation"]

    def test_unknown_category_raises(self):
        with pytest.raises(ValueError, match="Unknown template category"):
            cjt.resolve_template("nonexistent_category", {})

    def test_preserves_unresolved_fields_and_unknown_justification(self, monkeypatch):
        monkeypatch.setattr(
            cjt,
            "_load_templates",
            lambda: {
                "categories": {
                    "custom": {
                        "summary_context": "{missing}",
                        "scope": "scope",
                        "impact": "{missing}",
                        "violation_summary": "{missing}",
                        "applicable_justifications": [],
                    }
                },
                "justifications": {"known": {"risk": "{missing}", "remediation": "{missing}"}},
            },
        )
        result = cjt.resolve_template("custom", {}, justification_id="unknown")
        assert result == {
            "summary_context": "{missing}",
            "scope": "scope",
            "impact": "{missing}",
            "risk": "",
            "remediation": "",
        }
        known = cjt.resolve_template("custom", {}, justification_id="known")
        assert known["risk"] == "{missing}"
        assert known["remediation"] == "{missing}"


class TestBuildSummary:
    def test_approval_includes_components(self):
        result = cjt._build_summary(
            "RHOAIENG",
            "hermetic_task.hermetic",
            ["odh-mlflow-v3-3"],
            "rhoai-3.4",
            None,
            None,
        )
        assert result == "[Exception Approval] hermetic_task.hermetic - odh-mlflow-v3-3 - rhoai-3.4"

    def test_remediation_uses_code_fix_tag(self):
        result = cjt._build_summary(
            "RHOAIENG",
            "hermetic_task.hermetic",
            ["odh-mlflow-v3-3"],
            "rhoai-3.4",
            None,
            None,
            purpose="remediation",
        )
        assert result == "[Code Fix] hermetic_task.hermetic - odh-mlflow-v3-3 - rhoai-3.4"

    def test_multiple_components_truncated(self):
        comps = ["odh-a-v3-4", "odh-b-v3-4", "odh-c-v3-4", "odh-d-v3-4", "odh-e-v3-4"]
        result = cjt._build_summary("PSX", "rpm_signature.allowed", comps, "rhoai-3.4", None, None)
        assert "odh-a-v3-4, odh-b-v3-4, odh-c-v3-4 (+2 more)" in result

    def test_vendor_tag_prepended(self):
        result = cjt._build_summary(
            "PSX",
            "rpm_signature.allowed:abc",
            ["odh-vllm-cpu-v3-4"],
            "rhoai-3.4",
            "AMD RPM signing key exception",
            "AMD",
        )
        assert result.startswith("[AMD] [Exception Approval]")
        assert "odh-vllm-cpu-v3-4" in result
        assert "AMD RPM signing key exception" in result

    def test_summary_context_appended(self):
        result = cjt._build_summary(
            "RHOAIENG",
            "hermetic_task.hermetic",
            ["odh-mlflow-v3-3"],
            "rhoai-3.4",
            "hermetic build exception",
            None,
        )
        assert result.endswith("hermetic build exception")
        assert "odh-mlflow-v3-3" in result


class TestBuildExceptionLabel:
    def test_uses_first_component(self):
        label = cjt.build_exception_label(
            "hermetic_task.hermetic",
            ["odh-mlflow-v3-3", "odh-dashboard-v3-3"],
        )
        assert label == "Exception - hermetic_task.hermetic:odh-mlflow-v3-3"

    def test_empty_components_uses_unknown(self):
        label = cjt.build_exception_label("hermetic_task.hermetic", [])
        assert label == "Exception - hermetic_task.hermetic:unknown"


class TestBuildPsxFilledAdf:
    """Verify _build_psx_filled_adf uses template-resolved text, not hardcoded."""

    def _extract_all_text(self, adf: dict) -> str:
        """Recursively extract all text from an ADF document."""
        texts = []
        for node in adf.get("content", []):
            for child in node.get("content", []):
                if child.get("type") == "text":
                    texts.append(child["text"])
        return "\n".join(texts)

    def test_no_rpm_signing_key_note_for_unrelated_rule(self):
        adf = cjt._build_psx_filled_adf(
            rule="test.no_failed_tests:deprecated-image-check",
            components=["odh-training-cuda121-v3-5-ea-1"],
            rhoai_version="rhoai-3.5-ea.1",
            effective_until="2026-12-31T00:00:00Z",
            rhoaieng_url="https://redhat.atlassian.net/browse/RHOAIENG-67567",
            exception_scope="Stage exception for deprecated-image-check",
        )
        all_text = self._extract_all_text(adf)
        assert "signing key" not in all_text.lower()
        assert "third-party signed RPMs" not in all_text

    def test_no_code_freeze_assumption_for_non_frozen_release(self):
        adf = cjt._build_psx_filled_adf(
            rule="hermetic_task.hermetic",
            components=["odh-mlflow-v3-5-ea-1"],
            rhoai_version="rhoai-3.5-ea.1",
            effective_until="2026-12-31T00:00:00Z",
            rhoaieng_url="https://redhat.atlassian.net/browse/RHOAIENG-12345",
            exception_scope="Non-hermetic build for odh-mlflow",
        )
        all_text = self._extract_all_text(adf)
        assert "code-frozen" not in all_text
        assert "z-stream/sub-releases" not in all_text

    def test_uses_provided_scope_in_reason(self):
        custom_scope = "Custom scope: GPU driver packages from AMD"
        adf = cjt._build_psx_filled_adf(
            rule="rpm_signature.allowed:abc123",
            components=["odh-vllm-cpu-v3-4"],
            rhoai_version="rhoai-3.4",
            effective_until="2026-10-10T00:00:00Z",
            rhoaieng_url="https://redhat.atlassian.net/browse/RHOAIENG-99999",
            exception_scope=custom_scope,
        )
        all_text = self._extract_all_text(adf)
        assert custom_scope in all_text

    def test_includes_rule_and_components_in_reason(self):
        adf = cjt._build_psx_filled_adf(
            rule="sbom_spdx.allowed_package_sources:foo",
            components=["odh-dashboard-v3-4", "odh-notebook-v3-4"],
            rhoai_version="rhoai-3.4",
            effective_until="2026-10-10T00:00:00Z",
            rhoaieng_url="https://redhat.atlassian.net/browse/RHOAIENG-11111",
        )
        all_text = self._extract_all_text(adf)
        assert "sbom_spdx.allowed_package_sources:foo" in all_text
        assert "odh-dashboard-v3-4" in all_text
        assert "odh-notebook-v3-4" in all_text

    def test_adf_has_expected_panel_count(self):
        adf = cjt._build_psx_filled_adf(
            rule="hermetic_task.hermetic",
            components=["odh-mlflow-v3-3"],
            rhoai_version="rhoai-3.3",
            effective_until="2026-10-10T00:00:00Z",
            rhoaieng_url="https://redhat.atlassian.net/browse/RHOAIENG-12345",
        )
        panels = [n for n in adf["content"] if n.get("type") == "panel"]
        assert len(panels) == 6


class TestBuildProvenanceFooter:
    def test_includes_repo_and_user(self):
        # build_provenance_footer now lives in jira_description_builders (re-exported
        # by create_jira_ticket), so patch the modules it actually imports.
        with (
            patch("jira_description_builders.getpass.getuser", return_value="testuser"),
            patch("jira_description_builders.platform.node", return_value="testhost"),
        ):
            footer = cjt.build_provenance_footer()
        assert "---" in footer
        assert cjt.PROVENANCE_REPO in footer
        assert "conforma-exception" in footer
        assert "testuser@testhost" in footer


class TestThreeTicketModel:
    """Tests for the three-ticket Jira model (violation_report, remediation, approval)."""

    def test_violation_report_purpose_tag(self):
        result = cjt._build_summary(
            "RHOAIENG",
            "hermetic_task.hermetic",
            ["odh-mlflow-v3-3"],
            "rhoai-3.3",
            None,
            None,
            purpose="violation_report",
        )
        assert "[Conforma Violation]" in result
        assert "odh-mlflow-v3-3" in result

    def test_remediation_is_blocker_bug(self):
        """Remediation should now be Blocker Bug (was regular Bug)."""
        result = cjt._build_summary(
            "RHOAIENG",
            "hermetic_task.hermetic",
            ["odh-mlflow-v3-3"],
            "rhoai-3.3",
            None,
            None,
            purpose="remediation",
        )
        assert "[Code Fix]" in result

    def test_approval_purpose_tag(self):
        result = cjt._build_summary(
            "RHOAIENG",
            "hermetic_task.hermetic",
            ["odh-mlflow-v3-3"],
            "rhoai-3.3",
            None,
            None,
            purpose="approval",
        )
        assert "[Exception Approval]" in result

    def test_violation_report_description(self):
        desc = cjt._build_rhoaieng_violation_report_description(
            rule="hermetic_task.hermetic",
            components=["odh-mlflow-v3-3"],
            rhoai_version="rhoai-3.3",
            effective_until="2026-10-10T00:00:00Z",
            fix_target_version="rhoai-3.4",
            exception_scope="Non-hermetic build for odh-mlflow",
        )
        assert desc["version"] == 1
        assert desc["type"] == "doc"
        text = desc["content"][0]["content"][0]["text"]
        assert "Conforma Violation Report" in text
        assert "hermetic_task.hermetic" in text
        assert "Fix Target Version: rhoai-3.4" in text
        assert "Non-hermetic build for odh-mlflow" in text

    def test_violation_report_description_no_fix_version(self):
        desc = cjt._build_rhoaieng_violation_report_description(
            rule="hermetic_task.hermetic",
            components=["odh-mlflow-v3-3"],
            rhoai_version="rhoai-3.3",
            effective_until="2026-10-10T00:00:00Z",
        )
        text = desc["content"][0]["content"][0]["text"]
        assert "Fix Target Version" not in text


def _ticket_kwargs(project="PSX", **overrides):
    values = {
        "project": project,
        "rule": "hermetic_task.hermetic",
        "components": ["odh-mlflow-v3-3"],
        "rhoai_version": "rhoai-3.3",
        "effective_until": "2026-12-31T00:00:00Z",
    }
    values.update(overrides)
    return values


class TestJiraHelpers:
    @pytest.mark.parametrize(
        ("project", "fields", "expected_error"),
        [
            ("RHAI", None, "fields"),
            ("RHAI", {"project": None, "status": {"name": "Open"}}, "project"),
            ("RHAI", {"project": {}, "status": {"name": "Open"}}, "project"),
            ("RHAI", {"project": {"key": "UNKNOWN"}, "status": {"name": "Open"}}, "unsupported"),
            ("RHAI", {"project": {"key": "PSX"}, "status": {"name": "Open"}}, "mismatch"),
            ("RHAI", {"project": {"key": "RHAI"}, "status": None}, "status"),
            ("RHAI", {"project": {"key": "RHAI"}, "status": {}}, "status"),
            ("RHAI", {"project": {"key": "RHAI"}, "status": {"name": None}}, "status"),
            ("RHAI", {"project": {"key": "RHAI"}, "status": {"name": "  "}}, "status"),
        ],
    )
    def test_validate_reconciliation_fields_rejects_malformed_input(self, project, fields, expected_error):
        result = cjt._validate_reconciliation_fields(project, fields)
        assert result["ok"] is False
        assert expected_error in result["error"]

    def test_validate_reconciliation_fields_accepts_supported_project_and_status(self):
        result = cjt._validate_reconciliation_fields(
            "RHAI", {"project": {"key": "RHAI"}, "status": {"name": "In Progress"}}
        )
        assert result == {"ok": True, "status_name": "In Progress"}

    def test_verify_ticket_state_handles_empty_and_all_optional_fields(self):
        with patch.object(cjt, "_jira_rest_get", return_value={"fields": {}}):
            result = cjt._verify_ticket_state("ABC-1")
        assert result == {"verified": True, "checks": [], "unmet": []}

    def test_verify_ticket_state_accepts_exact_summary_and_outward_links(self):
        data = {
            "fields": {
                "summary": "expected",
                "labels": ["required"],
                "issuelinks": [{"outwardIssue": {"key": "XYZ-1"}}],
                "description": {"content": [1]},
                "customfield_10938": "account-id",
            }
        }
        with patch.object(cjt, "_jira_rest_get", return_value=data):
            result = cjt._verify_ticket_state("ABC-1", "expected", ["required"], ["XYZ-1"], 1, True)
        assert result["verified"] is True

    def test_verify_ticket_state_rejects_malformed_link_entry(self):
        data = {
            "fields": {
                "labels": ["required"],
                "issuelinks": [{"inwardIssue": {}}, {"outwardIssue": {"key": "XYZ-1"}}],
            }
        }
        with patch.object(cjt, "_jira_rest_get", return_value=data):
            result = cjt._verify_ticket_state("ABC-1", expected_links=["XYZ-1"])
        assert result["verified"] is False

    def test_verify_ticket_state_rejects_malformed_label_entry(self):
        data = {"fields": {"labels": ["conforma", {}], "issuelinks": []}}
        with patch.object(cjt, "_jira_rest_get", return_value=data):
            result = cjt._verify_ticket_state("ABC-1", expected_labels=["conforma"])
        assert result["verified"] is False

    def test_verify_ticket_state_checks_expected_status(self):
        with patch.object(cjt, "_jira_rest_get", return_value={"fields": {"status": {"name": "Refinement"}}}):
            assert cjt._verify_ticket_state("RHAI-1", expected_status="Refinement")["verified"] is True
        with patch.object(cjt, "_jira_rest_get", return_value={"fields": {"status": {"name": "Closed"}}}):
            result = cjt._verify_ticket_state("RHAI-1", expected_status="Refinement")
        assert result["verified"] is False
        assert "status mismatch" in result["unmet"][0]
        with patch.object(cjt, "_jira_rest_get", return_value={"fields": {"status": "Refinement"}}):
            assert cjt._verify_ticket_state("RHAI-1", expected_status="Refinement")["verified"] is False

    @pytest.mark.parametrize(
        "fields",
        [
            {"labels": "conforma", "issuelinks": []},
            {"labels": ["conforma"], "issuelinks": "malformed"},
            {"labels": ["conforma"], "issuelinks": [None, {"inwardIssue": "malformed"}]},
        ],
    )
    def test_verify_ticket_state_rejects_malformed_labels_or_links(self, fields):
        with patch.object(cjt, "_jira_rest_get", return_value={"fields": fields}):
            result = cjt._verify_ticket_state(
                "RHAI-1",
                expected_labels=["conforma"],
                expected_links=["PSX-1"],
            )
        assert result["verified"] is False
        assert result["unmet"]

    def test_verify_ticket_state_checks_expected_components(self):
        fields = {
            "labels": ["conforma"],
            "issuelinks": [],
            "components": [{"name": "AI-Guardrails"}],
        }
        with patch.object(cjt, "_jira_rest_get", return_value={"fields": fields}):
            result = cjt._verify_ticket_state("RHAI-1", expected_components=["AI-Guardrails"])
        assert result["verified"] is True

        fields["components"] = "malformed"
        with patch.object(cjt, "_jira_rest_get", return_value={"fields": fields}):
            result = cjt._verify_ticket_state("RHAI-1", expected_components=["AI-Guardrails"])
        assert result["verified"] is False

        fields["components"] = [{"name": None}]
        with patch.object(cjt, "_jira_rest_get", return_value={"fields": fields}):
            result = cjt._verify_ticket_state("RHAI-1", expected_components=["AI-Guardrails"])
        assert result["verified"] is False

        with patch.object(cjt, "_jira_rest_get", return_value={"fields": {"issuelinks": "malformed"}}):
            assert cjt._verify_link_exists("RHAI-1", "PSX-1") is False

    @pytest.mark.parametrize(
        ("raw_links", "expected"),
        [
            ([], (set(), True)),
            ([{}], (set(), False)),
            ([{"inwardIssue": {"key": None}}], (set(), False)),
            ([{"inwardIssue": {"key": ""}}], (set(), False)),
        ],
    )
    def test_extract_issue_link_keys_fails_closed(self, raw_links, expected):
        assert cjt._extract_issue_link_keys(raw_links) == expected

    def test_normalize_verification_rejects_inconsistent_results(self):
        verification = {"verified": True, "unmet": ["unexpected mismatch"]}
        result = cjt._normalize_verification(verification)
        assert result["verified"] is False
        assert result["unmet"] == ["verification result was malformed"]

    def test_auth_and_rest_get_paths(self, monkeypatch):
        monkeypatch.delenv("JIRA_API_TOKEN", raising=False)
        monkeypatch.delenv("JIRA_EMAIL", raising=False)
        assert cjt._jira_auth() is None
        monkeypatch.setenv("JIRA_API_TOKEN", "token")
        monkeypatch.setenv("JIRA_EMAIL", "user@example.com")
        assert cjt._jira_auth() == ("user@example.com", base64.b64encode(b"user@example.com:token").decode())

        response = MagicMock()
        response.__enter__.return_value = response
        response.read.return_value = b'{"ok": true}'
        with patch("urllib.request.urlopen", return_value=response) as urlopen:
            assert cjt._jira_rest_get("issue/ABC-1", fields="summary") == {"ok": True}
            request = urlopen.call_args.args[0]
            assert "fields=summary" in request.full_url
        with patch("urllib.request.urlopen", side_effect=OSError("network")):
            assert cjt._jira_rest_get("issue/ABC-1") is None
        monkeypatch.delenv("JIRA_API_TOKEN", raising=False)
        monkeypatch.delenv("JIRA_EMAIL", raising=False)
        assert cjt._jira_rest_get("issue/ABC-1") is None

    def test_rest_put_success_http_and_generic_failures(self, monkeypatch):
        monkeypatch.delenv("JIRA_API_TOKEN", raising=False)
        monkeypatch.delenv("JIRA_EMAIL", raising=False)
        assert cjt._jira_rest_put("issue/ABC-1", {})["status"] == 0
        monkeypatch.setenv("JIRA_API_TOKEN", "token")
        monkeypatch.setenv("JIRA_EMAIL", "user@example.com")
        for status, expected in ((200, True), (204, True), (500, False)):
            response = MagicMock(status=status)
            response.__enter__.return_value = response
            with patch("urllib.request.urlopen", return_value=response):
                assert cjt._jira_rest_put("issue/ABC-1", {})["ok"] is expected
        error = urllib.error.HTTPError("url", 400, "bad", {}, MagicMock(read=MagicMock(return_value=b"oops")))
        with patch("urllib.request.urlopen", side_effect=error):
            result = cjt._jira_rest_put("issue/ABC-1", {})
        assert result == {"ok": False, "status": 400, "error": "oops"}
        error = urllib.error.HTTPError("url", 401, "bad", {}, MagicMock(read=MagicMock(side_effect=OSError())))
        with patch("urllib.request.urlopen", side_effect=error):
            assert cjt._jira_rest_put("issue/ABC-1", {})["error"] == ""
        with patch("urllib.request.urlopen", side_effect=RuntimeError("boom")):
            assert cjt._jira_rest_put("issue/ABC-1", {})["error"] == "boom"

    def test_verify_ticket_state_success_and_mismatches(self):
        data = {
            "fields": {
                "summary": "contains expected",
                "labels": ["one"],
                "issuelinks": [{"inwardIssue": {"key": "ABC-1"}}, {"outwardIssue": {"key": "XYZ-2"}}],
                "description": {"content": [1, 2]},
                "customfield_10938": {"displayName": "Alice"},
            }
        }
        with patch.object(cjt, "_jira_rest_get", return_value=data):
            result = cjt._verify_ticket_state("ABC-2", "expected", ["one"], ["ABC-1", "XYZ-2"], 2, True)
        assert result["verified"] is True
        assert len(result["checks"]) == 5

        with patch.object(cjt, "_jira_rest_get", return_value=None):
            assert cjt._verify_ticket_state("ABC-2")["verified"] is False
        mismatch = {
            "fields": {
                "summary": "wrong",
                "labels": [],
                "issuelinks": [],
                "description": "bad",
                "customfield_10938": "",
            }
        }
        with patch.object(cjt, "_jira_rest_get", return_value=mismatch):
            result = cjt._verify_ticket_state("ABC-2", "expected", ["one"], ["XYZ-2"], 2, True)
        assert result["verified"] is False
        assert len(result["unmet"]) == 5

    def test_template_fetch_and_field_setters(self):
        with patch.object(cjt.jira_ops, "get_issue", return_value={"description": "text"}):
            assert cjt.fetch_template_description() == "text"
        with patch.object(cjt.jira_ops, "get_issue", return_value={"description": {"a": 1}}):
            assert cjt.fetch_template_description() == '{"a": 1}'
        with patch.object(cjt.jira_ops, "get_issue", return_value={"description": ""}):
            assert cjt.fetch_template_description() == ""
        with patch.object(cjt.jira_ops, "get_issue", return_value={"error": "nope"}), pytest.raises(SystemExit):
            cjt.fetch_template_description()

        with (
            patch.object(
                cjt.jira_ops, "search_user", return_value={"found": True, "account_id": "a1", "display_name": "Alice"}
            ),
            patch.object(cjt, "_jira_rest_put", return_value={"ok": True, "error": ""}),
        ):
            assert cjt._set_authorized_party_field("ABC-1", "Alice")["account_id"] == "a1"
        with (
            patch.object(cjt.jira_ops, "search_user", return_value={"found": False}),
            patch.dict("os.environ", {}, clear=True),
        ):
            assert cjt._set_authorized_party_field("ABC-1", "Nobody")["error"] == "JIRA auth not configured"
        with (
            patch.object(cjt.jira_ops, "search_user", side_effect=RuntimeError("bad")),
            patch.dict("os.environ", {"JIRA_EMAIL": "e", "JIRA_API_TOKEN": "t"}),
            patch("urllib.request.urlopen", side_effect=OSError("down")),
        ):
            assert "user search failed" in cjt._set_authorized_party_field("ABC-1", "Alice")["error"]
        response = MagicMock()
        response.__enter__.return_value = response
        response.read.return_value = json.dumps([{"displayName": "Alice", "accountId": "a1"}]).encode()
        with (
            patch.object(cjt.jira_ops, "search_user", return_value={"found": False}),
            patch.dict("os.environ", {"JIRA_EMAIL": "e", "JIRA_API_TOKEN": "t"}),
            patch("urllib.request.urlopen", return_value=response),
            patch.object(cjt, "_jira_rest_put", return_value={"ok": True, "error": ""}),
        ):
            assert cjt._set_authorized_party_field("ABC-1", "Alice")["account_id"] == "a1"
        with (
            patch.object(cjt.jira_ops, "search_user", return_value={"found": False}),
            patch.dict("os.environ", {"JIRA_EMAIL": "e", "JIRA_API_TOKEN": "t"}),
        ):
            response.read.return_value = b"[]"
            with patch("urllib.request.urlopen", return_value=response):
                assert "not found" in cjt._set_authorized_party_field("ABC-1", "Alice")["error"]
        response.read.return_value = json.dumps([{"displayName": "Bob", "accountId": "b1"}]).encode()
        with (
            patch.object(cjt.jira_ops, "search_user", return_value={"found": False}),
            patch.dict("os.environ", {"JIRA_EMAIL": "e", "JIRA_API_TOKEN": "t"}),
            patch("urllib.request.urlopen", return_value=response),
        ):
            assert "not found" in cjt._set_authorized_party_field("ABC-1", "Alice")["error"]

        with patch.object(cjt.jira_ops, "search_user", return_value={"found": False}):
            assert cjt._set_assignee("ABC-1", "Nobody")["ok"] is False
        with (
            patch.object(
                cjt.jira_ops, "search_user", return_value={"found": True, "account_id": "a1", "display_name": "Alice"}
            ),
            patch.object(cjt, "_jira_rest_put", return_value={"ok": True, "error": ""}),
        ):
            assert cjt._set_assignee("ABC-1", "Alice")["ok"] is True
        for put_result in ({"ok": False, "error": "bad"}, {}, None):
            with patch.object(cjt, "_jira_rest_put", return_value=put_result):
                assert cjt._set_jira_components("ABC-1", ["Comp"])["ok"] is False
        with patch.object(cjt, "_jira_rest_put", return_value={"ok": True, "error": ""}):
            assert cjt._set_jira_components("ABC-1", ["Comp"])["ok"] is True

    def test_catalog_labels_links_and_extractors(self):
        fake_catalog = MagicMock()
        fake_catalog.load_catalog.return_value = object()
        fake_catalog.resolve_jira_components.return_value = {"b": "Z", "a": None, "c": "Z"}
        with patch.dict("sys.modules", {"component_catalog_ops": fake_catalog}):
            assert cjt._resolve_jira_components_from_catalog(["a", "b"]) == (["Z"], ["a"])
        assert cjt._extract_ticket_key("made RHOAIENG-123", "RHOAIENG") == "RHOAIENG-123"
        assert cjt._extract_ticket_key("nothing", "RHOAIENG") is None
        assert cjt._extract_key_from_url("https://x/browse/PSX-9") == "PSX-9"
        assert cjt._extract_key_from_url("bad") is None
        assert cjt._resolve_link_target("PSX", "https://x/RHOAIENG-1", None) == "RHOAIENG-1"
        assert cjt._resolve_link_target("RHAI", None, "https://x/PSX-1") == "PSX-1"
        assert cjt._resolve_link_target("OCPEXCEPT", None, None) is None
        with patch.object(cjt.jira_ops, "link_issues", return_value={"ok": True}):
            assert cjt._link_tickets("A-1", "B-1") is True
        with patch.object(cjt.jira_ops, "link_issues", return_value={"ok": False, "error": "already exists"}):
            assert cjt._link_tickets("A-1", "B-1") is True
        with patch.object(cjt.jira_ops, "link_issues", return_value={"ok": False, "error": "bad"}):
            assert cjt._link_tickets("A-1", "B-1") is False
        with patch.object(cjt.jira_ops, "link_issues", return_value=None):
            assert cjt._link_tickets("A-1", "B-1") is False

    def test_catalog_resolution_and_link_deletion_branches(self):
        fake_catalog = MagicMock()
        fake_catalog.load_catalog.return_value = object()
        fake_catalog.resolve_jira_components.return_value = {"a": None, "b": "B"}
        with patch.dict("sys.modules", {"component_catalog_ops": fake_catalog}):
            assert cjt._resolve_jira_components_from_catalog(["a", "b"]) == (["B"], ["a"])

        links = [
            SimpleNamespace(inwardIssue=None, outwardIssue=SimpleNamespace(key="OTHER-1"), type=None, id=1),
            SimpleNamespace(
                inwardIssue=None, outwardIssue=SimpleNamespace(key="B-1"), type=SimpleNamespace(name="Blocks"), id=2
            ),
        ]
        client = MagicMock()
        client.issue.return_value = SimpleNamespace(fields=SimpleNamespace(issuelinks=links))
        with (
            patch.object(cjt.jira_ops, "get_issue", return_value={}),
            patch.object(cjt.jira_ops, "get_client", return_value=client),
            patch.object(cjt.jira_ops, "delete_issue_link", return_value={"ok": True}),
        ):
            assert cjt._delete_link("A-1", "B-1", link_type="Related") is False
            assert cjt._delete_link("A-1", "B-1", link_type="Blocks") is True
            assert cjt._delete_link("A-1", "MISSING") is False

    def test_label_and_link_mutations(self):
        with patch.object(cjt, "_jira_rest_get", return_value=None):
            assert cjt._set_labels_rest("A-1", ["x"])["ok"] is False
        with (
            patch.object(cjt, "_jira_rest_get", return_value={"fields": {"labels": ["x"]}}),
            patch.object(cjt, "_jira_rest_put", return_value={"ok": True, "error": ""}),
        ):
            assert cjt._set_labels_rest("A-1", ["y"])["labels_set"]
        with patch.object(cjt, "_jira_rest_get", return_value={"fields": {"labels": ["x"]}}):
            assert cjt._enforce_labels("A-1", ["x"])["already_present"] is True
        with patch.object(cjt, "_jira_rest_get", return_value={"fields": {"labels": "bad"}}):
            result = cjt._enforce_labels("A-1", ["x"])
        assert result["ok"] is False
        assert "malformed" in result["error"]
        with (
            patch.object(cjt, "_jira_rest_get", return_value=None),
            patch.object(cjt, "_jira_rest_put", return_value={"ok": True}),
        ):
            result = cjt._enforce_labels("A-1", ["x"])
        assert result["ok"] is False
        assert "cannot read" in result["error"]
        with (
            patch.object(cjt, "_jira_rest_get", return_value={"fields": {"labels": []}}),
            patch.object(cjt, "_jira_rest_put", return_value={"ok": False}),
            patch.object(cjt.jira_ops, "update_issue", return_value={"error": "fallback"}),
        ):
            assert cjt._enforce_labels("A-1", ["x"])["ok"] is False

        with (
            patch.object(
                cjt,
                "_jira_rest_get",
                side_effect=[
                    {"fields": {"labels": ["existing"]}},
                    {"fields": {"labels": ["existing", cjt.CONFORMA_LABEL]}},
                ],
            ),
            patch.object(cjt, "_jira_rest_put", return_value={"ok": True, "error": ""}) as put,
        ):
            result = cjt._enforce_labels("A-1", [cjt.CONFORMA_LABEL])
        assert result["ok"] is True
        assert result["labels_verified"] is True
        assert set(put.call_args.args[1]["fields"]["labels"]) == {"existing", cjt.CONFORMA_LABEL}
        with (
            patch.object(
                cjt,
                "_jira_rest_get",
                side_effect=[
                    {"fields": {"labels": ["existing"]}},
                    {"fields": {"labels": ["existing"]}},
                ],
            ),
            patch.object(cjt, "_jira_rest_put", return_value={"ok": True}),
        ):
            result = cjt._enforce_labels("A-1", [cjt.CONFORMA_LABEL])
        assert result["ok"] is False
        assert "could not be verified" in result["error"]
        with (
            patch.object(
                cjt,
                "_jira_rest_get",
                side_effect=[
                    {"fields": {"labels": []}},
                    {"fields": {"labels": [cjt.CONFORMA_LABEL]}},
                ],
            ),
            patch.object(cjt, "_jira_rest_put", return_value={"ok": False}),
            patch.object(cjt.jira_ops, "update_issue", return_value={}),
        ):
            result = cjt._enforce_labels("A-1", [cjt.CONFORMA_LABEL])
        assert result["ok"] is True
        assert result["method"] == "jira_ops_fallback"
        with patch.object(cjt, "_jira_rest_get", return_value=None):
            assert cjt._verify_link_exists("A-1", "B-1") is False
        with patch.object(
            cjt, "_jira_rest_get", return_value={"fields": {"issuelinks": [{"inwardIssue": {"key": "B-1"}}]}}
        ):
            assert cjt._verify_link_exists("A-1", "B-1") is True
        with patch.object(cjt, "_jira_rest_get", return_value={"fields": {"issuelinks": []}}):
            assert cjt._verify_link_exists("A-1", "B-1") is False
        with patch.object(
            cjt, "_jira_rest_get", return_value={"fields": {"issuelinks": [{"inwardIssue": {"key": "OTHER-1"}}]}}
        ):
            assert cjt._verify_link_exists("A-1", "B-1") is False

        with patch.object(cjt.jira_ops, "get_issue", return_value={"error": "bad"}):
            assert cjt._delete_link("A-1", "B-1") is False
        link = SimpleNamespace(
            inwardIssue=SimpleNamespace(key="B-1"), outwardIssue=None, type=SimpleNamespace(name="Related"), id=4
        )
        client = MagicMock()
        client.issue.return_value = SimpleNamespace(fields=SimpleNamespace(issuelinks=[link]))
        with (
            patch.object(cjt.jira_ops, "get_issue", return_value={}),
            patch.object(cjt.jira_ops, "get_client", return_value=client),
            patch.object(cjt.jira_ops, "delete_issue_link", return_value={"ok": True}),
        ):
            assert cjt._delete_link("A-1", "B-1") is True
        with (
            patch.object(cjt.jira_ops, "get_issue", return_value={}),
            patch.object(cjt.jira_ops, "get_client", side_effect=RuntimeError()),
        ):
            assert cjt._delete_link("A-1", "B-1") is False


class TestTicketWorkflows:
    @pytest.mark.parametrize("project", ["PSX", "OCPEXCEPT"])
    @pytest.mark.parametrize("status", ["Closed", "Done", "Canceled", "Cancelled"])
    def test_psx_and_ocpexcept_terminal_statuses_never_transition(self, project, status):
        fields = {
            "project": {"key": project},
            "labels": [
                cjt.CONFORMA_LABEL,
                cjt.PROVENANCE_LABEL,
                cjt.VIOLATION_LABEL,
                "Exception - hermetic_task.hermetic:odh-mlflow-v3-3",
            ],
            "issuelinks": [],
            "description": {"content": list(range(15))},
            "components": [],
            "customfield_10938": None,
            "status": {"name": status},
        }
        with (
            patch.object(cjt, "_jira_rest_get", return_value={"fields": fields}),
            patch.object(cjt.jira_ops, "transition_issue", return_value={"ok": True}) as transition,
            patch.object(cjt, "_set_jira_components", return_value={"ok": True}),
            patch.object(cjt, "_verify_ticket_state", return_value={"verified": True, "unmet": []}),
        ):
            result = cjt.reconcile_ticket(**_ticket_kwargs(project, ticket_key=f"{project}-1"))
        assert result["status"] == "reconciled"
        transition.assert_not_called()
        assert not any(operation.get("action") == "reopen" for operation in result["operations"])

    @pytest.mark.parametrize("status", ["Closed", "Done", "Canceled", "Cancelled"])
    def test_all_rhai_terminal_statuses_transition_to_refinement(self, status):
        fields = {
            "project": {"key": "RHAI"},
            "labels": [
                cjt.CONFORMA_LABEL,
                cjt.PROVENANCE_LABEL,
                cjt.VIOLATION_LABEL,
                "Exception - hermetic_task.hermetic:odh-mlflow-v3-3",
            ],
            "issuelinks": [],
            "description": {},
            "components": [],
            "customfield_10938": None,
            "status": {"name": status},
        }
        with (
            patch.object(cjt, "_jira_rest_get", return_value={"fields": fields}),
            patch.object(cjt.jira_ops, "transition_issue", return_value={"ok": True}) as transition,
            patch.object(cjt, "_set_jira_components", return_value={"ok": True}),
            patch.object(cjt, "_verify_ticket_state", return_value={"verified": True, "unmet": []}),
        ):
            result = cjt.reconcile_ticket(**_ticket_kwargs("RHAI", ticket_key="RHAI-1", jira_components=["Comp"]))
        assert result["status"] == "reconciled"
        transition.assert_called_once_with("RHAI-1", cjt.REFINEMENT_STATUS)

    def test_project_mismatch_fails_before_any_reconciliation_write(self):
        fields = {
            "project": {"key": "PSX"},
            "labels": [],
            "issuelinks": [],
            "description": {},
            "components": [],
            "customfield_10938": None,
            "status": {"name": "Closed"},
        }
        with (
            patch.object(cjt, "_jira_rest_get", return_value={"fields": fields}),
            patch.object(cjt, "_enforce_labels") as enforce,
            patch.object(cjt, "_link_tickets") as link,
            patch.object(cjt, "_fill_psx_template") as fill,
            patch.object(cjt, "_set_jira_components") as components,
            patch.object(cjt.jira_ops, "transition_issue") as transition,
        ):
            result = cjt.reconcile_ticket(**_ticket_kwargs("RHAI", ticket_key="RHAI-1"))
        assert result["status"] == "failed"
        assert "mismatch" in result["error"]
        enforce.assert_not_called()
        link.assert_not_called()
        fill.assert_not_called()
        components.assert_not_called()
        transition.assert_not_called()

    def test_failed_label_repair_blocks_rhai_transition(self):
        fields = {
            "project": {"key": "RHAI"},
            "labels": [cjt.PROVENANCE_LABEL, cjt.VIOLATION_LABEL],
            "issuelinks": [],
            "description": {},
            "components": [],
            "customfield_10938": None,
            "status": {"name": "Closed"},
        }
        with (
            patch.object(cjt, "_jira_rest_get", return_value={"fields": fields}),
            patch.object(cjt, "_enforce_labels", return_value={"ok": False, "error": "label write failed"}),
            patch.object(cjt.jira_ops, "transition_issue") as transition,
            patch.object(cjt, "_verify_ticket_state", return_value={"verified": True, "unmet": []}),
        ):
            result = cjt.reconcile_ticket(**_ticket_kwargs("RHAI", ticket_key="RHAI-1", jira_components=["Comp"]))
        assert result["status"] == "partial"
        transition.assert_not_called()
        assert result["operations"][-1]["action"] == "reopen"
        assert result["operations"][-1]["ok"] is False

    def test_malformed_label_repair_blocks_rhai_transition(self):
        fields = {
            "project": {"key": "RHAI"},
            "labels": [cjt.PROVENANCE_LABEL, cjt.VIOLATION_LABEL],
            "issuelinks": [],
            "description": {},
            "components": [{"name": "Comp"}],
            "customfield_10938": None,
            "status": {"name": "Closed"},
        }
        with (
            patch.object(cjt, "_jira_rest_get", return_value={"fields": fields}),
            patch.object(cjt, "_enforce_labels", return_value=None),
            patch.object(cjt, "_set_jira_components", return_value={"ok": True}),
            patch.object(cjt.jira_ops, "transition_issue") as transition,
            patch.object(cjt, "_verify_ticket_state", return_value={"verified": True, "unmet": []}),
        ):
            result = cjt.reconcile_ticket(**_ticket_kwargs("RHAI", ticket_key="RHAI-1", jira_components=["Comp"]))
        assert result["status"] == "partial"
        transition.assert_not_called()

    def test_successful_label_gate_precedes_rhai_transition(self):
        fields = {
            "project": {"key": "RHAI"},
            "labels": [cjt.PROVENANCE_LABEL, cjt.VIOLATION_LABEL, "Exception - hermetic_task.hermetic:odh-mlflow-v3-3"],
            "issuelinks": [],
            "description": {},
            "components": [],
            "customfield_10938": None,
            "status": {"name": "Closed"},
        }
        events = []

        def enforce(*args, **kwargs):
            events.append("labels")
            return {"ok": True}

        def transition(*args, **kwargs):
            events.append("transition")
            return {"ok": True}

        with (
            patch.object(cjt, "_jira_rest_get", return_value={"fields": fields}),
            patch.object(cjt, "_enforce_labels", side_effect=enforce),
            patch.object(cjt.jira_ops, "transition_issue", side_effect=transition),
            patch.object(cjt, "_set_jira_components", return_value={"ok": True}),
            patch.object(cjt, "_verify_ticket_state", return_value={"verified": True, "unmet": []}),
        ):
            result = cjt.reconcile_ticket(**_ticket_kwargs("RHAI", ticket_key="RHAI-1", jira_components=["Comp"]))
        assert result["status"] == "reconciled"
        assert events == ["labels", "transition"]

    @pytest.mark.parametrize("status", [None, {}, "Closed", {"name": None}, {"name": "  "}])
    def test_malformed_reconciliation_status_fails_before_any_write(self, status):
        fields = {
            "project": {"key": "RHAI"},
            "labels": [
                cjt.CONFORMA_LABEL,
                cjt.PROVENANCE_LABEL,
                cjt.VIOLATION_LABEL,
                "Exception - hermetic_task.hermetic:odh-mlflow-v3-3",
            ],
            "issuelinks": [],
            "description": {},
            "components": [],
            "customfield_10938": None,
            "status": status,
        }
        with (
            patch.object(cjt, "_jira_rest_get", return_value={"fields": fields}),
            patch.object(cjt, "_enforce_labels") as enforce,
            patch.object(cjt, "_link_tickets") as link,
            patch.object(cjt, "_set_jira_components") as components,
            patch.object(cjt.jira_ops, "transition_issue") as transition,
        ):
            result = cjt.reconcile_ticket(**_ticket_kwargs("RHAI", ticket_key="RHAI-1"))
        assert result["status"] == "failed"
        assert "status" in result["error"]
        enforce.assert_not_called()
        link.assert_not_called()
        components.assert_not_called()
        transition.assert_not_called()

    def test_malformed_reconciliation_labels_fail_before_any_write(self):
        fields = {
            "project": {"key": "PSX"},
            "labels": "bad",
            "issuelinks": [],
            "description": {"content": list(range(15))},
            "components": [],
            "customfield_10938": None,
            "status": {"name": "Open"},
        }
        with (
            patch.object(cjt, "_jira_rest_get", return_value={"fields": fields}),
            patch.object(cjt, "_enforce_labels") as enforce,
            patch.object(cjt, "_link_tickets") as link,
            patch.object(cjt, "_fill_psx_template") as fill,
        ):
            result = cjt.reconcile_ticket(**_ticket_kwargs("PSX", ticket_key="PSX-1"))
        assert result["status"] == "failed"
        assert "labels" in result["error"]
        enforce.assert_not_called()
        link.assert_not_called()
        fill.assert_not_called()

    def test_malformed_reconciliation_label_entry_fails_before_any_write(self):
        fields = {
            "project": {"key": "RHAI"},
            "labels": [cjt.CONFORMA_LABEL, {"malformed": True}],
            "issuelinks": [],
            "description": {},
            "components": [{"name": "Comp"}],
            "customfield_10938": None,
            "status": {"name": "Closed"},
        }
        with (
            patch.object(cjt, "_jira_rest_get", return_value={"fields": fields}),
            patch.object(cjt, "_enforce_labels") as enforce,
            patch.object(cjt, "_link_tickets") as link,
            patch.object(cjt, "_set_jira_components") as components,
            patch.object(cjt.jira_ops, "transition_issue") as transition,
        ):
            result = cjt.reconcile_ticket(**_ticket_kwargs("RHAI", ticket_key="RHAI-1"))
        assert result["status"] == "failed"
        assert "labels" in result["error"]
        enforce.assert_not_called()
        link.assert_not_called()
        components.assert_not_called()
        transition.assert_not_called()

    @pytest.mark.parametrize("issuelinks", [None, "malformed", [None], [{"inwardIssue": "bad"}]])
    def test_malformed_reconciliation_links_fail_before_any_write(self, issuelinks):
        fields = {
            "project": {"key": "PSX"},
            "labels": [
                cjt.CONFORMA_LABEL,
                cjt.PROVENANCE_LABEL,
                cjt.VIOLATION_LABEL,
                "Exception - hermetic_task.hermetic:odh-mlflow-v3-3",
            ],
            "issuelinks": issuelinks,
            "description": {"content": list(range(15))},
            "components": [],
            "customfield_10938": None,
            "status": {"name": "Open"},
        }
        with (
            patch.object(cjt, "_jira_rest_get", return_value={"fields": fields}),
            patch.object(cjt, "_enforce_labels") as enforce,
            patch.object(cjt, "_link_tickets") as link,
            patch.object(cjt, "_fill_psx_template") as fill,
        ):
            result = cjt.reconcile_ticket(
                **_ticket_kwargs("PSX", ticket_key="PSX-1", rhoaieng_url="https://x/browse/RHOAIENG-1")
            )
        assert result["status"] == "failed"
        assert "links" in result["error"]
        enforce.assert_not_called()
        link.assert_not_called()
        fill.assert_not_called()

    def test_malformed_rhai_components_fail_before_any_write(self):
        fields = {
            "project": {"key": "RHAI"},
            "labels": [
                cjt.CONFORMA_LABEL,
                cjt.PROVENANCE_LABEL,
                cjt.VIOLATION_LABEL,
                "Exception - hermetic_task.hermetic:odh-mlflow-v3-3",
            ],
            "issuelinks": [],
            "description": {},
            "components": "malformed",
            "customfield_10938": None,
            "status": {"name": "Open"},
        }
        with (
            patch.object(cjt, "_jira_rest_get", return_value={"fields": fields}),
            patch.object(cjt, "_set_jira_components") as components,
        ):
            result = cjt.reconcile_ticket(**_ticket_kwargs("RHAI", ticket_key="RHAI-1", jira_components=["Comp"]))
        assert result["status"] == "failed"
        assert "components" in result["error"]
        components.assert_not_called()

    @pytest.mark.parametrize("verification", [None, {}, {"verified": False}])
    def test_create_ticket_reports_final_verification_failure(self, verification):
        apply = {"operations": [], "verification": verification}
        with (
            patch.object(cjt.jira_ops, "create_issue", return_value={"key": "PSX-1", "url": "url"}),
            patch.object(cjt, "_apply_and_verify", return_value=apply),
            patch.object(cjt, "_add_jira_watchers", return_value={"tickets": [None]}),
        ):
            result = cjt.create_ticket(**_ticket_kwargs("PSX"))
        assert result["status"] == "failed"
        assert result["ticket_key"] == "PSX-1"

    @pytest.mark.parametrize("create_result", [None, {}, {"url": "url"}, {"key": ""}])
    def test_create_ticket_rejects_malformed_creation_result(self, create_result):
        with patch.object(cjt.jira_ops, "create_issue", return_value=create_result):
            result = cjt.create_ticket(**_ticket_kwargs("PSX"))
        assert result["status"] == "failed"
        assert result["ticket_key"] is None
        assert "create result" in result["error"]

    def test_create_ticket_rejects_malformed_apply_result(self):
        with (
            patch.object(cjt.jira_ops, "create_issue", return_value={"key": "PSX-1", "url": "url"}),
            patch.object(cjt, "_apply_and_verify", return_value=None),
            patch.object(cjt, "_verify_ticket_state", return_value={"verified": True, "unmet": []}),
            patch.object(cjt, "_add_jira_watchers", return_value={"tickets": [{"status": "updated"}]}),
        ):
            result = cjt.create_ticket(**_ticket_kwargs("PSX"))
        assert result["status"] == "failed"

    def test_create_ticket_rejects_malformed_watcher_result(self):
        apply = {"operations": [], "verification": {"verified": True, "unmet": []}}
        with (
            patch.object(cjt.jira_ops, "create_issue", return_value={"key": "PSX-1", "url": "url"}),
            patch.object(cjt, "_apply_and_verify", return_value=apply),
            patch.object(cjt, "_verify_ticket_state", return_value={"verified": True, "unmet": []}),
            patch.object(cjt, "_add_jira_watchers", return_value={"tickets": ["malformed"]}),
        ):
            result = cjt.create_ticket(**_ticket_kwargs("PSX"))
        assert result["status"] == "failed"

    def test_supported_projects_exclude_legacy_rhoaieng_and_include_conforma_label(self):
        assert cjt.VALID_PROJECTS == ("RHAI", "PSX", "OCPEXCEPT")
        assert cjt.create_ticket(**_ticket_kwargs("RHOAIENG", jira_components=["Comp"]))["status"] == "failed"

        with patch.object(cjt, "fetch_template_description", return_value="template"):
            for project in cjt.VALID_PROJECTS:
                result = cjt.create_ticket(**_ticket_kwargs(project, dry_run=True, jira_components=["Comp"]))
                assert cjt.CONFORMA_LABEL in result["issue_json"]["additionalAttributes"]["labels"]

    def test_create_ticket_rejects_assignee_for_engineering_triage(self):
        result = cjt.create_ticket(**_ticket_kwargs("RHAI", assignee="Alice"))
        assert result["status"] == "failed"
        assert "must remain unassigned" in result["error"]

    def test_create_ticket_builds_all_rhoaieng_purposes(self):
        builders = {
            "_build_rhoaieng_violation_report_description": {"version": 1},
            "_build_rhoaieng_remediation_description": {"version": 1},
            "_build_rhoaieng_description": {"version": 1},
        }
        for purpose, builder_name in (
            ("violation_report", "_build_rhoaieng_violation_report_description"),
            ("remediation", "_build_rhoaieng_remediation_description"),
            ("approval", "_build_rhoaieng_description"),
        ):
            with (
                patch.object(cjt, "fetch_template_description", return_value="template"),
                patch.object(cjt, builder_name, return_value=builders[builder_name]),
            ):
                result = cjt.create_ticket(
                    **_ticket_kwargs(
                        "RHAI",
                        purpose=purpose,
                        dry_run=True,
                        jira_components=["Comp"],
                        fix_target_version="rhoai-3.4",
                        violation_jira_url="https://x/RHOAIENG-1",
                    )
                )
            assert result["status"] == "dry_run"
            assert result["issue_json"]["type"] in ("Bug", "Task")

    def test_create_ticket_covers_long_summaries_and_fix_versions(self):
        with patch.object(cjt, "fetch_template_description", return_value="template"):
            for purpose in ("violation_report", "remediation"):
                result = cjt.create_ticket(
                    **_ticket_kwargs(
                        "RHAI",
                        components=["a", "b", "c", "d"],
                        purpose=purpose,
                        dry_run=True,
                        jira_components=["Comp"],
                        fix_target_version="rhoai-3.4",
                    )
                )
                assert result["issue_json"]["additionalAttributes"]["fixVersions"] == ["rhoai-3.4"]
            for purpose in ("violation_report", "remediation"):
                result = cjt.create_ticket(
                    **_ticket_kwargs(
                        "RHAI",
                        purpose=purpose,
                        dry_run=True,
                        jira_components=["Comp"],
                    )
                )
                assert "fixVersions" not in result["issue_json"]["additionalAttributes"]

    def test_create_ticket_keeps_watcher_boundary_mocked_for_empty_and_missing_results(self):
        apply = {
            "operations": [],
            "verification": None,
            "linked_to": [],
            "description_filled": False,
            "authorized_party_set": False,
        }
        with (
            patch.object(cjt, "fetch_template_description", return_value="template"),
            patch.object(cjt.jira_ops, "create_issue", return_value={"key": "RHOAIENG-1", "url": "url"}),
            patch.object(cjt, "_apply_and_verify", return_value=apply),
            patch.object(cjt, "_add_jira_watchers", return_value={"tickets": [None]}) as watchers,
        ):
            result = cjt.create_ticket(**_ticket_kwargs("RHAI", jira_components=["Comp"]))
        assert result["watchers"] is None
        watchers.assert_not_called()

        with (
            patch.object(cjt, "fetch_template_description", return_value="template"),
            patch.object(cjt.jira_ops, "create_issue", return_value={"key": "PSX-1", "url": "url"}),
            patch.object(cjt, "_apply_and_verify", return_value=apply),
            patch.object(cjt, "_add_jira_watchers", return_value={"tickets": [None]}) as watchers,
        ):
            result = cjt.create_ticket(**_ticket_kwargs("PSX"))
        assert result["watchers"] is None
        watchers.assert_called_once()

    def test_create_ticket_handles_catalog_unmapped_and_post_creation_options(self):
        with patch.object(cjt, "_resolve_jira_components_from_catalog", return_value=([], ["missing"])):
            result = cjt.create_ticket(**_ticket_kwargs("RHAI"))
        assert result["status"] == "failed"
        assert result["jira_components_unmapped"] == ["missing"]

        apply = {
            "operations": [],
            "verification": None,
            "linked_to": [],
            "description_filled": False,
            "authorized_party_set": False,
        }
        with (
            patch.object(cjt, "fetch_template_description", return_value="template"),
            patch.object(cjt.jira_ops, "create_issue", return_value={"key": "RHOAIENG-1", "url": "url"}),
            patch.object(cjt, "_apply_and_verify", return_value=apply),
            patch.object(cjt, "_set_assignee", return_value={"action": "assignee"}),
            patch.object(cjt, "_set_jira_components", return_value={"action": "components"}),
            patch.object(cjt, "_add_jira_watchers", return_value={"tickets": [{"ok": True}]}),
        ):
            result = cjt.create_ticket(
                **_ticket_kwargs(
                    "RHAI",
                    watcher_names=["Alice", "Alice"],
                    jira_components=["Comp"],
                )
            )
        assert result["status"] == "failed"
        assert "final verification" in result["error"]
        assert result["watchers"] == {"ok": True}

    def test_apply_and_verify_retries_without_sleep(self):
        unmet = {"verified": False, "unmet": ["labels missing: ['x']", "links missing: ['A-1']"]}
        with (
            patch.object(cjt, "_enforce_labels", return_value={"ok": True}),
            patch.object(cjt, "_verify_ticket_state", side_effect=[unmet, unmet, {"verified": True, "unmet": []}]),
            patch.object(cjt, "_verify_link_exists", return_value=False),
            patch.object(cjt, "_link_tickets", return_value=False),
            patch("time.sleep"),
        ):
            result = cjt._apply_and_verify(
                "PSX-1", "PSX", "summary", ["label"], "https://x/RHOAIENG-1", None, None, "rule", ["comp"], "v", "until"
            )
        assert result["verification"]["verified"] is True
        assert any(op.get("action") == "link_retry" for op in result["operations"])

    @pytest.mark.parametrize("malformed", [None, {"verified": True, "unmet": [1]}])
    def test_apply_and_verify_fails_closed_on_malformed_verification(self, malformed):
        with (
            patch.object(cjt, "_enforce_labels", return_value={"ok": True}),
            patch.object(cjt, "_verify_ticket_state", return_value=malformed),
            patch("time.sleep"),
        ):
            result = cjt._apply_and_verify("PSX-1", "PSX", "s", ["l"], None, None, None, "rule", ["comp"], "v", "until")
        assert result["verification"]["verified"] is False
        assert result["verification"]["unmet"] == ["verification result was malformed"]

    def test_create_ticket_dry_run_paths_and_failures(self):
        assert cjt.create_ticket(**_ticket_kwargs("INVALID"))["status"] == "failed"
        with patch.object(cjt, "_resolve_jira_components_from_catalog", side_effect=RuntimeError("missing")):
            result = cjt.create_ticket(**_ticket_kwargs("RHAI"))
        assert result["status"] == "failed"
        with patch.object(cjt, "_resolve_jira_components_from_catalog", return_value=([], ["component"])):
            assert cjt.create_ticket(**_ticket_kwargs("RHAI"))["status"] == "failed"
        with patch.object(cjt, "fetch_template_description", return_value="template"):
            for project in ("RHAI", "PSX", "OCPEXCEPT"):
                result = cjt.create_ticket(
                    **_ticket_kwargs(project, dry_run=True, jira_components=["Comp"], summary_context="ctx")
                )
                assert result["status"] == "dry_run"
        result = cjt.create_ticket(
            **_ticket_kwargs(
                "RHAI",
                purpose="remediation",
                dry_run=True,
                jira_components=["Comp"],
                fix_target_version="rhoai-3.4",
                violation_jira_url="https://x/RHOAIENG-1",
            )
        )
        assert result["issue_json"]["type"] == "Bug"
        with patch.object(cjt, "fetch_template_description", return_value="template"):
            result = cjt.create_ticket(**_ticket_kwargs("RHAI", jira_components=["Comp"], dry_run=True))
        assert result["issue_json"]["type"] == "Task"

    def test_create_ticket_creation_and_post_actions(self):
        with patch.object(cjt.jira_ops, "create_issue", return_value={"error": "no"}):
            assert cjt.create_ticket(**_ticket_kwargs("PSX"))["status"] == "failed"
        apply = {
            "operations": [],
            "verification": {"verified": True},
            "linked_to": [],
            "description_filled": True,
            "authorized_party_set": True,
        }
        with (
            patch.object(cjt.jira_ops, "create_issue", return_value={"key": "PSX-1", "url": "url"}),
            patch.object(cjt, "_apply_and_verify", return_value=apply),
            patch.object(cjt, "_verify_ticket_state", return_value={"verified": True, "unmet": []}),
            patch.object(cjt, "_set_assignee", return_value={"ok": True}),
            patch.object(cjt, "_set_jira_components", return_value={"ok": True}),
            patch.object(cjt, "_add_jira_watchers", return_value={"tickets": [{"status": "updated"}]}),
        ):
            result = cjt.create_ticket(
                **_ticket_kwargs(
                    "PSX",
                    watcher_names=["Alice"],
                    jira_components=["Comp"],
                    rhoaieng_url="https://x/browse/RHOAIENG-1",
                    link_to="ABC-1",
                )
            )
        assert result["status"] == "created"
        with (
            patch.object(cjt.jira_ops, "create_issue", return_value={"key": None, "url": None}),
            patch.object(cjt, "_apply_and_verify") as apply_mock,
        ):
            result = cjt.create_ticket(**_ticket_kwargs("PSX"))
        assert result["status"] == "failed"
        apply_mock.assert_not_called()

    @pytest.mark.parametrize(
        ("project", "ticket_kwargs", "component_result", "watcher_batch"),
        [
            ("RHAI", {"jira_components": ["Comp"]}, {"ok": False, "error": "component write failed"}, None),
            ("PSX", {"watcher_names": ["Alice"]}, None, {"tickets": [{"ok": False, "error": "watcher failed"}]}),
        ],
    )
    def test_create_ticket_requires_successful_post_creation_mutations(
        self, project, ticket_kwargs, component_result, watcher_batch
    ):
        apply = {"operations": [], "verification": {"verified": True}}
        patches = [
            patch.object(cjt, "fetch_template_description", return_value="template"),
            patch.object(cjt.jira_ops, "create_issue", return_value={"key": f"{project}-1", "url": "url"}),
            patch.object(cjt, "_apply_and_verify", return_value=apply),
            patch.object(cjt, "_verify_ticket_state", return_value={"verified": True, "unmet": []}),
        ]
        if component_result is not None:
            patches.append(patch.object(cjt, "_set_jira_components", return_value=component_result))
        if watcher_batch is not None:
            patches.append(patch.object(cjt, "_add_jira_watchers", return_value=watcher_batch))
        with contextlib.ExitStack() as stack:
            for item in patches:
                stack.enter_context(item)
            result = cjt.create_ticket(**_ticket_kwargs(project, **ticket_kwargs))
        assert result["status"] == "failed"
        assert "final verification" in result["error"]

    def test_apply_verify_and_reconcile_paths(self):
        with (
            patch.object(cjt, "_enforce_labels", return_value={"ok": True}),
            patch.object(cjt, "_verify_ticket_state", return_value={"verified": True, "unmet": []}),
            patch.object(cjt, "_link_tickets"),
            patch.object(cjt, "_fill_psx_template", return_value={"ok": True}),
        ):
            result = cjt._apply_and_verify("PSX-1", "PSX", "s", ["l"], None, None, None, "rule", ["comp"], "v", "until")
        assert result["verification"]["verified"] is True
        verification = {
            "verified": False,
            "unmet": [
                "labels missing: ['x']",
                "links missing: ['A-1']",
                "authorized_party (customfield_10938) not set",
                "description has 0 nodes, expected >= 15",
            ],
        }
        with (
            patch.object(cjt, "_enforce_labels", return_value={"ok": True}),
            patch.object(cjt, "_verify_ticket_state", side_effect=[verification, {"verified": True, "unmet": []}]),
            patch.object(cjt, "_verify_link_exists", return_value=False),
            patch.object(cjt, "_link_tickets", return_value=True),
            patch.object(cjt, "_set_authorized_party_field", return_value={"ok": True}),
            patch.object(cjt, "_fill_psx_template", return_value={"ok": True}),
            patch("time.sleep"),
        ):
            result = cjt._apply_and_verify(
                "PSX-1",
                "PSX",
                "s",
                ["l"],
                "https://x/RHOAIENG-1",
                None,
                "ABC-1",
                "rule",
                ["comp"],
                "v",
                "until",
                authorized_party="Alice",
            )
        assert result["verification"]["verified"] is True

        with patch.object(cjt, "_jira_rest_get", return_value=None):
            assert cjt.reconcile_ticket(**_ticket_kwargs("PSX", ticket_key="PSX-1"))["status"] == "failed"
        fields = {
            "project": {"key": "PSX"},
            "labels": [
                cjt.CONFORMA_LABEL,
                cjt.PROVENANCE_LABEL,
                cjt.VIOLATION_LABEL,
                "Exception - hermetic_task.hermetic:odh-mlflow-v3-3",
            ],
            "issuelinks": [],
            "description": {
                "content": list(range(15)),
            },
            "components": [],
            "customfield_10938": {"displayName": "Alice"},
            "status": {"name": "Open"},
        }
        data = {"fields": fields}
        with (
            patch.object(cjt, "_jira_rest_get", side_effect=[data, data]),
            patch.object(cjt, "_enforce_labels", return_value={"ok": True}),
            patch.object(cjt, "_verify_ticket_state", return_value={"verified": True, "unmet": []}),
        ):
            result = cjt.reconcile_ticket(**_ticket_kwargs("PSX", ticket_key="PSX-1", authorized_party="Alice"))
        assert result["status"] == "reconciled"
        fields = {
            "project": {"key": "PSX"},
            "labels": [],
            "issuelinks": [],
            "description": {},
            "components": [],
            "customfield_10938": None,
            "status": {"name": "Open"},
        }
        with (
            patch.object(cjt, "_jira_rest_get", side_effect=[{"fields": fields}, {"fields": fields}]),
            patch.object(cjt, "_enforce_labels", return_value={"ok": True}),
            patch.object(cjt, "_link_tickets", return_value=True),
            patch.object(cjt, "_fill_psx_template", return_value={"ok": True}),
            patch.object(cjt, "_set_authorized_party_field", return_value={"ok": True}),
            patch.object(cjt, "_verify_ticket_state", return_value={"verified": False, "unmet": []}),
        ):
            result = cjt.reconcile_ticket(
                **_ticket_kwargs(
                    "PSX",
                    ticket_key="PSX-1",
                    rhoaieng_url="https://x/RHOAIENG-1",
                    link_to="ABC-1",
                    authorized_party="Alice",
                )
            )
        assert result["status"] == "partial"

    def test_apply_verify_and_reconcile_non_psx_and_catalog_paths(self):
        verification = {"verified": False, "unmet": ["description has 0 nodes, expected >= 15"]}
        with (
            patch.object(cjt, "_enforce_labels", return_value={"ok": True}),
            patch.object(cjt, "_link_tickets", return_value=False),
            patch.object(
                cjt,
                "_verify_ticket_state",
                side_effect=[verification, {"verified": False, "unmet": []}, {"verified": False, "unmet": []}],
            ),
            patch.object(cjt, "_fill_psx_template"),
            patch("time.sleep") as sleep,
        ):
            result = cjt._apply_and_verify(
                "RHOAIENG-1",
                "RHAI",
                "summary",
                ["label"],
                "https://x/PSX-1",
                None,
                "ABC-1",
                "rule",
                ["comp"],
                "v",
                "until",
            )
        assert result["verification"]["verified"] is False
        assert sleep.call_count == cjt.MAX_VERIFY_RETRIES

        fields = {
            "project": {"key": "RHAI"},
            "labels": [],
            "issuelinks": [{"inwardIssue": {"key": "RHOAIENG-1"}, "outwardIssue": {"key": "OTHER-1"}}],
            "description": "not-adf",
            "components": [{"name": "Existing"}],
            "customfield_10938": None,
            "status": {"name": "Open"},
        }
        catalog = MagicMock()
        catalog.extract_components_from_ticket.return_value = ["component"]
        catalog.load_catalog.return_value = object()
        catalog.resolve_jira_components.return_value = {"component": "Resolved"}
        with (
            patch.object(cjt, "_jira_rest_get", return_value={"fields": fields}),
            patch.object(cjt, "_enforce_labels", return_value={"ok": True}),
            patch.object(cjt, "_link_tickets", return_value=True),
            patch.object(cjt, "_resolve_jira_components_from_catalog", return_value=([], [])),
            patch.object(cjt, "_set_jira_components", return_value={"ok": True}) as set_components,
            patch.object(cjt, "_set_authorized_party_field", return_value={"ok": True}),
            patch.object(cjt, "_verify_ticket_state", return_value={"verified": True, "unmet": []}),
            patch.dict("sys.modules", {"component_catalog_ops": catalog}),
        ):
            result = cjt.reconcile_ticket(
                **_ticket_kwargs(
                    "RHAI",
                    ticket_key="RHOAIENG-1",
                    rhoaieng_url="https://x/RHOAIENG-2",
                    link_to="ABC-1",
                    authorized_party="Alice",
                )
            )
        assert result["status"] == "reconciled"
        set_components.assert_called_once_with("RHOAIENG-1", ["Existing", "Resolved"])

    def test_reconcile_reopens_only_closed_rhai_tickets_to_refinement(self):
        base_fields = {
            "project": {"key": "RHAI"},
            "labels": [
                cjt.CONFORMA_LABEL,
                cjt.PROVENANCE_LABEL,
                cjt.VIOLATION_LABEL,
                "Exception - hermetic_task.hermetic:odh-mlflow-v3-3",
            ],
            "issuelinks": [],
            "description": {},
            "components": [{"name": "Comp"}],
            "customfield_10938": None,
            "status": {"name": "Closed"},
        }
        with (
            patch.object(cjt, "_jira_rest_get", return_value={"fields": base_fields}),
            patch.object(cjt.jira_ops, "transition_issue", return_value={"ok": True}) as transition,
            patch.object(cjt, "_verify_ticket_state", return_value={"verified": True, "unmet": []}) as verify,
        ):
            result = cjt.reconcile_ticket(**_ticket_kwargs("RHAI", ticket_key="RHAI-1", jira_components=["Comp"]))
        transition.assert_called_once_with("RHAI-1", cjt.REFINEMENT_STATUS)
        verify.assert_called_once_with(
            "RHAI-1",
            expected_labels=[
                cjt.CONFORMA_LABEL,
                cjt.PROVENANCE_LABEL,
                cjt.VIOLATION_LABEL,
                "Exception - hermetic_task.hermetic:odh-mlflow-v3-3",
            ],
            expected_links=None,
            expected_description_min_nodes=None,
            expected_authorized_party=False,
            expected_status=cjt.REFINEMENT_STATUS,
            expected_components=["Comp"],
        )
        assert result["operations"][-1]["action"] == "reopen"

    def test_reconcile_preserves_open_rhai_and_psx_statuses(self):
        for project, status in (("RHAI", "In Progress"), ("PSX", "Closed"), ("OCPEXCEPT", "Done")):
            fields = {
                "project": {"key": project},
                "labels": [
                    cjt.CONFORMA_LABEL,
                    cjt.PROVENANCE_LABEL,
                    cjt.VIOLATION_LABEL,
                    "Exception - hermetic_task.hermetic:odh-mlflow-v3-3",
                ],
                "issuelinks": [],
                "description": {"content": list(range(15))},
                "components": [{"name": "Comp"}],
                "customfield_10938": None,
                "status": {"name": status},
            }
            with (
                patch.object(cjt, "_jira_rest_get", return_value={"fields": fields}),
                patch.object(cjt.jira_ops, "transition_issue", return_value={"ok": True}) as transition,
                patch.object(cjt, "_verify_ticket_state", return_value={"verified": True, "unmet": []}) as verify,
            ):
                result = cjt.reconcile_ticket(
                    **_ticket_kwargs(project, ticket_key=f"{project}-1", jira_components=["Comp"])
                )
            transition.assert_not_called()
            assert not any(operation.get("action") == "reopen" for operation in result["operations"])
            assert verify.call_args.kwargs["expected_status"] is None

    def test_reconcile_records_failed_rhai_reopen_and_requires_refinement(self):
        fields = {
            "project": {"key": "RHAI"},
            "labels": [
                cjt.CONFORMA_LABEL,
                cjt.PROVENANCE_LABEL,
                cjt.VIOLATION_LABEL,
                "Exception - hermetic_task.hermetic:odh-mlflow-v3-3",
            ],
            "issuelinks": [],
            "description": {},
            "components": [{"name": "Comp"}],
            "customfield_10938": None,
            "status": {"name": "Done"},
        }
        with (
            patch.object(cjt, "_jira_rest_get", return_value={"fields": fields}),
            patch.object(cjt.jira_ops, "transition_issue", return_value={"ok": False, "error": "blocked"}),
            patch.object(cjt, "_verify_ticket_state", return_value={"verified": False, "unmet": ["status mismatch"]}),
        ):
            result = cjt.reconcile_ticket(**_ticket_kwargs("RHAI", ticket_key="RHAI-2", jira_components=["Comp"]))
        assert result["status"] == "partial"
        assert result["operations"][-1] == {
            "action": "reopen",
            "ticket_key": "RHAI-2",
            "target_status": cjt.REFINEMENT_STATUS,
            "ok": False,
            "error": "blocked",
        }

    def test_malformed_transition_result_is_not_reported_as_success(self):
        fields = {
            "project": {"key": "RHAI"},
            "labels": [
                cjt.CONFORMA_LABEL,
                cjt.PROVENANCE_LABEL,
                cjt.VIOLATION_LABEL,
                "Exception - hermetic_task.hermetic:odh-mlflow-v3-3",
            ],
            "issuelinks": [],
            "description": {},
            "components": [],
            "customfield_10938": None,
            "status": {"name": "Closed"},
        }
        with (
            patch.object(cjt, "_jira_rest_get", return_value={"fields": fields}),
            patch.object(cjt.jira_ops, "transition_issue", return_value=None),
            patch.object(cjt, "_verify_ticket_state", return_value={"verified": True, "unmet": []}),
        ):
            result = cjt.reconcile_ticket(**_ticket_kwargs("RHAI", ticket_key="RHAI-1"))
        assert result["status"] == "partial"
        assert result["operations"][-1]["ok"] is False
        assert "malformed" in result["operations"][-1]["error"]

    def test_reconcile_component_failure_is_not_reported_as_reconciled(self):
        fields = {
            "project": {"key": "RHAI"},
            "labels": [
                cjt.CONFORMA_LABEL,
                cjt.PROVENANCE_LABEL,
                cjt.VIOLATION_LABEL,
                "Exception - hermetic_task.hermetic:odh-mlflow-v3-3",
            ],
            "issuelinks": [],
            "description": {},
            "components": [],
            "customfield_10938": None,
            "status": {"name": "In Progress"},
        }
        with (
            patch.object(cjt, "_jira_rest_get", return_value={"fields": fields}),
            patch.object(cjt, "_set_jira_components", return_value={"ok": False, "error": "write failed"}),
            patch.object(cjt, "_verify_ticket_state", return_value={"verified": True, "unmet": []}),
        ):
            result = cjt.reconcile_ticket(**_ticket_kwargs("RHAI", ticket_key="RHAI-1", jira_components=["Comp"]))
        assert result["status"] == "partial"

    def test_reconcile_catalog_exception_and_idempotent_branches(self):
        complete_fields = {
            "project": {"key": "RHAI"},
            "labels": [cjt.CONFORMA_LABEL, cjt.PROVENANCE_LABEL, cjt.VIOLATION_LABEL],
            "issuelinks": [
                {"inwardIssue": {"key": "PSX-1"}},
                {"outwardIssue": {"key": "ABC-1"}},
            ],
            "description": {},
            "components": [{"name": "Resolved"}],
            "customfield_10938": None,
            "status": {"name": "Open"},
        }
        with (
            patch.object(cjt, "_jira_rest_get", return_value={"fields": complete_fields}),
            patch.object(cjt, "_verify_ticket_state", return_value={"verified": True, "unmet": []}),
        ):
            result = cjt.reconcile_ticket(
                **_ticket_kwargs(
                    "RHAI",
                    ticket_key="RHOAIENG-1",
                    rule="",
                    psx_url="https://x/PSX-1",
                    link_to="ABC-1",
                    jira_components=["Resolved"],
                )
            )
        assert result["status"] == "reconciled"

        extracted_empty = MagicMock()
        extracted_empty.extract_components_from_ticket.return_value = []
        with (
            patch.object(cjt, "_jira_rest_get", return_value={"fields": complete_fields}),
            patch.object(cjt, "_resolve_jira_components_from_catalog", return_value=([], [])),
            patch.object(cjt, "_verify_ticket_state", return_value={"verified": True, "unmet": []}),
            patch.dict("sys.modules", {"component_catalog_ops": extracted_empty}),
        ):
            result = cjt.reconcile_ticket(
                **_ticket_kwargs("RHAI", ticket_key="RHOAIENG-1", rule="", jira_components=None)
            )
        assert result["status"] == "reconciled"

        catalog_failure = MagicMock()
        catalog_failure.extract_components_from_ticket.return_value = ["component"]
        catalog_failure.load_catalog.side_effect = RuntimeError("catalog unavailable")
        with (
            patch.object(cjt, "_jira_rest_get", return_value={"fields": complete_fields}),
            patch.object(
                cjt, "_resolve_jira_components_from_catalog", side_effect=RuntimeError("resolver unavailable")
            ),
            patch.object(cjt, "_verify_ticket_state", return_value={"verified": True, "unmet": []}),
            patch.dict("sys.modules", {"component_catalog_ops": catalog_failure}),
        ):
            result = cjt.reconcile_ticket(
                **_ticket_kwargs("RHAI", ticket_key="RHOAIENG-1", rule="", jira_components=None)
            )
        assert result["status"] == "reconciled"

    def test_apply_verify_skips_already_present_link(self):
        verification = {"verified": False, "unmet": ["links missing: ['PSX-1', 'ABC-1']"]}
        with (
            patch.object(cjt, "_enforce_labels", return_value={"ok": True}),
            patch.object(cjt, "_link_tickets", return_value=True),
            patch.object(cjt, "_verify_ticket_state", side_effect=[verification, {"verified": True, "unmet": []}]),
            patch.object(cjt, "_verify_link_exists", side_effect=[True, False]),
            patch("time.sleep"),
        ):
            result = cjt._apply_and_verify(
                "PSX-1",
                "PSX",
                "summary",
                ["label"],
                "https://x/RHOAIENG-1",
                None,
                "ABC-1",
                "rule",
                ["comp"],
                "v",
                "until",
            )
        assert result["verification"]["verified"] is True

    def test_parse_args_and_main(self, monkeypatch, capsys):
        argv = [
            "prog",
            "--project",
            "PSX",
            "--rule",
            "rule",
            "--components",
            "a,b",
            "--rhoai-version",
            "v",
            "--effective-until",
            "until",
            "--dry-run",
        ]
        monkeypatch.setattr("sys.argv", argv)
        assert cjt.parse_args().dry_run is True
        args = SimpleNamespace(
            project="PSX",
            rule="rule",
            components="a,b",
            justification=None,
            rhoai_version="v",
            effective_until="until",
            rhoaieng_url=None,
            violation_jira_url=None,
            remediation_jira_url=None,
            remediation_plan_url=None,
            approval_jira_url=None,
            psx_url=None,
            link_to=None,
            summary_context=None,
            vendor_tag=None,
            exception_scope=None,
            exception_risk=None,
            exception_remediation=None,
            exception_impact=None,
            template=None,
            authorized_party=None,
            watchers=None,
            purpose="approval",
            fix_target_version=None,
            assignee=None,
            jira_components=None,
            reconcile=None,
            dry_run=True,
        )
        with (
            patch.object(cjt, "parse_args", return_value=args),
            patch.object(cjt, "create_ticket", return_value={"status": "dry_run"}),
        ):
            assert cjt.main() == 0
        args.reconcile = "PSX-1"
        with (
            patch.object(cjt, "parse_args", return_value=args),
            patch.object(cjt, "reconcile_ticket", return_value={"status": "failed"}),
        ):
            assert cjt.main() == 1
        output = capsys.readouterr().out
        assert "status" in output

    def test_main_preserves_explicit_template_values_and_reconcile_components(self, capsys):
        args = SimpleNamespace(
            project="PSX",
            rule="hermetic_task.hermetic",
            components="a,b",
            justification="dev_preview",
            rhoai_version="v1,v2",
            effective_until="until",
            rhoaieng_url=None,
            violation_jira_url=None,
            remediation_jira_url=None,
            remediation_plan_url=None,
            approval_jira_url=None,
            psx_url=None,
            link_to=None,
            summary_context="summary",
            vendor_tag="vendor",
            exception_scope="scope",
            exception_risk="risk",
            exception_remediation="remediation",
            exception_impact="impact",
            template="hermetic_build",
            authorized_party=None,
            watchers=None,
            purpose="approval",
            fix_target_version=None,
            assignee=None,
            jira_components="Comp",
            reconcile=None,
            dry_run=True,
        )
        with (
            patch.object(cjt, "parse_args", return_value=args),
            patch.object(cjt, "create_ticket", return_value={"status": "dry_run"}),
        ):
            assert cjt.main() == 0

        args.reconcile = "PSX-1"
        with (
            patch.object(cjt, "parse_args", return_value=args),
            patch.object(cjt, "reconcile_ticket", return_value={"status": "reconciled"}),
        ):
            assert cjt.main() == 0
        assert "dry_run" in capsys.readouterr().out

    def test_script_entry_guard_exits_with_main_status(self, monkeypatch):
        import runpy

        monkeypatch.setattr(
            "sys.argv",
            [
                "create_jira_ticket.py",
                "--project",
                "PSX",
                "--rule",
                "rule",
                "--components",
                "component",
                "--rhoai-version",
                "v",
                "--effective-until",
                "until",
                "--dry-run",
            ],
        )
        with pytest.raises(SystemExit) as exit_info:
            runpy.run_path(str(cjt.__file__), run_name="__main__")
        assert exit_info.value.code == 0

    def test_main_template_watchers_components_and_verification_failure(self, capsys):
        args = SimpleNamespace(
            project="PSX",
            rule="rule:key",
            components="a, b",
            justification=None,
            rhoai_version="v1, v2",
            effective_until="until",
            rhoaieng_url=None,
            violation_jira_url="https://x/RHOAIENG-1",
            remediation_jira_url="https://x/RHOAIENG-2",
            remediation_plan_url=None,
            approval_jira_url="https://x/RHOAIENG-3",
            psx_url=None,
            link_to=None,
            summary_context=None,
            vendor_tag=None,
            exception_scope=None,
            exception_risk=None,
            exception_remediation=None,
            exception_impact=None,
            template="hermetic_build",
            authorized_party=None,
            watchers="Alice, Bob",
            purpose="approval",
            fix_target_version=None,
            assignee=None,
            jira_components="Comp",
            reconcile=None,
            dry_run=False,
        )
        result = {"status": "created", "verification": {"verified": False, "unmet": ["bad"]}}
        with (
            patch.object(cjt, "parse_args", return_value=args),
            patch.object(cjt, "create_ticket", return_value=result),
        ):
            assert cjt.main() == 1
        captured = capsys.readouterr()
        assert "WARNING: Verification failed" in captured.err

    def test_main_returns_failure_for_failed_create(self, capsys):
        args = SimpleNamespace(
            project="PSX",
            rule="rule",
            components="a",
            justification=None,
            rhoai_version="v",
            effective_until="until",
            rhoaieng_url=None,
            violation_jira_url=None,
            remediation_jira_url=None,
            remediation_plan_url=None,
            approval_jira_url=None,
            psx_url=None,
            link_to=None,
            summary_context=None,
            vendor_tag=None,
            exception_scope=None,
            exception_risk=None,
            exception_remediation=None,
            exception_impact=None,
            template=None,
            authorized_party=None,
            watchers=None,
            purpose="approval",
            fix_target_version=None,
            assignee=None,
            jira_components=None,
            reconcile=None,
            dry_run=False,
        )
        with (
            patch.object(cjt, "parse_args", return_value=args),
            patch.object(cjt, "create_ticket", return_value={"status": "failed"}),
        ):
            assert cjt.main() == 1
        assert "failed" in capsys.readouterr().out
