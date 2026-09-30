"""Tests for scripts/github_ops.py."""

from __future__ import annotations

import sys
import runpy
from unittest.mock import MagicMock, patch

import pytest
import github_ops

_MOCK_GH_PATH = "/usr/bin/gh"


def _patch_which():
    """Mock shutil.which to return a fake gh path so _run_gh doesn't bail early."""
    return patch.object(github_ops.shutil, "which", return_value=_MOCK_GH_PATH)


def _completed(returncode: int = 0, stdout: str = "", stderr: str = "") -> MagicMock:
    return MagicMock(returncode=returncode, stdout=stdout, stderr=stderr)


def _mock_response(status_code: int = 200, json_data=None, text: str = ""):
    resp = MagicMock()
    resp.status_code = status_code
    resp.json.return_value = json_data or {}
    resp.text = text
    return resp


class TestVerifyAuth:
    def test_success(self):
        resp = _mock_response(200, json_data={"login": "octocat"})
        with patch.object(github_ops, "get_token", return_value="ghp_test"):
            with patch.object(github_ops.requests, "get", return_value=resp):
                result = github_ops.verify_auth()

        assert result == {"ok": True, "user": "octocat", "error": None}

    def test_failure(self):
        resp = _mock_response(401)
        with patch.object(github_ops, "get_token", return_value="bad-token"):
            with patch.object(github_ops.requests, "get", return_value=resp):
                result = github_ops.verify_auth()

        assert result["ok"] is False
        assert result["user"] is None
        assert "401" in result["error"]

    def test_no_token(self):
        with patch.object(github_ops, "get_token", return_value=""):
            result = github_ops.verify_auth()

        assert result["ok"] is False
        assert "token" in result["error"].lower()

    def test_other_api_error(self):
        with patch.object(github_ops, "get_token", return_value="token"):
            with patch.object(github_ops.requests, "get", return_value=_mock_response(500)):
                result = github_ops.verify_auth()
        assert result == {"ok": False, "user": None, "error": "GitHub API error 500"}

    def test_request_error(self):
        with patch.object(github_ops, "get_token", return_value="token"):
            with patch.object(github_ops.requests, "get", side_effect=github_ops.requests.Timeout("down")):
                result = github_ops.verify_auth()
        assert "request failed" in result["error"]


def _patch_no_env_token():
    """Clear GITHUB_TOKEN/GH_TOKEN so get_token() falls through to the gh CLI path."""
    return patch.dict("os.environ", {}, clear=True)


class TestGetToken:
    def test_success(self):
        with (
            _patch_no_env_token(),
            _patch_which(),
            patch.object(
                github_ops.subprocess,
                "run",
                return_value=_completed(stdout="ghp_token123\n"),
            ),
        ):
            assert github_ops.get_token() == "ghp_token123"

    def test_failure_returns_empty(self):
        with (
            _patch_no_env_token(),
            _patch_which(),
            patch.object(
                github_ops.subprocess,
                "run",
                return_value=_completed(returncode=1, stderr="not authenticated"),
            ),
        ):
            assert github_ops.get_token() == ""

    def test_env_var_takes_priority(self):
        with patch.dict("os.environ", {"GITHUB_TOKEN": "ghp_from_env"}, clear=True):
            assert github_ops.get_token() == "ghp_from_env"

    def test_gh_token_env_var(self):
        with patch.dict("os.environ", {"GH_TOKEN": "ghp_alt"}, clear=True):
            assert github_ops.get_token() == "ghp_alt"

    def test_gh_missing_from_path(self):
        with _patch_no_env_token(), patch.object(github_ops.shutil, "which", return_value=None):
            assert github_ops.get_token() == ""

    def test_gh_timeout(self):
        import subprocess as _subprocess

        with (
            _patch_no_env_token(),
            patch.object(github_ops, "_run_gh", side_effect=_subprocess.TimeoutExpired("gh", 10)),
        ):
            assert github_ops.get_token() == ""

    def test_whitespace_token_is_ignored(self):
        with patch.dict("os.environ", {"GITHUB_TOKEN": "  ", "GH_TOKEN": "  "}, clear=True):
            with patch.object(github_ops, "_run_gh", return_value=_completed(stdout="cli-token")):
                assert github_ops.get_token() == "cli-token"


