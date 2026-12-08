"""Tests for scripts/jira_ops.py."""

from __future__ import annotations

import json
import importlib
import runpy
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from jira.exceptions import JIRAError
from requests.exceptions import ConnectionError as RequestsConnectionError
from requests.exceptions import Timeout

import jira_ops


def _mock_client() -> MagicMock:
    client = MagicMock()
    client._options = {"server": "https://redhat.atlassian.net"}
    return client


class TestVerifyAuth:
    def test_success(self):
        client = _mock_client()
        client.myself.return_value = {"displayName": "Jane Doe"}
        with patch.object(jira_ops, "get_client", return_value=client):
            result = jira_ops.verify_auth()

        assert result == {"ok": True, "user": "Jane Doe", "error": None}

    def test_failure(self):
        with patch.object(jira_ops, "get_client", side_effect=ValueError("missing credentials")):
            result = jira_ops.verify_auth()

        assert result["ok"] is False
        assert result["user"] is None
        assert "missing credentials" in result["error"]


def test_sanitize_error_redacts_configured_credentials(monkeypatch):
    monkeypatch.setenv("JIRA_API_TOKEN", "secret-token")
    monkeypatch.setenv("JIRA_EMAIL", "person@example.com")
    message = jira_ops._sanitize_error("secret-token person@example.com")
    assert message == "[redacted] [redacted]"


def test_sanitize_error_redacts_only_configured_credentials(monkeypatch):
    monkeypatch.setenv("JIRA_API_TOKEN", "secret-token")
    monkeypatch.delenv("JIRA_EMAIL", raising=False)
    assert jira_ops._sanitize_error("secret-token") == "[redacted]"


def test_exception_status_returns_none_for_invalid_status():
    assert jira_ops._exception_status(SimpleNamespace(status_code="not-a-number")) is None


class TestGetClient:
    def test_import_adds_scripts_directory_to_sys_path(self, monkeypatch):
        scripts_dir = str(Path(jira_ops.__file__).resolve().parent)

        class PathList(list):
            def __contains__(self, item):
                if item == scripts_dir:
                    return False
                return super().__contains__(item)

        monkeypatch.setattr(sys, "path", PathList(sys.path))

        importlib.reload(jira_ops)

        assert sys.path[0] == scripts_dir

    def test_requires_email_and_token(self, monkeypatch):
        monkeypatch.delenv("JIRA_EMAIL", raising=False)
        monkeypatch.delenv("JIRA_API_TOKEN", raising=False)

        with pytest.raises(ValueError, match="JIRA_EMAIL"):
            jira_ops.get_client()

        monkeypatch.setenv("JIRA_EMAIL", "user@example.com")
        with pytest.raises(ValueError, match="JIRA_API_TOKEN"):
            jira_ops.get_client()

    def test_constructs_authenticated_client(self, monkeypatch):
        monkeypatch.setenv("JIRA_EMAIL", "user@example.com")
        monkeypatch.setenv("JIRA_API_TOKEN", "token")

        with patch.object(jira_ops, "JIRA") as jira_class:
            result = jira_ops.get_client(url="https://jira.example")

        assert result is jira_class.return_value
        jira_class.assert_called_once_with(
            server="https://jira.example",
            basic_auth=("user@example.com", "token"),
            timeout=jira_ops.JIRA_REQUEST_TIMEOUT_SECONDS,
            get_server_info=True,
        )


class TestGetIssue:
    def test_returns_raw_adf_description_from_jira_v3(self):
        client = _mock_client()
        issue = MagicMock()
        issue.key = "ABC-1"
        issue.fields.summary = "ADF description"
        issue.fields.status.name = "Open"
        issue.fields.issuetype.name = "Task"
        issue.fields.assignee = None
        client.issue.return_value = issue
        response = MagicMock()
        response.json.return_value = {
            "fields": {
                "description": {
                    "type": "doc",
                    "version": 1,
                    "content": [{"type": "paragraph", "content": [{"type": "text", "text": "Checklist"}]}],
                }
            }
        }
        client._session.request.return_value = response

        with patch.object(jira_ops, "get_client", return_value=client):
            result = jira_ops.get_issue("ABC-1", fields=["description_adf"])

        assert result["description_adf"] == response.json.return_value["fields"]["description"]
        client._session.request.assert_called_once_with(
            "GET",
            "https://redhat.atlassian.net/rest/api/3/issue/ABC-1",
            params={"fields": "description"},
        )
        response.raise_for_status.assert_called_once_with()

    def test_raw_adf_description_failure_is_reported(self):
        client = _mock_client()
        issue = MagicMock()
        issue.key = "ABC-1"
        issue.fields.summary = "ADF description"
        issue.fields.status.name = "Open"
        issue.fields.issuetype.name = "Task"
        issue.fields.assignee = None
        client.issue.return_value = issue
        response = MagicMock()
        response.raise_for_status.side_effect = RuntimeError("ADF read failed")
        client._session.request.return_value = response

        with patch.object(jira_ops, "get_client", return_value=client):
            result = jira_ops.get_issue("ABC-1", fields=["description_adf"])

        assert result == {"key": "ABC-1", "error": "ADF read failed"}

    def test_malformed_raw_adf_description_response_is_reported(self):
        client = _mock_client()
        issue = MagicMock()
        issue.key = "ABC-1"
        issue.fields.summary = "ADF description"
        issue.fields.status.name = "Open"
        issue.fields.issuetype.name = "Task"
        issue.fields.assignee = None
        client.issue.return_value = issue
        response = MagicMock()
        response.json.return_value = {"fields": {"summary": "wrong field"}}
        client._session.request.return_value = response

        with patch.object(jira_ops, "get_client", return_value=client):
            result = jira_ops.get_issue("ABC-1", fields=["description_adf"])

        assert result == {"key": "ABC-1", "error": "Jira v3 issue response did not include the description field"}

    def test_custom_field_serializer_handles_empty_list_and_scalar(self):
        assert jira_ops._serialize_custom_field(None) is None
        assert jira_ops._serialize_custom_field([SimpleNamespace(value="A"), None]) == [{"value": "A"}, None]
        assert jira_ops._serialize_custom_field("raw") == "raw"
        assert jira_ops._serialize_custom_field(SimpleNamespace(id=None, name=None, value=None, key=None))

    def test_custom_field_is_serialized_as_json_safe_mapping(self):
        client = _mock_client()
        issue = MagicMock()
        issue.key = "RHAI-6499"
        issue.fields.summary = "Team example"
        issue.fields.status.name = "Refinement"
        issue.fields.issuetype.name = "Task"
        issue.fields.assignee = None
        issue.fields.customfield_10001 = SimpleNamespace(
            id="f83ff8e4-68bf-4ad3-8450-c0b1abcad7fb", name="RHAI Rakesh's Team+"
        )
        client.issue.return_value = issue

        with patch.object(jira_ops, "get_client", return_value=client):
            result = jira_ops.get_issue("RHAI-6499", fields=["customfield_10001"])

        assert result["customfield_10001"] == {
            "id": "f83ff8e4-68bf-4ad3-8450-c0b1abcad7fb",
            "name": "RHAI Rakesh's Team+",
        }

    def test_missing_custom_field_is_reported(self):
        client = _mock_client()
        issue = SimpleNamespace(
            key="RHAI-1",
            fields=SimpleNamespace(
                summary="Missing Team",
                status=SimpleNamespace(name="New"),
                issuetype=SimpleNamespace(name="Task"),
                assignee=None,
            ),
        )
        client.issue.return_value = issue

        with patch.object(jira_ops, "get_client", return_value=client):
            result = jira_ops.get_issue("RHAI-1", fields=["customfield_10001"])

        assert result["field_errors"] == ["customfield_10001 unavailable"]

    def test_unknown_extra_field_exercises_unselected_fields(self):
        client = _mock_client()
        issue = MagicMock()
        issue.key = "ABC-0"
        issue.fields.summary = "Minimal"
        issue.fields.status.name = "Open"
        issue.fields.issuetype.name = "Task"
        issue.fields.assignee = None
        client.issue.return_value = issue

        with patch.object(jira_ops, "get_client", return_value=client):
            result = jira_ops.get_issue("ABC-0", fields=["not-a-supported-field"])

        assert result["key"] == "ABC-0"
        assert set(result) == {"key", "summary", "status", "issue_type", "assignee"}

    def test_success_base_fields(self):
        client = _mock_client()
        issue = MagicMock()
        issue.key = "ABC-1"
        issue.fields.summary = "Test summary"
        issue.fields.status.name = "Open"
        issue.fields.issuetype.name = "Task"
        issue.fields.assignee = MagicMock(displayName="Bob")
        client.issue.return_value = issue

        with patch.object(jira_ops, "get_client", return_value=client):
            result = jira_ops.get_issue("ABC-1")

        assert result == {
            "key": "ABC-1",
            "summary": "Test summary",
            "status": "Open",
            "issue_type": "Task",
            "assignee": "Bob",
        }
        assert "description" not in result

    def test_success_extra_fields(self):
        client = _mock_client()
        issue = MagicMock()
        issue.key = "ABC-1"
        issue.fields.summary = "Test summary"
        issue.fields.status.name = "Open"
        issue.fields.issuetype.name = "Bug"
        issue.fields.assignee = None
        issue.fields.description = "Full description text"
        issue.fields.labels = ["conforma-violation", "rhoai-3.4"]
        issue.fields.created = "2026-06-03T11:07:36.157+0000"
        issue.fields.creator = MagicMock(displayName="Alice")
        issue.fields.reporter = MagicMock(displayName="Bob")
        comp = MagicMock()
        comp.name = "AI Hub"
        issue.fields.components = [comp]
        fv = MagicMock()
        fv.name = "RHOAI 3.4"
        issue.fields.fixVersions = [fv]
        priority = MagicMock()
        priority.name = "Critical"
        issue.fields.priority = priority
        resolution = MagicMock()
        resolution.name = "Duplicate"
        issue.fields.resolution = resolution
        issue.fields.security = MagicMock()
        issue.fields.security.name = "Red Hat Employee"
        client.issue.return_value = issue

        with patch.object(jira_ops, "get_client", return_value=client):
            result = jira_ops.get_issue(
                "ABC-1",
                fields=[
                    "description",
                    "labels",
                    "created",
                    "creator",
                    "reporter",
                    "components",
                    "fix_versions",
                    "priority",
                    "resolution",
                    "security",
                    "url",
                ],
            )

        assert result["key"] == "ABC-1"
        assert result["description"] == "Full description text"
        assert result["labels"] == ["conforma-violation", "rhoai-3.4"]
        assert result["created"] == "2026-06-03T11:07:36.157+0000"
        assert result["creator"] == "Alice"
        assert result["reporter"] == "Bob"
        assert result["components"] == ["AI Hub"]
        assert result["fix_versions"] == ["RHOAI 3.4"]
        assert result["priority"] == "Critical"
        assert result["resolution"] == "Duplicate"
        assert result["security"] == "Red Hat Employee"
        assert result["url"] == "https://redhat.atlassian.net/browse/ABC-1"

    def test_extra_fields_with_nulls(self):
        client = _mock_client()
        issue = MagicMock()
        issue.key = "ABC-2"
        issue.fields.summary = "Minimal"
        issue.fields.status.name = "New"
        issue.fields.issuetype.name = "Task"
        issue.fields.assignee = None
        issue.fields.description = None
        issue.fields.creator = None
        issue.fields.reporter = None
        issue.fields.components = []
        issue.fields.fixVersions = []
        issue.fields.priority = None
        issue.fields.resolution = None
        issue.fields.security = None
        client.issue.return_value = issue

        with patch.object(jira_ops, "get_client", return_value=client):
            result = jira_ops.get_issue(
                "ABC-2",
                fields=[
                    "description",
                    "creator",
                    "reporter",
                    "components",
                    "fix_versions",
                    "priority",
                    "resolution",
                    "security",
                ],
            )

        assert result["description"] is None
        assert result["creator"] is None
        assert result["reporter"] is None
        assert result["components"] == []
        assert result["fix_versions"] == []
        assert result["priority"] is None
        assert result["resolution"] is None
        assert result["security"] is None

    def test_error(self):
        client = _mock_client()
        client.issue.side_effect = JIRAError("Issue not found")
        with patch.object(jira_ops, "get_client", return_value=client):
            result = jira_ops.get_issue("ABC-999")

        assert result["key"] == "ABC-999"
        assert "error" in result

    def test_non_jira_exception(self):
        client = _mock_client()
        client.issue.side_effect = RuntimeError("boom")
        with patch.object(jira_ops, "get_client", return_value=client):
            result = jira_ops.get_issue("ABC-999")
        assert result == {"key": "ABC-999", "error": "boom"}


