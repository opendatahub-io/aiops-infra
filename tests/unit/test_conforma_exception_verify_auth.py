"""Tests for conforma-exception verify_auth.py."""

from __future__ import annotations

import importlib.util
import json
import runpy
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest


_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
_spec = importlib.util.spec_from_file_location(
    "conforma_exception_verify_auth",
    _REPO_ROOT / "skills/conforma-exception/scripts/verify_auth.py",
)
verify_auth = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(verify_auth)


class TestCheckAcliAvailable:
    def test_always_passes(self):
        result = verify_auth.check_acli_available()
        assert result["passed"] is True
        assert result["check"] == "acli_available"
        assert "jira_ops" in result["detail"]


class TestCheckAcliAuth:
    def test_authenticated(self):
        with patch.object(verify_auth.jira_ops, "verify_auth", return_value={"ok": True, "user": "testuser"}):
            result = verify_auth.check_acli_auth()

        assert result["passed"] is True
        assert "testuser" in result["detail"]

    def test_not_authenticated(self):
        with patch.object(verify_auth.jira_ops, "verify_auth", return_value={"ok": False, "error": "401 Unauthorized"}):
            result = verify_auth.check_acli_auth()

        assert result["passed"] is False
        assert "401" in result["detail"]
        assert "fix" in result

    def test_not_authenticated_without_error_uses_default_detail(self):
        with patch.object(verify_auth.jira_ops, "verify_auth", return_value={"ok": False}):
            result = verify_auth.check_acli_auth()

        assert result["detail"] == "Authentication failed"


class TestCheckGlabAvailable:
    def test_always_passes(self):
        result = verify_auth.check_glab_available()
        assert result["passed"] is True
        assert "gitlab_ops" in result["detail"]


class TestCheckGlabAuth:
    def test_authenticated(self):
        mock_gl = MagicMock()
        with (
            patch.object(verify_auth.gitlab_ops, "discover_token", return_value="glpat-fake"),
            patch.object(verify_auth.gitlab_ops, "get_client", return_value=mock_gl),
        ):
            result = verify_auth.check_glab_auth()

        assert result["passed"] is True
        mock_gl.auth.assert_called_once()

    def test_no_token(self):
        with patch.object(verify_auth.gitlab_ops, "discover_token", return_value=None):
            result = verify_auth.check_glab_auth()

        assert result["passed"] is False
        assert "No GitLab token" in result["detail"]

    def test_auth_failure(self):
        mock_gl = MagicMock()
        mock_gl.auth.side_effect = Exception("SSL error")
        with (
            patch.object(verify_auth.gitlab_ops, "discover_token", return_value="glpat-fake"),
            patch.object(verify_auth.gitlab_ops, "get_client", return_value=mock_gl),
        ):
            result = verify_auth.check_glab_auth()

        assert result["passed"] is False
        assert "SSL error" in result["detail"]


class TestCheckGlabPushAccess:
    def test_developer_access(self):
        mock_project = MagicMock()
        mock_project.attributes = {"permissions": {"project_access": {"access_level": 30}, "group_access": None}}
        mock_gl = MagicMock()
        mock_gl.projects.get.return_value = mock_project
        with patch.object(verify_auth.gitlab_ops, "get_client", return_value=mock_gl):
            result = verify_auth.check_glab_push_access()

        assert result["passed"] is True
        assert "30" in result["detail"]

    def test_low_access_warns(self):
        mock_project = MagicMock()
        mock_project.attributes = {"permissions": {"project_access": {"access_level": 20}, "group_access": None}}
        mock_gl = MagicMock()
        mock_gl.projects.get.return_value = mock_project
        with patch.object(verify_auth.gitlab_ops, "get_client", return_value=mock_gl):
            result = verify_auth.check_glab_push_access()

        assert result["passed"] is True
        assert "fork-based" in result["detail"]

    def test_group_developer_access_is_used(self):
        mock_project = MagicMock()
        mock_project.attributes = {"permissions": {"project_access": None, "group_access": {"access_level": 30}}}
        mock_gl = MagicMock()
        mock_gl.projects.get.return_value = mock_project
        with patch.object(verify_auth.gitlab_ops, "get_client", return_value=mock_gl):
            result = verify_auth.check_glab_push_access()

        assert result["passed"] is True
        assert "Access level 30" in result["detail"]

    def test_project_not_found(self):
        mock_gl = MagicMock()
        mock_gl.projects.get.side_effect = Exception("404 Project Not Found")
        with patch.object(verify_auth.gitlab_ops, "get_client", return_value=mock_gl):
            result = verify_auth.check_glab_push_access()

        assert result["passed"] is False
        assert "404" in result["detail"]