class TestRunGh:
    def test_missing_cli_raises(self):
        with patch.object(github_ops.shutil, "which", return_value=None):
            with pytest.raises(FileNotFoundError, match="gh.*not found"):
                github_ops._run_gh(["auth", "token"])

    def test_invokes_cli_with_timeout(self):
        completed = _completed(stdout="token")
        with (
            _patch_which(),
            patch.object(github_ops.subprocess, "run", return_value=completed) as run,
        ):
            assert github_ops._run_gh(["auth", "token"], timeout=7) is completed
        run.assert_called_once_with(
            [_MOCK_GH_PATH, "auth", "token"],
            capture_output=True,
            text=True,
            timeout=7,
            close_fds=True,
        )


class TestCreatePr:
    def test_success(self):
        resp = _mock_response(
            201,
            json_data={
                "html_url": "https://github.com/org/repo/pull/42",
                "number": 42,
            },
        )
        with patch.object(github_ops, "get_token", return_value="ghp_test"):
            with patch.object(github_ops.requests, "post", return_value=resp):
                result = github_ops.create_pr(
                    "org/repo",
                    "Add feature",
                    "Body text",
                    "feature-branch",
                    base_branch="main",
                )

        assert result == {
            "pr_url": "https://github.com/org/repo/pull/42",
            "pr_number": 42,
        }

    def test_error(self):
        resp = _mock_response(422, text="pull request create failed")
        with patch.object(github_ops, "get_token", return_value="ghp_test"):
            with patch.object(github_ops.requests, "post", return_value=resp):
                result = github_ops.create_pr("org/repo", "Title", "Body", "branch")

        assert "error" in result
        assert "422" in result["error"]

    @pytest.mark.parametrize("status", [200, 201])
    def test_success_statuses(self, status):
        response = _mock_response(status, json_data={"html_url": "url", "number": 3})
        with patch.object(github_ops, "get_token", return_value="token"):
            with patch.object(github_ops.requests, "post", return_value=response):
                assert github_ops.create_pr("o/r", "t", "b", "head") == {
                    "pr_url": "url",
                    "pr_number": 3,
                }

    def test_no_token(self):
        with patch.object(github_ops, "get_token", return_value=""):
            assert "token" in github_ops.create_pr("o/r", "t", "b", "head")["error"]

    def test_api_error(self):
        with patch.object(github_ops, "get_token", return_value="token"):
            with patch.object(github_ops.requests, "post", return_value=_mock_response(500, text="bad")):
                assert "500" in github_ops.create_pr("o/r", "t", "b", "head")["error"]

    @pytest.mark.parametrize("data", [{}, {"html_url": "url"}, {"number": 1}])
    def test_missing_pr_identifiers(self, data):
        with patch.object(github_ops, "get_token", return_value="token"):
            with patch.object(github_ops.requests, "post", return_value=_mock_response(201, json_data=data)):
                assert "could not determine" in github_ops.create_pr("o/r", "t", "b", "head")["error"]

    def test_request_error(self):
        with patch.object(github_ops, "get_token", return_value="token"):
            with patch.object(github_ops.requests, "post", side_effect=github_ops.requests.Timeout("down")):
                assert "request failed" in github_ops.create_pr("o/r", "t", "b", "head")["error"]