class TestGetJiraClientAlias:
    def test_alias_is_get_client(self):
        assert jira_ops.get_jira_client is jira_ops.get_client


class TestAddComment:
    def test_success(self):
        client = _mock_client()
        comment = MagicMock(id="12345")
        client.add_comment.return_value = comment

        with patch.object(jira_ops, "get_client", return_value=client):
            result = jira_ops.add_comment("ABC-1", "Closing as duplicate.")

        assert result == {"key": "ABC-1", "comment_id": "12345", "ok": True}
        client.add_comment.assert_called_once_with("ABC-1", "Closing as duplicate.")

    def test_error(self):
        client = _mock_client()
        client.add_comment.side_effect = JIRAError("Permission denied")

        with patch.object(jira_ops, "get_client", return_value=client):
            result = jira_ops.add_comment("ABC-1", "test")

        assert result["ok"] is False
        assert "Permission denied" in result["error"]


class TestCreateIssue:
    def test_adf_create_rejects_response_without_issue_key(self):
        client = _mock_client()
        response = MagicMock()
        response.json.return_value = {"id": "10001"}
        client._session.request.return_value = response

        with patch.object(jira_ops, "get_client", return_value=client):
            result = jira_ops.create_issue("XYZ", "ADF task", {"type": "doc", "version": 1, "content": []})

        assert result["key"] is None
        assert "did not contain an issue key" in result["error"]

    def test_success(self):
        client = _mock_client()
        created = MagicMock(key="XYZ-10")
        client.create_issue.return_value = created

        with patch.object(jira_ops, "get_client", return_value=client):
            result = jira_ops.create_issue("XYZ", "New task", "Description")

        assert result == {
            "key": "XYZ-10",
            "url": "https://redhat.atlassian.net/browse/XYZ-10",
        }
        client.create_issue.assert_called_once_with(
            fields={
                "project": {"key": "XYZ"},
                "summary": "New task",
                "description": "Description",
                "issuetype": {"name": "Task"},
            }
        )

    def test_adf_description_uses_jira_v3(self):
        client = _mock_client()
        response = MagicMock()
        response.json.return_value = {"key": "XYZ-11"}
        client._session.request.return_value = response
        description = {"type": "doc", "version": 1, "content": []}

        with patch.object(jira_ops, "get_client", return_value=client):
            result = jira_ops.create_issue("XYZ", "ADF task", description)

        assert result == {
            "key": "XYZ-11",
            "url": "https://redhat.atlassian.net/browse/XYZ-11",
        }
        client._session.request.assert_called_once_with(
            "POST",
            "https://redhat.atlassian.net/rest/api/3/issue",
            json={
                "fields": {
                    "project": {"key": "XYZ"},
                    "summary": "ADF task",
                    "description": description,
                    "issuetype": {"name": "Task"},
                }
            },
        )
        response.raise_for_status.assert_called_once_with()
        client.create_issue.assert_not_called()
        assert "retryable" not in result
        assert "ambiguous" not in result

    @pytest.mark.parametrize(
        "exception",
        [
            Timeout("Jira request timed out"),
            RequestsConnectionError("Jira connection reset"),
        ],
        ids=["timeout", "connection"],
    )
    def test_transport_failure_is_retryable_and_ambiguous(self, exception):
        client = _mock_client()
        client.create_issue.side_effect = exception

        with patch.object(jira_ops, "get_client", return_value=client):
            result = jira_ops.create_issue("XYZ", "s", "d")

        assert result["key"] is None
        assert result["url"] is None
        assert result["retryable"] is True
        assert result["ambiguous"] is True
        assert "Jira" in result["error"]

    @pytest.mark.parametrize("status_code", [408, 429, 500, 599])
    def test_retryable_http_failure_is_ambiguous(self, status_code):
        client = _mock_client()
        client.create_issue.side_effect = JIRAError(
            status_code=status_code,
            text=f"HTTP {status_code}: temporary Jira failure",
        )

        with patch.object(jira_ops, "get_client", return_value=client):
            result = jira_ops.create_issue("XYZ", "s", "d")

        assert result["key"] is None
        assert result["url"] is None
        assert result["retryable"] is True
        assert result["ambiguous"] is True
        assert str(status_code) in result["error"]

    def test_missing_credentials_is_terminal(self):
        with patch.object(
            jira_ops,
            "get_client",
            side_effect=ValueError("JIRA_API_TOKEN is not set"),
        ):
            result = jira_ops.create_issue("XYZ", "s", "d")

        assert result["key"] is None
        assert result["url"] is None
        assert result["retryable"] is False
        assert result["ambiguous"] is False
        assert "JIRA_API_TOKEN" in result["error"]

    @pytest.mark.parametrize("status_code", [400, 401, 403])
    def test_terminal_http_failure_is_not_retryable_or_ambiguous(self, status_code):
        client = _mock_client()
        client.create_issue.side_effect = JIRAError(
            status_code=status_code,
            text=f"HTTP {status_code}: terminal Jira failure",
        )

        with patch.object(jira_ops, "get_client", return_value=client):
            result = jira_ops.create_issue("XYZ", "s", "d")

        assert result["key"] is None
        assert result["url"] is None
        assert result["retryable"] is False
        assert result["ambiguous"] is False
        assert str(status_code) in result["error"]

    def test_validation_failure_is_terminal(self):
        client = _mock_client()
        client.create_issue.side_effect = ValueError("Invalid Jira field: summary")

        with patch.object(jira_ops, "get_client", return_value=client):
            result = jira_ops.create_issue("XYZ", "s", "d")

        assert result["key"] is None
        assert result["url"] is None
        assert result["retryable"] is False
        assert result["ambiguous"] is False
        assert result["error"] == "Invalid Jira field: summary"

    def test_failure_error_is_sanitized(self, monkeypatch):
        client = _mock_client()
        secret = "super-secret-token"
        monkeypatch.setenv("JIRA_API_TOKEN", secret)
        client.create_issue.side_effect = JIRAError(
            status_code=500,
            text=f"request failed with JIRA_API_TOKEN={secret}",
        )

        with patch.object(jira_ops, "get_client", return_value=client):
            result = jira_ops.create_issue("XYZ", "s", "d")

        assert result["retryable"] is True
        assert result["ambiguous"] is True
        assert secret not in result["error"]
        assert "request failed" in result["error"].lower()


