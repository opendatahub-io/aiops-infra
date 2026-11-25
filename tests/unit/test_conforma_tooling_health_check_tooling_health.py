"""Unit tests for check_tooling_health.py."""

from __future__ import annotations

import json
import runpy
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

import pytest

import check_tooling_health
import conforma_context_ops


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


SAMPLE_CATALOG = {
    "tools": [
        {
            "id": "conforma-reporter",
            "name": "conforma-reporter GitHub Action",
            "repo": "red-hat-data-services/conforma-reporter",
            "workflow_file": "conforma-reporter.yaml",
            "expected_schedule": "daily",
            "max_acceptable_age_hours": 72,
            "failure_modes": [
                {
                    "id": "auth_expired",
                    "title": "GitHub token or Konflux credentials expired",
                    "symptoms": ["Bad credentials", "401 Unauthorized"],
                    "classification": {
                        "severity": "high",
                        "typical_owner": "devops",
                        "auto_recoverable": False,
                    },
                    "remediation": [
                        {"action": "Rotate credentials"},
                    ],
                },
                {
                    "id": "ec_policy_timeout",
                    "title": "Enterprise Contract evaluation timed out",
                    "symptoms": ["context deadline exceeded"],
                    "classification": {
                        "severity": "medium",
                        "typical_owner": "konflux_team",
                        "auto_recoverable": True,
                    },
                    "remediation": [
                        {"action": "Re-run the workflow"},
                    ],
                },
                {
                    "id": "unknown_failure",
                    "title": "Unclassified workflow failure",
                    "symptoms": [],
                    "classification": {
                        "severity": "medium",
                        "typical_owner": "devops",
                        "auto_recoverable": False,
                    },
                    "remediation": [
                        {"action": "Inspect logs"},
                    ],
                },
            ],
        }
    ]
}


def _make_run(
    run_id,
    status="completed",
    conclusion="success",
    created="2026-06-17T10:00:00Z",
    updated="2026-06-17T10:05:00Z",
    release="rhoai-3.5-ea.1",
    environment="prod",
):
    return {
        "id": run_id,
        "status": status,
        "conclusion": conclusion,
        "created_at": created,
        "updated_at": updated,
        "html_url": f"https://github.com/org/repo/actions/runs/{run_id}",
        "head_sha": "abc123def456",
        "head_branch": "main",
        "run_attempt": 1,
        "display_title": f"Conforma Reporter (target env: {environment}): {release} (nightly)",
    }


def _api_response(runs, status_code=200):
    resp = MagicMock(status_code=status_code)
    resp.json.return_value = {"workflow_runs": runs}
    resp.text = json.dumps({"workflow_runs": runs})
    return resp


# ---------------------------------------------------------------------------
# Health classification tests
# ---------------------------------------------------------------------------


class TestClassifyHealth:
    @staticmethod
    def _now():
        return datetime(2026, 6, 20, 12, 0, tzinfo=timezone.utc)

    def test_healthy_latest_success(self):
        runs = [
            check_tooling_health._parse_run(_make_run(1, conclusion="success")),
        ]
        health = check_tooling_health._classify_health(runs)
        assert health["status"] == "healthy"
        assert health["consecutive_failures"] == 0
        assert health["last_success"]["id"] == 1

    def test_unhealthy_latest_failure(self):
        runs = [
            check_tooling_health._parse_run(_make_run(3, conclusion="failure")),
            check_tooling_health._parse_run(_make_run(2, conclusion="failure")),
            check_tooling_health._parse_run(_make_run(1, conclusion="success")),
        ]
        health = check_tooling_health._classify_health(runs)
        assert health["status"] == "unhealthy"
        assert health["consecutive_failures"] == 2
        assert health["last_success"]["id"] == 1

    def test_unhealthy_cancelled(self):
        runs = [
            check_tooling_health._parse_run(_make_run(1, conclusion="cancelled")),
        ]
        health = check_tooling_health._classify_health(runs)
        assert health["status"] == "unhealthy"
        assert "cancelled" in health["reason"]

    def test_in_progress(self):
        runs = [
            check_tooling_health._parse_run(_make_run(2, status="in_progress", conclusion=None)),
            check_tooling_health._parse_run(_make_run(1, conclusion="success")),
        ]
        health = check_tooling_health._classify_health(runs)
        assert health["status"] == "in_progress"
        assert health["in_progress_run"]["id"] == 2
        assert health["last_success"]["id"] == 1

    def test_no_runs(self):
        health = check_tooling_health._classify_health([])
        assert health["status"] == "no_runs"
        assert health["last_success"] is None

    def test_all_failures_no_success(self):
        runs = [
            check_tooling_health._parse_run(_make_run(3, conclusion="failure")),
            check_tooling_health._parse_run(_make_run(2, conclusion="failure")),
            check_tooling_health._parse_run(_make_run(1, conclusion="failure")),
        ]
        health = check_tooling_health._classify_health(runs)
        assert health["status"] == "unhealthy"
        assert health["consecutive_failures"] == 3
        assert health["last_success"] is None

    def test_count_skips_non_completed_runs(self):
        runs = [
            {"status": "in_progress", "conclusion": None},
            {"status": "completed", "conclusion": "failure"},
            {"status": "completed", "conclusion": "success"},
        ]
        assert check_tooling_health._count_consecutive_failures(runs) == 1

    def test_recent_completed_run_is_fresh_at_72_hour_boundary(self):
        now = self._now()
        run = check_tooling_health._parse_run(
            _make_run(1, updated=(now - timedelta(hours=72)).isoformat().replace("+00:00", "Z"))
        )

        health = check_tooling_health._classify_health([run], now=now)

        assert health["status"] == "healthy"
        assert health["recent_run_within_window"] is True
        assert health["recent_run_cutoff"] == "2026-06-17T12:00:00Z"

    def test_completed_run_older_than_72_hours_is_stale(self):
        now = self._now()
        run = check_tooling_health._parse_run(
            _make_run(1, updated=(now - timedelta(hours=72, seconds=1)).isoformat().replace("+00:00", "Z"))
        )

        health = check_tooling_health._classify_health([run], now=now)

        assert health["recent_run_within_window"] is False

    def test_recent_in_progress_run_uses_created_timestamp(self):
        now = self._now()
        run = check_tooling_health._parse_run(
            _make_run(
                1,
                status="in_progress",
                conclusion=None,
                created=(now - timedelta(hours=1)).isoformat().replace("+00:00", "Z"),
                updated="",
            )
        )

        health = check_tooling_health._classify_health([run], now=now)

        assert health["status"] == "in_progress"
        assert health["recent_run_within_window"] is True

    def test_old_in_progress_run_is_stale_even_with_recent_update(self):
        now = self._now()
        run = check_tooling_health._parse_run(
            _make_run(
                1,
                status="in_progress",
                conclusion=None,
                created=(now - timedelta(hours=72, seconds=1)).isoformat().replace("+00:00", "Z"),
                updated=(now - timedelta(hours=1)).isoformat().replace("+00:00", "Z"),
            )
        )

        health = check_tooling_health._classify_health([run], now=now)

        assert health["status"] == "in_progress"
        assert health["recent_run_within_window"] is False

    def test_invalid_run_timestamp_is_stale(self):
        run = check_tooling_health._parse_run(_make_run(1, updated="not-a-timestamp"))

        health = check_tooling_health._classify_health([run], now=self._now())

        assert health["recent_run_within_window"] is False

    def test_missing_run_timestamp_is_stale(self):
        assert check_tooling_health._run_is_recent({}, self._now(), timedelta(days=3)) is False

    def test_non_string_run_timestamp_is_stale(self):
        run = {"status": "completed", "updated_at": 12345}

        assert check_tooling_health._run_is_recent(run, self._now(), timedelta(days=3)) is False

    def test_naive_run_timestamp_is_treated_as_utc(self):
        run = check_tooling_health._parse_run(_make_run(1, updated="2026-06-20T11:00:00"))

        health = check_tooling_health._classify_health([run], now=self._now())

        assert health["recent_run_within_window"] is True