class TestGetFile:
    def test_success(self):
        encoded = "aGVsbG8="  # "hello"
        response = _mock_response(
            200,
            json_data={
                "encoding": "base64",
                "content": encoded,
                "sha": "abc123",
            },
        )

        with (
            patch.object(github_ops, "get_token", return_value="token"),
            patch.object(github_ops.requests, "get", return_value=response),
        ):
            result = github_ops.get_file("org/repo", "README.md", ref="main")

        assert result == {"content": "hello", "sha": "abc123"}

    def test_not_found(self):
        response = _mock_response(404, text="Not Found")

        with (
            patch.object(github_ops, "get_token", return_value="token"),
            patch.object(github_ops.requests, "get", return_value=response),
        ):
            result = github_ops.get_file("org/repo", "missing.txt")

        assert "error" in result
        assert "not found" in result["error"].lower()

    def test_no_token(self):
        with patch.object(github_ops, "get_token", return_value=""):
            assert "token" in github_ops.get_file("o/r", "f")["error"]

    def test_raw_content(self):
        response = _mock_response(200, json_data={"content": "plain", "sha": "s"})
        with patch.object(github_ops, "get_token", return_value="token"):
            with patch.object(github_ops.requests, "get", return_value=response):
                assert github_ops.get_file("o/r", "/f", "dev") == {"content": "plain", "sha": "s"}

    def test_api_error(self):
        with patch.object(github_ops, "get_token", return_value="token"):
            with patch.object(github_ops.requests, "get", return_value=_mock_response(500, text="bad")):
                assert "500" in github_ops.get_file("o/r", "f")["error"]

    def test_missing_sha(self):
        response = _mock_response(200, json_data={"content": "plain"})
        with patch.object(github_ops, "get_token", return_value="token"):
            with patch.object(github_ops.requests, "get", return_value=response):
                assert "missing file sha" in github_ops.get_file("o/r", "f")["error"]

    def test_request_error(self):
        with patch.object(github_ops, "get_token", return_value="token"):
            with patch.object(github_ops.requests, "get", side_effect=github_ops.requests.Timeout("down")):
                assert "request failed" in github_ops.get_file("o/r", "f")["error"]

    def test_decode_error(self):
        response = _mock_response(200, json_data={"encoding": "base64", "content": "%%%", "sha": "s"})
        with patch.object(github_ops, "get_token", return_value="token"):
            with (
                patch.object(github_ops.requests, "get", return_value=response),
                patch.object(github_ops.base64, "b64decode", side_effect=ValueError("bad base64")),
            ):
                assert "decode file content" in github_ops.get_file("o/r", "f")["error"]

    def test_unicode_error(self):
        response = _mock_response(200, json_data={"encoding": "base64", "content": "//4=", "sha": "s"})
        with patch.object(github_ops, "get_token", return_value="token"):
            with patch.object(github_ops.requests, "get", return_value=response):
                assert "decode file content" in github_ops.get_file("o/r", "f")["error"]

    def test_unexpected_error(self):
        response = _mock_response(200, json_data={"encoding": "base64", "content": "aA==", "sha": "s"})
        response.json.side_effect = RuntimeError("broken")
        with patch.object(github_ops, "get_token", return_value="token"):
            with patch.object(github_ops.requests, "get", return_value=response):
                assert github_ops.get_file("o/r", "f") == {"error": "broken"}


class TestGetRepo:
    def test_success(self):
        resp = _mock_response(
            200,
            json_data={
                "full_name": "org/repo",
                "default_branch": "main",
                "private": False,
            },
        )
        with patch.object(github_ops, "get_token", return_value="ghp_test"):
            with patch.object(github_ops.requests, "get", return_value=resp):
                result = github_ops.get_repo("org/repo")

        assert result == {
            "full_name": "org/repo",
            "default_branch": "main",
            "private": False,
        }

    def test_error(self):
        resp = _mock_response(404, text="repository not found")
        with patch.object(github_ops, "get_token", return_value="ghp_test"):
            with patch.object(github_ops.requests, "get", return_value=resp):
                result = github_ops.get_repo("org/missing")

        assert "error" in result
        assert "not found" in result["error"].lower()

    def test_no_token(self):
        with patch.object(github_ops, "get_token", return_value=""):
            assert "token" in github_ops.get_repo("o/r")["error"]

    def test_api_error(self):
        with patch.object(github_ops, "get_token", return_value="token"):
            with patch.object(github_ops.requests, "get", return_value=_mock_response(500, text="bad")):
                assert "500" in github_ops.get_repo("o/r")["error"]

    @pytest.mark.parametrize("data", [{"default_branch": "main"}, {"full_name": "o/r"}, None])
    def test_invalid_response(self, data):
        response = _mock_response(200, json_data=data)
        if data is None:
            response.json.return_value = None
        with patch.object(github_ops, "get_token", return_value="token"):
            with patch.object(github_ops.requests, "get", return_value=response):
                assert "parse repo response" in github_ops.get_repo("o/r")["error"]

    def test_request_error(self):
        with patch.object(github_ops, "get_token", return_value="token"):
            with patch.object(github_ops.requests, "get", side_effect=github_ops.requests.Timeout("down")):
                assert "request failed" in github_ops.get_repo("o/r")["error"]