class TestUpdateIssue:
    def test_request_issue_v3_can_send_update_operations_without_fields(self):
        client = _mock_client()
        response = MagicMock()
        client._session.request.return_value = response

        jira_ops._request_issue_v3(
            client,
            "PUT",
            "ABC-2",
            updates={"components": [{"add": {"name": "AI-Guardrails"}}]},
        )

        client._session.request.assert_called_once_with(
            "PUT",
            "https://redhat.atlassian.net/rest/api/3/issue/ABC-2",
            json={"update": {"components": [{"add": {"name": "AI-Guardrails"}}]}},
        )

    def test_success(self):
        client = _mock_client()
        issue = MagicMock()
        client.issue.return_value = issue

        with patch.object(jira_ops, "get_client", return_value=client):
            result = jira_ops.update_issue("ABC-2", summary="Updated", labels=["onboarding"])

        assert result == {"key": "ABC-2", "updated": ["summary", "labels"]}
        issue.update.assert_called_once_with(fields={"summary": "Updated", "labels": ["onboarding"]})

    def test_updates_description(self):
        client = _mock_client()
        issue = MagicMock()
        client.issue.return_value = issue

        with patch.object(jira_ops, "get_client", return_value=client):
            result = jira_ops.update_issue("ABC-2", description="Updated description")

        assert result == {"key": "ABC-2", "updated": ["description"]}
        issue.update.assert_called_once_with(fields={"description": "Updated description"})

    def test_updates_atlassian_document_format_description(self):
        client = _mock_client()
        response = MagicMock()
        client._session.request.return_value = response
        description = {
            "type": "doc",
            "version": 1,
            "content": [{"type": "paragraph", "content": [{"type": "text", "text": "Checklist"}]}],
        }

        with patch.object(jira_ops, "get_client", return_value=client):
            result = jira_ops.update_issue("ABC-2", description=description)

        assert result == {"key": "ABC-2", "updated": ["description"]}
        client._session.request.assert_called_once_with(
            "PUT",
            "https://redhat.atlassian.net/rest/api/3/issue/ABC-2",
            json={"fields": {"description": description}},
        )
        response.raise_for_status.assert_called_once_with()
        client.issue.assert_not_called()

    def test_adf_update_failure_returns_error_without_claiming_success(self):
        client = _mock_client()
        response = MagicMock()
        response.raise_for_status.side_effect = RuntimeError("ADF update failed")
        client._session.request.return_value = response
        description = {"type": "doc", "version": 1, "content": []}

        with patch.object(jira_ops, "get_client", return_value=client):
            result = jira_ops.update_issue("ABC-2", description=description)

        assert result == {"key": "ABC-2", "updated": [], "error": "ADF update failed"}
        client.issue.assert_not_called()

    def test_no_fields(self):
        result = jira_ops.update_issue("ABC-2")
        assert result == {"key": "ABC-2", "updated": [], "error": "No fields to update"}

    def test_empty_component_additions_are_a_noop_error(self):
        result = jira_ops.update_issue("ABC-2", component_additions=[])

        assert result == {"key": "ABC-2", "updated": [], "error": "No fields to update"}

    def test_components_and_priority(self):
        client = _mock_client()
        issue = MagicMock()
        client.issue.return_value = issue

        with patch.object(jira_ops, "get_client", return_value=client):
            result = jira_ops.update_issue("ABC-2", components=["AI-Guardrails"], priority="Blocker")

        assert result == {"key": "ABC-2", "updated": ["components", "priority"]}
        issue.update.assert_called_once_with(
            fields={
                "components": [{"name": "AI-Guardrails"}],
                "priority": {"name": "Blocker"},
            }
        )

    def test_adds_components_without_replacing_existing_components(self):
        client = _mock_client()
        issue = MagicMock()
        client.issue.return_value = issue

        with patch.object(jira_ops, "get_client", return_value=client):
            result = jira_ops.update_issue("ABC-2", component_additions=["AI-Guardrails", "AI Serving"])

        assert result == {"key": "ABC-2", "updated": ["components"]}
        issue.update.assert_called_once_with(
            fields={},
            update={
                "components": [
                    {"add": {"name": "AI-Guardrails"}},
                    {"add": {"name": "AI Serving"}},
                ]
            },
        )

    def test_adds_components_with_an_adf_description_in_one_v3_request(self):
        client = _mock_client()
        response = MagicMock()
        client._session.request.return_value = response
        description = {"type": "doc", "version": 1, "content": []}

        with patch.object(jira_ops, "get_client", return_value=client):
            result = jira_ops.update_issue("ABC-2", description=description, component_additions=["AI-Guardrails"])

        assert result == {"key": "ABC-2", "updated": ["description", "components"]}
        client._session.request.assert_called_once_with(
            "PUT",
            "https://redhat.atlassian.net/rest/api/3/issue/ABC-2",
            json={
                "fields": {"description": description},
                "update": {"components": [{"add": {"name": "AI-Guardrails"}}]},
            },
        )

    @pytest.mark.parametrize("additions", [[""], ["AI-Guardrails", None], [1]])
    def test_rejects_malformed_component_additions(self, additions):
        result = jira_ops.update_issue("ABC-2", component_additions=additions)

        assert result == {
            "key": "ABC-2",
            "updated": [],
            "error": "Component additions must be non-empty strings",
        }

    def test_extra_fields(self):
        client = _mock_client()
        issue = MagicMock()
        client.issue.return_value = issue

        with patch.object(jira_ops, "get_client", return_value=client):
            result = jira_ops.update_issue(
                "ABC-2",
                extra_fields={"customfield_10855": [{"name": "rhoai-3.6"}], "zfield": 1},
            )

        assert result == {"key": "ABC-2", "updated": ["customfield_10855", "zfield"]}
        issue.update.assert_called_once_with(fields={"customfield_10855": [{"name": "rhoai-3.6"}], "zfield": 1})