# ---------------------------------------------------------------------------
# Symptom matching tests
# ---------------------------------------------------------------------------


class TestClassifyFailure:
    def test_matches_auth_expired(self):
        tool_config = SAMPLE_CATALOG["tools"][0]
        result = check_tooling_health.classify_failure("Error: Bad credentials for token", tool_config)
        assert result is not None
        assert result["id"] == "auth_expired"

    def test_matches_ec_timeout(self):
        tool_config = SAMPLE_CATALOG["tools"][0]
        result = check_tooling_health.classify_failure("context deadline exceeded while waiting for EC", tool_config)
        assert result is not None
        assert result["id"] == "ec_policy_timeout"

    def test_falls_back_to_unknown(self):
        tool_config = SAMPLE_CATALOG["tools"][0]
        result = check_tooling_health.classify_failure("some completely new error", tool_config)
        assert result is not None
        assert result["id"] == "unknown_failure"

    def test_case_insensitive_match(self):
        tool_config = SAMPLE_CATALOG["tools"][0]
        result = check_tooling_health.classify_failure("ERROR: BAD CREDENTIALS", tool_config)
        assert result is not None
        assert result["id"] == "auth_expired"

    def test_skips_empty_symptoms_and_returns_none_without_unknown(self):
        config = {"failure_modes": [{"id": "empty", "symptoms": []}]}
        assert check_tooling_health.classify_failure("anything", config) is None


class TestCatalogAndLookup:
    def test_missing_catalog_returns_empty_tools(self, tmp_path):
        assert check_tooling_health.load_catalog(tmp_path / "missing.yaml") == {"tools": []}

    def test_empty_catalog_file_returns_empty_tools(self, tmp_path):
        path = tmp_path / "catalog.yaml"
        path.write_text("", encoding="utf-8")
        assert check_tooling_health.load_catalog(path) == {"tools": []}

    def test_get_tool_config_returns_match_or_none(self):
        catalog = {"tools": [{"id": "first"}, {"id": "second"}]}
        assert check_tooling_health._get_tool_config(catalog, "second")["id"] == "second"
        assert check_tooling_health._get_tool_config(catalog, "missing") is None


# ---------------------------------------------------------------------------
# API integration tests
# ---------------------------------------------------------------------------