class TestCheckIssuesEnabled:
    def test_enabled(self):
        resp = _mock_response(200, json_data={"has_issues": True})
        with patch.object(github_ops, "get_token", return_value="ghp_test"):
            with patch.object(github_ops.requests, "get", return_value=resp):
                result = github_ops.check_issues_enabled("org/repo")

        assert result == {"enabled": True}

    def test_disabled(self):
        resp = _mock_response(200, json_data={"has_issues": False})
        with patch.object(github_ops, "get_token", return_value="ghp_test"):
            with patch.object(github_ops.requests, "get", return_value=resp):
                result = github_ops.check_issues_enabled("org/repo")

        assert result == {"enabled": False}

    def test_api_error(self):
        resp = _mock_response(404, text="Not Found")
        with patch.object(github_ops, "get_token", return_value="ghp_test"):
            with patch.object(github_ops.requests, "get", return_value=resp):
                result = github_ops.check_issues_enabled("org/missing")

        assert "error" in result
        assert "not found" in result["error"].lower()

    def test_no_token(self):
        with patch.object(github_ops, "get_token", return_value=""):
            assert "token" in github_ops.check_issues_enabled("o/r")["error"]

    def test_api_error_other_than_not_found(self):
        with patch.object(github_ops, "get_token", return_value="token"):
            with patch.object(github_ops.requests, "get", return_value=_mock_response(500)):
                assert "500" in github_ops.check_issues_enabled("o/r")["error"]

    def test_request_error(self):
        with patch.object(github_ops, "get_token", return_value="token"):
            with patch.object(github_ops.requests, "get", side_effect=github_ops.requests.Timeout("down")):
                assert "request failed" in github_ops.check_issues_enabled("o/r")["error"]


class TestCreateIssue:
    def test_success(self):
        resp = _mock_response(
            201,
            json_data={
                "html_url": "https://github.com/org/repo/issues/99",
                "number": 99,
            },
        )
        with patch.object(github_ops, "get_token", return_value="ghp_test"):
            with patch.object(github_ops.requests, "post", return_value=resp):
                result = github_ops.create_issue(
                    "org/repo",
                    "Bug: something broke",
                    "Details here",
                    labels=["bug", "conforma"],
                )

        assert result == {
            "issue_url": "https://github.com/org/repo/issues/99",
            "issue_number": 99,
        }

    def test_success_no_labels(self):
        resp = _mock_response(
            201,
            json_data={
                "html_url": "https://github.com/org/repo/issues/1",
                "number": 1,
            },
        )
        with patch.object(github_ops, "get_token", return_value="ghp_test"):
            with patch.object(github_ops.requests, "post", return_value=resp):
                result = github_ops.create_issue("org/repo", "Title", "Body")

        assert result["issue_number"] == 1

    def test_labels_passed_to_api(self):
        resp = _mock_response(
            201,
            json_data={
                "html_url": "https://github.com/org/repo/issues/5",
                "number": 5,
            },
        )
        with patch.object(github_ops, "get_token", return_value="ghp_test"):
            with patch.object(github_ops.requests, "post", return_value=resp) as mock_post:
                github_ops.create_issue("org/repo", "Title", "Body", labels=["bug", "conforma"])

        payload = mock_post.call_args[1]["json"]
        assert payload["labels"] == ["bug", "conforma"]

    def test_error(self):
        resp = _mock_response(403, text="issues are disabled")
        with patch.object(github_ops, "get_token", return_value="ghp_test"):
            with patch.object(github_ops.requests, "post", return_value=resp):
                result = github_ops.create_issue("org/repo", "Title", "Body")

        assert "error" in result

    def test_timeout(self):
        import requests as _requests

        with patch.object(github_ops, "get_token", return_value="ghp_test"):
            with patch.object(github_ops.requests, "post", side_effect=_requests.Timeout("timeout")):
                result = github_ops.create_issue("org/repo", "Title", "Body")

        assert "error" in result

    def test_no_token(self):
        with patch.object(github_ops, "get_token", return_value=""):
            assert "token" in github_ops.create_issue("o/r", "t", "b")["error"]