class TestAddWatchers:
    def test_success(self):
        client = _mock_client()
        with patch.object(jira_ops, "get_client", return_value=client):
            result = jira_ops.add_watchers("ABC-3", ["user-1", "user-2"])

        assert result == {"added": ["user-1", "user-2"], "failed": []}
        assert client.add_watcher.call_count == 2

    def test_some_fail(self):
        client = _mock_client()

        def add_watcher_side_effect(issue_key, account_id):
            if account_id == "bad-user":
                raise JIRAError("User not found")

        client.add_watcher.side_effect = add_watcher_side_effect

        with patch.object(jira_ops, "get_client", return_value=client):
            result = jira_ops.add_watchers("ABC-3", ["good-user", "bad-user"])

        assert result == {"added": ["good-user"], "failed": ["bad-user"]}


class TestSearchIssues:
    def test_success(self):
        client = _mock_client()
        client.enhanced_search_issues.return_value = {
            "issues": [
                {
                    "key": "PSX-100",
                    "fields": {
                        "summary": "RPM signing key exception",
                        "status": {"name": "New"},
                        "issuetype": {"name": "PSRD Exception"},
                        "assignee": None,
                    },
                }
            ],
            "isLast": True,
        }

        with patch.object(jira_ops, "get_client", return_value=client):
            result = jira_ops.search_issues("project = PSX")

        assert result["total"] == 1
        assert len(result["issues"]) == 1
        assert result["issues"][0]["key"] == "PSX-100"
        assert result["issues"][0]["summary"] == "RPM signing key exception"
        assert result["issues"][0]["assignee"] == "Unassigned"
        assert result["issues"][0]["url"] == "https://redhat.atlassian.net/browse/PSX-100"
        client.enhanced_search_issues.assert_called_once_with(
            jql_str="project = PSX",
            nextPageToken=None,
            maxResults=50,
            fields="key,summary,status,issuetype,assignee",
            json_result=True,
        )