class TestFetchWorkflowRuns:
    @patch("check_tooling_health.requests.get")
    def test_success(self, mock_get):
        runs = [_make_run(1, release="rhoai-3.5"), _make_run(2, release="rhoai-3.5")]
        mock_get.return_value = _api_response(runs)

        result = check_tooling_health._fetch_workflow_runs(
            "org/repo", "workflow.yaml", "rhoai-3.5", 5, "token123", "prod"
        )
        assert "runs" in result
        assert len(result["runs"]) == 2

    @patch("check_tooling_health.requests.get")
    def test_filters_by_release_in_display_title(self, mock_get):
        runs = [
            _make_run(1, release="rhoai-3.5-ea.2"),
            _make_run(2, release="rhoai-3.4"),
            _make_run(3, release="rhoai-3.5-ea.2"),
            _make_run(4, release="rhoai-3.3"),
        ]
        mock_get.return_value = _api_response(runs)

        result = check_tooling_health._fetch_workflow_runs(
            "org/repo", "workflow.yaml", "rhoai-3.5-ea.2", 5, "token123", "prod"
        )
        assert "runs" in result
        assert len(result["runs"]) == 2
        assert all("rhoai-3.5-ea.2" in r["display_title"] for r in result["runs"])

    @patch("check_tooling_health.requests.get")
    def test_no_matching_runs_returns_empty(self, mock_get):
        runs = [_make_run(1, release="rhoai-3.4"), _make_run(2, release="rhoai-3.3")]
        mock_get.return_value = _api_response(runs)

        result = check_tooling_health._fetch_workflow_runs(
            "org/repo", "workflow.yaml", "rhoai-3.5-ea.2", 5, "token123", "prod"
        )
        assert "runs" in result
        assert len(result["runs"]) == 0

    @patch("check_tooling_health.requests.get")
    def test_filters_by_environment(self, mock_get):
        runs = [
            _make_run(1, release="rhoai-3.5-ea.2", environment="prod"),
            _make_run(2, release="rhoai-3.5-ea.2", environment="stage"),
            _make_run(3, release="rhoai-3.5-ea.2", environment="prod"),
            _make_run(4, release="rhoai-3.5-ea.2", environment="stage"),
        ]
        mock_get.return_value = _api_response(runs)

        result = check_tooling_health._fetch_workflow_runs(
            "org/repo",
            "workflow.yaml",
            "rhoai-3.5-ea.2",
            5,
            "token123",
            environment="stage",
        )
        assert "runs" in result
        assert len(result["runs"]) == 2
        assert all("target env: stage" in r["display_title"] for r in result["runs"])

    @patch("check_tooling_health.requests.get")
    def test_explicit_prod_environment(self, mock_get):
        runs = [
            _make_run(1, release="rhoai-3.5-ea.2", environment="prod"),
            _make_run(2, release="rhoai-3.5-ea.2", environment="stage"),
        ]
        mock_get.return_value = _api_response(runs)

        result = check_tooling_health._fetch_workflow_runs(
            "org/repo",
            "workflow.yaml",
            "rhoai-3.5-ea.2",
            5,
            "token123",
            "prod",
        )
        assert "runs" in result
        assert len(result["runs"]) == 1
        assert "target env: prod" in result["runs"][0]["display_title"]

    @patch("check_tooling_health.requests.get")
    def test_404_error(self, mock_get):
        mock_get.return_value = MagicMock(status_code=404, text="Not found")

        result = check_tooling_health._fetch_workflow_runs(
            "org/repo", "workflow.yaml", "no-branch", 5, "token123", "prod"
        )
        assert "error" in result
        assert "404" in result["error"]

    @patch("check_tooling_health.requests.get")
    def test_401_error(self, mock_get):
        mock_get.return_value = MagicMock(status_code=401, text="Unauthorized")

        result = check_tooling_health._fetch_workflow_runs("org/repo", "workflow.yaml", "main", 5, "bad_token", "prod")
        assert "error" in result
        assert "401" in result["error"]

    @patch("check_tooling_health.requests.get")
    def test_network_error(self, mock_get):
        import requests

        mock_get.side_effect = requests.ConnectionError("Connection refused")

        result = check_tooling_health._fetch_workflow_runs("org/repo", "workflow.yaml", "main", 5, "token123", "prod")
        assert "error" in result
        assert "request failed" in result["error"]

    @pytest.mark.parametrize(
        ("text", "expected"),
        [("API rate limit exceeded", "rate limit exceeded"), ("Forbidden", "access denied")],
    )
    @patch("check_tooling_health.requests.get")
    def test_403_errors(self, mock_get, text, expected):
        mock_get.return_value = MagicMock(status_code=403, text=text)
        result = check_tooling_health._fetch_workflow_runs("org/repo", "workflow.yaml", "main", 5, "token", "prod")
        assert expected in result["error"]

    @patch("check_tooling_health.requests.get")
    def test_other_http_error(self, mock_get):
        mock_get.return_value = MagicMock(status_code=500, text="server error")
        result = check_tooling_health._fetch_workflow_runs("org/repo", "workflow.yaml", "main", 5, "token", "prod")
        assert result["error"] == "GitHub API error (HTTP 500): server error"

    @patch("check_tooling_health.requests.get")
    def test_invalid_json_error(self, mock_get):
        response = MagicMock(status_code=200)
        response.json.side_effect = ValueError("invalid json")
        mock_get.return_value = response
        result = check_tooling_health._fetch_workflow_runs("org/repo", "workflow.yaml", "main", 5, "token", "prod")
        assert "Failed to parse GitHub API response" in result["error"]


# ---------------------------------------------------------------------------
# Full check_all_tools tests
# ---------------------------------------------------------------------------