class TestSearchIssues:
    def test_success_with_labels_and_keywords(self):
        resp = _mock_response(
            200,
            json_data={
                "total_count": 2,
                "items": [
                    {
                        "html_url": "https://github.com/org/repo/issues/10",
                        "title": "[infra] query.py missing",
                        "state": "open",
                        "created_at": "2026-06-01T12:00:00Z",
                        "number": 10,
                    },
                    {
                        "html_url": "https://github.com/org/repo/issues/8",
                        "title": "[infra] query.py moved",
                        "state": "open",
                        "created_at": "2026-05-15T10:00:00Z",
                        "number": 8,
                    },
                ],
            },
        )
        with patch.object(github_ops, "get_token", return_value="ghp_test"):
            with patch.object(github_ops.requests, "get", return_value=resp) as mock_get:
                result = github_ops.search_issues(
                    "org/repo",
                    labels=["infrastructure"],
                    title_keywords="query.py",
                )

        assert result["total"] == 2
        assert len(result["issues"]) == 2
        assert result["issues"][0]["url"] == "https://github.com/org/repo/issues/10"
        assert result["issues"][0]["number"] == 10
        call_params = mock_get.call_args[1]["params"]
        assert "repo:org/repo" in call_params["q"]
        assert 'label:"infrastructure"' in call_params["q"]
        assert "query.py in:title" in call_params["q"]

    def test_no_results(self):
        resp = _mock_response(200, json_data={"total_count": 0, "items": []})
        with patch.object(github_ops, "get_token", return_value="ghp_test"):
            with patch.object(github_ops.requests, "get", return_value=resp):
                result = github_ops.search_issues("org/repo")

        assert result["total"] == 0
        assert result["issues"] == []

    def test_no_token(self):
        with patch.object(github_ops, "get_token", return_value=""):
            result = github_ops.search_issues("org/repo")

        assert "error" in result
        assert "token" in result["error"].lower()

    def test_api_error(self):
        resp = _mock_response(422, text="Validation Failed")
        with patch.object(github_ops, "get_token", return_value="ghp_test"):
            with patch.object(github_ops.requests, "get", return_value=resp):
                result = github_ops.search_issues("org/repo")

        assert "error" in result
        assert "422" in result["error"]

    def test_request_exception(self):
        import requests as _requests

        with patch.object(github_ops, "get_token", return_value="ghp_test"):
            with patch.object(github_ops.requests, "get", side_effect=_requests.Timeout("timeout")):
                result = github_ops.search_issues("org/repo")

        assert "error" in result

    def test_max_results_respected(self):
        items = [
            {
                "html_url": f"https://github.com/org/repo/issues/{i}",
                "title": f"Issue {i}",
                "state": "open",
                "created_at": "2026-01-01",
                "number": i,
            }
            for i in range(20)
        ]
        resp = _mock_response(200, json_data={"total_count": 20, "items": items})
        with patch.object(github_ops, "get_token", return_value="ghp_test"):
            with patch.object(github_ops.requests, "get", return_value=resp):
                result = github_ops.search_issues("org/repo", max_results=5)

        assert len(result["issues"]) == 5
        assert result["total"] == 20

    def test_query_without_labels_or_keywords(self):
        resp = _mock_response(200, json_data={"total_count": 0, "items": []})
        with patch.object(github_ops, "get_token", return_value="ghp_test"):
            with patch.object(github_ops.requests, "get", return_value=resp) as mock_get:
                github_ops.search_issues("org/repo", state="closed")

        call_params = mock_get.call_args[1]["params"]
        assert "repo:org/repo" in call_params["q"]
        assert "state:closed" in call_params["q"]
        assert "label:" not in call_params["q"]
        assert "in:title" not in call_params["q"]