class TestRunChecks:
    def test_all_pass(self):
        with (
            patch.object(verify_auth, "check_acli_available", return_value={"check": "acli_available", "passed": True}),
            patch.object(verify_auth, "check_acli_auth", return_value={"check": "acli_auth", "passed": True}),
            patch.object(verify_auth, "_setup_jira_rest_api"),
            patch.object(verify_auth, "check_glab_available", return_value={"check": "glab_available", "passed": True}),
            patch.object(verify_auth, "check_glab_auth", return_value={"check": "glab_auth", "passed": True}),
            patch.object(
                verify_auth, "check_glab_push_access", return_value={"check": "glab_push_access", "passed": True}
            ),
            patch.object(
                verify_auth, "_check_jira_library_auth", return_value={"check": "jira_library_auth", "passed": True}
            ),
            patch.object(
                verify_auth, "_check_gitlab_library_auth", return_value={"check": "gitlab_library_auth", "passed": True}
            ),
        ):
            result = verify_auth.run_checks()

        assert result["passed"] is True

    def test_glab_auth_failure_propagates(self):
        with (
            patch.object(verify_auth, "check_acli_available", return_value={"check": "acli_available", "passed": True}),
            patch.object(verify_auth, "check_acli_auth", return_value={"check": "acli_auth", "passed": True}),
            patch.object(verify_auth, "_setup_jira_rest_api"),
            patch.object(verify_auth, "check_glab_available", return_value={"check": "glab_available", "passed": True}),
            patch.object(verify_auth, "check_glab_auth", return_value={"check": "glab_auth", "passed": False}),
            patch.object(
                verify_auth, "_check_jira_library_auth", return_value={"check": "jira_library_auth", "passed": True}
            ),
            patch.object(
                verify_auth, "_check_gitlab_library_auth", return_value={"check": "gitlab_library_auth", "passed": True}
            ),
        ):
            result = verify_auth.run_checks()

        assert result["passed"] is False

    def test_unavailable_cli_checks_skip_their_follow_up_checks(self):
        with (
            patch.object(
                verify_auth, "check_acli_available", return_value={"check": "acli_available", "passed": False}
            ),
            patch.object(
                verify_auth, "check_glab_available", return_value={"check": "glab_available", "passed": False}
            ),
            patch.object(
                verify_auth, "_check_jira_library_auth", return_value={"check": "jira_library_auth", "passed": True}
            ),
            patch.object(
                verify_auth, "_check_gitlab_library_auth", return_value={"check": "gitlab_library_auth", "passed": True}
            ),
        ):
            result = verify_auth.run_checks()

        assert result["passed"] is False
        assert [check["check"] for check in result["checks"]] == [
            "acli_available",
            "glab_available",
            "jira_library_auth",
            "gitlab_library_auth",
        ]


class TestHelpers:
    @pytest.mark.parametrize(
        ("text", "max_len", "expected"),
        [("short", 10, "short"), ("abcdefgh", 3, "abc... [5 chars truncated]")],
    )
    def test_truncate(self, text, max_len, expected):
        assert verify_auth._truncate(text, max_len) == expected

    def test_setup_jira_rest_api_reports_missing_credentials(self):
        checks = []
        with patch.dict(verify_auth.os.environ, {}, clear=True):
            verify_auth._setup_jira_rest_api(checks)

        assert checks[0]["passed"] is False
        assert checks[0]["fix"]

    def test_setup_jira_rest_api_reports_available_credentials(self):
        checks = []
        with patch.dict(
            verify_auth.os.environ,
            {"JIRA_API_TOKEN": "token", "JIRA_EMAIL": "user@example.com"},
            clear=True,
        ):
            verify_auth._setup_jira_rest_api(checks)

        assert checks == [
            {
                "check": "jira_rest_api",
                "passed": True,
                "detail": "JIRA_API_TOKEN and JIRA_EMAIL available",
                "fix": None,
            }
        ]

    def test_persist_token_is_a_no_op(self):
        checks = []
        verify_auth._persist_token_if_needed("GITLAB_TOKEN", "glab", checks)
        assert checks == []