class TestCheckAllTools:
    @patch("check_tooling_health.github_ops.get_token")
    @patch("check_tooling_health.requests.get")
    def test_healthy_result(self, mock_get, mock_token):
        mock_token.return_value = "ghp_test123"
        runs = [_make_run(1, conclusion="success")]
        mock_get.return_value = _api_response(runs)

        result = check_tooling_health.check_all_tools("rhoai-3.5-ea.1", environment="prod", catalog_path=None)
        assert result["release"] == "rhoai-3.5-ea.1"
        assert result["overall_health"] == "healthy"
        assert len(result["tools"]) >= 0
        assert "display" in result

    @patch("check_tooling_health.github_ops.get_token")
    @patch("check_tooling_health.requests.get")
    def test_unhealthy_result(self, mock_get, mock_token):
        mock_token.return_value = "ghp_test123"
        runs = [
            _make_run(3, conclusion="failure"),
            _make_run(2, conclusion="failure"),
            _make_run(1, conclusion="success"),
        ]
        mock_get.return_value = _api_response(runs)

        with patch("check_tooling_health.load_catalog", return_value=SAMPLE_CATALOG):
            result = check_tooling_health.check_all_tools("rhoai-3.5-ea.1", environment="prod")

        assert result["overall_health"] == "unhealthy"
        tool = result["tools"][0]
        assert tool["health"]["status"] == "unhealthy"
        assert tool["health"]["consecutive_failures"] == 2

    @patch("check_tooling_health.github_ops.get_token")
    @patch("check_tooling_health.requests.get")
    def test_recent_unhealthy_result_does_not_ask_for_confirmation(self, mock_get, mock_token):
        mock_token.return_value = "ghp_test123"
        now = datetime(2026, 6, 20, 12, 0, tzinfo=timezone.utc)
        runs = [
            _make_run(
                3,
                conclusion="failure",
                updated=(now - timedelta(hours=1)).isoformat().replace("+00:00", "Z"),
            )
        ]
        mock_get.return_value = _api_response(runs)

        with patch("check_tooling_health.load_catalog", return_value=SAMPLE_CATALOG):
            result = check_tooling_health.check_all_tools("rhoai-3.5-ea.1", environment="prod", now=now)

        assert result["overall_health"] == "unhealthy"
        assert result["tools"][0]["health"]["recent_run_within_window"] is True
        assert "question_text" not in result

    @patch("check_tooling_health.github_ops.get_token")
    @patch("check_tooling_health.requests.get")
    def test_stale_unhealthy_result_still_asks_for_confirmation(self, mock_get, mock_token):
        mock_token.return_value = "ghp_test123"
        now = datetime(2026, 6, 20, 12, 0, tzinfo=timezone.utc)
        runs = [
            _make_run(
                3,
                conclusion="failure",
                updated=(now - timedelta(hours=72, seconds=1)).isoformat().replace("+00:00", "Z"),
            )
        ]
        mock_get.return_value = _api_response(runs)

        with patch("check_tooling_health.load_catalog", return_value=SAMPLE_CATALOG):
            result = check_tooling_health.check_all_tools("rhoai-3.5-ea.1", environment="prod", now=now)

        assert result["overall_health"] == "unhealthy"
        assert result["tools"][0]["health"]["recent_run_within_window"] is False
        assert "question_text" in result

    @patch("check_tooling_health.github_ops.get_token")
    @patch("check_tooling_health.requests.get")
    def test_recent_in_progress_result_does_not_ask_for_confirmation(self, mock_get, mock_token):
        mock_token.return_value = "ghp_test123"
        now = datetime(2026, 6, 20, 12, 0, tzinfo=timezone.utc)
        runs = [
            _make_run(
                2,
                status="in_progress",
                conclusion=None,
                created=(now - timedelta(hours=1)).isoformat().replace("+00:00", "Z"),
                updated="",
            )
        ]
        mock_get.return_value = _api_response(runs)

        with patch("check_tooling_health.load_catalog", return_value=SAMPLE_CATALOG):
            result = check_tooling_health.check_all_tools("rhoai-3.5-ea.1", environment="prod", now=now)

        assert result["overall_health"] == "in_progress"
        assert result["tools"][0]["health"]["recent_run_within_window"] is True
        assert "question_text" not in result

    @patch("check_tooling_health.github_ops.get_token")
    @patch("check_tooling_health.requests.get")
    def test_stale_in_progress_result_still_asks_for_confirmation(self, mock_get, mock_token):
        mock_token.return_value = "ghp_test123"
        now = datetime(2026, 6, 20, 12, 0, tzinfo=timezone.utc)
        runs = [
            _make_run(
                2,
                status="in_progress",
                conclusion=None,
                created=(now - timedelta(hours=72, seconds=1)).isoformat().replace("+00:00", "Z"),
                updated=(now - timedelta(hours=1)).isoformat().replace("+00:00", "Z"),
            )
        ]
        mock_get.return_value = _api_response(runs)

        with patch("check_tooling_health.load_catalog", return_value=SAMPLE_CATALOG):
            result = check_tooling_health.check_all_tools("rhoai-3.5-ea.1", environment="prod", now=now)

        assert result["overall_health"] == "in_progress"
        assert result["tools"][0]["health"]["recent_run_within_window"] is False
        assert "question_text" in result

    @patch("check_tooling_health.github_ops.get_token")
    def test_no_token(self, mock_token):
        mock_token.return_value = ""

        result = check_tooling_health.check_all_tools("rhoai-3.5-ea.1", environment="prod")
        assert result["overall_health"] == "error"
        assert "error" in result

    @patch("check_tooling_health.github_ops.get_token")
    @patch("check_tooling_health.requests.get")
    def test_in_progress_result(self, mock_get, mock_token):
        mock_token.return_value = "ghp_test123"
        runs = [
            _make_run(2, status="in_progress", conclusion=None),
            _make_run(1, conclusion="success"),
        ]
        mock_get.return_value = _api_response(runs)

        with patch("check_tooling_health.load_catalog", return_value=SAMPLE_CATALOG):
            result = check_tooling_health.check_all_tools("rhoai-3.5-ea.1", environment="prod")

        assert result["overall_health"] == "in_progress"