class TestIssueHistory:
    def _search_error(self, page, fields=None):
        client = _mock_client()
        client.enhanced_search_issues.return_value = page
        with patch.object(jira_ops, "get_client", return_value=client):
            with pytest.raises(jira_ops.JiraSearchError):
                jira_ops.search_issues("project = A", fields=fields)

    @pytest.mark.parametrize(
        "page", [{"issues": ["bad"], "isLast": True}, {"issues": [{"key": "A-1", "fields": []}], "isLast": True}]
    )
    def test_enhanced_search_rejects_non_object_issue_or_fields(self, page):
        self._search_error(page)

    def test_enhanced_search_rejects_non_object_page(self):
        self._search_error([])

    def test_enhanced_search_rejects_non_boolean_is_last(self):
        self._search_error({"issues": [], "isLast": "yes"})

    def test_enhanced_search_rejects_missing_fields_container(self):
        self._search_error({"issues": [{"key": "A-1"}], "isLast": True})

    @pytest.mark.parametrize(
        "fields, raw_value",
        [
            (["summary"], 1),
            (["status"], "Open"),
            (["assignee"], {"name": "x"}),
            (["created"], 1),
            (["description"], 1),
            (["labels"], [1]),
            (["components"], "bad"),
            (["target_versions"], "bad"),
            (["issuelinks"], "bad"),
            (["issuelinks"], [{}]),
            (["issuelinks"], [{"type": {}, "outwardIssue": {"key": "A-2"}, "inwardIssue": {"key": "A-3"}}]),
            (["issuelinks"], [{"type": {}, "outwardIssue": {}}]),
            (["issuelinks"], [{"type": {}, "outwardIssue": {"key": "A-2"}}]),
        ],
    )
    def test_enhanced_search_rejects_malformed_field_values(self, fields, raw_value):
        client = _mock_client()
        wire_field = {"target_versions": "customfield_10855"}.get(fields[0], fields[0])
        client.enhanced_search_issues.return_value = {
            "issues": [{"key": "A-1", "fields": {wire_field: raw_value}}],
            "isLast": True,
        }
        with patch.object(jira_ops, "get_client", return_value=client):
            with pytest.raises(jira_ops.JiraSearchError):
                jira_ops.search_issues("project = A", fields=fields)

    def test_enhanced_search_accepts_unknown_requested_field(self):
        client = _mock_client()
        client.enhanced_search_issues.return_value = {
            "issues": [{"key": "A-1", "fields": {"custom": {"value": 1}}}],
            "isLast": True,
        }
        with patch.object(jira_ops, "get_client", return_value=client):
            result = jira_ops.search_issues("project = A", fields=["custom"])
        assert result["issues"][0]["custom"] == {"value": 1}

    def test_enhanced_search_normalizes_versions_alias_and_deduplicates_wire_fields(self):
        client = _mock_client()
        client.enhanced_search_issues.return_value = {
            "issues": [{"key": "A-1", "fields": {"versions": [{"name": "3.6"}]}}],
            "isLast": True,
        }
        with patch.object(jira_ops, "get_client", return_value=client):
            result = jira_ops.search_issues("project = A", fields=["versions", "affected_versions"])
        assert result["issues"][0]["affected_versions"] == ["3.6"]
        assert client.enhanced_search_issues.call_args.kwargs["fields"] == "versions"

    def test_enhanced_search_wraps_client_construction_failure(self):
        with patch.object(jira_ops, "get_client", side_effect=ValueError("missing credentials")):
            with pytest.raises(jira_ops.JiraSearchError, match="missing credentials"):
                jira_ops.search_issues("project = A")

    def test_enhanced_search_wraps_jira_client_construction_error(self):
        with patch.object(jira_ops, "get_client", side_effect=JIRAError("forbidden", status_code=403)):
            with pytest.raises(jira_ops.JiraSearchError) as raised:
                jira_ops.search_issues("project = A")
        assert raised.value.status == 403

    def test_enhanced_search_uses_response_status_fallback(self):
        client = _mock_client()
        error = JIRAError("forbidden")
        error.status_code = None
        error.response = SimpleNamespace(status_code=429)
        client.enhanced_search_issues.side_effect = error
        with patch.object(jira_ops, "get_client", return_value=client):
            with pytest.raises(jira_ops.JiraSearchError) as raised:
                jira_ops.search_issues("project = A")
        assert raised.value.status == 429

    def test_enhanced_search_rejects_repeated_token(self):
        client = _mock_client()
        client.enhanced_search_issues.side_effect = [
            {"issues": [{"key": "A-1", "fields": {}}], "nextPageToken": "t"},
            {"issues": [{"key": "A-2", "fields": {}}], "nextPageToken": "t"},
            {"issues": [{"key": "A-3", "fields": {}}], "nextPageToken": "t"},
        ]
        with patch.object(jira_ops, "get_client", return_value=client):
            with pytest.raises(jira_ops.JiraSearchError, match="repeated"):
                jira_ops.search_issues("project = A")

    def test_enhanced_search_accepts_token_without_is_last(self):
        client = _mock_client()
        client.enhanced_search_issues.side_effect = [
            {"issues": [{"key": "A-1", "fields": {}}], "nextPageToken": "token-1"},
            {"issues": [], "isLast": True},
        ]
        with patch.object(jira_ops, "get_client", return_value=client):
            result = jira_ops.search_issues("project = A", max_results=3)
        assert [issue["key"] for issue in result["issues"]] == ["A-1"]

    @pytest.mark.parametrize("value", [0, -1, True, "10", 1.5])
    def test_enhanced_search_rejects_invalid_page_size(self, value):
        with pytest.raises(ValueError, match="positive integer"):
            jira_ops.search_issues("project = A", max_results=value)

    @pytest.mark.parametrize(
        "page, message",
        [
            ({"issues": [], "isLast": False}, "non-terminal"),
            ({"issues": [], "isLast": True, "nextPageToken": "t"}, "last page"),
            ({"issues": [], "nextPageToken": ""}, "non-empty"),
            ({"issues": [], "nextPageToken": "t"}, "empty page"),
            ({"issues": "bad"}, "issues list"),
        ],
    )
    def test_enhanced_search_rejects_contradictory_pages(self, page, message):
        client = _mock_client()
        client.enhanced_search_issues.return_value = page
        with patch.object(jira_ops, "get_client", return_value=client):
            with pytest.raises(jira_ops.JiraSearchError, match=message):
                jira_ops.search_issues("project = A")

    def test_enhanced_search_rejects_duplicate_keys(self):
        client = _mock_client()
        client.enhanced_search_issues.return_value = {
            "issues": [{"key": "A-1", "fields": {}}, {"key": "A-1", "fields": {}}],
            "isLast": True,
        }
        with patch.object(jira_ops, "get_client", return_value=client):
            with pytest.raises(jira_ops.JiraSearchError, match="duplicate issue key"):
                jira_ops.search_issues("project = A")

    def test_history_is_normalized(self):
        client = _mock_client()
        issue = MagicMock()
        history = MagicMock(id="1", created="2026-01-01", author=MagicMock(displayName="A"))
        history.items = [MagicMock(field="Target Version", fromString="3.5", toString="3.6")]
        issue.changelog.histories = [history]
        client.issue.return_value = issue
        with patch.object(jira_ops, "get_client", return_value=client):
            result = jira_ops.get_issue_history("A-1")
        assert result["ok"] is True
        assert result["history"][0]["items"][0]["to"] == "3.6"

    def test_unavailable_target_field_is_explicit(self):
        client = _mock_client()
        client.enhanced_search_issues.return_value = {"issues": [{"key": "A-1", "fields": {}}], "isLast": True}
        with patch.object(jira_ops, "get_client", return_value=client):
            result = jira_ops.search_issues("project = A", fields=["key", "target_versions"])
        assert "customfield_10855 unavailable" in result["issues"][0]["field_errors"]

    def test_affected_versions_and_links_are_extracted(self):
        client = _mock_client()
        client.enhanced_search_issues.return_value = {
            "issues": [
                {
                    "key": "A-2",
                    "fields": {
                        "versions": [{"name": "RHOAI 3.6"}],
                        "issuelinks": [
                            {
                                "type": {"name": "Relates"},
                                "outwardIssue": {"key": "A-3"},
                            }
                        ],
                    },
                }
            ],
            "isLast": True,
        }
        with patch.object(jira_ops, "get_client", return_value=client):
            result = jira_ops.search_issues("project = A", fields=["key", "affected_versions", "issuelinks"])
        assert result["issues"][0]["affected_versions"] == ["RHOAI 3.6"]
        assert result["issues"][0]["links"][0]["key"] == "A-3"

    def test_unavailable_affected_versions_are_explicit(self):
        client = _mock_client()
        client.enhanced_search_issues.return_value = {"issues": [{"key": "A-3", "fields": {}}], "isLast": True}

        with patch.object(jira_ops, "get_client", return_value=client):
            result = jira_ops.search_issues("project = A", fields=["key", "affected_versions"])

        entry = result["issues"][0]
        assert "affected_versions" not in entry
        assert entry["field_errors"] == ["versions unavailable"]

    def test_history_and_comments_report_unexpected_failures(self, monkeypatch):
        monkeypatch.setattr(jira_ops, "get_client", lambda: (_ for _ in ()).throw(RuntimeError("offline")))
        assert jira_ops.get_comments("A-1")["ok"] is False
        assert jira_ops.get_issue_history("A-1")["ok"] is False

    def test_history_reports_jira_errors(self):
        client = _mock_client()
        client.issue.side_effect = JIRAError("forbidden")
        with patch.object(jira_ops, "get_client", return_value=client):
            result = jira_ops.get_issue_history("A-1")
        assert result["ok"] is False
        assert result["history"] == []
        assert "forbidden" in result["error"]

    def test_pagination_rejects_non_positive_page_size(self):
        with pytest.raises(ValueError, match="positive"):
            jira_ops.search_issues_paginated("project = A", max_results=0)

    def test_search_issues_paginated_fetches_all_pages(self, monkeypatch):
        client = _mock_client()
        client.enhanced_search_issues.side_effect = [
            {"issues": [{"key": "A-1", "fields": {}}], "isLast": False, "nextPageToken": "t1"},
            {"issues": [{"key": "A-2", "fields": {}}], "isLast": True},
        ]
        monkeypatch.setattr(jira_ops, "get_client", lambda: client)
        result = jira_ops.search_issues_paginated("project = A", max_results=1)
        assert [issue["key"] for issue in result["issues"]] == ["A-1", "A-2"]
        assert result["complete"] is True
        assert result["pages"] == [
            {"page": 0, "count": 1, "is_last": False, "has_next_page_token": True},
            {"page": 1, "count": 1, "is_last": True, "has_next_page_token": False},
        ]

    def test_search_issues_paginated_continues_when_total_is_capped(self, monkeypatch):
        client = _mock_client()
        client.enhanced_search_issues.side_effect = [
            {"issues": [{"key": "A-1", "fields": {}}, {"key": "A-2", "fields": {}}], "nextPageToken": "t1"},
            {"issues": [{"key": "A-3", "fields": {}}, {"key": "A-4", "fields": {}}], "isLast": True},
        ]
        monkeypatch.setattr(jira_ops, "get_client", lambda: client)

        result = jira_ops.search_issues_paginated("project = A", max_results=2)

        assert [issue["key"] for issue in result["issues"]] == ["A-1", "A-2", "A-3", "A-4"]
        assert result["complete"] is True
        assert [page["page"] for page in result["pages"]] == [0, 1]
        assert [page["count"] for page in result["pages"]] == [2, 2]
        assert [call.kwargs["nextPageToken"] for call in client.enhanced_search_issues.call_args_list] == [None, "t1"]

    def test_search_issues_paginated_handles_empty_first_page(self, monkeypatch):
        client = _mock_client()
        client.enhanced_search_issues.return_value = {"issues": [], "isLast": True}
        monkeypatch.setattr(jira_ops, "get_client", lambda: client)

        result = jira_ops.search_issues_paginated("project = A", max_results=2)

        assert result == {
            "issues": [],
            "total": 0,
            "complete": True,
            "max_results": 2,
            "pages": [{"page": 0, "count": 0, "is_last": True, "has_next_page_token": False}],
        }
        assert client.enhanced_search_issues.call_count == 1

    def test_search_issues_paginated_rejects_repeated_full_page(self, monkeypatch):
        client = _mock_client()
        page = {"issues": [{"key": "A-1", "fields": {}}, {"key": "A-2", "fields": {}}], "nextPageToken": "t1"}
        client.enhanced_search_issues.side_effect = [page, page]
        monkeypatch.setattr(jira_ops, "get_client", lambda: client)

        with pytest.raises(jira_ops.JiraSearchError, match="duplicate issue key"):
            jira_ops.search_issues_paginated("project = A", max_results=2)

    def test_search_issues_paginated_rejects_non_adjacent_repeated_page(self, monkeypatch):
        client = _mock_client()
        client.enhanced_search_issues.side_effect = [
            {"issues": [{"key": "A-1", "fields": {}}, {"key": "A-2", "fields": {}}], "nextPageToken": "t1"},
            {"issues": [{"key": "A-3", "fields": {}}, {"key": "A-4", "fields": {}}], "nextPageToken": "t2"},
            {"issues": [{"key": "A-1", "fields": {}}, {"key": "A-2", "fields": {}}], "isLast": True},
        ]
        monkeypatch.setattr(jira_ops, "get_client", lambda: client)

        with pytest.raises(jira_ops.JiraSearchError, match="duplicate issue key"):
            jira_ops.search_issues_paginated("project = A", max_results=2)

    def test_search_issues_paginated_uses_canonical_identity_for_keyless_issues(self, monkeypatch):
        client = _mock_client()
        client.enhanced_search_issues.return_value = {"issues": [{"fields": {}}], "isLast": True}
        monkeypatch.setattr(jira_ops, "get_client", lambda: client)

        with pytest.raises(jira_ops.JiraSearchError, match="missing a non-empty key"):
            jira_ops.search_issues_paginated("project = A", max_results=2)

    def test_search_issues_paginated_propagates_later_page_error(self, monkeypatch):
        client = _mock_client()
        client.enhanced_search_issues.side_effect = [
            {"issues": [{"key": "A-1", "fields": {}}], "nextPageToken": "t1"},
            JIRAError("later page failed", status_code=503),
        ]
        monkeypatch.setattr(jira_ops, "get_client", lambda: client)

        with pytest.raises(jira_ops.JiraSearchError) as error:
            jira_ops.search_issues_paginated("project = A", max_results=2)

        assert "later page failed" in error.value.message
        assert error.value.status == 503

    def test_search_issues_paginated_stops_on_short_page(self, monkeypatch):
        client = _mock_client()
        client.enhanced_search_issues.return_value = {"issues": [{"key": "A-1", "fields": {}}], "isLast": True}
        monkeypatch.setattr(jira_ops, "get_client", lambda: client)

        result = jira_ops.search_issues_paginated("project = A", max_results=2)

        assert result == {
            "issues": [
                {
                    "key": "A-1",
                    "url": "https://redhat.atlassian.net/browse/A-1",
                    "field_errors": [
                        "summary unavailable",
                        "status unavailable",
                        "issuetype unavailable",
                        "assignee unavailable",
                    ],
                }
            ],
            "total": 1,
            "complete": True,
            "max_results": 2,
            "pages": [{"page": 0, "count": 1, "is_last": True, "has_next_page_token": False}],
        }

    def test_custom_fields(self):
        client = _mock_client()
        client.enhanced_search_issues.return_value = {
            "issues": [
                {
                    "key": "ABC-5",
                    "fields": {
                        "summary": "Test",
                        "status": {"name": "Open"},
                    },
                }
            ],
            "isLast": True,
        }

        with patch.object(jira_ops, "get_client", return_value=client):
            result = jira_ops.search_issues("project = ABC", fields=["key", "summary", "status"])

        assert "type" not in result["issues"][0]
        assert "assignee" not in result["issues"][0]
        assert result["issues"][0]["status"] == "Open"

    def test_priority_components_target_versions(self):
        client = _mock_client()
        client.enhanced_search_issues.return_value = {
            "issues": [
                {
                    "key": "RHOAIENG-1",
                    "fields": {
                        "summary": "Conforma violation",
                        "status": {"name": "Open"},
                        "priority": {"name": "Blocker"},
                        "components": [{"name": "AI-Guardrails"}, {"name": "Model-Registry"}],
                        "customfield_10855": [{"name": "rhoai-3.6-ea.2"}],
                    },
                }
            ],
            "isLast": True,
        }

        with patch.object(jira_ops, "get_client", return_value=client):
            result = jira_ops.search_issues(
                "project = RHOAIENG",
                fields=["key", "summary", "status", "priority", "components", "target_versions"],
            )

        entry = result["issues"][0]
        assert entry["priority"] == "Blocker"
        assert entry["components"] == ["AI-Guardrails", "Model-Registry"]
        assert entry["target_versions"] == ["rhoai-3.6-ea.2"]

    def test_new_fields_absent_when_not_requested(self):
        client = _mock_client()
        client.enhanced_search_issues.return_value = {
            "issues": [
                {
                    "key": "RHOAIENG-2",
                    "fields": {
                        "summary": "x",
                        "status": {"name": "Open"},
                    },
                }
            ],
            "isLast": True,
        }

        with patch.object(jira_ops, "get_client", return_value=client):
            result = jira_ops.search_issues("project = RHOAIENG", fields=["key", "summary"])

        entry = result["issues"][0]
        assert "priority" not in entry
        assert "components" not in entry
        assert "target_versions" not in entry

    def test_description_is_returned_when_requested(self):
        client = _mock_client()
        client.enhanced_search_issues.return_value = {
            "issues": [
                {
                    "key": "RHOAIENG-3",
                    "fields": {
                        "description": "hermetic_task.hermetic for odh-openvino-model-server",
                    },
                }
            ],
            "isLast": True,
        }

        with patch.object(jira_ops, "get_client", return_value=client):
            result = jira_ops.search_issues("key = RHOAIENG-3", fields=["key", "description"])

        assert result["issues"][0]["description"] == "hermetic_task.hermetic for odh-openvino-model-server"

    def test_error_raises_jira_search_error(self):
        import pytest

        client = _mock_client()
        client.enhanced_search_issues.side_effect = JIRAError("Bad JQL")
        with patch.object(jira_ops, "get_client", return_value=client):
            with pytest.raises(jira_ops.JiraSearchError) as exc_info:
                jira_ops.search_issues("invalid jql")

        assert exc_info.value.jql == "invalid jql"
        assert "Bad JQL" in exc_info.value.message
        # A failure must not be reported as a silent empty result.
        assert not hasattr(exc_info.value, "issues")

    def test_error_status_propagates(self):
        import pytest

        client = _mock_client()
        client.enhanced_search_issues.side_effect = JIRAError(status_code=400, text="unknown field")
        with patch.object(jira_ops, "get_client", return_value=client):
            with pytest.raises(jira_ops.JiraSearchError) as exc_info:
                jira_ops.search_issues("project = NOPE", fields=["key", "badfield"])

        assert exc_info.value.status == 400
        assert "unknown field" in exc_info.value.message

    def test_unexpected_error_also_raises(self):
        import pytest

        client = _mock_client()
        client.enhanced_search_issues.side_effect = ValueError("boom")
        with patch.object(jira_ops, "get_client", return_value=client):
            with pytest.raises(jira_ops.JiraSearchError):
                jira_ops.search_issues("project = X")

    def test_empty_results(self):
        client = _mock_client()
        client.enhanced_search_issues.return_value = {"issues": [], "isLast": True}

        with patch.object(jira_ops, "get_client", return_value=client):
            result = jira_ops.search_issues("project = EMPTY")

        assert result["total"] == 0
        assert result["issues"] == []
        assert "error" not in result