class TestLibraryAuth:
    @pytest.mark.parametrize(
        ("result", "expected_passed", "expected_detail"),
        [
            ({"ok": True, "user": "jira-user"}, True, "python-jira authenticated as jira-user"),
            ({"ok": True}, True, "python-jira authenticated as unknown"),
            ({"ok": False, "error": "unauthorized"}, False, "unauthorized"),
            ({"ok": False}, False, "unknown error"),
        ],
    )
    def test_jira_auth_results(self, result, expected_passed, expected_detail):
        with patch.object(verify_auth.jira_ops, "verify_auth", return_value=result):
            actual = verify_auth._check_jira_library_auth()

        assert actual["passed"] is expected_passed
        assert actual["detail"] == expected_detail

    def test_jira_auth_exception(self):
        with patch.object(verify_auth.jira_ops, "verify_auth", side_effect=RuntimeError("jira offline")):
            result = verify_auth._check_jira_library_auth()

        assert result == {"check": "jira_library_auth", "passed": False, "detail": "jira offline"}

    @pytest.mark.parametrize(
        ("result", "expected_passed", "expected_detail"),
        [
            (
                {"ok": True, "user": "gitlab-user"},
                True,
                "python-gitlab authenticated as gitlab-user on " + verify_auth.GITLAB_HOST,
            ),
            ({"ok": True}, True, "python-gitlab authenticated as unknown on " + verify_auth.GITLAB_HOST),
            ({"ok": False, "error": "unauthorized"}, False, "unauthorized"),
            ({"ok": False}, False, "unknown error"),
        ],
    )
    def test_gitlab_auth_results(self, result, expected_passed, expected_detail):
        with patch.object(verify_auth.gitlab_ops, "verify_auth", return_value=result):
            actual = verify_auth._check_gitlab_library_auth()

        assert actual["passed"] is expected_passed
        assert actual["detail"] == expected_detail

    def test_gitlab_auth_exception(self):
        with patch.object(verify_auth.gitlab_ops, "verify_auth", side_effect=RuntimeError("gitlab offline")):
            result = verify_auth._check_gitlab_library_auth()

        assert result == {"check": "gitlab_library_auth", "passed": False, "detail": "gitlab offline"}


class TestMain:
    def test_success(self, capsys):
        with patch.object(verify_auth, "run_checks", return_value={"passed": True, "checks": []}):
            assert verify_auth.main() == 0

        assert json.loads(capsys.readouterr().out)["passed"] is True

    def test_failure_prints_setup_instructions_and_fixes(self, capsys):
        result = {
            "passed": False,
            "checks": [
                {"check": "first", "passed": False, "detail": "bad", "fix": "do this"},
                {"check": "second", "passed": False, "detail": "also bad"},
                {"check": "third", "passed": True, "detail": "fine"},
            ],
        }
        with patch.object(verify_auth, "run_checks", return_value=result):
            assert verify_auth.main() == 1

        captured = capsys.readouterr()
        assert json.loads(captured.out) == result
        assert "--- Setup instructions ---" in captured.err
        assert "Fix: do this" in captured.err
        assert "FAIL: second: also bad" in captured.err

    def test_script_entrypoint_executes_main(self, capsys):
        fake_jira_ops = MagicMock()
        fake_jira_ops.verify_auth.return_value = {"ok": True, "user": "jira"}
        fake_gitlab_ops = MagicMock()
        fake_gitlab_ops.discover_token.return_value = "token"
        fake_gitlab_ops.verify_auth.return_value = {"ok": True, "user": "gitlab"}
        fake_gitlab = MagicMock()
        fake_gitlab.projects.get.return_value.attributes = {
            "permissions": {"project_access": {"access_level": 30}, "group_access": None}
        }
        fake_gitlab_ops.get_client.return_value = fake_gitlab

        with patch.dict(
            sys.modules,
            {"jira_ops": fake_jira_ops, "gitlab_ops": fake_gitlab_ops},
        ):
            with pytest.raises(SystemExit) as error:
                runpy.run_path(
                    str(_REPO_ROOT / "skills/conforma-exception/scripts/verify_auth.py"), run_name="__main__"
                )

        assert error.value.code == 0
        assert json.loads(capsys.readouterr().out)["passed"] is True


class TestContextIntegration:
    """Tests for ~/.conforma/.env path references in fix messages."""

    def test_jira_fix_message_references_conforma_env(self):
        """Jira auth fix message points to ~/.conforma/.env."""
        with patch.object(verify_auth.jira_ops, "verify_auth", return_value={"ok": False, "error": "401"}):
            result = verify_auth.check_acli_auth()

        assert "~/.conforma/.env" in result["fix"]
        assert ".work/.env" not in result["fix"]

    def test_gitlab_fix_message_references_conforma_env(self):
        """GitLab auth fix message points to ~/.conforma/.env."""
        with patch.object(verify_auth.gitlab_ops, "discover_token", return_value=None):
            result = verify_auth.check_glab_auth()

        assert "~/.conforma/.env" in result["fix"]
        assert ".work/.env" not in result["fix"]