# ---------------------------------------------------------------------------
# Overall health computation tests
# ---------------------------------------------------------------------------


class TestComputeOverallHealth:
    def test_single_healthy(self):
        tools = [{"health": {"status": "healthy"}}]
        assert check_tooling_health._compute_overall_health(tools) == "healthy"

    def test_worst_wins(self):
        tools = [
            {"health": {"status": "healthy"}},
            {"health": {"status": "unhealthy"}},
        ]
        assert check_tooling_health._compute_overall_health(tools) == "unhealthy"

    def test_error_is_worst(self):
        tools = [
            {"health": {"status": "unhealthy"}},
            {"health": {"status": "error"}},
        ]
        assert check_tooling_health._compute_overall_health(tools) == "error"

    def test_empty_tools(self):
        assert check_tooling_health._compute_overall_health([]) == "error"

    def test_unknown_status_is_treated_as_error(self):
        assert check_tooling_health._compute_overall_health([{"health": {"status": "unknown"}}]) == "error"

    def test_unmatched_priority_falls_back_to_error(self, monkeypatch):
        class PriorityMapping(dict):
            def values(self):
                return [4]

            def items(self):
                return []

        monkeypatch.setattr(check_tooling_health, "HEALTH_PRIORITY", PriorityMapping())
        assert check_tooling_health._compute_overall_health([{"health": {"status": "healthy"}}]) == "error"


# ---------------------------------------------------------------------------
# Display rendering tests
# ---------------------------------------------------------------------------


class TestRenderDisplay:
    def test_unhealthy_with_last_success(self):
        tools = [
            {
                "name": "conforma-reporter",
                "latest_run": {
                    "id": 555,
                    "url": "https://github.com/org/repo/actions/runs/555",
                    "conclusion": "failure",
                    "status": "completed",
                    "updated_at": "2026-07-02T03:07:25Z",
                },
                "health": {
                    "status": "unhealthy",
                    "consecutive_failures": 4,
                    "last_success": {
                        "id": 500,
                        "url": "https://github.com/org/repo/actions/runs/500",
                        "completed_at": "2026-06-28T12:00:00Z",
                    },
                },
            }
        ]
        result = check_tooling_health._render_display(tools)
        assert "[#555](" in result
        assert "failure" in result
        assert "[#500](" in result
        assert "2026-06-28" in result
        assert "UNHEALTHY" in result
        assert "4" in result
        assert "stale" in result

    def test_unhealthy_no_last_success(self):
        tools = [
            {
                "name": "conforma-reporter",
                "latest_run": {
                    "id": 555,
                    "url": "https://github.com/org/repo/actions/runs/555",
                    "conclusion": "failure",
                    "status": "completed",
                    "updated_at": "2026-07-02T03:07:25Z",
                },
                "health": {
                    "status": "unhealthy",
                    "consecutive_failures": 3,
                    "last_success": None,
                },
            }
        ]
        result = check_tooling_health._render_display(tools)
        assert "None found" in result
        assert "UNHEALTHY" in result

    def test_healthy(self):
        tools = [
            {
                "name": "conforma-reporter",
                "latest_run": {
                    "id": 100,
                    "url": "https://github.com/org/repo/actions/runs/100",
                    "conclusion": "success",
                    "status": "completed",
                    "updated_at": "2026-07-01T10:00:00Z",
                },
                "health": {
                    "status": "healthy",
                    "consecutive_failures": 0,
                    "last_success": {
                        "id": 100,
                        "url": "https://github.com/org/repo/actions/runs/100",
                        "completed_at": "2026-07-01T10:00:00Z",
                    },
                },
            }
        ]
        result = check_tooling_health._render_display(tools)
        assert "HEALTHY" in result
        assert "[#100](" in result
        assert "stale" not in result

    def test_in_progress(self):
        tools = [
            {
                "name": "conforma-reporter",
                "latest_run": {
                    "id": 200,
                    "url": "https://github.com/org/repo/actions/runs/200",
                    "conclusion": None,
                    "status": "in_progress",
                    "updated_at": "2026-07-02T10:00:00Z",
                },
                "health": {
                    "status": "in_progress",
                    "consecutive_failures": 0,
                    "last_success": None,
                },
            }
        ]
        result = check_tooling_health._render_display(tools)
        assert "IN_PROGRESS" in result

    def test_empty_tools(self):
        result = check_tooling_health._render_display([])
        assert result == ""

    def test_missing_latest_run_renders_na(self):
        result = check_tooling_health._render_display(
            [{"name": "missing-run", "health": {"status": "no_runs", "consecutive_failures": 0}}]
        )
        assert "| missing-run | NO_RUNS | N/A | 0 | None found |" in result


class TestCheckToolHealth:
    @patch("check_tooling_health._fetch_workflow_runs", return_value={"error": "Bad credentials"})
    def test_error_result_includes_failure_classification(self, _mock_fetch):
        result = check_tooling_health.check_tool_health(
            "conforma-reporter",
            "org/repo",
            "workflow.yaml",
            "release",
            5,
            "token",
            SAMPLE_CATALOG,
            "prod",
        )
        assert result["health"]["status"] == "error"
        assert result["failure_classification"]["id"] == "auth_expired"

    @patch("check_tooling_health._fetch_workflow_runs", return_value={"runs": []})
    def test_no_runs_result_has_no_failure_classification(self, _mock_fetch):
        result = check_tooling_health.check_tool_health(
            "unknown-tool", "org/repo", "workflow.yaml", "release", 5, "token", {}, "prod"
        )
        assert result["latest_run"] is None
        assert "failure_classification" not in result