class TestSearchUser:
    def test_found(self):
        client = _mock_client()
        user = MagicMock(accountId="acc-123", displayName="Alice Smith")
        client.search_users.return_value = [user]

        with patch.object(jira_ops, "get_client", return_value=client):
            result = jira_ops.search_user("Alice Smith")

        assert result == {
            "account_id": "acc-123",
            "display_name": "Alice Smith",
            "found": True,
        }

    def test_not_found(self):
        client = _mock_client()
        client.search_users.return_value = []

        with patch.object(jira_ops, "get_client", return_value=client):
            result = jira_ops.search_user("Nobody Here")

        assert result == {
            "account_id": None,
            "display_name": "Nobody Here",
            "found": False,
        }

    def test_mismatched_user_is_not_found(self):
        client = _mock_client()
        client.search_users.return_value = [MagicMock(accountId="acc-1", displayName="Alice")]

        with patch.object(jira_ops, "get_client", return_value=client):
            result = jira_ops.search_user("Bob")

        assert result == {"account_id": None, "display_name": "Bob", "found": False}


class TestLinkIssues:
    def test_success(self):
        client = _mock_client()
        with patch.object(jira_ops, "get_client", return_value=client):
            result = jira_ops.link_issues("ABC-1", "ABC-2", link_type="Blocks")

        assert result == {
            "from_key": "ABC-1",
            "to_key": "ABC-2",
            "link_type": "Blocks",
            "ok": True,
        }
        client.create_issue_link.assert_called_once_with("Blocks", "ABC-1", "ABC-2")


class TestTransitionIssue:
    def test_success(self):
        client = _mock_client()
        issue = MagicMock()
        issue.fields.status.name = "Open"
        client.issue.return_value = issue
        client.transitions.return_value = [
            {"id": "21", "name": "Start Progress", "to": {"name": "In Progress"}},
        ]

        with patch.object(jira_ops, "get_client", return_value=client):
            result = jira_ops.transition_issue("ABC-4", "In Progress")

        assert result == {
            "key": "ABC-4",
            "ok": True,
            "from_status": "Open",
            "to_status": "In Progress",
            "resolution": None,
        }
        client.transition_issue.assert_called_once_with(issue, "21", fields=None)

    def test_success_with_resolution(self):
        client = _mock_client()
        issue = MagicMock()
        issue.fields.status.name = "New"
        client.issue.return_value = issue
        client.transitions.return_value = [
            {"id": "61", "name": "Closed", "to": {"name": "Closed"}},
        ]

        with patch.object(jira_ops, "get_client", return_value=client):
            result = jira_ops.transition_issue("ABC-5", "Closed", resolution="Duplicate")

        assert result == {
            "key": "ABC-5",
            "ok": True,
            "from_status": "New",
            "to_status": "Closed",
            "resolution": "Duplicate",
        }
        client.transition_issue.assert_called_once_with(issue, "61", fields={"resolution": {"name": "Duplicate"}})

    def test_transition_not_found(self):
        client = _mock_client()
        issue = MagicMock()
        issue.fields.status.name = "Open"
        client.issue.return_value = issue
        client.transitions.return_value = [
            {"id": "21", "name": "Close", "to": {"name": "Closed"}},
        ]

        with patch.object(jira_ops, "get_client", return_value=client):
            result = jira_ops.transition_issue("ABC-4", "Done")

        assert result["ok"] is False
        assert result["current_status"] == "Open"
        assert "not found" in result["error"]
        assert result["available_transitions"] == ["Close"]


