"""Tests for scripts/resolve_release_context.py."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from unittest.mock import patch

import pytest
import yaml

import conforma_context_ops
import resolve_release_context as mod


def _release_record(release_id: str, milestones: list[dict], *, support_ends: str | None = None) -> dict:
    return {
        "release_id": release_id,
        "product": "rhoai",
        "supported": True,
        "support_ends": support_ends,
        "milestones": milestones,
    }


def _release_data(*records: dict) -> dict:
    return {"releases": list(records)}


# ---------------------------------------------------------------------------
# extract_environment tests (pure logic, no mocks)
# ---------------------------------------------------------------------------


class TestExtractEnvironment:
    def test_stage_prefix(self):
        cleaned, env = mod.extract_environment("stage rhoai-3.5-ea2")
        assert env == "stage"
        assert "stage" not in cleaned.lower()

    def test_stage_suffix(self):
        cleaned, env = mod.extract_environment("rhoai-3.5-ea2 stage")
        assert env == "stage"
        assert "stage" not in cleaned.lower()

    def test_prod_prefix(self):
        cleaned, env = mod.extract_environment("prod rhoai-3.5-ea2")
        assert env == "prod"
        assert "prod" not in cleaned.lower()

    def test_prod_suffix(self):
        cleaned, env = mod.extract_environment("rhoai-3.5-ea2 prod")
        assert env == "prod"

    def test_no_environment_defaults_to_prod(self):
        cleaned, env = mod.extract_environment("rhoai-3.5-ea2")
        assert env == "prod"
        assert cleaned == "rhoai-3.5-ea2"

    def test_case_insensitive(self):
        _, env = mod.extract_environment("STAGE rhoai-3.5")
        assert env == "stage"

    def test_stage_mid_query(self):
        cleaned, env = mod.extract_environment("conforma stage rhoai-3.5-ea2")
        assert env == "stage"

    def test_version_parsing_still_works_with_stage(self):
        assert mod.parse_query("stage rhoai-3.5-ea2") == "v3.5-ea.2"

    def test_version_parsing_still_works_with_prod(self):
        assert mod.parse_query("prod 3.4") == "v3.4"


# ---------------------------------------------------------------------------
# parse_query tests (pure logic, no mocks)
# ---------------------------------------------------------------------------


class TestParseQuery:
    def test_simple_version(self):
        assert mod.parse_query("3.4") == "v3.4"

    def test_rhoai_prefix_with_dash(self):
        assert mod.parse_query("rhoai-3.4") == "v3.4"

    def test_rhoai_prefix_with_space(self):
        assert mod.parse_query("rhoai 3.4") == "v3.4"

    def test_ea_dot_format(self):
        assert mod.parse_query("3.5-ea.1") == "v3.5-ea.1"

    def test_ea_hyphen_format(self):
        assert mod.parse_query("3.5-ea-1") == "v3.5-ea.1"

    def test_ea_space_format(self):
        assert mod.parse_query("3.5 ea 1") == "v3.5-ea.1"

    def test_rhoai_ea_full(self):
        assert mod.parse_query("rhoai-3.5-ea.1") == "v3.5-ea.1"

    def test_rhoai_ea_space_separated(self):
        assert mod.parse_query("rhoai 3.5 ea 1") == "v3.5-ea.1"

    def test_v_prefix_stripped(self):
        assert mod.parse_query("v3.4") == "v3.4"

    def test_rhoai_v_prefix(self):
        assert mod.parse_query("rhoai-v3.4") == "v3.4"

    def test_empty_string(self):
        assert mod.parse_query("") is None

    def test_garbage_input(self):
        assert mod.parse_query("hello world") is None

    def test_single_number(self):
        assert mod.parse_query("3") is None

    def test_whitespace_handling(self):
        assert mod.parse_query("  3.4  ") == "v3.4"

    def test_uppercase(self):
        assert mod.parse_query("RHOAI-3.5-EA.1") == "v3.5-ea.1"

    def test_ea_dot_separated_all(self):
        assert mod.parse_query("3.5.ea.1") == "v3.5-ea.1"

    def test_ea_no_separator_before_number(self):
        assert mod.parse_query("3.5-ea2") == "v3.5-ea.2"

    def test_rhoai_ea_no_separator_before_number(self):
        assert mod.parse_query("rhoai-3.5-ea2") == "v3.5-ea.2"

    def test_extracts_release_from_full_sentence(self):
        assert mod.parse_query("conforma report for rhoai-3.6-ea2") == "v3.6-ea.2"

    def test_extracts_shorthand_release_from_full_sentence(self):
        assert mod.parse_query("show violations for 3.6ea2 in prod") == "v3.6-ea.2"

    def test_ea_no_separators_at_all(self):
        assert mod.parse_query("3.5ea1") == "v3.5-ea.1"

    def test_dash_separated_major_minor_with_ea(self):
        assert mod.parse_query("rhoai-3-5.ea2") == "v3.5-ea.2"

    def test_dash_separated_major_minor_with_ea_dash(self):
        assert mod.parse_query("3-5-ea2") == "v3.5-ea.2"

    def test_dash_separated_major_minor_with_ea_dot(self):
        assert mod.parse_query("3-5-ea.2") == "v3.5-ea.2"

    def test_dash_separated_major_minor_ga(self):
        assert mod.parse_query("rhoai-3-4") == "v3.4"

    def test_dash_separated_double_digit_minor(self):
        assert mod.parse_query("rhoai-2-25") == "v2.25"

    def test_rhoai_dot_separator_with_ea(self):
        assert mod.parse_query("rhoai.3-5 ea2") == "v3.5-ea.2"

    def test_rhoai_dot_separator_ga(self):
        assert mod.parse_query("rhoai.3-4") == "v3.4"

    def test_prose_match_that_cannot_be_normalized_continues_search(self):
        with patch.object(mod, "_normalize_version_candidate", return_value=None):
            assert mod.parse_query("release 3.4") is None


# ---------------------------------------------------------------------------
# version derivation tests (pure logic)
# ---------------------------------------------------------------------------


class TestVersionDerivation:
    def test_version_to_release_ga(self):
        assert mod.version_to_release("v3.4") == "rhoai-3.4"

    def test_version_to_release_ea(self):
        assert mod.version_to_release("v3.5-ea.1") == "rhoai-3.5-ea.1"

    def test_version_to_konflux_app_ga(self):
        assert mod.version_to_konflux_app("v3.4") == "rhoai-v3-4"

    def test_version_to_konflux_app_ea(self):
        assert mod.version_to_konflux_app("v3.5-ea.1") == "rhoai-v3-5-ea-1"

    def test_version_to_konflux_app_double_digit(self):
        assert mod.version_to_konflux_app("v2.25") == "rhoai-v2-25"


# ---------------------------------------------------------------------------
# match_versions tests (pure logic)
# ---------------------------------------------------------------------------


class TestMatchVersions:
    AVAILABLE = ["v3.4", "v3.5", "v3.5-ea.1", "v3.5-ea.2"]

    def test_exact_match(self):
        assert mod.match_versions("v3.5-ea.1", self.AVAILABLE) == ["v3.5-ea.1"]

    def test_exact_match_ga(self):
        assert mod.match_versions("v3.4", self.AVAILABLE) == ["v3.4"]

    def test_exact_match_wins_over_prefix(self):
        # v3.5 exists exactly, so exact match returns only that
        result = mod.match_versions("v3.5", self.AVAILABLE)
        assert result == ["v3.5"]

    def test_prefix_match_when_no_exact(self):
        # v3.6 doesn't exist, but v3.6-ea.1 would be a prefix match
        available = ["v3.4", "v3.6-ea.1", "v3.6-ea.2"]
        result = mod.match_versions("v3.6", available)
        assert "v3.6-ea.1" in result
        assert "v3.6-ea.2" in result

    def test_no_match(self):
        assert mod.match_versions("v9.9", self.AVAILABLE) == []

    def test_exact_takes_priority_over_prefix(self):
        result = mod.match_versions("v3.5", self.AVAILABLE)
        assert "v3.5" in result


# ---------------------------------------------------------------------------
# resolve() integration tests (mock GitLab)
# ---------------------------------------------------------------------------


@pytest.fixture
def jira_target_version_fixture(monkeypatch):
    monkeypatch.setattr(
        mod.conforma_jira_ops,
        "resolve_target_version",
        lambda release: "3.6 GA RHOAI RELEASE" if release.startswith("rhoai-3.6") else f"{release} GA RELEASE",
    )


@pytest.fixture(autouse=True)
def auto_jira_target_version_fixture(jira_target_version_fixture):
    """Keep release-context tests off the live Jira network."""


@pytest.fixture
def mock_env(monkeypatch):
    monkeypatch.setenv("KONFLUX_CLUSTER_DOMAIN", "stone-stg-p01.hjvn.p1")
    monkeypatch.setenv("KONFLUX_TENANT", "rhoai-tenant")
    monkeypatch.setenv("KONFLUX_CONFORMA_POLICY_DIR", "config/stone-stg-p01.hjvn.p1/product/EnterpriseContractPolicy")
    monkeypatch.setenv("GITLAB_HOST", "gitlab.corp.internal")
    monkeypatch.setenv("GITLAB_TOKEN", "fake-token")
    monkeypatch.setenv(
        "KONFLUX_CONFORMA_POLICY_FILES",
        "fbc-rhoai-prod.yaml,fbc-rhoai-stage.yaml,registry-rhoai-chart-prod.yaml,"
        "registry-rhoai-chart-stage.yaml,registry-rhoai-prod.yaml,registry-rhoai-stage.yaml",
    )
    monkeypatch.setenv(
        "KONFLUX_SELF_SERVICE_FILES",
        "fbc-rhoai-prod.yaml,fbc-rhoai-stage.yaml,registry-rhoai-prod.yaml,registry-rhoai-stage.yaml",
    )
    monkeypatch.setattr(
        mod.release_dates,
        "_fetch_release_data",
        lambda: _release_data(
            _release_record(
                "rhoai-3.4",
                [
                    {"type": "release", "version": "3.4", "date_start": "2026-10-14", "upcoming": True},
                    {"type": "code_freeze", "version": "3.4", "date_start": "2026-08-01", "upcoming": False},
                ],
            ),
            _release_record(
                "rhoai-3.5",
                [
                    {"type": "release", "version": "3.5", "date_start": "2026-11-14", "upcoming": True},
                    {"type": "code_freeze", "version": "3.5", "date_start": "2026-10-01", "upcoming": False},
                    {"type": "release", "version": "3.5.1", "date_start": "2026-09-01", "upcoming": True},
                ],
                support_ends="2027-01-05",
            ),
        ),
    )


FAKE_TREE = [
    {"name": "v3.4", "type": "tree"},
    {"name": "v3.5", "type": "tree"},
    {"name": "v3.5-ea.1", "type": "tree"},
    {"name": "automation", "type": "tree"},
    {"name": "resources.yaml", "type": "blob"},
]


class TestResolve:
    def test_resolved_single_match(self, mock_env):
        with patch.object(mod, "list_version_dirs", return_value=["v3.4", "v3.5", "v3.5-ea.1"]):
            result = mod.resolve("rhoai-3.5-ea.1")

        assert result["status"] == "resolved"
        assert result["release"] == "rhoai-3.5-ea.1"
        assert result["konflux_app"] == "rhoai-v3-5-ea-1"
        assert result["version_dir"] == "v3.5-ea.1"
        assert result["cluster_domain"] == "stone-stg-p01.hjvn.p1"
        assert result["cluster_id"] == "stone-stg-p01"
        assert result["tenant"] == "rhoai-tenant"
        assert result["environment"] == "prod"
        assert "Context Confirmation" in result["confirmation_display"]
        assert result["target_version"] == "rhoai-3.5-ea.1 GA RELEASE"
        assert result["confirmation"]["conforma_violation_jira_url"].startswith("https://redhat.atlassian.net/issues?")
        assert "conforma-violation JIRAs for this release" in result["confirmation_display"]

    @pytest.mark.parametrize("target_result", [None, RuntimeError("Jira unavailable")])
    def test_target_version_resolution_failure_stops_workflow(self, mock_env, target_result):
        with (
            patch.object(mod, "list_version_dirs", return_value=["v3.5-ea.1"]),
            patch.object(
                mod.conforma_jira_ops,
                "resolve_target_version",
                side_effect=target_result if isinstance(target_result, Exception) else None,
                return_value=target_result,
            ),
        ):
            result = mod.resolve("3.5-ea.1")

        assert result["status"] == "error"
        assert "Jira Target Version" in result["confirmation_display"]

    def test_resolved_stage_environment(self, mock_env):
        with patch.object(mod, "list_version_dirs", return_value=["v3.5-ea.2"]):
            result = mod.resolve("stage rhoai-3.5-ea2")

        assert result["status"] == "resolved"
        assert result["release"] == "rhoai-3.5-ea.2"
        assert result["environment"] == "stage"
        assert "| **Environment** | stage |" in result["confirmation_display"]

    def test_resolved_stage_suffix(self, mock_env):
        with patch.object(mod, "list_version_dirs", return_value=["v3.4"]):
            result = mod.resolve("rhoai-3.4 stage")

        assert result["environment"] == "stage"

    def test_resolved_defaults_to_prod(self, mock_env):
        with patch.object(mod, "list_version_dirs", return_value=["v3.4"]):
            result = mod.resolve("rhoai-3.4")

        assert result["environment"] == "prod"
        assert "| **Environment** | prod |" in result["confirmation_display"]

    def test_environment_override_stage(self, mock_env):
        with patch.object(mod, "list_version_dirs", return_value=["v3.5-ea.2"]):
            result = mod.resolve("rhoai-3.5-ea2", environment_override="stage")

        assert result["status"] == "resolved"
        assert result["environment"] == "stage"
        assert "| **Environment** | stage |" in result["confirmation_display"]

    def test_environment_override_beats_query_keyword(self, mock_env):
        with patch.object(mod, "list_version_dirs", return_value=["v3.4"]):
            result = mod.resolve("prod rhoai-3.4", environment_override="stage")

        assert result["environment"] == "stage"

    def test_environment_override_prod(self, mock_env):
        with patch.object(mod, "list_version_dirs", return_value=["v3.4"]):
            result = mod.resolve("stage rhoai-3.4", environment_override="prod")

        assert result["environment"] == "prod"

    def test_ambiguous_multiple_matches(self, mock_env):
        # v3.6 doesn't exist exactly, but v3.6-ea.1 and v3.6-ea.2 prefix-match
        with patch.object(mod, "list_version_dirs", return_value=["v3.4", "v3.6-ea.1", "v3.6-ea.2"]):
            result = mod.resolve("3.6")

        assert result["status"] == "ambiguous"
        assert len(result["candidates"]) == 2
        assert "Multiple Matches" in result["confirmation_display"]

    def test_not_found(self, mock_env):
        with patch.object(mod, "list_version_dirs", return_value=["v3.4", "v3.5", "v3.5-ea.1"]):
            result = mod.resolve("9.9")

        assert result["status"] == "not_found"
        assert "Version Not Found" in result["confirmation_display"]
        assert "v3.4" in result["available_versions"]

    def test_unattended_resolved_context_is_accepted_without_question(self, mock_env):
        with patch.object(mod, "list_version_dirs", return_value=["v3.4"]):
            result = mod.resolve("3.4")

        unattended = mod.apply_execution_mode(result, "unattended_all_writes")

        assert unattended["status"] == "resolved"
        assert unattended["accepted_by_policy"] == "unattended_all_writes"
        assert unattended["unattended_action"] == "continue"
        assert "question_text" not in unattended
        assert "question_options" not in unattended

    def test_unattended_ambiguous_context_stops_without_question(self, mock_env):
        with patch.object(mod, "list_version_dirs", return_value=["v3.6-ea.1", "v3.6-ea.2"]):
            result = mod.resolve("3.6")

        unattended = mod.apply_execution_mode(result, "unattended_all_writes")

        assert unattended["status"] == "ambiguous"
        assert unattended["unattended_action"] == "stop"
        assert "question_text" not in unattended
        assert "question_options" not in unattended

    @pytest.mark.parametrize("status", ["not_found", "error"])
    def test_unattended_failure_context_stops_without_question(self, status):
        result = mod.apply_execution_mode(
            {"status": status, "confirmation_display": "deterministic result"},
            "unattended_all_writes",
        )

        assert result["status"] == status
        assert result["unattended_action"] == "stop"
        assert "question_text" not in result

    def test_unattended_empty_version_list_stops_without_question(self):
        result = mod.apply_execution_mode(
            {"status": "list", "versions": [], "confirmation_display": "No versions available."},
            "unattended_all_writes",
        )

        assert result["unattended_action"] == "stop"
        assert "question_text" not in result

    def test_unattended_invalid_resolved_context_is_rejected(self):
        result = mod.apply_execution_mode(
            {"status": "resolved", "confirmation_display": "unvalidated context"},
            "unattended_all_writes",
        )

        assert result["status"] == "error"
        assert result["unattended_action"] == "stop"
        assert "accepted_by_policy" not in result

    def test_interactive_mode_keeps_resolved_confirmation(self, mock_env):
        with patch.object(mod, "list_version_dirs", return_value=["v3.4"]):
            result = mod.resolve("3.4")

        interactive = mod.apply_execution_mode(result, "interactive")

        assert interactive["status"] == "resolved"
        assert interactive["question_text"]
        assert "unattended_action" not in interactive

    def test_invalid_execution_mode_returns_terminal_error(self):
        result = mod.apply_execution_mode(
            {"status": "resolved", "confirmation_display": "display"},
            "automatic",
        )

        assert result["status"] == "error"
        assert result["unattended_action"] == "stop"
        assert "question_text" not in result

    def test_missing_cluster_domain(self, monkeypatch):
        monkeypatch.delenv("KONFLUX_CLUSTER_DOMAIN", raising=False)
        monkeypatch.delenv("KONFLUX_TENANT", raising=False)
        monkeypatch.delenv("KONFLUX_NAMESPACE", raising=False)
        monkeypatch.setenv("GITLAB_HOST", "gitlab.corp.internal")

        with patch.object(mod.konflux_environment, "load"):
            result = mod.resolve("3.4")

        assert result["status"] == "error"
        assert "KONFLUX_CLUSTER_DOMAIN" in result["confirmation_display"]

    def test_tenant_fallback_to_namespace(self, monkeypatch):
        monkeypatch.setenv("KONFLUX_CLUSTER_DOMAIN", "stone-stg-p01.hjvn.p1")
        monkeypatch.delenv("KONFLUX_TENANT", raising=False)
        monkeypatch.setenv("KONFLUX_NAMESPACE", "rhoai-tenant")
        monkeypatch.setenv("KONFLUX_CONFORMA_POLICY_DIR", "config/x/product/EnterpriseContractPolicy")
        monkeypatch.setenv("GITLAB_HOST", "gitlab.corp.internal")
        monkeypatch.setenv("GITLAB_TOKEN", "fake")
        monkeypatch.setenv("KONFLUX_CONFORMA_POLICY_FILES", "fbc-rhoai-prod.yaml,registry-rhoai-prod.yaml")
        monkeypatch.setenv("KONFLUX_SELF_SERVICE_FILES", "fbc-rhoai-prod.yaml,registry-rhoai-prod.yaml")

        with (
            patch.object(mod, "list_version_dirs", return_value=["v3.4"]) as mock_list,
            patch.object(
                mod.release_dates,
                "_fetch_release_data",
                return_value=_release_data(
                    _release_record(
                        "rhoai-3.4",
                        [
                            {"type": "release", "version": "3.4", "date_start": "2026-10-14", "upcoming": True},
                            {"type": "code_freeze", "version": "3.4", "date_start": "2026-08-01", "upcoming": False},
                        ],
                    )
                ),
            ),
        ):
            result = mod.resolve("3.4")

        assert result["status"] == "resolved"
        mock_list.assert_called_once_with("stone-stg-p01", "rhoai-tenant")

    def test_parse_failure(self, mock_env):
        with patch.object(mod.konflux_environment, "load"):
            result = mod.resolve("not a version")

        assert result["status"] == "error"
        assert "Could not parse" in result["confirmation_display"]

    def test_gitlab_error(self, mock_env):
        with patch.object(mod, "list_version_dirs", side_effect=Exception("connection refused")):
            result = mod.resolve("3.4")

        assert result["status"] == "error"
        assert "connection refused" in result["confirmation_display"]


# ---------------------------------------------------------------------------
# confirmation_display formatting tests
# ---------------------------------------------------------------------------


class TestQuestionText:
    def test_question_asks_user_to_confirm_details(self, mock_env):
        with patch.object(mod, "list_version_dirs", return_value=["v3.4"]):
            result = mod.resolve("3.4")

        assert "question_text" in result
        assert "correct" in result["question_text"].lower()
        assert "rhoai-3.4" in result["question_text"]

    def test_question_contains_only_confirmation_prompt(self, mock_env):
        with patch.object(mod, "list_version_dirs", return_value=["v3.4"]):
            result = mod.resolve("3.4")

        assert result["confirmation_display"] not in result["question_text"]
        assert "| **Environment** | prod |" not in result["question_text"]
        assert "| **Konflux Application** |" not in result["question_text"]
        assert "Are the above details correct" in result["question_text"]

    def test_question_options_offer_continue_or_change(self, mock_env):
        with patch.object(mod, "list_version_dirs", return_value=["v3.4"]):
            result = mod.resolve("3.4")

        assert "question_options" in result
        options = result["question_options"]
        assert len(options) == 2
        assert any("continue" in o.lower() or "yes" in o.lower() for o in options)
        assert any("change" in o.lower() or "no" in o.lower() for o in options)


class TestConfirmationDisplay:
    def test_resolved_contains_all_fields(self, mock_env):
        with patch.object(mod, "list_version_dirs", return_value=["v3.5-ea.1"]):
            result = mod.resolve("3.5-ea.1")

        display = result["confirmation_display"]
        assert "rhoai-3.5-ea.1" in display
        assert "rhoai-v3-5-ea-1" in display
        assert "stone-stg-p01.hjvn.p1" in display
        assert "rhoai-tenant" in display
        assert "EnterpriseContractPolicy" in display
        assert "prod" in display

    def test_resolved_lists_environment_policy_and_self_service_files(self, mock_env):
        with patch.object(mod, "list_version_dirs", return_value=["v3.5-ea.1"]):
            result = mod.resolve("3.5-ea.1")

        display = result["confirmation_display"]
        assert "**Conforma policy files**" in display
        assert "- [fbc-rhoai-prod.yaml]" in display
        assert "- [registry-rhoai-chart-prod.yaml]" in display
        assert "**Conforma self-service exception files**" in display
        assert "- [exceptions/fbc-rhoai-prod.yaml]" in display
        assert "- [exceptions/registry-rhoai-prod.yaml]" in display

    def test_context_validator_rejects_omitted_rendered_policy_row(self, mock_env):
        with patch.object(mod, "list_version_dirs", return_value=["v3.5-ea.1"]):
            result = mod.resolve("3.5-ea.1")

        result["confirmation_display"] = result["confirmation_display"].replace(
            "| **Conforma policy files**", "| **Omitted policy files**"
        )
        errors = mod.validate_resolved_context(result)
        assert "Confirmation display is missing the Conforma policy files row" in errors

    def test_context_validator_rejects_omitted_jira_row(self, mock_env):
        with patch.object(mod, "list_version_dirs", return_value=["v3.5-ea.1"]):
            result = mod.resolve("3.5-ea.1")

        result["confirmation_display"] = result["confirmation_display"].replace(
            "conforma-violation JIRAs for this release", "omitted Jira search"
        )
        errors = mod.validate_resolved_context(result)
        assert "Confirmation display is missing the Conforma violation Jira search row" in errors

    def test_context_validator_reports_incomplete_required_metadata(self):
        errors = mod.validate_resolved_context(
            {
                "release": "rhoai-3.5",
                "environment": "prod",
                "upcoming_release_date": "not-a-date",
                "policy_files": ["fbc-rhoai-prod.yaml"],
                "self_service_files": ["fbc-rhoai-prod.yaml"],
                "links": {},
                "confirmation_display": "",
            }
        )
        assert "Upcoming release date is not a valid YYYY-MM-DD date: not-a-date" in errors
        assert "Confirmation display is missing the Conforma policy files row" in errors
        assert "Confirmation display is missing the Conforma self-service exception files row" in errors
        assert "Confirmation display is missing the code-freeze row" in errors
        assert any(
            error.startswith("Unknown code-freeze state must include a deterministic reason") for error in errors
        )

    def test_context_validator_reports_missing_self_service_and_code_freeze_date(self):
        errors = mod.validate_resolved_context(
            {
                "release": "rhoai-3.5",
                "environment": "prod",
                "upcoming_release_date": "2026-10-14",
                "policy_files": ["fbc-rhoai-prod.yaml"],
                "self_service_files": [],
                "links": {"policy_files": [{"name": "fbc-rhoai-prod.yaml", "url": "https://example.test/policy"}]},
                "confirmation_display": "**Conforma policy files** [fbc-rhoai-prod.yaml](https://example.test/policy)",
                "code_freeze_date": "2026-08-01",
            }
        )
        assert any(error.startswith("No environment-specific Conforma self-service") for error in errors)
        assert "Confirmation display is missing code-freeze date: 2026-08-01" in errors

    def test_code_freeze_status_uses_today_comparison(self):
        display = mod._format_resolved(
            query="3.5",
            version_dir="v3.5",
            cluster_domain="cluster.example.com",
            tenant="rhoai-tenant",
            policy_dir="config/policy",
            environment="prod",
            code_freeze_date="2026-09-28",
            code_freeze_source="source",
            upcoming_release_date="2026-10-14",
            current_date=date(2026, 9, 28),
        )
        assert "2026-09-28 — today" in display

        future_display = mod._format_resolved(
            query="3.5",
            version_dir="v3.5",
            cluster_domain="cluster.example.com",
            tenant="rhoai-tenant",
            policy_dir="config/policy",
            environment="prod",
            code_freeze_date="2026-10-01",
            code_freeze_source="source",
            upcoming_release_date="2026-10-14",
            current_date=date(2026, 9, 28),
        )
        assert "2026-10-01 — upcoming" in future_display

    def test_resolved_contains_placeholder_rows_for_not_yet_known_values(self, mock_env):
        """Rows whose values are not known yet appear with a placeholder note so
        the table structure matches the Step 9 resolution guide metadata header."""
        with patch.object(mod, "list_version_dirs", return_value=["v3.5-ea.1"]):
            result = mod.resolve("3.5-ea.1")

        display = result["confirmation_display"]
        assert "| **Generated** | <set when the resolution guide is generated (step 9)> |" in display
        assert "| **Source CSV rows (raw, per-image)** | <set after the source CSV is fetched (step 4)> |" in display
        assert (
            "| **Total violations (deduplicated per image)** | <set after the violations are analyzed (step 6)> |"
            in display
        )
        assert "| **Source CSV generated** | <set after the source CSV is fetched (step 4)> |" in display
        assert "| **Source CSV** | <will be resolved after fetching the CSV file in the next steps> |" in display
        for placeholder in (
            "<set when the resolution guide is generated (step 9)>",
            "<will be resolved after fetching the CSV file in the next steps>",
            "<set after the source CSV is fetched (step 4)>",
            "<set after the violations are analyzed (step 6)>",
        ):
            assert display.count(placeholder) >= 1
        assert "| **Source CSV - supported locations** |" in display
        assert "prod/release_day/conforma-violations-report.csv" in display
        assert "- [prod/future/build_type_latest/conforma-violations-report.csv](" in display
        assert "location 1" not in display

    def test_placeholder_rows_keep_step9_row_order(self, mock_env):
        """Row order matches the Step 9 metadata header: Generated first, the
        Source CSV generated timestamp directly below the Source CSV row, then
        the source CSV statistics rows."""
        with patch.object(mod, "list_version_dirs", return_value=["v3.5-ea.1"]):
            result = mod.resolve("3.5-ea.1")

        display = result["confirmation_display"]
        generated_idx = display.index("| **Generated** |")
        user_requested_idx = display.index("| **User requested** |")
        source_csv_idx = display.index("| **Source CSV** |")
        generated_at_idx = display.index("| **Source CSV generated** |")
        rows_idx = display.index("| **Source CSV rows (raw, per-image)** |")
        total_idx = display.index("| **Total violations (deduplicated per image)** |")
        assert generated_idx < user_requested_idx < source_csv_idx < generated_at_idx
        assert source_csv_idx < generated_at_idx < rows_idx < total_idx

    def test_unresolved_context_placeholders_are_stable_and_angle_bracketed(self, mock_env):
        with patch.object(mod, "list_version_dirs", return_value=["v3.5-ea.1"]):
            display = mod.resolve("3.5-ea.1")["confirmation_display"]

        expected_rows = {
            "Generated": "<set when the resolution guide is generated (step 9)>",
            "Source CSV": "<will be resolved after fetching the CSV file in the next steps>",
            "Source CSV generated": "<set after the source CSV is fetched (step 4)>",
            "Source CSV rows (raw, per-image)": "<set after the source CSV is fetched (step 4)>",
            "Total violations (deduplicated per image)": "<set after the violations are analyzed (step 6)>",
        }
        for label, placeholder in expected_rows.items():
            assert f"| **{label}** | {placeholder} |" in display
            assert placeholder.startswith("<") and placeholder.endswith(">")

    def test_ambiguous_lists_all_candidates(self, mock_env):
        with patch.object(mod, "list_version_dirs", return_value=["v3.4", "v3.6-ea.1", "v3.6-ea.2"]):
            result = mod.resolve("3.6")

        display = result["confirmation_display"]
        assert "| 1 |" in display
        assert "| 2 |" in display
        assert "rhoai-3.6-ea.1" in display
        assert "rhoai-3.6-ea.2" in display

    def test_not_found_lists_available(self, mock_env):
        with patch.object(mod, "list_version_dirs", return_value=["v3.4", "v3.5"]):
            result = mod.resolve("9.9")

        display = result["confirmation_display"]
        assert "v3.4" in display
        assert "v3.5" in display
        assert "rhoai-tenant" in display
        assert "stone-stg-p01" in display


class TestBuildLinks:
    def test_cluster_console_includes_openshiftapps_domain(self):
        links = mod._build_links(
            cluster_domain="stone-stg-p01.hjvn.p1",
            policy_dir="config/stone-stg-p01.hjvn.p1/product/EnterpriseContractPolicy",
            gitlab_host="gitlab.test-corp.fake",
            gitlab_project="releng/konflux-release-data",
            policy_files=[],
            app_slug="rhoai",
        )
        assert links["cluster_console"] == "https://konflux-ui.apps.stone-stg-p01.hjvn.p1.openshiftapps.com/"

    def test_cluster_console_uses_ns_path_with_tenant_and_app(self):
        links = mod._build_links(
            cluster_domain="stone-stg-p01.hjvn.p1",
            policy_dir="config/stone-stg-p01.hjvn.p1/product/EnterpriseContractPolicy",
            gitlab_host="gitlab.test-corp.fake",
            gitlab_project="releng/konflux-release-data",
            policy_files=[],
            app_slug="rhoai",
            tenant="rhoai-tenant",
            konflux_app="rhoai-v3-5-ea-2",
        )
        assert links["cluster_console"] == (
            "https://konflux-ui.apps.stone-stg-p01.hjvn.p1.openshiftapps.com"
            "/ns/rhoai-tenant/applications/rhoai-v3-5-ea-2"
        )

    def test_cluster_console_not_set_without_domain(self):
        links = mod._build_links(
            cluster_domain="",
            policy_dir="config/test",
            gitlab_host="gitlab.example.com",
            gitlab_project="test/project",
            policy_files=[],
            app_slug="rhoai",
        )
        assert "cluster_console" not in links

    def test_policy_directory_link_is_omitted_without_policy_directory(self):
        links = mod._build_links(
            cluster_domain="stone-stg-p01.hjvn.p1",
            policy_dir="",
            gitlab_host="gitlab.example.com",
            gitlab_project="test/project",
            policy_files=["fbc-rhoai-prod.yaml"],
            app_slug="rhoai",
            environment="prod",
        )
        assert "policy_dir" not in links

    def test_policy_files_filtered_by_environment(self):
        all_files = [
            "fbc-rhoai-prod.yaml",
            "fbc-rhoai-stage.yaml",
            "registry-rhoai-chart-prod.yaml",
            "registry-rhoai-chart-stage.yaml",
            "registry-rhoai-prod.yaml",
            "registry-rhoai-stage.yaml",
        ]
        links = mod._build_links(
            cluster_domain="stone-stg-p01.hjvn.p1",
            policy_dir="config/stone-stg-p01.hjvn.p1/product/EnterpriseContractPolicy",
            gitlab_host="gitlab.test-corp.fake",
            gitlab_project="releng/konflux-release-data",
            policy_files=all_files,
            app_slug="rhoai",
            environment="prod",
        )
        names = [f["name"] for f in links["policy_files"]]
        assert names == [
            "fbc-rhoai-prod.yaml",
            "registry-rhoai-chart-prod.yaml",
            "registry-rhoai-prod.yaml",
        ]

    def test_policy_files_filtered_by_stage_environment(self):
        all_files = [
            "fbc-rhoai-prod.yaml",
            "fbc-rhoai-stage.yaml",
            "registry-rhoai-prod.yaml",
            "registry-rhoai-stage.yaml",
        ]
        links = mod._build_links(
            cluster_domain="stone-stg-p01.hjvn.p1",
            policy_dir="config/stone-stg-p01.hjvn.p1/product/EnterpriseContractPolicy",
            gitlab_host="gitlab.test-corp.fake",
            gitlab_project="releng/konflux-release-data",
            policy_files=all_files,
            app_slug="rhoai",
            environment="stage",
        )
        names = [f["name"] for f in links["policy_files"]]
        assert names == ["fbc-rhoai-stage.yaml", "registry-rhoai-stage.yaml"]

    def test_self_service_files_included_in_links(self):
        links = mod._build_links(
            cluster_domain="stone-stg-p01.hjvn.p1",
            policy_dir="config/stone-stg-p01.hjvn.p1/product/EnterpriseContractPolicy",
            gitlab_host="gitlab.test-corp.fake",
            gitlab_project="releng/konflux-release-data",
            policy_files=["fbc-rhoai-stage.yaml", "registry-rhoai-stage.yaml"],
            app_slug="rhoai",
            environment="stage",
            self_service_files=["fbc-rhoai-stage.yaml", "registry-rhoai-stage.yaml"],
        )
        assert "self_service_exception_files" in links
        ss_names = [f["name"] for f in links["self_service_exception_files"]]
        assert ss_names == ["fbc-rhoai-stage.yaml", "registry-rhoai-stage.yaml"]
        for f in links["self_service_exception_files"]:
            assert "/exceptions/" in f["url"]

    def test_self_service_files_empty_when_none_provided(self):
        links = mod._build_links(
            cluster_domain="stone-stg-p01.hjvn.p1",
            policy_dir="config/stone-stg-p01.hjvn.p1/product/EnterpriseContractPolicy",
            gitlab_host="gitlab.test-corp.fake",
            gitlab_project="releng/konflux-release-data",
            policy_files=["fbc-rhoai-stage.yaml"],
            app_slug="rhoai",
            environment="stage",
        )
        assert "self_service_exception_files" not in links

    def test_policy_files_unfiltered_without_environment(self):
        all_files = [
            "fbc-rhoai-prod.yaml",
            "fbc-rhoai-stage.yaml",
            "registry-rhoai-prod.yaml",
            "registry-rhoai-stage.yaml",
        ]
        links = mod._build_links(
            cluster_domain="stone-stg-p01.hjvn.p1",
            policy_dir="config/stone-stg-p01.hjvn.p1/product/EnterpriseContractPolicy",
            gitlab_host="gitlab.test-corp.fake",
            gitlab_project="releng/konflux-release-data",
            policy_files=all_files,
            app_slug="rhoai",
        )
        names = [f["name"] for f in links["policy_files"]]
        assert len(names) == 4


# ---------------------------------------------------------------------------
# create_rundir tests
# ---------------------------------------------------------------------------


class TestCreateRundir:
    def test_creates_timestamped_directory(self, tmp_path):
        rundir = mod.create_rundir(str(tmp_path))
        assert tmp_path in __import__("pathlib").Path(rundir).parents
        assert __import__("pathlib").Path(rundir).is_dir()

    def test_directory_name_is_timestamp_format(self, tmp_path):
        rundir = mod.create_rundir(str(tmp_path))
        dirname = __import__("pathlib").Path(rundir).name
        import re

        assert re.match(r"^\d{8}-\d{6}$", dirname)

    def test_creates_parent_directories(self, tmp_path):
        nested = tmp_path / "a" / "b"
        rundir = mod.create_rundir(str(nested))
        assert __import__("pathlib").Path(rundir).is_dir()


# ---------------------------------------------------------------------------
# --output-dir integration tests
# ---------------------------------------------------------------------------


class TestOutputDir:
    def test_resolved_creates_rundir_and_saves_context(self, mock_env, tmp_path):
        with patch.object(mod, "list_version_dirs", return_value=["v3.4"]):
            result = mod.resolve("3.4")

        assert result["status"] == "resolved"

        rundir = mod.create_rundir(str(tmp_path))
        result["rundir"] = rundir
        conforma_context_ops.create(
            Path(rundir),
            {
                "application": {
                    "name": "rhoai",
                    "release": result["release"],
                    "version": "3.4",
                    "konflux_app": result.get("konflux_app", "rhoai-v3-4"),
                },
                "environment": result.get("environment", "prod"),
            },
        )

        ctx = conforma_context_ops.load(Path(rundir))
        assert ctx["application"]["release"] == "rhoai-3.4"

    def test_rundir_key_in_output(self, mock_env, tmp_path):
        with patch.object(mod, "list_version_dirs", return_value=["v3.4"]):
            result = mod.resolve("3.4")

        rundir = mod.create_rundir(str(tmp_path))
        result["rundir"] = rundir

        assert "rundir" in result
        assert str(tmp_path) in result["rundir"]

    def test_not_resolved_skips_rundir(self, mock_env):
        with patch.object(mod, "list_version_dirs", return_value=["v3.4"]):
            result = mod.resolve("9.9")

        assert result["status"] == "not_found"
        assert "rundir" not in result

    def test_main_with_output_dir(self, mock_env, tmp_path, monkeypatch, capsys):
        monkeypatch.setenv("CONFORMA_WORKDIR", str(tmp_path / "conforma-work"))
        with patch.object(mod, "list_version_dirs", return_value=["v3.4"]):
            with patch("sys.argv", ["prog", "--query", "3.4", "--output-dir", str(tmp_path)]):
                exit_code = mod.main()

        assert exit_code == 0
        stdout = capsys.readouterr().out
        output = json.loads(stdout)
        assert output["status"] == "resolved"
        assert "rundir" in output

        rundir = Path(output["rundir"])
        assert rundir.is_dir()
        assert (rundir / "context.yaml").is_file()
        ctx = conforma_context_ops.load(rundir)
        assert ctx["application"]["release"] == "rhoai-3.4"

    def test_main_with_environment_flag(self, mock_env, tmp_path, monkeypatch, capsys):
        monkeypatch.setenv("CONFORMA_WORKDIR", str(tmp_path / "conforma-work"))
        with patch.object(mod, "list_version_dirs", return_value=["v3.4"]):
            with patch("sys.argv", ["prog", "--query", "3.4", "--environment", "stage", "--output-dir", str(tmp_path)]):
                exit_code = mod.main()

        assert exit_code == 0
        stdout = capsys.readouterr().out
        output = json.loads(stdout)
        assert output["environment"] == "stage"

    def test_main_without_output_dir_creates_rundir(self, mock_env, tmp_path, monkeypatch, capsys):
        monkeypatch.setenv("CONFORMA_WORKDIR", str(tmp_path))
        with patch.object(mod, "list_version_dirs", return_value=["v3.4"]):
            with patch("sys.argv", ["prog", "--query", "3.4"]):
                exit_code = mod.main()

        assert exit_code == 0
        stdout = capsys.readouterr().out
        output = json.loads(stdout)
        assert "rundir" in output
        rundir = Path(output["rundir"])
        assert rundir.is_dir()
        assert (rundir / "context.yaml").is_file()

    def test_reuses_existing_rundir(self, mock_env, tmp_path, monkeypatch, capsys):
        monkeypatch.setenv("CONFORMA_WORKDIR", str(tmp_path / "conforma-work"))
        rundir = tmp_path / "20260629-143854"
        rundir.mkdir()
        conforma_context_ops.create(rundir, {})

        with patch.object(mod, "list_version_dirs", return_value=["v3.4"]):
            with patch("sys.argv", ["prog", "--query", "3.4", "--output-dir", str(rundir)]):
                exit_code = mod.main()

        assert exit_code == 0
        stdout = capsys.readouterr().out
        output = json.loads(stdout)
        assert output["rundir"] == str(rundir)
        assert not list(p for p in rundir.iterdir() if p.is_dir())

    def test_main_error_status_persists_result_in_output_dir(self, mock_env, tmp_path, capsys):
        with patch.object(mod, "list_version_dirs", return_value=["v3.4"]):
            with patch("sys.argv", ["prog", "--query", "9.9", "--output-dir", str(tmp_path)]):
                exit_code = mod.main()

        assert exit_code == 1
        output = json.loads(capsys.readouterr().out)
        rundir = Path(output["rundir"])
        ctx = yaml.safe_load((rundir / "context.yaml").read_text())
        assert ctx["steps"]["resolve"]["result"]["status"] == "not_found"
        assert "Version Not Found" in ctx["steps"]["resolve"]["result"]["confirmation_display"]

    def test_main_error_reuses_existing_output_directory_context(self, mock_env, tmp_path, capsys):
        conforma_context_ops.create(tmp_path, {})
        with patch.object(mod, "list_version_dirs", return_value=["v3.4"]):
            with patch("sys.argv", ["prog", "--query", "9.9", "--output-dir", str(tmp_path)]):
                exit_code = mod.main()

        assert exit_code == 1
        output = json.loads(capsys.readouterr().out)
        assert output["rundir"] == str(tmp_path)


# ---------------------------------------------------------------------------
# context.yaml and .conforma-active symlink
# ---------------------------------------------------------------------------


class TestContextYaml:
    def test_context_yaml_contains_application_data(self, mock_env, tmp_path, monkeypatch, capsys):
        monkeypatch.setenv("CONFORMA_WORKDIR", str(tmp_path))
        with patch.object(mod, "list_version_dirs", return_value=["v3.5-ea.1"]):
            with patch("sys.argv", ["prog", "--query", "3.5-ea.1"]):
                mod.main()

        stdout = capsys.readouterr().out
        output = json.loads(stdout)
        rundir = Path(output["rundir"])
        ctx = yaml.safe_load((rundir / "context.yaml").read_text())
        assert ctx["application"]["name"] == "rhoai"
        assert ctx["application"]["version"] == "3.5-ea.1"
        assert ctx["application"]["release"] == "rhoai-3.5-ea.1"
        assert ctx["application"]["konflux_app"] == "rhoai-v3-5-ea-1"

    def test_context_yaml_contains_environment(self, mock_env, tmp_path, monkeypatch, capsys):
        monkeypatch.setenv("CONFORMA_WORKDIR", str(tmp_path))
        with patch.object(mod, "list_version_dirs", return_value=["v3.4"]):
            with patch("sys.argv", ["prog", "--query", "stage 3.4"]):
                mod.main()

        stdout = capsys.readouterr().out
        output = json.loads(stdout)
        rundir = Path(output["rundir"])
        ctx = yaml.safe_load((rundir / "context.yaml").read_text())
        assert ctx["environment"] == "stage"

    def test_context_yaml_contains_resolve_section(self, mock_env, tmp_path, monkeypatch, capsys):
        monkeypatch.setenv("CONFORMA_WORKDIR", str(tmp_path))
        monkeypatch.setenv("KONFLUX_CONFORMA_POLICY_FILES", "fbc-rhoai-prod.yaml,registry-rhoai-prod.yaml")
        with patch.object(mod, "list_version_dirs", return_value=["v3.4"]):
            with patch("sys.argv", ["prog", "--query", "3.4"]):
                mod.main()

        stdout = capsys.readouterr().out
        output = json.loads(stdout)
        rundir = Path(output["rundir"])
        ctx = yaml.safe_load((rundir / "context.yaml").read_text())
        assert ctx["resolve"]["version_dir"] == "v3.4"
        assert ctx["resolve"]["cluster_domain"] == "stone-stg-p01.hjvn.p1"
        assert ctx["resolve"]["tenant"] == "rhoai-tenant"
        assert "fbc-rhoai-prod.yaml" in ctx["resolve"]["policy_files"]

    def test_context_yaml_has_run_section(self, mock_env, tmp_path, monkeypatch, capsys):
        monkeypatch.setenv("CONFORMA_WORKDIR", str(tmp_path))
        with patch.object(mod, "list_version_dirs", return_value=["v3.4"]):
            with patch("sys.argv", ["prog", "--query", "3.4"]):
                mod.main()

        stdout = capsys.readouterr().out
        output = json.loads(stdout)
        rundir = Path(output["rundir"])
        ctx = yaml.safe_load((rundir / "context.yaml").read_text())
        assert "run" in ctx
        assert "created_at" in ctx["run"]
        assert "run_dir" in ctx["run"]

    def test_context_yaml_contains_complete_resolver_result(self, mock_env, tmp_path, monkeypatch, capsys):
        monkeypatch.setenv("CONFORMA_WORKDIR", str(tmp_path))
        with patch.object(mod, "list_version_dirs", return_value=["v3.4"]):
            with patch("sys.argv", ["prog", "--query", "3.4"]):
                mod.main()

        stdout = capsys.readouterr().out
        output = json.loads(stdout)
        rundir = Path(output["rundir"])
        ctx = yaml.safe_load((rundir / "context.yaml").read_text())
        result = ctx["steps"]["resolve"]["result"]
        assert result["status"] == "resolved"
        assert result["confirmation_display"]
        assert result["question_text"] == output["question_text"]
        assert result["question_options"] == output["question_options"]


class TestConformaActiveSymlink:
    def test_symlink_created_on_resolve(self, mock_env, tmp_path, monkeypatch, capsys):
        monkeypatch.setenv("CONFORMA_WORKDIR", str(tmp_path))
        with patch.object(mod, "list_version_dirs", return_value=["v3.4"]):
            with patch("sys.argv", ["prog", "--query", "3.4"]):
                mod.main()

        link = tmp_path / conforma_context_ops.ACTIVE_LINK
        assert link.is_symlink()
        stdout = capsys.readouterr().out
        output = json.loads(stdout)
        assert link.resolve() == Path(output["rundir"]).resolve()

    def test_symlink_not_created_on_error(self, mock_env, tmp_path, monkeypatch, capsys):
        monkeypatch.setenv("CONFORMA_WORKDIR", str(tmp_path))
        with patch.object(mod, "list_version_dirs", return_value=["v3.4"]):
            with patch("sys.argv", ["prog", "--query", "9.9"]):
                mod.main()

        link = tmp_path / conforma_context_ops.ACTIVE_LINK
        assert not link.exists()


# ---------------------------------------------------------------------------
# policy_files in resolve output
# ---------------------------------------------------------------------------


class TestPolicyFilesInResult:
    def test_resolved_includes_filtered_policy_files(self, mock_env, monkeypatch):
        monkeypatch.setenv(
            "KONFLUX_CONFORMA_POLICY_FILES", "fbc-rhoai-prod.yaml,fbc-rhoai-stage.yaml,registry-rhoai-prod.yaml"
        )
        with patch.object(mod, "list_version_dirs", return_value=["v3.4"]):
            result = mod.resolve("3.4")

        assert result["status"] == "resolved"
        assert "policy_files" in result
        assert result["policy_files"] == ["fbc-rhoai-prod.yaml", "registry-rhoai-prod.yaml"]

    def test_policy_files_filtered_by_stage(self, mock_env, monkeypatch):
        monkeypatch.setenv("KONFLUX_CONFORMA_POLICY_FILES", "fbc-rhoai-prod.yaml,fbc-rhoai-stage.yaml")
        with patch.object(mod, "list_version_dirs", return_value=["v3.4"]):
            result = mod.resolve("stage 3.4")

        assert result["policy_files"] == ["fbc-rhoai-stage.yaml"]

    def test_policy_files_empty_when_no_env(self, mock_env, monkeypatch):
        monkeypatch.delenv("KONFLUX_CONFORMA_POLICY_FILES", raising=False)
        with patch.object(mod, "list_version_dirs", return_value=["v3.4"]):
            result = mod.resolve("3.4")

        assert result["status"] == "error"
        assert "No environment-specific Conforma policy files" in result["confirmation_display"]


# ---------------------------------------------------------------------------
# upcoming_release_date in resolve output
# ---------------------------------------------------------------------------


class TestUpcomingReleaseDate:
    @pytest.fixture(autouse=True)
    def mock_env(self, monkeypatch):
        monkeypatch.setenv("KONFLUX_CLUSTER_DOMAIN", "stone-stg-p01.hjvn.p1")
        monkeypatch.setenv("KONFLUX_TENANT", "rhoai-tenant")
        monkeypatch.setenv("KONFLUX_CONFORMA_POLICY_DIR", "config/x/product/EnterpriseContractPolicy")
        monkeypatch.setenv("GITLAB_HOST", "gitlab.corp.internal")
        monkeypatch.setenv("GITLAB_TOKEN", "fake")
        monkeypatch.setenv("KONFLUX_CONFORMA_POLICY_FILES", "fbc-rhoai-prod.yaml,registry-rhoai-prod.yaml")
        monkeypatch.setenv("KONFLUX_SELF_SERVICE_FILES", "fbc-rhoai-prod.yaml,registry-rhoai-prod.yaml")

    @pytest.fixture(autouse=True)
    def _clear_release_data_cache(self):
        mod.release_dates._release_data_cache = None
        yield
        mod.release_dates._release_data_cache = None

    def test_resolved_result_includes_upcoming_release_date(self):
        with (
            patch.object(mod, "list_version_dirs", return_value=["v3.5"]),
            patch.object(
                mod.release_dates,
                "_fetch_release_data",
                return_value=_release_data(
                    _release_record(
                        "rhoai-3.5",
                        [{"type": "release", "date_start": "2026-08-15", "version": "3.5", "upcoming": True}],
                    )
                ),
            ),
        ):
            result = mod.resolve("3.5")

        assert result["status"] == "resolved"
        assert result["upcoming_release_date"] == "2026-08-15"

    def test_confirmation_display_contains_upcoming_release_date(self):
        with (
            patch.object(mod, "list_version_dirs", return_value=["v3.5"]),
            patch.object(
                mod.release_dates,
                "_fetch_release_data",
                return_value=_release_data(
                    _release_record(
                        "rhoai-3.5",
                        [{"type": "release", "date_start": "2026-08-15", "version": "3.5", "upcoming": True}],
                    )
                ),
            ),
        ):
            result = mod.resolve("3.5")

        assert "Release date (RHOAI 3.5)" in result["confirmation_display"]
        assert "Upcoming release date (RHOAI 3.5)" not in result["confirmation_display"]
        assert "2026-08-15" in result["confirmation_display"]
        assert "based on [rhai-release-data.yaml]" in result["confirmation_display"]
        assert "Product Pages" in result["confirmation_display"]

    def test_release_data_fetch_failure_returns_explicit_error(self):
        with (
            patch.object(mod, "list_version_dirs", return_value=["v3.5"]),
            patch.object(mod.release_dates, "_fetch_release_data", return_value=None),
        ):
            result = mod.resolve("3.5")

        assert result["status"] == "error"
        assert "Release data lookup failed" in result["confirmation_display"]
        assert "must contain a releases list" in result["confirmation_display"]


# ---------------------------------------------------------------------------
# code_freeze_date in resolve output
# ---------------------------------------------------------------------------


class TestCodeFreezeDate:
    @pytest.fixture(autouse=True)
    def mock_env(self, monkeypatch):
        monkeypatch.setenv("KONFLUX_CLUSTER_DOMAIN", "stone-stg-p01.hjvn.p1")
        monkeypatch.setenv("KONFLUX_TENANT", "rhoai-tenant")
        monkeypatch.setenv("KONFLUX_CONFORMA_POLICY_DIR", "config/x/product/EnterpriseContractPolicy")
        monkeypatch.setenv("GITLAB_HOST", "gitlab.corp.internal")
        monkeypatch.setenv("GITLAB_TOKEN", "fake")
        monkeypatch.setenv("KONFLUX_CONFORMA_POLICY_FILES", "fbc-rhoai-prod.yaml,registry-rhoai-prod.yaml")
        monkeypatch.setenv("KONFLUX_SELF_SERVICE_FILES", "fbc-rhoai-prod.yaml,registry-rhoai-prod.yaml")

    @pytest.fixture(autouse=True)
    def _clear_release_data_cache(self):
        mod.release_dates._release_data_cache = None
        yield
        mod.release_dates._release_data_cache = None

    def test_resolved_result_includes_code_freeze_date(self):
        with (
            patch.object(mod, "list_version_dirs", return_value=["v3.5"]),
            patch.object(
                mod.release_dates,
                "_fetch_release_data",
                return_value=_release_data(
                    _release_record(
                        "rhoai-3.5",
                        [
                            {"type": "release", "date_start": "2026-08-20", "version": "3.5", "upcoming": True},
                            {"type": "code_freeze", "date_start": "2026-07-24", "version": "3.5", "upcoming": False},
                        ],
                    )
                ),
            ),
        ):
            result = mod.resolve("3.5")

        assert result["status"] == "resolved"
        assert result["code_freeze_date"] == "2026-07-24"

    def test_confirmation_display_contains_code_freeze_date(self):
        with (
            patch.object(mod, "list_version_dirs", return_value=["v3.5"]),
            patch.object(
                mod.release_dates,
                "_fetch_release_data",
                return_value=_release_data(
                    _release_record(
                        "rhoai-3.5",
                        [
                            {"type": "release", "date_start": "2026-08-20", "version": "3.5", "upcoming": True},
                            {"type": "code_freeze", "date_start": "2026-07-24", "version": "3.5", "upcoming": False},
                        ],
                    )
                ),
            ),
        ):
            result = mod.resolve("3.5")

        assert "Code freeze (RHOAI 3.5)" in result["confirmation_display"]
        assert "2026-07-24" in result["confirmation_display"]
        assert "based on [rhai-release-data.yaml]" in result["confirmation_display"]
        assert "Product Pages" in result["confirmation_display"]

    def test_release_data_failure_stops_workflow_before_date_rendering(self):
        with (
            patch.object(mod, "list_version_dirs", return_value=["v3.5"]),
            patch.object(mod.release_dates, "_fetch_release_data", return_value=None),
        ):
            result = mod.resolve("3.5")

        assert result["status"] == "error"
        assert "Release data lookup failed" in result["confirmation_display"]

    def test_code_freeze_after_upcoming_release_shows_already_passed(self):
        with (
            patch.object(mod, "list_version_dirs", return_value=["v3.3"]),
            patch.object(
                mod.release_dates,
                "_fetch_release_data",
                return_value=_release_data(
                    _release_record(
                        "rhoai-3.3",
                        [
                            {"type": "release", "date_start": "2026-07-09", "version": "3.3", "upcoming": True},
                            {"type": "code_freeze", "date_start": "2026-07-31", "version": "3.3", "upcoming": False},
                        ],
                    )
                ),
            ),
        ):
            result = mod.resolve("3.3")

        assert result["code_freeze_date"] == "2026-07-31"
        assert result["code_freeze_already_passed"] is True
        display = result["confirmation_display"]
        assert "2026-07-31 — already passed" in display

    def test_code_freeze_none_with_upcoming_release_shows_unknown_reason(self):
        with (
            patch.object(mod, "list_version_dirs", return_value=["v3.3"]),
            patch.object(
                mod.release_dates,
                "_fetch_release_data",
                return_value=_release_data(
                    _release_record(
                        "rhoai-3.3",
                        [{"type": "release", "date_start": "2026-07-09", "version": "3.3", "upcoming": True}],
                    )
                ),
            ),
        ):
            result = mod.resolve("3.3")

        assert result["status"] == "resolved"
        assert result["code_freeze_date"] is None
        assert result["code_freeze_already_passed"] is False
        display = result["confirmation_display"]
        assert "Unknown — no code_freeze milestone was found for 3.3 in [rhai-release-data.yaml]" in display
        assert (
            "https://github.com/red-hat-data-services/rhods-devops-infra/blob/main/src/config/rhai-release-data.yaml"
            in display
        )

    def test_code_freeze_before_upcoming_release_is_relevant(self):
        with (
            patch.object(mod, "list_version_dirs", return_value=["v3.5"]),
            patch.object(
                mod.release_dates,
                "_fetch_release_data",
                return_value=_release_data(
                    _release_record(
                        "rhoai-3.5",
                        [
                            {"type": "release", "date_start": "2026-08-20", "version": "3.5", "upcoming": True},
                            {"type": "code_freeze", "date_start": "2026-07-24", "version": "3.5", "upcoming": False},
                        ],
                    )
                ),
            ),
        ):
            result = mod.resolve("3.5")

        assert result["code_freeze_date"] == "2026-07-24"
        assert result["code_freeze_already_passed"] is True
        assert "2026-07-24 — already passed" in result["confirmation_display"]


# ---------------------------------------------------------------------------
# Context.yaml query fallback
# ---------------------------------------------------------------------------


class TestQueryFromContext:
    """Verify that main() reads user_query from context.yaml when --query is omitted."""

    def test_reads_query_from_context_yaml(self, tmp_path, monkeypatch):

        import conforma_context_ops as ctx

        monkeypatch.setenv("CONFORMA_WORKDIR", str(tmp_path))
        run_dir = tmp_path / "run1"
        ctx.create(run_dir, {"user_query": "rhoai-3.5"})
        ctx.set_active(run_dir)

        monkeypatch.setattr("sys.argv", ["resolve_release_context.py"])
        with patch.object(mod, "resolve", return_value={"status": "ambiguous"}) as mock_resolve:
            mod.main()
        mock_resolve.assert_called_once()
        assert mock_resolve.call_args[0][0] == "rhoai-3.5"

    def test_cli_query_overrides_context(self, tmp_path, monkeypatch):
        import conforma_context_ops as ctx

        monkeypatch.setenv("CONFORMA_WORKDIR", str(tmp_path))
        run_dir = tmp_path / "run1"
        ctx.create(run_dir, {"user_query": "rhoai-3.5"})
        ctx.set_active(run_dir)

        monkeypatch.setattr("sys.argv", ["resolve_release_context.py", "--query", "rhoai-3.4"])
        with patch.object(mod, "resolve", return_value={"status": "ambiguous"}) as mock_resolve:
            mod.main()
        mock_resolve.assert_called_once()
        assert mock_resolve.call_args[0][0] == "rhoai-3.4"

    def test_fails_without_query_or_context(self, tmp_path, monkeypatch):
        monkeypatch.setenv("CONFORMA_WORKDIR", str(tmp_path))
        monkeypatch.setattr("sys.argv", ["resolve_release_context.py"])
        with pytest.raises(SystemExit) as exc_info:
            mod.main()
        assert exc_info.value.code != 0