# ---------------------------------------------------------------------------
# Output file tests
# ---------------------------------------------------------------------------


class TestCLIOutput:
    @patch("check_tooling_health.github_ops.get_token")
    @patch("check_tooling_health.requests.get")
    def test_writes_json_file(self, mock_get, mock_token, tmp_path):
        mock_token.return_value = "ghp_test123"
        runs = [_make_run(1, conclusion="success")]
        mock_get.return_value = _api_response(runs)

        output_file = tmp_path / "health.json"

        with patch("check_tooling_health.load_catalog", return_value=SAMPLE_CATALOG):
            with patch(
                "sys.argv",
                [
                    "check_tooling_health.py",
                    "--release",
                    "rhoai-3.5-ea.1",
                    "--environment",
                    "prod",
                    "--output",
                    str(output_file),
                ],
            ):
                exit_code = check_tooling_health.main()

        assert exit_code == 0
        assert output_file.exists()
        data = json.loads(output_file.read_text())
        assert data["release"] == "rhoai-3.5-ea.1"
        assert "tools" in data
        assert "overall_health" in data


# ---------------------------------------------------------------------------
# Resolution guide integration tests
# ---------------------------------------------------------------------------


class TestResolutionGuideIntegration:
    def test_render_tooling_health_uses_display_field(self):
        from generate_resolution_guide import _render_tooling_health

        display_table = (
            "| Tool | Status | Latest Run | Consecutive Failures | Last Success |\n"
            "|------|--------|------------|---------------------|--------------|\n"
            "| conforma-reporter | UNHEALTHY | [#12345](https://github.com/org/repo/actions/runs/12345) -- failure (2026-06-17) | 3 | [#12340](https://github.com/org/repo/actions/runs/12340) (2026-06-15) |\n"
            "\n"
            "**⚠ WARNING: The violation data in this report may be stale because the conforma-reporter workflow is failing.**\n"
        )
        data = {"display": display_table, "tools": []}
        result = _render_tooling_health(data)
        assert result.startswith("## Tooling Health\n\n")
        assert display_table in result

    def test_render_tooling_health_fallback_without_display(self):
        from generate_resolution_guide import _render_tooling_health

        data = {
            "tools": [
                {
                    "name": "conforma-reporter",
                    "latest_run": {
                        "id": 12345,
                        "url": "https://github.com/org/repo/actions/runs/12345",
                        "conclusion": "failure",
                        "updated_at": "2026-06-17T10:05:00Z",
                    },
                    "health": {
                        "status": "unhealthy",
                        "consecutive_failures": 3,
                        "last_success": {
                            "id": 12340,
                            "url": "https://github.com/org/repo/actions/runs/12340",
                            "completed_at": "2026-06-15T10:05:00Z",
                        },
                    },
                }
            ],
        }
        result = _render_tooling_health(data)
        assert "## Tooling Health" in result
        assert "UNHEALTHY" in result
        assert "#12345" in result
        assert "conforma-reporter" in result
        assert "stale" in result

    def test_render_tooling_health_healthy_fallback(self):
        from generate_resolution_guide import _render_tooling_health

        data = {
            "tools": [
                {
                    "name": "conforma-reporter",
                    "latest_run": {
                        "id": 100,
                        "url": "https://github.com/org/repo/actions/runs/100",
                        "conclusion": "success",
                        "updated_at": "2026-06-18T10:00:00Z",
                    },
                    "health": {
                        "status": "healthy",
                        "consecutive_failures": 0,
                        "last_success": {
                            "id": 100,
                            "url": "https://github.com/org/repo/actions/runs/100",
                            "completed_at": "2026-06-18T10:00:00Z",
                        },
                    },
                }
            ],
        }
        result = _render_tooling_health(data)
        assert "## Tooling Health" in result
        assert "HEALTHY" in result
        assert "stale" not in result

    def test_render_tooling_health_empty(self):
        from generate_resolution_guide import _render_tooling_health

        result = _render_tooling_health({"tools": []})
        assert result == ""

    def test_executive_line_unhealthy(self):
        from generate_resolution_guide import _tooling_health_executive_line

        data = {
            "tools": [
                {
                    "name": "conforma-reporter",
                    "latest_run": {
                        "url": "https://github.com/org/repo/actions/runs/12345",
                    },
                    "health": {
                        "status": "unhealthy",
                        "last_success": {
                            "completed_at": "2026-06-15T10:05:00Z",
                        },
                    },
                }
            ],
        }
        line = _tooling_health_executive_line(data)
        assert line is not None
        assert "**Tooling unhealthy**" in line
        assert "conforma-reporter" in line
        assert "2026-06-15" in line

    def test_executive_line_healthy_returns_none(self):
        from generate_resolution_guide import _tooling_health_executive_line

        data = {
            "tools": [
                {
                    "name": "conforma-reporter",
                    "health": {"status": "healthy"},
                }
            ],
        }
        line = _tooling_health_executive_line(data)
        assert line is None