class TestGetComments:
    def test_success(self):
        client = _mock_client()
        issue = MagicMock()
        c1 = MagicMock(id="1", author=MagicMock(displayName="Alice"), body="hello", created="2026-01-01T00:00:00Z")
        c2 = MagicMock(id="2", author=None, body=None, created="2026-01-02T00:00:00Z")
        issue.fields.comment.comments = [c1, c2]
        client.issue.return_value = issue
        with patch.object(jira_ops, "get_client", return_value=client):
            result = jira_ops.get_comments("ABC-1")
        assert result == {
            "ok": True,
            "comments": [
                {"id": "1", "author": "Alice", "body": "hello", "created": "2026-01-01T00:00:00Z"},
                {"id": "2", "author": "", "body": "", "created": "2026-01-02T00:00:00Z"},
            ],
        }
        client.issue.assert_called_once_with("ABC-1", fields="comment")

    def test_no_comments(self):
        client = _mock_client()
        issue = MagicMock()
        issue.fields.comment.comments = []
        client.issue.return_value = issue
        with patch.object(jira_ops, "get_client", return_value=client):
            result = jira_ops.get_comments("ABC-1")
        assert result == {"ok": True, "comments": []}

    def test_jira_error(self):
        client = _mock_client()
        client.issue.side_effect = JIRAError("not found")
        with patch.object(jira_ops, "get_client", return_value=client):
            result = jira_ops.get_comments("ABC-1")
        assert result["ok"] is False
        assert result["comments"] == []
        assert "not found" in result["error"]

    def test_non_jira_exception(self):
        client = _mock_client()
        client.issue.side_effect = RuntimeError("boom")
        with patch.object(jira_ops, "get_client", return_value=client):
            result = jira_ops.get_comments("ABC-1")
        assert result["ok"] is False
        assert result["error"] == "boom"


class TestAddCommentGeneric:
    def test_non_jira_exception(self):
        client = _mock_client()
        client.add_comment.side_effect = RuntimeError("boom")
        with patch.object(jira_ops, "get_client", return_value=client):
            result = jira_ops.add_comment("ABC-1", "x")
        assert result == {"key": "ABC-1", "ok": False, "error": "boom"}


class TestCreateIssueOptions:
    def test_all_options(self):
        client = _mock_client()
        created = MagicMock(key="XYZ-20")
        client.create_issue.return_value = created
        with patch.object(jira_ops, "get_client", return_value=client):
            jira_ops.create_issue(
                "XYZ",
                "s",
                None,
                issue_type="Bug",
                components=["C1"],
                labels=["l1"],
                priority="Blocker",
                extra_fields={"customfield_10855": [{"name": "v"}]},
            )
        kwargs = client.create_issue.call_args.kwargs
        fields = kwargs["fields"]
        assert "description" not in fields
        assert fields["issuetype"] == {"name": "Bug"}
        assert fields["components"] == [{"name": "C1"}]
        assert fields["labels"] == ["l1"]
        assert fields["priority"] == {"name": "Blocker"}
        assert fields["customfield_10855"] == [{"name": "v"}]

    def test_error(self):
        client = _mock_client()
        client.create_issue.side_effect = JIRAError("nope")
        with patch.object(jira_ops, "get_client", return_value=client):
            result = jira_ops.create_issue("XYZ", "s", "d")
        assert result["key"] is None
        assert result["url"] is None
        assert "nope" in result["error"]


class TestUpdateIssueErrors:
    def test_jira_error(self):
        client = _mock_client()
        client.issue.side_effect = JIRAError("locked")
        with patch.object(jira_ops, "get_client", return_value=client):
            result = jira_ops.update_issue("ABC-2", summary="s")
        assert result["key"] == "ABC-2"
        assert result["updated"] == []
        assert "locked" in result["error"]

    def test_non_jira_exception(self):
        client = _mock_client()
        client.issue.side_effect = RuntimeError("boom")
        with patch.object(jira_ops, "get_client", return_value=client):
            result = jira_ops.update_issue("ABC-2", summary="s")
        assert result == {"key": "ABC-2", "updated": [], "error": "boom"}


class TestAddWatchersErrors:
    def test_client_error_remaining(self):
        with patch.object(jira_ops, "get_client", side_effect=RuntimeError("down")):
            result = jira_ops.add_watchers("ABC-1", ["a1", "a2"])
        assert result == {"added": [], "failed": ["a1", "a2"], "error": "down"}


class TestSearchIssuesOptionalFields:
    def test_all_optional_fields(self):
        client = _mock_client()
        client.enhanced_search_issues.return_value = {
            "issues": [
                {
                    "key": "ABC-1",
                    "fields": {
                        "summary": "s",
                        "status": {"name": "Open"},
                        "issuetype": {"name": "Task"},
                        "assignee": None,
                        "created": "2026-01-01T00:00:00Z",
                        "labels": ["l1"],
                        "fixVersions": None,
                        "priority": None,
                        "components": [],
                        "customfield_10855": [],
                    },
                }
            ],
            "isLast": True,
        }
        with patch.object(jira_ops, "get_client", return_value=client):
            result = jira_ops.search_issues(
                "jql",
                fields=[
                    "key",
                    "summary",
                    "status",
                    "issuetype",
                    "assignee",
                    "created",
                    "labels",
                    "fixVersions",
                    "priority",
                    "components",
                    "target_versions",
                ],
            )
        entry = result["issues"][0]
        assert entry["assignee"] == "Unassigned"
        assert entry["created"] == "2026-01-01T00:00:00Z"
        assert entry["labels"] == ["l1"]
        assert entry["fix_versions"] == []
        assert entry["priority"] is None
        assert entry["components"] == []
        assert entry["target_versions"] == []

    def test_optional_fields_with_values(self):
        client = _mock_client()
        client.enhanced_search_issues.return_value = {
            "issues": [
                {
                    "key": "ABC-1",
                    "fields": {
                        "assignee": {"displayName": "Bob"},
                        "fixVersions": [{"name": "v1"}],
                        "priority": {"name": "High"},
                        "components": [{"name": "C1"}],
                        "customfield_10855": [{"name": "tv1"}],
                    },
                }
            ],
            "isLast": True,
        }
        with patch.object(jira_ops, "get_client", return_value=client):
            result = jira_ops.search_issues(
                "jql",
                fields=["key", "assignee", "fixVersions", "priority", "components", "target_versions"],
            )
        entry = result["issues"][0]
        assert entry["assignee"] == "Bob"
        assert entry["fix_versions"] == ["v1"]
        assert entry["priority"] == "High"
        assert entry["components"] == ["C1"]
        assert entry["target_versions"] == ["tv1"]


class TestSearchUserErrors:
    def test_error(self):
        client = _mock_client()
        client.search_users.side_effect = RuntimeError("down")
        with patch.object(jira_ops, "get_client", return_value=client):
            result = jira_ops.search_user("Nobody")
        assert result["found"] is False
        assert result["error"] == "down"


class TestLinkIssuesErrors:
    def test_jira_error(self):
        client = _mock_client()
        client.create_issue_link.side_effect = JIRAError("link denied")
        with patch.object(jira_ops, "get_client", return_value=client):
            result = jira_ops.link_issues("A-1", "B-2", link_type="Blocks")
        assert result["from_key"] == "A-1"
        assert result["to_key"] == "B-2"
        assert result["link_type"] == "Blocks"
        assert result["ok"] is False
        assert "link denied" in result["error"]

    def test_generic_error(self):
        client = _mock_client()
        client.create_issue_link.side_effect = RuntimeError("boom")
        with patch.object(jira_ops, "get_client", return_value=client):
            result = jira_ops.link_issues("A-1", "B-2")
        assert result["ok"] is False
        assert result["error"] == "boom"


class TestIssueLinkTypes:
    def test_returns_nonempty_link_type_names(self):
        client = _mock_client()
        client.issue_link_types.return_value = [SimpleNamespace(name="Relates to"), SimpleNamespace(name="Blocks")]
        with patch.object(jira_ops, "get_client", return_value=client):
            assert jira_ops.get_issue_link_types() == ["Relates to", "Blocks"]

    def test_omits_link_types_without_names(self):
        client = _mock_client()
        client.issue_link_types.return_value = [SimpleNamespace(name=""), SimpleNamespace(name=None)]
        with patch.object(jira_ops, "get_client", return_value=client):
            assert jira_ops.get_issue_link_types() == []