class TestCheckWorkflowRun:
    def test_success(self):
        resp = _mock_response(
            200,
            json_data={
                "status": "completed",
                "conclusion": "success",
                "html_url": "https://github.com/org/repo/actions/runs/99",
            },
        )
        with patch.object(github_ops, "get_token", return_value="ghp_test"):
            with patch.object(github_ops.requests, "get", return_value=resp):
                result = github_ops.check_workflow_run("org/repo", 99)

        assert result == {
            "status": "completed",
            "conclusion": "success",
            "url": "https://github.com/org/repo/actions/runs/99",
        }

    def test_timeout(self):
        import requests as _requests

        with patch.object(github_ops, "get_token", return_value="ghp_test"):
            with patch.object(github_ops.requests, "get", side_effect=_requests.Timeout("timeout")):
                result = github_ops.check_workflow_run("org/repo", 99)

        assert "error" in result

    def test_no_token(self):
        with patch.object(github_ops, "get_token", return_value=""):
            assert "token" in github_ops.check_workflow_run("o/r", 99)["error"]

    def test_api_error(self):
        with patch.object(github_ops, "get_token", return_value="token"):
            with patch.object(github_ops.requests, "get", return_value=_mock_response(500, text="bad")):
                assert "500" in github_ops.check_workflow_run("o/r", 99)["error"]

    def test_request_error(self):
        with patch.object(github_ops, "get_token", return_value="token"):
            with patch.object(github_ops.requests, "get", side_effect=github_ops.requests.Timeout("down")):
                assert "request failed" in github_ops.check_workflow_run("o/r", 99)["error"]

    @pytest.mark.parametrize("data", [{"status": "queued"}, {"conclusion": "failure"}, None])
    def test_response_fallbacks_and_parse_error(self, data):
        response = _mock_response(200, json_data=data)
        if data is None:
            response.json.return_value = MagicMock(get=MagicMock(side_effect=TypeError("bad response")))
        with patch.object(github_ops, "get_token", return_value="token"):
            with patch.object(github_ops.requests, "get", return_value=response):
                result = github_ops.check_workflow_run("o/r", 99)
        if data is None:
            assert "parse workflow" in result["error"]
        else:
            assert result["status"] == data.get("status", "")


class TestMain:
    @pytest.mark.parametrize(
        ("argv", "function", "result"),
        [
            (["verify-auth"], "verify_auth", {"ok": True}),
            (["get-file", "--repo", "o/r", "--path", "f"], "get_file", {"sha": "s"}),
            (["get-repo", "--repo", "o/r"], "get_repo", {"full_name": "o/r"}),
            (
                ["create-pr", "--repo", "o/r", "--title", "t", "--body", "b", "--head", "h"],
                "create_pr",
                {"pr_number": 1},
            ),
            (["check-issues-enabled", "--repo", "o/r"], "check_issues_enabled", {"enabled": True}),
            (
                ["create-issue", "--repo", "o/r", "--title", "t", "--body", "b", "--label", "bug"],
                "create_issue",
                {"issue_number": 1},
            ),
            (
                ["search-issues", "--repo", "o/r", "--label", "bug", "--title-keywords", "test"],
                "search_issues",
                {"issues": [], "total": 0},
            ),
            (["check-workflow-run", "--repo", "o/r", "--run-id", "1"], "check_workflow_run", {"status": "done"}),
        ],
    )
    def test_dispatches_each_command(self, argv, function, result, monkeypatch, capsys):
        import konflux_environment

        monkeypatch.setattr(konflux_environment, "load", lambda: None)
        called = {}

        def fake(*args, **kwargs):
            called["args"] = args
            called["kwargs"] = kwargs
            return result

        monkeypatch.setattr(github_ops, function, fake)
        monkeypatch.setattr(sys, "argv", ["github_ops.py", *argv])
        github_ops.main()

        assert result == __import__("json").loads(capsys.readouterr().out)
        assert "args" in called

    def test_unknown_command_prints_help_and_exits(self, monkeypatch):
        import konflux_environment
        from types import SimpleNamespace

        parser = MagicMock()
        parser.parse_args.return_value = SimpleNamespace(command="unknown")
        monkeypatch.setattr(konflux_environment, "load", lambda: None)
        monkeypatch.setattr(github_ops.argparse, "ArgumentParser", lambda **_: parser)

        with pytest.raises(SystemExit, match="1"):
            github_ops.main()
        parser.print_help.assert_called_once_with()

    def test_script_entrypoint(self, monkeypatch, capsys):
        import konflux_environment

        monkeypatch.setattr(konflux_environment, "load", lambda: None)
        monkeypatch.setattr(sys, "argv", ["github_ops.py", "verify-auth"])
        with patch.dict("os.environ", {}, clear=True):
            runpy.run_path(github_ops.__file__, run_name="__main__")
        assert "No GitHub token found" in capsys.readouterr().out