class TestContextIntegration:
    """Tests for context.yaml auto-discovery and update."""

    def test_reads_release_and_env_from_context(self, tmp_path, monkeypatch):
        monkeypatch.setenv("CONFORMA_WORKDIR", str(tmp_path))
        run_dir = tmp_path / "20260703-120000"
        conforma_context_ops.create(
            run_dir,
            {
                "application": {
                    "name": "rhoai",
                    "release": "rhoai-3.5-ea.1",
                    "version": "3.5-ea.1",
                    "konflux_app": "rhoai-v3-5-ea-1",
                },
                "environment": "prod",
            },
        )
        conforma_context_ops.set_active(run_dir)

        monkeypatch.setattr("sys.argv", ["check_tooling_health.py"])
        with patch(
            "check_tooling_health.check_all_tools", return_value={"release": "rhoai-3.5-ea.1", "tools": []}
        ) as mock_check:
            rc = check_tooling_health.main()
        assert rc == 0
        mock_check.assert_called_once()
        assert mock_check.call_args[0][0] == "rhoai-3.5-ea.1"
        assert mock_check.call_args[1]["environment"] == "prod"

    def test_updates_context_after_check(self, tmp_path, monkeypatch):
        monkeypatch.setenv("CONFORMA_WORKDIR", str(tmp_path))
        run_dir = tmp_path / "20260703-120000"
        conforma_context_ops.create(
            run_dir,
            {
                "application": {
                    "name": "rhoai",
                    "release": "rhoai-3.5-ea.1",
                    "version": "3.5-ea.1",
                    "konflux_app": "rhoai-v3-5-ea-1",
                },
                "environment": "prod",
            },
        )
        conforma_context_ops.set_active(run_dir)

        monkeypatch.setattr("sys.argv", ["check_tooling_health.py"])
        with patch("check_tooling_health.check_all_tools", return_value={"release": "rhoai-3.5-ea.1", "tools": []}):
            check_tooling_health.main()

        ctx = conforma_context_ops.load(run_dir)
        assert ctx["steps"]["tooling_health"]["status"] == "completed"
        assert ctx["steps"]["tooling_health"]["health_json"] == "tooling-health.json"

    def test_cli_overrides_context(self, tmp_path, monkeypatch):
        monkeypatch.setenv("CONFORMA_WORKDIR", str(tmp_path))
        run_dir = tmp_path / "20260703-120000"
        conforma_context_ops.create(
            run_dir,
            {
                "application": {
                    "name": "rhoai",
                    "release": "rhoai-3.5-ea.1",
                    "version": "3.5-ea.1",
                    "konflux_app": "rhoai-v3-5-ea-1",
                },
                "environment": "prod",
            },
        )
        conforma_context_ops.set_active(run_dir)

        monkeypatch.setattr(
            "sys.argv",
            [
                "check_tooling_health.py",
                "--release",
                "rhoai-3.4",
                "--environment",
                "stage",
            ],
        )
        with patch(
            "check_tooling_health.check_all_tools", return_value={"release": "rhoai-3.4", "tools": []}
        ) as mock_check:
            check_tooling_health.main()
        assert mock_check.call_args[0][0] == "rhoai-3.4"
        assert mock_check.call_args[1]["environment"] == "stage"

    def test_no_context_requires_explicit_args(self, tmp_path, monkeypatch):
        monkeypatch.setenv("CONFORMA_WORKDIR", str(tmp_path))
        monkeypatch.setattr("sys.argv", ["check_tooling_health.py"])
        with pytest.raises(SystemExit):
            check_tooling_health.main()

    def test_cli_prints_json_without_run_directory(self, monkeypatch, capsys):
        monkeypatch.setattr("sys.argv", ["check_tooling_health.py", "--release", "release", "--environment", "prod"])
        with (
            patch("check_tooling_health.conforma_context_ops.discover_run_dir", side_effect=FileNotFoundError),
            patch("check_tooling_health.check_all_tools", return_value={"release": "release", "tools": []}),
        ):
            assert check_tooling_health.main() == 0
        assert '"release": "release"' in capsys.readouterr().out

    def test_explicit_missing_run_directory_is_re_raised(self, monkeypatch):
        monkeypatch.setattr(
            "sys.argv",
            ["check_tooling_health.py", "--run-dir", "/missing", "--release", "release", "--environment", "prod"],
        )
        with patch("check_tooling_health.conforma_context_ops.discover_run_dir", side_effect=FileNotFoundError):
            with pytest.raises(FileNotFoundError):
                check_tooling_health.main()


def test_module_entrypoint_executes_main(monkeypatch):
    monkeypatch.setattr("sys.argv", ["check_tooling_health.py", "--release", "release", "--environment", "prod"])
    with (
        patch("conforma_context_ops.discover_run_dir", side_effect=FileNotFoundError),
        patch(
            "conforma_context_ops.resolve_arg",
            side_effect=lambda _args, name, _context, _key: "prod" if name == "environment" else "release",
        ),
        patch("check_tooling_health.check_all_tools", return_value={"release": "release", "tools": []}),
    ):
        with pytest.raises(SystemExit) as exc_info:
            runpy.run_path(check_tooling_health.__file__, run_name="__main__")
    assert exc_info.value.code == 0