class TestDeleteIssueLink:
    def test_success(self):
        client = _mock_client()
        with patch.object(jira_ops, "get_client", return_value=client):
            result = jira_ops.delete_issue_link("42")
        assert result == {"ok": True, "link_id": "42"}
        client._session.delete.assert_called_once_with("https://redhat.atlassian.net/rest/api/2/issueLink/42")

    def test_jira_error(self):
        client = _mock_client()
        client._session.delete.side_effect = JIRAError("gone")
        with patch.object(jira_ops, "get_client", return_value=client):
            result = jira_ops.delete_issue_link("42")
        assert result["ok"] is False
        assert result["link_id"] == "42"
        assert "gone" in result["error"]

    def test_generic_error(self):
        client = _mock_client()
        client._session.delete.side_effect = RuntimeError("boom")
        with patch.object(jira_ops, "get_client", return_value=client):
            result = jira_ops.delete_issue_link("42")
        assert result["ok"] is False
        assert result["error"] == "boom"


class TestTransitionIssueErrors:
    def test_jira_error(self):
        client = _mock_client()
        client.issue.side_effect = JIRAError("locked")
        with patch.object(jira_ops, "get_client", return_value=client):
            result = jira_ops.transition_issue("ABC-4", "Done")
        assert result["key"] == "ABC-4"
        assert result["ok"] is False
        assert "locked" in result["error"]

    def test_generic_error(self):
        client = _mock_client()
        client.transitions.side_effect = RuntimeError("boom")
        with patch.object(jira_ops, "get_client", return_value=client):
            result = jira_ops.transition_issue("ABC-4", "Done")
        assert result == {"key": "ABC-4", "ok": False, "error": "boom"}


class TestMainCLI:
    def _set_argv(self, monkeypatch, *argv):
        monkeypatch.setattr("sys.argv", ["jira_ops.py", *argv])

    def test_verify_auth(self, monkeypatch, capsys):
        self._set_argv(monkeypatch, "verify-auth")
        monkeypatch.setattr(jira_ops, "verify_auth", lambda **k: {"ok": True, "user": "u", "error": None})
        jira_ops.main()
        assert json.loads(capsys.readouterr().out) == {"ok": True, "user": "u", "error": None}

    def test_get_issue(self, monkeypatch, capsys):
        self._set_argv(monkeypatch, "get-issue", "--key", "ABC-1", "--fields", "labels,priority")
        monkeypatch.setattr(jira_ops, "get_issue", lambda key, fields=None: {"key": key, "fields": fields})
        jira_ops.main()
        assert json.loads(capsys.readouterr().out)["fields"] == ["labels", "priority"]

    def test_add_comment(self, monkeypatch, capsys):
        self._set_argv(monkeypatch, "add-comment", "--key", "ABC-1", "--body", "hi")
        monkeypatch.setattr(jira_ops, "add_comment", lambda key, body: {"ok": True})
        jira_ops.main()
        assert json.loads(capsys.readouterr().out) == {"ok": True}

    def test_create_issue(self, monkeypatch, capsys):
        self._set_argv(monkeypatch, "create-issue", "--project", "P", "--summary", "s", "--description", "d")
        monkeypatch.setattr(jira_ops, "create_issue", lambda *a, **k: {"key": "P-1", "url": "u"})
        jira_ops.main()
        assert json.loads(capsys.readouterr().out)["key"] == "P-1"

    def test_update_issue(self, monkeypatch, capsys):
        self._set_argv(monkeypatch, "update-issue", "--key", "P-1", "--summary", "s2", "--labels", "a", "b")
        monkeypatch.setattr(jira_ops, "update_issue", lambda key, **k: {"key": key, "updated": ["summary", "labels"]})
        jira_ops.main()
        assert json.loads(capsys.readouterr().out)["updated"] == ["summary", "labels"]

    def test_update_issue_with_atlassian_document_format_json(self, monkeypatch, capsys):
        description = {"type": "doc", "version": 1, "content": []}
        self._set_argv(
            monkeypatch,
            "update-issue",
            "--key",
            "P-1",
            "--description-json",
            json.dumps(description),
        )
        calls = []
        monkeypatch.setattr(
            jira_ops,
            "update_issue",
            lambda key, **kwargs: calls.append((key, kwargs)) or {"key": key, "updated": ["description"]},
        )

        jira_ops.main()

        assert calls == [("P-1", {"summary": None, "description": description, "labels": None})]
        assert json.loads(capsys.readouterr().out) == {"key": "P-1", "updated": ["description"]}

    def test_update_issue_with_invalid_description_json_does_not_write(self, monkeypatch, capsys):
        self._set_argv(monkeypatch, "update-issue", "--key", "P-1", "--description-json", "{")
        calls = []
        monkeypatch.setattr(jira_ops, "update_issue", lambda *args, **kwargs: calls.append((args, kwargs)))

        jira_ops.main()

        assert calls == []
        assert json.loads(capsys.readouterr().out) == {
            "key": "P-1",
            "updated": [],
            "error": "Description JSON is invalid: Expecting property name enclosed in double quotes",
        }

    def test_update_issue_with_non_object_description_json_does_not_write(self, monkeypatch, capsys):
        self._set_argv(monkeypatch, "update-issue", "--key", "P-1", "--description-json", "[]")
        calls = []
        monkeypatch.setattr(jira_ops, "update_issue", lambda *args, **kwargs: calls.append((args, kwargs)))

        jira_ops.main()

        assert calls == []
        assert json.loads(capsys.readouterr().out) == {
            "key": "P-1",
            "updated": [],
            "error": "Description JSON must be an object",
        }

    def test_search(self, monkeypatch, capsys):
        self._set_argv(monkeypatch, "search", "--jql", "j", "--fields", "labels")
        monkeypatch.setattr(jira_ops, "search_issues", lambda jql, **k: {"issues": [], "total": 0})
        jira_ops.main()
        assert json.loads(capsys.readouterr().out) == {"issues": [], "total": 0}

    def test_search_error_exits_1(self, monkeypatch, capsys):
        self._set_argv(monkeypatch, "search", "--jql", "bad")
        monkeypatch.setattr(
            jira_ops,
            "search_issues",
            lambda jql, **k: (_ for _ in ()).throw(jira_ops.JiraSearchError("bad jql", "bad", 400)),
        )
        with pytest.raises(SystemExit) as exc_info:
            jira_ops.main()
        assert exc_info.value.code == 1
        assert json.loads(capsys.readouterr().err)["jql"] == "bad"

    def test_search_user(self, monkeypatch, capsys):
        self._set_argv(monkeypatch, "search-user", "--name", "Alice")
        monkeypatch.setattr(jira_ops, "search_user", lambda name: {"found": True})
        jira_ops.main()
        assert json.loads(capsys.readouterr().out) == {"found": True}

    def test_link_issues(self, monkeypatch, capsys):
        self._set_argv(monkeypatch, "link-issues", "--from", "A-1", "--to", "B-2", "--link-type", "Blocks")
        monkeypatch.setattr(jira_ops, "link_issues", lambda a, b, link_type=None: {"ok": True})
        jira_ops.main()
        assert json.loads(capsys.readouterr().out) == {"ok": True}

    def test_transition(self, monkeypatch, capsys):
        self._set_argv(monkeypatch, "transition", "--key", "A-1", "--transition", "Done", "--resolution", "Done")
        monkeypatch.setattr(jira_ops, "transition_issue", lambda key, name, resolution=None: {"ok": True})
        jira_ops.main()
        assert json.loads(capsys.readouterr().out) == {"ok": True}

    def test_no_command_prints_help_and_exits_1(self, monkeypatch, capsys):
        self._set_argv(monkeypatch)
        with pytest.raises(SystemExit) as exc_info:
            jira_ops.main()
        assert exc_info.value.code == 1
        assert "usage" in capsys.readouterr().out.lower()

    def test_module_entrypoint_invokes_main(self, monkeypatch, capsys):
        monkeypatch.setattr(sys, "argv", ["jira_ops.py"])
        with pytest.raises(SystemExit) as exc_info:
            runpy.run_path(str(Path(jira_ops.__file__).resolve()), run_name="__main__")

        assert exc_info.value.code == 1
        assert "usage" in capsys.readouterr().out.lower()


class TestJiraSearchError:
    def test_to_dict_without_status(self):
        error = jira_ops.JiraSearchError("bad query", "project = NOPE")

        assert error.to_dict() == {"error": "bad query", "jql": "project = NOPE"}