class TestUnattendedHealthActions:
    @pytest.mark.parametrize(
        ("health", "expected_action", "expected_reason"),
        [
            ("healthy", "continue", "reporter_healthy"),
            ("no_runs", "continue", "no_reporter_runs"),
            ("in_progress", "wait", "reporter_run_in_progress"),
            ("unhealthy", "stop", "reporter_unhealthy"),
            ("error", "stop", "tooling_health_error"),
        ],
    )
    def test_health_states_map_to_unattended_actions(self, health, expected_action, expected_reason):
        tools = (
            [
                {
                    "health": {"status": "in_progress"},
                    "latest_run": {"id": 735},
                    "workflow_url": "https://github.com/org/repo/actions/workflows/check.yaml",
                }
            ]
            if health == "in_progress"
            else []
        )
        result = check_tooling_health.apply_execution_mode(
            {"overall_health": health, "tools": tools, "question_text": "continue?"},
            "unattended_all_writes",
        )

        assert result["unattended_action"] == expected_action
        assert result["unattended_reason"] == expected_reason
        assert "question_text" not in result

    def test_in_progress_emits_exact_long_task_monitor_command(self):
        result = check_tooling_health.apply_execution_mode(
            {
                "overall_health": "in_progress",
                "tools": [
                    {
                        "health": {"status": "in_progress"},
                        "latest_run": {"id": 735},
                        "workflow_url": "https://github.com/org/repo/actions/workflows/check.yaml",
                    }
                ],
            },
            "unattended_all_writes",
        )

        assert result["unattended_action"] == "wait"
        assert result["monitor_launch_commands"] == [
            "~/.conforma/bin/conforma_run.sh scripts/run_long_task.py launch tooling-health-monitor "
            "scripts/run_github_workflow.py -- monitor --repo-url https://github.com/org/repo "
            "--run-id 735 --timeout 60 --poll-interval 60"
        ]

    def test_in_progress_without_monitor_target_stops(self):
        result = check_tooling_health.apply_execution_mode(
            {"overall_health": "in_progress", "tools": []},
            "unattended_all_writes",
        )

        assert result["unattended_action"] == "stop"
        assert result["unattended_reason"] == "monitor_target_unavailable"

    @pytest.mark.parametrize(
        "tool",
        [
            {"health": {"status": "in_progress"}, "latest_run": {"id": 735}},
            {
                "health": {"status": "in_progress"},
                "latest_run": {"id": 735},
                "workflow_url": "https://example.com/org/repo/actions/workflows/check.yaml",
            },
            {
                "health": {"status": "in_progress"},
                "latest_run": {"id": "735"},
                "workflow_url": "https://github.com/org/repo/actions/workflows/check.yaml",
            },
            {
                "health": {"status": "in_progress"},
                "latest_run": {"id": 735},
                "workflow_url": "https://github.com/org/repo;touch-pwned/actions/workflows/check.yaml",
            },
        ],
    )
    def test_malformed_monitor_target_stops(self, tool):
        result = check_tooling_health.apply_execution_mode(
            {"overall_health": "in_progress", "tools": [tool]},
            "unattended_all_writes",
        )

        assert result["unattended_action"] == "stop"
        assert result["unattended_reason"] == "monitor_target_unavailable"

    def test_no_runs_action_includes_warning(self):
        result = check_tooling_health.apply_execution_mode(
            {"overall_health": "no_runs", "tools": []},
            "unattended_all_writes",
        )

        assert "No conforma-reporter runs were found" in result["unattended_warning"]

    def test_interactive_result_is_unchanged(self):
        original = {"overall_health": "in_progress", "question_text": "wait?"}

        assert check_tooling_health.apply_execution_mode(original, "interactive") is original

    def test_invalid_mode_and_unknown_health_stop(self):
        invalid_mode = check_tooling_health.apply_execution_mode(
            {"overall_health": "healthy", "question_text": "continue?"},
            "unexpected",
        )
        unknown_health = check_tooling_health.apply_execution_mode(
            {"overall_health": "unknown", "question_options": ["continue"]},
            "unattended_all_writes",
        )

        assert invalid_mode["unattended_action"] == "stop"
        assert invalid_mode["unattended_reason"] == "invalid_execution_mode"
        assert "question_text" not in invalid_mode
        assert unknown_health["unattended_action"] == "stop"
        assert unknown_health["unattended_reason"] == "unknown_tooling_health"
        assert "question_options" not in unknown_health

    @pytest.mark.parametrize(
        ("health", "expected_action", "expected_status"),
        [
            ("healthy", "continue", "completed"),
            (
                "in_progress",
                "wait",
                "in_progress",
            ),
            ("error", "stop", "failed"),
        ],
    )
    def test_main_persists_unattended_action_and_reason(
        self, health, expected_action, expected_status, tmp_path, monkeypatch
    ):
        monkeypatch.setenv("CONFORMA_WORKDIR", str(tmp_path))
        run_dir = tmp_path / "run"
        conforma_context_ops.create(
            run_dir,
            {
                "execution_mode": "unattended_all_writes",
                "application": {"release": "rhoai-3.5"},
                "environment": "prod",
            },
        )
        conforma_context_ops.set_active(run_dir)
        monkeypatch.setattr("sys.argv", ["check_tooling_health.py"])
        tools = (
            [
                {
                    "health": {"status": "in_progress"},
                    "latest_run": {"id": 735},
                    "workflow_url": "https://github.com/org/repo/actions/workflows/check.yaml",
                }
            ]
            if health == "in_progress"
            else []
        )
        with patch(
            "check_tooling_health.check_all_tools",
            return_value={"release": "rhoai-3.5", "overall_health": health, "tools": tools},
        ):
            assert check_tooling_health.main() == 0

        context = conforma_context_ops.load(run_dir)
        persisted = json.loads((run_dir / "tooling-health.json").read_text())
        assert context["steps"]["tooling_health"]["unattended_action"] == expected_action
        assert context["steps"]["tooling_health"]["status"] == expected_status
        assert persisted["unattended_action"] == expected_action
